#!/usr/bin/env python3
"""Build the boot image firmware FDT from the measured device tree dump.

The boot image carries one flattened device tree for the firmware. UniXNU device records
show what that tree has to be: on kebab the handset live tree (787,882 B) brings the
firmware to the menu, while the 1,837-byte payload tree and the Mu-Silicium tree return the
unit to fastboot. dts/onyx.dtb is not that tree either: it is the Xiaomi overlay
(/plugin/ with fragments and no memory node), which only the vendor ABL merges.

So this compiles inputs/device-facts/<stamp>/device-tree - the live tree pulled off the
running unit (22 DRAM ranges, /cpus, /soc, /reserved-memory) - with scripts/dt2dts.py and
dtc, and writes build/boot-fdt/onyx-boot-fdt.dtb plus a JSON sidecar. [firmware] preflight
calls it, and [bootimg] dtb names the output, because `unixnu bootimg` does not read Mu's
[boot_image_kernel].

    python3 scripts/build-boot-fdt.py                       # newest facts stamp
    python3 scripts/build-boot-fdt.py --facts inputs/device-facts/20261223T231855Z
    python3 scripts/build-boot-fdt.py --check               # verify only, write nothing

Checks, all from the compiled tree and the facts file, so a tree that loses memory or
cpus fails here instead of on the handset.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parent.parent
MODEL = 'Onyx based on SM8735'


def device_root() -> Path:
    import os
    return Path(os.environ.get('UNIXNU_DEVICE', ROOT)).resolve()


def newest_facts(device: Path) -> Path:
    stamps = sorted(p for p in (device / 'inputs/device-facts').glob('*') if (p / 'device-tree').is_dir())
    if not stamps:
        raise SystemExit(f'{device}/inputs/device-facts has no stamp with a device-tree/ dump')
    return stamps[-1]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(cmd: list[str], **kw) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr[-4000:])
        raise SystemExit(f'failed: {" ".join(cmd)}')
    return proc.stdout


def memory_ranges(dts: str) -> list[tuple[int, int]]:
    """The /memory reg cells, as (base, size) pairs, from the decompiled tree."""
    inside = False
    depth = 0
    for line in dts.splitlines():
        stripped = line.strip()
        if not inside:
            if stripped.startswith('memory {') and line.startswith('\t') and not line.startswith('\t\t'):
                inside = True
                depth = 1
            continue
        depth += stripped.count('{') - stripped.count('}')
        if stripped.startswith('reg = <') and depth == 1:
            cells = [int(c, 16) for c in stripped[len('reg = <'):].rstrip('>;').split()]
            if len(cells) % 4:
                raise SystemExit(f'/memory reg has {len(cells)} cells, not pairs of 64-bit base/size')
            return [(cells[i] << 32 | cells[i + 1], cells[i + 2] << 32 | cells[i + 3])
                    for i in range(0, len(cells), 4)]
        if depth <= 0:
            break
    raise SystemExit('/memory has no reg property: the dump is not the live merged tree')


def cpu_count(dts: str) -> int:
    """CPU nodes, counted by device_type the way dtc writes it under each cpu@ node."""
    return sum(1 for line in dts.splitlines() if line.strip() == 'device_type = "cpu";')


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--facts', help='device-facts stamp directory (default: newest)')
    parser.add_argument('--out', default='build/boot-fdt/onyx-boot-fdt.dtb')
    parser.add_argument('--check', action='store_true', help='verify the existing output only')
    args = parser.parse_args()

    device = device_root()
    facts = Path(args.facts) if args.facts else newest_facts(device)
    if not facts.is_absolute():
        facts = (device / facts).resolve()
    out = Path(args.out)
    if not out.is_absolute():
        out = Path.cwd() / out

    if args.check:
        if not out.is_file():
            raise SystemExit(f'{out} missing; run without --check first')
    else:
        dt2dts = device / 'scripts/dt2dts.py'
        if not dt2dts.is_file():
            raise SystemExit(f'{dt2dts} missing: the dump-to-DTS writer is part of the device repository')
        out.parent.mkdir(parents=True, exist_ok=True)
        dts = out.with_suffix('.dts')
        run([sys.executable, str(dt2dts), str(facts / 'device-tree'), '-o', str(dts)])
        # dtc warns about vendor bindings the firmware never reads; only a hard error stops us.
        run(['dtc', '-I', 'dts', '-O', 'dtb', '-o', str(out), str(dts)])
        dts.unlink()

    blob = out.read_bytes()
    if blob[:4] != b'\xd0\x0d\xfe\xed':
        raise SystemExit(f'{out} is not a flattened device tree')
    declared = int.from_bytes(blob[4:8], 'big')
    if declared != len(blob):
        raise SystemExit(f'{out}: header says {declared} bytes, file is {len(blob)}')
    if len(blob) < 100_000:
        raise SystemExit(f'{out} is {len(blob)} bytes: a live tree is hundreds of KiB, '
                         'a minimal payload tree is what makes the ABL return to fastboot')

    dts_back = run(['dtc', '-I', 'dtb', '-O', 'dts', str(out)])
    if MODEL not in dts_back:
        raise SystemExit(f'model does not contain {MODEL!r}: not the onyx tree')
    if '/plugin/' in dts_back.split('__symbols__')[0][:400]:
        raise SystemExit(f'{out} is an overlay, not a merged tree')

    facts_json = json.loads((facts / 'facts.json').read_text())
    described = facts_json['memory']['regions']
    ranges = memory_ranges(dts_back)
    if len(ranges) != len(described):
        raise SystemExit(f'{out} has {len(ranges)} DRAM ranges, the facts file records {len(described)}')
    for (base, size), row in zip(ranges, described):
        if (base, size) != (int(row['base'], 16), int(row['size'], 16)):
            raise SystemExit(f'DRAM range {base:#x}+{size:#x} does not match the facts file '
                             f'{row["base"]}+{row["size"]}')
    cpus = cpu_count(dts_back)
    if cpus < 8:
        raise SystemExit(f'{out} describes {cpus} CPUs, the SoC has 8')

    report = {
        'source': str(facts.relative_to(device)),
        'output': str(out),
        'bytes': len(blob),
        'sha256': sha256(out),
        'model': MODEL,
        'dram_ranges': len(ranges),
        'dram_total': hex(sum(size for _, size in ranges)),
        'cpus': cpus,
        'note': 'Live device tree as the boot image firmware FDT, following the kebab record: '
                'the minimal payload tree and vendor trees return the unit to fastboot.',
    }
    if not args.check:
        out.with_suffix('.json').write_text(json.dumps(report, indent=2) + '\n')
    print(f'{out} ({len(blob)} bytes, sha256 {report["sha256"]})')
    print(f'  {cpus} CPUs, {len(ranges)} DRAM ranges, {report["dram_total"]} total, from {report["source"]}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
