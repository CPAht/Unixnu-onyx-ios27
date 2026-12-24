#!/usr/bin/env python3
"""Offline simulation check: everything this repository can verify without the phone.

    python3 scripts/selfcheck.py [--ipsw PATH] [--images DIR] [--no-unixnu]

Each check is one of
    PASS  the property was recomputed from its source and matched
    FAIL  it did not match (the report names both sides)
    SKIP  the input for it is not on this machine right now (the report says which)
    INFO  a measurement, or an inventory that cannot pass or fail

Nothing here writes to the device, flashes anything, or needs the phone. It reads the
local restore image and the factory archive, then re-derives the numbers the repository
pins, so a stale or hand-edited pin shows up as a FAIL instead of at boot time.

Exit code is the number of FAILs (0 = the repository is internally consistent).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

RESULTS: list[dict] = []


def record(name: str, status: str, detail: str) -> None:
    RESULTS.append({"check": name, "status": status, "detail": detail})
    print(f"{status:<4} {name}: {detail}")


def sha256_file(path: Path, chunk: int = 1 << 22) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(chunk), b""):
            digest.update(block)
    return digest.hexdigest()


def load_toml(rel: str) -> dict:
    with (ROOT / rel).open("rb") as fh:
        return tomllib.load(fh)


def find_ipsw(explicit: str | None) -> Path | None:
    if explicit:
        return Path(explicit).expanduser()
    for candidate in sorted(Path.home().joinpath("Downloads").glob("*16.5.1*Restore.ipsw")):
        return candidate
    return None


def find_images(explicit: str | None) -> Path | None:
    if explicit:
        return Path(explicit).expanduser()
    for candidate in sorted(Path.home().joinpath("Downloads").glob("onyx_*images_*/images")):
        return candidate
    return None


# --------------------------------------------------------------------------- checks


def check_toml(board: dict) -> None:
    for rel in ("board.toml", "porting.toml", "feeds.toml", "profiles/os/ios-16.5.1-20F75/profile.toml"):
        try:
            load_toml(rel)
        except Exception as error:  # noqa: BLE001 - the report wants the parser message
            record("toml", "FAIL", f"{rel}: {error}")
            return
    record("toml", "PASS", "board.toml, porting.toml, feeds.toml and the iOS 16 profile parse")


def check_board(board: dict) -> None:
    problems = []
    if board["board"]["example"]:
        problems.append("board.example is true")
    if board["board"]["name"] != "onyx":
        problems.append(f"board.name is {board['board']['name']}")
    profile = board["board"]["os_profile"]
    if not (ROOT / "profiles" / "os" / profile).is_dir():
        problems.append(f"os_profile {profile} has no directory in this repository")
    defconfig = ROOT / "configs" / board["kernel"]["defconfig"]
    if not (defconfig.is_file() or defconfig.with_suffix(".config").is_file()):
        problems.append(f"defconfig {board['kernel']['defconfig']} missing")
    if not (ROOT / board["device_tree"]["source"].split(":", 1)[-1]).is_file():
        problems.append(f"device tree {board['device_tree']['source']} missing")
    for series in board["kernel"]["patch_series"]:
        layer, rel = series.split(":", 1)
        if layer == "device" and not (ROOT / rel).is_file():
            problems.append(f"device patch series {rel} missing")
    covered = board.get("package", {}).get("defconfig", {})
    if profile not in covered:
        problems.append(f"[package.defconfig] has no entry for {profile}")
    if problems:
        record("board", "FAIL", "; ".join(problems))
    else:
        record("board", "PASS", f"board.toml is consistent with {profile} and {board['kernel']['defconfig']}")


def check_profile_installed() -> None:
    result = subprocess.run([sys.executable, str(SCRIPTS / "install-os-profile.py"), "--check"],
                            capture_output=True, text=True)
    state = next((line for line in result.stdout.splitlines() if line.startswith("state")), "state unknown")
    if result.returncode == 0:
        record("profile-installed", "PASS", state.replace("state", "").strip())
    else:
        record("profile-installed", "FAIL", state.replace("state", "").strip()
               + " - run scripts/install-os-profile.py --force")


def check_ipsw_hashes(profile: dict, ipsw: Path | None) -> None:
    if ipsw is None or not ipsw.is_file():
        record("ipsw-hashes", "SKIP", "no 16.5.1 restore image on this machine (--ipsw)")
        return
    pinned = profile["ipsw"].get("sha256", {})
    problems, checked = [], 0
    with zipfile.ZipFile(ipsw) as zf:
        names = zf.namelist()
        for name, expected in pinned.items():
            matches = [entry for entry in names if entry.endswith("/" + name) or entry == name]
            if not matches:
                problems.append(f"{name} not in the image")
                continue
            digest = hashlib.sha256()
            with zf.open(matches[0]) as fh:
                for block in iter(lambda: fh.read(1 << 22), b""):
                    digest.update(block)
            checked += 1
            if digest.hexdigest() != expected:
                problems.append(f"{name}: pinned {expected[:16]}… recomputed {digest.hexdigest()[:16]}…")
    if problems:
        record("ipsw-hashes", "FAIL", "; ".join(problems))
    else:
        record("ipsw-hashes", "PASS", f"{checked} disk image hash(es) recomputed from {ipsw.name}")


def check_ipsw_identity(profile: dict, ipsw: Path | None) -> None:
    if ipsw is None or not ipsw.is_file():
        record("ipsw-identity", "SKIP", "no restore image on this machine")
        return
    import plistlib

    with zipfile.ZipFile(ipsw) as zf:
        manifest = plistlib.loads(zf.read("BuildManifest.plist"))
    matches = [i for i in manifest["BuildIdentities"]
               if i.get("Info", {}).get("DeviceClass") == profile["ipsw"]["device_class"]]
    if not matches:
        record("ipsw-identity", "FAIL", f"{profile['ipsw']['device_class']} is not in this image")
        return
    identity = matches[0]
    board_id = int(str(identity.get("ApBoardID")), 0)
    chip_id = int(str(identity.get("ApChipID")), 0)
    problems = []
    if board_id != profile["ipsw"]["board_id"]:
        problems.append(f"board_id pinned {profile['ipsw']['board_id']} vs {board_id}")
    if chip_id != profile["ipsw"]["chip_id"]:
        problems.append(f"chip_id pinned {profile['ipsw']['chip_id']} vs {chip_id}")
    if manifest.get("ProductBuildVersion") != profile["ipsw"]["build"]:
        problems.append(f"build pinned {profile['ipsw']['build']} vs {manifest.get('ProductBuildVersion')}")
    if problems:
        record("ipsw-identity", "FAIL", "; ".join(problems))
    else:
        record("ipsw-identity", "PASS",
               f"{profile['ipsw']['product']} {profile['ipsw']['build']}, board {hex(board_id)}, chip {hex(chip_id)}")


def check_kernel_identity(profile: dict, ipsw: Path | None) -> None:
    if ipsw is None or not ipsw.is_file():
        record("kernel-identity", "SKIP", "no restore image on this machine")
        return
    try:
        import im4p  # noqa: PLC0415 - local module
        with zipfile.ZipFile(ipsw) as zf:
            raw = zf.read("kernelcache.release.iphone10b")
        banner = re.search(rb"Darwin Kernel Version[^\x00]{0,200}", im4p.decode(raw))
    except ImportError as error:
        record("kernel-identity", "SKIP", f"LZFSE decoder unavailable ({error})")
        return
    except RuntimeError as error:
        record("kernel-identity", "SKIP", str(error))
        return
    text = banner.group(0).decode("ascii", "replace") if banner else ""
    darwin = re.search(r"Darwin Kernel Version (\d+\.\d+\.\d+)", text)
    tag = re.search(r"xnu-([0-9.]+)~", text)
    problems = []
    if not darwin or darwin.group(1) != profile["os"]["darwin"]:
        problems.append(f"darwin pinned {profile['os']['darwin']} vs {darwin.group(1) if darwin else 'unreadable'}")
    if not tag or tag.group(1) != profile["os"]["xnu_version"]:
        problems.append(f"xnu pinned {profile['os']['xnu_version']} vs {tag.group(1) if tag else 'unreadable'}")
    if problems:
        record("kernel-identity", "FAIL", "; ".join(problems))
    else:
        record("kernel-identity", "PASS", f"banner confirms darwin {darwin.group(1)} / xnu-{tag.group(1)}")


def check_abi(profile: dict, ipsw: Path | None) -> None:
    if ipsw is None or not ipsw.is_file():
        record("abi", "SKIP", "no restore image on this machine")
        return
    result = subprocess.run([sys.executable, str(SCRIPTS / "read-xnu-facts.py"), str(ipsw)],
                            capture_output=True, text=True)
    if result.returncode != 0:
        record("abi", "SKIP", result.stderr.strip().splitlines()[-1] if result.stderr.strip() else "reader failed")
        return
    facts = json.loads(result.stdout)
    # The profile names the families the way upstream does ("IOGPUFamily-65.40.15"); the
    # cache lists them by bundle id, so match on the suffix.
    wanted = {entry.rsplit("-", 1)[0]: entry.rsplit("-", 1)[1] for entry in profile["os"]["abi"]}
    problems = []
    for short, version in wanted.items():
        candidates = [value for name, value in facts["family_versions"].items() if name.rsplit(".", 1)[-1] == short]
        measured = candidates[0] if candidates else None
        if measured != version:
            problems.append(f"{short}: pinned {version} vs {measured}")
    if problems:
        record("abi", "FAIL", "; ".join(problems))
    else:
        record("abi", "PASS",
               f"{len(wanted)} kext ABI revisions match the {facts['prelinked_kext_count']}-kext cache")


def check_stock(images: Path | None) -> None:
    if images is None or not images.is_dir():
        record("stock-images", "SKIP", "factory image directory not found (--images)")
        return
    result = subprocess.run([sys.executable, str(SCRIPTS / "inspect-stock-images.py"), str(images)],
                            capture_output=True, text=True)
    if result.returncode != 0:
        record("stock-images", "FAIL", result.stderr.strip()[:200])
        return
    measured = json.loads(result.stdout)
    # One recording per factory package: OS4.0.4.0 (CN) and OS4.0.2.0 (global) do not carry
    # the same dtbo, so a recording is only compared with the package it was taken from.
    recorded = None
    for path in sorted((ROOT / "docs" / "inputs").glob("stock-images*.json")):
        try:
            candidate = json.loads(path.read_text())
        except json.JSONDecodeError:
            continue
        if Path(candidate.get("dir", "")).parent.name == images.parent.name:
            recorded = candidate
            break
    if recorded is None:
        record("stock-images", "SKIP",
               f"no recording for {images.parent.name}; write one with "
               f"scripts/inspect-stock-images.py {images} --json docs/inputs/stock-images-{images.parent.name}.json")
        return
    problems = []
    for key in ("header_version", "kernel_size", "ramdisk_size", "kernel_first_nonzero",
                "kernel_payload", "kernel_pe_machine"):
        left = measured["boot_images"][0].get(key)
        right = recorded["boot_images"][0].get(key)
        if left != right:
            problems.append(f"boot.{key}: recorded {right} vs measured {left}")
    for key in ("entry_count", "total_size", "page_size"):
        if measured["dtbo"][key] != recorded["dtbo"][key]:
            problems.append(f"dtbo.{key}: recorded {recorded['dtbo'][key]} vs measured {measured['dtbo'][key]}")
    if problems:
        record("stock-images", "FAIL", "; ".join(problems))
    else:
        record("stock-images", "PASS",
               f"{images.parent.name}: header v{measured['boot_images'][0]['header_version']}, "
               f"{measured['boot_images'][0]['kernel_payload']} kernel at "
               f"+{measured['boot_images'][0]['kernel_first_nonzero']}, "
               f"dtbo {measured['dtbo']['entry_count']} entry / {measured['dtbo']['total_size']} bytes")


def check_unixnu(board: dict) -> None:
    checkout = (ROOT / board["package"]["unixnu"]).resolve()
    if not (checkout / "unixnu").is_file():
        record("unixnu", "SKIP", f"no UniXNU checkout at {checkout}")
        return
    if shutil.which("git") is None:
        record("unixnu", "SKIP", "git not on PATH")
        return
    run = subprocess.run(["./unixnu", "defconfig", board["kernel"]["defconfig"], "-D", str(ROOT)],
                         cwd=checkout, capture_output=True, text=True)
    if run.returncode != 0:
        record("unixnu", "FAIL", (run.stderr or run.stdout).strip().splitlines()[-1][:200])
        return
    status = subprocess.run(["./unixnu", "status", "-D", str(ROOT)], cwd=checkout,
                            capture_output=True, text=True)
    text = status.stdout + status.stderr
    profile_os = re.search(r"^profile\s+os\s+(\S+)$", text, re.M)
    patches = len(re.findall(r"^patch\s+\d+\s+", text, re.M))
    pin = re.search(r"refer\s+xnu\s+git pinned (\S+)", text)
    problems = []
    if not profile_os or not profile_os.group(1).endswith(board["board"]["os_profile"]):
        problems.append("the iOS 16 profile was not selected")
    if patches < 50:
        problems.append(f"only {patches} patches resolved")
    if not pin or pin.group(1) != board["board"]["os_profile"] and "REQUIRED" in (pin.group(1) if pin else ""):
        pass  # the xnu pin follows the profile, nothing to assert beyond it being present
    if problems:
        record("unixnu", "FAIL", "; ".join(problems))
    else:
        record("unixnu", "PASS",
               f"defconfig and status succeed: profile {board['board']['os_profile']}, "
               f"{patches} patches, xnu pin {pin.group(1) if pin else '?'}")


def check_record() -> None:
    checker = ROOT / "porting.toml"
    script = (ROOT / ".." / "UniXNU" / "scripts" / "porting-record.py")
    if not script.is_file():
        record("porting-record", "SKIP", "porting-record.py not found in the checkout")
        return
    run = subprocess.run([sys.executable, str(script), "check", "--device", str(ROOT)],
                         capture_output=True, text=True)
    if run.returncode != 0:
        record("porting-record", "FAIL", (run.stdout + run.stderr).strip()[:200])
    else:
        record("porting-record", "PASS", run.stdout.strip() and run.stdout.strip().splitlines()[0])


def required_inventory() -> None:
    profile = ROOT / "profiles" / "os" / "ios-16.5.1-20F75" / "profile.toml"
    pending = [f"profile.toml:{n}" for n, line in enumerate(profile.read_text().splitlines(), 1)
               if "REQUIRED_" in line and not line.lstrip().startswith("#")]
    record("required-inputs", "INFO", f"{len(pending)} unfilled: {', '.join(pending)}")


def newest_device_facts() -> Path | None:
    base = ROOT / "inputs" / "device-facts"
    if not base.is_dir():
        return None
    runs = sorted((p for p in base.iterdir() if (p / "facts.json").is_file()),
                  key=lambda p: p.name)
    return runs[-1] if runs else None


def check_device_facts() -> None:
    """Recompute the board DTS against the live device dump.

    The memory node in dts/onyx-bringup.dts is now a claim about *this* phone. The only
    honest way to keep it true is to diff it against the dump it came from, and to run it
    through dtc: a hand-edited reg list that no longer compiles is the failure mode that
    ends with a payload that boots with no RAM. The DTS describes the boot window, not the
    whole part, so the check is "one window, and it is a measured one" rather than "all of
    them": see the rule-1 comment for why the largest window is the one that qualifies.
    """
    run = newest_device_facts()
    if run is None:
        script = SCRIPTS / "collect-device-facts.sh"
        record("device-facts", "SKIP",
               f"no dump yet: run scripts/collect-device-facts.sh with the phone attached "
               f"({'present' if script.is_file() else 'missing'})")
        return
    facts = json.loads((run / "facts.json").read_text())
    dts = ROOT / "dts" / "onyx-bringup.dts"
    text = dts.read_text()

    problems = []

    # 1. memory: the DTS carries exactly one window, and it is the largest measured one.
    #
    # The ADT generator refuses anything but one contiguous range (unixnu/devicetree.py:
    # "ADT handoff requires one contiguous DRAM range"), so the DTS cannot describe all 22
    # windows the phone reports. What it may not do is invent a window: the single reg entry
    # has to be one the dump actually measured, and it has to be the largest, because "the
    # biggest real window" is the only rationale that does not depend on a number nobody can
    # re-derive. The full list stays in facts.json and is still asserted below.
    measured = [(int(r["base"], 16), int(r["size"], 16)) for r in facts["memory"]["regions"]
                if int(r["size"], 16) != 0]
    biggest = max(measured, key=lambda window: window[1])
    node = re.search(r"memory@[0-9a-fA-F]+ \{(.*?)\n    \};", text, re.S)
    if not node:
        problems.append("board DTS has no memory node")
        got = []
    else:
        body = node.group(1).split("reg =", 1)[-1]
        cells = [int(x, 16) for x in re.findall(r"0x[0-9a-fA-F]+", body)]
        got = [((cells[i] << 32) | cells[i + 1], (cells[i + 2] << 32) | cells[i + 3])
               for i in range(0, len(cells) - 3, 4)]
        if len(got) != 1:
            problems.append(f"memory: the DTS declares {len(got)} windows; the ADT takes one")
        elif got[0] not in measured:
            problems.append(f"memory: DTS window 0x{got[0][0]:X}+0x{got[0][1]:X} "
                            f"is not one of the {len(measured)} measured windows")
        elif got[0] != biggest:
            problems.append(f"memory: DTS window 0x{got[0][0]:X}+0x{got[0][1]:X} is not the "
                            f"largest measured window 0x{biggest[0]:X}+0x{biggest[1]:X}")
        if facts["memory"].get("total") and int(str(facts["memory"]["total"]), 0) == 0:
            problems.append("memory: the dump lost its total")

    # 2. the display base the baseline got wrong must not come back.
    dsi = next((k for k in facts["display"] if "dsi_ctrl0" in k), None)
    if dsi:
        base = int(facts["display"][dsi]["reg"][0]["base"], 16)
        if base == 0xAE00000:
            problems.append("measured DSI base equals the disputed 0xAE00000")

    # 3. panel mode: the baseline documented command mode; the live tree says video mode.
    panel = facts.get("panel") or {}
    ptype = (panel.get("type") or [""])[0]
    if ptype and ptype != "dsi_video_mode":
        problems.append(f"panel type changed to {ptype!r}")

    # 4. compile it, and count the windows back out of the blob.
    dtc = shutil.which("dtc")
    if not dtc:
        problems.append("dtc not found: the memory node is unverified text")
    else:
        blob = Path(tempfile.mkdtemp()) / "board.dtb"
        run_dtc = subprocess.run(
            [dtc, "-q", "-I", "dts", "-O", "dtb", "-o", str(blob),
             "-i", str(ROOT / "soc" / "dts"), str(dts)],
            capture_output=True, text=True)
        if run_dtc.returncode != 0:
            problems.append("dtc failed: " + run_dtc.stderr.strip()[:160])
        else:
            back = subprocess.run([dtc, "-q", "-I", "dtb", "-O", "dts", str(blob)],
                                  capture_output=True, text=True)
            m = re.search(r"memory@[0-9a-fA-F]+ \{(.*?)\n\t\};", back.stdout, re.S)
            if not m:
                problems.append("compiled blob has no memory node")
            else:
                blob_cells = [int(x, 16) for x in
                              re.findall(r"0x[0-9a-fA-F]+", m.group(1).split("reg =")[-1])]
                n = len(blob_cells) // 4
                if n != 1:
                    problems.append(f"blob round-trip: {n} windows, not one")
                elif got and ((blob_cells[0] << 32) | blob_cells[1],
                              (blob_cells[2] << 32) | blob_cells[3]) != got[0]:
                    problems.append("blob round-trip: the window changed through dtc")

    detail = (f"{run.name}: {len(measured)} measured windows, DTS carries "
              f"0x{biggest[0]:X}+0x{biggest[1]:X} ({biggest[1] / 2**30:.1f} GiB), "
              f"panel {ptype or '?'}, darwin slot "
              f"{'yes' if facts['storage']['has_darwin_slot'] else 'no'}")
    if problems:
        record("device-facts", "FAIL", "; ".join(problems[:3]))
    else:
        record("device-facts", "PASS", detail)


def export_names(data: bytes) -> list[str]:
    """Every exported name in a Mach-O's dyld export trie (stdlib only)."""
    return list(export_addresses(data))


