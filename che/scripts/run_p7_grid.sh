#!/usr/bin/env bash
# S4 — THE PHASE-7 GRID. ISO, JOINT, ISO-4 x 40 fresh seeds x T = 3000.
#
# Registered design: phase7_design_v1.md (REGISTERED 2026-12-19); ruling in
# docs/decision_log.md, PHASE 7 REGISTRATION. Modelled on run_p6_grid.sh, whose
# header argues the three properties this script keeps: resume through
# lib_run_manifest.sh, a parameter stamp in place of refuse-nonempty, and
# seed-major order (a truncated grid is a smaller BALANCED design).
#
# EVERY NUMBER COMES FROM che/scripts/p7_constants.py. This file carries no
# Phase-7 constant of its own: budget, seeds, arms, eval draw and the
# checkpoint-eval steps are read at start, and in real mode an environment
# variable that tries to change one is REFUSED.
#
# PER RUN, in this order:
#   1. train T updates on the arm's p7_*_t3000 config
#   2. eval at theta* at the FINAL step (eval seed 0 x 512), step asserted
#   3. eval at theta* from each retained checkpoint in the registered list
#      (t = 1000, 1500, 1650, ... 2850; design section 6), each step asserted
#   4. the second eval draw at the final step (O4; eval seed 1 x 512)
#   5. archive + sha256 + manifest entry, LAST
# A run is DONE iff its archive and hash exist and verify. Anything else on
# disk for that tag is a partial from an interrupted attempt and is removed
# before the tag is run again, so an interruption costs at most one run.
#
# THIS SCRIPT COMPUTES NO CROSS-ARM QUANTITY AND PRINTS NO OUTCOME. It never
# opens an eval JSON except to read the step, seed and episode count it asked
# for. The trainer and the harness both print per-arm means to stdout; here
# that stdout goes to $OUT/logs/, not to the console, so a console log of this
# job contains no outcome number. Writing the per-run evals is not reading
# them; Gamma, Gamma_4, Gamma(t), D1 and D2 are read once, post-unblind, by the
# Phase-7 instrument on a frozen tree.
#
# WHAT IS DIFFERENT FROM PHASE 6, stated:
#   - the checkpoint evals run here, on the grid unit (design section 6);
#     Phase 6 deferred them to a later rental
#   - the stamp carries the SEED RANGE, the eval-step list, the pinned commit
#     and the science tree's hashes; a resume under any other is refused
#   - the science tree is checked on the box, without git history
#     (lib_p7_guards.sh)
#   - a tag's partial artifacts, including its training log, are removed
#     before it is re-run, so a retried run cannot append to an old log
#
# SMOKE MODE (SMOKE=1) exercises every control path on the real configs at a
# short budget: seed 9001 only, UPDATES=150, checkpoint evals at 50 and 100,
# 32 episodes. It refuses the floor seed and every grid seed, refuses an OUT
# inside the repository and any phase7 results directory. It is not science
# and its output is deleted after the round-trip check.
#
# Run on the GPU box from the repo root:
#   GIT_COMMIT=<pin> bash che/scripts/run_p7_grid.sh 2>&1 | tee p7_grid_console.log
# Re-run the identical command after any interruption. It resumes.
#   DRY_RUN=1 bash che/scripts/run_p7_grid.sh        # the layout, spends $0
#   STOP_AFTER_GUARDS=1 ...                          # stamp + guards, then stop
#   SMOKE=1 bash che/scripts/run_p7_grid.sh          # the smoke test
set -uo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/../.." && pwd -P)
if [ "$(pwd -P)" != "$ROOT" ]; then
  echo "FATAL: run this from the repo root ($ROOT)." >&2
  exit 1
fi
# shellcheck source=che/scripts/lib_run_manifest.sh
source "$HERE/lib_run_manifest.sh"
# shellcheck source=che/scripts/lib_p7_guards.sh
source "$HERE/lib_p7_guards.sh"

