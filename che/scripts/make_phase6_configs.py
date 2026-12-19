"""M6.1 — emit the Phase-6 protocol configs from the registered design.

The mixture weights are design parameters with real arithmetic behind them
(c − p, 1 − 2c + p), and hand-typing 10 files of that is how a sweep ends up
silently unbalanced. So the arithmetic lives here, the emitted YAML is
committed and reviewable, and `test_phase6_configs.py` re-derives it and
compares — the files are explicit AND machine-checked.

Design registered in `phase6_design_v2.md`; rulings in `docs/decision_log.md`
("PHASE-6 REMEDY RULINGS", "PHASE-6 RULINGS, FINAL FIVE", and the seed
amendment).

  training severities  {0.43, 0.70}, uniform      held out: 0.49 (= theta*)
  ISO                  {A-only, B-only, d-only} x {sev}, 6 components
  JOINT-classic        {all-on} x {sev}, 2 components
  sweep  c = 0.5       p in {0, .125, .25, .375, .5}, 8 components each
  ident  c = 0.4       p in {0, .2, .4},              8 components each

ZERO-WEIGHT COMPONENTS ARE KEPT, deliberately. At p = 0 the joint cell has
weight 0 and at c = 0.5, p = 0 so does the pillar cell. Dropping them would
renumber the components between sweep points, and the per-component logging
channels (`mixture_w0..w7`) are indexed — `mixture_w2` must mean the same
component at every p or the realized-weight audit is unreadable.

Usage:
    uv run python -m che.scripts.make_phase6_configs            # write
    uv run python -m che.scripts.make_phase6_configs --locks    # registry block
"""

from __future__ import annotations

import argparse
from pathlib import Path

from che.scripts.p7_constants import (
    K_P7,
    P7_CKPT_INTERVAL,
    P7_RETENTION_FROM,
    P7_SEED_FIRST,
    P7_SEED_LAST,
    T_P7,
)

# Locked constants (docs/locks.yaml). Restated here ONLY as the generator's
# input; test_locks.py is what enforces agreement.
BETA_LOW, BETA_HIGH = 0.43, 0.70
KAPPA_A, KAPPA_B, DELTA_ON = 0.06, 1.0, 1.0
TRAIN_SEVERITIES = (("low", BETA_LOW), ("high", BETA_HIGH))

# (name, kappa_A, kappa_B, delta)
A_ONLY = ("a", KAPPA_A, 0.0, 0.0)
B_ONLY = ("b", 0.0, KAPPA_B, 0.0)
D_ONLY = ("d", 0.0, 0.0, DELTA_ON)
AB = ("ab", KAPPA_A, KAPPA_B, 0.0)
ALL_ON = ("joint", KAPPA_A, KAPPA_B, DELTA_ON)
PILLAR = ("pillar", 0.0, 0.0, 0.0)

OUT = Path("che/configs")


def _components(cells) -> list[dict]:
    """cells: [(elem_tuple, weight_within_severity)] -> flat component list."""
    out = []
    for sev_name, beta in TRAIN_SEVERITIES:
        for (elem, kA, kB, d), w in cells:
            out.append(
                {
                    "name": f"{elem}_{sev_name}",
                    "weight": round(w / len(TRAIN_SEVERITIES), 6),
                    "beta": beta,
                    "kappa_A": kA,
                    "kappa_B": kB,
                    "delta": d,
                }
            )
    return out


def iso() -> list[dict]:
    third = 1.0 / 3.0
    return _components([(A_ONLY, third), (B_ONLY, third), (D_ONLY, third)])


def joint() -> list[dict]:
    return _components([(ALL_ON, 1.0)])


def iso4() -> list[dict]:
    """ISO-4 (§7 proposal 1, ruled 2026-09-18): `p6_iso` with the two
    delta-only components removed and nothing else changed. Phase 5 certified
    delta inert, so 1/3 of ISO's episodes carry no behaviourally active
    element; this arm spends that third on A and B instead. SENSITIVITY ARM,
    out of the confirmatory family — Gamma_4 = JOINT − ISO-4 qualifies branch
    text and never relabels a branch."""
    return _components([(A_ONLY, 0.5), (B_ONLY, 0.5)])


