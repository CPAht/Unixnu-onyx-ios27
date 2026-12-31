#!/usr/bin/env python3
"""Read physical RAM on onyx from the Android side via tracefs kprobe fetchargs.

The scout (patch 0042) writes its dump into the unused tail of the Linux
ramoops zones (0xA3500000/2 MiB console, 0xA3700000/2 MiB pmsg, both
"map non-reusable" in the kernel linear map).  Each of the four spots holds
ONYX_SINK_COPIES (16) identical copies at stride ONYX_SINK_COPY_STRIDE (2048)
bytes, each copy a tagged payload "ONYX-RAMLOG-6 seg=N addr=0x........ len=N".

Stored bytes lose set bits between the UEFI write and the Android read: 0041
measured only 48-67% of set bits kept per copy, independent per copy.  The
reader therefore combines all 16 copies of a spot with a bitwise OR - a set
bit survives unless it is lost in every copy - and decodes the OR text.

Android's kernel has no /proc/kcore and no /dev/mem, but tracefs is mounted
rw and KSU root can add a kprobe event whose fetchargs read kernel linear-map
addresses, where

    VA = __phys_to_virt(paddr) = (paddr - PHYS_OFFSET) | PAGE_OFFSET

with PHYS_OFFSET 0x80000000 and PAGE_OFFSET 0xffffff8000000000
(CONFIG_ARM64_VA_BITS=39).  The formula is not PAGE_OFFSET + paddr: the
linear map starts at PHYS_OFFSET, and the first 2 GiB of PA are not mapped.

This script builds one kprobe on __arm64_sys_read with up to 10 x 64-byte
array fetchargs (the trace line buffer is one 4K page), triggers it with a
single read, parses the trace line and returns the bytes.  Read-only apart
from the temporary kprobe event, which is removed again.

Modes:
  --scan              read the 16 copies of each spot, OR them, write report
  --addr A --mirror B read one primary/mirror pair (legacy 0037 layout)
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

ADB = os.environ.get(
    'ADB', '/Users/ht/WorkBuddy/2026-12-30-20-33-38/.tools/platform-tools/adb')
PAGE_OFFSET = 0xFFFFFF8000000000
PHYS_OFFSET = 0x80000000
CHUNK = 64
ROUND_CHUNKS = 10  # 640 B per trace event: the trace line buffer is one 4K page
ROUND_BYTES = CHUNK * ROUND_CHUNKS

MAGIC = b'ONYX-RAMLOG-A'
SPOT_READ = 1984  # tag (44) + payload up to 1800 (0045), < stride 2048
COPY_STRIDE = 2048
COPIES = 32
MARKER_MAGIC = b'ONYX-P0040'
MARKER_READ = 128
EVIDENCE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        '..', 'evidence', 'ramlog-0046.txt')

# Same order as mSinkSpots[] in OnyxDisplayScoutDxe.c (patch 0039..0042).
SPOTS = [
    (0xA3680000, 'console+1m5'),
    (0xA36F0000, 'console+1m9'),
    (0xA3880000, 'pmsg+1m5'),
    (0xA38F0000, 'pmsg+1m9'),
]


def adb(*args: str, check: bool = True) -> str:
    out = subprocess.run([ADB, 'shell', ' '.join(args)], capture_output=True)
    text = out.stdout.decode('utf-8', 'replace')
    if check and out.returncode != 0:
        raise SystemExit(f'adb failed ({out.returncode}): {out.stderr[:200]!r}\n{text[:300]}')
    return text


def read_round(va: int, chunks: int, stop_magic: bytes = MAGIC) -> bytes:
    fields = ' '.join(f'a{i}=@0x{va + i * CHUNK:x}:x8[{CHUNK}]' for i in range(chunks))
    script = (
        'cd /sys/kernel/tracing || exit 3\n'
        'echo 0 > tracing_on\n'
        'echo > trace\n'
        f'echo "p:onxrd __arm64_sys_read {fields}" >> kprobe_events || exit 4\n'
        'echo 1 > events/kprobes/onxrd/enable || exit 5\n'
        'echo 1 > tracing_on\n'
        'cat /proc/version > /dev/null\n'
        'cat /proc/version > /dev/null\n'
        'echo 0 > tracing_on\n'
        'echo 0 > events/kprobes/onxrd/enable\n'
        'grep "onxrd:" trace\n'
        'echo "-:kprobes/onxrd" >> kprobe_events\n'
    )
    tmp = '/data/local/tmp/onxrd.sh'
    subprocess.run([ADB, 'shell', f'cat > {tmp}'], input=script.encode(),
                   capture_output=True)
    out = adb(f"su -c 'sh {tmp}'")
    adb(f'su -c "rm -f {tmp}"', check=False)

    best = None
    for line in out.splitlines():
        if 'onxrd:' not in line:
            continue
        vals = re.findall(r'a(\d+)=\{([^}]*)\}', line)
        if len(vals) != chunks:
            continue
        data = bytearray()
        for _, body in sorted(vals, key=lambda kv: int(kv[0])):
            for item in body.split(','):
                data.append(int(item.strip(), 16) & 0xFF)
        best = bytes(data)
        if stop_magic in best:
            break
    if best is None:
        raise SystemExit('no complete onxrd trace line found:\n' + out[:600])
    return best


def read_phys(paddr: int, length: int = 2048) -> bytes:
    data = bytearray()
    off = 0
    base = PAGE_OFFSET + (paddr - PHYS_OFFSET)
    while off < length:
        n = min(ROUND_BYTES, length - off)
        chunks = (n + CHUNK - 1) // CHUNK
        data += read_round(base + off, chunks)[:n]
        off += n
    return bytes(data)


def scan() -> int:
    """Read all copies of every spot, pool them per bit, decode the payload.

    The stored bytes are a noisy copy of the written text: a written 1-bit is
    read back as 1 in only ~59% of the copies, and a written 0-bit reads back
    as 1 in well under 1%.  With 4 spots x 16 copies = 64 copies the per-bit
    count separates cleanly (0042: the count histogram over the payload has an
    empty zone between 5 and 22), so the decode threshold is 12 of 64.
    """
    import datetime

    lines = [f'# read at {datetime.datetime.now().isoformat(timespec="seconds")}',
             f'# layout: {COPIES} copies per spot x {len(SPOTS)} spots, stride {COPY_STRIDE}, read {SPOT_READ} bytes per copy',
             '# decode: per-bit count of set bits across all copies, bit=1 when count >= THRESHOLD',
             '']
    per_spot = []
    for idx, (addr, name) in enumerate(SPOTS):
        keep = [read_phys(addr + c * COPY_STRIDE, SPOT_READ) for c in range(COPIES)]
        per_spot.append((idx, addr, name, keep))
        print(f'spot {idx} 0x{addr:08x} {name:16s} read {len(keep)} copies')

    # 0045 note: per-copy bit loss is too high for any exact per-copy prefix
    # match (a 12-byte prefix has ~50 one-bits; at ~41% loss no copy survives
    # exactly), so freshness filtering by exact bytes is impossible - the
    # pooled vote over all 64 copies stays the decode path. Stability is
    # judged by re-reading (cross-scan agreement of the decoded payload).
    n = len(per_spot) * COPIES
    threshold = max(1, n * 12 // 64)
    counts = [[0] * 8 for _ in range(SPOT_READ)]
    for _, _, _, keep in per_spot:
        for data in keep:
            for i in range(SPOT_READ):
                b = data[i]
                for bit in range(8):
                    if (b >> bit) & 1:
                        counts[i][bit] += 1
    dec = bytearray(SPOT_READ)
    hist = [0] * (n + 1)
    for i in range(SPOT_READ):
        v = 0
        for bit in range(8):
            c = counts[i][bit]
            hist[c] += 1
            if c >= threshold:
                v |= 1 << bit
        dec[i] = v
    print(f'pooled {n} copies, threshold {threshold}, histogram '
          + ' '.join(f'{k}:{v}' for k, v in enumerate(hist) if v))
    lines.append(f'== pooled {n} copies, threshold {threshold} ==')
    lines.append('per-bit set-count histogram (index=count, value=number of bits): '
                 + ' '.join(f'{k}:{v}' for k, v in enumerate(hist) if v))
    lines.append('decoded hex: ' + bytes(dec).hex())
    for idx, addr, name, keep in per_spot:
        lines.append(f'=== spot {idx} 0x{addr:08x} {name} ===')
        for c, data in enumerate(keep):
            lines.append(f'copy {c:2d} hex: ' + data.hex())

    hits = []
    text = bytes(dec).decode('latin1')
    pos = text.find(MAGIC.decode('latin1'))
    if pos >= 0:
        end = text.find('\x00', pos)
        body = text[pos:end if end >= 0 else len(text)]
        hits.append(body)
        lines.append(f'=== decoded payload: {MAGIC.decode()} at {pos} ===\n{body}\n')
        print(f'decoded: {MAGIC.decode()} at {pos} ({len(body)} bytes)')
    os.makedirs(os.path.dirname(EVIDENCE), exist_ok=True)
    with open(EVIDENCE, 'w') as fh:
        fh.write('\n'.join(lines) + '\n')
    print(f'\n{len(hits)}/{len(SPOTS) + 1} decodes carry {MAGIC.decode()}; report: {os.path.normpath(EVIDENCE)}')
    if hits:
        print('\n--- decoded payload ---')
        print(hits[0].replace('\r', ''))
    return 0 if hits else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--scan', action='store_true')
    ap.add_argument('--addr', default='0xFF200000')
    ap.add_argument('--mirror', default='0xFF280000')
    ap.add_argument('--len', type=int, default=2048)
    args = ap.parse_args()
    if args.scan:
        return scan()

    for label, addr_s in (('primary', args.addr), ('mirror', args.mirror)):
        addr = int(addr_s, 16)
        data = read_phys(addr, args.len)
        nul = data.find(b'\x00')
        body = data[:nul] if nul >= 0 else data
        text = body.decode('utf-8', 'replace')
        print(f'=== {label} 0x{addr:08x} ({len(body)} bytes before NUL) ===')
        if MAGIC.decode() in text or 'ONYX-RAMLOG' in text:
            print(text)
            return 0
        print(repr(data[:64]))
    return 1


if __name__ == '__main__':
    sys.exit(main())
