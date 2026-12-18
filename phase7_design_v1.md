# Phase 7 Design — v1 (REGISTERED 2026-12-19): the budget follow-up

**Status: REGISTERED 2026-12-19.** The owner ruled O1–O5 (§11) on 2026-12-19:
"all recommended". The entry of Appendix A is in `docs/decision_log.md`
(*PHASE 7 REGISTRATION*), with the date and the five choices filled in; the
constants are in `che/scripts/p7_constants.py` and `docs/locks.yaml`
(`analysis:`), asserted by `che/tests/test_locks.py`; this header changed in
the same commit. Written as a draft on 2026-12-16 in a Claude Code web
session. Registration fixes the design and the spend ceiling. It starts no
run: S1 (engineering) precedes any rental, and the floors (S3) and the grid
(S4) each wait for the owner's go-ahead (`phase7_build_prompt.md`).

**Owner input before the ruling (chat, 2026-12-16):** open to more GPU
spend; *"3 arms × 40 seeds × T = 3000, fresh"*; *"Draft at k 40"*.

> **Author caveat, stated up front.** This draft was written by the same
> builder that recommended the follow-up in the same session. That is the
> failure mode this project keeps catching. §10 lists what an independent
> reviewer should attack first.

> **Post-unblind design, stated plainly.** Unlike Phase 6, this design is
> written **after** the Phase-6 unblind (2026-09-26) and with every Phase-6
> result known. Its outcomes are unseen: every run is new, on seeds no
> earlier run used. What it cannot claim is that its *question* was chosen
> blind. The question was chosen because of what Phase 6 found. The paper
> must say so.

---

## 0. What is being tested, and why

Phase 6 registered a **fixed-budget** estimand at T\* = 1000 (T\* RULING,
2026-08-11) and found (UNBLIND RESULT; POST-UNBLIND STAGE RESULT):

- Γ = JOINT − ISO: survival +0.0096 (Šidák CI [+0.0047, +0.0144]), completion
  null (`phase6/unblind/report.md`).
- Γ₄ = JOINT − ISO-4: survival −0.0003 (CI [−0.0068, +0.0063]), so the
  survival gain does not survive the inert-share correction
  (`phase6/post_unblind_analysis/post_gamma4_t2000.md`).
- Γ(t) sign **unstable** over the final half on both co-primaries; the
  survival gap opens only at t ≥ 900.

The 4-seed T = 2000 subsample (descriptive only) shows the policies were still
learning at T\* = 1000 (same file, `t2000` section):

| at θ\*, eval seed 0 × 512 | ISO T=1000 (k=72) | ISO T=2000 (k=4) | JOINT T=1000 (k=72) | JOINT T=2000 (k=4) |
|---|---|---|---|---|
| completion | 0.7772 | 0.9215 | 0.7600 | 0.9218 |
| survival | 0.9158 | 0.9281 | 0.9254 | 0.9439 |

and JOINT's training-surface completion is still rising at update 2000
(0.9086 → 0.9156 over the last 100 updates; same JSON, `t2000.curves`).

**The question.** At a longer matched budget, **T = 3000**:

1. **Composition at matched active share (Γ₄).** Does training on the
   couplings together, rather than separately, change completion or survival
   once the share of training with an active stressor is matched?
2. **Persistence (Γ).** Does the Phase-6 survival gain of JOINT over ISO
   persist, vanish or reverse?

**What it is not.** It is not a convergence claim: T = 3000 is a second fixed
budget, and "at convergence" is never claimed (T\* ruling, item 2, carried
over). It does not address the Medium-siting limitation (§10 item 4).

---

## 1. Arms, seeds and budget

| arm | training config (mixture unchanged) | role |
|---|---|---|
| **ISO** | `p6_iso.yaml`: {A-only, B-only, δ-only} × {0.43, 0.70}, 1/6 each | Phase-6 control |
| **JOINT** | `p6_joint.yaml`: {all-on} × {0.43, 0.70}, 1/2 each | Phase-6 treatment |
| **ISO-4** | `p6_iso4.yaml`: {A-only, B-only} × {0.43, 0.70}, 1/4 each | active-share-matched control |