# ------------------------------------------------------------ the constants
P7C=$(uv run --no-sync python -m che.scripts.p7_constants --shell) || {
  echo "FATAL: could not read che/scripts/p7_constants.py (is the venv synced?)." >&2
  exit 1
}
eval "$P7C"

SMOKE=${SMOKE:-0}
DRY_RUN=${DRY_RUN:-0}
STOP_AFTER_GUARDS=${STOP_AFTER_GUARDS:-0}
KEEP_CKPT_DIRS=${KEEP_CKPT_DIRS:-0}
MAX_CONSECUTIVE_FAILURES=${MAX_CONSECUTIVE_FAILURES:-3}
MAX_RUNS=${MAX_RUNS:-0}           # 0 = no chunk limit; a stop lands on a seed boundary
SCIENCE_TREE_FILE="$HERE/p7_science_tree.txt"
DEFAULT_OWED_TESTS="che/tests/test_locks.py che/tests/test_phase6_configs.py che/tests/test_gamma_t_retention.py che/tests/test_run_manifest.py che/tests/test_p7_grid.py"

if [ "$SMOKE" = "0" ]; then
  MODE=real
  # Real mode: the registration, and nothing else.
  p7_refuse_override UPDATES "$P7C_T" || exit 1
  p7_refuse_override SEEDS "$P7C_SEEDS" || exit 1
  p7_refuse_override ARMS "$P7C_ARMS" || exit 1
  p7_refuse_override EVAL_STEPS "$P7C_EVAL_STEPS" || exit 1
  p7_refuse_override N_EVAL "$P7C_N_EVAL" || exit 1
  p7_refuse_override EVAL_SEED "$P7C_EVAL_SEED" || exit 1
  p7_refuse_override EVAL_SEED_2 "$P7C_EVAL_SEED_2" || exit 1
  p7_refuse_override THETA_STAR "$P7C_EVAL_CONFIG" || exit 1
  p7_refuse_override OWED_TESTS "$DEFAULT_OWED_TESTS" || exit 1
  if [ -n "${SMOKE_CONFIG+x}" ]; then
    echo "FATAL: SMOKE_CONFIG is a smoke-only knob, and a non-registered parameter here." >&2
    exit 1
  fi
  UPDATES=$P7C_T
  SEEDS=$P7C_SEEDS
  ARMS=$P7C_ARMS
  EVAL_STEPS=$P7C_EVAL_STEPS
  N_EVAL=$P7C_N_EVAL
  THETA_STAR=$P7C_EVAL_CONFIG
  OWED_TESTS=$DEFAULT_OWED_TESTS
  OUT=${OUT:-che/bench/results/phase7/grid}
  MIN_FREE_GB=${MIN_FREE_GB:-30}
  if [ "$DRY_RUN" = "0" ]; then
    case "${GIT_COMMIT:-}" in
      *[!0-9a-f]*|'') pin_ok=0 ;;
      *) [ "${#GIT_COMMIT}" -eq 40 ] && pin_ok=1 || pin_ok=0 ;;
    esac
    if [ "$pin_ok" != "1" ]; then
      echo "FATAL: a real Phase-7 run needs the pinned commit:" >&2
      echo "  GIT_COMMIT=<40-hex hash of the shipped tree> bash $0" >&2
      echo "  The box has no git history, so the pin cannot be read here." >&2
      exit 1
    fi
  fi
  GIT_COMMIT=${GIT_COMMIT:-DRY-RUN}