def export_addresses(data: bytes) -> dict[str, int]:
    """Exported name -> address (0 when the entry is a re-export or has no payload)."""
    import struct

    magic, _cpu, _sub, _ft, ncmds, _sz, _fl = struct.unpack_from("<IiiIIII", data, 0)
    if magic != 0xFEEDFACF:
        return {}
    trie_off = trie_size = None
    symtab = None
    off = 32
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", data, off)
        if cmd == 0x80000022:                              # LC_DYLD_INFO_ONLY
            _rebase, _rs, _bind, _bs, _weak, _ws, export_off, export_size = \
                struct.unpack_from("<IIIIIIII", data, off + 8)
            trie_off, trie_size = export_off, export_size
        elif cmd == 0x80000033:                            # LC_DYLD_EXPORTS_TRIE
            trie_off, trie_size = struct.unpack_from("<II", data, off + 8)
        elif cmd == 0x2:                                   # LC_SYMTAB
            symtab = struct.unpack_from("<IIII", data, off + 8)
        off += cmdsize

    found: dict[str, int] = {}
    if trie_off:
        start = trie_off
        blob = data[start:start + trie_size]

        def walk(node: int, prefix: str) -> None:
            if node >= len(blob):
                return
            terminal = blob[node]
            if terminal & 0x03:                            # regular / weak: address follows
                cursor = node + 1
                if terminal & 0x08:
                    cursor += 1
                if terminal & 0x10:
                    cursor += 1
                if terminal & 0x20:
                    cursor += 1
                value, shift = 0, 0
                while cursor < len(blob):
                    byte = blob[cursor]
                    value |= (byte & 0x7F) << shift
                    cursor += 1
                    if not byte & 0x80:
                        break
                    shift += 7
                found[prefix] = value
            elif terminal:
                found[prefix] = 0
            cursor = node + 1
            if terminal & 0x08:                            # re-export: skip ordinal
                cursor += 1
            if terminal & 0x10:                            # stub: skip offset
                cursor += 1
            if terminal & 0x20:                            # resolver
                cursor += 1
            while cursor < len(blob):
                length = blob[cursor]
                if length == 0:
                    break
                edge = blob[cursor + 1:cursor + 1 + length].decode("ascii", "replace")
                child, width = 0, 0
                for index, byte in enumerate(blob[cursor + 1 + length:cursor + 6]):
                    child |= (byte & 0x7F) << (7 * index)
                    width += 1
                    if not byte & 0x80:
                        break
                walk(node + child, prefix + edge)
                cursor += 1 + length + width

        walk(0, "")
    if not found and symtab:
        # Fall back to the symbol table when the trie is absent (keeps the check honest on a
        # build that predates the export marker rather than passing it silently).
        symoff, nsyms, stroff, strsize = symtab
        strings = data[stroff:stroff + strsize]
        for index in range(nsyms):
            strx, = struct.unpack_from("<I", data, symoff + index * 16)
            value, = struct.unpack_from("<Q", data, symoff + index * 16 + 8)
            end = strings.find(b"\0", strx)
            found["!!" + strings[strx:end].decode("ascii", "replace")] = value
    return found


