"""Phase-7 unblind instrument, asserted on SYNTHETIC artifacts before any
Phase-7 run exists (design S1; phase7_build_prompt.md, B5).

  p7_unblind.py  the one look: the registered family at the registered z, the
                 reading rules R1-R5, the descriptive blocks D1-D7, realized
                 power and the floor hurdle, and every refusal that stands
                 between an unverified or unfrozen tree and a Phase-7 mean.

Everything here is planted: per-seed values with an exact mean and an exact
seed sd, so each registered rule is checked against a hand computation. No
Phase-7 config is trained, no Phase-7 artifact is read (none exists), and no
Phase-6 artifact is opened: the Phase-6 numbers are constants with ledger rows.
"""

from __future__ import annotations

import ast
import contextlib
import hashlib
import io
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from statistics import NormalDist
from types import SimpleNamespace

import pytest

from che.scripts import p7_constants as P7
from che.scripts import p7_floor_report as FR
from che.scripts import p7_unblind as U

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "che" / "scripts" / "p7_unblind.py"
GRID_SCRIPT = REPO_ROOT / "che" / "scripts" / "run_p7_grid.sh"
LEDGER = REPO_ROOT / "paper" / "numbers_ledger.md"
REAL_GIT_STATE = U.git_state

K, T = P7.K_P7, P7.T_P7
HEAD = "c" * 40  # the frozen analysis commit of the synthetic world
PIN = "1" * 40  # the pinned commit the synthetic jobs were stamped with
ATTEST = "owner, synthetic: no Phase-7 per-arm or cross-arm mean has been read"
PHI = NormalDist()
Z95 = PHI.inv_cdf(0.975)

# JOINT's planted level per metric, and the seed sd planted in every arm.
BASE = {
    "completion": 0.9000,
    "survival_rate": 0.9300,
    "episode_return": 12.0,
    "deaths_fire": 0.4000,
}
SD = {
    "completion": 0.0200,
    "survival_rate": 0.0100,
    "episode_return": 0.8000,
    "deaths_fire": 0.0500,
}
# sd of a contrast between two arms of K seeds with that seed sd.
SD_GAMMA = {m: s * math.sqrt(2 / K) for m, s in SD.items()}
CONTROL = {name: control for name, _treatment, control in P7.P7_CONTRASTS}
# The z planted on each contrast by default. Shaped like Phase 6: Γ rejects on
# survival, Γ₄ does not, completion is a null on both.
DEFAULT_Z = {
    ("gamma4", "completion"): 0.4,
    ("gamma4", "survival_rate"): -0.6,
    ("gamma", "completion"): -1.1,
    ("gamma", "survival_rate"): 3.4,
    ("gamma4", "episode_return"): 0.7,
    ("gamma4", "deaths_fire"): -0.9,
    ("gamma", "episode_return"): -1.4,
    ("gamma", "deaths_fire"): -3.0,
}
# Floors planted by default: the design's Appendix B per-arm sds, on which the
# floor report says PROCEED.
FLOOR_SD = {
    "iso": {"completion": 0.0654, "survival_rate": 0.0126},
    "joint": {"completion": 0.0627, "survival_rate": 0.0133},
    "iso4": {"completion": 0.0628, "survival_rate": 0.0111},
}
# Training-surface curves planted in the logs: constant within a bin, so a
# bin's mean is exact. Odd updates log no episode (NaN), as the trainer does.
CURVE_BASE = {
    "iso": {"completion": 0.50, "survival_rate": 0.80},
    "joint": {"completion": 0.52, "survival_rate": 0.82},
    "iso4": {"completion": 0.51, "survival_rate": 0.81},
}
CURVE_STEP = 0.004  # per bin
CURVE_SPREAD = 0.01  # half the gap between the two halves of the seeds
GRID_TAGS = [f"{arm}_s{seed}" for seed in P7.P7_SEEDS for arm in P7.P7_ARMS]
DECISION_KEYS = {
    "reject",
    "outcome",
    "ci_sidak",
    "exclusion_x",
    "p_two_sided",
    "realized_power",
    "z_alpha",
    "target",
}


# ======================================================================
# Planting
# ======================================================================


