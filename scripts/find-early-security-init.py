#!/usr/bin/env python3
"""Derive the early security initializer address for a prelinked kernelcache.

The XNU prelink hook (`_NativePrelinkEarlySecurityInit`) runs one original
component routine before MAC policy lockdown, right after that component's
kmod start.  For AppleMobileFileIntegrity the routine is "the one that
registers the MAC policy": it builds a mac_policy_conf whose mpc_name is
"Apple Mobile File Integrity" and calls mac_policy_register.

A shipped kernelcache is stripped (module nsyms = 0), so the address is not
read from a symbol table.  This script recovers it from code structure:

  1. parse __PRELINK_INFO, take the component's `_PrelinkExecutableLoadAddr`
     and parse its Mach-O inside the collection;
  2. resolve the component's `__TEXT_EXEC` stub island (`adrp x16; ldr x16,
     [x16, #imm]; br x16`) against the kernel's dyld export trie, which turns
     every kernel call in the component into a named target;
  3. find every call site whose target symbol is `_mac_policy_register`;
  4. walk those sites back to their function entry: a `bl` target inside the
     module whose recursive descent reaches the call site and whose first
     instruction is a prologue;
  5. assert the result satisfies the kernel hook's own preconditions
     (4-byte aligned, inside an `initprot == r-x` / `!maxprot & w` segment,
     `AppleSecurityExtension` true, and four bytes of code behind it).

Nothing here is guessed: every step prints what it read, and the chosen
address is the only one that satisfies all of them.  The value is the
*original* (unslid) address -- `emit_prelink.emit()` adds the profile slide.

Usage:
    python scripts/find-early-security-init.py <thin kernelcache>
        [--identifier com.apple.driver.AppleMobileFileIntegrity]
        [--json out.json]
"""

import argparse
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'UniXNU' / 'kits' / 'XnuPrelink'))

from native_prelink import backed_offset, exports, macho, unserialize_xml  # noqa: E402

try:
    import capstone
except ImportError:  # pragma: no cover
    raise SystemExit('needs capstone: .venv/bin/pip install capstone')

RX = 5           # VM_PROT_READ | VM_PROT_EXECUTE
STUB = 12        # adrp x16; ldr x16, [x16, #imm]; br x16


def stub_island(data, segment, base):
    """Return {stub_va: (resolved_va, symbol)} for a segment's call stubs."""
    code = data[base:base + segment['filesize']]
    out = {}
    offset = 0
    while offset + STUB <= len(code):
        w0, w1, w2 = struct.unpack_from('<III', code, offset)
        if (w0 & 0x9f00001f) == 0x90000010 and (w1 & 0xffc003ff) == 0xf9400210 and w2 == 0xd61f0200:
            imm = (((w0 >> 5) & 0x7ffff) << 2) | ((w0 >> 29) & 3)
            if imm & 0x100000:
                imm -= 0x200000
            page = ((segment['va'] + offset) & ~0xfff) + (imm << 12)
            slot = page + ((w1 >> 10) & 0xfff) * 8
            try:
                target = struct.unpack_from('<Q', data, backed_offset(_SEGMENTS, slot, 8, len(data)))[0]
            except ValueError:
                target = None
            out[segment['va'] + offset] = (target, _NAMES.get(target))
            offset += STUB
        else:
            offset += 4
    return out


def is_prologue(insn):
    return (insn.mnemonic in ('bti', 'pacibsp')
            or (insn.mnemonic == 'sub' and insn.op_str.startswith('sp, sp, #'))
            or (insn.mnemonic == 'stp' and 'x29, x30, [sp, #-' in insn.op_str))