else
  MODE=smoke
  # Smoke mode: one seed that no design uses. SEEDS may only repeat it.
  p7_refuse_override SEEDS "$P7C_SMOKE_SEED" 2>/dev/null || {
    echo "FATAL: SEEDS='${SEEDS}' — a smoke run uses seed ${P7C_SMOKE_SEED} only." >&2
    echo "  It never trains at the floor seed (${P7C_FLOOR_SEED}) or at a registered" >&2
    echo "  grid seed (${P7C_SEED_FIRST}..${P7C_SEED_LAST})." >&2
    exit 1
  }
  p7_refuse_override ARMS "$P7C_ARMS" || exit 1
  p7_refuse_override EVAL_SEED "$P7C_EVAL_SEED" || exit 1
  p7_refuse_override EVAL_SEED_2 "$P7C_EVAL_SEED_2" || exit 1
  SEEDS=$P7C_SMOKE_SEED
  p7_refuse_smoke_seed "$SEEDS" "$P7C_FLOOR_SEED" "$P7C_SEED_FIRST" "$P7C_SEED_LAST" || exit 1
  UPDATES=${UPDATES:-$P7C_SMOKE_UPDATES}
  EVAL_STEPS=${EVAL_STEPS:-$P7C_SMOKE_EVAL_STEPS}
  N_EVAL=${N_EVAL:-$P7C_SMOKE_N_EVAL}
  THETA_STAR=${THETA_STAR:-$P7C_EVAL_CONFIG}
  OWED_TESTS=${OWED_TESTS:-$DEFAULT_OWED_TESTS}
  ARMS=$P7C_ARMS
  # SMOKE_CONFIG swaps one tiny config in for all three arms, so the CPU test
  # suite can drive this script end to end without a GPU. Arm names stay.
  if [ -n "${SMOKE_CONFIG:-}" ]; then
    ARMS=""
    for arm in $P7C_ARM_NAMES; do ARMS="$ARMS ${arm}:${SMOKE_CONFIG}"; done
    ARMS=${ARMS# }
  fi
  OUT=${OUT:-$HOME/p7_smoke/grid}
  p7_refuse_smoke_out "$ROOT" "$OUT" || exit 1
  MIN_FREE_GB=${MIN_FREE_GB:-2}
  GIT_COMMIT=${GIT_COMMIT:-UNPINNED-SMOKE}
fi
EVAL_SEED=$P7C_EVAL_SEED
EVAL_SEED_2=$P7C_EVAL_SEED_2

# --------------------------------------------------------------- the layout
# Seed-major, arm-minor: ISO, JOINT, ISO-4 at the first seed, then the next.
# Built once, used for the run loop AND the final assertion.
TAGS=()
for seed in $SEEDS; do
  for pair in $ARMS; do
    TAGS+=("${pair%%:*}_s${seed}:${pair##*:}:${seed}")
  done
done
N_RUNS=${#TAGS[@]}
N_STEP_EVALS=$(echo $EVAL_STEPS | wc -w)

if [ "$DRY_RUN" != "0" ]; then
  echo "DRY RUN — layout only, nothing trained, nothing written."
  echo "mode: $MODE   runs: $N_RUNS   updates: $UPDATES"
  echo "seeds: $SEEDS"
  echo "arms: $ARMS"
  echo "eval: $THETA_STAR  n_episodes=$N_EVAL  seed=$EVAL_SEED  second_draw_seed=$EVAL_SEED_2"
  echo "eval_steps: $EVAL_STEPS"
  for t in "${TAGS[@]}"; do echo "${t%%:*}"; done
  exit 0
fi

# ------------------------------------------------------------------ guard 1
# The science tree. Recomputed from the working files and compared with the
# pin's hashes; the hashes then go into the stamp.
TREES=$(p7_science_tree_check "$ROOT" "$SCIENCE_TREE_FILE") || exit 1
# Where the pin is resolvable (the laptop), it must name the same trees.
if git rev-parse --verify --quiet "${GIT_COMMIT}^{commit}" >/dev/null 2>&1; then
  while read -r sub want; do
    case "$sub" in ''|'#'*) continue ;; esac
    got=$(git rev-parse "${GIT_COMMIT}:${sub}" 2>/dev/null)
    if [ "$got" != "$want" ]; then
      echo "FATAL: GIT_COMMIT=${GIT_COMMIT} has ${sub} at ${got}," >&2
      echo "  but $SCIENCE_TREE_FILE pins ${want}." >&2
      exit 1
    fi
  done < "$SCIENCE_TREE_FILE"
fi

# ------------------------------------------------------------------ guard 2
# Parameter identity: written on the first run, re-checked on every resume.
mkdir -p "$OUT" || exit 1
STAMP="$OUT/grid_params.txt"
stamp_now() {
  echo "phase: 7"
  echo "mode: $MODE"
  echo "updates: $UPDATES"
  echo "runs: $N_RUNS"
  echo "seeds: $SEEDS"
  echo "arms: $ARMS"
  echo "n_eval: $N_EVAL"
  echo "eval_seed: $EVAL_SEED"
  echo "eval_seed_2: $EVAL_SEED_2"
  echo "eval_config: $THETA_STAR"
  echo "eval_steps: $EVAL_STEPS"
  echo "git_commit: $GIT_COMMIT"
  echo "$TREES"
}
if [ -s "$STAMP" ]; then
  if ! diff -q <(stamp_now) "$STAMP" >/dev/null; then
    echo "FATAL: $OUT was produced under DIFFERENT grid parameters." >&2
    echo "  Dispersions are PER-ARTIFACT. Resuming into it would merge two" >&2
    echo "  artifacts. Diff (want <- vs -> on disk):" >&2
    diff <(stamp_now) "$STAMP" >&2
    echo "  Set OUT= to a new path, or restore the original parameters." >&2
    exit 1
  fi
  echo "Resuming into $OUT — parameters match the recorded stamp."
else
  stamp_now > "$STAMP"
fi

if [ "$STOP_AFTER_GUARDS" != "0" ]; then
  echo "STOP_AFTER_GUARDS: stamp and science-tree guard passed ($MODE, $N_RUNS runs planned). Nothing was run."
  exit 0
fi

# ------------------------------------------------------------------ guard 3
# Never start red (CLAUDE.md). The slow end-to-end tests drive this script
# themselves and are left out.
echo "########## PRE-FLIGHT"
# shellcheck disable=SC2086
uv run --no-sync pytest $OWED_TESTS -q -p no:warnings -m "not slow" || {
  echo "FATAL: owed tests are RED. Not spending GPU time on a red tree." >&2
  exit 1
}
harness_help=$(uv run --no-sync python -m che.eval.harness --help 2>/dev/null)
for flag in --allow-hash --step; do
  echo "$harness_help" | grep -q -- "$flag" || {
    echo "FATAL: eval harness has no $flag" >&2; exit 1
  }
done
tar --zstd -cf /dev/null --files-from /dev/null 2>/dev/null || {
  echo "FATAL: 'tar --zstd' unavailable" >&2; exit 1
}

# ------------------------------------------------------------------ guard 4
# Disk. Every run retains P7C_RETENTION checkpoints (design section 1: about
# 164 MB a run before compression, about 20 GB for the grid).
free_gb=$(df -Pk "$OUT" | awk 'NR==2 {printf "%d", $4/1048576}')
if [ "${free_gb:-0}" -lt "$MIN_FREE_GB" ]; then
  echo "FATAL: only ${free_gb} GiB free at $OUT; want >= ${MIN_FREE_GB}." >&2
  echo "  Free space, or set MIN_FREE_GB= if you have measured that less is enough." >&2
  exit 1
fi
echo "PRE-FLIGHT PASSED — ${free_gb} GiB free, ${N_RUNS} runs planned ($MODE)."

LOGS="$OUT/logs"
mkdir -p "$LOGS" "$(manifest_dir "$OUT")" || exit 1
if [ -s "$HERE/p7_science_tree_vs_41b11cd.diff" ]; then
  cp "$HERE/p7_science_tree_vs_41b11cd.diff" "$OUT/science_tree_diff_41b11cd.txt"
fi

# ------------------------------------------------------------------ the runs
# Everything a tag can leave behind except its verified archive and its logs.
clean_tag () {
  local tag=$1
  rm -rf "$OUT/ckpt_${tag}"
  rm -f "$OUT/${tag}.jsonl" "$OUT/eval_${tag}.json" "$OUT/eval_${tag}.npz" \
        "$OUT/eval2_${tag}.json" "$OUT/eval2_${tag}.npz" \
        "$OUT"/evalu_"${tag}"_u*.json "$OUT"/evalu_"${tag}"_u*.npz
}

# The stems of every eval a complete run must have, one per line.
eval_stems () {
  local tag=$1 u
  echo "eval_${tag}"
  for u in $EVAL_STEPS; do echo "evalu_${tag}_u${u}"; done
  echo "eval2_${tag}"
}

# $1 tag  $2 step  $3 eval seed  $4 output stem  $5 training-config hash
# Cross-config evaluation DECLARED via --allow-hash, at an EXPLICIT step. The
# harness prints the eval means on stdout: that goes to the log, never to the
# console. Only the step, seed and episode count are read back.
eval_at () {
  local tag=$1 step=$2 eseed=$3 stem=$4 hash=$5
  uv run --no-sync python -m che.eval.harness \
    --config "$THETA_STAR" --ckpt-dir "$OUT/ckpt_${tag}" --step "$step" \
    --allow-hash "$hash" --n-episodes "$N_EVAL" --seed "$eseed" \
    --out-npz "$OUT/${stem}.npz" --out-json "$OUT/${stem}.json" \
    > "$LOGS/${stem}.out.log" 2> "$LOGS/${stem}.err.log" || {
    echo "EVAL FAILED: ${stem} (stderr tail follows; full log in $LOGS)" >&2
    tail -n 15 "$LOGS/${stem}.err.log" >&2
    return 1
  }
  uv run --no-sync python -c "
import json, sys
s = json.load(open('$OUT/${stem}.json'))
got = (s['ckpt_step'], s['seed'], s['n_episodes'])
want = ($step, $eseed, $N_EVAL)
sys.exit(0 if got == want else print(f'{got=} {want=}') or 1)
" || {
    echo "FATAL: ${stem} was not evaluated at step ${step}, seed ${eseed}, ${N_EVAL} episodes." >&2
    return 1
  }
}

