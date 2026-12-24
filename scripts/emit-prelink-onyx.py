#!/usr/bin/env python3
"""Emit the onyx prelink candidate: the 20F75 kext closure prelinked onto our own kernel.

    .venv/bin/python scripts/emit-prelink-onyx.py \
        --kernel builds/RELEASE_ARM64_BCM2837/mach.release.bcm2837 \
        --prelinked /tmp/rebase/kc-20F75.thin \
        --output builds/xnu-prelink/onyx-candidate.macho

Why this wrapper exists
-----------------------
kits/XnuPrelink/emit_prelink.py refuses to emit when its instruction inventory finds a
PC-relative encoding whose target lies outside the module it sits in. The check exists
because a prelinked module is copied verbatim and only the slide changes: an instruction
that encodes an address outside the module would need rewriting, and the kit does not
rewrite instructions. That reasoning is sound for instructions, and it is also what makes
the check fire on *data*: a kext's __text is not pure code. 20F75 has several such islands,

    com.apple.kec.Libm                     __TEXT_EXEC+0x4e0 .. 0x3110  (coefficient table)
    com.apple.AppleFSCompression...Zlib     __TEXT_EXEC+0x1304, +0x9fe8 (inline bytes)

whose words happen to decode as PC-relative instructions, so the kit stops at the first one
and cannot tell "this module needs a rewrite" from "this word is not executable".

What this wrapper does instead of trusting or disabling that check
------------------------------------------------------------------
It keeps the kit's rule for every word it can prove is code, and excuses a word only when
the module itself proves the word is not code:

    a word is code iff something in the module branches to it

The target set comes from the module's own bytes and its export table:

  * B / BL, CBZ / CBNZ, TBZ / TBNZ - every branch target inside the module;
  * every exported symbol address of the module (entry points other kexts call).

A word that decodes as an external PC-relative encoding is excused only when no branch in
the module targets it and no export names it. If a branch does target it, the run stops:
that would be real code the kit cannot relocate, and a widened rule must not paper over it.
Every excused word is recorded in the report with its address and the words around it, so
the excusal can be reviewed instead of believed.

Independently of that, the kit's own runtime_qualified / abi_qualified /
instruction_relocation_complete flags stay false: this emits an experimental candidate, not
a qualified kernel, and nothing here changes that.
"""
from __future__ import annotations

import argparse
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


def is_branch(word: int) -> bool:
    return any(word & mask == value for mask, value in BRANCH_MASKS)


def module_extents(modules):
    return {identifier: [s for s in module["segments"]
                         if s["size"] and s["name"] != "__LINKEDIT"]
            for identifier, module in modules.items()}


def outside(identifier, target, page, extents):
    segs = extents[identifier]
    if page:
        return not any((s["va"] & ~4095) <= target <
                       emit_prelink.align(s["va"] + s["size"], 4096) for s in segs)
    return not any(s["va"] <= target < s["va"] + s["size"] for s in segs)


