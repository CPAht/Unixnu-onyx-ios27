#!/usr/bin/env python3
"""Turn a pulled /proc/device-tree directory back into DTS text.

    scripts/dt2dts.py <device-tree-dir> [-o out.dts]

/proc/device-tree on a running Android kernel is the live flattened tree, exploded into
one directory per node and one file per property. `dtc` is not installed on the phone (and
is not guaranteed on the host), so this walks the directory itself and prints DTS.

Property encoding, decided from the bytes rather than from a name list, because the tree
mixes both: a value is a string list when it is NUL-terminated and every byte is printable
ASCII; otherwise it is a byte array. `compatible`, `model`, `clock-names` come out as
strings, `reg`, `clocks`, `phandle` come out as hex cells. Non-printable names are escaped
the way dtc would.

This is a faithful dump, not a curated board file: it is meant as the source of truth to
copy measured values out of, and to diff against dts/onyx.dts.
"""
import os
import sys


def esc(name):
    out = []
    for ch in name:
        if ch.isalnum() or ch in ",._+-@#":
            out.append(ch)
        else:
            out.append("\\x%02x" % ord(ch))
    return "".join(out)


def is_string_list(data):
    if not data or data[-1] != 0:
        return False
    for b in data[:-1]:
        # NUL is the separator, not a violation: `compatible` is "a\0b\0c\0" and the
        # first version of this test rejected every string list because of it.
        if b != 0 and not (32 <= b < 127):
            return False
    return True


def fmt_prop(name, data):
    if is_string_list(data):
        parts = []
        for s in data.split(b"\0")[:-1]:
            parts.append('"%s"' % s.decode("ascii").replace('"', '\\"'))
        return ", ".join(parts)
    return "[" + " ".join("%02x" % b for b in data) + "]"


def walk(path, label, out, depth):
    ind = "\t" * depth
    out.append("%s%s {" % (ind, label))
    # /proc/device-tree keeps properties and child nodes in one directory; a child node is
    # a directory. Read properties first so the dump is stable.
    try:
        entries = sorted(os.listdir(path))
    except PermissionError:
        out.append("%s\t/* permission denied */" % ind)
        out.append("%s};" % ind)
        return
    for e in entries:
        p = os.path.join(path, e)
        if os.path.isdir(p):
            continue
        try:
            with open(p, "rb") as f:
                data = f.read()
        except OSError as exc:
            out.append("%s\t/* %s: %s */" % (ind, esc(e), exc.__class__.__name__))
            continue
        out.append("%s\t%s = %s;" % (ind, esc(e), fmt_prop(e, data)))
    for e in entries:
        p = os.path.join(path, e)
        if os.path.isdir(p):
            walk(p, esc(e), out, depth + 1)
    out.append("%s};" % ind)


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    root = argv[1]
    dest = None
    if "-o" in argv:
        dest = argv[argv.index("-o") + 1]
    if not os.path.isdir(os.path.join(root, "soc")) and not os.path.isdir(root):
        print("%s: not a device-tree dump" % root)
        return 2
    out = ["/dts-v1/;", ""]
    walk(root, "/", out, 0)
    text = "\n".join(out) + "\n"
    if dest:
        with open(dest, "w") as f:
            f.write(text)
        print("wrote %s (%d bytes, %d lines)" % (dest, len(text), text.count("\n")))
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