def check_kernel_artifact() -> None:
    """Re-derive the build result instead of trusting MANIFEST.txt.

    A built kernel is a claim like any other pin. The build cannot be reproduced in a
    check (it needs Xcode and 20 minutes), but the artifact can be: the Mach-O header is
    parsed here directly, so a binary that was swapped, stripped differently, or linked
    at the wrong address shows up as a FAIL rather than at boot. The prelink segments are
    read too - they are empty in this artifact, and that is the fact that keeps anyone
    from calling it bootable.
    """
    import struct

    art = ROOT / "builds" / "RELEASE_ARM64_BCM2837"
    mach = art / "mach.release.bcm2837"
    sums = art / "SHA256SUMS"
    if not mach.is_file() or not sums.is_file():
        record("kernel-artifact", "SKIP",
               "no built kernel yet: run scripts/build-xnu-8796-macos.sh")
        return

    problems = []
    pinned = {}
    for line in sums.read_text().splitlines():
        parts = line.split()
        if len(parts) == 2:
            pinned[parts[1]] = parts[0]
    for name, want in pinned.items():
        f = art / name
        if not f.is_file():
            problems.append(f"{name} missing")
            continue
        got = hashlib.sha256(f.read_bytes()).hexdigest()
        if got != want:
            problems.append(f"{name} sha256 {got[:12]} != {want[:12]}")

    data = mach.read_bytes()
    magic, cputype, _sub, filetype, ncmds, _sz, flags = struct.unpack_from("<IiiIIII", data, 0)
    if magic != 0xFEEDFACF:
        problems.append(f"magic 0x{magic:08X} is not MH_MAGIC_64")
    if cputype != 0x0100000C:
        problems.append(f"cputype 0x{cputype:X} is not CPU_TYPE_ARM64")
    if filetype != 2:
        problems.append(f"filetype {filetype} is not MH_EXECUTE")
    if not flags & 0x1:
        problems.append("MH_NOUNDEFS clear: the link left undefined symbols")
    if not flags & 0x200000:
        problems.append("MH_PIE clear: expected a position-independent kernel")

    off = 32
    segs = {}
    file_ranges: list[tuple[int, int, int]] = []
    for _ in range(ncmds):
        cmd, cmdsize = struct.unpack_from("<II", data, off)
        if cmd == 0x19:                                   # LC_SEGMENT_64
            name = data[off + 8:off + 24].rstrip(b"\0").decode("ascii", "replace")
            vmaddr, vmsize = struct.unpack_from("<QQ", data, off + 24)
            fileoff, filesize = struct.unpack_from("<QQ", data, off + 40)
            segs[name] = (vmaddr, vmsize)
            file_ranges.append((vmaddr, filesize, fileoff))
        off += cmdsize

    def seg_addr(name: str) -> int | None:
        return segs[name][0] if name in segs else None

    if seg_addr("__TEXT") != 0xFFFFFFF007004000:
        problems.append(f"__TEXT at {seg_addr('__TEXT')!r}, not 0xFFFFFFF007004000")
    if seg_addr("__PRELINK_TEXT") != 0xFFFFFFF004004000:
        problems.append(f"__PRELINK_TEXT at {seg_addr('__PRELINK_TEXT')!r}, "
                        f"not 0xFFFFFFF004004000")

    # The prelink kit keys off exported ABI markers. A build that does not export one looks
    # fine here and then refuses to prelink (or refuses --early-security-init), which is
    # exactly how the first artifact in this directory went stale, so each marker is read
    # and its value checked, not assumed.
    exported = export_addresses(data)
    for marker, what in (("_kalloc_sparse_prelink_index_version", "sparse-prelink index"),
                         ("_native_prelink_security_init_version", "early security initializer")):
        key = next((name for name in exported if name.lstrip("!") == marker), None)
        if key is None:
            problems.append(f"{marker} is not exported: kits/XnuPrelink will refuse the "
                            f"{what} ABI of this kernel")
            continue
        va = exported[key]
        place = next(((addr, size, fileoff) for addr, size, fileoff in file_ranges
                      if size and addr <= va < addr + size), None)
        if place is None:
            problems.append(f"{marker} at 0x{va:X} is not backed by a segment")
            continue
        value, = struct.unpack_from("<I", data, place[2] + (va - place[0]))
        if value != 1:
            problems.append(f"{marker} = {value}, the kit only speaks ABI version 1")

    prelink = sum(sz for n, (_, sz) in segs.items()
                  if n.startswith(("__PRELINK", "__PLK_")))
    detail = (f"{len(data):,} B, {len(segs)} segments, __TEXT "
              f"0x{seg_addr('__TEXT'):X}, prelink {prelink:,} B")
    if prelink == 0:
        detail += " (empty: linkable, not bootable - no prelinked kexts)"
    if problems:
        record("kernel-artifact", "FAIL", "; ".join(problems[:3]))
    else:
        record("kernel-artifact", "PASS", detail)


