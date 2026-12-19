#!/usr/bin/env bash
# S3 — THE PHASE-7 FLOORS. 8 identical reps x {ISO, JOINT, ISO-4} at seed 0,
# T = 3000, on the unit that will run the grid, BEFORE any grid run.
#
# Registered design: phase7_design_v1.md section 5 (F1, F2); ruling in
# docs/decision_log.md, PHASE 7 REGISTRATION. This is the Phase-7 counterpart
# of run_m62_floors.sh, which stays untouched: it is the provenance of the
# Phase-6 floors.
#
# WHAT A FLOOR IS. The sd across identical runs at ONE seed is run-to-run
# nondeterminism, not seed spread. Floors are per-metric, per-hardware and
# per-artifact (CLAUDE.md), so no Phase-6 floor grades Phase 7: these are
# measured on the Phase-7 configs, at the Phase-7 budget, on the grid's unit.
#
# THREE JOBS:
#   1. FLOORS, per arm. Each rep is evaluated at theta* exactly as a grid run
#      is at its final step (eval_at below is the grid script's, verbatim).
#      Final step only: no checkpoint evals and no second draw. The floors
#      grade the confirmatory family, which is read at the final step, and
#      the design costs them as 24 plain runs (section 6).
#   2. SHAKEDOWN. 24 full T = 3000 runs end to end before the grid. ANY
#      failure stops the job; nothing is retried.
#   3. TIMING. Train, eval and archive seconds per run, which turn the
#      design's section-6 cost estimate into a measurement.
#
# EVERY NUMBER COMES FROM che/scripts/p7_constants.py, as in run_p7_grid.sh.
# In real mode an environment variable that tries to change one is REFUSED.
#
# REFUSE-NONEMPTY IS KEPT (run_m62b_t1000.sh, guard 1). The job starts only
# into an absent or empty directory and does not resume. A floor directory
# holds one uninterrupted set of reps; 24 runs are cheap to restart, and an
# interrupted floor job is a process surprise the design says to STOP on (F1),
# not to patch.
#
# THIS SCRIPT COMPUTES NOTHING AND PRINTS NO OUTCOME. Trainer and harness
# stdout go to $OUT/logs/, never to the console. The floor report is a
# SEPARATE step the operator runs once this job has finished:
#   uv run python -m che.scripts.p7_floor_report --out <OUT> --rate <USD per GPU-hour>
# It suppresses means mechanically and applies the one STOP rule (F3).
#
# SMOKE MODE (SMOKE=1) exercises every control path on the real configs at a
# short budget: seed 9001, 2 reps, UPDATES=150, 32 episodes. It refuses the
# floor seed and every grid seed, an OUT inside the repository and any phase7
# results directory. It is not a floor and its output is deleted after the
# round-trip check.
#
# Run on the GPU box from the repo root:
#   GIT_COMMIT=<pin> bash che/scripts/run_p7_floors.sh 2>&1 | tee p7_floors_console.log
#   DRY_RUN=1 bash che/scripts/run_p7_floors.sh       # the layout, spends $0
#   STOP_AFTER_GUARDS=1 ...                           # guards only, writes nothing
#   SMOKE=1 bash che/scripts/run_p7_floors.sh         # the smoke test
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
SCIENCE_TREE_FILE="$HERE/p7_science_tree.txt"
DEFAULT_OWED_TESTS="che/tests/test_locks.py che/tests/test_phase6_configs.py che/tests/test_run_manifest.py che/tests/test_p7_floors.py"

