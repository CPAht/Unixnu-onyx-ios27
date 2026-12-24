#!/usr/bin/env python3
"""Read the pulled /proc/device-tree dump and emit the facts the port pins.

    scripts/read-device-facts.py <device-facts-dir> [-o facts.json]

Input is a directory produced by scripts/collect-device-facts.sh: `device-tree/` plus
`cmdline.txt` and `identity.txt`. Nothing here touches the phone; it is a pure function of
the dump, so the numbers in it can be recomputed by anyone holding the same dump.

What it pins, and why each one matters:

  identity      qcom,msm-id / qcom,board-id / model: the SoC id the firmware must match.
  memory        the `memory` node's reg entries, decoded to (base, size) pairs. The DTS the
                port ships had a zero-sized placeholder; DRAM on this SoC is *not* one
                contiguous window, and iOS 16's phys mapping has to be built from the real
                list.
  display       every mdss piece with its reg: dsi_ctrl0/1, dsi_phy0/1, mdp, disp_cc.
                The baseline pinned 0x0AE00000 for DSI, which SError'd; the live tree says
                the DSI controller is elsewhere.
  panel         the panel that actually probed (cmdline names it, so there is no guessing
                between the two o10u nodes), its mode (video vs command), timings and DSC.
  storage       ufshc / ufsphy / ice regs plus the by-name map, which is what decides
                whether iOS 16's UFS stack can even attach.
"""
import json
import os
import re
import sys

CELL4 = re.compile(r"\[([0-9a-f ]+)\]")


def parse_dts(text):
    """Indent-based parse: enough for a dump this script's sibling produced."""
    root = {"name": "/", "props": {}, "kids": [], "up": None}
    stack = [(root, -1)]
    for raw in text.split("\n"):
        line = raw.rstrip()
        s = line.strip()
        if not s or s.startswith("/dts-v1"):
            continue
        ind = len(line) - len(line.lstrip("\t"))
        if s == "};":
            if len(stack) > 1:
                stack.pop()
            continue
        while len(stack) > 1 and ind <= stack[-1][1]:
            stack.pop()
        if s.endswith("{"):
            node = {"name": s[:-1].strip(), "props": {}, "kids": [],
                    "up": stack[-1][0]}
            stack[-1][0]["kids"].append(node)
            stack.append((node, ind))
        elif "=" in s and s.endswith(";"):
            k, v = s[:-1].split("=", 1)
            stack[-1][0]["props"][k.strip()] = v.strip()
    return root


def cells(val):
    m = CELL4.search(val)
    if not m:
        return []
    return [int(x, 16) for x in m.group(1).split() if x]


def words(val):
    """Big-endian 32-bit cells -> integers."""
    c = cells(val)
    return [int.from_bytes(bytes(c[i:i + 4]), "big") for i in range(0, len(c) - 3, 4)]


def strings(val):
    return [s for s in re.findall(r'"([^"]*)"', val)]


def find_all(node, pred, path=""):
    here = path + "/" + node["name"] if node["name"] != "/" else ""
    if pred(node, here):
        yield node, here
    for k in node["kids"]:
        yield from find_all(k, pred, here)


def get(node, key):
    return node["props"].get(key)


def ac_sc(node):
    """#address-cells / #size-cells that apply to this node's own `reg`.

    Those live on the *parent*, per the DT spec. Hard-coding 2/2 silently produced
    nonsense here: these Qualcomm display nodes sit under a 1/1 parent, so the first
    version merged a base with the next entry's size.
    """
    ac = sc = None
    up = node.get("up")
    while up is not None:
        if ac is None and get(up, "#address-cells"):
            ac = words(get(up, "#address-cells"))[0]
        if sc is None and get(up, "#size-cells"):
            sc = words(get(up, "#size-cells"))[0]
        if ac is not None and sc is not None:
            break
        up = up.get("up")
    return (ac if ac is not None else 2), (sc if sc is not None else 2)


