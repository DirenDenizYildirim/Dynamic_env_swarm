# Work package P7-BUILD — Phase-7 engineering on the laptop, then a GPU smoke test on the 5090

> Fresh Claude Code session **on the owner's laptop**, at the repo root.
> Milestone by milestone. **STOP and report at every STOP marker.** Do not
> collapse two milestones into one.
>
> Written 2026-12-18 on branch `claude/great-tesla-mfep3a`, on top of commit
> `9137540` (the Phase-7 draft). If `git merge-base --is-ancestor 9137540 HEAD`
> fails after B0, **STOP and reconcile before doing anything else.**
>
> **This package builds and smoke-tests. It runs no Phase-7 science.** No
> floor run and no grid run happens here, and no Phase-7 money is spent beyond
> a few minutes of smoke test. Floors (S3) and the grid (S4) need the owner's
> ruling and their own go-ahead after this package reports.

---

## 0. Read these first, in this order

1. `CLAUDE.md`: the invariants and standing rules. Non-negotiable.
2. `phase7_design_v1.md` in full. It is what you are building. Its header
   says DRAFT; §7 (order of operations) and §8 (engineering owed) are your
   scope; §11 lists the owner choices O1–O5.
3. `HANDOFF.md` "Working agreements".
4. `docs/decision_log.md`: *T\* RULING* (2026-08-11) items 3 and 8, *§7
   PROPOSALS RULING* (2026-09-18) on ISO-4 and T = 2000, *PRE-UNBLIND RULINGS*
   (2026-09-26). They define the mechanisms Phase 7 reuses.
5. The Phase-6 instruments you are modelling on: `che/scripts/run_p6_grid.sh`,
   `lib_run_manifest.sh`, `run_m62_floors.sh`, `m62_report.py`,
   `p6_unblind.py`, `run_p6_post_unblind_evals.sh`, and their tests;
   `che/scripts/make_phase6_configs.py`; `che/tests/test_locks.py`.

**Do not re-rule anything.** If you think part of the draft is wrong, **STOP
and say so**; do not quietly build something else.

---

## Hard rules for this package

1. **No change to `che/env`, `che/train` or `che/eval`.** Phase 7 is defined as
   "nothing changes but the budget and retention". If something seems to need
   such a change, **STOP**.
2. **No Phase-7 science runs.** Never train a Phase-7 config (`p7_*`) at seeds
   **101–140** or at seed **0** (the floor seed), at any T. Smoke runs use
   seed **9001** only, at short T, with output **outside the repo**.
3. **No outcome reading, even in the smoke.** Smoke checks are structural:
   exit codes, files, steps, hashes, timings. Do not print, compute or look at
   any eval mean from a smoke run. The scripts must not print them either.
4. **The rulings bind only once transcribed** (CLAUDE.md meta-rule). Until the
   owner rules O1–O5 *in this session or an earlier one*, the draft's
   constants are **draft values** (see B1).
5. **Never touch the other project on the 5090.** Do not stop, kill or
   inspect its processes. The GPU part (G0–G4) waits until that job has
   finished, confirmed with `nvidia-smi` showing no other process on the card.
   JAX preallocates 75 % of the card, so two jobs cannot share it.
6. **Never `pkill -f pytest`** from a shell whose command line contains
   "pytest" (it kills itself and leaves the old run alive). Stop only
   processes this session started, by PID.
7. **No new dependency** (CLAUDE.md stack). **No GitHub credentials on the
   rented box**: ship code by `git archive`, not by cloning.
8. After each milestone: `ruff check` + `ruff format --check` on what you
   touched, the CPU suite (chunked, thread-capped), then commit naming the
   milestone (CLAUDE.md workflow), unless the owner says otherwise. Do not
   start the next milestone on a red suite.

Thread caps for every CPU-heavy command on the laptop:
`OMP_NUM_THREADS=4 MKL_NUM_THREADS=4 OPENBLAS_NUM_THREADS=4
XLA_FLAGS=--xla_cpu_multi_thread_eigen=false`, under `nice -n 15`.

---

## B0 — Get everything local

```
git status                      # must be clean; if not, STOP and ask the owner
git fetch origin claude/great-tesla-mfep3a
git log --oneline -1 FETCH_HEAD # shows the commit that added this file
```

Bring it onto the owner's working branch **only with a fast-forward**:
`git merge --ff-only FETCH_HEAD`. If the fast-forward is refused (local
commits the branch does not have), **STOP**: the owner decides how to
reconcile. Then:

