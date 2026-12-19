"""Phase-7 floors: the job script and the floor report, asserted before any
Phase-7 money is spent on either.

  run_p7_floors.sh    trains 24 runs (8 identical reps x 3 arms at the floor
                      seed) on the grid's unit. Asserted here: its layout IS
                      the registration; real mode refuses every non-registered
                      parameter; it starts only into an empty directory; smoke
                      mode cannot reach a science seed or a results path; it
                      calls no analysis and prints no outcome.

  p7_floor_report.py  turns that directory into floors, upper-bound power and
                      the one STOP rule. Tested on SYNTHETIC eval JSONs, logs
                      and timings only: suppression of means, the power
                      arithmetic against a hand computation and the design's
                      Appendix B, the STOP rule firing and not firing, drift
                      that grades nothing, the cost projection, every refusal.

No Phase-7 config is trained here. The one slow end-to-end test trains the
16x16 CPU fixture at the smoke seed.
"""

from __future__ import annotations

import ast
import json
import math
import os
import re
import statistics
import subprocess
import sys
from pathlib import Path
from statistics import NormalDist

import pytest

from che.scripts import p7_constants as P7
from che.scripts import p7_floor_report as R

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "che" / "scripts" / "run_p7_floors.sh"
GRID_SCRIPT = REPO_ROOT / "che" / "scripts" / "run_p7_grid.sh"
REPORT_SRC = REPO_ROOT / "che" / "scripts" / "p7_floor_report.py"
TAG_RE = r"[a-z0-9]+_rep\d+"
PIN_A = "1" * 40
REAL_TAGS = [
    f"{arm}_rep{rep}" for arm in P7.P7_ARMS for rep in range(1, P7.P7_FLOOR_REPS + 1)
]

# Every knob either Phase-7 job script reads. The tests assert the REGISTERED
# behaviour, so they must not inherit what an operator exported: the job's own
# pre-flight runs this file inside the job's environment.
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


def _run(**env) -> subprocess.CompletedProcess:
    e = {k: v for k, v in os.environ.items() if k not in _SCRIPT_KNOBS}
    e.update(env)
    return subprocess.run(
        ["bash", str(SCRIPT)], cwd=REPO_ROOT, capture_output=True, text=True, env=e
    )


def _tags(stdout: str) -> list[str]:
    return [ln for ln in stdout.splitlines() if re.fullmatch(TAG_RE, ln)]


def _header(r: subprocess.CompletedProcess, key: str) -> str:
    (line,) = [ln for ln in r.stdout.splitlines() if ln.startswith(f"{key}: ")]
    return line[len(key) + 2 :]


def _body(script: Path = SCRIPT) -> str:
    """Executable lines only: a comment cannot peek or carry a constant."""
    return "\n".join(
        ln for ln in script.read_text().splitlines() if not ln.lstrip().startswith("#")
    )


def _guards_only(out: Path, **env) -> subprocess.CompletedProcess:
    """As far as the guards, then stop: nothing is trained or written."""
    return _run(OUT=str(out), STOP_AFTER_GUARDS="1", **env)


def _printed_stamp(r: subprocess.CompletedProcess) -> dict[str, str]:
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    start = lines.index("The stamp a run would write:") + 1
    return dict(ln.split(": ", 1) for ln in lines[start:])


@pytest.fixture(scope="module")
def dry() -> subprocess.CompletedProcess:
    r = _run(DRY_RUN="1")
    assert r.returncode == 0, r.stderr
    return r


# ======================================================================
# The job script
# ======================================================================


def test_layout_is_the_registered_reps_of_every_arm_at_the_floor_seed(dry):
    assert _tags(dry.stdout) == REAL_TAGS
    assert len(REAL_TAGS) == P7.P7_FLOOR_REPS * len(P7.P7_ARMS) == 24
    assert "mode: real" in dry.stdout and f"updates: {P7.T_P7}" in dry.stdout
    assert _header(dry, "floor_seed") == str(P7.P7_FLOOR_SEED)
    assert _header(dry, "reps") == str(P7.P7_FLOOR_REPS)


def test_floors_train_the_grids_configs_and_use_the_grids_eval(dry):
    """Design F1: the same configs as the grid, the same eval as its final
    step. The floor seed is not a grid seed."""
    assert _header(dry, "arms").split() == [
        f"{arm}:{P7.P7_CONFIGS[arm]}" for arm in P7.P7_ARMS
    ]
    assert _header(dry, "eval") == (
        f"{P7.P7_EVAL_CONFIG}  n_episodes={P7.P7_N_EVAL}  seed={P7.P7_EVAL_SEED}"
    )
    assert P7.P7_FLOOR_SEED not in P7.P7_SEEDS


def test_eval_function_is_the_grid_scripts_verbatim():
    """One eval procedure for floors and grid: the function text is identical,
    so the two cannot drift apart unnoticed."""

    def eval_at(script: Path) -> str:
        (fn,) = re.findall(
            r"^eval_at \(\) \{\n.*?^\}\n", script.read_text(), re.M | re.S
        )
        return fn

    assert eval_at(SCRIPT) == eval_at(GRID_SCRIPT)
    assert 'eval_at "$tag" "$UPDATES" "$EVAL_SEED" "eval_${tag}"' in _body()


def test_script_carries_no_phase7_number_of_its_own():
    numbers = {P7.T_P7, P7.P7_FLOOR_REPS, P7.P7_N_EVAL, P7.P7_RETENTION}
    numbers |= {P7.P7_SEED_FIRST, P7.P7_SEED_LAST, P7.P7_SMOKE_SEED}
    numbers |= {P7.P7_SMOKE_UPDATES, P7.P7_SMOKE_N_EVAL}
    found = {int(n) for n in re.findall(r"(?<![\w.])\d+(?![\w.])", _body())}
    assert not (found & numbers), sorted(found & numbers)


@pytest.mark.parametrize(
    "override",
    [
        {"UPDATES": "1000"},
        {"REPS": "4"},
        {"FLOOR_SEED": "1"},
        {"ARMS": "iso:che/configs/p6_iso.yaml"},
        {"N_EVAL": "64"},
        {"EVAL_SEED": "1"},
        {"THETA_STAR": "che/configs/joint_high.yaml"},
        {"OWED_TESTS": "che/tests/test_locks.py"},
        {"SMOKE_CONFIG": "che/configs/debug.yaml"},
    ],
    ids=lambda d: next(iter(d)),
)
def test_real_mode_refuses_every_non_registered_parameter(override):
    r = _run(DRY_RUN="1", **override)
    assert r.returncode == 1, r.stdout
    assert "non-registered parameter" in r.stderr
    assert not _tags(r.stdout)