def sweep(c: float, p: float) -> list[dict]:
    """Marginal-matched family: per-element marginal fixed at c, only
    co-occurrence varies. The no-element share is 1 - 2c + p and therefore
    moves 1:1 with p — structural, and reported, not hidden (v2 §2)."""
    a = b = c - p
    pillar = 1.0 - 2.0 * c + p
    assert min(a, b, p, pillar) >= -1e-12, (c, p, a, pillar)
    assert abs(a + b + p + pillar - 1.0) < 1e-9
    return _components([(A_ONLY, a), (B_ONLY, b), (AB, p), (PILLAR, pillar)])


# The two arms Gamma is defined on. Only these carry the Gamma(t) retention
# window (T* ruling, 2026-08-11); every secondary arm keeps the default 3.
CONFIRMATORY: frozenset[str] = frozenset({"p6_iso", "p6_joint"})

# T* and the checkpoint cadence, as the generator sees them. Kept beside the
# retention derivation so the two cannot drift apart silently.
T_STAR_UPDATES = 1000
CKPT_INTERVAL = 50


def gamma_t_retention(
    t_star: int = T_STAR_UPDATES, interval: int = CKPT_INTERVAL
) -> int:
    """Checkpoints that must be retained to cover the FINAL HALF of training.

    The registered Gamma(t) reading rule grades sign stability over the final
    half, so updates [T/2, T] must survive on disk. Orbax keeps the last
    `max_to_keep` saves at `interval` spacing, so that window needs
    T/(2*interval) + 1 of them -- 11 at T = 1000, interval 50.

    THIS IS A FUNCTION, NOT A CONSTANT, ON PURPOSE. Writing 11 would couple
    the registered window to T* by coincidence: if T* ever moved, 11 would
    silently stop meaning "the final half" and every test would stay green.
    That is the same provenance rot the T* ruling's item 7 was issued
    against, one layer down.
    """
    if t_star % (2 * interval):
        raise ValueError(
            f"T*={t_star} is not a whole number of half-intervals at "
            f"interval={interval}; the Gamma(t) window would be ragged."
        )
    return t_star // (2 * interval) + 1


# §7 proposal 2 (ruled 2026-09-18): a DESCRIPTIVE T = 2000 subsample, 4 seeds
# per confirmatory arm. The variants are byte-for-byte the confirmatory
# configs except that retention covers the final half of 2000 updates. T
# itself is a run parameter (UPDATES=2000, stamped by the grid script); the
# retention is the config's, per the locks standing rule.
T2000_UPDATES = 2000
T2000_VARIANTS: frozenset[str] = frozenset({"p6_iso_t2000", "p6_joint_t2000"})


# PHASE 7 REGISTRATION (2026-12-19): the budget follow-up, three arms at
# T = 3000 (phase7_design_v1.md). Each variant is its Phase-6 base with the
# mixture untouched; only the header comment and the retention differ. T is a
# run parameter, stamped by the Phase-7 job; the retention is the config's.
# Every number comes from che/scripts/p7_constants.py.
P7_BASES: dict[str, str] = {
    "p7_iso_t3000": "p6_iso",
    "p7_joint_t3000": "p6_joint",
    "p7_iso4_t3000": "p6_iso4",
}
T3000_VARIANTS: frozenset[str] = frozenset(P7_BASES)


def retention_covering(t_from: int, t_to: int, interval: int) -> int:
    """Checkpoints to retain so that every save in [t_from, t_to] is still on
    disk when a run of `t_to` updates ends.

    Orbax keeps the last `max_to_keep` saves at `interval` spacing, so the
    window needs (t_to - t_from) / interval + 1 of them: 41 for updates
    1000..3000 at interval 50 (design §1). A FUNCTION for the reason
    `gamma_t_retention` is one: the locked fact is the relationship, and a
    hand-written 41 would stop meaning "back to update 1000" the day T moved.
    """
    if interval <= 0 or t_from > t_to:
        raise ValueError(f"empty window: [{t_from}, {t_to}] at interval {interval}")
    if t_from % interval or t_to % interval:
        raise ValueError(
            f"[{t_from}, {t_to}] does not start and end on a save at "
            f"interval={interval}; the window would be ragged."
        )
    return (t_to - t_from) // interval + 1


