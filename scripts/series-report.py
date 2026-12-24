#!/usr/bin/env python3
"""Classify every patch in a UniXNU series against a real XNU tree.

    scripts/series-report.py <xnu-tree> <series-file> [-o report.json]

`git apply` is what the framework actually uses: strict context, no fuzz. That is the
first question, and it has a yes/no answer. A "no" is not the same as "the patch is
semantically wrong", though, so each rejection is then re-tried with GNU `patch -F3`, which
reports offsets, fuzz and per-hunk failures. The classification is:

  clean     git apply --check succeeds. The patch is fine as is.
  fuzz      git apply refuses, but `patch` applies every hunk (possibly with offset or
            fuzz). Context drifted; the change still lands. Needs a read, not a rewrite.
  partial   some hunks fail even with fuzz: a real conflict to resolve by hand.
  missing   the target file does not exist in this tree at all: structural difference
            between kernel generations.

Nothing is written to the tree: every check is a dry run, so the report can be produced on
a pristine checkout and re-produced later.
"""
import json
import os
import re
import subprocess
import sys


def run(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def classify(tree, patch_path):
    if not os.path.isfile(patch_path):
        return {"class": "missing-patch", "detail": "patch file not found"}
    strict = run(["git", "apply", "--check", "--whitespace=nowarn", patch_path], tree)
    hunks = len(re.findall(r"^@@", open(patch_path, errors="replace").read(), re.M))
    if strict.returncode == 0:
        return {"class": "clean", "hunks": hunks, "detail": ""}
    # -f: never ask; -N: do not guess "reversed"; -F3: allow up to 3 lines of fuzz.
    loose = run(["patch", "-p1", "-N", "-F3", "-f", "--dry-run", "-i", patch_path], tree)
    out = loose.stdout + loose.stderr
    failed = sum(int(n) for n in re.findall(r"(\d+)(?: out of \d+)? hunks? (?:failed|ignored)",
                                            out))
    missing = "No file found" in out or "can't find file" in out
    fuzzy = out.count("with fuzz")
    offset = out.count("(offset")
    if failed == 0 and not missing and loose.returncode == 0:
        cls = "fuzz"
    elif missing and failed >= 1:
        cls = "missing"
    else:
        cls = "partial"
    first = ""
    for line in out.splitlines():
        if "hunks failed" in line or "can't find file" in line or "No file found" in line:
            first = line.strip()[:120]
            break
    return {"class": cls, "hunks": hunks, "failed_hunks": failed,
            "fuzz_hunks": fuzzy, "offset_hunks": offset, "detail": first}


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    tree = os.path.abspath(argv[1])
    series = os.path.abspath(argv[2])
    dest = argv[argv.index("-o") + 1] if "-o" in argv else os.path.join(
        os.path.dirname(series), "report.json")
    base = os.path.dirname(series)
    if not os.path.isdir(os.path.join(tree, ".git")):
        print("%s is not a git work tree" % tree)
        return 2

    entries = []
    counts = {}
    for line in open(series):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        path = s.split()[0]
        full = path if os.path.isabs(path) else os.path.normpath(os.path.join(base, path))
        r = classify(tree, full)
        r["patch"] = os.path.basename(path)
        entries.append(r)
        counts[r["class"]] = counts.get(r["class"], 0) + 1

    payload = {"tree": tree, "series": series, "counts": counts, "patches": entries}
    with open(dest, "w") as f:
        json.dump(payload, f, indent=2)
        f.write("\n")

    for i, e in enumerate(entries, 1):
        extra = ""
        if e["class"] == "fuzz":
            extra = " (fuzz %d, offset %d of %d hunks)" % (
                e["fuzz_hunks"], e["offset_hunks"], e["hunks"])
        elif e["class"] in ("partial", "missing"):
            extra = " (%d/%d hunks failed: %s)" % (
                e.get("failed_hunks", 0), e["hunks"], e["detail"])
        print("%-2d %-8s %s%s" % (i, e["class"], e["patch"], extra))
    print("\n%s" % ", ".join("%s %d" % (k, v) for k, v in sorted(counts.items())))
    print("report: %s" % dest)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
