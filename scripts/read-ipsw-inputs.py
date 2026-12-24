#!/usr/bin/env python3
"""Read the iOS 16 restore image and print the inputs an OS profile pins.

Usage:
    python3 scripts/read-ipsw-inputs.py <Restore.ipsw> [--json out.json]

The profile in profiles/os/<name>/profile.toml pins values that must come from
the target IPSW, not from another device: the build identity (product, board,
chip), the member paths of the kernel cache, device tree and trust caches, and
the sha256 of each member the profile names under [ipsw.sha256].

This tool only reads. It never extracts or modifies the IPSW.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import plistlib
import sys
import zipfile
from pathlib import Path

WANTED = ("KernelCache", "DeviceTree", "StaticTrustCache", "Cryptex1,SystemTrustCache", "Cryptex1,AppTrustCache", "Cryptex1,SystemOS", "Cryptex1,AppOS")


def as_int(value) -> int | None:
    """BuildIdentity ids appear as ints or as strings ('0x06')."""
    if value is None:
        return None
    if isinstance(value, int):
        return value
    return int(str(value), 0)


def sha256_member(zf: zipfile.ZipFile, name: str, chunk: int = 1 << 22) -> str:
    digest = hashlib.sha256()
    with zf.open(name) as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def pick_identity(bm: dict, device_class: str | None) -> dict:
    identities = bm["BuildIdentities"]
    if device_class:
        matches = [i for i in identities if i.get("Info", {}).get("DeviceClass") == device_class]
        if not matches:
            known = sorted({i.get("Info", {}).get("DeviceClass", "?") for i in identities})
            raise SystemExit(f"no identity for {device_class}; this IPSW carries {known}")
        identities = matches
    # Prefer the erase (Customer Erase Install) identity: it is the full image.
    for ident in identities:
        if ident.get("Info", {}).get("Variant", "").startswith("Customer Erase"):
            return ident
    return identities[0]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ipsw", type=Path)
    ap.add_argument("--json", type=Path)
    ap.add_argument("--device-class", help="e.g. d22ap (iPhone10,6); default: pick the erase identity")
    ap.add_argument("--no-hash", action="store_true", help="skip sha256 of members (fast)")
    args = ap.parse_args()

    if not args.ipsw.is_file():
        raise SystemExit(f"missing IPSW: {args.ipsw}")

    with zipfile.ZipFile(args.ipsw) as zf:
        bm = plistlib.loads(zf.read("BuildManifest.plist"))
        ident = pick_identity(bm, args.device_class)
        info = ident.get("Info", {})
        manifest = ident.get("Manifest", {})

        board_id = as_int(ident.get("ApBoardID"))
        chip_id = as_int(ident.get("ApChipID"))

        report: dict = {
            "ipsw": str(args.ipsw),
            "ipsw_bytes": args.ipsw.stat().st_size,
            "product_version": bm.get("ProductVersion"),
            "product_build": bm.get("ProductBuildVersion"),
            "device_class": info.get("DeviceClass"),
            "board_id_hex": hex(board_id) if board_id is not None else None,
            "board_id": board_id,
            "chip_id_hex": hex(chip_id) if chip_id is not None else None,
            "chip_id": chip_id,
            "minimum_system_partition_mib": info.get("MinimumSystemPartition"),
            "members": {},
        }

        for key in WANTED:
            entry = manifest.get(key)
            if not entry:
                continue
            path = entry.get("Info", {}).get("Path")
            if not path or path not in zf.namelist():
                continue
            item = {
                "path": path,
                "bytes": zf.getinfo(path).file_size,
                "digest_manifest": entry.get("Digest", b"").hex() or None,
            }
            if not args.no_hash:
                item["sha256"] = sha256_member(zf, path)
            report["members"][key] = item

    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(text + "\n", encoding="utf-8")
    print(text)
    print("\n# profile.toml values that come from this IPSW", file=sys.stderr)
    for key, item in report["members"].items():
        if "sha256" in item:
            print(f"#   {key}: {item['path']} -> {item['sha256']}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