# $1 tag  $2 training config  $3 seed
run_one () {
  local tag=$1 cfg=$2 seed=$3 t0 t1 t2 t3 t4 t5 train_hash rows u
  clean_tag "$tag"
  echo "=== ${tag}: train ${UPDATES} updates on ${cfg} at seed ${seed}"
  t0=$SECONDS
  uv run --no-sync python -m che.train.ippo \
    --config "$cfg" --updates "$UPDATES" --seed "$seed" \
    --ckpt-dir "$OUT/ckpt_${tag}" --metrics "$OUT/${tag}.jsonl" \
    > "$LOGS/${tag}.train.out.log" 2> "$LOGS/${tag}.train.err.log" || {
    echo "TRAIN FAILED: ${tag} (stderr tail follows; full log in $LOGS)" >&2
    tail -n 15 "$LOGS/${tag}.train.err.log" >&2
    return 1
  }
  t1=$SECONDS
  # The trainer exits 0 after SIGTERM, having saved where it stopped. A short
  # log is an interrupted run, caught here before any eval is paid for.
  rows=$(wc -l < "$OUT/${tag}.jsonl" 2>/dev/null || echo 0)
  if [ "$rows" -ne "$UPDATES" ]; then
    echo "FATAL: ${tag} logged ${rows} updates, want ${UPDATES} — interrupted." >&2
    return 1
  fi
  train_hash=$(cat "$OUT/ckpt_${tag}/config_hash.txt") || return 1

  echo "=== ${tag}: eval at theta*, step ${UPDATES} (allow-hash ${train_hash})"
  eval_at "$tag" "$UPDATES" "$EVAL_SEED" "eval_${tag}" "$train_hash" || return 1
  t2=$SECONDS
  echo "=== ${tag}: ${N_STEP_EVALS} checkpoint evals at steps ${EVAL_STEPS}"
  for u in $EVAL_STEPS; do
    eval_at "$tag" "$u" "$EVAL_SEED" "evalu_${tag}_u${u}" "$train_hash" || return 1
  done
  t3=$SECONDS
  echo "=== ${tag}: second eval draw at step ${UPDATES} (seed ${EVAL_SEED_2})"
  eval_at "$tag" "$UPDATES" "$EVAL_SEED_2" "eval2_${tag}" "$train_hash" || return 1
  t4=$SECONDS

  # Archive + hash + manifest entry, entry written last (see the library).
  manifest_record "$OUT" "$tag" || return 1
  t5=$SECONDS

  # Keyed by tag and rewritten, like the manifest: a retried run replaces its
  # timings instead of adding a second set.
  {
    echo "train_${tag} $((t1 - t0))s"
    echo "eval_${tag} $((t2 - t1))s"
    echo "evalu_${tag} $((t3 - t2))s ${N_STEP_EVALS}"
    echo "eval2_${tag} $((t4 - t3))s"
    echo "archive_${tag} $((t5 - t4))s"
  } > "$(manifest_dir "$OUT")/${tag}.timing"

  nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -1 \
    > "$(manifest_dir "$OUT")/${tag}.card"
  [ -s "$(manifest_dir "$OUT")/${tag}.card" ] \
    || echo unknown > "$(manifest_dir "$OUT")/${tag}.card"

  # The raw checkpoint directory is redundant with a hash-verified archive.
  # Verified by LISTING the archive before the only other copy is deleted.
  if [ "$KEEP_CKPT_DIRS" = "0" ]; then
    if tar --zstd -tf "$OUT/ckpt_${tag}.tar.zst" >/dev/null 2>&1; then
      rm -rf "$OUT/ckpt_${tag}"
    else
      echo "WARN: ${tag} archive did not list; keeping the directory." >&2
    fi
  fi
}