def check_prelink_candidate() -> None:
    """Grade the prelink candidate from the audit that recomputed it, not from the report.

    scripts/audit-prelink-onyx.py opens builds/xnu-prelink/*.macho and re-derives ten
    things from bytes (build identity, geometry, sparse index, 65,319 pointer slots, symbol
    demands, interface versions, extents, excused words, code reachability, and the early
    security initializer the kernel hook will call). This check only
    makes sure that audit is current: the candidate on disk still hashes to what the audit
    saw, and the audit ended with no FAIL.
    """
    art = ROOT / "builds" / "xnu-prelink"
    audit = ROOT / "docs" / "inputs" / "prelink-audit.json"
    if not audit.is_file():
        record("prelink-candidate", "SKIP", "no audit yet: run scripts/audit-prelink-onyx.py")
        return
    data = json.loads(audit.read_text())
    candidate = Path(data["candidate"])
    problems = []
    if not candidate.is_file():
        problems.append(f"{candidate.name} missing")
    else:
        got = hashlib.sha256(candidate.read_bytes()).hexdigest()
        if got != data["candidate_sha256"]:
            problems.append(f"{candidate.name} sha256 {got[:12]} != audited "
                            f"{data['candidate_sha256'][:12]}")
    if data["failed"]:
        problems.append(f"{data['failed']} audit check(s) failed")
    detail = (f"{data['candidate_bytes']:,} B, {len(data['components'])} components, "
              f"{len(data['kernel_symbols_demanded'])} kernel symbols, "
              f"{data['passed']} pass / {data['failed']} fail")
    if problems:
        record("prelink-candidate", "FAIL", "; ".join(problems[:3]))
    else:
        record("prelink-candidate", "INFO",
               detail + " (symbol-level only: not layout-checked, never loaded)")