- **Nothing changes but the budget and checkpoint retention.** Same
  architecture, IPPO hyperparameters, locked environment constants,
  `n_envs` 256, `rollout_len` 128, `ckpt_interval` 50, eval config
  `theta_star_holdout.yaml` (all-on, β = 0.49 held out of every arm), **eval
  seed 0 × 512 episodes** (the Phase-6 draw, so the two phases share one eval
  instrument).
- **T = 3000 updates** per run (≈ 98.3 M environment steps: 256 × 128 ×
  3000). No learning-rate schedule exists (`che/train/ippo.py`; verified for
  T = 2000 in the §7 PROPOSALS RULING), so updates 1–1000 of a T = 3000 run
  are the same procedure as a Phase-6 run.
- **k = 40 per arm, seeds 101–140, the same integers in every arm.**
  - **Why fresh integers are required, not just preferred.** With no LR
    schedule, a T = 3000 run at seed s replays the Phase-6 seed-s trajectory
    through update 1000, up to run-to-run nondeterminism. Seeds 1–72 (ISO,
    JOINT) and 1–20 (ISO-4) would re-run trajectories whose outcomes have
    already been read. 101–140 overlaps no earlier run: confirmatory 1–72,
    secondary 1–20, ISO-4 1–20, T = 2000 1–4, floors seed 0.
  - **Same integers across arms**: conservative under the registered
    unpaired SE (`run_p6_grid.sh` decision (a), carried over).
- **Checkpoint retention: 41**, covering updates 1000…3000 at interval 50,
  on all three arms. It must cover t = 1000 (§4 D1), t = 2000 (§4 D2) and the
  final half 1500…3000 (§3 R5). Orbax keeps the last `max_to_keep` saves, so
  the window [1000, 3000] needs (3000 − 1000)/50 + 1 = **41**. Locked as the
  **relationship** `retention ≥ (T − 1000)/ckpt_interval + 1`, asserted by
  test, never by a flag (GAMMA_T_RETENTION precedent). ~4 MB per checkpoint
  (Phase-6: ~44 MB per 11) → ~164 MB/run, ~20 GB for the grid.