echo ""
echo "########## PHASE-7 GRID ($MODE) — ${N_RUNS} runs, seed-major, resumable"
started=$SECONDS
done_n=0; ran_n=0; skipped_n=0; failed_n=0; consec_fail=0
FAILED_TAGS=()
limit_seed=""; first_seed=""; last_seed=""
for entry in "${TAGS[@]}"; do
  tag="${entry%%:*}"; rest="${entry#*:}"; cfg="${rest%%:*}"; seed="${rest##*:}"

  # A chunk stop lands on a SEED BOUNDARY: all three arms of a seed run in one
  # invocation, on one unit (design section 6).
  if [ -n "$limit_seed" ] && [ "$seed" != "$limit_seed" ]; then
    echo ""
    echo "MAX_RUNS=${MAX_RUNS} reached — stopped at a SEED BOUNDARY, through seed ${limit_seed}."
    break
  fi

  done_n=$((done_n + 1))
  if manifest_complete "$OUT" "$tag"; then
    skipped_n=$((skipped_n + 1))
    echo "[${done_n}/${N_RUNS}] skip ${tag} — complete and verified"
    continue
  fi

  echo ""
  echo "[${done_n}/${N_RUNS}] ${tag}  (elapsed $(( (SECONDS - started) / 60 )) min)"
  if run_one "$tag" "$cfg" "$seed"; then
    ran_n=$((ran_n + 1)); consec_fail=0
    [ -z "$first_seed" ] && first_seed=$seed
    last_seed=$seed
    if [ "$MAX_RUNS" != "0" ] && [ -z "$limit_seed" ] && [ "$ran_n" -ge "$MAX_RUNS" ]; then
      limit_seed=$seed
    fi
  else
    failed_n=$((failed_n + 1)); consec_fail=$((consec_fail + 1))
    FAILED_TAGS+=("$tag")
    echo "RUN FAILED: ${tag} (${consec_fail} consecutive)" >&2
    # Leave NOTHING a later glob could mistake for a result: an eval artifact
    # exists IFF the run is manifest-complete. Asserted below as well.
    clean_tag "$tag"
    if [ "$consec_fail" -ge "$MAX_CONSECUTIVE_FAILURES" ]; then
      echo "FATAL: ${consec_fail} consecutive failures — systematic, not transient." >&2
      echo "  Diagnose before burning the rental. Re-running this script" >&2
      echo "  resumes and retries only what is missing." >&2
      break
    fi
  fi
