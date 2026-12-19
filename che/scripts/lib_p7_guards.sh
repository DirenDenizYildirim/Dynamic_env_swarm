#!/usr/bin/env bash
# Phase-7 guards shared by run_p7_grid.sh and run_p7_floors.sh. Source it; it
# defines functions and touches nothing on load.
#
# 1. THE SCIENCE-TREE GUARD. Phase 7 is defined as "nothing changes but the
#    budget and retention" (phase7_design_v1.md section 1), so che/env,
#    che/train and che/eval on the box must be the pinned commit's, file for
#    file. The box has no git history (the tree ships by `git archive`), so a
#    `git diff` against the pin is impossible there. What survives the trip is
#    the git TREE HASH of each directory: che/scripts/p7_science_tree.txt
#    carries the three expected hashes, and p7_tree_hash recomputes them from
#    the working files with a scratch index. A fresh `git init` is enough.
#
#    Byte-compiled files are excluded explicitly. The shipped tarball does not
#    contain the repository's .gitignore, and python writes __pycache__ into
#    che/env the first time anything imports it; without the exclusion the
#    guard would pass on a fresh box and refuse on the second invocation.
#
# 2. REFUSALS. Real mode takes every parameter from the registration; smoke
#    mode writes nowhere a result could be mistaken for one.

# p7_tree_hash <repo_root> <subdir>  ->  the git tree hash of the working files
p7_tree_hash() {
  local root="$1" sub="$2" idx excl h rc
  idx="$(mktemp -u)" || return 1
  excl="$(mktemp)" || return 1
  printf '__pycache__/\n*.py[cod]\n' > "$excl"
  h="$(cd "$root" \
        && GIT_INDEX_FILE="$idx" git -c core.excludesFile="$excl" add -A -- "$sub" \
        && GIT_INDEX_FILE="$idx" git write-tree --prefix="$sub/")"
  rc=$?
  rm -f "$idx" "$excl"
  [ "$rc" -eq 0 ] && [ -n "$h" ] || return 1
  printf '%s\n' "$h"
}

# p7_science_tree_check <repo_root> <expected_file>
# Prints one "tree_<dir>: <hash>" line per directory (for the stamp). Returns
# 1, with the reason on stderr, if any directory differs from the pin.
p7_science_tree_check() {
  local root="$1" expected="$2" sub want got bad=0 n=0
  ( cd "$root" && git rev-parse --git-dir >/dev/null 2>&1 ) || {
    echo "FATAL: $root is not a git repository, so the science tree cannot be" >&2
    echo "  hashed. On a box that received the tree by 'git archive', run" >&2
    echo "  'git init' in the repo root once; no history is needed." >&2
    return 1
  }
  [ -s "$expected" ] || { echo "FATAL: $expected missing or empty" >&2; return 1; }
  while read -r sub want; do
    case "$sub" in ''|'#'*) continue ;; esac
    n=$((n + 1))
    got="$(p7_tree_hash "$root" "$sub")" || {
      echo "FATAL: could not hash $sub" >&2; return 1
    }
    printf 'tree_%s: %s\n' "$sub" "$got"
    if [ "$got" != "$want" ]; then
      echo "FATAL: $sub differs from the pinned science tree." >&2
      echo "  pinned $want" >&2
      echo "  found  $got" >&2
      bad=$((bad + 1))
    fi
  done < "$expected"
  [ "$n" -eq 3 ] || { echo "FATAL: $expected names $n directories, want 3" >&2; return 1; }
  [ "$bad" -eq 0 ] || {
    echo "  Phase 7 changes nothing in che/env, che/train or che/eval. Restore" >&2
    echo "  the pinned files; do not edit $expected to match." >&2
    return 1
  }
}

# p7_refuse_override <NAME> <registered value>
# Real mode: an environment variable that names a registered parameter may
# only repeat the registered value.
p7_refuse_override() {
  local name="$1" registered="$2"
  if [ -n "${!name+x}" ] && [ "${!name}" != "$registered" ]; then
    echo "FATAL: $name='${!name}' is a non-registered parameter." >&2
    echo "  Registered (che/scripts/p7_constants.py): '$registered'." >&2
    echo "  A real Phase-7 run takes every parameter from the registration." >&2
    echo "  For a smoke test set SMOKE=1." >&2
    return 1
  fi
}

# p7_refuse_smoke_out <repo_root> <out>
# A smoke run is not a result, so it may not write inside the repository or
# into any phase7 results directory.
p7_refuse_smoke_out() {
  local root out
  root="$(realpath -m -- "$1")"; out="$(realpath -m -- "$2")"
  case "$out/" in
    "$root"/*)
      echo "FATAL: smoke OUT=$2 is inside the repository ($root)." >&2
      echo "  Smoke artifacts are not results; put them outside the repo." >&2
      return 1 ;;
  esac
  case "$out/" in
    */che/bench/results/phase7/*)
      echo "FATAL: smoke OUT=$2 is a phase7 results directory." >&2
      return 1 ;;
  esac
}

# p7_refuse_smoke_seed <seed> <floor seed> <first grid seed> <last grid seed>
p7_refuse_smoke_seed() {
  local s="$1"
  case "$s" in ''|*[!0-9]*) echo "FATAL: smoke seed '$s' is not an integer" >&2; return 1 ;; esac
  if [ "$s" -eq "$2" ] || { [ "$s" -ge "$3" ] && [ "$s" -le "$4" ]; }; then
    echo "FATAL: seed $s is the floor seed ($2) or a registered grid seed" >&2
    echo "  ($3..$4). A smoke run never trains at a science seed." >&2
    return 1
  fi
}
