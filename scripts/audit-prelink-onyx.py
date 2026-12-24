#!/usr/bin/env python3
"""Audit the onyx prelink candidate: recompute every structural claim from the bytes.

    .venv/bin/python scripts/audit-prelink-onyx.py \
        --candidate builds/xnu-prelink/onyx-candidate-03.macho

The kit that emits the candidate reports
`instruction_relocation_complete = abi_qualified = loadable = runtime_qualified = false`
by design: it writes an experimental image and refuses to grade it. This script opens the
image again and grades what bytes can settle, so those flags stop being one blanket
"unknown":

  A1 build identity  the kernel inside the candidate is the delivered build artifact, not
                     an earlier build of the same tree. The first audit of this port failed
                     exactly here: candidate 01 was prelinked against a kernel that had been
                     rebuilt since (0x220 of drift in every kernel symbol), which no flag in
                     the report could show.
  A2 geometry        kernel __TEXT keeps its link address; each repacked pool sits at
                     shipped-va + slide at the shipped size; __PRELINK_INFO is appended
                     beyond every native segment; no two mapped segments overlap
  A3 sparse index    __macho_list lives inside __PRELINK_TEXT and lists exactly the
                     component load addresses the image's own metadata declares
  A4 pointer table   every kernel-kind pointer names exactly one symbol in our kernel and
                     the emitted word is that address; every component-kind pointer is the
                     shipped target moved by the slide
  A5 demands         the kernel symbols the modules actually demand, resolved against our
                     kernel's export table
  A6 interfaces      every com.apple.kpi.* a module requires is declared by the candidate at
                     a version that satisfies the requirement, and the declared version is
                     this kernel's (banner + version), not the shipped cache's
  A7 extents         no component extent overlaps a native segment
  A8 excused words   the not-code words are triaged by position: a word at a function entry
                     is code the wrapper excused by mistake
  A9 code            no *proven code* word - one a branch targets or the module exports -
                     encodes an address outside its own module

What stays false after a clean run is written into the report instead of hidden: A4-A6 are
symbol-level. Nothing here proves struct layout parity, and nothing loads the image.
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import struct
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KIT = ROOT.parent / "UniXNU" / "kits" / "XnuPrelink"
sys.path.insert(0, str(KIT))

import emit_prelink  # noqa: E402
from native_prelink import backed_offset, exports, macho, unserialize_xml  # noqa: E402

BRANCH_MASKS = (
    (0x7C000000, 0x14000000),   # B
    (0x7C000000, 0x94000000),   # BL
    (0x7E000000, 0x34000000),   # CBZ / CBNZ
    (0x7E000000, 0x36000000),   # TBZ / TBNZ
)

COALESCED = ("__PRELINK_TEXT", "__PLK_TEXT_EXEC", "__PRELINK_DATA", "__PLK_DATA_CONST")


class Audit:
    def __init__(self) -> None:
        self.checks: list[dict] = []

    def add(self, name: str, ok: bool | None, summary: str, detail=None) -> None:
        self.checks.append({"check": name,
                            "result": "PASS" if ok else ("INFO" if ok is None else "FAIL"),
                            "summary": summary,
                            "detail": detail if detail is not None else []})

    @property
    def failed(self) -> int:
        return sum(c["result"] == "FAIL" for c in self.checks)


def is_terminator(word: int) -> bool:
    """Instructions after which the next word is not necessarily the next instruction."""
    if word & 0x7C000000 == 0x14000000:            # B
        return True
    if word & 0xFFFFFC1F in (0xD61F0000, 0xD65F0000, 0xD63F0000, 0xD71F0000):
        return True                                 # BR / RET / BLR / BRAA...
    if word & 0xFF000010 == 0x54000000:             # B.cond: falls through, not a stop
        return False
    return False


def is_prologue_word(word: int) -> bool:
    """A plausible AArch64 function entry: BTI c, PACIBSP, frame push or stack allocation."""
    if word in (0xD503245F, 0xD503237F):
        return True
    if word & 0xFFC07FFF == 0xA9807BFD:      # stp x29, x30, [sp, #-imm]!
        return True
    if word & 0xFF8003FF == 0xD10003FF:      # sub sp, sp, #imm
        return True
    return False


def is_branch(word: int) -> bool:
    return any(word & mask == value for mask, value in BRANCH_MASKS)


def words_of(data, segments, segment):
    at = backed_offset(segments, segment["va"], segment["filesize"], len(data))
    blob = data[at:at + segment["filesize"]]
    return struct.unpack_from("<%dI" % (len(blob) // 4), blob, 0)


def metadata_of(data, segments):
    info = next((s for s in segments if s["name"] == "__PRELINK_INFO" and s["filesize"]), None)
    if info is None:
        raise SystemExit("no __PRELINK_INFO in the file")
    at = backed_offset(segments, info["va"], info["filesize"], len(data))
    return {e["CFBundleIdentifier"]: e
            for e in unserialize_xml(data[at:at + info["filesize"]])["_PrelinkInfoDictionary"]}


def modules_of(data, segments, entries):
    modules, unparsable = {}, []
    for identifier, entry in entries.items():
        va = entry.get("_PrelinkExecutableLoadAddr")
        if not va:
            continue
        try:
            modules[identifier] = macho(data, backed_offset(segments, va, 32, len(data)))
        except ValueError as exc:
            unparsable.append({"module": identifier, "error": str(exc)})
    return modules, unparsable


def code_spans(modules):
    return {identifier: [s for s in module["segments"]
                         if s["size"] and s["name"] != "__LINKEDIT"]
            for identifier, module in modules.items()}


def within(spans, address):
    return any(lo["va"] <= address < lo["va"] + lo["size"] for lo in spans)


def version_tuple(text: str):
    """Apple version strings: dotted digits with an optional a/b/d/f stage suffix."""
    body, stage = text, (0, 0)
    for suffix, rank in (("d", 0x50), ("a", 0xC0), ("b", 0x60), ("f", 0xFF)):
        if suffix in body:
            head, tail = body.split(suffix, 1)
            digits = "".join(c for c in tail if c.isdigit())
            stage = (rank, int(digits) if digits else 0)
            body = head
            break
    parts = [int(p) for p in body.split(".") if p.isdigit()]
    return tuple(parts + [0] * (3 - len(parts))), stage


def satisfies(declared: str, required: str) -> bool:
    return version_tuple(declared) >= version_tuple(required)


def banner_of(image, candidate):
    for segment in image["segments"]:
        if segment["name"] not in ("__TEXT", "__DATA") or not segment["filesize"]:
            continue
        at = backed_offset(image["segments"], segment["va"], segment["filesize"], len(candidate))
        blob = candidate[at:at + segment["filesize"]]
        found = blob.find(b"Darwin Kernel Version")
        if found >= 0:
            return blob[found:found + 200].split(b"\0")[0].decode("utf-8", "replace")
    return None


def audit(candidate_path: Path, kernel_path: Path, original_path: Path,
          report_path: Path, profile: dict) -> dict:
    a = Audit()
    candidate = candidate_path.read_bytes()
    native = kernel_path.read_bytes()
    original = original_path.read_bytes()
    report = json.loads(report_path.read_text())

    image, native_image, original_image = macho(candidate), macho(native), macho(original)
    shipped_entries = metadata_of(original, original_image["segments"])
    entries = metadata_of(candidate, image["segments"])
    slide = report["slide"]
    want_text = int(profile["kernel"]["prelink"]["kernel_text_address"], 0)

    modules, unparsable = modules_of(original, original_image["segments"], shipped_entries)
    spans = code_spans(modules)
    selected = set(report["components"]) | set(report["codeless_components"])

    # ---- A1 build identity -----------------------------------------------------
    digest = hashlib.sha256(native).hexdigest()
    detail = []
    if digest != report["native_sha256"]:
        detail.append("report prelinked against "
                      f"{report['native_sha256'][:12]}..., this kernel is {digest[:12]}...")
    manifest = kernel_path.parent / "SHA256SUMS"
    if manifest.exists():
        recorded = {}
        for line in manifest.read_text().splitlines():
            if line.strip():
                value, name = line.split()[::-1]
                recorded[name] = value
        if recorded.get(kernel_path.name, digest) != digest:
            detail.append("kernel differs from its own SHA256SUMS record")
    a.add("A1 build identity", not detail,
          f"kernel {digest[:12]}… matches the report" if not detail else
          f"kernel {digest[:12]}… vs report {report['native_sha256'][:12]}…", detail)

    # ---- A2 geometry -----------------------------------------------------------
    detail = []
    text = next((s for s in image["segments"] if s["name"] == "__TEXT"), None)
    if text is None or text["va"] != want_text:
        detail.append("kernel __TEXT "
                      f"{hex(text['va']) if text else 'missing'} != {hex(want_text)}")
    for name in COALESCED:
        got = next((s for s in image["segments"] if s["name"] == name), None)
        src = next((s for s in original_image["segments"] if s["name"] == name), None)
        if got is None or src is None:
            detail.append(f"{name}: missing")
            continue
        if got["va"] != src["va"] + slide:
            detail.append(f"{name} at {hex(got['va'])} != shipped {hex(src['va'])} + slide")
        if got["size"] != src["size"]:
            detail.append(f"{name} size {hex(got['size'])} != shipped {hex(src['size'])}")
    info = next((s for s in image["segments"] if s["name"] == "__PRELINK_INFO" and s["size"]), None)
    if info is None:
        detail.append("__PRELINK_INFO missing")
    else:
        top = max(s["va"] + s["size"] for s in native_image["segments"]
                  if s["size"] and s["name"] != "__PRELINK_INFO")
        if info["va"] < top:
            detail.append(f"__PRELINK_INFO {hex(info['va'])} below native top {hex(top)}")
    live = sorted((s for s in image["segments"] if s["size"]), key=lambda s: s["va"])
    for left, right in zip(live, live[1:]):
        if left["va"] + left["size"] > right["va"]:
            detail.append(f"{left['name']} overlaps {right['name']}")
    pool = next((s for s in image["segments"] if s["name"] == "__PRELINK_TEXT"), None)
    a.add("A2 geometry", not detail,
          f"{len(live)} mapped segments, pools at shipped + slide (__PRELINK_TEXT "
          f"{hex(pool['va']) if pool else '?'}), __PRELINK_INFO "
          f"{hex(info['va']) if info else '?'}", detail)

    # ---- A3 sparse index -------------------------------------------------------
    detail = []
    lists = [sec for sec in (pool["sections"] if pool else []) if sec["name"] == "__macho_list"]
    expected = sorted(shipped_entries[name]["_PrelinkExecutableLoadAddr"] + slide
                      for name in report["components"])
    listed = []
    if not lists:
        detail.append("no __macho_list section in __PRELINK_TEXT")
    else:
        section = lists[0]
        if section["size"] != len(expected) * 8:
            detail.append(f"list size {section['size']} != {len(expected)} * 8")
        at = backed_offset(image["segments"], section["va"], section["size"], len(candidate))
        listed = list(struct.unpack_from(f"<{section['size'] // 8}Q", candidate, at))
        if listed != expected:
            bad = [(hex(x), hex(y)) for x, y in zip(listed, expected) if x != y][:4]
            detail.append(f"list contents differ from metadata: {bad}")
        if not within([pool], section["va"]):
            detail.append("list sits outside __PRELINK_TEXT")
        if report.get("sparse_index", {}).get("headers") != expected:
            detail.append("report headers != shipped load addrs + slide")
    a.add("A3 sparse index", not detail,
          f"__macho_list {len(listed)} entries inside __PRELINK_TEXT", detail)

    # ---- A4 pointer table ------------------------------------------------------
    native_by_name: dict[str, set[int]] = {}
    for address, names in exports(native, native_image).items():
        for name in names:
            native_by_name.setdefault(name, set()).add(address)
    shipped_exports = exports(original, original_image)
    bad_kernel, bad_component, demanded, cross_module = [], [], {}, 0
    for binding in report["bindings"]:
        site, target = binding["new_site"], binding["new_target"]
        word, = struct.unpack_from(
            "<Q", candidate, backed_offset(image["segments"], site, 8, len(candidate)))
        if binding["kind"] == "kernel":
            names = shipped_exports.get(binding["target"], [])
            choices = {n for name in names for n in native_by_name.get(name, ())}
            if len(choices) != 1:
                bad_kernel.append({"target": hex(binding["target"]), "names": names,
                                   "candidates": [hex(c) for c in sorted(choices)]})
                continue
            resolved, = choices
            if resolved != target:
                bad_kernel.append({"target": hex(binding["target"]), "names": names,
                                   "emitted": hex(target), "expected": hex(resolved)})
            if word != resolved:
                bad_kernel.append({"site": hex(site), "word": hex(word),
                                   "expected": hex(resolved)})
            for name in names:
                demanded.setdefault(name, set()).add(binding["module"])
        else:
            home = next((name for name in selected
                         if within(spans.get(name, []), binding["target"])), None)
            if home is None:
                bad_component.append({"site": hex(site), "target": hex(binding["target"]),
                                      "module": binding["module"], "why": "target not owned"})
                continue
            if home != binding["module"]:
                cross_module += 1
            elif target != binding["target"] + slide or word != target:
                bad_component.append({"site": hex(site), "why": "slide/word mismatch",
                                      "word": hex(word), "expected": hex(target)})
    kernel_bindings = sum(b["kind"] == "kernel" for b in report["bindings"])
    a.add("A4 pointer table", not bad_kernel and not bad_component,
          f"{kernel_bindings:,} kernel + {len(report['bindings']) - kernel_bindings:,} "
          f"component pointers re-resolved from bytes ({cross_module} of them cross-module), "
          f"{len(demanded)} distinct kernel symbols demanded",
          (bad_kernel[:10] + bad_component[:10]))

    # ---- A5 demands ------------------------------------------------------------
    missing = sorted(name for name in demanded if name not in native_by_name)
    heavy = sorted(((len(v), k) for k, v in demanded.items()), reverse=True)[:6]
    a.add("A5 demands", not missing,
          f"{len(demanded)} symbols demanded, {len(missing)} absent from our kernel; "
          f"heaviest " + ", ".join(f"{k} x{n}" for n, k in heavy[:3]), missing[:20])

    # ---- A6 interfaces ---------------------------------------------------------
    declared = {i: entries.get(i, {}) for i in report.get("kernel_interfaces", [])}
    versions = {i: e.get("CFBundleVersion") for i, e in declared.items()
                if e.get("OSKernelResource") is True}
    banner = banner_of(image, candidate)
    detail = []
    component_deps = 0
    for module in sorted(selected):
        for name, required in (entries.get(module, {}).get("OSBundleLibraries") or {}).items():
            if not name.startswith("com.apple.kpi."):
                # A kext library, not a kernel interface: it has to be prelinked alongside.
                if name in selected:
                    component_deps += 1
                else:
                    detail.append({"module": module, "kext": name,
                                   "why": "required kext not in the closure"})
                continue
            if name not in declared:
                detail.append({"module": module, "interface": name, "why": "not declared"})
            elif name in versions and not satisfies(versions[name], required):
                detail.append({"module": module, "interface": name,
                               "declared": versions[name], "requires": required})
    if banner is None:
        detail.append("no Darwin Kernel Version banner in the image")
    elif "8796.121.2" not in banner:
        detail.append(f"banner is not this tree's build: {banner[:80]}")
    short = ", ".join(f"{k.split('.')[-1]}={v}" for k, v in list(versions.items())[:3])
    a.add("A6 interfaces", not detail,
          f"{len(versions)} kernel interfaces ({short}...), {component_deps} kext-library "
          f"dependencies all inside the closure, banner "
          f"{banner.split(' root:')[0] if banner else '?'}", detail[:10])

    # ---- A7 extents ------------------------------------------------------------
    collisions = []
    for identifier in selected:
        for span in spans.get(identifier, []):
            lo, hi = span["va"] + slide, span["va"] + slide + span["size"]
            for native_segment in native_image["segments"]:
                if not native_segment["size"]:
                    continue
                if lo < native_segment["va"] + native_segment["size"] and native_segment["va"] < hi:
                    collisions.append({"module": identifier, "segment": span["name"],
                                       "native": native_segment["name"]})
    a.add("A7 extents", not collisions,
          f"{sum(len(spans.get(i, [])) for i in selected)} component segments stay clear of "
          f"the kernel", collisions[:10])

    # ---- A8 excused words ------------------------------------------------------
    boundaries = set()
    for module in modules.values():
        try:
            boundaries |= set(exports(original, module))
        except ValueError:
            pass
        for segment in module["segments"]:
            if segment["name"] not in ("__TEXT_EXEC", "__TEXT") or not segment["filesize"]:
                continue
            for index, word in enumerate(words_of(original, original_image["segments"], segment)):
                if is_branch(word):
                    decoded = emit_prelink.pc_relative_target(word, segment["va"] + index * 4)
                    if decoded:
                        boundaries.add(decoded[0])
    ordered = sorted(boundaries)
    suspect, islands = [], {}
    excused_count = 0
    for excused in report.get("not_code_words_excused", []):
        excused_count += 1
        address = int(excused["address"], 16)
        index = bisect.bisect_right(ordered, address) - 1
        gap = address - ordered[index] if index >= 0 else None
        excused["gap_to_previous_code"] = gap
        if gap is not None and gap <= 16:
            suspect.append(excused)
        islands[excused["module"]] = islands.get(excused["module"], 0) + 1
    a.add("A8 excused words", not suspect,
          f"{excused_count} words excused, {len(suspect)} within 16 B of code; islands "
          + ", ".join(f"{k.split('.')[-1]} x{v}"
                      for k, v in sorted(islands.items(), key=lambda kv: -kv[1])[:4]),
          suspect[:10])

    # ---- A9 code ---------------------------------------------------------------
    # Recursive descent, not a branch-target scatter: seeds are the addresses a kernelexport
    # or a module export names, then every instruction is followed linearly until it cannot
    # fall through, and every branch target joins the worklist. Words reached this way are
    # code by construction; a scattershot set of "addresses something branches to" is not,
    # because a data word that decodes as a branch invents its own target (the first version
    # of this check failed on ASCII such as "0710" that decoded as ADR).
    outside, adr_outside, code_words = [], [], 0
    per_module, pool_refs, cross_refs, noise_refs = {}, 0, 0, 0
    # Native kernel segments that are not prelink pools: a reference here is real coupling to
    # this build's layout.
    kernel_only = [s for s in native_image["segments"]
                   if s["size"] and not s["name"].startswith("__PRELINK")
                   and not s["name"].startswith("__PLK") and s["name"] != "__LINKEDIT"]
    pool_spans = [s for s in original_image["segments"]
                  if s["size"] and (s["name"].startswith("__PRELINK")
                                    or s["name"].startswith("__PLK"))]
    all_component_spans = [span for name in spans for span in spans[name]]
    for identifier in sorted(selected):
        module = modules.get(identifier)
        if module is None:
            continue
        visits, pending, module_outside = set(), [], 0
        module_pool = module_cross = module_noise = 0
        try:
            pending.extend(exports(original, module))
        except ValueError:
            pass
        for segment in module["segments"]:
            if segment["name"] in ("__TEXT", "__TEXT_EXEC") and segment["filesize"]:
                pending.append(segment["va"])
        here = spans[identifier]
        code_segments = [s for s in module["segments"]
                         if s["name"] in ("__TEXT_EXEC", "__TEXT") and s["filesize"]]
        window = {}
        for segment in code_segments:
            at = backed_offset(original_image["segments"], segment["va"],
                               segment["filesize"], len(original))
            window[segment["va"]] = (at, segment["filesize"])

        def locate(address):
            for va, (at, length) in window.items():
                if va <= address < va + length:
                    return at, va, length
            return None

        steps = 0
        while pending and steps < 400000:
            address = pending.pop()
            spot = locate(address)
            if spot is None or address in visits:
                continue
            at, base, length = spot
            while True:
                steps += 1
                if address in visits or not (base <= address < base + length):
                    break
                visits.add(address)
                offset = at + (address - base)
                word, = struct.unpack_from("<I", original, offset)
                decoded = emit_prelink.pc_relative_target(word, address)
                outside_module = False
                if decoded is not None:
                    target, page = decoded
                    if page:
                        inside = any((s["va"] & ~4095) <= target <
                                     emit_prelink.align(s["va"] + s["size"], 4096) for s in here)
                    else:
                        inside = within(here, target)
                    if not inside:
                        outside_module = True
                if outside_module:
                    record = {"module": identifier, "address": hex(address),
                              "word": f"{word:08x}", "target": hex(target),
                              "page_relative": page}
                    # Where does it land? A reference into the pool or into another kext moves
                    # with the same slide and stays valid. A reference into a *native kernel*
                    # segment would survive only if our build happened to place that symbol at
                    # the same address, so it is the only outcome that fails the check.
                    if any(lo["va"] <= target < lo["va"] + lo["size"] for lo in kernel_only):
                        record["lands_in"] = "native kernel segment"
                        (outside if is_branch(word) else adr_outside).append(record)
                        module_outside += 1
                    elif any(lo["va"] <= target < lo["va"] + lo["size"]
                             for lo in all_component_spans):
                        module_cross += 1
                    elif any(lo["va"] <= target < lo["va"] + lo["size"] for lo in pool_spans):
                        module_pool += 1
                    else:
                        module_noise += 1
                if is_branch(word) and decoded is not None and not outside_module:
                    pending.append(decoded[0])
                if is_terminator(word):
                    break
                address += 4
        code_words += len(visits)
        pool_refs += module_pool
        cross_refs += module_cross
        noise_refs += module_noise
        if module_outside:
            per_module[identifier] = module_outside
    a.add("A9 code", not outside and not adr_outside,
          f"{code_words:,} code words reached by recursive descent: {len(outside)} branch(es) "
          f"and {len(adr_outside)} ADR/ADRP decode(s) leave their own module into a native "
          f"kernel segment; the rest leave it the harmless way ({cross_refs:,} into other "
          f"kexts, {pool_refs:,} into the pools, {noise_refs:,} into nothing = decoder noise)",
          outside[:20] + adr_outside[:5])

    # ---- A10 early security initializer ---------------------------------------
    carriers = [ident for ident, entry in entries.items()
                if "_NativePrelinkEarlySecurityInit" in entry]
    if not carriers:
        a.add("A10 early security initializer", None,
              "no component carries _NativePrelinkEarlySecurityInit; "
              "the kernel hook stays idle on this candidate")
    else:
        detail = []
        if len(carriers) > 1:
            detail.append(f"{len(carriers)} components carry an initializer: {carriers}")
        identifier = carriers[0]
        value = entries[identifier]["_NativePrelinkEarlySecurityInit"]
        if identifier not in selected:
            detail.append(f"{identifier} is not part of the emitted closure")
        if shipped_entries.get(identifier, {}).get("AppleSecurityExtension") is not True:
            detail.append(f"{identifier} does not declare AppleSecurityExtension")
        module = modules.get(identifier)
        if module is None:
            detail.append(f"{identifier} has no parsable Mach-O in the shipped collection")
        else:
            text_exec = next((seg for seg in module["segments"] if seg["name"] == "__TEXT_EXEC"), None)
            if text_exec is None:
                detail.append(f"{identifier} has no __TEXT_EXEC segment")
            unslid = value - slide
            if value % 4:
                detail.append(f"initializer {value:#x} is not 4-byte aligned")
            if text_exec is not None and not (text_exec["va"] <= unslid
                                              and unslid + 4 <= text_exec["va"] + text_exec["filesize"]):
                detail.append(f"initializer {value:#x} (unslid {unslid:#x}) is outside "
                              f"{identifier} __TEXT_EXEC {text_exec['va']:#x}+{text_exec['filesize']:#x}")
            else:
                try:
                    emitted = struct.unpack_from("<I", candidate,
                                                 backed_offset(image["segments"], value, 4, len(candidate)))[0]
                    shipped = struct.unpack_from("<I", original, backed_offset(
                        original_image["segments"], unslid, 4, len(original)))[0]
                except ValueError as error:
                    detail.append(f"cannot read the initializer word: {error}")
                else:
                    if emitted != shipped:
                        detail.append(f"emitted word {emitted:#08x} differs from the shipped "
                                      f"word {shipped:#08x}; the module was not copied verbatim")
                    if not is_prologue_word(emitted):
                        detail.append(f"the target word {emitted:#08x} is not a function prologue")
                    prologue = f"{emitted:#010x}"
        a.add("A10 early security initializer", not detail,
              (f"{identifier}: original {value - slide:#x} -> emitted {value:#x}, "
               f"verbatim word {prologue if not detail else 'n/a'}")
              if not detail else "; ".join(detail),
              detail)

    return {
        "candidate": str(candidate_path),
        "candidate_sha256": hashlib.sha256(candidate).hexdigest(),
        "candidate_bytes": len(candidate),
        "kernel": str(kernel_path),
        "kernel_sha256": digest,
        "prelinked": str(original_path),
        "prelinked_sha256": hashlib.sha256(original).hexdigest(),
        "slide": slide,
        "components": report["components"],
        "codeless_components": report["codeless_components"],
        "unparsable_modules": unparsable,
        "kernel_symbols_demanded": sorted(demanded),
        "interface_versions": versions,
        "kernel_banner": banner,
        "checks": a.checks,
        "passed": sum(c["result"] == "PASS" for c in a.checks),
        "failed": a.failed,
        "info": sum(c["result"] == "INFO" for c in a.checks),
        "code_outside_branches": outside,
        "code_outside_adr": adr_outside,
        "code_outside_per_module": per_module,
        "qualified": {
            "symbol_level": a.failed == 0,
            "layout_level": False,
            "runtime_level": False,
            "note": ("A4-A6 prove the image names and addresses exactly what this kernel "
                     "exports at the version it built; no byte-level check can prove struct "
                     "layout parity or a function reached only through a pointer, and "
                     "nothing here loads the image."),
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--candidate", type=Path,
                    default=ROOT / "builds" / "xnu-prelink" / "onyx-candidate-03.macho")
    ap.add_argument("--report", type=Path, default=None)
    ap.add_argument("--kernel", type=Path,
                    default=ROOT / "builds" / "RELEASE_ARM64_BCM2837" / "mach.release.bcm2837")
    ap.add_argument("--prelinked", type=Path, default=Path("/tmp/rebase/kc-20F75.thin"))
    ap.add_argument("--profile", type=Path,
                    default=ROOT / "profiles" / "os" / "ios-16.5.1-20F75" / "profile.toml")
    ap.add_argument("--output", type=Path,
                    default=ROOT / "docs" / "inputs" / "prelink-audit.json")
    args = ap.parse_args()

    summary = audit(args.candidate, args.kernel, args.prelinked,
                    args.report or args.candidate.with_suffix(".json"),
                    tomllib.loads(args.profile.read_text()))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, indent=2) + "\n")

    for check in summary["checks"]:
        print(f"[{check['result']}] {check['check']}: {check['summary']}")
        for line in check["detail"][:3]:
            print(f"        {line}")
    print(f"\n{summary['passed']} pass / {summary['failed']} fail / {summary['info']} info "
          f"-> {args.output}")
    if summary["failed"]:
        print("candidate is NOT symbol-level qualified")
        return 1
    print("symbol-level qualified; layout and runtime still unverified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