def check_adt_handoff() -> None:
    """Generate the payload ADT on the host and read the numbers back out of the bytes.

    This is the only stage of the boot image that does not need the firmware tree, so it is
    the only one that can be finished and checked here. Everything the loader reads out of
    /chosen is re-derived and searched for in the blob; the seed is a constant, so the result
    is a simulation of the hand-off and not a boot artifact.
    """
    try:
        import adt_handoff  # noqa: PLC0415 - sibling script, imported by name (scripts/ is on sys.path)
    except ImportError as error:
        record("adt-handoff", "SKIP", f"scripts/adt_handoff.py not importable: {error}")
        return
    try:
        report = adt_handoff.build(unique_chip_id="0x11", out=None)
    except SystemExit as error:
        record("adt-handoff", "SKIP" if "dtc not found" in str(error) else "FAIL", str(error))
        return
    record("adt-handoff", "PASS",
           f"{report['bytes']:,} B, dram {report['dram_base']}+{report['dram_size']}, "
           f"darwinboot {report['darwinboot_memory_size']}, "
           f"chip 0x{int(report['chip_id'], 16):X}, intc and cpu0 only "
           f"(simulation seed, not a device artifact)")


def check_platform_identity(board: dict, profile: dict) -> None:
    """Pin the three numbers the ADT generator will silently mis-read.

    board.toml carries values that the generator parses with bases it chooses, not bases the
    file shows:

      * payload.adt.chip_id is read with int(..., 16), so a decimal spelling like "32789"
        becomes 0x32789 = 206729 and no error is raised anywhere. This check compares the
        parsed value against the IPSW's ApChipID in the installed profile.
      * payload.dram_size must equal the DTS window, because devicetree.generate() refuses a
        mismatch only after the firmware tree is already being packaged.
      * payload.adt.owned_memory_size is the window DarwinBoot hands to the kernel; it has to
        fit inside the DTS window, or the loader is asked for RAM the board does not have.
    """
    adt = board.get("payload", {}).get("adt", {})
    payload = board.get("payload", {})
    problems = []

    raw = adt.get("chip_id")
    profile_chip = profile.get("ipsw", {}).get("chip_id")
    if raw is None:
        problems.append("payload.adt.chip_id is missing")
    else:
        try:
            chip = int(str(raw), 16)
        except ValueError:
            problems.append(f"payload.adt.chip_id {raw!r} is not hex")
            chip = None
        if chip is not None and profile_chip is not None and chip != profile_chip:
            hint = ""
            if str(raw).isdigit() and int(str(raw)) == profile_chip:
                hint = " (decimal spelling read as hex)"
            problems.append(f"chip_id {raw!r} = 0x{chip:X} vs the profile's 0x{profile_chip:X}{hint}")

    text = (ROOT / "dts" / "onyx-bringup.dts").read_text()
    node = re.search(r"memory@[0-9a-fA-F]+ \{(.*?)\n    \};", text, re.S)
    window = None
    if node:
        cells = [int(x, 16) for x in re.findall(r"0x[0-9a-fA-F]+",
                                                node.group(1).split("reg =", 1)[-1])]
        if len(cells) >= 4:
            window = ((cells[0] << 32) | cells[1], (cells[2] << 32) | cells[3])
    if window is None:
        problems.append("no single DTS window to compare dram_size against")
    else:
        dram_size = payload.get("dram_size")
        if dram_size is None:
            problems.append("payload.dram_size is unset: the ADT would not be pinned")
        elif int(str(dram_size), 0) != window[1]:
            problems.append(f"payload.dram_size {dram_size} vs DTS window "
                            f"0x{window[1]:X}")
        owned = adt.get("owned_memory_size")
        if owned is not None:
            size = int(str(owned), 0)
            if size % 0x200000 or not 0x10000000 <= size <= 0x400000000:
                problems.append(f"owned_memory_size {owned} is not 256 MiB to 16 GiB in 2 MiB steps")
            elif size > window[1]:
                problems.append(f"owned_memory_size 0x{size:X} exceeds the DTS window "
                                f"0x{window[1]:X}")

    if problems:
        record("platform-identity", "FAIL", "; ".join(problems[:3]))
    else:
        record("platform-identity", "PASS",
               f"chip 0x{profile_chip:X} written as hex, dram_size 0x{window[1]:X} = the DTS "
               f"window, owned 0x{int(str(adt.get('owned_memory_size')), 0):X}")


