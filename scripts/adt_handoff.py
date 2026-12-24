#!/usr/bin/env python3
"""Build the payload ADT for this board on the host, and check the bytes that leave it.

    python3 scripts/adt_handoff.py --unique-chip-id 0x<16 hex digits> [--out PATH]
    python3 scripts/adt_handoff.py --simulate          # throwaway seed, clearly not a device

Why this exists: `unixnu release` cannot reach the payload stage on this machine (there is
no firmware tree, so no UEFI FD, so no boot image), but the ADT is a host-side artifact. It
is generated from the same dts/onyx-bringup.dts and the same board.toml the release path
would use, by the same function (unixnu.devicetree.generate), and it is the file the loader
reads to learn dram-base, dram-size, the DarwinBoot window size, the platform identity and
the interrupt controller. Getting it wrong does not fail a build; it fails a boot with a
panic screen that says nothing useful. So the numbers are re-derived here and the encodings
are searched in the output instead of trusted.

The ADT is Apple's length-prefixed device-tree container, not an FDT: dtc cannot read it and
UniXNU's read_fdt() rejects it ("Invalid FDT header"). Property names live in one region and
their values in another, so each value is checked as a length-prefixed encoding somewhere in
the blob, together with the absence of the encodings that would mean a mis-parse.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# board.toml writes chip_id in hex digits because the generator parses it with base 16.
DECIMAL_CHIP_ID_TRAP = 0x32789  # int("32789", 16): what the decimal spelling used to become


def _devicetree(board: dict):
    """Import unixnu.devicetree from the checkout board.toml points at."""
    package = Path(board.get("package", {}).get("unixnu", "../UniXNU"))
    tree = (ROOT / package).resolve()
    scripts = tree / "scripts"
    if not (scripts / "unixnu" / "devicetree.py").is_file():
        raise SystemExit(f"no UniXNU checkout at {tree}: set [package] unixnu in board.toml")
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from unixnu import devicetree  # noqa: PLC0415 - path is only known at runtime

    return devicetree


def compile_dts(dts: Path, outdir: Path) -> Path:
    dtc = shutil.which("dtc")
    if not dtc:
        raise SystemExit("dtc not found: the hardware tree cannot be compiled here")
    dtb = outdir / "hardware.dtb"
    result = subprocess.run(
        [dtc, "-q", "-I", "dts", "-O", "dtb", "-o", str(dtb),
         "-i", str(ROOT / "soc" / "dts"), str(dts)],
        capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit("dtc failed: " + result.stderr.strip()[:400])
    return dtb


def dts_window(dts: Path) -> tuple[int, int]:
    """The single memory window, read out of the DTS text (the ADT takes exactly one)."""
    text = dts.read_text(encoding="utf-8")
    node = re.search(r"memory@[0-9a-fA-F]+ \{(.*?)\n    \};", text, re.S)
    if not node:
        raise SystemExit(f"{dts} has no memory node")
    cells = [int(x, 16) for x in re.findall(r"0x[0-9a-fA-F]+", node.group(1).split("reg =", 1)[-1])]
    if len(cells) != 4:
        raise SystemExit(f"{dts} declares {len(cells) // 4} windows; the ADT takes one")
    return (cells[0] << 32) | cells[1], (cells[2] << 32) | cells[3]


def profile_chip(board: dict) -> int | None:
    """The Apple chip id the installed OS profile pinned, if the profile is on this machine."""
    names = list(board.get("package", {}).get("defconfig", {}))
    if not names:
        return None
    profile = ROOT / "profiles" / "os" / names[0] / "profile.toml"
    if not profile.is_file():
        return None
    chip = tomllib.loads(profile.read_text(encoding="utf-8")).get("ipsw", {}).get("chip_id")
    return int(str(chip), 0) if chip is not None else None


def _encodings(value: int) -> list[bytes]:
    """Every width the same number could legitimately be stored in, length prefix included."""
    out = []
    for width in (4, 8):
        if value < 1 << (8 * width):
            out.append(struct.pack("<I", width) + value.to_bytes(width, "little"))
            out.append(value.to_bytes(width, "little"))
    return out


def check(adt: bytes, *, window: tuple[int, int], board: dict, seed: int | None) -> list[str]:
    """Everything that must be true of the blob the loader will read."""
    problems = []
    base, size = window
    adt_spec = board.get("payload", {}).get("adt", {})
    # Expect the profile's number, not board.toml's: the point of this check is to catch a
    # board.toml that means 0x8015 and says "32789", which the generator silently reads as
    # 0x32789. Comparing the blob with board.toml alone would agree with its own mistake.
    chip = profile_chip(board) or int(str(adt_spec["chip_id"]), 16)
    owned = int(str(adt_spec["owned_memory_size"]), 0)

    # The root cause first: a board.toml that means 0x8015 and says "32789" explains every
    # other symptom below it.
    written = int(str(adt_spec["chip_id"]), 16)
    if written != chip:
        problems.append(f"board.toml chip_id parses as 0x{written:X}, the profile pins 0x{chip:X}")

    for name in ("dram-base", "dram-size", "random-seed", "darwinboot-memory-size"):
        if name.encode() + b"\0" not in adt:
            problems.append(f"/chosen {name} is missing")
    if seed is not None:
        for name in ("unique-chip-id", "chip-id"):
            if name.encode() + b"\0" not in adt:
                problems.append(f"/chosen {name} is missing")

    for label, value in (("dram-base", base), ("dram-size", size),
                         ("darwinboot-memory-size", owned), ("chip-id", chip)):
        if not any(pattern in adt for pattern in _encodings(value)):
            problems.append(f"{label} 0x{value:X} is not encoded anywhere in the ADT")

    if seed is not None and not any(pattern in adt for pattern in _encodings(seed)):
        problems.append("unique-chip-id is not the seed that was passed in")

    # The mis-parse that must not survive: chip_id written as decimal digits, read as hex.
    if chip != DECIMAL_CHIP_ID_TRAP and any(
            pattern in adt for pattern in _encodings(DECIMAL_CHIP_ID_TRAP)):
        problems.append(f"chip-id carries 0x{DECIMAL_CHIP_ID_TRAP:X} "
                        f"(the decimal-spelling trap), not 0x{chip:X}")

    # The bindings have to survive the trip, or the kernel gets an ADT with no interrupt
    # controller and no CPU candidate.
    for node in ("intc", "cpu0"):
        if node.encode() + b"\0" not in adt:
            problems.append(f"node {node} is missing from the ADT")
    if b"cpu1\0" in adt:
        problems.append("cpu1 is in the ADT: the single-candidate policy was dropped")

    if base % 0x200000 or size % 0x200000:
        problems.append(f"window 0x{base:X}+0x{size:X} is not 2 MiB aligned")
    if owned > size:
        problems.append(f"DarwinBoot window 0x{owned:X} exceeds the ADT DRAM 0x{size:X}")
    return problems


def build(*, unique_chip_id: str | None, out: Path | None, board_path: Path | None = None,
          ) -> dict:
    """Generate the ADT and return a report; raises SystemExit when a check fails."""
    board_path = board_path or ROOT / "board.toml"
    board = tomllib.loads(board_path.read_text(encoding="utf-8"))
    dts = ROOT / "dts" / "onyx-bringup.dts"
    devicetree = _devicetree(board)
    window = dts_window(dts)

    seed = int(unique_chip_id, 16) if unique_chip_id else None
    if seed is not None and not 0 < seed < 1 << 64:
        raise SystemExit(f"--unique-chip-id {unique_chip_id!r} is not a nonzero u64")

    with tempfile.TemporaryDirectory() as temp:
        dtb = compile_dts(dts, Path(temp))
        try:
            adt = devicetree.generate(dtb, board, unique_chip_id=unique_chip_id)
        except devicetree.Error as error:
            # The generator's own refusals (dram_size vs DTS, identity bounds) are the same
            # class of failure as the ones below: report them, do not traceback.
            raise SystemExit(f"FAIL the generator refused this board: {error}") from None

    report = {
        "board": board_path.name,
        "device_tree": str(dts.relative_to(ROOT)),
        "dram_base": f"0x{window[0]:X}",
        "dram_size": f"0x{window[1]:X}",
        "darwinboot_memory_size": board["payload"]["adt"].get("owned_memory_size"),
        "chip_id": board["payload"]["adt"].get("chip_id"),
        "bytes": len(adt),
        "sha256": hashlib.sha256(adt).hexdigest(),
        "unique_chip_id": "withheld" if seed is not None else None,
        "unique_chip_id_sha256": (hashlib.sha256(struct.pack("<Q", seed)).hexdigest()
                                  if seed is not None else None),
    }
    problems = check(adt, window=window, board=board, seed=seed)
    if problems:
        for problem in problems:
            print(f"FAIL {problem}", file=sys.stderr)
        raise SystemExit(f"{len(problems)} problem(s): {problems[0]}; the ADT was not written")

    if out is not None:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(adt)
        (out.with_suffix(out.suffix + ".json")).write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--unique-chip-id", help="the device's 64-bit identity seed, hex")
    which.add_argument("--simulate", action="store_true",
                       help="use a throwaway seed; the output is a simulation, not a boot artifact")
    parser.add_argument("--out", type=Path, default=ROOT / "builds" / "adt" / "kernel.macho.adt")
    parser.add_argument("--board", type=Path, default=ROOT / "board.toml",
                        help="board.toml to read (a mutated copy, for checking the checker)")
    args = parser.parse_args()

    seed = "0x11" if args.simulate else args.unique_chip_id
    report = build(unique_chip_id=seed, out=args.out, board_path=args.board)
    print(f"ADT {report['bytes']:,} B sha256 {report['sha256']}")
    print(f"  dram-base {report['dram_base']} dram-size {report['dram_size']} "
          f"darwinboot {report['darwinboot_memory_size']} chip 0x{int(report['chip_id'], 16):X}")
    if args.simulate:
        print("  simulated: the seed is a constant and the blob is not a boot artifact")
    else:
        print(f"  wrote {args.out} (+ .json; the seed is recorded only as a hash)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