if [ "$SMOKE" = "0" ]; then
  MODE=real
  # Real mode: the registration, and nothing else.
  p7_refuse_override UPDATES "$P7C_T" || exit 1
  p7_refuse_override REPS "$P7C_FLOOR_REPS" || exit 1
  p7_refuse_override FLOOR_SEED "$P7C_FLOOR_SEED" || exit 1
  p7_refuse_override ARMS "$P7C_ARMS" || exit 1
  p7_refuse_override N_EVAL "$P7C_N_EVAL" || exit 1
  p7_refuse_override EVAL_SEED "$P7C_EVAL_SEED" || exit 1
  p7_refuse_override THETA_STAR "$P7C_EVAL_CONFIG" || exit 1
  p7_refuse_override OWED_TESTS "$DEFAULT_OWED_TESTS" || exit 1
  if [ -n "${SMOKE_CONFIG+x}" ]; then
    echo "FATAL: SMOKE_CONFIG is a smoke-only knob, and a non-registered parameter here." >&2
    exit 1
  fi
  UPDATES=$P7C_T
  REPS=$P7C_FLOOR_REPS
  FLOOR_SEED=$P7C_FLOOR_SEED
  ARMS=$P7C_ARMS
  N_EVAL=$P7C_N_EVAL
  THETA_STAR=$P7C_EVAL_CONFIG
  OWED_TESTS=$DEFAULT_OWED_TESTS
  OUT=${OUT:-che/bench/results/phase7/floors}
  MIN_FREE_GB=${MIN_FREE_GB:-10}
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
  # Smoke mode: one seed that no design uses. FLOOR_SEED may only repeat it.
  p7_refuse_override FLOOR_SEED "$P7C_SMOKE_SEED" 2>/dev/null || {
    echo "FATAL: FLOOR_SEED='${FLOOR_SEED}' — a smoke run uses seed ${P7C_SMOKE_SEED} only." >&2
    echo "  It never trains at the floor seed (${P7C_FLOOR_SEED}) or at a registered" >&2
    echo "  grid seed (${P7C_SEED_FIRST}..${P7C_SEED_LAST})." >&2
    exit 1
  }
  p7_refuse_override ARMS "$P7C_ARMS" || exit 1
  p7_refuse_override EVAL_SEED "$P7C_EVAL_SEED" || exit 1
  FLOOR_SEED=$P7C_SMOKE_SEED
  p7_refuse_smoke_seed "$FLOOR_SEED" "$P7C_FLOOR_SEED" "$P7C_SEED_FIRST" "$P7C_SEED_LAST" || exit 1
  UPDATES=${UPDATES:-$P7C_SMOKE_UPDATES}
  REPS=${REPS:-$P7C_SMOKE_FLOOR_REPS}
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
  OUT=${OUT:-$HOME/p7_smoke/floors}
  p7_refuse_smoke_out "$ROOT" "$OUT" || exit 1
  MIN_FREE_GB=${MIN_FREE_GB:-2}
  GIT_COMMIT=${GIT_COMMIT:-UNPINNED-SMOKE}
fi
EVAL_SEED=$P7C_EVAL_SEED
# A floor is a dispersion: it needs at least two reps.
case "$REPS" in
  ''|*[!0-9]*|0|1)
    echo "FATAL: REPS='$REPS' — a floor needs at least two identical reps." >&2
    exit 1 ;;
esac

# --------------------------------------------------------------- the layout
# Arm-major, as run_m62_floors.sh: every rep of ISO, then JOINT, then ISO-4.
# Built once, used for the run loop AND the final assertion.
TAGS=()
for pair in $ARMS; do
  for rep in $(seq 1 "$REPS"); do
    TAGS+=("${pair%%:*}_rep${rep}:${pair##*:}")
  done