def test_real_mode_accepts_a_registered_value_restated(dry):
    r = _run(DRY_RUN="1", UPDATES=str(P7.T_P7), REPS=str(P7.P7_FLOOR_REPS))
    assert r.returncode == 0 and _tags(r.stdout) == _tags(dry.stdout)


@pytest.mark.parametrize("pin", [None, "", "HEAD", "abc123", "g" * 40, "1" * 39])
def test_real_mode_needs_a_pinned_commit(tmp_path, pin):
    env = {"GIT_COMMIT": pin} if pin is not None else {}
    r = _guards_only(tmp_path / "floors", **env)
    assert r.returncode == 1
    assert "pinned commit" in r.stderr
    assert not (tmp_path / "floors").exists()


def test_guards_only_writes_nothing_and_prints_the_stamp(tmp_path):
    out = tmp_path / "floors"
    r = _guards_only(out, GIT_COMMIT=PIN_A)
    stamp = _printed_stamp(r)
    assert "Nothing was run or written" in r.stdout
    assert not out.exists()
    assert stamp["git_commit"] == PIN_A
    assert {sub: stamp[f"tree_{sub}"] for sub in R.pinned_trees()} == R.pinned_trees()


def test_real_stamp_is_exactly_what_the_report_requires(tmp_path):
    """The job and the report are written apart; this is where they meet. The
    stamp a real job writes must pass the report's check field for field."""
    stamp = _printed_stamp(_guards_only(tmp_path / "floors", GIT_COMMIT=PIN_A))
    assert {key: stamp[key] for key in R.registered_stamp()} == R.registered_stamp()
    assert R.check_stamp(stamp) == "real"


def test_smoke_stamp_is_reported_as_smoke_never_as_real(tmp_path):
    stamp = _printed_stamp(_guards_only(tmp_path / "smoke", SMOKE="1"))
    assert stamp["mode"] == "smoke"
    assert stamp["floor_seed"] == str(P7.P7_SMOKE_SEED)
    assert R.check_stamp(stamp) == "smoke"
    with pytest.raises(R.FloorReportError):
        R.check_stamp({**stamp, "mode": "real"})


@pytest.mark.parametrize("smoke", ["0", "1"])
def test_job_starts_only_into_an_absent_or_empty_directory(tmp_path, smoke):
    """Refuse-nonempty, kept from run_m62b_t1000.sh: no resume, no second set
    of reps beside a first one."""
    env = {"SMOKE": "1"} if smoke == "1" else {"GIT_COMMIT": PIN_A}
    out = tmp_path / "floors"
    out.mkdir()
    assert _guards_only(out, **env).returncode == 0, "an empty directory is fine"
    (out / ".manifest").mkdir()
    r = _guards_only(out, **env)
    assert r.returncode == 1
    assert "non-empty" in r.stderr and "does not resume" in r.stderr
    assert sorted(p.name for p in out.iterdir()) == [".manifest"]


def test_smoke_defaults_are_the_smoke_constants():
    r = _run(SMOKE="1", DRY_RUN="1")
    assert r.returncode == 0, r.stderr
    assert _tags(r.stdout) == [
        f"{arm}_rep{rep}"
        for arm in P7.P7_ARMS
        for rep in range(1, P7.P7_SMOKE_FLOOR_REPS + 1)
    ]
    assert "mode: smoke" in r.stdout
    assert f"updates: {P7.P7_SMOKE_UPDATES}" in r.stdout
    assert _header(r, "floor_seed") == str(P7.P7_SMOKE_SEED)
    assert f"n_episodes={P7.P7_SMOKE_N_EVAL} " in _header(r, "eval")
    # The real configs, so the box smoke exercises what the floors will train.
    assert _header(r, "arms").split() == [
        f"{arm}:{P7.P7_CONFIGS[arm]}" for arm in P7.P7_ARMS
    ]


@pytest.mark.parametrize(
    "seed",
    [str(P7.P7_FLOOR_SEED), str(P7.P7_SEED_FIRST), str(P7.P7_SEED_LAST), "120", "9002"],
)
def test_smoke_refuses_any_seed_but_the_smoke_seed(seed):
    r = _run(SMOKE="1", DRY_RUN="1", FLOOR_SEED=seed)
    assert r.returncode == 1
    assert "a smoke run uses seed" in r.stderr
    assert not _tags(r.stdout)


@pytest.mark.parametrize(
    "out",
    ["che/bench/results/phase7/floors", "che/bench/results/smoke", "p7_smoke", "./"],
)
def test_smoke_refuses_an_output_inside_the_repository(out):
    for candidate in (out, str(REPO_ROOT / out)):
        r = _run(SMOKE="1", DRY_RUN="1", OUT=candidate)
        assert r.returncode == 1
        assert "inside the repository" in r.stderr


def test_smoke_refuses_a_phase7_results_directory_anywhere(tmp_path):
    r = _run(
        SMOKE="1", DRY_RUN="1", OUT=str(tmp_path / "che/bench/results/phase7/floors")
    )
    assert r.returncode == 1
    assert "phase7 results directory" in r.stderr
    assert _run(SMOKE="1", DRY_RUN="1", OUT=str(tmp_path / "ok")).returncode == 0


@pytest.mark.parametrize("reps", ["0", "1", "two"])
def test_a_floor_needs_at_least_two_reps(reps):
    r = _run(SMOKE="1", DRY_RUN="1", REPS=reps)
    assert r.returncode == 1 and "at least two" in r.stderr


def test_script_calls_no_analysis_and_reads_no_outcome():
    """The report is a separate step. The job writes evals; it reads back only
    the step, seed and episode count it asked for."""
    body = _body()
    for forbidden in (
        "m62_report",
        "p6_unblind",
        "p6_post_analysis",
        "p6_secondary",
        "p7_unblind",
        "p7_floor_report",
        "floor_report",
        "--unblind",
        "floors.json",
        "metrics'",
        'metrics"',
        "completion",
        "survival",
        "mean_return",
    ):
        assert forbidden not in body, f"{forbidden!r} in the floor job script"
    assert set(re.findall(r"s\['(\w+)'\]", body)) == {"ckpt_step", "seed", "n_episodes"}


def test_trainer_and_harness_stdout_never_reach_the_console():
    """Both print per-arm means. Every invocation must send stdout to a log."""
    calls = re.findall(
        r"python -m che\.(?:train\.ippo|eval\.harness) \\\n(?:.*\\\n)*.*", _body()
    )
    calls = [c for c in calls if "--help" not in c]
    assert len(calls) == 2, calls
    for call in calls:
        assert re.search(r'> "\$LOGS/[^"]+\.out\.log" 2> "\$LOGS/', call), call


