#!/usr/bin/env python3
"""Check a built boot image offline, without the handset.

Everything asserted here is read back out of the image that `fastboot boot` would receive:
the Android v4 header, the gzip stream (shim + firmware volume), the appended device tree
and the packed payload. The point is to catch the failure modes the device records describe
before a rebuild costs a cable: an image whose shim header does not describe shim+FD, an FD
of the wrong size, a tree that is not the live one, a payload that does not decode back.

    python3 scripts/check-boot-images.py out/.../boot/boot-onyx.img [more images]

Limits, stated so a green run is not read as a boot: the ABL either accepts the image or
not, and only the handset can say. `hardware_tested` stays false in payload.json.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

PAGE = 4096
FDT_MAGIC = b'\xd0\x0d\xfe\xed'
ARM64_MAGIC = b'ARM\x64'
FVH = b'_FVH'
MAGIC_CHUNKS = b'UNXNFAT1'
CHUNK_HEADER = struct.Struct('<8sQII')
CHUNK_ENTRY = struct.Struct('<II')
ROOT = Path(__file__).resolve().parent.parent


def sha256(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def board() -> dict:
    import tomllib
    return tomllib.loads((ROOT / 'board.toml').read_text(encoding='utf-8'))


def check_header(image: bytes) -> dict:
    if image[0:8] != b'ANDROID!':
        raise SystemExit('not an Android boot image')
    kernel_size, ramdisk_size, os_version, header_size = struct.unpack_from('<IIII', image, 8)
    header_version = struct.unpack_from('<I', image, 40)[0]
    if header_version != 4:
        raise SystemExit(f'header version {header_version}, board.toml pins 4')
    if header_size < 1580:
        raise SystemExit(f'header_size {header_size} too small for v4')
    # v4 stores the exact sizes and pads after each part; only the padding is page aligned.
    if kernel_size == 0:
        raise SystemExit('empty kernel section')
    return {'kernel_size': kernel_size, 'ramdisk_size': ramdisk_size,
            'os_version': os_version, 'header_version': header_version}


def check_kernel(kernel: bytes, fd_base: int, fd_size: int) -> dict:
    # board.toml [bootimg.image] kernel_compression = none, measured from the factory image:
    # the section is the raw shim + volume. A gzip stream is still accepted, so the check
    # keeps working if that setting is ever changed.
    body = gzip.decompress(kernel) if kernel[:2] == b'\x1f\x8b' else kernel
    if len(body) < fd_size:
        raise SystemExit(f'decompressed {len(body)} bytes, shorter than the {fd_size:#x} volume')
    # Onyx ABL computes jump = load + header.text_offset, and stock boot_a carries 0 there.
    # BootShim writes FD_BASE at 0x08 for the stock packer, so the image must be corrected
    # after packing (scripts/make-menu-image.py zeroes it); a non-zero value is the measured
    # "Booting OKAY, never executes, back to fastboot" case and also what the ABL rejected
    # here with 'Failed to load/authenticate boot image: Invalid Parameter'.
    text_offset, image_size = struct.unpack_from('<QQ', body, 8)
    if text_offset != 0:
        raise SystemExit(f'header.text_offset is {text_offset:#x}, must be 0: the ABL adds it '
                         'to the load address')
    load = None
    if body[56:60] != ARM64_MAGIC:
        raise SystemExit('the ARM64 image header does not carry ARM\\x64 at 0x38')
    # append_dtb puts the tree after the volume inside the same section, and the arm64
    # header must count the whole section: onyx's ABL copies `image_size` bytes of the
    # kernel field and refuses the transfer with "Invalid Parameter" when that word stops
    # at shim + volume, so the tree is located by its own magic instead of by arithmetic
    # on image_size.
    if image_size != len(body):
        raise SystemExit(f'header image_size {image_size:#x} does not cover the {len(body):#x}-byte '
                         'kernel field: the ABL copies that many bytes and rejects the rest')
    tree_at = body.rfind(FDT_MAGIC)
    tree_len = 0
    if tree_at != -1:
        tree_len, = struct.unpack_from('>I', body, tree_at + 4)
        if tree_at + tree_len > len(body):
            raise SystemExit(f'device tree at {tree_at:#x} claims {tree_len:#x} bytes, past the section')
        if body[tree_at + tree_len:].strip(b'\x00'):
            raise SystemExit('non-zero bytes follow the appended device tree')
    shim = len(body) - tree_len - fd_size
    if shim <= 0:
        raise SystemExit(f'shim length {shim} derived from the section, tree {tree_len:#x} and FD {fd_size:#x}')
    firmware = body[shim:shim + fd_size]
    if firmware[0x28:0x2C] != FVH:
        raise SystemExit('the firmware volume does not start with an _FVH header at 0x28')
    fv_length, = struct.unpack_from('<Q', firmware, 0x20)
    if fv_length > fd_size or firmware[0x10:0x10 + 16] == bytes(16):
        raise SystemExit('the firmware volume header is inconsistent')
    return {'shim': shim, 'firmware': sha256(firmware), 'firmware_bytes': len(firmware),
            'fd_base': fd_base, 'text_offset': text_offset, 'image_size': image_size,
            'appended': body[shim + fd_size:]}


def align(value: int) -> int:
    return (value + PAGE - 1) // PAGE * PAGE


def check_dtb(appended: bytes) -> dict:
    if not appended:
        raise SystemExit('no device tree after the volume: the firmware would get no FDT')
    if appended[:4] != FDT_MAGIC:
        raise SystemExit('the bytes after the volume are not a flattened device tree')
    total, = struct.unpack_from('>I', appended, 4)
    if total != len(appended):
        raise SystemExit(f'appended tree claims {total} bytes, {len(appended)} are present')
    blob = appended
    text = subprocess.run(['dtc', '-I', 'dtb', '-O', 'dts', '-'], input=blob,
                          capture_output=True, check=True).stdout.decode()
    if 'Onyx based on SM8735' not in text:
        raise SystemExit('the appended tree is not the onyx tree')
    if '/plugin/' in text[:400]:
        raise SystemExit('the appended tree is an overlay, not the merged live tree')
    cpus = text.count('device_type = "cpu";')
    if cpus != 8:
        raise SystemExit(f'the appended tree describes {cpus} CPUs')
    return {'bytes': total, 'sha256': sha256(blob), 'cpus': cpus}


def check_ramdisk(image: bytes, header: dict) -> dict:
    size = header['ramdisk_size']
    if not size:
        return {'packed': False, 'bytes': 0}
    start = PAGE + align(header['kernel_size'])
    blob = image[start:start + size]
    if blob[:8] != MAGIC_CHUNKS:
        # A raw FAT volume is legal (ramdisk_compression = none), just expensive.
        return {'packed': False, 'bytes': size, 'sha256': sha256(blob[:1 << 20])}
    magic, decoded, chunk, count = CHUNK_HEADER.unpack_from(blob, 0)
    entries = [CHUNK_ENTRY.unpack_from(blob, CHUNK_HEADER.size + i * CHUNK_ENTRY.size)
               for i in range(count)]
    tool = ROOT.parent / 'Mu-Silicium/Mu_Basecore/BaseTools/Source/C/bin/TianoCompress'
    if not tool.is_file():
        raise SystemExit(f'{tool} missing: the packed payload cannot be decoded offline')
    digest = hashlib.sha256()
    total = 0
    with tempfile.TemporaryDirectory(prefix='check-bootimg-') as scratch:
        for index, (offset, length) in enumerate(entries):
            piece = Path(scratch) / f'chunk{index}'
            piece.write_bytes(blob[offset:offset + length])
            out = Path(scratch) / f'chunk{index}.dec'
            # --uefi: ramdisk.py compresses with -e --uefi, which is a headerless UEFI
            # stream; plain -d reads it as Tiano with a header and silently emits 0 bytes.
            subprocess.run([str(tool), '-d', '--uefi', '-q', '-o', str(out), str(piece)],
                           check=True, capture_output=True)
            data = out.read_bytes()
            digest.update(data)
            total += len(data)
    if total != decoded:
        raise SystemExit(f'the packed payload decodes to {total} bytes, header says {decoded}')
    return {'packed': True, 'bytes': size, 'decoded': decoded, 'chunks': count,
            'decoded_sha256': digest.hexdigest()}


def payload_record() -> dict:
    path = ROOT.parent / 'UniXNU/out/onyx/ios-16.5.1-20F75/onyx_ios16/payload/payload.json'
    return json.loads(path.read_text()) if path.is_file() else {}


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    board_conf = board()
    fd_base = None
    fd_size = None
    report = payload_record()
    rows = []
    for name in sys.argv[1:]:
        path = Path(name)
        image = path.read_bytes()
        header = check_header(image)
        config = ROOT.parent / 'Mu-Silicium/Resources/Configs/onyx.toml'
        import tomllib
        fd = tomllib.loads(config.read_text())['uefi_fd']
        fd_base, fd_size = int(fd['base']), int(fd['size'])
        kernel = image[PAGE:PAGE + header['kernel_size']]
        firmware = check_kernel(kernel, fd_base, fd_size)
        tree = check_dtb(firmware.pop('appended'))
        ramdisk = check_ramdisk(image, header)
        if ramdisk.get('packed') and report.get('payload_sha256'):
            if ramdisk['decoded_sha256'] != report['payload_sha256']:
                raise SystemExit(f'{path.name}: the payload in the image is not payload.img '
                                 f"({ramdisk['decoded_sha256']} vs {report['payload_sha256']})")
        rows.append({
            'image': str(path),
            'bytes': len(image),
            'sha256': sha256(image),
            'header': header,
            'firmware': firmware,
            'tree': tree,
            'ramdisk': ramdisk,
            'note': 'offline only: the abl decision and the firmware output are not covered',
        })
        print(f'{path.name}: {len(image)} bytes, sha256 {rows[-1]["sha256"]}')
        print(f'  section -> shim {firmware["shim"]} B + FD {firmware["firmware_bytes"]:#x} B, '
              f'FD sha256 {firmware["firmware"]}')
        print(f'  appended tree: {tree["bytes"]} B, {tree["cpus"]} CPUs, '
              f'sha256 {tree["sha256"]}')
        if ramdisk.get('packed'):
            print(f'  payload: {ramdisk["chunks"]} chunks, decodes to '
                  f'{ramdisk["decoded"]/2**20:.1f} MiB, sha256 {ramdisk["decoded_sha256"]}')
        else:
            print(f'  payload: none ({ramdisk["bytes"]} B ramdisk)')
    out = Path('build/boot-fdt/boot-images.json')
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rows, indent=2) + '\n')
    print(f'report: {out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