def seed_values(level: float, sd: float, n: int = K) -> list[float]:
    """n values (n even) with mean level and SAMPLE sd exactly sd."""
    c = sd * math.sqrt((n - 1) / n)
    return [level - c, level + c] * (n // 2)


def levels_for(z: dict | None = None) -> dict:
    """arm -> metric -> level at which each contrast has the planted z."""
    planted = {**DEFAULT_Z, **(z or {})}
    levels = {arm: dict(BASE) for arm in P7.P7_ARMS}
    for (name, metric), value in planted.items():
        levels[CONTROL[name]][metric] = BASE[metric] - value * SD_GAMMA[metric]
    return levels


def member_at(z: float, metric: str = "survival_rate") -> dict:
    """A family member whose z is the planted one."""
    control = seed_values(BASE[metric], SD[metric])
    treatment = seed_values(BASE[metric] + z * SD_GAMMA[metric], SD[metric])
    return U.family_member(U.contrast(control, treatment), metric)


def points_at(zs: list[float], metric: str = "survival_rate") -> list[dict]:
    """Γ(t) points over the registered steps with the planted z at each."""
    points = []
    for step, z in zip(P7.P7_GAMMA_T_STEPS, zs, strict=True):
        control = seed_values(BASE[metric], SD[metric])
        treatment = seed_values(BASE[metric] + z * SD_GAMMA[metric], SD[metric])
        points.append({"t": step, **U.contrast(control, treatment)})
    return points


def _write_fields(path: Path, fields: dict[str, str]) -> None:
    path.write_text("".join(f"{k}: {v}\n" for k, v in fields.items()))


def _write_eval(path: Path, step: int, seed: int, values: dict[str, float]) -> None:
    summary = {
        "config": P7.P7_EVAL_CONFIG,
        "ckpt_step": step,
        "n_episodes": P7.P7_N_EVAL,
        "seed": seed,
        "metrics": {m: {"mean": v, "std": 0.2713} for m, v in values.items()},
    }
    path.write_text(json.dumps(summary))


def _archive(out: Path, tag: str) -> str:
    """A stand-in archive with a TRUE hash and its manifest entry."""
    data = f"synthetic archive of {tag}\n".encode()
    (out / f"ckpt_{tag}.tar.zst").write_bytes(data)
    line = f"{hashlib.sha256(data).hexdigest()}  {out}/ckpt_{tag}.tar.zst"
    (out / ".manifest").mkdir(exist_ok=True)
    (out / ".manifest" / f"{tag}.done").write_text(line + "\n")
    return line


def _pinned(stamp: dict[str, str]) -> dict[str, str]:
    stamp = dict(stamp, git_commit=PIN)
    for sub, tree in FR.pinned_trees().items():
        stamp[f"tree_{sub}"] = tree
    return stamp


def _rep_values(level: float, sd: float, n: int) -> list[float]:
    c = sd * math.sqrt((n - 1) / n)
    return [level - c] * (n // 2) + [level + c] * (n // 2)


def make_floors(root: Path, sds: dict | None = None, verdict: int = FR.EXIT_OK) -> Path:
    """A synthetic floor artifact in run_p7_floors.sh's layout, with true
    archive hashes and the floor report p7_floor_report.py writes for it."""
    sds = sds or FLOOR_SD
    out = root / "floors"
    out.mkdir(parents=True)
    _write_fields(out / FR.STAMP_NAME, _pinned(FR.registered_stamp()))
    sha, timings = [], []
    for arm in P7.P7_ARMS:
        reps = {
            m: _rep_values(BASE[m], sds[arm][m], P7.P7_FLOOR_REPS)
            for m in P7.P7_METRICS
        }
        for rep in range(1, P7.P7_FLOOR_REPS + 1):
            tag = f"{arm}_rep{rep}"
            values = {m: reps[m][rep - 1] for m in P7.P7_METRICS}
            values.update({m: BASE[m] for m in P7.P7_D4_METRICS})
            _write_eval(out / f"eval_{tag}.json", T, P7.P7_EVAL_SEED, values)
            rows = [
                json.dumps({"update": u, "completion": 0.9, "survival_rate": 0.93})
                for u in range(T - 9, T + 1)
            ]
            (out / f"{tag}.jsonl").write_text("\n".join(rows) + "\n")
            sha.append(_archive(out, tag))
            timings += [f"{kind}_{tag} 10s" for kind in FR.TIMED]
    (out / "SHA256_CKPT.txt").write_text("\n".join(sha) + "\n")
    (out / "timings.txt").write_text("\n".join(timings) + "\n")
    (out / "cards.txt").write_text("# card\tarm\tn_runs\treps\nSYNTH 5090\tiso\t8\t1\n")
    with contextlib.redirect_stdout(io.StringIO()):
        assert FR.main(["--out", str(out), "--rate", "0.5"]) == verdict
    return out


def _curve_level(arm: str, metric: str, update: int) -> float:
    return CURVE_BASE[arm][metric] + CURVE_STEP * math.ceil(update / U.CURVE_BIN)


@pytest.fixture(scope="module")
def logs(tmp_path_factory) -> Path:
    """One training log per (arm, half of the seeds). make_grid hard-links
    them, so 120 full-length logs cost six files."""
    root = tmp_path_factory.mktemp("logs")
    for arm in P7.P7_ARMS:
        for half, offset in enumerate((-CURVE_SPREAD, CURVE_SPREAD)):
            rows = []
            for u in range(1, T + 1):
                row = {"update": u, "mean_return": 1.0}
                for metric in P7.P7_METRICS:
                    y = _curve_level(arm, metric, u) + offset
                    row[metric] = float("nan") if u % 2 else y
                rows.append(json.dumps(row))
            (root / f"{arm}_{half}.jsonl").write_text("\n".join(rows) + "\n")
    return root


def make_grid(
    root: Path,
    logs: Path,
    *,
    final: dict | None = None,
    by_step: dict | None = None,
    second: dict | None = None,
    sds: dict | None = None,
) -> Path:
    """A synthetic grid artifact in run_p7_grid.sh's layout.

    final / second: arm -> metric -> level at T on the first / second eval
    draw. by_step: step -> the same, for a checkpoint eval; a step not named
    carries the final levels. sds: metric -> seed sd, the same in every arm."""
    final = final or levels_for()
    by_step = by_step or {}
    second = second or final
    sds = sds or SD
    grid = root / "grid"
    grid.mkdir(parents=True)
    _write_fields(grid / U.GRID_STAMP, _pinned(U.registered_grid_stamp()))

    def planted(levels: dict, arm: str) -> dict[str, list[float]]:
        return {m: seed_values(levels[arm][m], sds[m]) for m in U.ALL_METRICS}

    sha = []
    for arm in P7.P7_ARMS:
        at_t, at_t2 = planted(final, arm), planted(second, arm)
        at_step = {
            step: planted(by_step.get(step, final), arm)
            for step in P7.P7_CKPT_EVAL_STEPS
        }
        for i, seed in enumerate(P7.P7_SEEDS):
            tag = f"{arm}_s{seed}"

            def row(values: dict, i: int = i) -> dict[str, float]:
                return {m: v[i] for m, v in values.items()}

            _write_eval(grid / f"eval_{tag}.json", T, P7.P7_EVAL_SEED, row(at_t))
            _write_eval(grid / f"eval2_{tag}.json", T, P7.P7_EVAL_SEED_2, row(at_t2))
            for step, values in at_step.items():
                _write_eval(
                    grid / f"evalu_{tag}_u{step}.json",
                    step,
                    P7.P7_EVAL_SEED,
                    row(values),
                )
            os.link(logs / f"{arm}_{i % 2}.jsonl", grid / f"{tag}.jsonl")
            sha.append(_archive(grid, tag))
    (grid / "SHA256_CKPT.txt").write_text("\n".join(sha) + "\n")
    (grid / "cards.txt").write_text(
        "# card\tarm\tn_runs\tseeds\nSYNTH 5090\tiso\t40\t1\n"
    )
    return grid


def make_world(root: Path, logs: Path, floor_kw: dict | None = None, **grid_kw):
    freeze = root / "analysis_freeze.txt"
    _write_fields(
        freeze,
        {
            "phase": "7",
            "frozen_commit": HEAD,
            "frozen_utc": "2027-01-05T10:00:00+00:00",
            "attestation": ATTEST,
        },
    )
    return SimpleNamespace(
        root=root,
        floors=make_floors(root, **(floor_kw or {})),
        grid=make_grid(root, logs, **grid_kw),
        freeze=freeze,
        out=root / "unblind",
    )


def look(w, unblind: bool = True) -> tuple[dict, str]:
    return U.run(w.grid, w.floors, w.freeze, w.out, unblind)


@pytest.fixture(autouse=True)
def tree(monkeypatch):
    """The git state the instrument sees: at the frozen commit, clean. A test
    changes the dict to move HEAD or dirty the tree; none touches real git."""
    state = {"head": HEAD, "dirty": []}
    monkeypatch.setattr(U, "git_state", lambda: (state["head"], list(state["dirty"])))
    return state


@pytest.fixture
def world(tmp_path, logs):
    def build(**kw):
        return make_world(tmp_path, logs, **kw)

    return build


@pytest.fixture(scope="module")
def base(tmp_path_factory, logs):
    """The default world, looked at once. Read-only tests share it."""
    w = make_world(tmp_path_factory.mktemp("base"), logs)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(U, "git_state", lambda: (HEAD, []))
        res, text = look(w)
    saved = json.loads((w.out / U.REPORT_JSON).read_text())
    return SimpleNamespace(w=w, res=res, text=text, saved=saved, an=res["analysis"])


def _edit_json(path: Path, change) -> None:
    data = json.loads(path.read_text())
    change(data)
    path.write_text(json.dumps(data))


def _edit_fields(path: Path, **changes) -> None:
    fields = dict(line.split(": ", 1) for line in path.read_text().splitlines())
    for key, value in changes.items():
        key = key.replace("__", "/")
        if value is None:
            fields.pop(key)
        else:
            fields[key] = value
    _write_fields(path, fields)


# ======================================================================
# Section 2: the family and the statistic
# ======================================================================


def test_family_is_the_registered_four_members_at_the_registered_z(base):
    alpha = 1.0 - (1.0 - 0.05) ** (1.0 / 4)
    assert alpha == pytest.approx(0.012741, abs=5e-7)
    assert pytest.approx(PHI.inv_cdf(1.0 - alpha / 2.0), abs=1e-12) == U.Z_ALPHA
    assert pytest.approx(2.4909, abs=5e-5) == U.Z_ALPHA
    assert U.Z_ALPHA + U.Z_POWER == pytest.approx(3.3325, abs=5e-5)
    assert P7.SIDAK_M_P7 == 4 == len(P7.P7_FAMILY)
    family = base.an["family"]
    assert [(n, m) for n, per in family.items() for m in per] == list(P7.P7_FAMILY)
    assert set(family) == {"gamma4", "gamma"}
    assert CONTROL == {"gamma4": "iso4", "gamma": "iso"}
    for (name, metric), z in DEFAULT_Z.items():
        if metric not in P7.P7_METRICS:
            continue
        member = family[name][metric]
        assert member["k"] == K == 40
        assert member["estimate"] == pytest.approx(z * SD_GAMMA[metric], abs=1e-12)
        assert member["z"] == pytest.approx(z, abs=1e-8)
        assert member["z_alpha"] == U.Z_ALPHA


def test_statistic_is_the_registered_arithmetic_on_a_hand_case():
    """estimate, sd = sqrt(s_a²/40 + s_b²/40), z, Šidák CI and X, by hand."""
    control = seed_values(0.900, 0.020)
    treatment = seed_values(0.912, 0.030)
    m = U.family_member(U.contrast(control, treatment), "completion")
    sd = math.sqrt(0.020**2 / 40 + 0.030**2 / 40)
    assert sd == pytest.approx(0.0057009, abs=5e-8)
    assert m["estimate"] == pytest.approx(0.012, abs=1e-12)
    assert m["sd"] == pytest.approx(sd, rel=1e-12)
    assert m["sd_control"] == pytest.approx(0.020, rel=1e-12)
    assert m["sd_treatment"] == pytest.approx(0.030, rel=1e-12)
    assert m["z"] == pytest.approx(0.012 / sd, rel=1e-10)
    assert m["z"] == pytest.approx(2.1049, abs=5e-5)
    assert m["reject"] is False and m["outcome"] == "NULL"
    assert m["p_two_sided"] == pytest.approx(2 * (1 - PHI.cdf(0.012 / sd)), rel=1e-9)
    assert m["ci_sidak"] == pytest.approx(
        [0.012 - 2.4909151 * sd, 0.012 + 2.4909151 * sd], abs=1e-9
    )
    assert m["exclusion_x"] == pytest.approx(3.3325363 * sd, abs=1e-9)
    assert m["exclusion_x"] == pytest.approx(0.0190, abs=5e-5)


def test_se_is_unpaired_and_on_the_contrasts_own_variance():
    control = seed_values(0.90, 0.020)
    treatment = seed_values(0.91, 0.030)
    c = U.contrast(control, treatment)
    assert c["sd"] == pytest.approx(FR.sd_contrast(0.020, 0.030, K), rel=1e-12)
    # Not either arm's own sigma * sqrt(2/k): those bracket it.
    assert 0.020 * math.sqrt(2 / K) < c["sd"] < 0.030 * math.sqrt(2 / K)
    # Unpaired: the order of the seeds within an arm carries no information.
    shuffled = U.contrast(control, treatment[::-1])
    assert shuffled["sd"] == pytest.approx(c["sd"], rel=1e-12)
    assert shuffled["estimate"] == pytest.approx(c["estimate"], abs=1e-15)
    # A paired SE on these values would be far smaller; it is not what is used.
    diffs = [b - a for a, b in zip(control, treatment, strict=True)]
    mean = sum(diffs) / K
    paired = math.sqrt(sum((d - mean) ** 2 for d in diffs) / (K - 1) / K)
    assert paired < 0.5 * c["sd"]


@pytest.mark.parametrize(
    ("z", "outcome"),
    [
        (U.Z_ALPHA + 0.01, "REJECTS_POS"),
        (U.Z_ALPHA - 0.01, "NULL"),
        (-(U.Z_ALPHA + 0.01), "REJECTS_NEG"),
        (-(U.Z_ALPHA - 0.01), "NULL"),
        (0.0, "NULL"),
    ],
)
def test_a_member_rejects_iff_abs_z_exceeds_z_alpha(z, outcome):
    """R1: "rejects negative" needs a rejection. A negative estimate that
    does not reject is a null."""
    member = member_at(z)
    assert member["z"] == pytest.approx(z, abs=1e-8)
    assert member["outcome"] == outcome
    assert member["reject"] is (outcome != "NULL")
    low, high = member["ci_sidak"]
    assert (low <= 0.0 <= high) is (outcome == "NULL")


def _t_cdf(x: float, dof: int, steps: int = 4000) -> float:
    """Student-t CDF at x >= 0 by Simpson's rule on the density."""
    norm = math.exp(math.lgamma((dof + 1) / 2) - math.lgamma(dof / 2)) / math.sqrt(
        dof * math.pi
    )

    def pdf(v: float) -> float:
        return norm * (1 + v * v / dof) ** (-(dof + 1) / 2)

    h = x / steps
    total = pdf(0.0) + pdf(x)
    total += sum((4 if i % 2 else 2) * pdf(i * h) for i in range(1, steps))
    return 0.5 + total * h / 3


def test_t_critical_value_is_printed_and_never_applied(base):
    dof = 2 * K - 2
    t_crit = U.t_critical(dof)
    alpha = 1.0 - (1.0 - P7.P7_ALPHA_FAMILY) ** (1.0 / P7.SIDAK_M_P7)
    assert _t_cdf(t_crit, dof) == pytest.approx(1.0 - alpha / 2.0, abs=2e-6)
    assert t_crit > U.Z_ALPHA
    # A z between the two critical values REJECTS: the registered statistic
    # is the normal z, and the t value is information only.
    between = member_at((U.Z_ALPHA + t_crit) / 2)
    assert U.Z_ALPHA < between["z"] < t_crit and between["reject"] is True
    assert base.res["constants"]["t_critical"] == t_crit
    assert f"{dof} degrees of freedom" in base.text
    assert f"{t_crit:.4f}" in base.text and "stated, not applied" in base.text


def test_realized_power_is_from_the_grids_own_dispersion_at_the_target(world):
    """F4: power at the registered target on the realized sd(Γ), beside every
    member; below the threshold it is flagged, and nothing else changes."""
    sds = dict(SD, completion=0.070, survival_rate=0.020)
    res, text = look(world(sds=sds))
    for per in res["analysis"]["family"].values():
        for metric, member in per.items():
            sd = sds[metric] * math.sqrt(2 / K)
            target = {"completion": 0.03, "survival_rate": 0.0096}[metric]
            assert member["target"] == target == P7.P7_TARGETS[metric]
            want = PHI.cdf(target / sd - U.Z_ALPHA)
            assert member["realized_power"] == pytest.approx(want, rel=1e-9)
            assert member["realized_power"] < P7.P7_POWER_STOP
    assert text.count(" UNDERPOWERED |") == 4
    assert "a flag, not a decision" in text


def test_power_flag_is_absent_where_realized_power_is_adequate(base):
    for per in base.an["family"].values():
        for member in per.values():
            assert member["realized_power"] >= P7.P7_POWER_STOP
    assert " UNDERPOWERED |" not in base.text


def test_zero_seed_dispersion_is_refused_not_divided():
    flat = U.contrast([0.9] * K, [0.95] * K)
    assert flat["sd"] == 0.0 and flat["z"] is None
    with pytest.raises(U.Refusal, match="zero seed dispersion"):
        U.family_member(flat, "completion")
    with pytest.raises(U.Refusal, match="unbalanced"):
        U.contrast([0.9] * K, [0.9] * (K - 1))


# ======================================================================
# Section 3: the reading rules
# ======================================================================

R2_ROWS = {
    "NULL": (
        "NULL_EXCLUSION",
        "At matched active share, no composition effect on {m} is detectable "
        "at T = 3000.",
    ),
    "REJECTS_POS": (
        "COMPOSITION_RAISES",
        "At matched active share, training on the couplings together raises "
        "{m} at T = 3000.",
    ),
    "REJECTS_NEG": (
        "JOINT_LOWER",
        "At matched active share, JOINT's {m} is lower than ISO-4's at T = 3000.",
    ),
}
Z_FOR = {"NULL": 1.0, "REJECTS_POS": 3.0, "REJECTS_NEG": -3.0}


@pytest.mark.parametrize("metric", P7.P7_METRICS)
@pytest.mark.parametrize("outcome", list(R2_ROWS))
def test_r2_every_row_on_both_co_primaries(metric, outcome):
    member = member_at(Z_FOR[outcome], metric)
    assert member["outcome"] == outcome
    reading = U.read_r2(member, metric)
    label, sentence = R2_ROWS[outcome]
    assert reading["label"] == label
    assert reading["sentence"] == sentence.format(m=U.METRIC_NAME[metric])
    if outcome == "NULL":
        # CI and X₄ quoted as an exclusion, never as an absence.
        assert "EXCLUSION, never as an absence" in reading["note"]
        assert f"X₄ = {member['exclusion_x']:.4f}" in reading["note"]
        assert f"{member['ci_sidak'][0]:+.4f}" in reading["note"]
    if outcome == "REJECTS_POS":
        assert "BESIDE Phase 6's T = 1000 null" in reading["note"]
        assert 'Never "at convergence"' in reading["note"]


def test_r2_reads_gamma4_and_r3_reads_gamma(world):
    """A rejection planted on Γ₄ moves R2; one planted on Γ does not."""
    z = {("gamma4", "completion"): 3.0, ("gamma", "completion"): 0.2}
    an = look(world(final=levels_for(z)))[0]["analysis"]
    assert an["r2"]["completion"]["label"] == "COMPOSITION_RAISES"
    assert an["r3"]["completion"]["label"] == "NULL_EXCLUSION"
    assert an["r2"]["survival_rate"]["label"] == "NULL_EXCLUSION"


R3_SURVIVAL_ROWS = [
    # (z of Γ, z of Γ₄, label, sentence)
    (
        3.0,
        0.5,
        "PERSISTS_DOES_NOT_SURVIVE",
        "The Phase-6 gain persists at T = 3000 and again does not survive the "
        "inert-share correction.",
    ),
    (
        3.0,
        -0.5,
        "PERSISTS_DOES_NOT_SURVIVE",
        "The Phase-6 gain persists at T = 3000 and again does not survive the "
        "inert-share correction.",
    ),
    (
        3.0,
        -3.0,
        "PERSISTS_DOES_NOT_SURVIVE",
        "The Phase-6 gain persists at T = 3000 and again does not survive the "
        "inert-share correction.",
    ),
    (
        3.0,
        3.0,
        "PERSISTS_AND_SURVIVES",
        "The gain persists, and at T = 3000 it survives the correction.",
    ),
    (
        1.0,
        0.5,
        "NOT_DETECTABLE",
        "The Phase-6 survival difference is not detectable at T = 3000.",
    ),
    (
        1.0,
        3.0,
        "NOT_DETECTABLE",
        "The Phase-6 survival difference is not detectable at T = 3000.",
    ),
    (
        -1.0,
        -3.0,
        "NOT_DETECTABLE",
        "The Phase-6 survival difference is not detectable at T = 3000.",
    ),
    (-3.0, 0.5, "REVERSAL", "Reported as a reversal between budgets."),
    (-3.0, 3.0, "REVERSAL", "Reported as a reversal between budgets."),
    (-3.0, -3.0, "REVERSAL", "Reported as a reversal between budgets."),
]


@pytest.mark.parametrize(("z_gamma", "z_gamma4", "label", "sentence"), R3_SURVIVAL_ROWS)
def test_r3_every_row_on_survival(z_gamma, z_gamma4, label, sentence):
    gamma, gamma4 = member_at(z_gamma), member_at(z_gamma4)
    reading = U.read_r3(gamma, gamma4, "survival_rate")
    assert reading["label"] == label
    assert reading["sentence"] == sentence
    if label == "PERSISTS_DOES_NOT_SURVIVE":
        # The qualifier travels with the row, and the row says which half of
        # "CI includes 0, or opposite sign" applied.
        assert "no composition wording without it" in reading["note"]
        which = "opposite sign" if gamma4["reject"] else "CI includes 0"
        assert which in reading["note"]
    if label == "PERSISTS_AND_SURVIVES":
        assert 'R2\'s "rejects +" row applies' in reading["note"]
        assert U.read_r2(gamma4, "survival_rate")["label"] == "COMPOSITION_RAISES"
    if label == "NOT_DETECTABLE":
        assert f"X = {gamma['exclusion_x']:.4f}" in reading["note"]
        assert "EXCLUSION" in reading["note"]
    if label == "REVERSAL":
        assert (
            "RES-2" in reading["note"]
            and "each with its budget named" in (reading["note"])
        )


def test_r3_rows_one_and_two_split_on_the_sidak_interval():
    """ "CI includes 0" is exactly "does not reject": the two rows are
    complementary, with nothing between them."""
    gamma = member_at(3.0)
    inside = member_at(U.Z_ALPHA - 0.01)
    outside = member_at(U.Z_ALPHA + 0.01)
    assert inside["ci_sidak"][0] < 0.0 < inside["ci_sidak"][1]
    assert outside["ci_sidak"][0] > 0.0
    assert (
        U.read_r3(gamma, inside, "survival_rate")["label"]
        == "PERSISTS_DOES_NOT_SURVIVE"
    )
    assert U.read_r3(gamma, outside, "survival_rate")["label"] == (
        "PERSISTS_AND_SURVIVES"
    )


@pytest.mark.parametrize(
    ("z_gamma", "label", "sentence"),
    [
        (1.0, "NULL_EXCLUSION", "No Γ effect on completion is detectable at T = 3000."),
        (3.0, "REJECTS_POS", "JOINT's completion is higher than ISO's at T = 3000."),
        (-3.0, "REJECTS_NEG", "JOINT's completion is lower than ISO's at T = 3000."),
    ],
)
@pytest.mark.parametrize("z_gamma4", [0.5, 3.0, -3.0])
def test_r3_completion_is_read_as_r2_reads_gamma4(z_gamma, label, sentence, z_gamma4):
    """Phase 6's Γ on completion was a null, so the Phase-6-sign rows do not
    apply, whatever Γ₄ does."""
    gamma = member_at(z_gamma, "completion")
    reading = U.read_r3(gamma, member_at(z_gamma4, "completion"), "completion")
    assert reading["label"] == label and reading["sentence"] == sentence
    assert "was a null (RES-1)" in reading["note"]
    assert "not a registered sentence" in reading["note"]
    # R2's wording belongs to Γ₄; none of it is put on Γ.
    assert "matched active share" not in reading["sentence"]
    assert "Phase-6 gain" not in reading["sentence"]
    if label == "NULL_EXCLUSION":
        assert f"X = {gamma['exclusion_x']:.4f}" in reading["note"]
        assert "EXCLUSION, never as an absence" in reading["note"]


def test_phase6_sign_rows_apply_exactly_where_phase6_rejected():
    assert P7.P6_GAMMA_REJECTED == {
        "completion": (False, "RES-1"),
        "survival_rate": (True, "RES-2"),
    }
    assert P7.P6_POINT_ESTIMATES[("gamma", "survival_rate")][0] > 0  # the sign R3 uses


@pytest.mark.parametrize(
    ("z_completion", "z_survival", "label", "null_metric"),
    [
        (0.5, 3.5, "ASYMMETRY_PERMITTED", "completion"),
        (0.5, 2.9, "NO_ASYMMETRY_CLAIM", "completion"),
        (-0.5, -3.5, "ASYMMETRY_PERMITTED", "completion"),
        (3.5, -0.5, "ASYMMETRY_PERMITTED", "survival_rate"),
        (2.9, 0.5, "NO_ASYMMETRY_CLAIM", "survival_rate"),
        (2.0, 4.5, "ASYMMETRY_PERMITTED", "completion"),
        (2.0, 4.48, "NO_ASYMMETRY_CLAIM", "completion"),
    ],
)
def test_r4_falsifier_passes_and_fails(z_completion, z_survival, label, null_metric):
    """|z_null| + z_α < |z_reject|, whichever co-primary is the one that moves."""
    members = {
        "completion": member_at(z_completion, "completion"),
        "survival_rate": member_at(z_survival, "survival_rate"),
    }
    reading = U.read_r4(members)
    z_null = z_completion if null_metric == "completion" else z_survival
    z_reject = z_survival if null_metric == "completion" else z_completion
    assert reading["applicable"] is True
    assert reading["null_metric"] == null_metric
    assert reading["lhs"] == pytest.approx(abs(z_null) + 2.4909151, abs=1e-6)
    assert reading["rhs"] == pytest.approx(abs(z_reject), abs=1e-8)
    assert reading["passes"] is (abs(z_null) + 2.4909151 < abs(z_reject))
    assert reading["label"] == label


@pytest.mark.parametrize(
    ("z_completion", "z_survival", "why"),
    [(3.0, 3.0, "both"), (3.0, -3.0, "both"), (1.0, -1.0, "neither")],
)
def test_r4_is_not_at_issue_unless_exactly_one_co_primary_rejects(
    z_completion, z_survival, why
):
    reading = U.read_r4(
        {
            "completion": member_at(z_completion, "completion"),
            "survival_rate": member_at(z_survival, "survival_rate"),
        }
    )
    assert reading["applicable"] is False and reading["label"] == "NOT_APPLICABLE"
    assert reading["why"].startswith(why)


def test_r4_is_applied_per_contrast_and_withholds_the_asymmetry_wording(world):
    """Γ₄: survival rejects far enough for the falsifier. Γ: it does not."""
    z = {
        ("gamma4", "completion"): 0.3,
        ("gamma4", "survival_rate"): 3.6,
        ("gamma", "completion"): -1.1,
        ("gamma", "survival_rate"): 3.4,
    }
    res, text = look(world(final=levels_for(z)))
    r4 = res["analysis"]["r4"]
    assert r4["gamma4"]["label"] == "ASYMMETRY_PERMITTED"
    assert r4["gamma"]["label"] == "NO_ASYMMETRY_CLAIM"
    assert r4["gamma"]["lhs"] == pytest.approx(1.1 + U.Z_ALPHA, abs=1e-6)
    assert (
        "A statement that survival moves while completion does not is permitted" in text
    )
    assert "Each metric is reported separately and no asymmetry is claimed." in text


def test_r5_reads_the_registered_eleven_final_half_points(base):
    assert P7.P7_GAMMA_T_STEPS == tuple(range(1500, 3001, 150))
    assert len(P7.P7_GAMMA_T_STEPS) == 11
    for name, per in base.an["r5"].items():
        for metric, r in per.items():
            assert [p["t"] for p in r["points"]] == list(P7.P7_GAMMA_T_STEPS)
            # t = T is the grid's own eval: the family estimate itself.
            member = base.an["family"][name][metric]
            assert r["points"][-1]["estimate"] == member["estimate"]
            assert r["points"][-1]["sd"] == member["sd"]
    assert "t = 1500 … 3000 (11 points)" in base.text


@pytest.mark.parametrize(
    ("zs", "label"),
    [
        ([0.5] * 11, "BUDGET_ROBUST"),
        ([-0.5] * 11, "BUDGET_ROBUST"),
        ([0.5] * 5 + [-0.1] + [0.5] * 5, "UNSTABLE"),
        ([-0.2] + [0.5] * 10, "UNSTABLE"),
        ([0.5] * 10 + [-0.2], "UNSTABLE"),
        ([0.5] * 5 + [0.0] + [0.5] * 5, "UNSTABLE"),  # "one NONZERO sign"
        ([0.0] * 11, "UNSTABLE"),
    ],
)
def test_r5_is_robust_iff_all_points_share_one_nonzero_sign(zs, label):
    points = points_at(zs)
    reading = U.read_r5(points, member_at(zs[-1]))
    assert reading["label"] == label
    assert reading["stable"] is (label == "BUDGET_ROBUST")
    want = ["+" if z > 0 else "-" if z < 0 else "0" for z in zs]
    assert reading["signs"] == want
    assert reading["t_disagreeing"] == [
        t for t, s in zip(P7.P7_GAMMA_T_STEPS, want, strict=True) if s != want[-1]
    ]


def test_r5_reads_signs_only_never_magnitudes_or_intervals():
    """Eleven tiny estimates of one sign are robust; ten large ones and a tiny
    flip are not. No CI and no fraction threshold enters the rule."""
    assert U.read_r5(points_at([0.01] * 11), member_at(0.01))["stable"] is True
    flip = [5.0] * 10 + [-0.01]
    assert U.read_r5(points_at(flip), member_at(-0.01))["stable"] is False


def test_r5_null_with_flips_reads_unstable_with_the_null_caveat():
    zs = [0.4, -0.3, 0.2, -0.5, 0.6, 0.1, -0.2, 0.3, 0.5, -0.1, 0.7]
    null_member = member_at(zs[-1])
    assert null_member["reject"] is False
    reading = U.read_r5(points_at(zs), null_member)
    assert reading["label"] == "UNSTABLE" and reading["null_caveat"] is True
    # The same flips on a member that REJECTS at T are a finding, not a caveat.
    zs_reject = zs[:-1] + [3.0]
    rejecting = U.read_r5(points_at(zs_reject), member_at(3.0))
    assert rejecting["label"] == "UNSTABLE" and rejecting["null_caveat"] is False
    # A stable sign carries no caveat, whether or not the member rejects.
    assert U.read_r5(points_at([0.5] * 11), member_at(0.5))["null_caveat"] is False


def test_r5_refuses_any_other_set_of_steps():
    with pytest.raises(U.Refusal, match="registered"):
        U.read_r5(points_at([0.5] * 11)[:-1], member_at(0.5))


def test_r5_end_to_end_reads_the_checkpoint_evals(world):
    """Γ₄ survival: a null at T whose sign flips at two checkpoints. Γ
    survival: rejects at T with one sign throughout. Read from the evalu_*
    files of each step."""
    final = levels_for()
    flipped = levels_for({("gamma4", "survival_rate"): 0.8})
    res, text = look(world(final=final, by_step={1800: flipped, 2400: flipped}))
    r5 = res["analysis"]["r5"]
    g4 = r5["gamma4"]["survival_rate"]
    assert g4["label"] == "UNSTABLE" and g4["null_caveat"] is True
    assert g4["t_disagreeing"] == [1800, 2400]
    assert [p["sign"] for p in g4["points"]].count("+") == 2
    at_1800 = next(p for p in g4["points"] if p["t"] == 1800)
    assert at_1800["estimate"] == pytest.approx(
        0.8 * SD_GAMMA["survival_rate"], abs=1e-12
    )
    g = r5["gamma"]["survival_rate"]
    assert g["label"] == "BUDGET_ROBUST" and g["member_rejects"] is True
    assert "### Γ₄ survival: UNSTABLE" in text
    assert "### Γ survival: BUDGET_ROBUST" in text
    assert "signs − − + − − − + − − − −" in text
    assert text.count("this reading is what a null produces, not a finding") == 1
    # A null member with a stable sign: the rule is reported as registered,
    # and the report says a stable sign is not a rejection.
    assert r5["gamma4"]["completion"]["label"] == "BUDGET_ROBUST"
    assert "a stable sign is not a rejection" in text


# ======================================================================
# Section 4: the descriptive blocks decide nothing
# ======================================================================


def _no_convergence_claim(text: str) -> None:
    for negation in (
        'never "at convergence"',
        'Never "at convergence"',
        "NOT a convergence claim",
    ):
        text = text.replace(negation, "")
    assert "convergence" not in text.lower()


def test_d1_replication_at_t1000_and_its_reading_rule(world):
    """ "Consistent with Phase 6" iff the Phase-6 point estimate lies inside
    the new 95 % CI. Planted on both sides of that line."""
    p6 = {key: point for key, (point, _row) in P7.P6_POINT_ESTIMATES.items()}
    half = {m: Z95 * SD_GAMMA[m] for m in P7.P7_METRICS}
    offsets = {
        ("gamma", "survival_rate"): 0.5,
        ("gamma4", "survival_rate"): 1.3,
        ("gamma", "completion"): -0.9,
        ("gamma4", "completion"): 0.2,
    }
    planted = {key: p6[key] + f * half[key[1]] for key, f in offsets.items()}
    levels = {arm: dict(BASE) for arm in P7.P7_ARMS}
    for (name, metric), estimate in planted.items():
        levels[CONTROL[name]][metric] = BASE[metric] - estimate
    for metric in P7.P7_METRICS:
        planted[("b_hat", metric)] = (
            planted[("gamma", metric)] - planted[("gamma4", metric)]
        )
    res, text = look(world(by_step={P7.P7_D1_STEP: levels}))
    d1 = res["analysis"]["descriptive"]["d1"]
    assert set(d1) == {"gamma4", "gamma", "b_hat"}
    readings = set()
    for (name, metric), estimate in planted.items():
        block = d1[name][metric]
        assert block["estimate"] == pytest.approx(estimate, abs=1e-12)
        assert block["ci_descriptive"] == pytest.approx(
            [estimate - half[metric], estimate + half[metric]], abs=1e-9
        )
        assert (block["phase6_point"], block["ledger_row"]) == (
            P7.P6_POINT_ESTIMATES[(name, metric)]
        )
        want = abs(estimate - p6[(name, metric)]) <= half[metric]
        assert block["consistent"] is want
        readings.add(want)
    assert readings == {True, False}
    assert d1["gamma"]["survival_rate"]["consistent"] is True
    assert d1["gamma4"]["survival_rate"]["consistent"] is False
    # The family at T is untouched by what t = 1000 holds.
    assert res["analysis"]["family"]["gamma"]["survival_rate"]["z"] == pytest.approx(
        3.4, abs=1e-8
    )
    assert "+0.0096 (RES-2) | consistent with Phase 6 |" in text
    assert "-0.0003 (RES-6) | NOT consistent with Phase 6 |" in text
    assert "a different rented unit of the same card model" in text
    assert "k = 40 resolves completion poorly" in text


def test_d2_reads_the_t2000_checkpoint_evals(world):
    z = {("gamma", "survival_rate"): 2.2, ("gamma4", "completion"): -1.7}
    res, _ = look(world(by_step={P7.P7_D2_STEP: levels_for(z)}))
    d2 = res["analysis"]["descriptive"]["d2"]
    assert set(d2) == {"gamma4", "gamma"}
    planted = {**DEFAULT_Z, **z}
    for name, per in d2.items():
        assert set(per) == set(P7.P7_METRICS)
        for metric, block in per.items():
            assert block["estimate"] == pytest.approx(
                planted[(name, metric)] * SD_GAMMA[metric], abs=1e-12
            )


def test_d3_b_hat_is_gamma_minus_gamma4_and_is_not_in_the_family(base):
    d3 = base.an["descriptive"]["d3"]
    family = base.an["family"]
    assert P7.P7_B_HAT == ("b_hat", "iso4", "iso")
    assert "b_hat" not in family and ("b_hat", "completion") not in P7.P7_FAMILY
    for metric in P7.P7_METRICS:
        want = (
            family["gamma"][metric]["estimate"] - family["gamma4"][metric]["estimate"]
        )
        assert d3[metric]["estimate"] == pytest.approx(want, abs=1e-12)
        z = DEFAULT_Z[("gamma", metric)] - DEFAULT_Z[("gamma4", metric)]
        assert d3[metric]["estimate"] == pytest.approx(z * SD_GAMMA[metric], abs=1e-12)
    # R7: no magnitude threshold on B-hat, now or later.
    assert "no magnitude threshold is applied to B̂" in base.text
    assert "B̂ = ISO-4 − ISO at T = 3000 (descriptive; no threshold)" in base.text


def test_d4_return_and_fire_deaths_for_both_contrasts(base):
    d4 = base.an["descriptive"]["d4"]
    assert set(d4) == {"gamma4", "gamma"}
    for name, per in d4.items():
        assert tuple(per) == ("episode_return", "deaths_fire") == P7.P7_D4_METRICS
        for metric, block in per.items():
            assert block["estimate"] == pytest.approx(
                DEFAULT_Z[(name, metric)] * SD_GAMMA[metric], abs=1e-10
            )
    # z = -3.0 is planted on Γ fire deaths: outside the family it is a number,
    # never a rejection.
    assert d4["gamma"]["deaths_fire"]["z"] == pytest.approx(-3.0, abs=1e-8)
    assert "REJECT" not in base.text.split("## Descriptive blocks")[1]


def test_d5_learning_curves_are_seed_mean_and_seed_sd_per_bin(base):
    d5 = base.an["descriptive"]["d5"]
    seed_sd = CURVE_SPREAD * math.sqrt(K / (K - 1))
    for metric in P7.P7_METRICS:
        for arm in P7.P7_ARMS:
            rows = d5[metric][arm]
            assert [r["update"] for r in rows] == list(range(100, T + 1, 100))
            for r in rows:
                want = CURVE_BASE[arm][metric] + CURVE_STEP * r["update"] / 100
                assert r["mean"] == pytest.approx(want, abs=1e-12)
                assert r["seed_sd"] == pytest.approx(seed_sd, rel=1e-9)
                assert r["n_seeds"] == K
    iso = CURVE_BASE["iso"]["completion"] + CURVE_STEP * 5
    assert f"| 500 | {iso:.4f} ± {seed_sd:.4f} |" in base.text
    table = base.text.split("### D5")[1].split("### D6")[0]
    printed = re.findall(r"^\| (\d+) \|", table, re.M)
    assert printed == [str(u) for u in range(500, T + 1, 500)] * 2
    assert "training logs (training mixture, sampled actions)" in table


def test_d6_per_arm_means_with_headroom_and_no_ceiling_threshold(base):
    d6 = base.an["descriptive"]["d6"]
    levels = levels_for()
    for arm in P7.P7_ARMS:
        for metric in P7.P7_METRICS:
            block = d6[arm][metric]
            assert block["mean"] == pytest.approx(levels[arm][metric], abs=1e-12)
            assert block["headroom"] == pytest.approx(
                1 - levels[arm][metric], abs=1e-12
            )
            assert block["seed_sd"] == pytest.approx(SD[metric], rel=1e-9)
            assert set(block) == {"mean", "seed_sd", "headroom"}
    assert "with headroom (descriptive; no ceiling threshold)" in base.text


def test_d7_second_draw_is_read_beside_the_first_and_corrects_nothing(world, base):
    z2 = {("gamma", "survival_rate"): 2.0, ("gamma4", "survival_rate"): 0.3}
    res, text = look(world(second=levels_for(z2)))
    d7 = res["analysis"]["descriptive"]["d7"]
    planted = {**DEFAULT_Z, **z2}
    for name, per in d7.items():
        for metric, block in per.items():
            first = res["analysis"]["family"][name][metric]
            second = planted[(name, metric)] * SD_GAMMA[metric]
            assert block["estimate"] == pytest.approx(second, abs=1e-12)
            assert block["first_draw_estimate"] == first["estimate"]
            assert block["second_minus_first"] == pytest.approx(
                second - first["estimate"], abs=1e-12
            )
    # Every decision is read on the first draw: Γ survival still rejects, as
    # it does without the second draw, though the second draw alone would not.
    assert abs(d7["gamma"]["survival_rate"]["z"]) < U.Z_ALPHA
    assert res["analysis"]["family"] == base.an["family"]
    assert res["analysis"]["r3"] == base.an["r3"]
    assert "eval seed 1 × 512 episodes; descriptive" in text
    assert "every decision above is read on the first draw" in text


def test_descriptive_blocks_carry_no_decision_and_say_so(base):
    desc = base.an["descriptive"]
    blocks = [
        c
        for key in ("d1", "d2", "d4", "d7")
        for per in desc[key].values()
        for c in per.values()
    ]
    blocks += list(desc["d3"].values())
    blocks += [
        p for per in base.an["r5"].values() for r in per.values() for p in r["points"]
    ]
    assert len(blocks) == 6 + 4 + 4 + 4 + 2 + 44
    for block in blocks:
        assert not (DECISION_KEYS & set(block)), sorted(DECISION_KEYS & set(block))
        low, high = block["ci_descriptive"]
        # 95 %, not family-corrected: narrower than the Šidák interval.
        assert (high - low) / 2 == pytest.approx(Z95 * block["sd"], rel=1e-9)
    assert P7.P7_DESCRIPTIVE_LEVEL == 0.95  # design section 4
    assert Z95 == pytest.approx(1.959964, abs=1e-6) and Z95 < U.Z_ALPHA
    assert pytest.approx(Z95, abs=1e-12) == U.Z_DESC
    headers = re.findall(r"^### (D\d): (.*)$", base.text, re.M)
    assert [h[0] for h in headers] == [f"D{i}" for i in range(1, 8)]
    for _block, title in headers:
        assert "descriptive" in title
    assert "## Descriptive blocks: out of family, they decide nothing" in base.text
    assert "95 % intervals, NOT family-corrected." in base.text
    # The family table is the only place a decision is printed.
    family_part, rest = base.text.split("## R2:")
    assert family_part.count("REJECTS +") == 1 and "REJECTS" not in rest


def test_beat_reproducibility_is_seed_sd_over_the_artifacts_own_floor(base):
    """F5: per arm and metric, and each member against the floor-basis sd of
    its own contrast."""
    beat = base.an["beat_reproducibility"]
    for arm in P7.P7_ARMS:
        for metric in P7.P7_METRICS:
            block = beat["arms"][arm][metric]
            assert block["floor_sd"] == pytest.approx(FLOOR_SD[arm][metric], rel=1e-9)
            assert block["seed_sd"] == pytest.approx(SD[metric], rel=1e-9)
            assert block["ratio"] == pytest.approx(
                SD[metric] / FLOOR_SD[arm][metric], rel=1e-9
            )
    for name, treatment, control in P7.P7_CONTRASTS:
        for metric in P7.P7_METRICS:
            basis = math.sqrt(
                (FLOOR_SD[treatment][metric] ** 2 + FLOOR_SD[control][metric] ** 2) / K
            )
            block = beat["members"][name][metric]
            assert block["floor_basis_sd"] == pytest.approx(basis, rel=1e-9)
            assert block["estimate_over_floor_sd"] == pytest.approx(
                abs(DEFAULT_Z[(name, metric)]) * SD_GAMMA[metric] / basis, rel=1e-8
            )
    assert "The floors are the hurdle, not the test variance." in base.text
    assert "estimator noise at 8 reps, not a finding" in base.text
    # The floors grade nothing here: the family sd is the seed dispersion.
    member = base.an["family"]["gamma"]["survival_rate"]
    assert member["sd"] == pytest.approx(SD_GAMMA["survival_rate"], rel=1e-9)


# ======================================================================
# What the report says about itself
# ======================================================================


def test_report_states_the_design_it_applies(base):
    for phrase in (
        "Šidák m = 4, z_α = 2.4909",
        "k = 40 seeds per arm (101–140, the same integers in every arm)",
        "UNPAIRED",
        "CONDITIONAL on the common eval draw (eval seed 0 × 512 episodes at θ*)",
        'T = 3000 is a second fixed budget; never "at convergence"',
        "A negative estimate that does not reject is a null (R1)",
        "(z_α + z_0.8)·sd = 3.3325·sd is an exclusion bound, never an absence",
        "targets (completion 0.03, survival 0.0096)",
        "reported, never re-engineered",
    ):
        assert phrase in base.text, phrase
    assert base.res["constants"]["gamma_t_steps"] == list(P7.P7_GAMMA_T_STEPS)


def test_report_says_what_the_instrument_is_blind_to(base):
    blind = base.text.split("## What this instrument is blind to")[1]
    for item in (
        "**Arm-symmetric effects.**",
        "**The eval draw.**",
        "**Ceiling compression.**",
        "**NOT a convergence claim.**",
        "**Recorded is not graded.**",
        "**D1 is cross-unit and cross-phase.**",
    ):
        assert item in blind, item
    assert "silence about it is not evidence of its absence" in blind
    assert "bounds absolute points, not the share of remaining headroom" in blind


def test_report_never_claims_convergence(base, world):
    _no_convergence_claim(base.text)
    z = {("gamma4", "completion"): 3.0, ("gamma4", "survival_rate"): 3.6}
    res, text = look(world(final=levels_for(z)))
    assert res["analysis"]["r2"]["completion"]["label"] == "COMPOSITION_RAISES"
    assert text.count('Never "at convergence"') == 2
    _no_convergence_claim(text)


# ======================================================================
# R6: nothing in Phase 6 is read or relabelled
# ======================================================================


def test_phase6_numbers_are_constants_with_their_ledger_rows(base):
    keys = {(n, m) for n, _t, _c in U.ALL_CONTRASTS for m in P7.P7_METRICS}
    assert set(P7.P6_POINT_ESTIMATES) == keys
    for point, row in P7.P6_POINT_ESTIMATES.values():
        assert isinstance(point, float) and re.fullmatch(r"RES-\d+", row)
    # The survival target IS the Phase-6 Γ survival estimate (design F3).
    assert P7.P6_POINT_ESTIMATES[("gamma", "survival_rate")][0] == P7.P7_TARGET_SURVIVAL
    for metric in P7.P7_METRICS:
        gamma, gamma4, b_hat = (
            P7.P6_POINT_ESTIMATES[(name, metric)][0]
            for name in ("gamma", "gamma4", "b_hat")
        )
        assert abs(gamma - gamma4 - b_hat) <= 1.5e-4  # B-hat = Γ − Γ₄, to rounding
    recorded = base.res["constants"]["phase6_points"]
    assert recorded["gamma/survival_rate"] == {"point": 0.0096, "ledger_row": "RES-2"}
    assert len(recorded) == 6
    assert "Phase 7 relabels nothing in Phase 6." in base.text
    assert "No Phase-6 artifact was opened" in base.text


def test_phase6_constants_agree_with_the_numbers_ledger():
    if not LEDGER.is_file():
        pytest.skip("paper/ is not shipped to the GPU box")
    import unicodedata

    def nfc(s: str) -> str:
        return unicodedata.normalize("NFC", s)

    rows = {}
    for line in LEDGER.read_text().splitlines():
        m = re.match(r"\| (RES-\d+) \| ([^|]*) \|", line)
        if m:
            rows[m.group(1)] = nfc(m.group(2))
    for (name, metric), (point, row) in P7.P6_POINT_ESTIMATES.items():
        shown = ("+" if point > 0 else "−") + f"{abs(point):.4f}"
        assert rows[row].startswith(nfc(U.CONTRAST_NAME[name]) + " "), (name, row)
        assert f"{U.METRIC_NAME[metric]} {shown}" in rows[row], (name, metric, row)
    z_phase6 = P7.sidak_z(m=2)  # the Phase-6 family, m = 2
    for metric, (rejected, row) in P7.P6_GAMMA_REJECTED.items():
        z = re.search(r"z [+−](\d+\.\d+)", rows[row])
        assert rows[row].startswith(f"Γ {U.METRIC_NAME[metric]} ")
        assert (float(z.group(1)) > z_phase6) is rejected


def test_instrument_imports_nothing_from_phase6():
    tree = ast.parse(SRC.read_text())
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported |= {f"{node.module}.{alias.name}" for alias in node.names}
    assert {name for name in imported if name.startswith("che")} == {
        "che.scripts.p7_constants",
        "che.scripts.p7_floor_report",
    }
    probe = "import sys, che.scripts.p7_unblind; print(sorted(sys.modules))"
    r = subprocess.run(
        [sys.executable, "-c", probe], cwd=REPO_ROOT, capture_output=True, text=True
    )
    assert r.returncode == 0, r.stderr
    loaded = ast.literal_eval(r.stdout.strip())
    assert "che.scripts.p7_unblind" in loaded
    assert not [m for m in loaded if re.search(r"p6_|m62|jax", m)]
    # No path into any results directory but Phase 7's, and no Phase-6 file.
    src = SRC.read_text()
    assert "results/phase" not in src.replace("results/phase7", "")
    assert not re.search(r"phase6[/.]|p6_|m62", src)


def test_the_look_opens_nothing_outside_its_two_artifacts(world, monkeypatch):
    """R6, mechanically: every file the look opens is under the synthetic
    world, except the pinned science-tree list it checks the stamps against."""
    w = world()
    seen: set[Path] = set()
    real_open = Path.open

    def spy(self, *args, **kwargs):
        seen.add(Path(self).resolve())
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", spy)
    look(w)
    root = w.root.resolve()
    assert (w.grid / U.GRID_STAMP).resolve() in seen  # the spy sees the reads
    assert (w.grid / "eval_joint_s140.json").resolve() in seen
    outside = sorted(p for p in seen if root not in p.parents)
    assert outside == [FR.SCIENCE_TREE_FILE.resolve()]


def test_exactly_one_function_reads_an_eval():
    tree = ast.parse(SRC.read_text())
    owners = [
        fn.name
        for fn in ast.walk(tree)
        if isinstance(fn, ast.FunctionDef)
        and any(
            isinstance(n, ast.Constant) and n.value == "metrics" for n in ast.walk(fn)
        )
    ]
    assert owners == ["read_eval"]


def test_module_carries_no_registered_number_of_its_own():
    """Every design number reaches the instrument through p7_constants.py."""
    tree = ast.parse(SRC.read_text())
    found = {
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant)
        and isinstance(n.value, int | float)
        and not isinstance(n.value, bool)
    }
    registered = {
        P7.T_P7,
        P7.K_P7,
        P7.P7_N_EVAL,
        P7.P7_SEED_FIRST,
        P7.P7_SEED_LAST,
        P7.P7_ALPHA_FAMILY,
        P7.P7_MDE_POWER,
        P7.P7_TARGET_SURVIVAL,
        P7.P7_TARGET_COMPLETION,
        P7.P7_POWER_STOP,
        P7.P7_GAMMA_T_POINTS,
        P7.P7_D1_STEP,
        P7.P7_D2_STEP,
        P7.P7_RETENTION,
        P7.P7_FLOOR_REPS,
        P7.P7_DESCRIPTIVE_LEVEL,
        *P7.P7_GAMMA_T_STEPS,
        *(point for point, _row in P7.P6_POINT_ESTIMATES.values()),
    }
    assert not (found & registered), sorted(found & registered)


# ======================================================================
# The refusals
# ======================================================================


def test_registered_grid_stamp_is_the_constants_field_by_field():
    assert U.registered_grid_stamp() == {
        "phase": "7",
        "mode": "real",
        "updates": "3000",
        "runs": "120",
        "seeds": " ".join(str(s) for s in range(101, 141)),
        "arms": (
            "iso:che/configs/p7_iso_t3000.yaml joint:che/configs/p7_joint_t3000.yaml "
            "iso4:che/configs/p7_iso4_t3000.yaml"
        ),
        "n_eval": "512",
        "eval_seed": "0",
        "eval_seed_2": "1",
        "eval_config": "che/configs/theta_star_holdout.yaml",
        "eval_steps": "1000 1500 1650 1800 1950 2000 2100 2250 2400 2550 2700 2850",
    }


_SCRIPT_KNOBS = (
    "SMOKE",
    "DRY_RUN",
    "STOP_AFTER_GUARDS",
    "OUT",
    "UPDATES",
    "REPS",
    "FLOOR_SEED",
    "SEEDS",
    "ARMS",
    "EVAL_STEPS",
    "N_EVAL",
    "EVAL_SEED",
    "EVAL_SEED_2",
    "THETA_STAR",
    "OWED_TESTS",
    "SMOKE_CONFIG",
    "GIT_COMMIT",
    "KEEP_CKPT_DIRS",
    "MIN_FREE_GB",
    "MAX_CONSECUTIVE_FAILURES",
    "MAX_RUNS",
)


def test_the_stamp_the_real_grid_job_writes_is_the_one_required(tmp_path):
    """run_p7_grid.sh in real mode, as far as its stamp: what it writes is
    exactly what this instrument accepts. Nothing is trained."""
    env = {k: v for k, v in os.environ.items() if k not in _SCRIPT_KNOBS}
    env.update(OUT=str(tmp_path / "grid"), STOP_AFTER_GUARDS="1", GIT_COMMIT=PIN)
    r = subprocess.run(
        ["bash", str(GRID_SCRIPT)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env=env,
    )
    assert r.returncode == 0, r.stderr
    stamp = U._read_fields(tmp_path / "grid" / U.GRID_STAMP, "no stamp")
    U.check_grid_stamp(stamp)
    want = U.registered_grid_stamp()
    assert {key: stamp[key] for key in want} == want
    assert sorted(p.name for p in (tmp_path / "grid").iterdir()) == [U.GRID_STAMP]


def _rewrite(path: Path, text: str) -> None:
    """Replace a file that may be a hard link without touching its twin."""
    path.unlink()
    path.write_text(text)


def _stamp(w, **changes) -> None:
    _edit_fields(w.grid / U.GRID_STAMP, **changes)


def _floor_report(w, change) -> None:
    _edit_json(w.floors / FR.REPORT_JSON, change)


def _sha_lines(w) -> list[str]:
    return (w.grid / "SHA256_CKPT.txt").read_text().splitlines()


def _set_sha(w, lines: list[str]) -> None:
    (w.grid / "SHA256_CKPT.txt").write_text("\n".join(lines) + "\n")


def _eval_field(w, stem: str, **changes) -> None:
    _edit_json(w.grid / f"{stem}.json", lambda d: d.update(changes))


def _metric(w, stem: str, metric: str, value) -> None:
    def change(d):
        if value is None:
            del d["metrics"][metric]
        else:
            d["metrics"][metric]["mean"] = value

    _edit_json(w.grid / f"{stem}.json", change)


def _truncate_log(w, tag: str) -> None:
    path = w.grid / f"{tag}.jsonl"
    rows = path.read_text().splitlines()
    _rewrite(path, "\n".join(rows[:-1]) + "\n")


OTHER_SHA = "0" * 64
REFUSALS = {
    # ---- the freeze (design S6)
    "no freeze record": (lambda w, t: w.freeze.unlink(), "has not been frozen"),
    "head is not the frozen commit": (
        lambda w, t: t.update(head="d" * 40),
        "the frozen analysis commit is " + HEAD,
    ),
    "a tracked file is modified": (
        lambda w, t: t.update(dirty=[" M che/scripts/p7_unblind.py"]),
        "differ from the frozen commit",
    ),
    "freeze record has no attestation": (
        lambda w, t: _edit_fields(w.freeze, attestation=None),
        "has no attestation",
    ),
    "freeze record names a short hash": (
        lambda w, t: _edit_fields(w.freeze, frozen_commit="c" * 7),
        "not a full commit hash",
    ),
    "freeze record of another phase": (
        lambda w, t: _edit_fields(w.freeze, phase="6"),
        "not a Phase-7 freeze record",
    ),
    # ---- the grid stamp against p7_constants.py
    "no grid stamp": (
        lambda w, t: (w.grid / U.GRID_STAMP).unlink(),
        "not a run_p7_grid.sh directory",
    ),
    "stamp: a field is absent": (
        lambda w, t: _stamp(w, eval_seed_2=None),
        "has no eval_seed_2",
    ),
    "stamp: another budget": (lambda w, t: _stamp(w, updates="2000"), "updates is"),
    "stamp: a short grid": (lambda w, t: _stamp(w, runs="117"), "runs is"),
    "stamp: other seeds": (
        lambda w, t: _stamp(w, seeds=" ".join(str(s) for s in range(1, 41))),
        "seeds is",
    ),
    "stamp: other configs": (
        lambda w, t: _stamp(w, arms="iso:a.yaml joint:b.yaml iso4:c.yaml"),
        "arms is",
    ),
    "stamp: fewer episodes": (lambda w, t: _stamp(w, n_eval="256"), "n_eval is"),
    "stamp: another eval draw": (lambda w, t: _stamp(w, eval_seed="3"), "eval_seed is"),
    "stamp: another second draw": (
        lambda w, t: _stamp(w, eval_seed_2="2"),
        "eval_seed_2 is",
    ),
    "stamp: another eval config": (
        lambda w, t: _stamp(w, eval_config="che/configs/joint_high.yaml"),
        "eval_config is",
    ),
    "stamp: other checkpoint steps": (
        lambda w, t: _stamp(w, eval_steps="1500 1650"),
        "eval_steps is",
    ),
    "stamp: another phase": (lambda w, t: _stamp(w, phase="6"), "phase is"),
    "stamp: a smoke artifact": (lambda w, t: _stamp(w, mode="smoke"), "smoke artifact"),
    "stamp: no pinned commit": (
        lambda w, t: _stamp(w, git_commit="UNPINNED-SMOKE"),
        "no pinned commit",
    ),
    "stamp: another science tree": (
        lambda w, t: _stamp(w, tree_che__train="0" * 40),
        "che/train tree is not the pinned science tree",
    ),
    # ---- the grid manifest
    "manifest: an entry is missing": (
        lambda w, t: (w.grid / ".manifest" / "joint_s117.done").unlink(),
        "joint_s117 has no manifest entry",
    ),
    "manifest: an entry is empty": (
        lambda w, t: (w.grid / ".manifest" / "iso_s101.done").write_text(""),
        "iso_s101 has no manifest entry",
    ),
    "manifest: an archive is truncated": (
        lambda w, t: (w.grid / "ckpt_iso4_s140.tar.zst").write_bytes(b"cut"),
        "does not match the hash its run recorded",
    ),
    "manifest: an archive is absent": (
        lambda w, t: (w.grid / "ckpt_iso_s133.tar.zst").unlink(),
        "is missing or empty",
    ),
    "manifest: no aggregate": (
        lambda w, t: (w.grid / "SHA256_CKPT.txt").unlink(),
        "the job did not finish",
    ),
    "manifest: aggregate lacks a run": (
        lambda w, t: _set_sha(w, _sha_lines(w)[:-1]),
        "does not list exactly the 120 expected archives",
    ),
    "manifest: aggregate lists a run too many": (
        lambda w, t: _set_sha(
            w, [*_sha_lines(w), f"{OTHER_SHA}  x/ckpt_iso_s141.tar.zst"]
        ),
        "does not list exactly the 120 expected archives",
    ),
    "manifest: aggregate disagrees with an entry": (
        lambda w, t: _set_sha(
            w, [f"{OTHER_SHA}  {_sha_lines(w)[0].split()[1]}", *_sha_lines(w)[1:]]
        ),
        "disagree",
    ),
    # ---- the floors and their report
    "floors: another stamp": (
        lambda w, t: _edit_fields(w.floors / FR.STAMP_NAME, reps="4"),
        "floors: the stamp does not match the registration",
    ),
    "floors: a smoke artifact": (
        lambda w, t: _edit_fields(
            w.floors / FR.STAMP_NAME, mode="smoke", floor_seed=str(P7.P7_SMOKE_SEED)
        ),
        "floor artifact is a smoke artifact",
    ),
    "floors: an archive is truncated": (
        lambda w, t: (w.floors / "ckpt_joint_rep3.tar.zst").write_bytes(b"cut"),
        "does not match the hash its run recorded",
    ),
    "floors: an eval is missing": (
        lambda w, t: (w.floors / "eval_iso4_rep8.json").unlink(),
        "floors: eval_iso4_rep8.json is missing",
    ),
    "floors: no report": (
        lambda w, t: (w.floors / FR.REPORT_JSON).unlink(),
        "the floor report (design S3) has not been written",
    ),
    "floors: the report is of other floors": (
        lambda w, t: _edit_json(
            w.floors / "eval_joint_rep1.json",
            lambda d: d["metrics"]["survival_rate"].update(mean=0.5),
        ),
        "is not the report of this floor artifact (joint survival_rate differs)",
    ),
    "floors: the report is under other constants": (
        lambda w, t: _floor_report(w, lambda d: d["constants"].update(k=60)),
        "was written under other constants",
    ),
    "floors: the report is a smoke report": (
        lambda w, t: _floor_report(w, lambda d: d.update(mode="smoke")),
        "not the report of a real floor artifact",
    ),
    "floors: the report gives no verdict": (
        lambda w, t: _floor_report(w, lambda d: d.update(verdict="NONE (smoke)")),
        "verdict is 'NONE (smoke)', not PROCEED",
    ),
    # ---- the evals, one by one
    "eval: the final eval is at another step": (
        lambda w, t: _eval_field(w, "eval_iso_s105", ckpt_step=2950),
        "eval_iso_s105.json was evaluated at",
    ),
    "eval: a checkpoint eval is at another step": (
        lambda w, t: _eval_field(w, "evalu_joint_s112_u1650", ckpt_step=1500),
        "evalu_joint_s112_u1650.json was evaluated at",
    ),
    "eval: the second draw is the first draw": (
        lambda w, t: _eval_field(w, "eval2_joint_s110", seed=P7.P7_EVAL_SEED),
        "eval2_joint_s110.json was evaluated at",
    ),
    "eval: fewer episodes": (
        lambda w, t: _eval_field(w, "evalu_iso4_s120_u1000", n_episodes=256),
        "evalu_iso4_s120_u1000.json was evaluated at",
    ),
    "eval: another eval config": (
        lambda w, t: _eval_field(w, "eval_joint_s101", config="che/configs/debug.yaml"),
        "eval_joint_s101.json was evaluated at",
    ),
    "eval: a checkpoint eval is missing": (
        lambda w, t: (w.grid / "evalu_joint_s140_u2000.json").unlink(),
        "evalu_joint_s140_u2000.json is missing",
    ),
    "eval: a second-draw eval is missing": (
        lambda w, t: (w.grid / "eval2_iso_s139.json").unlink(),
        "eval2_iso_s139.json is missing",
    ),
    "eval: a mean is not finite": (
        lambda w, t: _metric(w, "eval_iso4_s107", "completion", float("nan")),
        "eval_iso4_s107.json: completion is not finite",
    ),
    "eval: a metric is absent": (
        lambda w, t: _metric(w, "eval_iso_s102", "deaths_fire", None),
        "eval_iso_s102.json has no deaths_fire",
    ),
    # ---- the training logs
    "log: missing": (
        lambda w, t: (w.grid / "iso_s101.jsonl").unlink(),
        "iso_s101.jsonl is missing",
    ),
    "log: an interrupted run": (
        lambda w, t: _truncate_log(w, "joint_s102"),
        "joint_s102.jsonl logs 2999 updates, not 3000",
    ),
}


@pytest.mark.parametrize("why", list(REFUSALS))
def test_the_look_is_refused(world, tree, why):
    break_it, message = REFUSALS[why]
    w = world()
    break_it(w, tree)
    with pytest.raises(U.Refusal, match=re.escape(message)):
        look(w)
    # A refused look writes nothing: no report, no JSON, no log line.
    assert not w.out.exists()


def test_the_look_needs_the_unblind_flag(world):
    w = world()
    with pytest.raises(U.Refusal, match="--unblind was not given"):
        look(w, unblind=False)
    assert not w.out.exists()


def test_a_floor_report_that_says_stop_refuses_the_look(world):
    """Design F3: the STOP comes before any grid run and k goes back to the
    owner. A grid read under a STOP is outside the registration."""
    sds = {arm: dict(per) for arm, per in FLOOR_SD.items()}
    sds["joint"]["survival_rate"] = sds["iso4"]["survival_rate"] = 0.02
    w = world(floor_kw={"sds": sds, "verdict": FR.EXIT_STOP})
    report = json.loads((w.floors / FR.REPORT_JSON).read_text())
    assert report["verdict"] == "STOP"
    with pytest.raises(U.Refusal, match="verdict is 'STOP', not PROCEED"):
        look(w)
    assert not w.out.exists()


def test_floors_and_grid_from_different_pins_are_reported_not_refused(world):
    """The invariant is the science tree, which both stamps carry. A job
    script re-shipped between the floors and the grid is said, not hidden."""
    w = world()
    _edit_fields(w.floors / FR.STAMP_NAME, git_commit="2" * 40)
    res, text = look(w)
    assert res["artifacts"]["floors_pin"] == "2" * 40
    assert res["artifacts"]["grid_pin"] == PIN
    assert "ran from different pinned commits" in text


# ======================================================================
# The look and the freeze
# ======================================================================


def test_look_writes_the_report_the_json_and_one_log_line(base):
    out = base.w.out
    assert sorted(p.name for p in out.iterdir()) == sorted(
        [U.REPORT_JSON, U.REPORT_MD, U.LOOK_LOG]
    )
    assert (out / U.REPORT_MD).read_text() == base.text
    assert base.saved == json.loads(json.dumps(base.res))
    assert set(base.saved["analysis"]) == {
        "family",
        "r2",
        "r3",
        "r4",
        "r5",
        "descriptive",
        "beat_reproducibility",
        "per_seed",
    }
    assert set(base.saved["analysis"]["descriptive"]) == {f"d{i}" for i in range(1, 8)}
    (line,) = (out / U.LOOK_LOG).read_text().splitlines()
    assert f"look 1  git {HEAD}" in line
    assert "gamma4/survival_rate=NULL" in line
    assert "gamma/survival_rate=REJECTS_POS" in line
    assert base.res["look"] == 1 and base.res["freeze"]["attestation"] == ATTEST
    for shown in (HEAD, PIN, ATTEST, "SYNTH 5090", "- look 1,"):
        assert shown in base.text
    # The default world is the Phase-6 pattern: persists, does not survive.
    assert base.an["r3"]["survival_rate"]["label"] == "PERSISTS_DOES_NOT_SURVIVE"
    assert base.an["r2"]["survival_rate"]["label"] == "NULL_EXCLUSION"
    assert base.an["r4"]["gamma4"]["label"] == "NOT_APPLICABLE"
    assert base.an["r4"]["gamma"]["label"] == "NO_ASYMMETRY_CLAIM"
    per_seed = base.saved["analysis"]["per_seed"]
    assert len(per_seed["joint"]["survival_rate"]) == K


def test_a_second_look_is_a_recorded_second_look(world):
    w = world()
    first, _ = look(w)
    second, text = look(w)
    assert (first["look"], second["look"]) == (1, 2)
    lines = (w.out / U.LOOK_LOG).read_text().splitlines()
    assert len(lines) == 2 and "look 2  git" in lines[1]
    assert "- look 2," in text
    # The reading is a function of the frozen artifact alone.
    assert first["analysis"] == second["analysis"]
    assert first["constants"] == second["constants"]


def test_main_exit_status_tells_a_report_from_a_refusal(world, capsys):
    w = world()
    args = [
        "--grid",
        str(w.grid),
        "--floors",
        str(w.floors),
        "--freeze-record",
        str(w.freeze),
        "--out",
        str(w.out),
    ]
    assert U.main(args) == U.EXIT_REFUSED
    captured = capsys.readouterr()
    assert captured.err.startswith("REFUSED: --unblind was not given")
    assert captured.out == "" and not w.out.exists()
    assert U.main([*args, "--unblind"]) == U.EXIT_OK
    assert capsys.readouterr().out == (w.out / U.REPORT_MD).read_text()
    assert U.main([*args[4:], "--unblind"]) == U.EXIT_REFUSED
    assert "the look needs --grid and --floors" in capsys.readouterr().err


def test_freeze_records_the_current_commit_and_the_look_accepts_it(world, capsys):
    w = world()
    w.freeze.unlink()
    args = ["--freeze", "--freeze-record", str(w.freeze), "--out", str(w.out)]
    assert U.main([*args, "--attest", ATTEST]) == U.EXIT_OK
    assert f"FROZEN: {HEAD}" in capsys.readouterr().out
    record = U.read_freeze(w.freeze)
    assert list(record) == list(U.FREEZE_FIELDS)
    assert (record["phase"], record["frozen_commit"]) == ("7", HEAD)
    assert record["attestation"] == ATTEST
    assert not w.out.exists()  # the freeze reads and writes no result
    res, text = look(w)
    assert res["freeze"] == record and ATTEST in text


def test_freeze_refuses_what_would_not_be_a_freeze(tmp_path, tree, capsys):
    record, out = tmp_path / "analysis_freeze.txt", tmp_path / "unblind"
    args = ["--freeze", "--freeze-record", str(record), "--out", str(out)]

    def refused(extra: list[str], message: str) -> None:
        assert U.main([*args, *extra]) == U.EXIT_REFUSED
        assert message in capsys.readouterr().err
        assert not record.exists()

    refused([], "--attest needs one line")
    refused(["--attest", "  "], "--attest needs one line")
    refused(["--attest", "one\ntwo"], "--attest needs one line")
    refused(["--attest", ATTEST, "--unblind"], "two steps (S6 and S7)")
    tree["dirty"] = ["?? che/scripts/statistics.py"]
    refused(["--attest", ATTEST], "Commit first")
    tree["dirty"] = []
    out.mkdir()
    (out / U.LOOK_LOG).write_text("a look\n")
    refused(["--attest", ATTEST], "Freezing after a look is not a freeze")
    (out / U.LOOK_LOG).unlink()
    assert U.main([*args, "--attest", ATTEST]) == U.EXIT_OK
    first = record.read_text()
    assert U.main([*args, "--attest", "another"]) == U.EXIT_REFUSED
    assert "A second freeze is never silent" in capsys.readouterr().err
    assert record.read_text() == first


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=test",
            "-c",
            "user.email=test@example.invalid",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=cwd,
        check=True,
        capture_output=True,
    )


def test_git_state_counts_tracked_changes_and_untracked_python(tmp_path, monkeypatch):
    """The real probe, on a scratch repository: new non-code files (the freeze
    record, the report) are not changes; an untracked module is."""
    try:
        _git(tmp_path, "init", "-q")
        (tmp_path / "a.py").write_text("x = 1\n")
        _git(tmp_path, "add", "a.py")
        _git(tmp_path, "commit", "-q", "-m", "one")
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git cannot make a scratch commit here")
    monkeypatch.setattr(U, "REPO_ROOT", tmp_path)
    head, dirty = REAL_GIT_STATE()
    assert re.fullmatch(r"[0-9a-f]{40}", head) and dirty == []
    (tmp_path / "results").mkdir()
    (tmp_path / "results" / "analysis_freeze.txt").write_text("x\n")
    (tmp_path / "results" / "report.md").write_text("x\n")
    assert REAL_GIT_STATE() == (head, [])
    (tmp_path / "results" / "statistics.py").write_text("")
    assert REAL_GIT_STATE()[1] == ["?? results/statistics.py"]
    (tmp_path / "results" / "statistics.py").unlink()
    (tmp_path / "a.py").write_text("x = 2\n")
    assert [line.strip() for line in REAL_GIT_STATE()[1]] == ["M a.py"]


def test_git_state_refuses_where_there_is_no_repository(tmp_path, monkeypatch):
    monkeypatch.setattr(U, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    with pytest.raises(U.Refusal, match="cannot read the git state"):
        REAL_GIT_STATE()
