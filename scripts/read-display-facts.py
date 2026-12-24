#!/usr/bin/env python3
"""Read the display pipeline's own numbers out of the device-tree dump.

The firmware scout (patches/uefi/0030..0033) has to know three things about
this board before it can read a single register: where the MDP/DPU block is,
which pipe offsets the DPU actually populates, and which DISP_CC registers are
the display GDSCs. All three are in the stock device tree that
scripts/collect-device-facts.sh pulls off the phone, and two of them were
guessed from sibling platforms before (0x0AE00000 for "MDSS", six pipes at a
0x400 stride, 0x80 for the source-window registers). This script writes them
down as one machine-readable file so the patches can be checked against the
device instead of against a habit.

Cells are big-endian 32-bit words, the format /proc/device-tree uses. Strings
are NUL-separated. A node that is missing is reported as null rather than
invented.

usage: scripts/read-display-facts.py [--device-tree DIR] [--json PATH]
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

MDP = "soc/qcom,mdss_mdp@ae00000"

# Properties the firmware patch actually reads or copies a constant from.
SDE_CELLS = [
    "qcom,sde-off",
    "qcom,sde-sspp-off",
    "qcom,sde-sspp-src-size",
    "qcom,sde-sspp-csc-off",
    "qcom,sde-sspp-qseed-off",
    "qcom,sde-ctl-off",
    "qcom,sde-mixer-off",
    "qcom,sde-mixer-size",
    "qcom,sde-intf-off",
    "qcom,sde-pp-off",
    "qcom,sde-dspp-off",
    "qcom,sde-dspp-top-off",
    "qcom,sde-wb-off",
    "qcom,sde-dsc-off",
    "qcom,sde-vbif-off",
    "qcom,sde-cdm-off",
    "qcom,sde-uidle-off",
]
SDE_STRINGS = ["qcom,sde-sspp-type"]

# Nodes whose reg list is a physical base the firmware must agree with.
NODES = {
    "mdp": MDP,
    "dsi_ctrl0": "soc/qcom,mdss_dsi_ctrl0@ae94000",
    "dsi_ctrl1": "soc/qcom,mdss_dsi_ctrl1@ae96000",
    "dsi_phy0": "soc/qcom,mdss_dsi_phy0@ae95500",
    "dsi_phy1": "soc/qcom,mdss_dsi_phy1@ae97500",
    "gdsc_core": "soc/qcom,gdsc@af09000",
    "gdsc_int2": "soc/qcom,gdsc@af0b000",
}


def cells(path: Path) -> list[int] | None:
    if not path.is_file():
        return None
    data = path.read_bytes()
    if len(data) % 4:
        # A mixed-length property (strings with padding) is not a cell list.
        return None
    return list(struct.unpack(">" + "I" * (len(data) // 4), data))


def strings(path: Path) -> list[str] | None:
    if not path.is_file():
        return None
    return [part.decode("ascii", "replace") for part in path.read_bytes().split(b"\0") if part]


def regs(node: Path) -> list[dict] | None:
    """reg with names, when the node bothers to name its windows."""
    raw = cells(node / "reg")
    if raw is None:
        return None
    names = strings(node / "reg-names")
    if names and len(names) * 2 == len(raw):
        pairs = [(names[i], raw[2 * i], raw[2 * i + 1]) for i in range(len(names))]
    else:
        pairs = [(f"reg{i}", raw[2 * i], raw[2 * i + 1]) for i in range(len(raw) // 2)]
    return [{"name": n, "base": f"0x{b:X}", "size": f"0x{s:X}"} for n, b, s in pairs]


def newest_device_tree() -> Path | None:
    dumps = sorted((ROOT / "inputs" / "device-facts").glob("*/device-tree"))
    return dumps[-1] if dumps else None


def read(dt: Path) -> dict:
    facts: dict = {"source": str(dt), "nodes": {}, "sde": {}, "gdsc": {}}
    for key, rel in NODES.items():
        node = dt / rel
        facts["nodes"][key] = {
            "tree_path": "/" + rel,
            "compatible": strings(node / "compatible"),
            "reg": regs(node) if node.is_dir() else None,
        }
        if key.startswith("gdsc"):
            raw = cells(node / "reg")
            facts["gdsc"][key] = {
                "reg": [f"0x{v:X}" for v in raw] if raw else None,
                "name": (strings(node / "regulator-name") or [None])[0],
                "retain_regs": (node / "qcom,retain-regs").exists(),
            }
    mdp = dt / MDP
    for prop in SDE_CELLS:
        value = cells(mdp / prop)
        if value is not None:
            facts["sde"][prop] = [f"0x{v:X}" for v in value]
    for prop in SDE_STRINGS:
        value = strings(mdp / prop)
        if value is not None:
            facts["sde"][prop] = value
    return facts


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--device-tree", type=Path, help="pulled /proc/device-tree copy")
    ap.add_argument("--json", type=Path, default=ROOT / "docs" / "inputs" / "display-facts.json")
    args = ap.parse_args(argv)

    dt = args.device_tree or newest_device_tree()
    if dt is None or not dt.is_dir():
        print("no device-tree dump: pass --device-tree or run scripts/collect-device-facts.sh",
              file=sys.stderr)
        return 2
    facts = read(dt)
    if facts["nodes"]["mdp"]["reg"] is None:
        print(f"{dt} has no {MDP}/reg - not a device-tree dump", file=sys.stderr)
        return 2
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(facts, indent=2) + "\n")
    sspp = facts["sde"].get("qcom,sde-sspp-off", [])
    print(f"mdp {facts['nodes']['mdp']['reg'][0]['base']} "
          f"+{facts['nodes']['mdp']['reg'][0]['size']}, "
          f"{len(sspp)} source pipes {sspp}")
    print(f"gdsc {facts['gdsc']['gdsc_core']['reg']} {facts['gdsc']['gdsc_core']['name']}, "
          f"{facts['gdsc']['gdsc_int2']['reg']} {facts['gdsc']['gdsc_int2']['name']}")
    print(f"written {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
