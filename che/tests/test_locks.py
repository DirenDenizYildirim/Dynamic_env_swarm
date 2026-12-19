"""Locks are enforced by test, not by memory (repo-explorer ruling 1c,
human-issued 2026-07-31; transcribed in docs/decision_log.md).

`docs/locks.yaml` is the single machine-readable source for every locked
constant. These tests assert that the configs and the `che/env/config.py`
dataclass defaults agree with it, and — the part that catches the defect
that motivated the ruling — that locked values are written EXPLICITLY in
the configs that must carry them rather than inherited from a default or
supplied by argv.

Origin: R_comm was locked at 16 in comms_lock.md on 2026-07-30 and stayed
unreachable from any config for a day. ThetaConfig.r_comm defaulted to 8.0,
no YAML set it, and the locked geometry existed only as `--r-comm 16`
inside two shell scripts. Nothing failed, because nothing checked.

Pure YAML + dataclass work: no JAX compute, no PRNG, runs in
JAX_DISABLE_JIT=1 in well under a second.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import pytest
import yaml

from che.env.config import EnvConfig, ThetaConfig, load_config

REPO_ROOT = Path(__file__).resolve().parents[2]
LOCKS_PATH = REPO_ROOT / "docs" / "locks.yaml"


def _locks() -> dict:
    with open(LOCKS_PATH) as f:
        return yaml.safe_load(f)


LOCKS = _locks()
CONSTANTS = LOCKS["constants"]
CONFIGS = LOCKS["configs"]
ANALYSIS = LOCKS["analysis"]["constants"]
ANALYSIS_MODULE = LOCKS["analysis"]["module"]

# Roles whose beta must be a calibrated severity — archival configs still
# carry the pre-Phase-2 placeholder and are exempt by design, and
# theta_star_pending carries a sentinel that does not load at all.
CALIBRATED_ROLES = {"science", "gate", "joint", "theta_star", "protocol"}
# Roles whose comms element is ON (delta = 1.0) rather than OFF.
ELEMENT_ON_ROLES = {"joint", "theta_star", "theta_star_pending"}


def _value(name: str):
    """Resolve a constant name to its locked value."""
    assert name in CONSTANTS, f"{name!r} is not registered in docs/locks.yaml"
    return CONSTANTS[name]["value"]


def _raw(path: str) -> dict:
    with open(REPO_ROOT / path) as f:
        return yaml.safe_load(f) or {}


def _enforced_configs() -> list[str]:
    return [p for p, spec in CONFIGS.items() if "theta" in spec or "env" in spec]


# --------------------------------------------------------------- registry


def test_locks_file_is_well_formed():
    """Every constant carries a value key and a provenance source."""
    assert LOCKS["version"] == 1
    for name, spec in CONSTANTS.items():
        assert "value" in spec, f"{name} has no value"
        assert spec.get("source"), f"{name} has no provenance source"
        assert "locked" in spec, f"{name} does not say whether it is locked"


def test_every_config_in_the_tree_is_registered():
    """A new config cannot appear unregistered — that is how R_comm hid."""
    on_disk = {
        f"che/configs/{p.name}"
        for p in (REPO_ROOT / "che" / "configs").glob("*.yaml")
    }
    unregistered = on_disk - set(CONFIGS)
    assert not unregistered, (
        f"configs present but absent from docs/locks.yaml: {sorted(unregistered)}. "
        "Register them (role + enforced keys) in the same commit that adds them."
    )
    missing = set(CONFIGS) - on_disk
    assert not missing, f"registered in locks.yaml but not on disk: {sorted(missing)}"


def test_referenced_constants_all_exist():
    """Typos in locks.yaml must fail loudly rather than silently skip."""
    for path, spec in CONFIGS.items():
        for section in ("theta", "env", "raw_theta"):
            for key, cname in (spec.get(section) or {}).items():
                assert cname in CONSTANTS, (
                    f"{path}:{section}.{key} references unknown constant {cname!r}"
                )
        if "pending_constant" in spec:
            assert spec["pending_constant"] in CONSTANTS


def test_no_locked_constant_is_reachable_only_from_argv():
    """The class-level regression test for the whole ruling.

    r_comm was locked and reachable only via `--r-comm 16`; death_penalty
    was locked (D4) and reachable only via `--death-penalty 0.5`. Both are
    now config-supplied. If a future lock lands as `supplied_by: cli`, this
    fails and the ruling gets re-litigated on purpose.
    """
    argv_only = [
        name
        for name, spec in CONSTANTS.items()
        if spec.get("locked") and spec.get("supplied_by") == "cli"
    ]
    assert not argv_only, (
        f"locked constants reachable only from argv: {argv_only}. A locked "
        "value must be reachable from a config (CLAUDE.md: locks are "
        "enforced by test, not by memory)."
    )


# ---------------------------------------------------------------- defaults


@pytest.mark.parametrize("field,cname", sorted(LOCKS["defaults"]["theta"].items()))
def test_theta_dataclass_defaults_match_locks(field, cname):
    """The default carries the locked value, so argv is not the only path."""
    assert getattr(ThetaConfig(), field) == pytest.approx(_value(cname))


@pytest.mark.parametrize("field,cname", sorted(LOCKS["defaults"]["env"].items()))
def test_env_dataclass_defaults_match_locks(field, cname):
    assert getattr(EnvConfig(), field) == pytest.approx(_value(cname))


# ----------------------------------------------------------------- configs


@pytest.mark.parametrize("path", _enforced_configs())
def test_config_values_match_locks(path):
    """Loaded config agrees with the registry on every enforced key."""
    cfg = load_config(REPO_ROOT / path)
    spec = CONFIGS[path]
    for key, cname in (spec.get("theta") or {}).items():
        got = getattr(cfg.env.theta, key)
        assert got == pytest.approx(_value(cname)), (
            f"{path}: theta.{key} = {got}, locks.yaml says {cname} = "
            f"{_value(cname)} (source: {CONSTANTS[cname]['source']})"
        )
    for key, cname in (spec.get("env") or {}).items():
        got = getattr(cfg.env, key)
        assert got == pytest.approx(_value(cname)), (
            f"{path}: env.{key} = {got}, locks.yaml says {cname} = {_value(cname)}"
        )


@pytest.mark.parametrize("path", _enforced_configs())
def test_locked_values_are_written_explicitly_not_inherited(path):
    """THE ANTI-INHERITANCE ASSERTION — the defect that motivated the rule.

    A locked value that only a dataclass default supplies is one edit away
    from silently changing every result that reads it. Keys listed under
    `explicit:` must appear in the config's own theta block.
    """
    raw_theta = _raw(path).get("theta", {})
    for key in CONFIGS[path].get("explicit", []):
        assert key in raw_theta, (
            f"{path}: theta.{key} is locked but not written in the file — it "
            "would be inherited from the dataclass default. Write it out."
        )


@pytest.mark.parametrize("path", _enforced_configs())
def test_beta_is_a_calibrated_severity(path):
    """Tripwire: an invented severity cannot enter quietly.

    beta_holdout is null until the Phase-6 entry gate fixes AND calibrates
    it (Def. 8 requires a held-out severity for theta*). Until then the only
    admissible betas are the three Phase-2 locked values.
    """
    if CONFIGS[path].get("role") not in CALIBRATED_ROLES:
        pytest.skip("archival config — pre-Phase-2 placeholder beta by design")
    admissible = {_value(n) for n in ("beta_low", "beta_medium", "beta_high")}
    holdout = _value("beta_holdout")
    if holdout is not None:
        admissible.add(holdout)
    beta = load_config(REPO_ROOT / path).env.theta.beta
    assert beta in [pytest.approx(v) for v in admissible], (
        f"{path}: beta = {beta} is not a calibrated severity {sorted(admissible)}. "
        "A held-out beta must be calibrated and registered as beta_holdout in "
        "docs/locks.yaml first (CLAUDE.md: numbers enter derived or measured)."
    )


def test_death_penalty_is_now_reachable_from_config():
    """D4's dp = 0.5 went inline 2026-07-31 (round-2 ruling).

    No past run changed: every Phase-3/4/5 script passes `--death-penalty
    0.5`, so the override sets the value it always set. What changed is
    that a bare `--config severity_*.yaml` run no longer silently runs at
    0.0, i.e. no longer silently violates D4.
    """
    assert CONSTANTS["death_penalty"]["supplied_by"] == "config"
    locked = _value("death_penalty")
    for path in (
        "che/configs/severity_low.yaml",
        "che/configs/severity_medium.yaml",
        "che/configs/severity_high.yaml",
    ):
        dp = load_config(REPO_ROOT / path).env.theta.death_penalty
        assert dp == pytest.approx(locked), f"{path}: dp = {dp}, D4 locks {locked}"


def test_comms_element_semantics_are_not_confused():
    """delta 0.0 in base configs is ELEMENT-OFF and correct; the locked
    element-ON value 1.0 belongs to the joint_* and theta_star configs.
    Recorded because reading the uniform `delta: 0.0` as drift was the
    misdiagnosis the round-1 ruling explicitly corrected."""
    assert _value("delta_element_off") == pytest.approx(0.0)
    assert _value("delta_element_on") == pytest.approx(1.0)
    for path, spec in CONFIGS.items():
        theta = (spec.get("theta") or {}) | (spec.get("raw_theta") or {})
        want = theta.get("delta")
        if want is None:
            continue
        if spec.get("role") in ELEMENT_ON_ROLES:
            assert want == "delta_element_on", (
                f"{path}: role {spec['role']} is all-elements-ON"
            )
        else:
            assert want == "delta_element_off", (
                f"{path}: base/gate configs are element-OFF"
            )


# --------------------------------------------------- theta*, held out


def _pending_configs() -> list[str]:
    return [p for p, s in CONFIGS.items() if s.get("role") == "theta_star_pending"]


@pytest.mark.parametrize("path", _pending_configs())
def test_pending_config_does_not_load(path):
    """theta* is registered but NOT runnable, and that is the design.

    Present-and-loud beats absent: an absent theta* config would silently
    inherit the pre-Phase-2 placeholder beta 0.35 the moment somebody wrote
    one, which is the failure mode this whole registry exists to prevent.
    """
    with pytest.raises(ValueError, match="placeholder"):
        load_config(REPO_ROOT / path)


@pytest.mark.parametrize("path", _pending_configs())
def test_pending_config_has_every_other_lock_written_out(path):
    """Only the owed value may be a sentinel — everything else is locked
    and explicit, checked from the raw YAML since the config cannot load."""
    spec = CONFIGS[path]
    raw_theta = _raw(path).get("theta", {})
    for key, cname in (spec.get("raw_theta") or {}).items():
        assert key in raw_theta, f"{path}: theta.{key} is locked but not written"
        assert raw_theta[key] == pytest.approx(_value(cname)), (
            f"{path}: theta.{key} = {raw_theta[key]}, locks.yaml says {cname} = "
            f"{_value(cname)} (source: {CONSTANTS[cname]['source']})"
        )


@pytest.mark.parametrize("path", _pending_configs())
def test_pending_key_matches_an_unmeasured_constant(path):
    """The sentinel and the registry must agree that the value is owed.

    Filling in one without the other is exactly the drift this catches: a
    number in the YAML with `value: null` still in locks.yaml, or vice
    versa.
    """
    spec = CONFIGS[path]
    key, cname = spec["pending_key"], spec["pending_constant"]
    raw_value = _raw(path).get("theta", {}).get(key)
    registered = CONSTANTS[cname]["value"]
    if registered is None:
        assert isinstance(raw_value, str), (
            f"{path}: {cname} is still null in docs/locks.yaml, so theta.{key} "
            f"must remain a sentinel — found {raw_value!r}. Calibrate and "
            "register the value before writing it here."
        )
        assert CONSTANTS[cname].get("owed_by"), (
            f"{cname} is unmeasured but does not say which milestone owes it"
        )
    else:
        assert raw_value == pytest.approx(registered), (
            f"{path}: theta.{key} = {raw_value!r} but docs/locks.yaml "
            f"registers {cname} = {registered}. Update them together."
        )


def test_r_comm_reachable_without_argv():
    """The regression test for the defect itself: a config loaded with no
    command-line override must produce the locked geometry."""
    locked = _value("r_comm")
    assert ThetaConfig().r_comm == pytest.approx(locked)
    for path in ("che/configs/severity_medium.yaml", "che/configs/severity_high.yaml"):
        assert load_config(REPO_ROOT / path).env.theta.r_comm == pytest.approx(locked)
    # And the override path still works, unchanged.
    overridden = dataclasses.replace(ThetaConfig(), r_comm=8.0)
    assert overridden.r_comm == pytest.approx(8.0)


# ------------------------------------------- analysis constants (2026-08-02)
#
# Ruled 2026-08-02: analysis thresholds go in the registry too, but they get
# their OWN enforcement route. An env constant is enforced by being reachable
# from a config; a report threshold has no config, so instead the module is
# imported and its literals are compared. Same guarantee — one source of
# truth, checked by a test — without pretending an analysis bar is env
# configuration.


def _analysis_module(spec: dict | None = None):
    """The module a constant's literal lives in. `analysis.module` is the
    default; a constant may name its own (`module:`) when it belongs to a
    different instrument -- K_CONFIRMATORY_REALIZED lives in the unblind
    instrument, not in the floors script whose ladder computed against 40."""
    import importlib

    return importlib.import_module((spec or {}).get("module", ANALYSIS_MODULE))


def test_analysis_registry_is_well_formed():
    """Same provenance discipline as `constants:`, plus the owed-value rule."""
    for name, spec in ANALYSIS.items():
        assert "value" in spec, f"analysis.{name} has no value"
        assert spec.get("source"), f"analysis.{name} has no provenance source"
        assert "locked" in spec, f"analysis.{name} does not say whether it is locked"
        if spec["value"] is None:
            assert spec.get("owed_by"), (
                f"analysis.{name} is null but does not say which milestone "
                "owes it — a null with no owner is an omission, not a slot."
            )


@pytest.mark.parametrize(
    "name", sorted(n for n, s in ANALYSIS.items() if s["value"] is not None)
)
def test_analysis_module_literal_matches_registry(name):
    """THE ENFORCEMENT. Change the script or the registry alone -> red."""
    mod = _analysis_module(ANALYSIS[name])
    assert hasattr(mod, name), (
        f"{mod.__name__} has no {name}, but docs/locks.yaml registers it "
        f"as {ANALYSIS[name]['value']} (source: {ANALYSIS[name]['source']})"
    )
    got = getattr(mod, name)
    assert got == pytest.approx(ANALYSIS[name]["value"]), (
        f"{mod.__name__}.{name} = {got}, docs/locks.yaml registers "
        f"{ANALYSIS[name]['value']} (source: {ANALYSIS[name]['source']}). "
        "These are the same constant; update them in one commit."
    )


def test_owed_analysis_constants_have_no_module_literal():
    """T* is a MEASURED OUTCOME, not a chosen constant.

    Registering it as a literal now would convert the plateau criterion
    ('T* = 1000 iff both confirmatory arms pass at the T = 1000 re-run')
    into an assumption. The slot exists so the value cannot arrive
    unregistered later — the beta_holdout precedent — and this asserts the
    slot stays empty on BOTH sides until the measurement fills it.
    """
    for name, spec in ANALYSIS.items():
        mod = _analysis_module(spec)
        if spec["value"] is None:
            assert not hasattr(mod, name), (
                f"{mod.__name__}.{name} exists, but docs/locks.yaml still "
                f"registers it as owed by {spec['owed_by']!r}. Register the "
                "measured value with its provenance in the same commit."
            )


def test_plateau_review_band_is_above_pass_and_never_verdict_bearing():
    """The freeze forbids new verdict-bearing bars; 1.5 is a label only.

    Registered 2026-08-02 as reporting-only precisely because a third
    verdict state would change step (b)/(c) branches already registered as
    two-way. If someone later wires it into a verdict, this fails.
    """
    assert ANALYSIS["PLATEAU_REVIEW"].get("verdict_bearing") is False
    mod = _analysis_module()
    assert mod.PLATEAU_REVIEW > mod.PLATEAU_PASS, (
        "the review band must sit ABOVE the pass threshold — below it, it "
        "would silently narrow a verdict-bearing bar"
    )


def test_pending_sentinel_mechanism_still_works(tmp_path):
    """The tripwire must survive having no current occupant.

    `theta_star_holdout.yaml` carried the PENDING sentinel until the gate
    resolved beta_holdout (2026-08-02). No config carries one now, so the
    three parametrized pending tests above sit on an empty set — which means
    the MECHANISM would go unexercised exactly when it is dormant, and would
    be free to rot until the next constant is owed. This tests it directly.
    """
    from che.env.config import PENDING

    p = tmp_path / "owed.yaml"
    p.write_text(
        "env:\n  grid_size: 16\n  n_agents: 4\n"
        f"theta:\n  beta: {PENDING}\n  kappa_A: 0.06\n"
    )
    with pytest.raises(ValueError, match="placeholder"):
        load_config(p)

    # And a numeric value in the same slot loads normally, so the guard is
    # not just refusing everything.
    p.write_text("env:\n  grid_size: 16\n  n_agents: 4\ntheta:\n  beta: 0.49\n")
    assert load_config(p).env.theta.beta == pytest.approx(0.49)


# ------------------------------------------------ Phase-7 constants (2026-12-19)
#
# PHASE 7 REGISTRATION: every Phase-7 constant lives in
# che/scripts/p7_constants.py. The parametrized literal test above already
# compares each registered value; these assert the registry is COMPLETE in
# both directions and that the derived constants keep their relationships.

P7_MODULE = "che.scripts.p7_constants"


def _p7():
    import importlib

    return importlib.import_module(P7_MODULE)


def test_p7_registry_and_module_name_the_same_constants():
    """A Phase-7 constant cannot be registered without a literal, or carry a
    literal without being registered."""
    registered = {n for n, s in ANALYSIS.items() if s.get("module") == P7_MODULE}
    assert registered == set(_p7().REGISTERED)
    for name in registered:
        assert ANALYSIS[name]["locked"] is True, f"analysis.{name} is not locked"
        assert ANALYSIS[name]["source"] == "docs/decision_log.md"


def test_p7_changes_no_phase6_analysis_name():
    """Design §9: Phase-7 constants are new entries BESIDE the Phase-6 ones.
    None may reuse a name the default analysis module already defines."""
    default = _analysis_module()
    for name in _p7().REGISTERED:
        assert not hasattr(default, name), f"{name} shadows {default.__name__}"


def test_p7_retention_solves_the_relationship_and_covers_every_eval_step():
    """retention >= (T - window start) / interval + 1, against the live
    constants, and every checkpoint the grid evaluates is still on disk at
    the end of the run (orbax keeps the last `retention` saves)."""
    p7 = _p7()
    span = p7.T_P7 - p7.P7_RETENTION_FROM
    assert span % p7.P7_CKPT_INTERVAL == 0
    assert p7.P7_RETENTION >= span // p7.P7_CKPT_INTERVAL + 1
    oldest_kept = p7.T_P7 - (p7.P7_RETENTION - 1) * p7.P7_CKPT_INTERVAL
    assert oldest_kept <= p7.P7_RETENTION_FROM
    for step in p7.P7_CKPT_EVAL_STEPS:
        assert step % p7.P7_CKPT_INTERVAL == 0, f"no checkpoint is saved at {step}"
        assert oldest_kept <= step < p7.T_P7


def test_p7_gamma_t_steps_are_the_final_half_at_the_registered_count():
    """R5: P7_GAMMA_T_POINTS evenly spaced points from T/2 to T inclusive;
    the checkpoint evals are those below T, plus the D1 and D2 steps."""
    p7 = _p7()
    steps = p7.P7_GAMMA_T_STEPS
    assert len(steps) == p7.P7_GAMMA_T_POINTS
    assert steps[0] == p7.T_P7 // 2 and steps[-1] == p7.T_P7
    assert len({b - a for a, b in zip(steps, steps[1:], strict=False)}) == 1
    expected = (set(steps) | {p7.P7_D1_STEP, p7.P7_D2_STEP}) - {p7.T_P7}
    assert set(p7.P7_CKPT_EVAL_STEPS) == expected
    assert list(p7.P7_CKPT_EVAL_STEPS) == sorted(expected)


def test_p7_seeds_are_k_fresh_integers():
    """FIRST..LAST holds exactly K_P7 seeds and overlaps no seed an earlier
    run used: 0 (floors) and 1..K_CONFIRMATORY_REALIZED (the widest Phase-6
    range; secondary, ISO-4 and T = 2000 seeds are prefixes of it)."""
    p7 = _p7()
    assert len(p7.P7_SEEDS) == p7.K_P7
    assert p7.P7_SEEDS[0] == p7.P7_SEED_FIRST and p7.P7_SEEDS[-1] == p7.P7_SEED_LAST
    used = set(range(0, ANALYSIS["K_CONFIRMATORY_REALIZED"]["value"] + 1))
    assert not used & set(p7.P7_SEEDS)
    assert p7.P7_FLOOR_SEED not in p7.P7_SEEDS
    assert p7.P7_EVAL_SEED_2 != p7.P7_EVAL_SEED


def test_p7_family_size_is_the_registered_m_and_gives_the_registered_z():
    """SIDAK_M_P7 is the size of the family the instrument iterates, and the
    critical value follows from it (design §2: 0.012741 and 2.4909)."""
    p7 = _p7()
    assert len(p7.P7_FAMILY) == p7.SIDAK_M_P7
    assert len(set(p7.P7_FAMILY)) == p7.SIDAK_M_P7
    alpha = 1.0 - (1.0 - p7.P7_ALPHA_FAMILY) ** (1.0 / p7.SIDAK_M_P7)
    assert alpha == pytest.approx(0.012741, abs=5e-7)
    assert p7.Z_ALPHA_P7 == pytest.approx(2.4909, abs=5e-5)
    arms = set(p7.P7_ARMS)
    for _, treatment, control in p7.P7_CONTRASTS:
        assert {treatment, control} <= arms


def test_registered_p7_design_is_the_file_that_was_timestamped():
    """O3 MECHANISM (2026-12-19): `phase7_design_v1.md` is frozen at the bytes
    its OpenTimestamps proof commits to. An `.ots` file opens with a magic
    header and then the stamped file's SHA-256, so an edit to the design shows
    up here instead of at verification time. Corrections go in the decision
    log, never in the stamped file."""
    import hashlib

    design = REPO_ROOT / "phase7_design_v1.md"
    proof_path = REPO_ROOT / "phase7_design_v1.md.ots"
    if not design.exists() and not proof_path.exists():
        pytest.skip("neither the design nor its proof is shipped to the box")
    proof = proof_path.read_bytes()
    assert proof.startswith(b"\x00OpenTimestamps\x00\x00Proof\x00")
    digest = hashlib.sha256(design.read_bytes()).digest()
    assert digest in proof[:80], (
        "phase7_design_v1.md no longer matches its timestamp proof; restore "
        "the stamped bytes (git log -- phase7_design_v1.md.ots)"
    )
