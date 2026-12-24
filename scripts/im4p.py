#!/usr/bin/env python3
"""Extract and decode the IM4P payloads inside an IPSW, on macOS, without extra tools.

The kernel cache and the DeviceTree in a restore image are IM4P containers whose payload
is almost always LZFSE. macOS ships an LZFSE decoder (libcompression), so ctypes is enough -
no pyimg4, no ipsw CLI, no toolchain.

    python3 scripts/im4p.py list   <Restore.ipsw>
    python3 scripts/im4p.py extract <Restore.ipsw> <member> <out-file>
    python3 scripts/im4p.py strings <Restore.ipsw> <member> [--grep REGEX] [--max N]

`extract` writes the decoded payload (kernel cache Mach-O, or a flattened FDT), which is
what scripts/read-xnu-facts.py then reads.
"""

from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import re
import sys
import zipfile
from pathlib import Path

IM4P = b"IM4P"


def der_items(buf: bytes, start: int = 0, end: int | None = None):
    """Walk the SEQUENCE of primitives an IM4P uses (0x16 tag, definite short/long length)."""
    end = len(buf) if end is None else end
    i = start
    while i < end:
        tag = buf[i]
        i += 1
        length = buf[i]
        i += 1
        if length & 0x80:
            count = length & 0x7F
            length = int.from_bytes(buf[i:i + count], "big")
            i += count
        yield tag, buf[i:i + length]
        i += length


def im4p_type_and_payload(data: bytes) -> tuple[str, bytes]:
    if data[:1] != b"\x30":
        raise ValueError("not a DER SEQUENCE")
    outer_len = data[1]
    offset = 2
    if outer_len & 0x80:
        offset += outer_len & 0x7F
    items = list(der_items(data, offset))
    if not items or items[0][1] != IM4P:
        raise ValueError("not IM4P")
    kind = items[1][1].decode("ascii", "replace")
    # After the 4CC comes a short human-readable description ("KernelCacheBuilder_r..."),
    # then the payload itself; take the largest remaining field rather than a fixed index.
    rest = sorted(items[2:], key=lambda item: len(item[1]), reverse=True)
    if not rest:
        raise ValueError("IM4P has no payload")
    payload = rest[0][1]
    compression = "none"
    for tag, value in items[2:]:
        if value in (b"LZFSE", b"LZSS", b"lzss", b"complzss"):
            compression = value.decode("ascii", "replace")
    return kind, payload, compression


_LIB = None


def lzfse_decompress(payload: bytes) -> bytes:
    """Decode LZFSE: the `lzfse` module first, macOS libcompression as the fallback."""
    try:
        import lzfse  # noqa: PLC0415  (optional dependency)
    except ImportError:
        lzfse = None
    if lzfse is not None:
        return lzfse.decompress(payload)
    global _LIB
    if _LIB is None:
        path = ctypes.util.find_library("compression") or "/usr/lib/libcompression.dylib"
        lib = ctypes.CDLL(path)
        lib.compression_decode_buffer.restype = ctypes.c_size_t
        lib.compression_decode_buffer.argtypes = [
            ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_int]
        _LIB = lib
    size = max(len(payload) * 8, 1 << 24)
    while size <= (1 << 31):
        out = ctypes.create_string_buffer(size)
        written = _LIB.compression_decode_buffer(out, size, payload, len(payload), 0x800)
        if written:
            return out.raw[:written]
        size *= 2
    raise RuntimeError(
        "LZFSE payload could not be decoded; install the decoder into a venv and run this "
        "script with it: python3 -m venv .venv && .venv/bin/pip install lzfse")


def decode(member_bytes: bytes) -> bytes:
    kind, payload, compression = im4p_type_and_payload(member_bytes)
    # The compression is not always announced as a separate field: a LZFSE payload simply
    # starts with its block magic.
    if compression == "none" and payload[:4] not in (b"bvx2", b"bvx-", b"bvxn"):
        return payload
    if compression in ("none", "LZFSE") or payload[:4] in (b"bvx2", b"bvx-", b"bvxn"):
        return lzfse_decompress(payload)
    raise RuntimeError(f"{kind}: {compression} payloads are not supported here (only LZFSE)")


def read_member(ipsw: Path, member: str) -> bytes:
    with zipfile.ZipFile(ipsw) as zf:
        return zf.read(member)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["list", "extract", "strings"])
    ap.add_argument("ipsw", type=Path)
    ap.add_argument("member", nargs="?")
    ap.add_argument("output", nargs="?")
    ap.add_argument("--grep", default=None)
    ap.add_argument("--max", type=int, default=40)
    args = ap.parse_args()

    if args.command == "list":
        with zipfile.ZipFile(args.ipsw) as zf:
            for info in zf.infolist():
                if "kernelcache" in info.filename or "DeviceTree" in info.filename:
                    print(f"{info.file_size:>12}  {info.filename}")
        return 0

    if not args.member:
        raise SystemExit("member required")
    data = decode(read_member(args.ipsw, args.member))
    if args.command == "extract":
        if not args.output:
            raise SystemExit("output required")
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_bytes(data)
        print(f"{args.output}  {len(data)} bytes")
        return 0

    pattern = re.compile(args.grep.encode()) if args.grep else re.compile(rb"Darwin Kernel Version[^\x00]{0,120}")
    seen = set()
    for match in pattern.finditer(data):
        line = match.group(0).decode("ascii", "replace")
        key = line[:80]
        if key in seen:
            continue
        seen.add(key)
        print(line)
        if len(seen) >= args.max:
            break
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
