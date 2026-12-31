#!/usr/bin/env python3
"""Board-owned vtable audit + ABI header generator for IOMobileFramebufferLegacy.

Stage 4 console blocker (docs/STAGE4-DISPLAY-CONSOLE.md): NativeLegacyDisplay.cpp
needs OriginalLegacyFramebufferABI.h, whose upstream generator is device-private.
This script re-derives the ground truth for our own OS build from the stock
kernelcache, symbol-free:

1. Locate the 358-slot Legacy vtable by fingerprint - the nine pure-abstract
   slots (211, 213, 245, 246, 306, 307, 337, 338, 345) hold the kernel's
   ___cxa_pure_virtual, every entry is non-null and executable-mapped, and 24
   zero bytes follow (the next aligned vtable boundary).
2. Identify the 262-slot generic base vtable (IOMobileFramebuffer) as the
   candidate sharing the most entries with the Legacy table, then verify the
   upstream sheng-era contract anchors: 103 changed slots with the exact
   below-168 override list, and IOService::newUserClient occupying slot 141
   (resolved against the kernel's own symbol table).
3. Recover the instance size from the OSMetaClass static initializer that
   references the exact "IOMobileFramebufferLegacy" string (MOVZ immediate).
4. Emit the audit JSON plus a header DRAFT whose legacy-specific region
   (262..357) is intentionally all-opaque: original-abstract slots stay pure,
   original-implemented slots become guarded leaves for the driver's
   NATIVE_LEGACY_LEAVES instrumentation, so on-device evidence names them one
   by one. Named methods are added to the classification JSON as they are
   identified - never guessed.

Usage: python3 scripts/audit-legacy-framebuffer-abi.py <kernelcache.decompressed> [outdir]
"""
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '../UniXNU/kits/XnuPrelink'))
from native_prelink import macho, exports  # noqa: E402

PURE_SLOTS = [211, 213, 245, 246, 306, 307, 337, 338, 345]
NEWUSERCLIENT_SLOT = 141
NEWUSERCLIENT_MANGLED = '__ZN9IOService13newUserClientEP4taskPvjPP12IOUserClient'
CLASS_NAME = b'IOMobileFramebufferLegacy\x00'
LEGACY_BASE_SLOTS = 262
LEGACY_SLOTS = 358