```
uv run python -c "import sys, jax, jaxlib; print(sys.version.split()[0], jax.__version__, jaxlib.__version__)"
```

Python must be ≥ 3.12 and jax/jaxlib **0.11.0**. **jax 0.10.2 → STOP** (the
venv resolved on 3.11; a different toolchain from every Phase-6 measurement).

**Baseline:** run the full CPU suite, chunked and thread-capped, **before any
change**, and record the result. A red baseline is not yours to fix silently:
**STOP and report.**

**Deliverable:** toolchain line + baseline suite result. **STOP and report.**

---

## B1 — Ruling check (ask the owner; do not assume)

Ask: **"Have you ruled O1–O5 of `phase7_design_v1.md` §11? If so, what are
the rulings?"**

**Path R (ruled).** In ONE commit, before any engineering:
- Append Appendix A of the design to `docs/decision_log.md` with the date and
  O1–O5 filled in, exactly as ruled.
- Change the design's header to **REGISTERED**, with the ruling date; edit
  anything O1–O5 change (e.g. m = 2 under O1 changes z_α to 2.2365 and §3's
  falsifier constant).
- Create `che/scripts/p7_constants.py` holding every Phase-7 constant
  (T = 3000, K = 40, seed range 101–140, SIDAK_M, retention 41 and its
  relationship, ckpt interval 50, the checkpoint-eval steps, eval seed 0,
  N_EVAL 512, survival target 0.0096, completion target 0.03, POWER_STOP
  0.80, O4's second eval seed if ruled). Register each in `docs/locks.yaml`
  under `analysis:` with `module: che.scripts.p7_constants`, `locked: true`,
  `source` = the new decision-log entry, so `test_locks.py` asserts them.
- CPU suite + `test_locks.py` green, then commit.

**Path D (not ruled yet).** Build in draft mode:
- `che/scripts/p7_constants.py` exists with the draft's values and a header
  stating **"DRAFT VALUES — not locked until PHASE 7 REGISTRATION is
  transcribed"**. **Nothing Phase-7 enters the `analysis:` registry** and no
  decision-log entry is written (the lock rule: a constant lands in
  `locks.yaml` in the commit its ruling is transcribed).
- Make the family size m a value read from `p7_constants.py`, never a
  literal elsewhere, so O1 is a one-line change at ruling time.
- Every later milestone reads constants only from `p7_constants.py`.

**Deliverable:** which path, and the commit. **STOP and report.**

---

## B2 — The three configs

Extend `make_phase6_configs.py` with a **T = 3000 variant set** beside
`T2000_VARIANTS`: `p7_iso_t3000.yaml`, `p7_joint_t3000.yaml`,
`p7_iso4_t3000.yaml`.

- Mixtures **byte-identical** to `p6_iso`, `p6_joint`, `p6_iso4`; only the
  header comment and `train.ckpt_max_to_keep` differ.
- Retention from a helper `retention_covering(t_from, t_to, interval)`:
  (3000 − 1000)/50 + 1 = **41**, never written by hand (the GAMMA_T_RETENTION
  precedent: the relationship is the locked fact, not the number).
- Register the three configs in `docs/locks.yaml`'s config registry with the
  same `theta`/`env`/`explicit` mapping as their `p6_` counterparts
  (`test_every_config_in_the_tree_is_registered` requires it; these entries
  carry only existing env locks, no new constant).
- Tests: weights re-derived; retention equals the helper's value and covers
  t = 1000…3000 at interval 50; **regenerating leaves every existing
  generated file byte-identical**; no training config carries β = 0.49
  (existing test; confirm it covers the new files).

**STOP and report.**

---

## B3 — The grid job, `che/scripts/run_p7_grid.sh`

Model it on `run_p6_grid.sh`; reuse `lib_run_manifest.sh` unchanged.

- **Arms** iso, joint, iso4 → the three `p7_*_t3000.yaml` configs.
  **Seeds** from `p7_constants.py` (101–140), the same integers in every arm.
  **Order seed-major, arm-minor**: iso, joint, iso4 at 101, then 102.
- **Per run:** train T updates → eval at θ\* (`theta_star_holdout.yaml`,
  `--allow-hash` the training hash, eval seed 0, 512 episodes) at the final
  step with the `ckpt_step == T` assertion → **checkpoint evals** at the
  registered steps (t = 1000, 1500, 1650, 1800, 1950, 2000, 2100, 2250, 2400,
  2550, 2700, 2850) via the harness's `--step`, each asserting the evaluated
  step → (O4, if ruled) the second eval draw at T → archive + sha256 +
  manifest entry **last**. Each checkpoint eval writes its own JSON/NPZ; the
  script reads none of them.
- **Stamp** on first run, re-checked on every resume: arms, T, k, **seed
  range**, eval config, eval seed, eval-step list, and the **pinned commit**.
  A mismatched resume is refused.
- **Science-tree guard, without needing git history on the box:** the
  stamp records the pinned commit and the **tree hashes**
  `git rev-parse <pin>:che/env`, `:che/train`, `:che/eval`. Before any run
  the job recomputes them from the working files with a scratch index
  (`GIT_INDEX_FILE=<tmp> git add -A che/env && git write-tree
  --prefix=che/env/`, likewise for train and eval) and refuses on any
  mismatch. Checked 2026-12-18: a fresh `git init` over `git archive`d files
  reproduces the commit's tree hash exactly. Provenance also records
  `git diff 41b11cd..<pin> -- che/env che/train che/eval`, made on the
  laptop (it should be the 2026-10-10 docstring change in
  `che/env/config.py` only).
- **Smoke mode** (`SMOKE=1`): seed **9001** only, `UPDATES=150`,
  `EVAL_STEPS="50 100"`, `N_EVAL=32`, k = 1. It **refuses** seeds 0 and
  101–140, refuses any `OUT` inside the repo, and refuses
  `che/bench/results/phase7/`. Real mode refuses every non-registered
  parameter.
- **Computes no cross-arm quantity and prints no outcome.** A test greps the
  script for the analysis entry points, as `test_p6_grid.py` does.
- **Resume costs ≤ 1 run per interruption** (T\* ruling item 8). A run is
  done iff its archive and hash exist and verify.
- `che/tests/test_p7_grid.py`: layout, order, seed range, stamp refusal,
  smoke refusals, eval-step list equals `p7_constants.py`, retention ≥ the
  eval window, no analysis call.

**STOP and report.**

---

## B4 — Floors: `run_p7_floors.sh` and `p7_floor_report.py`

- **Leave `run_m62_floors.sh` and `m62_report.py` behaviourally unchanged.**
  They are the provenance of the Phase-6 floors, and `test_locks.py` asserts
  `m62_report.py`'s literals. Write thin Phase-7 counterparts.
- Floors: 8 reps × 3 arms at seed 0, T = 3000, same configs and eval as the
  grid, own `OUT` (`che/bench/results/phase7/floors/`), refuse-nonempty kept,
  archives + hashes. `SMOKE=1`: seed 9001, 2 reps, `UPDATES=150`,
  `N_EVAL=32`, `OUT` outside the repo, same refusals as B3.
- `p7_floor_report.py`, **means suppressed mechanically** (as
  `m62_report.py`): per-arm, per-metric floor sd; the **upper-bound** power of
  each family member at k = 40 and z_α from `p7_constants.py`, at the targets
  (survival 0.0096, completion 0.03), on the combined-variance form
  `√((σ_a² + σ_b²)/k)`; the **STOP rule** (design §5 F3: Γ₄ survival
  upper-bound power < 0.80 → STOP); UNDERPOWERED flags for completion members
  below 0.80; drift over the final 100 updates per arm against its own floor,
  **reported only**; a timing summary (train s/update, eval s, archive s) and
  the projected cost of the grid + checkpoint evals at a **rate given on the
  command line**.
- Tests on **synthetic** eval JSONs and timings: suppression holds, power
  arithmetic matches a hand-computed case, the STOP fires and does not fire
  where it should.

**STOP and report.**

---

## B5 — The analysis instrument: `p7_unblind.py` + `test_p7_unblind.py`

Implements design §2–§4 exactly: the family at m from `p7_constants.py`,
unpaired SE from the grid's own seed dispersion, normal z, Šidák CIs,
exclusion X = (z_α + z_0.8)·sd; rules **R1–R5** (every row of the R2 and R3
tables, the R4 falsifier, the R5 eleven-point sign rule with its null
caveat); descriptive blocks **D1–D6** (and D7 if O4) at 95 %, labelled; a
"what this instrument is blind to" section (arm-symmetric effects, the single
eval draw, ceiling compression, not a convergence claim).

- **Refuses to run** unless the floor and grid manifests verify, the
  floor report exists, and the current commit is the recorded **frozen**
  analysis commit (design S6). It refuses any artifact whose stamp does not
  match `p7_constants.py`.
- **Built and tested on synthetic data only.** Test every R2/R3 row, the
  falsifier pass/fail, a stable and an unstable sign sequence, a null with
  flips (reads UNSTABLE with the null caveat), and that nothing relabels
  Phase 6 (R6: the instrument never reads Phase-6 artifacts except the
  Phase-6 point estimates D1 compares against, copied as constants with
  their ledger row IDs).

**Deliverable:** full CPU suite green, `ruff` clean, commit, and **push the
branch to `origin`** for the owner to review. **STOP and report.** Name the
pinned commit the GPU part will use.

---

## G0 — The box (only once the other project has finished)

- `nvidia-smi`: card is an **RTX 5090** and **no other process** holds it.
  Otherwise wait; do not touch the other job.
- Network gate: time one PyPI download; a link too slow for a ~3–4 GB CUDA
  sync is a reason to wait or switch, not to proceed slowly.
  `export UV_HTTP_TIMEOUT=600`.
- Ship the pinned commit **without** `che/bench/results/`:

  ```
  git archive -o p7_ship.tar <pin> -- che docs pyproject.toml uv.lock ':(exclude)che/bench/results'
  ```

  2.2 MB on 2026-12-18; with `che/bench/results/` it is ~922 MB, so the old
  "ship `che docs pyproject.toml uv.lock`" advice is stale. No `m06/`, no
  checkpoints, no credentials. On the box: untar, `git init`, so the B3
  tree-hash guard can run; it needs no history.
- `uv sync --extra cuda`, then the toolchain line with `jax.devices()`:
  Python ≥ 3.12, jax/jaxlib 0.11.0, a CUDA device. **0.10.2 → STOP.**

**STOP and report** (card, driver, toolchain line).

---

## G1 — Box tests

```
uv run pytest che/tests/test_ippo.py che/tests/test_pbt.py \
              che/tests/test_metrics.py che/tests/test_locks.py \
              che/tests/test_phase6_configs.py che/tests/test_p7_grid.py \
              che/tests/test_p7_unblind.py -q
```

plus the B4 tests. This is the Phase-6 box smoke subset plus Phase 7's. **Do
not run the rest of the suite on the GPU** and do not "fix" anything it says
there: it is a CPU suite, and its golden digests are not GPU references.
**Red → STOP.**

---

## G2 — End-to-end smoke on the card

1. `SMOKE=1 bash che/scripts/run_p7_floors.sh` → `p7_floor_report.py` on its
   output with `--rate 0.506`. Check: exit 0, means suppressed, archives
   verify, timing summary present.
2. `SMOKE=1 bash che/scripts/run_p7_grid.sh` (3 arms × seed 9001 × T = 150,
   checkpoint evals at 50 and 100). Check: exit 0; every `ckpt_step`
   assertion passed; archives + hashes verify; **re-running skips every run**
   (resume).
3. **Kill-and-resume:** fresh smoke `OUT`, start the grid, send SIGTERM to
   *your* training process mid-run, rerun, confirm it resumes and completes
   with ≤ 1 run lost.
4. Peak GPU memory during a smoke run (from `nvidia-smi`), to confirm the
   single-learner config fits the 5090's 31.8 GiB.

Report timings only. **No eval mean is read.**

---

## G3 — Off-instance round trip

Pull the smoke artifacts to the laptop, verify every hash there (the
artifact-persistence rule, dry-run), then **delete the smoke artifacts on
both sides**. They are not results and enter no directory under
`che/bench/results/`. Leave the box running; it is the owner's.

---

## G4 — Cost projection and the final report

From the measured train s/update (correct for compile by comparing the two
smoke lengths if you have them; otherwise say compile is included), project
one T = 3000 run, the floors (24 runs), the grid (120) and the checkpoint
evals (1440, plus 120 if O4) at **$0.506/h** (owner-reported, 2026-12-18), and
compare with the authorization (O2; the draft proposes $55). The draft's
estimate is ~69 GPU-hours, ~$35 at this rate (design §6, Appendix B).

Write `che/bench/results/phase7/build/build_report.md`: toolchain, card,
driver, test results, smoke checks, memory, timings, projection, and the
pinned commit. No outcome numbers. Commit it (laptop side) and push.

**STOP and report. This package ends here.** The next step is the owner's:
rule O1–O5 if not yet ruled (Path R of B1), then authorize S3 (floors) on
this card.
