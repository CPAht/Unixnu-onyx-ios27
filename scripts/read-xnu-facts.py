#!/usr/bin/env python3
"""Read the kernel facts an OS profile needs out of a restore image, with no build.

    python3 scripts/read-xnu-facts.py <Restore.ipsw> [--json out.json]

Produces, from kernelcache.release.<board> inside the IPSW:

* the "Darwin Kernel Version" banner -> darwin release and the exact xnu tag
  (this is the only honest source for `xnu_version`: the tag Apple compiled, not the
  one the release notes imply);
* the CFBundleVersion of every prelinked kext -> the `abi` list the profile pins;
* the count of prelinked kexts and the prelink segment geometry, which is what
  kits/XnuPrelink emits against.

LZFSE: the payload is decoded with the `lzfse` module when it is importable
(`python3 -m venv .venv && .venv/bin/pip install lzfse`), otherwise with macOS's own
libcompression through ctypes. Both paths are read-only.
"""

from __future__ import annotations

import argparse
import json
import plistlib
import re
import struct
import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import im4p  # noqa: E402

FAMILIES = (
    "com.apple.iokit.IOHIDFamily",
    "com.apple.iokit.IOGPUFamily",
    "com.apple.iokit.IOMobileGraphicsFamily",
    "com.apple.iokit.IOStorageFamily",
    "com.apple.iokit.IOSurface",
    "com.apple.kec.corecrypto",
    "com.apple.filesystems.apfs",
    "com.apple.security.sandbox",
    "com.apple.driver.AppleMobileFileIntegrity",
)

LC_SEGMENT_64 = 0x19
FAT_MAGIC = 0xCAFEBABE
MH_MAGIC_64 = 0xFEEDFACF


def decode_payload(raw: bytes) -> bytes:
    return im4p.decode(raw)


def slice_offsets(blob: bytes) -> list[tuple[int, int]]:
    """Offsets of the Mach-O images: a fat container in the shipped cache, a plain one after unpack."""
    magic_be = struct.unpack_from(">I", blob, 0)[0]
    if magic_be == FAT_MAGIC:
        count = struct.unpack_from(">I", blob, 4)[0]
        out = []
        for index in range(count):
            _, _, offset, size, _ = struct.unpack_from(">5I", blob, 8 + index * 20)
            out.append((offset, size))
        return out
    return [(0, len(blob))]


def segments(blob: bytes, base: int) -> dict[str, tuple[int, int, int]]:
    magic, cpu, subtype, ftype, ncmds, sizeofcmds, flags, reserved = struct.unpack_from("<8I", blob, base)
    if magic != MH_MAGIC_64:
        raise ValueError(f"not a 64-bit Mach-O at {base}: {magic:#x}")
    found: dict[str, tuple[int, int, int]] = {}
    offset = base + 32
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<2I", blob, offset)
        if cmd == LC_SEGMENT_64:
            name = blob[offset + 8:offset + 24].rstrip(b"\0").decode("ascii", "replace")
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from("<4Q", blob, offset + 24)
            found[name] = (vmaddr, fileoff, filesize)
        offset += size
    return found


def prelink_xml(blob: bytes, base: int) -> bytes | None:
    """The __PRELINK_INFO segment: a bare <dict> of every prelinked kext."""
    for name, (vmaddr, fileoff, filesize) in segments(blob, base).items():
        if not name.startswith("__PRELINK_INFO"):
            continue
        chunk = blob[base + fileoff:base + fileoff + filesize].rstrip(b"\0")
        if chunk.strip():
            return chunk
    return None


def kext_versions(xml: bytes) -> dict[str, str]:
    """Bundle versions, read as text.

    plistlib refuses this segment (its integers are spelled <integer ID=".."
    size="64">0x...</integer>, which its XML reader does not accept), and only the
    identifier/version pairs are needed. Each entry is taken as the enclosing <dict>, so
    a key order where CFBundleVersion precedes the identifier still works.
    """
    string_value = rb"<string[^>]*>([^<]*)</string>"
    versions: dict[str, str] = {}
    for match in re.finditer(re.escape(b"<key>CFBundleIdentifier</key>"), xml):
        start = xml.rfind(b"<dict>", 0, match.start())
        end = xml.find(b"</dict>", match.start())
        if start < 0 or end < 0:
            continue
        span = xml[start:end]
        identifier = re.search(re.escape(b"<key>CFBundleIdentifier</key>") + string_value, span)
        version = re.search(re.escape(b"<key>CFBundleVersion</key>") + string_value, span)
        if identifier and version:
            versions[identifier.group(1).decode()] = version.group(1).decode()
    return versions


def kext_count(xml: bytes) -> int:
    return xml.count(b"<key>CFBundleIdentifier</key>")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ipsw", type=Path)
    ap.add_argument("--member", default=None, help="kernelcache member name (default: the KernelCache of BuildManifest)")
    ap.add_argument("--json", type=Path)
    args = ap.parse_args()

    with zipfile.ZipFile(args.ipsw) as zf:
        member = args.member
        if member is None:
            manifest = plistlib.loads(zf.read("BuildManifest.plist"))
            for identity in manifest["BuildIdentities"]:
                entry = identity.get("Manifest", {}).get("KernelCache")
                if entry:
                    member = entry["Info"]["Path"]
                    break
        if not member:
            raise SystemExit("no KernelCache member found")
        raw = zf.read(member)

    blob = decode_payload(raw)
    banner = re.search(rb"Darwin Kernel Version[^\x00]{0,200}", blob)
    banner_text = banner.group(0).decode("ascii", "replace") if banner else None
    darwin = tag = None
    if banner_text:
        m = re.search(r"Darwin Kernel Version (\d+\.\d+\.\d+)", banner_text)
        darwin = m.group(1) if m else None
        m = re.search(r"xnu-([0-9.]+(?:~[0-9]+)?)", banner_text)
        tag = m.group(1).split("~")[0] if m else None

    base, size = slice_offsets(blob)[0]
    xml = prelink_xml(blob, base)
    all_versions = kext_versions(xml) if xml else {}
    versions = {name: all_versions.get(name) for name in FAMILIES}
    segs = {name: {"vmaddr": hex(vmaddr), "fileoff": fileoff, "filesize": filesize}
            for name, (vmaddr, fileoff, filesize) in segments(blob, base).items()}

    report = {
        "ipsw": str(args.ipsw),
        "member": member,
        "member_bytes": len(raw),
        "decoded_bytes": len(blob),
        "banner": banner_text,
        "darwin": darwin,
        "xnu_tag": tag,
        "prelinked_kext_count": kext_count(xml) if xml else 0,
        "family_versions": versions,
        "segments": segs,
    }
    text = json.dumps(report, indent=2)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