done

manifest_write_aggregate "$OUT"

# Derived from the keyed per-run records, never appended.
: > "$OUT/timings.txt"
for tf in $(ls -1 "$(manifest_dir "$OUT")"/*.timing 2>/dev/null | sort); do
  cat "$tf" >> "$OUT/timings.txt"
done

# ----------------------------------------------------------- provenance
{
  echo "run: Phase-7 grid ($MODE; ${N_RUNS} runs)"
  echo "date_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "git_commit: $GIT_COMMIT"
  echo "$TREES"
  echo "science_tree: verified against $SCIENCE_TREE_FILE before any run; diff vs 41b11cd in science_tree_diff_41b11cd.txt"
  echo "arms: $ARMS"
  echo "seeds: $SEEDS (SAME integers across arms)"
  echo "updates: $UPDATES   eval_episodes: $N_EVAL   eval_seed: $EVAL_SEED   eval_seed_2: $EVAL_SEED_2   eval_config: $THETA_STAR"
  echo "eval_steps: $EVAL_STEPS (from retained checkpoints, each step asserted)"
  echo "cross-config eval: declared via --allow-hash (training-config hash)"
  echo "ran_this_invocation: $ran_n   skipped_complete: $skipped_n   failed: $failed_n"
  echo "seeds_run_this_invocation: ${first_seed:-none}..${last_seed:-none}   max_runs: $MAX_RUNS"
  echo "gpu: $(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null || echo unknown)"
  echo "python: $(uv run --no-sync python -c 'import sys;print(sys.version.split()[0])' 2>/dev/null || echo unknown)"
  echo "jax: $(uv run --no-sync python -c 'import jax,jaxlib;print(jax.__version__,jaxlib.__version__)' 2>/dev/null || echo unknown)"
# APPENDED, never overwritten: each invocation's record survives the next.
} | tee -a "$OUT/provenance.txt"

# Which unit ran which seeds, DERIVED from the per-run records.
{
  echo "# card <TAB> arm <TAB> n_runs <TAB> seeds"
  for cf in $(ls -1 "$(manifest_dir "$OUT")"/*.card 2>/dev/null | sort); do
    ctag=$(basename "$cf" .card)
    printf '%s\t%s\t%s\n' "$(cat "$cf")" "${ctag%_s*}" "${ctag##*_s}"
  done | awk -F'\t' '
    {k=$1 FS $2; n[k]++; s[k]=s[k] (s[k]?",":"") $3}
    END {for (k in n) printf "%s\t%d\t%s\n", k, n[k], s[k]}' | sort
} > "$OUT/cards.txt"
distinct_cards=$(cut -f1 "$OUT/cards.txt" | tail -n +2 | sort -u | grep -c . || echo 0)
echo "cards used so far: ${distinct_cards} (see $OUT/cards.txt)"

# ------------------------------------------------------- completeness
echo ""
echo "########## COMPLETENESS + ARTIFACT PERSISTENCE"
EXPECTED=()
for entry in "${TAGS[@]}"; do EXPECTED+=("${entry%%:*}"); done

# NO ORPHANS. The instrument finds evals and training logs by name; one left
# by a run that died before its manifest entry would be read as a completed
# run with no archive behind it.
orphans=0
for f in "$OUT"/eval_*.json "$OUT"/eval2_*.json "$OUT"/evalu_*.json "$OUT"/*.jsonl; do
  [ -e "$f" ] || continue
  otag=$(basename "$f"); otag=${otag%.json}; otag=${otag%.jsonl}
  case "$otag" in
    evalu_*) otag=${otag#evalu_}; otag=${otag%_u*} ;;
    eval2_*) otag=${otag#eval2_} ;;
    eval_*)  otag=${otag#eval_} ;;
  esac
  if ! manifest_complete "$OUT" "$otag"; then
    echo "ORPHANED ARTIFACT (no verified archive): $f" >&2
    orphans=$((orphans + 1))
  fi
done
if [ "$orphans" -ne 0 ]; then
  echo "FATAL: $orphans artifact(s) without a complete run." >&2
  echo "  Delete them or re-run those tags." >&2
  exit 1
fi

# EVERY COMPLETE RUN HAS EVERY EVAL. The entry is written last, so this holds
# by construction on the box; it is asserted because a transfer can lose files.
missing_files=0
for tag in "${EXPECTED[@]}"; do
  manifest_complete "$OUT" "$tag" || continue
  for stem in $(eval_stems "$tag"); do
    for ext in json npz; do
      [ -s "$OUT/${stem}.${ext}" ] || {
        echo "MISSING EVAL of a complete run: $OUT/${stem}.${ext}" >&2
        missing_files=$((missing_files + 1))
      }
    done
  done
  [ -s "$OUT/${tag}.jsonl" ] || {
    echo "MISSING TRAINING LOG of a complete run: $OUT/${tag}.jsonl" >&2
    missing_files=$((missing_files + 1))
  }
done
if [ "$missing_files" -ne 0 ]; then
  echo "FATAL: $missing_files file(s) of complete runs are missing." >&2
  exit 1
fi

if manifest_assert_all "$OUT" "${EXPECTED[@]}"; then
  if [ "$MODE" = "smoke" ]; then
    cat <<EOF

##########  PHASE-7 GRID SMOKE COMPLETE — ${N_RUNS} runs, all archives verified.

  THIS IS NOT A RESULT. Seed ${SEEDS}, ${UPDATES} updates, ${N_EVAL} episodes.
  Check exit codes, files, steps, hashes and timings only; read no eval mean.
  Delete $OUT on both sides after the round-trip check.
EOF
  else
    cat <<EOF

##########  PHASE-7 GRID COMPLETE — ${N_RUNS} runs, all archives verified.

  STOP AND REPORT. DO NOT UNBLIND. Reading any contrast is a separate,
  owner-gated step on a frozen tree (design S6, S7); this box has written
  eval JSONs and nobody reads them here.

  Before releasing the instance:
    - bring back $OUT/ IN FULL, including every .tar.zst and SHA256_CKPT.txt
    - verify every hash off-instance (design S5); unverified -> do not release
    - record git_commit from provenance.txt: it is the pinned tree
EOF
  fi
elif [ -n "$limit_seed" ] && [ "$failed_n" -eq 0 ]; then
  remaining=$((N_RUNS - $(ls -1 "$(manifest_dir "$OUT")"/*.done 2>/dev/null | wc -l)))
  cat <<EOF

##########  PHASE-7 GRID CHUNK COMPLETE — paused at a seed boundary, nothing failed.

  This invocation ran ${ran_n} run(s), seeds ${first_seed}..${last_seed}.
  ${remaining} run(s) remain. Every archive written so far is verified.
  To continue: re-run the IDENTICAL command. It skips what is done.
EOF
else
  cat <<EOF

##########  PHASE-7 GRID INCOMPLETE — ${failed_n} failure(s) this invocation.

  Failed: ${FAILED_TAGS[*]:-none this invocation}

  Re-run the IDENTICAL command; it resumes and retries only what is missing.
  DO NOT RELEASE THE INSTANCE, and do not treat a partial grid as a result:
  a short grid is an incident to report, never a choice of k.
EOF
  exit 1
fi