def descent(md, code, base, start, limit=20000):
    """Recursive descent over direct control flow from `start`; returns seen addresses."""
    seen = set()
    todo = [start]
    while todo and len(seen) < limit:
        va = todo.pop()
        while base <= va < base + len(code) and va not in seen:
            insn = next(md.disasm(code[va - base:va - base + 4], va, 1), None)
            if insn is None:
                break
            seen.add(va)
            mnemonic = insn.mnemonic
            if mnemonic == 'b':
                todo.append(insn.operands[0].imm)
                break
            if mnemonic in ('bl', 'blr'):
                # both return: keep the fall-through, and follow a direct callee
                if mnemonic == 'bl':
                    todo.append(insn.operands[0].imm)
                va += 4
                continue
            if mnemonic in ('br', 'ret'):
                break
            if mnemonic.startswith('b.') or mnemonic in ('cbz', 'cbnz', 'tbz', 'tbnz'):
                for operand in insn.operands:
                    if operand.type == capstone.arm64.ARM64_OP_IMM:
                        todo.append(operand.imm)
            va += 4
    return seen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernelcache', type=Path)
    parser.add_argument('--identifier', default='com.apple.driver.AppleMobileFileIntegrity')
    parser.add_argument('--json', type=Path)
    args = parser.parse_args()

    data = args.kernelcache.read_bytes()
    if len(data) >= 4 and struct.unpack_from('>I', data, 0)[0] in (0xcafebabe, 0xbebafeca):
        raise SystemExit('input is a fat file; lipo -thin arm64 it first')

    global _SEGMENTS, _NAMES
    image = macho(data)
    _SEGMENTS = image['segments']
    _NAMES = {}
    for address, names in exports(data, image).items():
        for name in names:
            _NAMES.setdefault(address, name)

    info = next(s for s in _SEGMENTS if s['name'] == '__PRELINK_INFO')
    at = backed_offset(_SEGMENTS, info['va'], info['filesize'], len(data))
    metadata = unserialize_xml(data[at:at + info['filesize']])
    entries = {e['CFBundleIdentifier']: e for e in metadata['_PrelinkInfoDictionary']}
    if args.identifier not in entries:
        raise SystemExit(f'{args.identifier} not in __PRELINK_INFO')
    entry = entries[args.identifier]
    if entry.get('AppleSecurityExtension') is not True:
        raise SystemExit(f'{args.identifier} does not carry AppleSecurityExtension')

    load = entry['_PrelinkExecutableLoadAddr']
    module = macho(data, backed_offset(_SEGMENTS, load, 32, len(data)))
    exec_segment = next(s for s in module['segments'] if s['name'] == '__TEXT_EXEC')
    code_off = backed_offset(_SEGMENTS, exec_segment['va'], exec_segment['filesize'], len(data))
    code = data[code_off:code_off + exec_segment['filesize']]

    stubs = stub_island(data, exec_segment, code_off)
    named = sum(1 for _, name in stubs.values() if name)
    register_stubs = [va for va, (_, name) in stubs.items() if name == '_mac_policy_register']
    if len(register_stubs) != 1:
        raise SystemExit(f'expected one mac_policy_register stub, found {len(register_stubs)}')

    call_sites = []
    offset = 0
    while offset < len(code):
        word, = struct.unpack_from('<I', code, offset)
        if (word & 0xfc000000) == 0x94000000:
            imm = word & 0x3ffffff
            if imm & 0x2000000:
                imm -= 0x4000000
            if exec_segment['va'] + offset + imm * 4 in register_stubs:
                call_sites.append(exec_segment['va'] + offset)
        offset += 4

    md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    md.detail = True
    targets = {}
    offset = 0
    while offset < len(code):
        word, = struct.unpack_from('<I', code, offset)
        if (word & 0xfc000000) == 0x94000000:
            imm = word & 0x3ffffff
            if imm & 0x2000000:
                imm -= 0x4000000
            target = exec_segment['va'] + offset + imm * 4
            targets.setdefault(target, []).append(exec_segment['va'] + offset)
        offset += 4

    entries_found = []
    for site in call_sites:
        for candidate in sorted((t for t in targets if t <= site), reverse=True):
            insn = next(md.disasm(code[candidate - exec_segment['va']:candidate - exec_segment['va'] + 4], candidate, 1), None)
            if insn is None or not is_prologue(insn):
                continue
            if site in descent(md, code, exec_segment['va'], candidate):
                entries_found.append((site, candidate, insn.mnemonic + ' ' + insn.op_str, targets[candidate]))
                break

    report = {
        'kernelcache': str(args.kernelcache.resolve()),
        'identifier': args.identifier,
        'apple_security_extension': True,
        'module_load_address': hex(load),
        'module_executable_size': hex(entry['_PrelinkExecutableSize']),
        'text_exec_segment': {'va': hex(exec_segment['va']), 'size': hex(exec_segment['filesize']),
                              'initprot': exec_segment['initprot'], 'maxprot': exec_segment['maxprot']},
        'stub_island_entries': len(stubs),
        'stub_island_named': named,
        'mac_policy_register_stub': [hex(x) for x in register_stubs],
        'mac_policy_register_call_sites': [hex(x) for x in call_sites],
        'entries': [{'call_site': hex(site), 'entry': hex(cand), 'prologue': text,
                     'called_from': [hex(x) for x in callers]} for site, cand, text, callers in entries_found],
    }

    if len(entries_found) != 1:
        print(json.dumps(report, indent=2))
        raise SystemExit(f'expected exactly one registering routine, derived {len(entries_found)}')

    address = entries_found[0][1]
    checks = {
        'aligned_4': address % 4 == 0,
        'inside_text_exec': exec_segment['va'] <= address and address + 4 <= exec_segment['va'] + exec_segment['filesize'],
        'initprot_rx': exec_segment['initprot'] == RX,
        'maxprot_not_writable': not exec_segment['maxprot'] & 2,
        'inside_module_segments': any(seg['va'] <= address < seg['va'] + seg['size']
                                      for seg in module['segments'] if seg['size']),
        'is_call_target': bool(entries_found[0][3]),
    }
    report['early_security_init'] = hex(address)
    report['offset_from_module_load'] = hex(address - load)
    report['module_segments'] = {seg['name']: [hex(seg['va']), hex(seg['size'])]
                                 for seg in module['segments'] if seg['size']}
    report['checks'] = checks
    if not all(checks.values()):
        print(json.dumps(report, indent=2))
        raise SystemExit('derived address fails a hook precondition: '
                         + ','.join(k for k, v in checks.items() if not v))

    print(json.dumps(report, indent=2))
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    main()