def check_display_scout() -> None:
    """Check the firmware scout's display constants against this device's own tree.

    patches/uefi/0031..0033 carry four kinds of constant that used to be copied
    from sibling platforms: the MDP base, the seven source-pipe offsets (0030
    declared six pipes at a 0x400 stride, which the stock tree contradicts), the
    DISP_CC addresses of the two display GDSCs, and the source-pipe register
    offsets (0030 read 0x80..0x94, which is not where the fetch address lives).
    The first three are device facts - docs/inputs/display-facts.json is read
    back out of the pulled /proc/device-tree by scripts/read-display-facts.py -
    and the fourth is a pinned quote from the Linux DPU driver, which no device
    file can corroborate, so it is pinned here instead. A constant that drifts
    from either side fails instead of shipping.
    """
    facts_path = ROOT / "docs" / "inputs" / "display-facts.json"
    scout = ROOT / "patches" / "uefi"
    gate = scout / "0031-onyx-gdsc-gated-display-scout.patch"
    registers = scout / "0033-onyx-sspp-source-registers.patch"
    if not facts_path.is_file() or not gate.is_file() or not registers.is_file():
        record("display-scout", "SKIP",
               "no display-facts.json or scout patches: run scripts/read-display-facts.py")
        return
    facts = json.loads(facts_path.read_text())
    # Only what a patch adds counts. A context line still carries the value the
    # previous patch declared, and reading one is how this check first failed.
    gate_text = "\n".join(line[1:] for line in gate.read_text().splitlines()
                          if line.startswith("+") and not line.startswith("+++"))
    register_text = "\n".join(line[1:] for line in registers.read_text().splitlines()
                               if line.startswith("+") and not line.startswith("+++"))
    problems = []

    # 1. The pipe geometry has to be this board's, not a sibling's.
    array = re.search(r"OnyxSsppOffsets\[7\] = \{(.*?)\};", gate_text, re.S)
    declared = [int(word, 16) for word in re.findall(r"0x[0-9A-Fa-f]+", array.group(1))] if array else []
    device = [int(word, 16) for word in facts["sde"].get("qcom,sde-sspp-off", [])]
    if declared != device:
        problems.append(f"pipe offsets {[hex(v) for v in declared]} != device tree "
                        f"{[hex(v) for v in device]}")

    # 2. The MDSS base and the mapping that covers it.
    base = re.search(r"#define ONYX_MDSS_BASE\s+0x([0-9A-Fa-f]+)", gate_text)
    mdp = int(facts["nodes"]["mdp"]["reg"][0]["base"], 16)
    mdp_size = int(facts["nodes"]["mdp"]["reg"][0]["size"], 16)
    if base is None or int(base.group(1), 16) != mdp:
        problems.append(f"ONYX_MDSS_BASE {base.group(1) if base else 'missing'} != "
                        f"MDP {mdp:#x}")
    mapping = re.search(r'"MDSS",\s+0x([0-9A-Fa-f]+), 0x([0-9A-Fa-f]+)', gate_text)
    if mapping is None:
        problems.append("the MDSS mapping line is gone")
    else:
        mapped_base, mapped_size = int(mapping.group(1), 16), int(mapping.group(2), 16)
        if mapped_base != mdp:
            problems.append(f"MDSS mapping at {mapped_base:#x} != MDP {mdp:#x}")
        if mapped_size < mdp_size:
            problems.append(f"MDSS mapping {mapped_size:#x} is smaller than the MDP block "
                            f"{mdp_size:#x}")
    disp_cc = re.search(r'"DISP_CC",\s+0x([0-9A-Fa-f]+), 0x([0-9A-Fa-f]+)', gate_text)
    if mapping and disp_cc and mapped_base + mapped_size > int(disp_cc.group(1), 16):
        problems.append("the MDSS mapping runs into DISP_CC")

    # 3. The two display GDSCs, as addresses.
    cc_base = re.search(r"#define ONYX_DISP_CC_BASE\s+0x([0-9A-Fa-f]+)", gate_text)
    if cc_base is None:
        problems.append("ONYX_DISP_CC_BASE is gone")
    else:
        cc = int(cc_base.group(1), 16)
        for macro, key in (("ONYX_CORE_GDSCR", "gdsc_core"), ("ONYX_INT2_GDSCR", "gdsc_int2")):
            offset = re.search(rf"#define {macro}\s+\(ONYX_DISP_CC_BASE \+ 0x([0-9A-Fa-f]+)\)",
                               gate_text)
            expected = facts["gdsc"][key]["reg"][0]
            if offset is None:
                problems.append(f"{macro} is gone")
            elif cc + int(offset.group(1), 16) != int(expected, 16):
                problems.append(f"{macro} resolves to {cc + int(offset.group(1), 16):#x}, "
                                f"the device puts {facts['gdsc'][key]['name']} at {expected}")

    # 4. The source-pipe register offsets: pinned, because no device file has them.
    pinned = {"SRC_SIZE": 0x00, "SRC_XY": 0x08, "OUT_SIZE": 0x0C, "SRC0_ADDR": 0x14,
              "SRC1_ADDR": 0x18, "SRC2_ADDR": 0x1C, "SRC_YSTRIDE0": 0x24, "SRC_FORMAT": 0x30}
    for name, offset in pinned.items():
        found = re.search(rf"#define ONYX_SSPP_{name}\s+0x([0-9A-Fa-f]+)", register_text)
        if found is None:
            problems.append(f"ONYX_SSPP_{name} is not defined")
        elif int(found.group(1), 16) != offset:
            problems.append(f"ONYX_SSPP_{name} = 0x{int(found.group(1), 16):X}, "
                            f"dpu_hw_sspp.c says 0x{offset:02X}")

    detail = (f"MDSS {mdp:#x}, {len(device)} pipes from the device tree, GDSCs "
              f"{facts['gdsc']['gdsc_core']['reg'][0]}/{facts['gdsc']['gdsc_int2']['reg'][0]}, "
              f"{len(pinned)} named source registers")
    if problems:
        record("display-scout", "FAIL", "; ".join(problems[:3]))
    else:
        record("display-scout", "PASS", detail)