done
N_RUNS=${#TAGS[@]}
N_ARMS=$(echo $ARMS | wc -w)

if [ "$DRY_RUN" != "0" ]; then
  echo "DRY RUN — layout only, nothing trained, nothing written."
  echo "mode: $MODE   runs: $N_RUNS   updates: $UPDATES"
  echo "floor_seed: $FLOOR_SEED"
  echo "reps: $REPS"
  echo "arms: $ARMS"
  echo "eval: $THETA_STAR  n_episodes=$N_EVAL  seed=$EVAL_SEED"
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
# A fresh directory. Never a second set of reps beside a first one, and never
# a resume: see the header.
if [ -e "$OUT" ] && [ -n "$(ls -A "$OUT" 2>/dev/null)" ]; then
  echo "FATAL: $OUT already exists and is non-empty." >&2
  echo "  Floors are PER-ARTIFACT, and this job does not resume: a floor" >&2
  echo "  directory holds one uninterrupted set of reps. Move it aside or" >&2
  echo "  set OUT= to a new path." >&2
  exit 1
fi

# The parameter stamp. The floor report and the Phase-7 instrument refuse a
# directory whose stamp is not the registration's.
STAMP="$OUT/floor_params.txt"
stamp_now() {
  echo "phase: 7"
  echo "job: floors"
  echo "mode: $MODE"
  echo "updates: $UPDATES"
  echo "reps: $REPS"
  echo "runs: $N_RUNS"
  echo "floor_seed: $FLOOR_SEED"
  echo "arms: $ARMS"
  echo "n_eval: $N_EVAL"
  echo "eval_seed: $EVAL_SEED"
  echo "eval_config: $THETA_STAR"
  echo "git_commit: $GIT_COMMIT"
  echo "$TREES"
}

if [ "$STOP_AFTER_GUARDS" != "0" ]; then
  echo "STOP_AFTER_GUARDS: guards passed ($MODE, $N_RUNS runs planned). Nothing was run or written."
  echo "The stamp a run would write:"
  stamp_now
  exit 0
fi

# ------------------------------------------------------------------ guard 3
# Never start red (CLAUDE.md). The slow end-to-end tests drive this script
# themselves and are left out. Nothing has been written yet, so a red
# pre-flight leaves the directory empty and the next attempt is not refused.
mkdir -p "$OUT" || exit 1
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
# Disk. Each run retains P7C_RETENTION checkpoints until it is archived.
free_gb=$(df -Pk "$OUT" | awk 'NR==2 {printf "%d", $4/1048576}')
if [ "${free_gb:-0}" -lt "$MIN_FREE_GB" ]; then
  echo "FATAL: only ${free_gb} GiB free at $OUT; want >= ${MIN_FREE_GB}." >&2
  echo "  Free space, or set MIN_FREE_GB= if you have measured that less is enough." >&2
  exit 1
fi
echo "PRE-FLIGHT PASSED — ${free_gb} GiB free, ${N_RUNS} runs planned ($MODE)."

stamp_now > "$STAMP" || exit 1
LOGS="$OUT/logs"
mkdir -p "$LOGS" "$(manifest_dir "$OUT")" || exit 1
if [ -s "$HERE/p7_science_tree_vs_41b11cd.diff" ]; then
  cp "$HERE/p7_science_tree_vs_41b11cd.diff" "$OUT/science_tree_diff_41b11cd.txt"
fi

# ------------------------------------------------------------------ the runs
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

# $1 tag  $2 training config
run_one () {
  local tag=$1 cfg=$2 t0 t1 t2 t3 train_hash rows
  echo "=== ${tag}: train ${UPDATES} updates on ${cfg} at seed ${FLOOR_SEED}"
  t0=$SECONDS
  uv run --no-sync python -m che.train.ippo \
    --config "$cfg" --updates "$UPDATES" --seed "$FLOOR_SEED" \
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

  # Archive + hash + manifest entry, entry written last (see the library).
  manifest_record "$OUT" "$tag" || return 1
  t3=$SECONDS

  {
    echo "train_${tag} $((t1 - t0))s"
    echo "eval_${tag} $((t2 - t1))s"
    echo "archive_${tag} $((t3 - t2))s"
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
echo "########## PHASE-7 FLOORS ($MODE) — ${REPS} reps x ${N_ARMS} arms at seed ${FLOOR_SEED}, no resume"
started=$SECONDS
n=0
for entry in "${TAGS[@]}"; do
  tag="${entry%%:*}"; cfg="${entry#*:}"
  n=$((n + 1))
  echo ""
  echo "[${n}/${N_RUNS}] ${tag}  (elapsed $(( (SECONDS - started) / 60 )) min)"
  run_one "$tag" "$cfg" || {
    echo "FATAL: ${tag} failed — SHAKEDOWN STOP. Any process surprise stops the" >&2
    echo "  phase (design F1). Nothing is retried and $OUT cannot be" >&2
    echo "  resumed: keep it for diagnosis, and report." >&2
    exit 1
  }
done

manifest_write_aggregate "$OUT"

# Derived from the keyed per-run records.
: > "$OUT/timings.txt"
for tf in $(ls -1 "$(manifest_dir "$OUT")"/*.timing 2>/dev/null | sort); do
  cat "$tf" >> "$OUT/timings.txt"
done

# ----------------------------------------------------------- provenance
{
  echo "run: Phase-7 floors ($MODE; ${REPS} reps x ${N_ARMS} arms)"
  echo "date_utc: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "git_commit: $GIT_COMMIT"
  echo "$TREES"
  echo "science_tree: verified against $SCIENCE_TREE_FILE before any run; diff vs 41b11cd in science_tree_diff_41b11cd.txt"
  echo "arms: $ARMS"
  echo "reps: $REPS (IDENTICAL runs at seed $FLOOR_SEED — nondeterminism, not seed spread)"
  echo "updates: $UPDATES   eval_episodes: $N_EVAL   eval_seed: $EVAL_SEED   eval_config: $THETA_STAR"
  echo "cross-config eval: declared via --allow-hash (training-config hash)"
  echo "wall_seconds: $((SECONDS - started))"
  echo "gpu: $(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null || echo unknown)"
  echo "python: $(uv run --no-sync python -c 'import sys;print(sys.version.split()[0])' 2>/dev/null || echo unknown)"
  echo "jax: $(uv run --no-sync python -c 'import jax,jaxlib;print(jax.__version__,jaxlib.__version__)' 2>/dev/null || echo unknown)"
} | tee "$OUT/provenance.txt"

# Which unit ran which reps, DERIVED from the per-run records (design
# section 6: one unit for every Phase-7 run, and cards.txt records it).
{
  echo "# card <TAB> arm <TAB> n_runs <TAB> reps"
  for cf in $(ls -1 "$(manifest_dir "$OUT")"/*.card 2>/dev/null | sort); do
    ctag=$(basename "$cf" .card)
    printf '%s\t%s\t%s\n' "$(cat "$cf")" "${ctag%_rep*}" "${ctag##*_rep}"
  done | awk -F'\t' '
    {k=$1 FS $2; n[k]++; s[k]=s[k] (s[k]?",":"") $3}
    END {for (k in n) printf "%s\t%d\t%s\n", k, n[k], s[k]}' | sort
} > "$OUT/cards.txt"

# ------------------------------------------------------- completeness
echo ""
echo "########## COMPLETENESS + ARTIFACT PERSISTENCE"
EXPECTED=()
for entry in "${TAGS[@]}"; do EXPECTED+=("${entry%%:*}"); done
missing_files=0
for tag in "${EXPECTED[@]}"; do
  for f in "eval_${tag}.json" "eval_${tag}.npz" "${tag}.jsonl"; do
    [ -s "$OUT/$f" ] || {
      echo "MISSING: $OUT/$f" >&2
      missing_files=$((missing_files + 1))
    }
  done
done
for f in floor_params.txt provenance.txt timings.txt cards.txt SHA256_CKPT.txt; do
  [ -s "$OUT/$f" ] || {
    echo "MISSING: $OUT/$f" >&2
    missing_files=$((missing_files + 1))
  }
done
if [ "$missing_files" -ne 0 ]; then
  echo "FATAL: $missing_files file(s) missing — do NOT release the instance." >&2
  exit 1
fi
manifest_assert_all "$OUT" "${EXPECTED[@]}" || exit 1

if [ "$MODE" = "smoke" ]; then
  cat <<EOF

##########  PHASE-7 FLOORS SMOKE COMPLETE — ${N_RUNS} runs, all archives verified.

  THIS IS NOT A FLOOR. Seed ${FLOOR_SEED}, ${REPS} reps, ${UPDATES} updates, ${N_EVAL} episodes.
  Check exit codes, files, steps, hashes and timings only; read no eval mean.
  Delete $OUT on both sides after the round-trip check.
EOF
else
  cat <<EOF

##########  PHASE-7 FLOORS COMPLETE — ${N_RUNS} runs, all archives verified.

  STOP AND REPORT. Do not start the grid.

  Next is the floor report (the command is in this script's header): floors
  with means suppressed, the upper-bound power of each family member, the
  one STOP rule (design F3) and the measured cost. The grid (S4) needs that
  verdict and the owner's go-ahead.

  Copy $OUT/ off the instance IN FULL, including every .tar.zst and
  SHA256_CKPT.txt, and verify every hash there (artifact-persistence rule).
  Record git_commit from provenance.txt: it is the pinned tree.
EOF
fi
