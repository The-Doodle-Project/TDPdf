#!/usr/bin/env bash
# The memory a mutation job runs under. The host has nothing to spare: the job fails unless its container is limited to
# at most 10 GiB and swap adds nothing to that. CGROUP_ROOT and MEMINFO let you try it on made-up files.
#
#   scripts/ci/memory-limit.sh         checks the limit
#   scripts/ci/memory-limit.sh peak    prints the most the job has used; never fails
set -euo pipefail
root="${CGROUP_ROOT:-/sys/fs/cgroup}"
meminfo="${MEMINFO:-/proc/meminfo}"
max=$((10 * 1024 * 1024 * 1024))

if [ "${1:-}" = peak ]; then
  peak="$(cat "$root/memory.peak" 2>/dev/null || cat "$root/memory/memory.max_usage_in_bytes" 2>/dev/null || true)"
  case "$peak" in
    '' | *[!0-9]*) echo "memory peak: not reported by this kernel" ;;
    *) echo "memory peak: $((peak / 1048576)) MiB" ;;
  esac
  exit 0
fi

fail() { echo "memory limit: FAIL $1" >&2; exit 1; }

# cgroup v2, or v1 when there is no memory.max.
if [ -r "$root/memory.max" ]; then version=2; limit="$(cat "$root/memory.max")"
elif [ -r "$root/memory/memory.limit_in_bytes" ]; then version=1; limit="$(cat "$root/memory/memory.limit_in_bytes")"
else fail "the cgroup cannot be read under $root"
fi
# v2 says "max" and v1 a number near 2^63 when nothing limits the container.
case "$limit" in
  '' | *[!0-9]*) fail "no memory limit ($limit)" ;;
esac
[ "${#limit}" -lt 16 ] || fail "no memory limit ($limit)"
[ "$limit" -le "$max" ] || fail "the limit is $((limit / 1048576)) MiB, more than $((max / 1048576)) MiB"

# v2 counts swap on top of memory, v1 limits the two together.
if [ "$version" = 2 ]; then
  swap="$(cat "$root/memory.swap.max" 2>/dev/null || echo unknown)"
  none=0
else
  swap="$(cat "$root/memory/memory.memsw.limit_in_bytes" 2>/dev/null || echo unknown)"
  none="$limit"
fi
if [ "$swap" = "$none" ]; then
  added="the container may not swap"
elif [ "$(awk '$1 == "SwapTotal:" { print $2 }' "$meminfo" 2>/dev/null || true)" = 0 ]; then
  added="the host has no swap"
else
  fail "swap adds to the limit (cgroup swap limit $swap, and the host has swap or does not say)"
fi
echo "memory limit: $((limit / 1048576)) MiB, $added"