- **Science tree.** `che/env`, `che/train` and `che/eval` differ from the
  Phase-6 unblind tree `41b11cd` only by a docstring in
  `che/env/config.py` ("stressor configuration" → "environment
  configuration", `361bec3`, 2026-10-10), checked this session with
  `git diff 41b11cd..HEAD`. The Phase-7 job pins its own tree at S1 (§7),
  records that diff in provenance, and asserts no science-tree change from
  the pin.

---

## 2. Estimands and the confirmatory family

At **T = 3000**, θ\*, eval seed 0 × 512 episodes:

- **Γ₄(3000) = J(JOINT) − J(ISO-4)** — the composition question (§0 item 1).
- **Γ(3000) = J(JOINT) − J(ISO)** — the persistence question (§0 item 2).

**Confirmatory family: {Γ₄_completion, Γ₄_survival, Γ_completion,
Γ_survival}, Šidák m = 4**, family α = 0.05 → per-comparison α = 0.012741,
**z_α = 2.4909**. (O1, ruled 2026-12-19: m = 4. The alternative, m = 2 on Γ₄ alone
with Γ descriptive, was not taken.)

Statistic, as Phase 6 (PRE-UNBLIND RULINGS (iii), (v)):
estimate = mean_b − mean_a over k = 40 seeds per arm;
sd = √(s_a²/40 + s_b²/40) from **the grid's own per-arm seed dispersion**,
unpaired (contrast-SE amendment, 2026-08-03); z = estimate / sd; **reject iff
|z| > z_α**; Šidák CI = estimate ± z_α · sd; the t critical value is printed,
not applied. **Exclusion bound X = realized MDE80 = (z_α + z_0.8) · sd =
3.3325 · sd**, the form Phase 6 used for exclusions.

B̂ = ISO-4 − ISO = Γ − Γ₄ is determined by the family members and is not
itself in it (§4 D3).

---

## 3. Reading rules — registered before any run, not revisable after the look

**R1. Report every family member** with estimate, z, decision, Šidák CI and
X. "Rejects negative" means |z| > z_α with estimate < 0; a negative estimate
that does not reject is a **null** (PRE-UNBLIND RULINGS (i), carried over).

**R2. Composition (Γ₄), per co-primary.**

| Γ₄ outcome | what the paper says |
|---|---|
| null | "At matched active share, no composition effect on [metric] is detectable at T = 3000." CI and X₄ quoted as an **exclusion**, never as an absence. |
| rejects + | "At matched active share, training on the couplings together raises [metric] at T = 3000." Stated at abstract level **beside** Phase 6's T = 1000 null. Never "at convergence". |
| rejects − | "At matched active share, JOINT's [metric] is lower than ISO-4's at T = 3000." |

**R3. Persistence (Γ), per co-primary.**

| Γ outcome | Γ₄ on the same metric | what the paper says |
|---|---|---|
| rejects, Phase-6 sign | CI includes 0, or opposite sign | "The Phase-6 gain persists at T = 3000 and again does not survive the inert-share correction." The §7-proposal-1 qualifier, carried over verbatim: no composition wording without it. |
| rejects, Phase-6 sign | rejects, same sign | "The gain persists, and at T = 3000 it survives the correction" (R2's "rejects +" row applies). |
| null | any | "The Phase-6 [metric] difference is not detectable at T = 3000", with X as an exclusion. |
| rejects, opposite to Phase 6 | any | Reported as a reversal between budgets. |

For completion, whose Phase-6 Γ was null, "Phase-6 sign" rows do not apply;
completion Γ is read as R2 reads Γ₄.

**R4. Asymmetry needs the falsifier.** Any statement that one co-primary
moves while the other does not ("paid in agents, not in task") requires, for
that contrast, **|z_null| + z_α < |z_reject|** at z_α = 2.4909 — the Phase-6
branch-B falsifier (registered 2026-08-13) at the new α. Without it, each
metric is reported separately and no asymmetry is claimed.

**R5. Budget robustness — Phase-6 rule (iv), transposed.** For each family
member, Γ(t) at **t = 1500, 1650, …, 3000: 11 points**, the final half at
the Phase-6 point count; t = 3000 is the grid's own eval. **Budget-robust iff
all 11 point estimates share one nonzero sign.** Accepted in advance, as in
Phase 6: on a member that does not reject at T = 3000, chance flips read
UNSTABLE, and that reading is reported as what a null produces, not as a
finding.

**R6. Phase 7 relabels nothing in Phase 6.** Branch B, the inert-share
qualifier and the "sign unstable over the final half" suffix stand as **the
fixed-budget result at T\* = 1000**. Phase 7 is reported beside it as a
second, longer budget. Where the two disagree, both are reported, each with
its budget named.

**R7. No new bar after registration.** No magnitude threshold on B̂, no
threshold on any §4 item, and no channel joins the family later (instruments
law, clause 2).

---

## 4. Secondary and descriptive — out of family, decide nothing

95 % intervals, not family-corrected, labelled descriptive wherever shown.

- **D1. Direct replication of Phase 6 at t = 1000**, on seeds 101–140: Γ, Γ₄
  and B̂ on both metrics. Reading: **"consistent with Phase 6" iff the
  Phase-6 point estimate lies inside the new 95 % CI.** Caveats stated where
  reported: a different rented unit of the same card model; at T = 1000
  dispersion, k = 40 resolves completion poorly (Appendix B).
- **D2. t = 2000**: Γ and Γ₄ on both metrics — the k = 40 counterpart of
  Phase 6's 4-seed T = 2000 subsample.
- **D3. B̂ = ISO-4 − ISO at T = 3000**, both metrics.
- **D4. Episode return and fire deaths per episode**, JOINT − ISO and
  JOINT − ISO-4 at T = 3000. Return is what training optimizes (task reward
  minus 0.5 per death). It is reported because at T = 1000 the survival gain
  coexisted with a nominally lower return (−0.4958, z −1.44, descriptive;
  `phase6/unblind/report.md`).
- **D5. Per-arm training-surface learning curves**, 0–3000, mean ± seed sd,
  from the training logs.
- **D6. Per-arm θ\* means at T = 3000 with headroom (1 − mean).** No ceiling
  threshold, because no floor exists for one; §5's blind-spot statement
  applies.
- **D7. (O4, ruled yes)** a second eval draw at T = 3000 (eval seed 1 × 512), Γ
  and Γ₄, to show how much the intervals depend on the common draw.

---

## 5. Floors, power and the one STOP rule

**F1. Floors at T = 3000, on the grid unit, before any grid run.** 8
identical reps at seed 0 × 3 arms = **24 runs**, the same configs as the
grid (`run_m62_floors.sh` procedure). Floors are per-metric, per-hardware
and per-artifact (CLAUDE.md), so none measured in Phase 6 grades Phase 7.
This is also the shakedown, and it times a T = 3000 run (§6 is an estimate
until then). **Any process surprise STOPs the phase.**

**F2. NO-PEEKING.** The floor report suppresses outcome means mechanically,
as `m62_report.py` does. Floors are seed-0 reruns and carry no cross-arm
outcome information.

**F3. Design-stage power, an UPPER bound and labelled as one.** On the
measured floors, at k = 40 and z_α = 2.4909, the report prints the power of
each family member at the registered targets:
**survival 0.0096** (the Phase-6 Γ_survival estimate, ledger RES-2) and
**completion 0.03** (`TARGET_EFFECT`, `m62_report.py`).

**STOP rule (the only one):** if the upper-bound power for **Γ₄_survival** at
0.0096 is **below 0.80** (`POWER_STOP`), STOP before any grid run; the owner
re-rules k. Completion power below 0.80 does not STOP: completion members
carry a pre-stated **UNDERPOWERED** flag with power printed.

**F4. Realized power** from the grid's own dispersion is reported beside
every result and **never re-engineered** (design v2 §5, superseded note,
item 2).

**F5. Beat-reproducibility hurdle:** seed sd / floor sd per arm and metric,
reported as in Phase 6.

**F6. Drift** over the final 100 updates, per arm against its own floor: a
**reported** statistic that grades nothing (plateau criterion retired,
T\* ruling item 1).

**Priors, not bars (Appendix B).** On the Phase-6 T = 1000 dispersions,
k = 40 at m = 4 gives Γ₄_survival MDE80 **0.0091** (84 % power at 0.0096)
and Γ_survival **0.0097** (80 %). Completion is the weak metric at T = 1000
dispersion (MDE80 ≈ 0.047, ~35 % power at 0.03), but θ\* completion seed sd
fell from 0.065 to 0.026 between T = 1000 and 2000 (4 seeds), and on the
T = 2000 basis completion MDE80 is ≈ 0.020. **T = 3000 dispersion is
unmeasured; F1 measures it.**

---

## 6. Hardware, run plan and cost

**One RTX 5090 unit for every Phase-7 run** (floors, grid and the extra
checkpoint evals), so no Phase-7 contrast is cross-unit; `cards.txt`
records it. If more than one unit is used (O5), seeds are chunked in whole
seed blocks so ISO, JOINT and ISO-4 at each seed share a unit (the Phase-6
seed-boundary argument), and the paper reports the block structure.

**Order: seed-major, arm-minor** — ISO, JOINT, ISO-4 at seed 101, then 102.
A truncated grid leaves a smaller balanced design (Phase-6 decision (c)); a
short grid is an incident to report, never a choice of k.

**Checkpoint evals on the box (a change from Phase 6, stated).** Each grid
run evaluates its retained checkpoints at t = 1000, 1500, 1650, …, 2850 and
2000 (12 evals; t = 3000 is the run's own eval) and **writes** the JSONs. No
cross-arm quantity is computed; Γ(t), D1 and D2 are read only by the
post-unblind instrument. Phase 6 deferred these evals to a later rental (T\*
ruling item 3). Doing them on the grid unit removes a second rental and a
cross-unit eval, and relies on the grid's own principle that writing a
per-arm eval is not reading it.

**Cost — an estimate, timed at F1.** Basis, measured on the 5090
(`decision_log.md`, the per-card timing table at lines 4379–4382): a
T = 1000 run is **519.35 s train + 9.40 s eval = 528.8 s**, at **$0.549/h**
(line 4318): $0.081/run. A T = 3000 run is taken as 3 × 519.35 s train
(an overestimate, since compile does not scale) + 9.40 s eval + ~45 s to
archive 41 checkpoints (unmeasured on the 5090; Phase 6 archived 11 in
~12 s on the PRO 6000, §7 PROPOSALS RULING cost basis) ≈ 1612 s, taken as
**1620 s ≈ $0.247**. Each extra checkpoint eval: 9.40 s.

| item | runs / evals | GPU-h | $ at $0.549/h |
|---|---|---|---|
| F1 floors | 24 runs | 10.8 | 5.93 |
| grid | 120 runs | 54.0 | 29.65 |
| checkpoint evals | 1440 evals | 3.8 | 2.06 |
| **total** | | **68.6** | **37.64** |
| O4 second eval draw | 120 evals | 0.3 | 0.17 |

Plus per-rental setup (~$1.5, `HANDOFF.md` precedent) and storage. **The
rate is from 2026-09-21; S2 re-derives the total at the rented rate and
STOPs if it exceeds the authorization.** Wall-clock: ~3 days on one unit.
Authorization: **$55** (O2, ruled 2026-12-19). With O4 ruled yes the
estimate is 68.9 GPU-h, $37.81 (the total above plus the O4 row).

---

## 7. Order of operations

| step | what | gate |
|---|---|---|
| **S0** | Owner rules O1–O5; Appendix A appended to `docs/decision_log.md`; locks added; this file → REGISTERED; commit. Optional external timestamp (O3). | binds nothing before this |
| **S1** | Engineering §8, CPU suite green, `ruff` clean; analysis instrument tested on **synthetic data only**; commit **pins the Phase-7 tree** and records `git diff 41b11cd..<pin> -- che/env che/train che/eval`. | no rental before S1 |
| **S2** | Rent one 5090 unit; `cards.txt`; re-derive cost at the rented rate. | > authorization → STOP |
| **S3** | F1 floors, 24 runs; floor report (means suppressed). | F3 STOP rule; any surprise → STOP |
| **S4** | Grid, 120 runs + checkpoint evals; manifests; archives + sha256. | computes no cross-arm quantity |
| **S5** | Pull; verify every hash off-instance **before** releasing the unit (artifact-persistence rule). | unverified → do not release |
| **S6** | Freeze the analysis tree by commit; owner attests that no Phase-7 per-arm or cross-arm mean has been read. | |
| **S7** | **One look:** the Phase-7 instrument → report; decision-log *PHASE 7 RESULT* entry recording the registered consequences of §3. | §3 only |
| **S8** | Phase report; second copy of archives; CLAUDE.md layout refreshed; HANDOFF rewritten; paper updates (below). | phase-close checklist |

**Paper consequences.** Phase 7 touches §9 (a new subsection), §10 (the
budget limitation) and one sentence each in the abstract and §1. Notably the
§1 sentence "Nor do we claim that the survival gap is robust to the training
budget" is the one Phase 7 answers. §§3–8 are independent of it, so
writing them proceeds in parallel.

---

## 8. Engineering owed before any run (S1)

1. **Generated configs** `p7_iso_t3000.yaml`, `p7_joint_t3000.yaml`,
   `p7_iso4_t3000.yaml`: byte-identical mixtures to `p6_iso`, `p6_joint`,
   `p6_iso4`, retention 41. The generator gains a T = 3000 variant set beside
   `T2000_VARIANTS`, with a `retention_covering(t_from, t_to, interval)`
   helper; `test_phase6_configs.py` re-derives every weight. **No existing
   generated file changes.**
2. **Locks** (`docs/locks.yaml`, asserted by `test_locks.py`): `T_P7 = 3000`,
   `K_P7 = 40`, `P7_SEED_RANGE = 101..140`, `SIDAK_M_P7` (4, or 2 under O1),
   the P7 retention relationship, `P7_TARGET_SURVIVAL = 0.0096`. Each entry
   cites the Phase-7 decision-log entry.
3. **Grid job.** `run_p6_grid.sh` hardcodes seeds `1..K_CONF` and the
   10-arm Phase-6 layout. Phase 7 needs a seed start, the three-arm set and
   the per-run checkpoint evals: a `run_p7_grid.sh` reusing
   `lib_run_manifest.sh`, with the stamp carrying arms, T, k, **seed range**,
   eval config and eval seed, and refusing a mismatched resume. A test asserts
   the layout, seed-major order, the seed range, and that nothing computes a
   cross-arm quantity.
4. **Floor job and report.** `run_m62_floors.sh` with `ARMS` = iso, joint,
   iso4, `UPDATES=3000`, its own `$OUT`; the floor report generalized to the
   three-arm set, m = 4 and the F3 targets, means suppressed.
5. **Analysis instrument** `p7_unblind.py` + `test_p7_unblind.py`: §2 family,
   §3 rules R1–R5 (including the R4 falsifier and R5 sign rule), §4 blocks,
   realized power; refuses to run unless floor and grid manifests verify and
   its own tree is the frozen S6 commit; built and tested on synthetic data
   before any Phase-7 artifact exists.
6. **Provenance**: archives `tar.zst` + `SHA256_CKPT.txt` per directory under
   `che/bench/results/phase7/`; the job fails if an archive or hash is
   missing.

---

## 9. What this does NOT change

- Any Phase-6 result, reading, branch label, qualifier or suffix (R6).
- `T_STAR = 1000`, `SIDAK_M = 2`, `K_CONFIRMATORY_REALIZED = 72`, or any
  other Phase-6 lock. Phase-7 constants are new entries beside them.
- Any environment constant, config mixture or line of `che/env`, `che/train`
  or `che/eval`.
- The venue pair, the format, or the WRITING ROLES ruling.

---

## 10. What an independent reviewer should attack first

1. **The question was chosen after the look** (header). The outcomes are
   unseen, but the targets come from Phase 6 (0.0096 is Phase 6's own
   estimate) and the motivation is Phase 6's instability. The paper must
   present Phase 7 as a registered follow-up, not as part of the original
   registration.
2. **k = 40 is sized to the Phase-6 effect, not below it.** On the T = 1000
   prior, Γ_survival has ~80 % power at 0.0096; an effect half that size is
   likely missed and would read as a null with X ≈ 0.01. A null here bounds
   effects of about a point, not smaller ones.
3. **Ceiling compression.** θ\* survival was already 0.93–0.94 at T = 2000
   (4 seeds). Near the ceiling, differences compress and an exclusion bounds
   absolute points, not the share of remaining headroom. D6 reports headroom;
   no threshold grades it.
4. **It leaves the composition test's main weakness untouched.** θ\* is still
   Medium, where Coupling B's measured survival effect was −0.0003 and δ is
   inert under the frozen encoder. Phase 7 answers the budget objection only.
5. **T = 3000 is another fixed budget.** JOINT's training surface was still
   rising at 2000; if it is still rising at 3000, the same objection returns
   at a higher level. D5 shows it; nothing claims convergence.
6. **One eval draw** (seed 0) again; intervals are conditional on it unless
   O4 is taken.
7. **Checkpoint evals on the box** (§6) depart from the Phase-6 mechanism.
   The argument is that writing is not reading, the same one the grid's own
   eval JSONs already rest on; a reviewer may still prefer separation.
8. **The D1 replication is cross-unit and cross-phase**, against Phase-6
   numbers from another unit, and is descriptive only.

---

## 11. Owner choices — ruled 2026-12-19 ("all recommended")

| # | choice | builder's recommendation | ruled |
|---|---|---|---|
| **O1** | Family: **m = 4** {Γ₄, Γ} × {completion, survival}, or **m = 2** on Γ₄ alone (Γ descriptive) | **m = 4.** Both questions motivate the phase; m = 2 buys ~0.0007–0.0008 of survival MDE80 (Appendix B) and demotes the persistence answer to descriptive. | **m = 4** |
| **O2** | GPU authorization | **$55** against the ~$38 estimate (~40 % margin for rate change, setup, one restart). | **$55** |
| **O3** | External timestamp for this registration (e.g. an OSF registration; anonymized view-only links exist for review) | Worth it: git dates in a private repo are not verifiable by a reviewer. **Check TMLR's anonymity policy first**; `99_pre_submission_checklist.md` currently forbids OSF links in the submission. | **yes, after the policy check**; neither is done yet, and the mechanism is not chosen |
| **O4** | Second eval draw (D7), ~$0.2 | **Yes**: removes a standing limitation for 120 evals. | **yes** (eval seed 1 × 512) |
| **O5** | One unit (~3 days) or several in seed blocks (~1 day) | **One unit**, unless calendar time matters more than the block-structure disclosure. | **one unit** |

---

## Appendix A — the decision-log entry as proposed (appended 2026-12-19 with the date and O1–O5 filled in; the log is the record)

> ## PHASE 7 REGISTRATION — the budget follow-up: ISO, JOINT, ISO-4 × k = 40 fresh seeds × T = 3000 (owner, 2026-12-__)
>
> Transcribed in the session it was issued, per the meta-rule (2026-07-28).
> **Post-unblind:** every Phase-6 result is known (UNBLIND RESULT, SECONDARY
> RESULT, POST-UNBLIND STAGE RESULT). No Phase-7 run exists; no seed in
> 101–140 has been trained on any arm.
>
> ### THE RULING
>
> > **GPU spend is reopened for one registered follow-up**, Phase 7,
> > designed in `phase7_design_v1.md` (status REGISTERED from this commit).
> > Three arms (ISO, JOINT, ISO-4, mixtures unchanged), **k = 40 per arm on
> > fresh seeds 101–140**, **T = 3000**, evaluated at θ\* on the Phase-6 eval
> > draw. Confirmatory family {Γ₄, Γ} × {completion, survival}, **Šidák
> > m = [4 | 2, per O1]**. Reading rules R1–R7 (design §3) are fixed now and
> > not revisable after the look. **Authorization: $[O2]**, re-derived at
> > the rented rate before any run.
>
> ### What it supersedes
>
> The owner's 2026-09-26 close of GPU spend ("no GPU spend, and none to
> propose", recorded in `HANDOFF.md` and `phase6_report.md`), and the same
> day's decline of the ISO-4 k = 72 extension, which this design replaces
> with a fresh three-arm grid. Nothing else.
>
> ### Grounds
>
> 1. The Phase-6 estimand is fixed-budget at T\* = 1000, and the T = 2000
>    subsample (descriptive, k = 4) shows θ\* completion 0.78/0.76 → 0.92/0.92
>    and the survival gap still widening. A reviewer's most likely objection
>    is that every Phase-6 conclusion describes policies mid-learning.
> 2. Runs are cheap (estimate ~$38 at $0.549/h; design §6). Calendar time,
>    not money, is the constraint, and §§3–8 of the paper do not depend on
>    the result.
> 3. Fresh seeds make it an independent test: seeds 1–72 would replay the
>    already-read Phase-6 trajectories through update 1000.
>
> ### Owner choices ruled
>
> O1 [ ], O2 [ ], O3 [ ], O4 [ ], O5 [ ] (design §11).
>
> ### What this entry does NOT do
>
> It changes no Phase-6 result, reading, branch label, qualifier, suffix or
> lock (design §9, R6). It changes no environment constant and no line of
> `che/env`, `che/train` or `che/eval`. It runs nothing: S1 (engineering and
> the synthetic-data test of the instrument) precedes any rental.

---

## Appendix B — derivations (computed 2026-12-16 from committed numbers)

**Inputs.**

- T = 1000 per-arm seed sd at θ\* (`phase6/unblind/report.md`): ISO
  completion 0.0654, survival 0.0126; JOINT 0.0627, 0.0133.
- ISO-4 sd, derived from its committed contrast SE
  (`post_gamma4_t2000.md`: sd(Γ₄) 0.01587 completion, 0.00294 survival at
  k = 72/20): s₄² = (sd(Γ₄)² − s_J²/72) × 20 → **completion 0.0628,
  survival 0.0111**.
- T = 2000 per-arm sd (`post_gamma4_t2000.json`, k = 4, 3 dof, so roughly
  ±50 %): ISO completion 0.0262, survival 0.0107; JOINT 0.0266, 0.0124.
  ISO-4 taken equal to ISO (no T = 2000 ISO-4 run exists): an assumption.
- z_α: m = 4 → 2.4909; m = 2 → 2.2365. z_0.8 = 0.8416.

**Priors at k = 40** (sd(Γ) = √((s_a² + s_b²)/40); MDE80 = (z_α + z_0.8)·sd;
two-sided power at the target):

| basis | contrast | metric | sd(Γ) | m = 4: CI ± / MDE80 / power | m = 2: CI ± / MDE80 / power |
|---|---|---|---|---|---|
| T = 1000 | Γ₄ | survival | 0.00274 | 0.0068 / 0.0091 / 84.4 % | 0.0061 / 0.0084 / 89.7 % |
| T = 1000 | Γ | survival | 0.00290 | 0.0072 / 0.0097 / 79.5 % | 0.0065 / 0.0089 / 85.9 % |
| T = 1000 | Γ₄ | completion | 0.01403 | 0.0350 / 0.0468 / 36.2 % | 0.0314 / 0.0432 / 46.1 % |
| T = 1000 | Γ | completion | 0.01433 | 0.0357 / 0.0477 / 34.6 % | 0.0320 / 0.0441 / 44.3 % |
| T = 2000 | Γ₄, Γ | survival | 0.00259 | 0.0064 / 0.0086 / 88.8 % | 0.0058 / 0.0080 / 92.9 % |
| T = 2000 | Γ₄, Γ | completion | 0.00590 | 0.0147 / 0.0197 / 99.5 % | 0.0132 / 0.0182 / 99.8 % |

Targets: survival 0.0096, completion 0.03. These are **priors**. Grid seed
dispersion, not floors, is the test variance, and T = 3000's is unmeasured.

**Cost.** 5090, measured: train 519.35 s and eval 9.40 s per T = 1000 run
(528.8 s; × $0.549/h = $0.0806). T = 3000: 3 × 519.35 + 9.40 + ~45 (archive,
unmeasured) ≈ 1612 s, rounded up to 1620 s → $0.247. Grid 120 × 1620 s =
54.0 h; floors 24 × 1620 s = 10.8 h; checkpoint evals 1440 × 9.40 s = 3.76 h;
total 68.6 h → **$37.64**.