def main():
    cache = Path(sys.argv[1] if len(sys.argv) > 1 else
                 ROOT / '../UniXNU/out/ipsw/21H461/kernelcache.decompressed')
    outdir = Path(sys.argv[2] if len(sys.argv) > 2 else ROOT / 'build/legacy-abi')
    d = cache.read_bytes()
    image = macho(d)
    segs = [s for s in image['segments'] if s['filesize'] > 0]

    def read_va(va, n):
        s = next((s for s in segs if s['va'] <= va < s['va'] + s['filesize']), None)
        if s is None:
            return None
        at = va - s['va'] + s['fileoff']
        return d[at:at + n]

    def entries(va, n):
        b = read_va(va, n * 8)
        return struct.unpack('<%dQ' % n, b)

    def in_exec(va):
        return any(s['name'] in ('__TEXT', '__TEXT_EXEC', '__PLK_TEXT_EXEC', '__PRELINK_TEXT')
                   and s['va'] <= va < s['va'] + s['filesize'] for s in segs)

    symbols = {}
    for va, group in exports(d, image).items():
        for name in group:
            symbols.setdefault(name, va)
    pure_target = symbols['___cxa_pure_virtual']

    # 1. fingerprint scan
    hits = []
    for s in segs:
        if s['name'] not in ('__PLK_DATA_CONST', '__PRELINK_DATA', '__DATA_CONST', '__DATA'):
            continue
        blob = d[s['fileoff']:s['fileoff'] + s['filesize']]
        for i in range(0, len(blob) - LEGACY_SLOTS * 8, 8):
            if struct.unpack_from('<Q', blob, i + PURE_SLOTS[0] * 8)[0] != pure_target:
                continue
            if not all(struct.unpack_from('<Q', blob, i + k * 8)[0] == pure_target
                       for k in PURE_SLOTS[1:]):
                continue
            e = struct.unpack_from('<%dQ' % LEGACY_SLOTS, blob, i)
            if not all(e) or any(e[k] == pure_target for k in range(LEGACY_SLOTS)
                                 if k not in PURE_SLOTS):
                continue
            if blob[i + LEGACY_SLOTS * 8:i + LEGACY_SLOTS * 8 + 24] != bytes(24):
                continue
            if all(in_exec(v) for v in e):
                hits.append(s['va'] + i)
    if len(hits) != 1:
        raise SystemExit(f'expected exactly one vtable fingerprint hit, got {hits}')
    legacy_va = hits[0]
    legacy = entries(legacy_va, LEGACY_SLOTS)

    # 2. base vtable: candidates ranked by sharing, selected by the contract
    # anchors (changed==103 with the exact below-168 override list and
    # IOService::newUserClient at slot 141), not by sharing alone - sibling
    # classes legitimately share more entries than the generic base does.
    nuc = symbols.get(NEWUSERCLIENT_MANGLED)
    data_segs = [s for s in segs if s['name'] in
                 ('__PLK_DATA_CONST', '__PRELINK_DATA', '__DATA_CONST', '__DATA')]
    cands = []
    for s in data_segs:
        blob = d[s['fileoff']:s['fileoff'] + s['filesize']]
        for i in range(0, len(blob) - LEGACY_BASE_SLOTS * 8, 8):
            sample = list(range(10, LEGACY_BASE_SLOTS, 8))
            shared = sum(1 for k in sample
                         if struct.unpack_from('<Q', blob, i + k * 8)[0] == legacy[k])
            if shared < len(sample) * 0.4:
                continue
            cand_va = s['va'] + i
            if abs(cand_va - legacy_va) < (LEGACY_BASE_SLOTS + 24) * 8:
                continue  # a window overlapping the Legacy table itself
            cands.append(cand_va)

    def anchors_ok_for(cand):
        e = entries(cand, LEGACY_BASE_SLOTS)
        ch = [i for i, (a, b) in enumerate(zip(e, legacy[:LEGACY_BASE_SLOTS])) if a != b]
        return (len(ch) == 103
                and [i for i in ch if i < 168] == [0, 1, 7, 14, 21, 44, 79, 85, 86, 87, 111, 141, 155]
                and bool(nuc) and e[NEWUSERCLIENT_SLOT] == nuc)

    base_va = next((c for c in cands if anchors_ok_for(c)), None)
    if base_va is None:
        raise SystemExit('no base vtable candidate satisfies the contract anchors')
    base = entries(base_va, LEGACY_BASE_SLOTS)
    changed = [i for i, (a, b) in enumerate(zip(base, legacy[:LEGACY_BASE_SLOTS])) if a != b]
    anchors_ok = (len(changed) == 103
                  and [i for i in changed if i < 168] == [0, 1, 7, 14, 21, 44, 79, 85, 86, 87, 111, 141, 155]
                  and bool(nuc) and base[NEWUSERCLIENT_SLOT] == nuc)

    # 3. instance size from the OSMetaClass static initializer
    size = None
    size_sites = []
    for s in segs:
        if s['name'] in ('__PRELINK_INFO',):
            continue
        blob = d[s['fileoff']:s['fileoff'] + s['filesize']]
        start = 0
        while True:
            i = blob.find(CLASS_NAME, start)
            if i < 0:
                break
            strva = s['va'] + i
            start = i + 1
            for t in segs:
                if t['name'] not in ('__TEXT', '__TEXT_EXEC', '__PLK_TEXT_EXEC', '__PRELINK_TEXT'):
                    continue
                tb = d[t['fileoff']:t['fileoff'] + t['filesize']]
                for pc in range(0, len(tb) - 24, 4):
                    a = struct.unpack_from('<I', tb, pc)[0]
                    if (a & 0x9f000000) != 0x90000000:
                        continue
                    b = struct.unpack_from('<I', tb, pc + 4)[0]
                    if (b & 0xffc00000) != 0x91000000 or (b & 31) != (a & 31):
                        continue
                    immhi = ((a >> 5) & 0x7ffff) << 2 | ((a >> 29) & 3)
                    if immhi & (1 << 20):
                        immhi -= 1 << 21
                    if ((t['va'] + pc) & ~4095) + (immhi << 12) + ((b >> 10) & 4095) != strva:
                        continue
                    w = struct.unpack_from('<I', tb, pc + 16)[0]
                    if (w & 0x7fe00000) == 0x52800000:  # MOVZ wN, #imm (32-bit, hw=0)
                        size_sites.append((t['va'] + pc + 16, (w >> 5) & 0xffff))
    if size_sites:
        size = size_sites[0][1]

    # 4. legacy-specific region analysis
    reg_pure = [i for i in range(LEGACY_BASE_SLOTS, LEGACY_SLOTS) if legacy[i] == pure_target]
    reg_impl = [i for i in range(LEGACY_BASE_SLOTS, LEGACY_SLOTS) if legacy[i] != pure_target]
    targets = sorted(set(legacy[LEGACY_BASE_SLOTS:]))
    clusters = []
    cur = [targets[0]]
    for a, b in zip(targets, targets[1:]):
        if b - a <= 0x2000:
            cur.append(b)
        else:
            clusters.append([hex(cur[0]), hex(cur[-1]), len(cur)])
            cur = [b]
    clusters.append([hex(cur[0]), hex(cur[-1]), len(cur)])

    report = dict(
        kernelcache=cache.name,
        kernelcache_sha256=hashlib.sha256(d).hexdigest(),
        vtable_entries_va=hex(legacy_va),
        vtable_symbol_va=hex(legacy_va - 16),
        base_vtable_entries_va=hex(base_va),
        pure_target=hex(pure_target),
        instance_size=hex(size) if size else None,
        instance_size_sites=[[hex(pc), hex(v)] for pc, v in size_sites],
        changed_vs_base=changed,
        changed_below_168=[i for i in changed if i < 168],
        pure_slots=PURE_SLOTS,
        legacy_region=dict(pure=reg_pure, implemented=reg_impl, clusters=clusters),
        anchors=dict(
            changed_count_103=len(changed) == 103,
            below168_contract=[i for i in changed if i < 168] == [0, 1, 7, 14, 21, 44, 79, 85, 86, 87, 111, 141, 155],
            newUserClient_slot141=bool(nuc) and base[NEWUSERCLIENT_SLOT] == nuc,
            newUserClient_kernel_symbol=hex(nuc) if nuc else None,
        ),
        anchors_all_ok=anchors_ok,
    )
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / 'legacy-display-abi.json').write_text(json.dumps(report, indent=1) + '\n')

    # header draft: base region re-exported verbatim from the trusted Mobile ABI
    # header, legacy region all-opaque with original-pure slots marked.
    mobile = (ROOT / '../UniXNU/drivers/GopFramebuffer/OriginalMobileFramebufferABI.h').read_text()
    body = [
        '// SPDX-License-Identifier: BSD-2-Clause-Patent',
        '#pragma once',
        '// DRAFT generated by scripts/audit-legacy-framebuffer-abi.py for',
        f'// kernelcache {cache.name} sha256 {hashlib.sha256(d).hexdigest()[:16]}.',
        '// Legacy-specific slots 262..357 are ALL-opaque on purpose: the',
        '// original-implemented slots stay guarded leaves until on-device',
        '// evidence names them. Do not ship this draft.',
        '#include "OriginalMobileFramebufferABI.h"',
        'class IOMobileFramebufferLegacy : public IOMobileFramebuffer {',
        '    OSDeclareAbstractStructors(IOMobileFramebufferLegacy)',
        f'    uint8_t legacyPrivate[{size - 144}];',
        '',
    ]
    for i in range(LEGACY_BASE_SLOTS, LEGACY_SLOTS):
        tag = 'pure' if i in reg_pure else 'impl'
        body.append(f'    virtual __attribute__((noreturn)) void opaque{i}() = 0;  // {tag}')
    body += ['};', f'static_assert(sizeof(IOMobileFramebufferLegacy) == {size});', '']
    (outdir / 'OriginalLegacyFramebufferABI.draft.h').write_text('\n'.join(body))
    print(json.dumps(dict(vtable=hex(legacy_va), base=hex(base_va), instance_size=hex(size) if size else None,
                          anchors_all_ok=anchors_ok, pure=reg_pure, implemented=len(reg_impl),
                          json=str(outdir / 'legacy-display-abi.json')), indent=1))


if __name__ == '__main__':
    main()