def retention_for(name: str) -> int | None:
    """Which retention window a config carries, if any. None = default 3."""
    if name in T3000_VARIANTS:
        return retention_covering(P7_RETENTION_FROM, T_P7, P7_CKPT_INTERVAL)
    if name in T2000_VARIANTS:
        return gamma_t_retention(T2000_UPDATES)
    if name in CONFIRMATORY:
        return gamma_t_retention()
    return None


PLAN: tuple[tuple[str, list[dict], str], ...] = (
    ("p6_iso", iso(), "ISO (D2): every element seen ONLY in isolation."),
    ("p6_joint", joint(), "JOINT-classic: all elements co-active."),
    (
        "p6_iso4",
        iso4(),
        "ISO-4 (S7 proposal 1, 2026-09-18): ISO minus the two inert delta-only "
        "components. SENSITIVITY ARM, out of the confirmatory family, k = 20.",
    ),
    (
        "p6_iso_t2000",
        iso(),
        "ISO at T = 2000 (S7 proposal 2, 2026-09-18): p6_iso with retention "
        "covering the final half of 2000 updates. DESCRIPTIVE ONLY, 4 seeds.",
    ),
    (
        "p6_joint_t2000",
        joint(),
        "JOINT-classic at T = 2000 (S7 proposal 2, 2026-09-18): p6_joint with "
        "retention covering the final half of 2000 updates. DESCRIPTIVE ONLY, "
        "4 seeds.",
    ),
    *(
        (
            f"p6_sweep_c50_p{int(p * 1000):03d}",
            sweep(0.5, p),
            f"Dose sweep c=0.5, p={p}. No-element share {1 - 2 * 0.5 + p:.3f}.",
        )
        for p in (0.0, 0.125, 0.25, 0.375, 0.5)
    ),
    *(
        (
            f"p6_ident_c40_p{int(p * 1000):03d}",
            sweep(0.4, p),
            f"Identification arm c=0.4, p={p}. "
            f"No-element share {1 - 2 * 0.4 + p:.3f}.",
        )
        for p in (0.0, 0.2, 0.4)
    ),
    # Phase 7, appended so that no earlier entry changes position.
    *(
        (
            name,
            comps,
            f"{label} at T = {T_P7} (PHASE 7 REGISTRATION, 2026-12-19): {base} "
            f"with retention covering updates {P7_RETENTION_FROM}..{T_P7}. "
            f"Phase-7 arm, k = {K_P7}, seeds {P7_SEED_FIRST}..{P7_SEED_LAST}.",
        )
        for name, base, comps, label in (
            ("p7_iso_t3000", P7_BASES["p7_iso_t3000"], iso(), "ISO"),
            ("p7_joint_t3000", P7_BASES["p7_joint_t3000"], joint(), "JOINT-classic"),
            ("p7_iso4_t3000", P7_BASES["p7_iso4_t3000"], iso4(), "ISO-4"),
        )
    ),
)


