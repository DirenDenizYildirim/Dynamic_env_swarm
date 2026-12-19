"""M6.1 — the Phase-6 protocol configs, checked against the registered design.

`che/scripts/make_phase6_configs.py` emits ten configs whose mixture weights
carry real arithmetic (c − p, 1 − 2c + p). The files are committed so they are
explicit and reviewable; these tests re-derive them so they are also correct.

The load-bearing one is `test_no_training_config_carries_the_held_out_beta`.
theta* sits at beta = 0.49 (`beta_holdout`), and Γ is meaningful only if neither
protocol trains there. That was a comment in `locks.yaml`; a comment is
inherited by memory, and this project's whole locks apparatus exists because
memory is not a mechanism.
"""

from __future__ import annotations

from pathlib import Path

import jax
import jax.numpy as jnp
import pytest
import yaml

from che.env.config import MAX_MIXTURE_COMPONENTS, load_config
from che.env.env import reset
from che.scripts import make_phase6_configs, p7_constants
from che.scripts.make_phase6_configs import (
    P7_BASES,
    PLAN,
    T2000_UPDATES,
    T2000_VARIANTS,
    T3000_VARIANTS,
    gamma_t_retention,
    render,
    retention_covering,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
HELD_OUT_BETA = 0.49
TRAIN_BETAS = (0.43, 0.70)
NAMES = [name for name, _, _ in PLAN]


def _cfg(name: str):
    return load_config(REPO_ROOT / "che" / "configs" / f"{name}.yaml").env


# ------------------------------------------------- the committed files agree


@pytest.mark.parametrize("name,comps,purpose", PLAN, ids=NAMES)
def test_committed_config_matches_the_generator(name, comps, purpose):
    """No drift between the arithmetic and the artifact. Hand-editing a
    generated config is how a sweep ends up silently unbalanced."""
    on_disk = (REPO_ROOT / "che" / "configs" / f"{name}.yaml").read_text()
    assert on_disk == render(name, comps, purpose), (
        f"{name}.yaml differs from the generator. Re-run "
        "`uv run python -m che.scripts.make_phase6_configs` and commit, or fix "
        "the generator — do not hand-edit the config."
    )


# ------------------------------------------------------------- the trap test


@pytest.mark.parametrize("name", NAMES)
def test_no_training_config_carries_the_held_out_beta(name):
    """θ\\*'s severity must appear in NO training config, base or component.

    Training on β = 0.49 would put θ\\*'s severity into the training
    distribution and destroy the held-out property Γ depends on — a silent
    result-invalidating error, since nothing else would fail.
    """
    cfg = _cfg(name)
    assert cfg.theta.beta != pytest.approx(HELD_OUT_BETA), (
        f"{name}: base beta is the HELD-OUT severity"
    )
    for c in cfg.mixture.components:
        assert c.beta is None or c.beta != pytest.approx(HELD_OUT_BETA), (
            f"{name}: component {c.name!r} trains at the held-out severity "
            f"{HELD_OUT_BETA}. Gamma(theta*) is only meaningful if neither "
            "protocol trained there."
        )


@pytest.mark.parametrize("name", NAMES)
def test_components_use_only_locked_values(name):
    """Every component is built from locked constants — elements are either
    off or at their locked strength, and severities are training severities."""
    for c in _cfg(name).mixture.components:
        assert c.beta in [pytest.approx(b) for b in TRAIN_BETAS], (
            f"{name}/{c.name}: beta {c.beta} is not a training severity"
        )
        assert c.kappa_A in (pytest.approx(0.0), pytest.approx(0.06))
        assert c.kappa_B in (pytest.approx(0.0), pytest.approx(1.0))
        assert c.delta in (pytest.approx(0.0), pytest.approx(1.0))


@pytest.mark.parametrize("name", NAMES)
def test_weights_are_a_normalized_distribution(name):
    comps = _cfg(name).mixture.components
    assert 0 < len(comps) <= MAX_MIXTURE_COMPONENTS
    total = sum(c.weight for c in comps)
    # Weights are written to 6 dp for readability and NORMALIZED at sample
    # time (`env._mixture_table`), so they need not sum to 1 exactly — ISO's
    # 1/6 cells sum to 1.000002. The tolerance is the rounding, not slack:
    # a real imbalance shows up in the realized-draw test below, which
    # compares against binomial noise.
    assert total == pytest.approx(1.0, abs=1e-5), f"{name}: weights sum {total}"
    assert all(c.weight >= 0.0 for c in comps)


# --------------------------------------------- the design's own arithmetic


def _marginals(name: str) -> dict:
    comps = _cfg(name).mixture.components
    tot = sum(c.weight for c in comps)
    f = lambda pred: sum(c.weight for c in comps if pred(c)) / tot  # noqa: E731
    return {
        "A": f(lambda c: c.kappa_A > 0),
        "B": f(lambda c: c.kappa_B > 0),
        "co": f(lambda c: c.kappa_A > 0 and c.kappa_B > 0),
        "none": f(lambda c: c.kappa_A == 0 and c.kappa_B == 0 and c.delta == 0),
    }


@pytest.mark.parametrize(
    "name,c,p",
    [(f"p6_sweep_c50_p{int(p * 1000):03d}", 0.5, p)
     for p in (0.0, 0.125, 0.25, 0.375, 0.5)]
    + [(f"p6_ident_c40_p{int(p * 1000):03d}", 0.4, p)
       for p in (0.0, 0.2, 0.4)],
)
def test_sweep_realizes_its_design(name, c, p):
    """Marginal fixed at c, co-occurrence = p, and the no-element share at
    1 − 2c + p — the confound v2 §2 reports rather than hides."""
    m = _marginals(name)
    assert m["A"] == pytest.approx(c), f"{name}: A marginal {m['A']} != {c}"
    assert m["B"] == pytest.approx(c)
    assert m["co"] == pytest.approx(p), f"{name}: co-occurrence {m['co']} != {p}"
    assert m["none"] == pytest.approx(1 - 2 * c + p)


def test_endpoints_are_the_registered_contrast():
    """ISO sees every element only in isolation; JOINT sees them co-active.
    The pair is deliberately unmatched in marginal — that is how the founding
    registration defines it (v2 §1)."""
    iso = _marginals("p6_iso")
    assert iso["co"] == pytest.approx(0.0), "ISO must never co-activate"
    assert iso["A"] == pytest.approx(1 / 3) and iso["B"] == pytest.approx(1 / 3)
    joint = _marginals("p6_joint")
    assert joint["A"] == pytest.approx(1.0) and joint["B"] == pytest.approx(1.0)
    assert joint["co"] == pytest.approx(1.0)
    # And the delta element: ISO must carry it in isolation, JOINT co-active.
    assert any(c.delta > 0 and c.kappa_A == 0 and c.kappa_B == 0
               for c in _cfg("p6_iso").mixture.components)
    assert all(c.delta > 0 for c in _cfg("p6_joint").mixture.components)


@pytest.mark.parametrize("name", NAMES)
def test_header_states_the_behavioural_no_element_share(name):
    """§7 proposal 0 (2026-09-18): delta is certified inert, so ISO's
    delta-only third is behaviourally empty and its nominal `no-element
    0.0000` is false behaviourally. The header must say so wherever the two
    shares differ — and ONLY there, so no other generated file changes."""
    comps = _cfg(name).mixture.components
    tot = sum(c.weight for c in comps)
    inert = sum(c.weight for c in comps if c.kappa_A == 0 and c.kappa_B == 0) / tot
    header = (REPO_ROOT / "che" / "configs" / f"{name}.yaml").read_text()
    stated = "# Behaviourally no-element" in header
    assert stated == (inert != pytest.approx(_marginals(name)["none"])), name
    if stated:
        assert f"# Behaviourally no-element {inert:.4f}" in header


# ------------------------------------------------ realized draw, end to end


@pytest.mark.parametrize("name", ["p6_iso", "p6_sweep_c50_p250"])
def test_realized_draw_matches_declared_weights(name):
    """The declared distribution must actually be what reset() samples —
    the audit acceptance 2d asked for, now at 6 and 8 components."""
    cfg = _cfg(name)
    comps = cfg.mixture.components
    n = 4000
    keys = jax.random.split(jax.random.PRNGKey(3), n)
    drawn = jax.vmap(lambda k: reset(k, cfg)[1].mixture_component)(keys)
    for i, c in enumerate(comps):
        realized = float((drawn == i).mean())
        # ~3.5 sd of a Binomial(n, w) proportion, floored for tiny weights.
        tol = max(3.5 * (c.weight * (1 - c.weight) / n) ** 0.5, 0.004)
        assert abs(realized - c.weight) < tol, (
            f"{name}/{c.name}: realized {realized:.4f} vs declared {c.weight}"
        )


def test_zero_weight_components_are_kept_and_never_drawn():
    """Kept so component INDICES are stable across sweep points — mixture_w2
    must mean the same component at every p, or the per-component audit is
    unreadable. Kept, but never sampled."""
    cfg = _cfg("p6_sweep_c50_p000")
    zeros = [i for i, c in enumerate(cfg.mixture.components) if c.weight == 0.0]
    assert zeros, "expected zero-weight cells at p = 0"
    keys = jax.random.split(jax.random.PRNGKey(5), 1000)
    drawn = jax.vmap(lambda k: reset(k, cfg)[1].mixture_component)(keys)
    for i in zeros:
        assert not bool(jnp.any(drawn == i)), f"component {i} has weight 0"


# ------------------------------------------------- the S7 blocks (2026-09-18)


def test_iso4_is_iso_minus_the_inert_third_and_nothing_else():
    """S7 proposal 1: the two delta-only components removed, weights 0.25,
    every surviving component identical to its ISO counterpart."""
    iso = {c.name: c for c in _cfg("p6_iso").mixture.components}
    iso4 = {c.name: c for c in _cfg("p6_iso4").mixture.components}
    assert set(iso4) == {"a_low", "b_low", "a_high", "b_high"}
    for name, c in iso4.items():
        assert c.weight == pytest.approx(0.25)
        ref = iso[name]
        assert (c.beta, c.kappa_A, c.kappa_B, c.delta) == (
            ref.beta, ref.kappa_A, ref.kappa_B, ref.delta)
    assert not any(c.delta > 0 for c in iso4.values()), "ISO-4 carries no delta element"
    m = _marginals("p6_iso4")
    assert m["A"] == pytest.approx(0.5) and m["B"] == pytest.approx(0.5)
    assert m["co"] == pytest.approx(0.0) and m["none"] == pytest.approx(0.0)


def test_iso4_shares_iso_base_theta_env_and_train_blocks():
    a = yaml.safe_load((REPO_ROOT / "che/configs/p6_iso.yaml").read_text())
    b = yaml.safe_load((REPO_ROOT / "che/configs/p6_iso4.yaml").read_text())
    assert a["theta"] == b["theta"] and a["env"] == b["env"]
    # ISO-4 is NOT a confirmatory arm: no Gamma(t) window, default retention.
    a_train = dict(a["train"])
    a_train.pop("ckpt_max_to_keep")
    assert b["train"] == a_train


@pytest.mark.parametrize("variant,base", [("p6_iso_t2000", "p6_iso"),
                                          ("p6_joint_t2000", "p6_joint")])
def test_t2000_variant_differs_from_its_base_only_in_retention(variant, base):
    """S7 proposal 2: same procedure, longer window. Updates 1..1000 of the
    T = 2000 run are the T = 1000 run (no LR schedule), so the only thing
    the config may change is how much of the longer run survives on disk."""
    assert variant in T2000_VARIANTS
    a = yaml.safe_load((REPO_ROOT / f"che/configs/{base}.yaml").read_text())
    b = yaml.safe_load((REPO_ROOT / f"che/configs/{variant}.yaml").read_text())
    assert a["theta"] == b["theta"] and a["env"] == b["env"]
    assert a["mixture"] == b["mixture"]
    keep = b["train"].pop("ckpt_max_to_keep")
    a["train"].pop("ckpt_max_to_keep")
    assert a["train"] == b["train"]
    assert keep == gamma_t_retention(T2000_UPDATES) == 21


# ------------------------------------------ Phase 7, T = 3000 (2026-12-19)
#
# PHASE 7 REGISTRATION: "nothing changes but the budget and checkpoint
# retention". The three p7_* configs are their Phase-6 bases with the mixture
# untouched. Every number below is read from che/scripts/p7_constants.py.

P7_PAIRS = sorted(P7_BASES.items())


def _text(name: str) -> str:
    return (REPO_ROOT / "che" / "configs" / f"{name}.yaml").read_text()


def _body_without_retention(name: str) -> list[str]:
    """The file from `env:` on (everything below the header comment), minus
    the retention line."""
    lines = _text(name).splitlines()
    body = lines[lines.index("env:"):]
    return [ln for ln in body if not ln.startswith("  ckpt_max_to_keep:")]


def test_p7_variants_are_the_three_registered_arms():
    assert T3000_VARIANTS == set(P7_BASES) <= set(NAMES)
    assert set(p7_constants.P7_CONFIGS) == set(p7_constants.P7_ARMS)
    assert set(p7_constants.P7_CONFIGS.values()) == {
        f"che/configs/{name}.yaml" for name in T3000_VARIANTS
    }
    for arm, path in p7_constants.P7_CONFIGS.items():
        base = P7_BASES[Path(path).stem]
        assert base == f"p6_{arm}", f"{arm} is not built on its Phase-6 arm"


@pytest.mark.parametrize("variant,base", P7_PAIRS)
def test_p7_variant_differs_from_its_base_only_in_header_and_retention(variant, base):
    """Byte-identical below the header once the retention line is set aside,
    so the mixture, base theta, env and every other train key are the
    Phase-6 arm's, character for character."""
    assert _body_without_retention(variant) == _body_without_retention(base)
    a = yaml.safe_load(_text(base))
    b = yaml.safe_load(_text(variant))
    assert a["mixture"] == b["mixture"]
    assert a["theta"] == b["theta"] and a["env"] == b["env"]
    b["train"].pop("ckpt_max_to_keep")
    a["train"].pop("ckpt_max_to_keep", None)
    assert a["train"] == b["train"]


@pytest.mark.parametrize(
    "variant,expected",
    [
        ("p7_iso_t3000", {n: 1 / 6 for n in (
            "a_low", "b_low", "d_low", "a_high", "b_high", "d_high")}),
        ("p7_joint_t3000", {"joint_low": 1 / 2, "joint_high": 1 / 2}),
        ("p7_iso4_t3000", {n: 1 / 4 for n in ("a_low", "b_low", "a_high", "b_high")}),
    ],
)
def test_p7_weights_rederived(variant, expected):
    """Design §1: ISO 1/6 each, JOINT 1/2 each, ISO-4 1/4 each, re-derived
    here and not read from the generator. Weights are written to 6 dp."""
    comps = {c.name: c.weight for c in _cfg(variant).mixture.components}
    assert set(comps) == set(expected)
    for name, w in expected.items():
        assert comps[name] == pytest.approx(w, abs=1e-6), f"{variant}/{name}"


@pytest.mark.parametrize("variant", sorted(T3000_VARIANTS))
def test_p7_retention_is_the_helpers_value_and_covers_the_window(variant):
    """The relationship, against the live constants and the config's own
    cadence: every save from P7_RETENTION_FROM to T_P7 is still on disk at
    the end of the run, so every registered checkpoint eval can be made."""
    p7 = p7_constants
    raw = yaml.safe_load(_text(variant))
    assert "ckpt_max_to_keep" in raw["train"], "the window must be in the config"
    cfg = load_config(REPO_ROOT / "che" / "configs" / f"{variant}.yaml")
    keep, interval = cfg.train.ckpt_max_to_keep, cfg.train.ckpt_interval
    assert interval == p7.P7_CKPT_INTERVAL
    assert keep == retention_covering(p7.P7_RETENTION_FROM, p7.T_P7, interval)
    assert keep == p7.P7_RETENTION
    retained = {p7.T_P7 - i * interval for i in range(keep)}
    assert retained == set(range(p7.P7_RETENTION_FROM, p7.T_P7 + 1, interval))
    assert set(p7.P7_CKPT_EVAL_STEPS) <= retained
    assert set(p7.P7_GAMMA_T_STEPS) <= retained


def test_retention_covering_tracks_its_arguments():
    """A derivation, not a literal: it moves with the window and the cadence,
    and a window that does not start and end on a save is refused."""
    assert retention_covering(1000, 3000, 50) == 41
    assert retention_covering(1500, 3000, 50) == 31
    assert retention_covering(1000, 3000, 100) == 21
    assert retention_covering(3000, 3000, 50) == 1
    # The Phase-6 window is the same relationship from T/2.
    assert retention_covering(500, 1000, 50) == gamma_t_retention(1000, 50)
    for bad in ((1010, 3000, 50), (1000, 3010, 50), (3000, 1000, 50), (0, 100, 0)):
        with pytest.raises(ValueError):
            retention_covering(*bad)


def test_regenerating_writes_exactly_the_committed_files(tmp_path, monkeypatch):
    """Running the generator must reproduce every committed generated config
    byte for byte: adding the Phase-7 set changed no existing file."""
    monkeypatch.setattr(make_phase6_configs, "OUT", tmp_path)
    monkeypatch.setattr("sys.argv", ["make_phase6_configs"])
    make_phase6_configs.main()
    written = sorted(p.name for p in tmp_path.iterdir())
    assert written == sorted(f"{name}.yaml" for name in NAMES)
    for fname in written:
        committed = (REPO_ROOT / "che" / "configs" / fname).read_bytes()
        assert (tmp_path / fname).read_bytes() == committed, fname


def test_p7_configs_carry_no_held_out_beta():
    """The trap test above is parametrized over PLAN; this states plainly
    that the Phase-7 files are inside it."""
    for variant in T3000_VARIANTS:
        assert variant in NAMES
        cfg = _cfg(variant)
        betas = [cfg.theta.beta] + [c.beta for c in cfg.mixture.components]
        for beta in betas:
            assert beta != pytest.approx(HELD_OUT_BETA), variant
            assert any(beta == pytest.approx(b) for b in TRAIN_BETAS), variant