def _has_commit(rev: str) -> bool:
    r = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"],
        cwd=REPO_ROOT,
        capture_output=True,
    )
    return r.returncode == 0


def test_phase6_floor_instruments_are_untouched():
    """They are the provenance of the Phase-6 floors (and test_locks.py
    asserts m62_report.py's literals). Phase 7 has its own counterparts."""
    assert 'source "$HERE/lib_run_manifest.sh"' in _body()
    if not _has_commit("ae1c390"):
        pytest.skip("no git history here")
    paths = [
        "che/scripts/run_m62_floors.sh",
        "che/scripts/run_m62b_t1000.sh",
        "che/scripts/m62_report.py",
        "che/scripts/lib_run_manifest.sh",
    ]
    r = subprocess.run(
        ["git", "diff", "--stat", "ae1c390", "--", *paths],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0 and r.stdout == ""


# ======================================================================
# The report, on synthetic artifacts
# ======================================================================

# Floors planted by default: the per-arm sd the design's Appendix B starts
# from. The appendix prints the power they give at k = 40 and m = 4, which
# makes them a registered hand-check of the arithmetic.
APPENDIX_B = {
    "iso": {"completion": 0.0654, "survival_rate": 0.0126},
    "joint": {"completion": 0.0627, "survival_rate": 0.0133},
    "iso4": {"completion": 0.0628, "survival_rate": 0.0111},
}
# Outcome LEVELS, planted so that a leak is recognisable. Nothing may show them.
LEVELS = {
    "iso": {"completion": 0.6173, "survival_rate": 0.9317},
    "joint": {"completion": 0.6519, "survival_rate": 0.9437},
    "iso4": {"completion": 0.6297, "survival_rate": 0.9361},
}
# The other statistics the harness writes beside each mean. Decoys.
DECOYS = {
    "std": 0.2713,
    "q25": 0.4129,
    "median": 0.7039,
    "q75": 0.8843,
    "min": 0.2087,
    "max": 0.9983,
}
OTHER_METRIC_LEVEL = 0.5557
SLOPES = {
    "iso": {"completion": 2.0e-5, "survival_rate": -1.0e-5},
    "joint": {"completion": 4.0e-5, "survival_rate": 0.0},
    "iso4": {"completion": -3.0e-5, "survival_rate": 2.5e-5},
}
TIMINGS = {"train": 1557, "eval": 9, "archive": 45}


def _rep_values(level: float, sd: float, n: int) -> list[float]:
    """n values (n even) whose sample sd is sd and whose mean is level."""
    c = sd * math.sqrt((n - 1) / n)
    return [level - c] * (n // 2) + [level + c] * (n // 2)


def _stamp(mode: str, reps: int, updates: int, n_eval: int) -> dict[str, str]:
    stamp = dict(R.registered_stamp())
    stamp["git_commit"] = PIN_A
    if mode == "smoke":
        stamp.update(
            mode="smoke",
            updates=str(updates),
            reps=str(reps),
            runs=str(reps * len(P7.P7_ARMS)),
            floor_seed=str(P7.P7_SMOKE_SEED),
            n_eval=str(n_eval),
            git_commit="UNPINNED-SMOKE",
        )
    for sub, tree in R.pinned_trees().items():
        stamp[f"tree_{sub}"] = tree
    return stamp


def _write_stamp(out: Path, stamp: dict[str, str]) -> None:
    (out / R.STAMP_NAME).write_text("".join(f"{k}: {v}\n" for k, v in stamp.items()))


def make_floors(
    root: Path,
    *,
    mode: str = "real",
    sds: dict | None = None,
    slopes: dict | None = None,
    timings: dict | None = None,
) -> Path:
    """A synthetic floor directory in the layout run_p7_floors.sh writes."""
    sds = sds or APPENDIX_B
    slopes = slopes or SLOPES
    timings = timings or TIMINGS
    smoke = mode == "smoke"
    reps = P7.P7_SMOKE_FLOOR_REPS if smoke else P7.P7_FLOOR_REPS
    updates = P7.P7_SMOKE_UPDATES if smoke else P7.T_P7
    n_eval = P7.P7_SMOKE_N_EVAL if smoke else P7.P7_N_EVAL
    out = root / "floors"
    out.mkdir(parents=True)
    _write_stamp(out, _stamp(mode, reps, updates, n_eval))
    sha, timing_lines = [], []
    for arm in P7.P7_ARMS:
        values = {
            m: _rep_values(LEVELS[arm][m], sds[arm][m], reps) for m in P7.P7_METRICS
        }
        for rep in range(1, reps + 1):
            tag = f"{arm}_rep{rep}"
            metrics = {
                m: dict(DECOYS, mean=OTHER_METRIC_LEVEL)
                for m in ("episode_return", "deaths_fire")
            }
            for m in P7.P7_METRICS:
                metrics[m] = dict(DECOYS, mean=values[m][rep - 1])
            summary = {
                "config": P7.P7_EVAL_CONFIG,
                "ckpt_step": updates,
                "n_episodes": n_eval,
                "seed": P7.P7_EVAL_SEED,
                "metrics": metrics,
            }
            (out / f"eval_{tag}.json").write_text(json.dumps(summary, indent=1))
            # The final 200 updates are enough: the report reads the tail. An
            # episode finishes every other update, so the series is gappy.
            rows = []
            for u in range(max(1, updates - 199), updates + 1):
                row = {"update": u, "mean_return": 1.0, "total_loss": 0.1}
                for m in P7.P7_METRICS:
                    y = LEVELS[arm][m] + slopes[arm][m] * (u - updates)
                    row[m] = y if u % 2 == 0 else float("nan")
                rows.append(json.dumps(row))
            (out / f"{tag}.jsonl").write_text("\n".join(rows) + "\n")
            sha.append(f"{'ab' * 32}  {out}/ckpt_{tag}.tar.zst")
            timing_lines += [f"{kind}_{tag} {timings[kind]}s" for kind in R.TIMED]
    (out / "SHA256_CKPT.txt").write_text("\n".join(sha) + "\n")
    (out / "timings.txt").write_text("\n".join(timing_lines) + "\n")
    return out


def report_of(out: Path, capsys, rate: float = 0.506) -> tuple[int, str, dict]:
    """Run the report as the operator does; return (exit, stdout, json)."""
    capsys.readouterr()
    rc = R.main(["--out", str(out), "--rate", str(rate)])
    text = capsys.readouterr().out
    path = out / R.REPORT_JSON
    return rc, text, json.loads(path.read_text()) if path.exists() else {}


def _sigma_for_power(power: float, target: float) -> float:
    """The per-arm floor sd (same in both arms) at which a contrast's
    upper-bound power at target is exactly power."""
    sd = target / (P7.Z_ALPHA_P7 + NormalDist().inv_cdf(power))
    return sd * math.sqrt(P7.K_P7 / 2)


def _sds(**changes) -> dict:
    """APPENDIX_B with entries replaced, e.g. iso4_survival_rate=0.02."""
    sds = {arm: dict(per) for arm, per in APPENDIX_B.items()}
    for key, value in changes.items():
        arm, metric = key.split("_", 1)
        sds[arm][metric] = value
    return sds


def _member(rep: dict, contrast: str, metric: str) -> dict:
    (row,) = [
        r for r in rep["power"] if (r["contrast"], r["metric"]) == (contrast, metric)
    ]
    return row


# ------------------------------------------------------------------ floors


def test_floor_is_the_sample_sd_across_the_identical_reps(tmp_path, capsys):
    rc, text, rep = report_of(make_floors(tmp_path), capsys)
    assert rc == R.EXIT_OK
    for arm in P7.P7_ARMS:
        for metric in P7.P7_METRICS:
            floor = rep["floors"][arm][metric]
            values = _rep_values(
                LEVELS[arm][metric], APPENDIX_B[arm][metric], P7.P7_FLOOR_REPS
            )
            assert floor["sd"] == pytest.approx(statistics.stdev(values), rel=1e-12)
            assert floor["sd"] == pytest.approx(APPENDIX_B[arm][metric], rel=1e-9)
            assert floor["range"] == pytest.approx(max(values) - min(values))
            assert floor["n"] == P7.P7_FLOOR_REPS
            assert set(floor) == {"sd", "range", "n"}
            assert f"{APPENDIX_B[arm][metric]:.5f}" in text


# -------------------------------------------------------------- suppression


def _forms(x: float) -> set[str]:
    """Ways a value could be printed: 3 to 6 decimals, a percentage, repr."""
    forms = {f"{x:.{d}f}" for d in range(3, 7)}
    forms |= {f"{100 * x:.{d}f}%" for d in range(1, 4)}
    forms.add(repr(x))
    return forms


def _planted() -> set[str]:
    planted: set[str] = set()
    for arm in P7.P7_ARMS:
        for metric in P7.P7_METRICS:
            level = LEVELS[arm][metric]
            planted |= _forms(level)
            for v in _rep_values(level, APPENDIX_B[arm][metric], P7.P7_FLOOR_REPS):
                planted |= _forms(v)
    for decoy in (*DECOYS.values(), OTHER_METRIC_LEVEL):
        planted |= _forms(decoy)
    return planted


def test_no_mean_and_no_rep_value_reaches_any_output(tmp_path, capsys):
    """F2, mechanically: every outcome level, every per-rep value and every
    other eval statistic was planted with a recognisable value; none may
    appear on stdout, in the text report or in the JSON."""
    out = make_floors(tmp_path)
    rc, text, _ = report_of(out, capsys)
    assert rc == R.EXIT_OK
    outputs = {
        "stdout": text,
        R.REPORT_TXT: (out / R.REPORT_TXT).read_text(),
        R.REPORT_JSON: (out / R.REPORT_JSON).read_text(),
    }
    for name, content in outputs.items():
        leaked = sorted(form for form in _planted() if form in content)
        assert not leaked, f"{name} shows planted outcome values: {leaked}"
    assert outputs["stdout"] == outputs[R.REPORT_TXT]
    assert "means are suppressed mechanically" in text


def _keys(node) -> set[str]:
    if isinstance(node, dict):
        return set(node) | {k for v in node.values() for k in _keys(v)}
    if isinstance(node, list):
        return {k for v in node for k in _keys(v)}
    return set()


OUTCOME_KEYS = {"mean", "means", "values", "min", "max", "median", "std", "q25", "q75"}


def test_report_json_has_no_key_that_could_hold_an_outcome(tmp_path, capsys):
    _, _, rep = report_of(make_floors(tmp_path), capsys)
    assert not (_keys(rep) & OUTCOME_KEYS)
    assert set(rep["floors"]) == set(P7.P7_ARMS)


def test_exactly_one_function_reads_an_outcome_value():
    """The suppression is structural: only _arm_floor touches an eval's
    "mean", and what it returns is a dispersion and a count."""
    tree = ast.parse(REPORT_SRC.read_text())
    owners = []
    for fn in ast.walk(tree):
        if not isinstance(fn, ast.FunctionDef):
            continue
        strings = {
            n.value
            for n in ast.walk(fn)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        }
        if strings & {"mean", "metrics"}:
            owners.append(fn)
    assert [fn.name for fn in owners] == ["_arm_floor"]
    (returned,) = [n for n in ast.walk(owners[0]) if isinstance(n, ast.Return)]
    assert isinstance(returned.value, ast.DictComp)
    assert [k.value for k in returned.value.value.keys] == ["sd", "range", "n"]


# -------------------------------------------------------------------- power


def _phi(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def test_power_arithmetic_matches_a_hand_computed_case(tmp_path, capsys):
    """By hand, with the design's printed z (2.4909) and z_0.8 (0.8416):
    floors 0.012 and 0.016 -> sd(G) = sqrt((0.012^2 + 0.016^2)/40)
    = 0.02/sqrt(40) = 0.0031623; CI +/- = 0.0078769; MDE80 = 0.0105382;
    power at 0.0096 = Phi(0.0096/0.0031623 - 2.4909) = Phi(0.54489) = 0.7071."""
    sds = _sds(iso4_survival_rate=0.012, joint_survival_rate=0.016)
    _, text, rep = report_of(make_floors(tmp_path, sds=sds), capsys)
    row = _member(rep, "gamma4", "survival_rate")
    assert (row["treatment"], row["control"]) == ("joint", "iso4")
    assert row["sd_contrast"] == pytest.approx(0.02 / math.sqrt(40), rel=1e-9)
    assert row["sd_contrast"] == pytest.approx(0.0031623, abs=5e-8)
    assert row["ci_half_width"] == pytest.approx(0.0078769, abs=5e-7)
    assert row["mde80"] == pytest.approx(0.0105382, abs=5e-7)
    assert row["target"] == 0.0096
    by_hand = _phi(0.0096 / (0.02 / math.sqrt(40)) - 2.4909)
    assert by_hand == pytest.approx(0.7071, abs=1e-4)
    assert row["power_upper_bound"] == pytest.approx(by_hand, abs=2e-5)
    assert "70.7%" in text


def test_power_matches_the_designs_appendix_b(tmp_path, capsys):
    """Appendix B's T = 1000 rows at m = 4, to the precision it prints. The
    first power is 84.4 % there from unrounded inputs and 84.5 % from the
    rounded per-arm sd the appendix lists; the tolerance covers that."""
    _, _, rep = report_of(make_floors(tmp_path), capsys)
    appendix = {
        ("gamma4", "survival_rate"): (0.00274, 0.0068, 0.0091, 0.844),
        ("gamma", "survival_rate"): (0.00290, 0.0072, 0.0097, 0.795),
        ("gamma4", "completion"): (0.01403, 0.0350, 0.0468, 0.362),
        ("gamma", "completion"): (0.01433, 0.0357, 0.0477, 0.346),
    }
    assert set(appendix) == set(P7.P7_FAMILY)
    for member, (sd, ci, mde, power) in appendix.items():
        row = _member(rep, *member)
        assert row["sd_contrast"] == pytest.approx(sd, abs=5e-6), member
        assert row["ci_half_width"] == pytest.approx(ci, abs=5e-5), member
        assert row["mde80"] == pytest.approx(mde, abs=5e-5), member
        assert row["power_upper_bound"] == pytest.approx(power, abs=1.5e-3), member


def test_power_is_graded_on_the_contrasts_own_se(tmp_path, capsys):
    """Unequal floors: the combined-variance form, which neither arm's own
    sigma*sqrt(2/k) reproduces (CLAUDE.md, amendment of 2026-08-03)."""
    sds = _sds(iso4_survival_rate=0.004, joint_survival_rate=0.020)
    _, _, rep = report_of(make_floors(tmp_path, sds=sds), capsys)
    row = _member(rep, "gamma4", "survival_rate")
    k = P7.K_P7
    assert row["sd_contrast"] == pytest.approx(math.sqrt((0.004**2 + 0.020**2) / k))
    per_arm = [s * math.sqrt(2 / k) for s in (0.004, 0.020)]
    assert per_arm[0] < row["sd_contrast"] < per_arm[1]


def test_report_uses_the_registered_family_k_z_and_targets(tmp_path, capsys):
    _, text, rep = report_of(make_floors(tmp_path), capsys)
    const = rep["constants"]
    assert (const["k"], const["sidak_m"]) == (P7.K_P7, P7.SIDAK_M_P7)
    assert const["z_alpha"] == pytest.approx(2.4909, abs=5e-5)
    assert const["targets"] == {"completion": 0.03, "survival_rate": 0.0096}
    assert const["power_stop"] == P7.P7_POWER_STOP == 0.80
    assert tuple(const["stop_member"]) == P7.P7_STOP_MEMBER
    assert P7.P7_STOP_MEMBER in P7.P7_FAMILY
    assert set(P7.P7_TARGETS) == set(P7.P7_METRICS)
    assert [(r["contrast"], r["metric"]) for r in rep["power"]] == list(P7.P7_FAMILY)
    assert "UPPER BOUND" in text and "z_alpha = 2.4909" in text


def test_report_module_carries_no_registered_number_of_its_own():
    """Every design number reaches the report through p7_constants.py."""
    tree = ast.parse(REPORT_SRC.read_text())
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
        P7.P7_TARGET_SURVIVAL,
        P7.P7_TARGET_COMPLETION,
        P7.P7_POWER_STOP,
        P7.P7_AUTHORIZATION_USD,
        P7.P7_DRIFT_TAIL,
        P7.P7_SMOKE_SEED,
        P7.P7_FLOOR_REPS,
    }
    assert not (found & registered), sorted(found & registered)


# ---------------------------------------------------------------- the STOP


def test_the_designs_prior_case_proceeds_with_its_flags(tmp_path, capsys):
    """Appendix B's inputs: Gamma_4 survival clears the bar, Gamma survival
    sits just under it and both completion members are well under. Only the
    first is the STOP rule's business."""
    rc, text, rep = report_of(make_floors(tmp_path), capsys)
    assert rc == R.EXIT_OK and rep["verdict"] == "PROCEED"
    flags = {(r["contrast"], r["metric"]): r["flag"] for r in rep["power"]}
    assert flags == {
        ("gamma4", "completion"): "UNDERPOWERED",
        ("gamma4", "survival_rate"): "STOP_RULE_CLEAR",
        ("gamma", "completion"): "UNDERPOWERED",
        ("gamma", "survival_rate"): "BELOW_NO_CONSEQUENCE",
    }
    assert rep["stop_rule"] == {
        "member": ["gamma4", "survival_rate"],
        "power_upper_bound": pytest.approx(0.8447, abs=1e-3),
        "threshold": 0.80,
        "stop": False,
    }
    assert text.count("UNDERPOWERED (pre-stated flag; stops nothing)") == 2
    assert "VERDICT (F3, the only STOP rule): PROCEED" in text
    assert "still needs the owner's go-ahead" in text


@pytest.mark.parametrize(
    "power,stops",
    [(0.30, True), (0.799, True), (0.801, False), (0.95, False)],
)
def test_stop_fires_below_the_threshold_and_not_above(tmp_path, capsys, power, stops):
    sigma = _sigma_for_power(power, P7.P7_TARGET_SURVIVAL)
    sds = _sds(iso4_survival_rate=sigma, joint_survival_rate=sigma)
    rc, text, rep = report_of(make_floors(tmp_path, sds=sds), capsys)
    assert rep["stop_rule"]["power_upper_bound"] == pytest.approx(power, abs=1e-9)
    assert rep["stop_rule"]["stop"] is stops
    assert rep["verdict"] == ("STOP" if stops else "PROCEED")
    assert rc == (R.EXIT_STOP if stops else R.EXIT_OK)
    if stops:
        assert "VERDICT (F3, the only STOP rule): STOP" in text
        assert "No grid run. The owner re-rules k." in text
        assert "gamma4 survival_rate upper-bound power" in text
    else:
        assert "): STOP" not in text


def test_stop_reads_gamma4_survival_and_nothing_else(tmp_path, capsys):
    """Every OTHER member far under the threshold: no STOP. Then only the
    STOP member under it, all others comfortable: STOP."""
    others_weak = make_floors(
        tmp_path / "others_weak",
        sds={
            "iso": {"completion": 0.5, "survival_rate": 0.2},
            "joint": {"completion": 0.5, "survival_rate": 0.001},
            "iso4": {"completion": 0.5, "survival_rate": 0.001},
        },
    )
    rc, text, rep = report_of(others_weak, capsys)
    assert rc == R.EXIT_OK and rep["verdict"] == "PROCEED"
    under = [r for r in rep["power"] if r["power_upper_bound"] < P7.P7_POWER_STOP]
    assert len(under) == len(P7.P7_FAMILY) - 1
    assert "no registered consequence" in text

    member_weak = make_floors(
        tmp_path / "member_weak",
        sds={
            "iso": {"completion": 0.001, "survival_rate": 0.001},
            "joint": {"completion": 0.001, "survival_rate": 0.001},
            "iso4": {"completion": 0.001, "survival_rate": 0.05},
        },
    )
    rc, _, rep = report_of(member_weak, capsys)
    assert rc == R.EXIT_STOP and rep["verdict"] == "STOP"
    under = [r for r in rep["power"] if r["power_upper_bound"] < P7.P7_POWER_STOP]
    assert [(r["contrast"], r["metric"]) for r in under] == [P7.P7_STOP_MEMBER]


def test_identical_reps_give_a_vacuous_bound_not_a_nan(tmp_path, capsys):
    """Bitwise-identical reps: sd 0, power 1.0 (the limit), said in words.
    Nothing is NaN, so the JSON stays valid."""
    zero = {arm: {m: 0.0 for m in P7.P7_METRICS} for arm in P7.P7_ARMS}
    rc, text, rep = report_of(make_floors(tmp_path, sds=zero), capsys)
    assert rc == R.EXIT_OK and rep["verdict"] == "PROCEED"
    assert all(r["power_upper_bound"] == 1.0 for r in rep["power"])
    assert text.count("zero floor: the bound is vacuous") == len(P7.P7_FAMILY)
    assert "nan" not in text.lower()
    assert "NaN" not in (tmp_path / "floors" / R.REPORT_JSON).read_text()
    for per in rep["drift"].values():
        assert all(d["ratio"] is None for d in per.values())


# ------------------------------------------------------------------- drift


def test_drift_is_per_update_on_a_gappy_log_against_the_arms_own_floor(
    tmp_path, capsys
):
    """The planted slope is per UPDATE and every other update is NaN. A
    regression on position would read twice the slope (the M6.2 defect)."""
    _, text, rep = report_of(make_floors(tmp_path), capsys)
    assert rep["constants"]["drift_tail"] == P7.P7_DRIFT_TAIL == 100
    for arm in P7.P7_ARMS:
        for metric in P7.P7_METRICS:
            drift = rep["drift"][arm][metric]
            want = SLOPES[arm][metric] * P7.P7_DRIFT_TAIL
            assert drift["drift"] == pytest.approx(want, abs=1e-9)
            assert drift["floor_sd"] == pytest.approx(APPENDIX_B[arm][metric])
            assert drift["ratio"] == pytest.approx(
                abs(want) / APPENDIX_B[arm][metric], abs=1e-6
            )
            assert drift["reps"] == P7.P7_FLOOR_REPS
    assert "REPORTED ONLY. It grades nothing" in text


def test_drift_grades_nothing(tmp_path, capsys):
    """A drift many times the floor changes neither the verdict nor the exit
    status, and the report attaches no judgement to it."""
    steep = {arm: {m: 5.0e-3 for m in P7.P7_METRICS} for arm in P7.P7_ARMS}
    flat = {arm: {m: 0.0 for m in P7.P7_METRICS} for arm in P7.P7_ARMS}
    rc_a, text_a, rep_a = report_of(make_floors(tmp_path / "a", slopes=steep), capsys)
    rc_b, _, rep_b = report_of(make_floors(tmp_path / "b", slopes=flat), capsys)
    assert rep_a["drift"]["joint"]["survival_rate"]["ratio"] > 30
    assert rc_a == rc_b == R.EXIT_OK
    assert rep_a["verdict"] == rep_b["verdict"] == "PROCEED"
    assert rep_a["power"] == rep_b["power"]
    block = text_a.split("DRIFT —")[1].split("MEASURED TIME")[0]
    for word in ("STOP", "CLIMBING", "plateaued", "PASS", "FAIL"):
        assert word not in block


# ------------------------------------------------------------ time and cost


def test_timing_and_projection_match_a_hand_computed_case(tmp_path, capsys):
    """Medians 1557 s train, 9 s eval, 45 s archive at T = 3000:
    one run = 1611 s; floors 24 x 1611 s = 10.74 h; grid 120 x 1611 s =
    53.70 h; checkpoint evals 1440 x 9 s = 3.60 h; second draw 120 x 9 s =
    0.30 h; total 68.34 h; at 0.506 USD/h = 34.58 USD, 20.42 under 55."""
    _, text, rep = report_of(make_floors(tmp_path), capsys, rate=0.506)
    timing, proj = rep["timing"], rep["projection"]
    assert timing["n_runs"] == 24 and timing["updates"] == 3000
    assert timing["train_s_per_update"] == pytest.approx(0.519)
    assert timing["run_s"] == proj["run_s_at_t"] == 1611
    assert proj["scaled"] is False
    rows = {r["item"]: (r["count"], r["gpu_h"], r["usd"]) for r in proj["rows"]}
    assert rows == {
        "floors (S3)": (24, pytest.approx(10.74), pytest.approx(5.43444)),
        "grid (S4)": (120, pytest.approx(53.70), pytest.approx(27.1722)),
        "checkpoint evals": (1440, pytest.approx(3.60), pytest.approx(1.8216)),
        "second eval draw (O4)": (120, pytest.approx(0.30), pytest.approx(0.1518)),
    }
    assert proj["total_gpu_h"] == pytest.approx(68.34)
    assert proj["total_usd"] == pytest.approx(34.58004)
    assert proj["authorization_usd"] == P7.P7_AUTHORIZATION_USD == 55.0
    assert proj["within_authorization"] is True
    assert "at $0.506 per GPU-hour" in text
    assert "WITHIN it, by $20.42" in text
    assert "CAVEAT" not in text


def test_timing_uses_the_median_over_runs(tmp_path, capsys):
    out = make_floors(tmp_path)
    lines = (out / "timings.txt").read_text().splitlines()
    slow = [ln.replace(" 1557s", " 2400s") if "_rep1 " in ln else ln for ln in lines]
    (out / "timings.txt").write_text("\n".join(slow) + "\n")
    _, _, rep = report_of(out, capsys)
    assert rep["timing"]["train_s_median"] == 1557


def test_cost_above_the_authorization_is_said_and_changes_no_verdict(tmp_path, capsys):
    """68.34 GPU-h at 1 USD/h is above 55 USD. The report says so and names
    the design's gate; its own verdict still reads F3 only."""
    rc, text, rep = report_of(make_floors(tmp_path), capsys, rate=1.0)
    assert rep["projection"]["within_authorization"] is False
    assert "ABOVE it, by $13.34" in text
    assert "Design section 7 (S2)" in text
    assert rc == R.EXIT_OK and rep["verdict"] == "PROCEED"


def test_a_short_artifact_scales_train_time_and_says_so(tmp_path, capsys):
    """Smoke length: 90 s for 150 updates is 0.6 s/update, so a T = 3000 run
    projects to 1800 + 9 + 45 s. The caveat about compile and archive shows."""
    out = make_floors(tmp_path, mode="smoke", timings={**TIMINGS, "train": 90})
    rc, text, rep = report_of(out, capsys)
    assert rc == R.EXIT_OK
    assert rep["timing"]["n_runs"] == P7.P7_SMOKE_FLOOR_REPS * len(P7.P7_ARMS)
    assert rep["timing"]["train_s_per_update"] == pytest.approx(0.6)
    assert rep["projection"]["run_s_at_t"] == pytest.approx(1854)
    assert rep["projection"]["scaled"] is True
    assert "CAVEAT: this artifact ran 150 updates, not 3000." in text


# ------------------------------------------------------------------- smoke


def test_a_smoke_artifact_gets_no_verdict_even_where_the_rule_would_fire(
    tmp_path, capsys
):
    sds = _sds(iso4_survival_rate=0.05, joint_survival_rate=0.05)
    rc, text, rep = report_of(make_floors(tmp_path, mode="smoke", sds=sds), capsys)
    assert rep["stop_rule"]["stop"] is True
    assert rep["mode"] == "smoke" and rep["verdict"] == "NONE (smoke)"
    assert rc == R.EXIT_OK
    assert "SMOKE ARTIFACT — NOT A FLOOR" in text
    assert "VERDICT: NONE" in text and "PROCEED" not in text
    assert "MEASURED TIME" in text and "PROJECTED COST" in text


# ---------------------------------------------------------------- refusals


def _restamp(out: Path, **changes) -> None:
    stamp = R.read_stamp(out)
    stamp.update(changes)
    _write_stamp(out, stamp)


def _edit_eval(out: Path, tag: str, **changes) -> None:
    path = out / f"eval_{tag}.json"
    summary = json.loads(path.read_text())
    summary.update(changes)
    path.write_text(json.dumps(summary))


def _drop_line(path: Path, needle: str) -> None:
    kept = [ln for ln in path.read_text().splitlines() if needle not in ln]
    path.write_text("\n".join(kept) + "\n")


def _add_line(path: Path, line: str) -> None:
    path.write_text(path.read_text() + line + "\n")


def _nan_metric(out: Path) -> None:
    path = out / "eval_joint_rep2.json"
    summary = json.loads(path.read_text())
    summary["metrics"]["survival_rate"]["mean"] = float("nan")
    path.write_text(json.dumps(summary))


def _other_config(out: Path) -> None:
    arms = R.registered_stamp()["arms"].replace("p7_iso_t3000", "p6_iso")
    _restamp(out, arms=arms)


REFUSALS = {
    "no stamp": (lambda o: (o / R.STAMP_NAME).unlink(), "is missing"),
    "another budget": (lambda o: _restamp(o, updates="2000"), "registration"),
    "fewer reps": (lambda o: _restamp(o, reps="4", runs="12"), "registration"),
    "another floor seed": (lambda o: _restamp(o, floor_seed="1"), "registration"),
    "a grid seed": (lambda o: _restamp(o, floor_seed="101"), "registration"),
    "another config": (_other_config, "registration"),
    "fewer episodes": (lambda o: _restamp(o, n_eval="256"), "registration"),
    "another eval seed": (lambda o: _restamp(o, eval_seed="1"), "registration"),
    "another eval config": (
        lambda o: _restamp(o, eval_config="che/configs/joint_high.yaml"),
        "registration",
    ),
    "no pin": (lambda o: _restamp(o, git_commit="UNPINNED-SMOKE"), "pinned commit"),
    "another science tree": (
        lambda o: _restamp(o, **{"tree_che/env": "0" * 40}),
        "pinned science tree",
    ),
    "unknown mode": (lambda o: _restamp(o, mode="pilot"), "unknown stamp mode"),
    "another phase": (lambda o: _restamp(o, phase="6"), "not a Phase-7 floor stamp"),
    "smoke at the floor seed": (
        lambda o: _restamp(o, mode="smoke"),
        "a smoke artifact is trained at seed",
    ),
    "a rep is missing": (
        lambda o: (o / "eval_iso4_rep8.json").unlink(),
        "the floor set is incomplete",
    ),
    "eval at another step": (
        lambda o: _edit_eval(o, "joint_rep3", ckpt_step=2950),
        "was evaluated at",
    ),
    "eval at another seed": (
        lambda o: _edit_eval(o, "iso_rep1", seed=1),
        "was evaluated at",
    ),
    "eval on fewer episodes": (
        lambda o: _edit_eval(o, "iso_rep1", n_episodes=256),
        "was evaluated at",
    ),
    "a metric is not finite": (_nan_metric, "is not finite"),
    "no archive list": (
        lambda o: (o / "SHA256_CKPT.txt").unlink(),
        "the floor job did not finish",
    ),
    "an archive is not listed": (
        lambda o: _drop_line(o / "SHA256_CKPT.txt", "ckpt_joint_rep5."),
        "does not list exactly",
    ),
    "a stray archive is listed": (
        lambda o: _add_line(
            o / "SHA256_CKPT.txt", f"{'cd' * 32}  x/ckpt_iso_rep9.tar.zst"
        ),
        "does not list exactly",
    ),
    "no timings": (lambda o: (o / "timings.txt").unlink(), "did not finish"),
    "a timing is missing": (
        lambda o: _drop_line(o / "timings.txt", "archive_iso4_rep8 "),
        "has no archive time for iso4_rep8",
    ),
    "a training log is missing": (
        lambda o: (o / "joint_rep1.jsonl").unlink(),
        "the floor set is incomplete",
    ),
}


@pytest.mark.parametrize("case", list(REFUSALS))
def test_report_refuses(tmp_path, capsys, case):
    """Each defect alone, on an otherwise good artifact: exit 1, the reason
    on stderr, and NO report written (a refused artifact is not reported)."""
    break_it, reason = REFUSALS[case]
    out = make_floors(tmp_path)
    break_it(out)
    capsys.readouterr()
    rc = R.main(["--out", str(out), "--rate", "0.506"])
    captured = capsys.readouterr()
    assert rc == R.EXIT_REFUSED
    assert captured.err.startswith("REFUSED: ") and reason in captured.err
    assert captured.out == ""
    assert not (out / R.REPORT_JSON).exists() and not (out / R.REPORT_TXT).exists()


@pytest.mark.parametrize("seed", [P7.P7_FLOOR_SEED, P7.P7_SEED_FIRST, P7.P7_SEED_LAST])
def test_a_science_seed_is_never_reported_as_smoke(tmp_path, capsys, seed):
    out = make_floors(tmp_path, mode="smoke")
    _restamp(out, floor_seed=str(seed))
    assert R.main(["--out", str(out), "--rate", "0.506"]) == R.EXIT_REFUSED
    assert "a smoke artifact is trained at seed" in capsys.readouterr().err


def test_registered_stamp_is_the_constants_field_by_field():
    assert R.registered_stamp() == {
        "phase": "7",
        "job": "floors",
        "mode": "real",
        "updates": "3000",
        "reps": "8",
        "runs": "24",
        "floor_seed": "0",
        "arms": (
            "iso:che/configs/p7_iso_t3000.yaml "
            "joint:che/configs/p7_joint_t3000.yaml "
            "iso4:che/configs/p7_iso4_t3000.yaml"
        ),
        "n_eval": "512",
        "eval_seed": "0",
        "eval_config": "che/configs/theta_star_holdout.yaml",
    }


# --------------------------------------------------------- the command line


def _cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "che.scripts.p7_floor_report", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )


def test_exit_status_tells_proceed_stop_and_refused_apart(tmp_path):
    good = make_floors(tmp_path / "good")
    sigma = _sigma_for_power(0.5, P7.P7_TARGET_SURVIVAL)
    weak = make_floors(
        tmp_path / "weak",
        sds=_sds(iso4_survival_rate=sigma, joint_survival_rate=sigma),
    )
    broken = make_floors(tmp_path / "broken")
    (broken / R.STAMP_NAME).unlink()

    r = _cli("--out", str(good), "--rate", "0.506")
    assert r.returncode == 0 and "PROCEED" in r.stdout
    r = _cli("--out", str(weak), "--rate", "0.506")
    assert r.returncode == 3 and "the only STOP rule): STOP" in r.stdout
    assert json.loads((weak / R.REPORT_JSON).read_text())["verdict"] == "STOP"
    r = _cli("--out", str(broken), "--rate", "0.506")
    assert r.returncode == 1 and r.stdout == "" and "REFUSED" in r.stderr


@pytest.mark.parametrize("rate", [None, "0", "-0.5", "nan", "free"])
def test_the_rate_is_required_and_positive(tmp_path, rate):
    """No default price lives in the code: the operator states the rate."""
    out = make_floors(tmp_path)
    args = ["--out", str(out)] + ([] if rate is None else ["--rate", rate])
    with pytest.raises(SystemExit) as err:
        R.main(args)
    assert err.value.code == 2
    assert not (out / R.REPORT_JSON).exists()


def test_report_is_a_function_of_the_artifact_and_the_rate(tmp_path, capsys):
    """Run twice: same text, same JSON. Its own outputs do not disturb it."""
    out = make_floors(tmp_path)
    first = report_of(out, capsys)
    files = [(out / n).read_text() for n in (R.REPORT_TXT, R.REPORT_JSON)]
    second = report_of(out, capsys)
    assert first == second
    assert files == [(out / n).read_text() for n in (R.REPORT_TXT, R.REPORT_JSON)]


# ======================================================================
# End to end
# ======================================================================

E2E_UPDATES = 3


def _e2e(out: Path) -> subprocess.CompletedProcess:
    return _run(
        SMOKE="1",
        OUT=str(out),
        SMOKE_CONFIG="che/configs/debug.yaml",
        UPDATES=str(E2E_UPDATES),
        N_EVAL="4",
        THETA_STAR="che/configs/debug.yaml",
        MIN_FREE_GB="0",
        # A real but trivial test: the pre-flight must genuinely run and pass.
        OWED_TESTS=(
            "che/tests/test_p7_floors.py::"
            "test_registered_stamp_is_the_constants_field_by_field"
        ),
    )


@pytest.mark.slow
def test_end_to_end_floors_then_report(tmp_path):
    """The job on the CPU fixture at the smoke seed, then the report on what
    it wrote. Structural checks only: no eval value is read here."""
    out = tmp_path / "floors"
    r = _e2e(out)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-4000:]
    assert "FLOORS SMOKE COMPLETE" in r.stdout and "THIS IS NOT A FLOOR" in r.stdout

    reps = P7.P7_SMOKE_FLOOR_REPS
    tags = [f"{arm}_rep{rep}" for arm in P7.P7_ARMS for rep in range(1, reps + 1)]
    for tag in tags:
        assert (out / f"eval_{tag}.json").is_file()
        assert (out / f"eval_{tag}.npz").is_file()
        assert len((out / f"{tag}.jsonl").read_text().splitlines()) == E2E_UPDATES
        assert (out / ".manifest" / f"{tag}.done").is_file()
        assert not (out / f"ckpt_{tag}").exists(), "raw ckpt dir not reclaimed"
        listing = subprocess.run(
            ["tar", "--zstd", "-tf", str(out / f"ckpt_{tag}.tar.zst")],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        assert f"ckpt_{tag}/{E2E_UPDATES}/" in listing
    assert len((out / "SHA256_CKPT.txt").read_text().splitlines()) == len(tags)
    timings = (out / "timings.txt").read_text().splitlines()
    assert len(timings) == len(R.TIMED) * len(tags)
    assert {t.split("_", 1)[0] for t in timings} == set(R.TIMED)
    for name in ("provenance.txt", "cards.txt", "science_tree_diff_41b11cd.txt"):
        assert (out / name).stat().st_size > 0, name
    assert R.check_stamp(R.read_stamp(out)) == "smoke"

    # No outcome on the console: neither stream names a metric.
    for stream in (r.stdout, r.stderr):
        for word in ("completion", "survival", "return", "deaths"):
            assert word not in stream, f"{word!r} reached the console"
    assert (out / "logs" / f"eval_{tags[0]}.out.log").stat().st_size > 0

    # No resume: the same command again is refused and changes nothing.
    before = sorted(p.name for p in out.iterdir())
    r2 = _e2e(out)
    assert r2.returncode == 1 and "non-empty" in r2.stderr
    assert sorted(p.name for p in out.iterdir()) == before

    # The report, as the operator runs it on the box.
    rep = _cli("--out", str(out), "--rate", "0.506")
    assert rep.returncode == 0, rep.stderr
    assert "SMOKE ARTIFACT — NOT A FLOOR" in rep.stdout
    assert "VERDICT: NONE" in rep.stdout
    assert "MEASURED TIME" in rep.stdout and "PROJECTED COST" in rep.stdout
    assert (out / R.REPORT_TXT).read_text() == rep.stdout
    written = json.loads((out / R.REPORT_JSON).read_text())
    assert written["mode"] == "smoke" and written["verdict"] == "NONE (smoke)"
    assert written["timing"]["n_runs"] == len(tags)
    assert written["timing"]["updates"] == E2E_UPDATES
    assert not (_keys(written) & OUTCOME_KEYS)