def reg_pairs(node):
    """reg + reg-names -> [{name, base, size}], using the parent's cell counts."""
    ac, sc = ac_sc(node)
    w = words(get(node, "reg") or "")
    names = strings(get(node, "reg-names") or "")
    step = ac + sc
    out = []
    for i in range(0, len(w) - step + 1, step):
        base = 0
        for c in w[i:i + ac]:
            base = (base << 32) | c
        size = 0
        for c in w[i + ac:i + step]:
            size = (size << 32) | c
        idx = i // step
        out.append({
            "name": names[idx] if idx < len(names) else "#%d" % idx,
            "base": "0x%X" % base,
            "size": "0x%X" % size,
        })
    return out


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    d = argv[1]
    dest = argv[argv.index("-o") + 1] if "-o" in argv else os.path.join(d, "facts.json")
    dt = os.path.join(d, "device-tree")
    if not os.path.isdir(dt):
        print("%s: no device-tree/ in it" % d)
        return 2
    tree = parse_dts(open(os.path.join(d, "live-tree.dts")).read()
                     if os.path.exists(os.path.join(d, "live-tree.dts")) else "")
    if not tree["kids"]:
        print("live-tree.dts missing or empty: run scripts/dt2dts.py first")
        return 2
    # The dump starts with one unnamed "/" node; that is the real root, and every lookup
    # below is relative to it.
    if len(tree["kids"]) == 1 and tree["kids"][0]["name"] == "/":
        tree = tree["kids"][0]

    facts = {}

    # ---------------------------------------------------------------- identity
    facts["identity"] = {
        "model": strings(get(tree, "model") or "")[0] if get(tree, "model") else None,
        "compatible": strings(get(tree, "compatible") or ""),
        # qcom,msm-id is a list of <soc_id soc_rev> pairs, big-endian cells.
        "qcom_msm_id": ["0x%X (rev 0x%X)" % (w, r) for w, r in zip(
            words(get(tree, "qcom,msm-id") or "")[0::2],
            words(get(tree, "qcom,msm-id") or "")[1::2])],
        "qcom_board_id": ["0x%X" % w for w in words(get(tree, "qcom,board-id") or "")],
        "address_cells": words(get(tree, "#address-cells") or ""),
        "size_cells": words(get(tree, "#size-cells") or ""),
    }

    cmd = open(os.path.join(d, "cmdline.txt")).read() if os.path.exists(
        os.path.join(d, "cmdline.txt")) else ""
    panel_from_cmdline = re.search(r"msm_drm\.dsi_display0=([^:\s]+):", cmd)
    facts["identity"]["panel_from_cmdline"] = (
        panel_from_cmdline.group(1) if panel_from_cmdline else None)
    cell = re.search(r"msm_drm\.panel_cell_id=(\S+)", cmd)
    facts["identity"]["panel_cell_id"] = cell.group(1) if cell else None
    hw = re.search(r"hwid\.hwid_value=(\S+)", cmd)
    facts["identity"]["hwid_value"] = hw.group(1) if hw else None

    # ---------------------------------------------------------------- memory
    mem = next((n for n, _ in find_all(tree, lambda n, p: n["name"] == "memory")), None)
    regions = []
    if mem is not None:
        w = words(get(mem, "reg") or "")
        for i in range(0, len(w) - 3, 4):
            regions.append({"base": "0x%X" % ((w[i] << 32) | w[i + 1]),
                            "size": "0x%X" % ((w[i + 2] << 32) | w[i + 3])})
    facts["memory"] = {"regions": regions, "count": len(regions)}

    # ---------------------------------------------------------------- display
    disp = {}
    for node, path in find_all(tree, lambda n, p: n["name"].startswith((
            "qcom,mdss_dsi_ctrl", "qcom,mdss_dsi_phy", "qcom,mdss_mdp@",
            "qcom,dsi-display", "qcom,dsi-phy"))):
        disp[path] = {
            "reg": reg_pairs(node),
            "compatible": strings(get(node, "compatible") or ""),
            "status": strings(get(node, "status") or "")[:1],
        }
    facts["display"] = disp

    # ---------------------------------------------------------------- panel
    panel = None
    if facts["identity"]["panel_from_cmdline"]:
        # The cmdline already carries the full node name ("qcom,mdss_dsi_..."), which is
        # why the first version, which prefixed it again, found nothing.
        want = facts["identity"]["panel_from_cmdline"]
        for node, path in find_all(tree, lambda n, p: n["name"] == want):
            timing = None
            for t, tp in find_all(node, lambda n, p: n["name"].startswith("timing@")):
                timing = t
                break
            p_props = timing["props"] if timing else {}
            panel = {
                "node": path,
                "name": strings(get(node, "qcom,mdss-dsi-panel-name") or ""),
                "type": strings(get(node, "qcom,mdss-dsi-panel-type") or ""),
                "traffic_mode": strings(get(node, "qcom,mdss-dsi-traffic-mode") or ""),
                "physical_mm": {
                    "width": words(get(node, "qcom,mdss-pan-physical-width-dimension")
                                   or ""),
                    "height": words(get(node, "qcom,mdss-pan-physical-height-dimension")
                                    or ""),
                },
                "panel_id": get(node, "mi,panel-id"),
                "dfps": words(get(node, "qcom,dsi-supported-dfps-list") or ""),
                "hdr": "qcom,mdss-dsi-panel-hdr-enabled" in node["props"],
                "timing": {k: words(v) for k, v in sorted(p_props.items())
                           if k.startswith(("qcom,mdss-dsi-panel-width",
                                            "qcom,mdss-dsi-panel-height",
                                            "qcom,mdss-dsi-h-", "qcom,mdss-dsi-v-",
                                            "qcom,mdss-dsi-panel-framerate",
                                            "qcom,mdss-dsi-panel-clockrate",
                                            "qcom,mdss-dsi-h-sync-clk",
                                            "qcom,mdss-dsc-"))},
            }
            break
    facts["panel"] = panel

    # ---------------------------------------------------------------- storage
    sto = {}
    for node, path in find_all(tree, lambda n, p: n["name"].startswith((
            "1d84000.ufshc", "qcom,ufs-phy", "1d80000.ufsphy", "ufsphy"))):
        sto[path] = {"reg": reg_pairs(node),
                     "compatible": strings(get(node, "compatible") or "")}
    stock = os.path.join(d, "storage.txt")
    byname = {}
    if os.path.exists(stock):
        for line in open(stock):
            m = re.search(r"(\S+)\s+->\s+(\S+)\s*$", line)
            if m:
                byname[m.group(1)] = m.group(2)
    facts["storage"] = {"ufs": sto, "by_name_count": len(byname),
                        "has_darwin_slot": "darwin" in byname,
                        "darwin": {k: v for k, v in byname.items()
                                   if k.startswith("darwin")}}

    with open(dest, "w") as f:
        json.dump(facts, f, indent=2, sort_keys=True)
        f.write("\n")

    print("wrote %s" % dest)
    print("  model        %s" % facts["identity"]["model"])
    print("  msm-id       %s" % ", ".join(facts["identity"]["qcom_msm_id"]))
    print("  board-id     %s" % ", ".join(facts["identity"]["qcom_board_id"]))
    print("  memory       %d regions" % facts["memory"]["count"])
    print("  disp nodes   %d" % len(facts["display"]))
    print("  panel        %s (%s)" % (
        (panel or {}).get("name"), (panel or {}).get("type")))
    print("  darwin slot  %s %s" % (facts["storage"]["has_darwin_slot"],
                                    facts["storage"]["darwin"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
