#!/bin/sh
# Apply a UniXNU patch series to a pristine XNU tree and report, per patch, what happened.
#
#   scripts/try-series.sh <xnu-tree> <series-file> [<patch-base>]
#
# The series file lists patches relative to itself (usually ../../../../../patches/xnu/...),
# so the base directory is derived from the series path unless it is given.
#
# Each patch is applied in order. A patch that does not apply is *recorded and skipped*:
# the point of this run is a full conflict map, not a bisect. Because later patches are
# written on top of earlier ones, a skip can cascade - so the table always reports the
# first failure, which is the only one that is unambiguously a rebase problem.
set -u

TREE=${1:?xnu tree}
SERIES_IN=${2:?series file}
BASE=${3:-$(cd "$(dirname "$SERIES_IN")" && pwd)}
# Resolve before cd: the tree is entered below, which would break a relative path.
SERIES=$(cd "$(dirname "$SERIES_IN")" && pwd)/$(basename "$SERIES_IN")
case "$BASE" in /*) ;; *) BASE=$(cd "$BASE" && pwd) ;; esac

cd "$TREE" || exit 1
if ! git rev-parse --git-dir >/dev/null 2>&1; then
    echo "$TREE is not a git work tree; patches cannot be applied atomically" >&2
    exit 1
fi
if [ -n "$(git status --porcelain)" ]; then
    echo "$TREE is dirty; start from the pristine commit" >&2
    exit 1
fi

OUT=${OUT:-/tmp/series-report}
mkdir -p "$OUT"
: > "$OUT/table.txt"

n=0 ok=0 bad=0
while IFS= read -r line; do
    case "$line" in ''|'#'*) continue;; esac
    # Strip trailing options the series format allows ("patch.patch -p1" and similar).
    patch_path=$(printf '%s' "$line" | awk '{print $1}')
    case "$patch_path" in
        /*) full=$patch_path ;;
        *)  full=$BASE/$patch_path ;;
    esac
    n=$((n + 1))
    name=$(basename "$patch_path")
    if [ ! -f "$full" ]; then
        printf '%-2s MISSING   %s\n' "$n" "$name" >> "$OUT/table.txt"
        bad=$((bad + 1))
        continue
    fi
    if git apply --check --whitespace=nowarn "$full" >"$OUT/last.err" 2>&1; then
        git apply --whitespace=nowarn "$full"
        files=$(grep -c '^+++' "$full" 2>/dev/null || echo 0)
        printf '%-2s OK        %-58s %s files\n' "$n" "$name" "$files" >> "$OUT/table.txt"
        git -c user.email=a@b -c user.name=x commit -qam "apply $name"
        ok=$((ok + 1))
    else
        # Record the first rejected hunk so the report says why, not just that.
        first=$(grep -m1 -E 'does not apply|No such file|already exists|corrupt patch' \
                "$OUT/last.err" | cut -c1-140)
        printf '%-2s REJECTED  %-58s %s\n' "$n" "$name" \
               "${first:-$(head -1 "$OUT/last.err" | cut -c1-120)}" >> "$OUT/table.txt"
        bad=$((bad + 1))
    fi
done < "$SERIES"

echo "series: $SERIES"
echo "patches: $n, applied: $ok, rejected: $bad"
echo "table: $OUT/table.txt"
