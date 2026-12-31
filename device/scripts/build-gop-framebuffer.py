#!/usr/bin/env python3
"""Build the GopFramebuffer display archives for onyx.

GopFramebuffer's builder is device-private upstream (verified on sheng only), so
the board owns the build, the same way houji owns build-houji-display-hid.py:
compile both drivers through the IOPlatformExpert compile-record replay
(scripts/build-arm-driver.py, LLVM replay clang per the local UniXNU patch) and
place the .late.a names the kernel link script force-loads when
CONFIG_XNU_NATIVE_MOBILE_DISPLAY / CONFIG_XNU_NATIVE_LEGACY_DISPLAY are on.

Runs with cwd = the assembled build tree (ctx.tree), invoked by the kernel build
as the board archive command "device:scripts/build-gop-framebuffer.py".
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

TREE = Path.cwd()
DRIVER_DIR = TREE / 'drivers' / 'GopFramebuffer'
BUILD_ARM = TREE / 'scripts' / 'build-arm-driver.py'
MOBILE_OUT = TREE / 'build' / 'gop-framebuffer'
LEGACY_OUT = TREE / 'build' / 'native-legacy-display'

SOURCES = sorted(
    str(p.relative_to(TREE)) for p in DRIVER_DIR.iterdir()
    if p.is_file() and p.suffix in ('.cpp', '.h')
)


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build_driver(component, out_dir, archive_name):
    subprocess.run([sys.executable, str(BUILD_ARM), component], check=True,
                   cwd=str(TREE))
    plain = out_dir / archive_name
    late = out_dir / archive_name.replace('.a', '.late.a')
    shutil.copyfile(plain, late)
    report = {
        'archive_sha256': sha256_file(late),
        'source_sha256': {name: sha256_file(TREE / name) for name in SOURCES},
        'late_of': archive_name,
    }
    (out_dir / 'build-report.json').write_text(json.dumps(report, indent=1) + '\n')
    print(f'gop-framebuffer: {late.name} {report["archive_sha256"][:16]}')


def main():
    if not DRIVER_DIR.is_dir():
        raise SystemExit(f'GopFramebuffer sources missing: {DRIVER_DIR}; run unixnu fetch')
    env = dict(os.environ)
    if not env.get('PATH', '').startswith('/usr/local/opt/llvm/bin'):
        # The replay clang must accept the newer -Wno-* flags (local UniXNU patch
        # adds -Wno-unknown-warning-option, but keep the LLVM-first PATH too).
        env['PATH'] = '/usr/local/opt/llvm/bin:/usr/local/bin:' + env.get('PATH', '')
    os.environ.update(env)
    MOBILE_OUT.mkdir(parents=True, exist_ok=True)
    LEGACY_OUT.mkdir(parents=True, exist_ok=True)
    build_driver('NativeMobileDisplay', MOBILE_OUT, 'libGopFramebuffer.a')
    build_driver('NativeLegacyDisplay', LEGACY_OUT, 'libNativeLegacyDisplay.a')


if __name__ == '__main__':
    main()