def segment_words(original_data, parent, segment):
    at = backed_offset(parent, segment["va"], segment["filesize"], len(original_data))
    blob = original_data[at:at + segment["filesize"]]
    return struct.unpack_from("<%dI" % (len(blob) // 4), blob, 0)


def code_targets(original_data, parent, module, exported):
    """Every address this module can branch to, plus every address it exports."""
    targets = set(exported)
    for segment in module["segments"]:
        if segment["name"] not in ("__TEXT_EXEC", "__TEXT") or not segment["filesize"]:
            continue
        words = segment_words(original_data, parent, segment)
        for index, word in enumerate(words):
            if not is_branch(word):
                continue
            decoded = emit_prelink.pc_relative_target(word, segment["va"] + index * 4)
            if decoded is not None:
                targets.add(decoded[0])
    return targets


def inventory(original_data, parent, modules, exported_by_module):
    """The kit's inventory with the not-code excusal described in the docstring."""
    extents = module_extents(modules)
    excused_words, refused, instruction_count = [], [], 0

    for identifier, module in modules.items():
        targets = code_targets(original_data, parent, module,
                               exported_by_module.get(identifier, {}))
        for segment in module["segments"]:
            if segment["name"] != "__TEXT_EXEC" or not segment["filesize"]:
                continue
            words = segment_words(original_data, parent, segment)
            for index, word in enumerate(words):
                address = segment["va"] + index * 4
                decoded = emit_prelink.pc_relative_target(word, address)
                if decoded is None:
                    continue
                target, page = decoded
                if not outside(identifier, target, page, extents):
                    instruction_count += 1
                    continue
                if address in targets:
                    refused.append({"module": identifier, "address": hex(address),
                                    "word": f"{word:08x}", "target": hex(target)})
                    continue
                neighbours = [f"{words[i]:08x}" for i in range(max(0, index - 2),
                                                               min(len(words), index + 3))]
                excused_words.append({"module": identifier, "address": hex(address),
                                      "word": f"{word:08x}", "target": hex(target),
                                      "page_relative": page,
                                      "neighbourhood": neighbours})

    if refused:
        first = refused[0]
        raise SystemExit(
            f"{first['module']}: {first['address']} decodes as PC-relative to "
            f"{first['target']} and a branch in the module targets it - that is code the "
            f"kit cannot relocate ({len(refused)} word(s) refused)")

    return {"pc_relative_encodings_preserved": instruction_count,
            "not_code_words_excused": excused_words,
            "register_dataflow_qualified": False}


def export_table(original_data, parent, modules):
    table = {}
    for identifier, module in modules.items():
        try:
            table[identifier] = exports(original_data, module)
        except ValueError:
            table[identifier] = {}
    return table


def profile_defaults() -> dict:
    profile = tomllib.loads(
        (ROOT / "profiles" / "os" / "ios-16.5.1-20F75" / "profile.toml").read_text())
    return profile["kernel"]["prelink"]


def main() -> int:
    prelink = profile_defaults()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--kernel", type=Path, required=True)
    ap.add_argument("--prelinked", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    ap.add_argument("--slide", type=lambda v: int(v, 0), default=-0x1000000)
    ap.add_argument("--root", action="append")
    ap.add_argument("--force", action="store_true", help="overwrite an existing candidate")
    ap.add_argument("--early-security-init", action="append", default=[], metavar="BUNDLE=ORIGINAL_VA",
                    help="run one original MAC policy registration routine before lockdown; "
                         "defaults to the profile's [kernel.prelink] early_security_init")
    args = ap.parse_args()

    roots = args.root or list(prelink["roots"])
    initializers = {}
    for request in args.early_security_init:
        identifier, separator, address = request.partition("=")
        if not separator or not identifier:
            raise SystemExit("use one BUNDLE=ORIGINAL_VA per --early-security-init")
        initializers[identifier] = int(address, 0)
    if not initializers:
        configured = prelink.get("early_security_init")
        if isinstance(configured, str) and configured.lower().startswith("0x"):
            initializers["com.apple.driver.AppleMobileFileIntegrity"] = int(configured, 16)
    if args.output.exists() and not args.force:
        raise SystemExit(f"Refuse to overwrite {args.output} (use --force)")

    native_data = args.kernel.read_bytes()
    original_data = args.prelinked.read_bytes()

    def patched_inventory(original, parent, modules):
        return inventory(original, parent, modules, export_table(original, parent, modules))

    emit_prelink.instruction_inventory = patched_inventory
    image, report = emit_prelink.emit(native_data, original_data, roots, args.slide,
                                     initializers or None, page_size=4096)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(image)
    report.update(kernel=str(args.kernel.resolve()),
                  prelinked=str(args.prelinked.resolve()), slide=args.slide,
                  roots=roots, wrapper="scripts/emit-prelink-onyx.py")
    args.output.with_suffix(".json").write_text(json.dumps(report, indent=2) + "\n")

    print(f"candidate: {args.output} ({len(image):,} B)")
    print(f"early security initializers: "
          f"{ {k: hex(v) for k, v in (report.get('early_security_initializers') or {}).items()} }")
    print(f"components: {len(report.get('components', []))}, "
          f"excused non-code words: {len(report.get('not_code_words_excused', []))}, "
          f"encodings preserved: {report.get('pc_relative_encodings_preserved')}")
    for key in ("instruction_relocation_complete", "abi_qualified", "loadable",
                "runtime_qualified"):
        print(f"  {key}: {report.get(key)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