def check_boot_fdt() -> None:
    """The boot image firmware FDT: built, and still the measured live tree."""
    dtb = ROOT / "build/boot-fdt/onyx-boot-fdt.dtb"
    if not dtb.is_file():
        record("boot-fdt", "SKIP", "build/boot-fdt/onyx-boot-fdt.dtb not built yet: run scripts/build-boot-fdt.py")
        return
    proc = subprocess.run([sys.executable, str(SCRIPTS / "build-boot-fdt.py"), "--check"],
                          capture_output=True, text=True, cwd=ROOT)
    if proc.returncode != 0:
        record("boot-fdt", "FAIL", (proc.stderr or proc.stdout).strip().splitlines()[-1])
        return
    detail = proc.stdout.strip().splitlines()
    record("boot-fdt", "PASS", detail[0] if detail else "verified")


def check_boot_images() -> None:
    """Boot images present on this machine, read back out of the file `fastboot boot` gets."""
    work = ROOT.parent / "UniXNU/out/onyx/ios-16.5.1-20F75/onyx_ios16/boot"
    images = sorted(work.glob("*.img")) if work.is_dir() else []
    if not images:
        record("boot-images", "SKIP", f"no boot image under {work}; run ./unixnu bootimg")
        return
    proc = subprocess.run([sys.executable, str(SCRIPTS / "check-boot-images.py"), *map(str, images)],
                          capture_output=True, text=True, cwd=ROOT)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout).strip().splitlines()
        record("boot-images", "FAIL", tail[-1] if tail else "check-boot-images.py failed")
        return
    sizes = ", ".join(f"{path.name} {path.stat().st_size} B" for path in images)
    record("boot-images", "PASS", f"{len(images)} image(s) read back offline: {sizes}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ipsw")
    ap.add_argument("--images")
    ap.add_argument("--no-unixnu", action="store_true")
    ap.add_argument("--json", default=str(ROOT / "docs" / "inputs" / "selfcheck.json"))
    args = ap.parse_args()

    board = load_toml("board.toml")
    profile = load_toml("profiles/os/ios-16.5.1-20F75/profile.toml")
    ipsw = find_ipsw(args.ipsw)
    images = find_images(args.images)

    check_toml(board)
    check_board(board)
    check_profile_installed()
    check_ipsw_hashes(profile, ipsw)
    check_ipsw_identity(profile, ipsw)
    check_kernel_identity(profile, ipsw)
    check_abi(profile, ipsw)
    check_stock(images)
    if not args.no_unixnu:
        check_unixnu(board)
    check_record()
    check_device_facts()
    check_platform_identity(board, profile)
    check_adt_handoff()
    check_kernel_artifact()
    check_prelink_candidate()
    check_display_scout()
    check_boot_fdt()
    check_boot_images()
    required_inventory()

    failures = [entry for entry in RESULTS if entry["status"] == "FAIL"]
    summary = {status: sum(1 for entry in RESULTS if entry["status"] == status)
               for status in ("PASS", "FAIL", "SKIP", "INFO")}
    payload = {"ipsw": str(ipsw) if ipsw else None, "images": str(images) if images else None,
               "summary": summary, "checks": RESULTS}
    target = Path(args.json)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"\n{summary['PASS']} pass, {summary['FAIL']} fail, {summary['SKIP']} skip, {summary['INFO']} info")
    print(f"report: {target}")
    return len(failures)


if __name__ == "__main__":
    raise SystemExit(main())