def render(name: str, comps: list[dict], purpose: str) -> str:
    marg_a = sum(c["weight"] for c in comps if c["kappa_A"] > 0)
    marg_b = sum(c["weight"] for c in comps if c["kappa_B"] > 0)
    co = sum(c["weight"] for c in comps if c["kappa_A"] > 0 and c["kappa_B"] > 0)
    none = sum(
        c["weight"]
        for c in comps
        if c["kappa_A"] == 0 and c["kappa_B"] == 0 and c["delta"] == 0
    )
    # §7 proposal 0 (2026-09-18): delta is certified inert (Phase 5), so a
    # delta-only component carries no BEHAVIOURALLY active element. The
    # nominal share above stays as registered; the behavioural one is stated
    # beside it wherever the two differ (ISO only), so every other generated
    # file is byte-identical.
    inert = sum(
        c["weight"] for c in comps if c["kappa_A"] == 0 and c["kappa_B"] == 0
    )
    behavioural = []
    if abs(inert - none) > 1e-9:
        behavioural = [
            f"# Behaviourally no-element {inert:.4f}: delta is certified inert",
            "# (Phase 5), so the delta-only components carry no active element.",
            "# The nominal share above is true nominally, false behaviourally",
            "# (decision log, §7 PROPOSALS RULING, proposal 0, 2026-09-18); the",
            "# bias inflates Gamma, and ISO-4 is the arm that removes it.",
        ]
    design = "phase7_design_v1.md" if name in T3000_VARIANTS else "phase6_design_v2.md"
    lines = [
        f"# {name}.yaml — GENERATED by che/scripts/make_phase6_configs.py.",
        "# Do not hand-edit: test_phase6_configs.py re-derives every weight",
        f"# and fails on drift. Registered design: {design}.",
        "#",
        f"# {purpose}",
        "#",
        f"# Realized marginals: A {marg_a:.4f}  B {marg_b:.4f}  "
        f"co-occurrence {co:.4f}  no-element {none:.4f}",
        *behavioural,
        "# Training severities {0.43, 0.70}, uniform. beta = 0.49 is HELD OUT",
        "# (theta*) and must never appear here — enforced by test_locks.",
        "env:",
        "  grid_size: 64",
        "  n_agents: 12",
        "  horizon: 256",
        "  obs_window: 9",
        "  obs_version: 3",
        "  n_food: 32",
        "",
        "# Base theta: the locked constants. Every component states all four",
        "# traced fields explicitly, so nothing here is inherited by accident.",
        "theta:",
        f"  beta: {BETA_LOW}",
        f"  kappa_A: {KAPPA_A}",
        "  lambda_0: 5.0e-5",
        "  lambda_load: 4.0e-4",
        "  f_weak: 0.15",
        f"  kappa_B: {KAPPA_B}",
        "  delta: 0.0",
        "  r_comm: 16.0",
        "  death_penalty: 0.5",
        "  iota: 0.0",
        "  sigma_s: 1.0",
        "  eta: 0.5",
        "",
        "mixture:",
        "  components:",
    ]
    for c in comps:
        lines.append(
            f"    - {{name: {c['name']}, weight: {c['weight']}, "
            f"beta: {c['beta']}, kappa_A: {c['kappa_A']}, "
            f"kappa_B: {c['kappa_B']}, delta: {c['delta']}}}"
        )
    lines += [
        "",
        "train:",
        "  n_envs: 256",
        "  rollout_len: 128",
        "  n_minibatches: 4",
        "  n_epochs: 4",
        "  ckpt_interval: 50",
    ]
    # Gamma(t) robustness evidence (T* ruling, 2026-08-11). CONFIRMATORY arms
    # only: Gamma is the ISO-vs-JOINT contrast, so no secondary arm needs the
    # window and none gets the storage. Retention must cover the final HALF of
    # training -- see GAMMA_T_RETENTION for the relationship this number is a
    # solution of, and test_locks.py for its assertion.
    keep = retention_for(name)
    if keep is not None:
        window = (
            f"Phase-7 window: updates {P7_RETENTION_FROM}..{T_P7}"
            if name in T3000_VARIANTS
            else "Gamma(t) window: final half of training"
        )
        lines += [f"  ckpt_max_to_keep: {keep}  # {window}"]
    lines += [""]
    return "\n".join(lines)


def locks_block() -> str:
    out = ["  # -- Phase-6 protocol configs (M6.1, GENERATED). Base theta carries",
           "  # the locked constants; the mixture components carry the treatment.",
           "  # test_phase6_configs.py checks every component against the locks and",
           "  # asserts none carries the held-out beta."]
    for name, _, purpose in PLAN:
        out += [
            f"  che/configs/{name}.yaml:",
            "    role: protocol",
            "    theta:",
            "      kappa_A: kappa_A",
            "      lambda_0: lambda_0",
            "      lambda_load: lambda_load",
            "      f_weak: f_weak",
            "      kappa_B: kappa_B",
            "      delta: delta_element_off",
            "      r_comm: r_comm",
            "      death_penalty: death_penalty",
            "    env:",
            "      obs_version: obs_version",
            "    explicit: [beta, kappa_A, kappa_B, delta, r_comm, death_penalty]",
            f"    note: {purpose!r}",  # quoted: notes contain ': '
        ]
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--locks", action="store_true", help="print registry block")
    args = ap.parse_args()
    if args.locks:
        print(locks_block())
        return
    for name, comps, purpose in PLAN:
        (OUT / f"{name}.yaml").write_text(render(name, comps, purpose))
        print(f"wrote {name}.yaml  ({len(comps)} components)")


if __name__ == "__main__":
    main()
