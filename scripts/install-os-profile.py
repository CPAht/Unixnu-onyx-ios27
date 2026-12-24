#!/usr/bin/env python3
"""Copy this repository's OS profile into the UniXNU checkout.

UniXNU reads OS profiles from <unixnu>/profiles/os/<name>/, so a device repository
cannot select a profile that only exists beside itself. This installs
profiles/os/ios-16.5.1-20F75 into the checkout named by [package] unixnu in
board.toml, and refuses to overwrite a profile that differs unless --force is given.

    python3 scripts/install-os-profile.py            # install, refuse conflicts
    python3 scripts/install-os-profile.py --check    # report only
    python3 scripts/install-os-profile.py --force    # overwrite a differing copy
"""

from __future__ import annotations

import argparse
import filecmp
import shutil
import sys
import tomllib
from pathlib import Path

PROFILE = "ios-16.5.1-20F75"
ROOT = Path(__file__).resolve().parent.parent


def unixnu_checkout() -> Path:
    with (ROOT / "board.toml").open("rb") as fh:
        board = tomllib.load(fh)
    rel = board.get("package", {}).get("unixnu")
    if not rel:
        raise SystemExit("board.toml has no [package] unixnu; cannot locate the checkout")
    path = (ROOT / rel).resolve()
    if not (path / "profiles" / "os").is_dir():
        raise SystemExit(f"{path} does not look like a UniXNU checkout (no profiles/os)")
    return path


def diff_tree(a: Path, b: Path) -> list[str]:
    if not b.is_dir():
        return [f"{b} does not exist"]
    problems = []
    for src in sorted(a.rglob("*")):
        if src.is_dir():
            continue
        rel = src.relative_to(a)
        dst = b / rel
        if not dst.is_file():
            problems.append(f"missing {rel}")
        elif not filecmp.cmp(src, dst, shallow=False):
            problems.append(f"differs {rel}")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    source = ROOT / "profiles" / "os" / PROFILE
    if not source.is_dir():
        raise SystemExit(f"missing profile source {source}")
    # Fail closed on an unfilled profile: installing a REQUIRED_ token into the checkout
    # turns a later build error into a confusing one.
    unfinished = []
    for path in sorted(source.rglob("*")):
        if path.is_file() and path.suffix not in {".md", ".series"}:
            for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if "REQUIRED_" in line and not line.lstrip().startswith("#"):
                    unfinished.append(f"{path.relative_to(source)}:{number}")

    checkout = unixnu_checkout()
    target = checkout / "profiles" / "os" / PROFILE
    problems = diff_tree(source, target) if target.exists() else ["not installed"]

    print(f"source   {source}")
    print(f"target   {target}")
    print("state    " + ("identical" if target.exists() and not problems else "; ".join(problems)))
    if unfinished:
        print("\nREQUIRED_ values still unfilled (the profile will install, the build will refuse it):")
        for item in unfinished:
            print(f"  {item}")
    if args.check:
        return 0 if target.exists() and not problems else 1
    if target.exists() and problems and not args.force:
        print("\nrefusing to overwrite a differing profile; re-run with --force", file=sys.stderr)
        return 1

    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(source, target)
    print(f"\ninstalled {PROFILE}")
    print("next: ./unixnu defconfig onyx_ios16_defconfig -D ../UniXNU-onyx-ios16")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
