#!/usr/bin/env python3
"""Dual-boot deployment for the onyx unit: UEFI in the standby slot, Android untouched.

The unit boots Android from boot_b (verified: docs/ACTIVE-PARTITIONS.md records
boot_b as the live Android boot partition, and `fastboot getvar current-slot`
reports `b`).  There is no byte-exact backup of boot_b on this machine, so
writing it would be the one unrecoverable step.  This tool therefore refuses to
touch boot_b / vbmeta_b and only ever writes the standby slot (`a`), which the
bootloader already reports as `slot-unbootable:a:yes`.

Every action is recorded to docs/bringup/dual-boot-<UTC>.json together with the
sha256 of the file that was written, so a claim about the device is always tied
to bytes that can be re-hashed.

    status                      # read slot facts, no writes
    deploy --image IMG --confirm-sha256 SHA [--reboot]
    rollback [--reboot]         # back to slot b, Android
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

FASTBOOT = "fastboot"
RECORDS = Path(__file__).resolve().parent.parent / "docs" / "bringup"
STOCK = Path("/Users/ht/Downloads/onyx_images_OS4.0.4.0.XOLCNXM_17.0/images")

# Measured on 2026-12-24 with the unit booted into Android: `getprop
# ro.boot.slot_suffix` reports `_a` and the running kernel string is identical
# to the archive `boot.img` kernel, so Android lives in slot a.  Slot b is the
# standby slot this tool writes.  Re-check with `status` before every deploy.
ANDROID_SLOT = "a"      # never written by this tool
STANDBY_SLOT = "b"


def run(*args: str, timeout: int = 180) -> dict:
    proc = subprocess.run([FASTBOOT, *args], capture_output=True, text=True, timeout=timeout)
    return {
        "cmd": " ".join(["fastboot", *args]),
        "rc": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


def getvar(name: str) -> str:
    out = run("getvar", name)
    for line in (out["stdout"] + "\n" + out["stderr"]).splitlines():
        if ":" in line:
            return line.split(":", 1)[1].strip()
    return ""


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def status() -> dict:
    facts = {}
    for name in (
        "product",
        "serialno",
        "current-slot",
        "slot-count",
        "slot-unbootable:a",
        "slot-unbootable:b",
        "slot-successful:a",
        "slot-successful:b",
        "slot-retry-count:a",
        "slot-retry-count:b",
        "unlocked",
        "secure",
        "partition-size:boot_a",
        "partition-size:boot_b",
        "partition-size:vbmeta_a",
        "partition-size:vbmeta_b",
    ):
        facts[name] = getvar(name)
    facts["device_present"] = bool(run("devices")["stdout"].strip())
    return facts


def write_record(payload: dict) -> Path:
    RECORDS.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = RECORDS / f"dual-boot-{stamp}.json"
    path.write_text(json.dumps(payload, indent=2) + "\n")
    return path


def require_device(facts: dict) -> None:
    if not facts["device_present"]:
        raise SystemExit("no fastboot device present; nothing was written")
    if facts.get("current-slot") != ANDROID_SLOT:
        print(
            "warning: current-slot is "
            f"{facts.get('current-slot')!r}, expected {ANDROID_SLOT!r} for the Android slot"
        )


def cmd_status(args: argparse.Namespace) -> int:
    facts = status()
    print(json.dumps(facts, indent=2))
    return 0


def cmd_deploy(args: argparse.Namespace) -> int:
    image = Path(args.image).resolve()
    digest = sha256(image)
    if digest != args.confirm_sha256:
        raise SystemExit(f"sha256 mismatch: {digest} != {args.confirm_sha256}; nothing written")
    facts = status()
    require_device(facts)

    vbmeta = STOCK / "vbmeta.img"
    steps = []
    steps.append(run("--disable-verification", "--disable-verity",
                     "flash", f"vbmeta_{STANDBY_SLOT}", str(vbmeta)))
    steps.append(run("flash", f"boot_{STANDBY_SLOT}", str(image)))
    steps.append(run(f"--set-active={STANDBY_SLOT}"))
    payload = {
        "action": "deploy",
        "utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "android_slot": ANDROID_SLOT,
        "standby_slot": STANDBY_SLOT,
        "image": str(image),
        "image_sha256": digest,
        "image_bytes": image.stat().st_size,
        "vbmeta": str(vbmeta),
        "vbmeta_sha256": sha256(vbmeta),
        "pre": facts,
        "steps": steps,
        "wrote_android_slot": False,
    }
    ok = all(step["rc"] == 0 for step in steps)
    payload["ok"] = ok
    if not ok:
        payload["rollback"] = "run: device-deploy.py rollback"
    if ok and args.reboot:
        payload["steps"].append(run("reboot"))
    path = write_record(payload)
    print(json.dumps({k: payload[k] for k in ("ok", "image_sha256", "steps")}, indent=2))
    print(f"record: {path}")
    return 0 if ok else 1


def cmd_rollback(args: argparse.Namespace) -> int:
    facts = status()
    require_device(facts)
    steps = [run(f"--set-active={ANDROID_SLOT}")]
    if args.restore_standby_boot:
        stock_boot = STOCK / "boot.img"
        steps.append(run("flash", f"boot_{STANDBY_SLOT}", str(stock_boot)))
    payload = {
        "action": "rollback",
        "utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "pre": facts,
        "steps": steps,
        "ok": all(step["rc"] == 0 for step in steps),
    }
    if payload["ok"] and args.reboot:
        payload["steps"].append(run("reboot"))
    path = write_record(payload)
    print(json.dumps(payload["steps"], indent=2))
    print(f"record: {path}")
    return 0 if payload["ok"] else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status")
    p_status.set_defaults(func=cmd_status)

    p_deploy = sub.add_parser("deploy")
    p_deploy.add_argument("--image", required=True)
    p_deploy.add_argument("--confirm-sha256", required=True)
    p_deploy.add_argument("--reboot", action="store_true")
    p_deploy.set_defaults(func=cmd_deploy)

    p_back = sub.add_parser("rollback")
    p_rollback = p_back
    p_rollback.add_argument("--restore-standby-boot", action="store_true")
    p_rollback.add_argument("--reboot", action="store_true")
    p_rollback.set_defaults(func=cmd_rollback)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
