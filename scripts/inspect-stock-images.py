#!/usr/bin/env python3
"""Report the facts a boot image must match, read from the stock factory images.

    python3 scripts/inspect-stock-images.py <images-dir> [--json out.json]

Reads only. The stock archive (onyx_images_OS4.0.4.0.XOLCNXM_* / onyx_global_images_*)
is the authority for the boot header version, the kernel payload type and the dtbo
layout - not a sibling SM8735 phone and not a packaging script's defaults.

What this prints and why it matters for a UniXNU boot image:

* boot header version and sizes decide which packer shape the ABL accepts.
* the kernel section's own header: on this board the stock kernel field is a PE32+
  AA64 image at a 0x9D0 offset, so `kernel_compression = none` is not the whole story.
* `text_offset` (offset 8 of an arm64 Linux Image header) is the field the onyx ABL
  adds to the load address; a non-zero value sends the CPU past RAM and the image
  reports "Booting OKAY" and does nothing. scripts/make-menu-image.py zeroes it.
* the dtbo entry count and total size are the firmware DTB candidates.
"""

from __future__ import annotations

import argparse
import json
import struct
from pathlib import Path

ANDROID_MAGIC = b"ANDROID!"
DTBO_MAGIC = 0xD7B7AB1E
PE_MACHINE_NAMES = {0xAA64: "AA64 (arm64)", 0x8664: "x86-64", 0xA64E: "A64 (arm64ec)"}


def parse_boot(path: Path) -> dict:
    out: dict = {"file": path.name, "bytes": path.stat().st_size}
    with path.open("rb") as fh:
        head = fh.read(4096)
        if head[:8] != ANDROID_MAGIC:
            out["error"] = f"not an Android boot image (magic {head[:8]!r})"
            return out
        header_version = struct.unpack_from("<I", head, 40)[0]
        out["header_version"] = header_version
        if header_version >= 3:
            kernel_size, ramdisk_size, os_version, header_size = struct.unpack_from("<4I", head, 8)
            cmdline = head[44:44 + 1536].split(b"\0")[0].decode("utf-8", "replace")
            out.update(
                kernel_size=kernel_size,
                ramdisk_size=ramdisk_size,
                os_version=hex(os_version),
                header_size=header_size,
                cmdline=cmdline,
            )
        else:
            (kernel_size, kernel_addr, ramdisk_size, ramdisk_addr, second_size,
             second_addr, tags_addr, page_size, hv) = struct.unpack_from("<9I", head, 8)
            out.update(
                kernel_size=kernel_size,
                kernel_addr=hex(kernel_addr),
                ramdisk_size=ramdisk_size,
                ramdisk_addr=hex(ramdisk_addr),
                tags_addr=hex(tags_addr),
                page_size=page_size,
            )
            header_size = page_size

        if not out.get("kernel_size"):
            return out
        fh.seek(header_size)
        payload = fh.read(min(out["kernel_size"], 1 << 20))
    if not payload:
        return out
    first = next((i for i, b in enumerate(payload) if b), None)
    out["kernel_first_nonzero"] = first
    if first is None:
        return out
    lead = payload[first:first + 2]
    out["kernel_lead_bytes"] = payload[first:first + 8].hex()
    if lead == b"MZ":
        e_lfanew = struct.unpack_from("<I", payload, first + 0x3C)[0]
        sig = payload[first + e_lfanew:first + e_lfanew + 4]
        machine = struct.unpack_from("<H", payload, first + e_lfanew + 4)[0] if sig == b"PE\0\0" else None
        out["kernel_payload"] = "PE"
        out["kernel_pe_machine"] = PE_MACHINE_NAMES.get(machine, hex(machine) if machine else None)
    elif lead in (b"\x1f\x8b",):
        out["kernel_payload"] = "gzip"
    elif payload[first:first + 4] in (b"\x02\x21\x4c\x18", b"\x04\x22\x4d\x18"):
        out["kernel_payload"] = "lz4"
    elif lead == b"\xca\xfe\xba\xbe":
        out["kernel_payload"] = "lzss/complzss"
    else:
        out["kernel_payload"] = "raw"
        if first + 64 <= len(payload):
            out.update(
                image_code0=hex(struct.unpack_from("<I", payload, first)[0]),
                text_offset=hex(struct.unpack_from("<Q", payload, first + 8)[0]),
                image_size=hex(struct.unpack_from("<Q", payload, first + 16)[0]),
                image_magic=hex(struct.unpack_from("<I", payload, first + 56)[0]),
            )
    return out


def parse_dtbo(path: Path) -> dict:
    with path.open("rb") as fh:
        head = fh.read(32)
    magic, total, header_size, entry_size, count, entry_offset, page_size, version = struct.unpack_from(">8I", head, 0)
    return {
        "file": path.name,
        "bytes": path.stat().st_size,
        "magic_ok": magic == DTBO_MAGIC,
        "total_size": total,
        "header_size": header_size,
        "entry_size": entry_size,
        "entry_count": count,
        "entries_offset": entry_offset,
        "page_size": page_size,
        "version": version,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("images", type=Path)
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()

    report: dict = {"dir": str(args.images), "boot_images": [], "dtbo": None, "partitions": {}}
    for name in ("boot.img", "init_boot.img", "vendor_boot.img"):
        path = args.images / name
        if path.is_file():
            report["boot_images"].append(parse_boot(path))
    dtbo = args.images / "dtbo.img"
    if dtbo.is_file():
        report["dtbo"] = parse_dtbo(dtbo)
    for name in ("super.img", "boot.img", "dtbo.img"):
        path = args.images / name
        if path.is_file():
            report["partitions"][name] = path.stat().st_size

    text = json.dumps(report, indent=2)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
