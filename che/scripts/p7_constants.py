"""Phase-7 constants (PHASE 7 REGISTRATION, owner, 2026-12-19).

Every Phase-7 job script, report and instrument reads its constants from this
module and from nowhere else. Each name in `REGISTERED` is mirrored in
`docs/locks.yaml` (`analysis:`, `module: che.scripts.p7_constants`), and
`che/tests/test_locks.py` imports this module and asserts the two agree.

The design is `phase7_design_v1.md` (REGISTERED); section numbers below are
its. Nothing here changes a Phase-6 constant: `T_STAR`, `SIDAK_M` and
`K_CONFIRMATORY_REALIZED` stay where they are (design §9).

Pure Python, no JAX, so a job script can read it before any GPU work starts.
"""

from __future__ import annotations

from statistics import NormalDist

_N = NormalDist()

# --------------------------------------------------------------------------
# REGISTERED CONSTANTS. Change one here or in docs/locks.yaml alone and
# test_locks.py goes red.

# Budget, seeds, family (design §1, §2).
T_P7 = 3000  # updates per run: the second fixed budget, never "convergence"
K_P7 = 40  # seeds per arm
P7_SEED_FIRST = 101  # fresh integers: no earlier run used 101..140
P7_SEED_LAST = 140
SIDAK_M_P7 = 4  # O1: {Gamma4, Gamma} x {completion, survival}
P7_ALPHA_FAMILY = 0.05
P7_MDE_POWER = 0.80  # exclusion bound X = (z_alpha + z_0.8) * sd

# Checkpoint retention (design §1). THE LOCKED FACT IS THE RELATIONSHIP:
# retention >= (T - window start) / interval + 1. The number is its solution.
P7_CKPT_INTERVAL = 50
P7_RETENTION_FROM = 1000  # earliest update that must survive on disk (D1)
P7_RETENTION = (T_P7 - P7_RETENTION_FROM) // P7_CKPT_INTERVAL + 1

# Budget-robustness window (design §3 R5): the final half, at the Phase-6
# point count. The steps are derived below, never listed by hand.
P7_GAMMA_T_POINTS = 11
P7_D1_STEP = 1000  # design §4 D1: replication of Phase 6 at t = 1000
P7_D2_STEP = 2000  # design §4 D2
P7_GAMMA_T_STEPS = tuple(
    range(T_P7 // 2, T_P7 + 1, (T_P7 // 2) // (P7_GAMMA_T_POINTS - 1))
)
# Evaluated from retained checkpoints by each grid run (design §6). t = T_P7
# is the run's own final eval and is not in this list.
P7_CKPT_EVAL_STEPS = tuple(sorted({P7_D1_STEP, P7_D2_STEP, *P7_GAMMA_T_STEPS} - {T_P7}))

# Evaluation (design §1, §4 D7).
P7_EVAL_SEED = 0  # the Phase-6 draw: one eval instrument across both phases
P7_EVAL_SEED_2 = 1  # O4: the second draw at T_P7, descriptive (D7)
P7_N_EVAL = 512

# Floors, power and the one STOP rule (design §5).
P7_FLOOR_SEED = 0
P7_FLOOR_REPS = 8
P7_TARGET_SURVIVAL = 0.0096  # the Phase-6 Gamma_survival estimate (RES-2)
P7_TARGET_COMPLETION = 0.03  # m62_report.TARGET_EFFECT
P7_POWER_STOP = 0.80  # F3: Gamma4 survival upper-bound power below this -> STOP

# Spend ceiling (O2), in US dollars.
P7_AUTHORIZATION_USD = 55.0

REGISTERED = (
    "T_P7",
    "K_P7",
    "P7_SEED_FIRST",
    "P7_SEED_LAST",
    "SIDAK_M_P7",
    "P7_ALPHA_FAMILY",
    "P7_MDE_POWER",
    "P7_CKPT_INTERVAL",
    "P7_RETENTION_FROM",
    "P7_RETENTION",
    "P7_GAMMA_T_POINTS",
    "P7_CKPT_EVAL_STEPS",
    "P7_EVAL_SEED",
    "P7_EVAL_SEED_2",
    "P7_N_EVAL",
    "P7_FLOOR_SEED",
    "P7_FLOOR_REPS",
    "P7_TARGET_SURVIVAL",
    "P7_TARGET_COMPLETION",
    "P7_POWER_STOP",
    "P7_AUTHORIZATION_USD",
)
# --------------------------------------------------------------------------

# Design facts that are not numbers, and values derived from the above.
P7_ARMS = ("iso", "joint", "iso4")  # run order within a seed (design §6)
P7_SEEDS = tuple(range(P7_SEED_FIRST, P7_SEED_LAST + 1))
P7_EVAL_CONFIG = "che/configs/theta_star_holdout.yaml"
P7_METRICS = ("completion", "survival_rate")  # the co-primaries, in order
# (name, treatment arm, control arm): the estimate is treatment - control.
P7_CONTRASTS = (("gamma4", "joint", "iso4"), ("gamma", "joint", "iso"))
P7_FAMILY = tuple((c[0], m) for c in P7_CONTRASTS for m in P7_METRICS)


def sidak_z(m: int = SIDAK_M_P7, alpha_family: float = P7_ALPHA_FAMILY) -> float:
    """Two-sided critical value at the Šidák-corrected per-comparison alpha
    (design §2): 2.4909 at m = 4."""
    alpha = 1.0 - (1.0 - alpha_family) ** (1.0 / m)
    return _N.inv_cdf(1.0 - alpha / 2.0)


Z_ALPHA_P7 = sidak_z()
Z_POWER_P7 = _N.inv_cdf(P7_MDE_POWER)
