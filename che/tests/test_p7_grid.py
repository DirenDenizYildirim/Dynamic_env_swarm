"""The Phase-7 grid job, asserted before any Phase-7 money is spent on it.

"run_p7_grid.sh" trains 120 runs unattended for about three days on a rented
box (phase7_design_v1.md, REGISTERED 2026-12-19). What is cheap to catch here
and expensive to catch there:

  1. THE LAYOUT DISAGREEING WITH THE REGISTRATION. The script carries no
     Phase-7 number of its own; it reads che/scripts/p7_constants.py. These
     tests assert that what it enumerates IS the registration, and that real
     mode refuses every attempt to change a registered parameter.

  2. A SMOKE RUN TOUCHING SCIENCE. Smoke mode must refuse the floor seed, every
     grid seed, any output inside the repository and any phase7 results path.

  3. AN ANALYSIS CALL OR AN OUTCOME REACHING THE BOX. The script computes no
     cross-arm quantity and prints no outcome.

  4. THE SCIENCE TREE DRIFTING. Phase 7 changes nothing in che/env, che/train
     or che/eval; the guard that checks this on a box with no git history is
     tested against real git trees.

The stamp, the guards and the whole run path are driven through bash.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

from che.env.config import load_config
from che.scripts import p7_constants as P7

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "che" / "scripts" / "run_p7_grid.sh"
GUARDS = REPO_ROOT / "che" / "scripts" / "lib_p7_guards.sh"
TREE_FILE = REPO_ROOT / "che" / "scripts" / "p7_science_tree.txt"
DIFF_FILE = REPO_ROOT / "che" / "scripts" / "p7_science_tree_vs_41b11cd.diff"
SCIENCE_DIRS = ("che/env", "che/train", "che/eval")
PHASE6_UNBLIND_TREE = "41b11cd774eb469f05f7b4c40e5bc23c905ccc00"
TAG_RE = r"[a-z0-9]+_s\d+"
PIN_A = "1" * 40
PIN_B = "2" * 40

# Every knob the script reads from its environment. The tests assert the
# REGISTERED behaviour, so they must not inherit what an operator exported:
# the job's own pre-flight runs this file inside the job's environment
# (test_p6_grid.py records the 2026-09-08 incident this guards against).
_SCRIPT_KNOBS = (
    "SMOKE",
    "DRY_RUN",
    "STOP_AFTER_GUARDS",
    "OUT",
    "UPDATES",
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


def _tags(r: subprocess.CompletedProcess) -> list[str]:
    assert r.returncode == 0, r.stderr
    return [ln for ln in r.stdout.splitlines() if re.fullmatch(TAG_RE, ln)]


def _header(r: subprocess.CompletedProcess, key: str) -> str:
    (line,) = [ln for ln in r.stdout.splitlines() if ln.startswith(f"{key}: ")]
    return line[len(key) + 2 :]


def _body() -> str:
    """Executable lines only: a comment cannot peek or carry a constant."""
    return "\n".join(
        ln for ln in SCRIPT.read_text().splitlines() if not ln.lstrip().startswith("#")
    )


@pytest.fixture(scope="module")
def dry() -> subprocess.CompletedProcess:
    return _run(DRY_RUN="1")


# -------------------------------------------------------------- the layout


def test_layout_is_the_registration_in_seed_major_arm_minor_order(dry):
    """ISO, JOINT, ISO-4 at seed 101, then 102: a truncated grid is a smaller
    balanced design. The whole list, in order, against the constants."""
    expected = [f"{arm}_s{seed}" for seed in P7.P7_SEEDS for arm in P7.P7_ARMS]
    assert _tags(dry) == expected
    assert len(expected) == P7.K_P7 * len(P7.P7_ARMS) == 120


def test_seed_range_is_the_registered_one_and_the_same_in_every_arm(dry):
    by_arm: dict[str, list[int]] = {}
    for t in _tags(dry):
        arm, seed = t.rsplit("_s", 1)
        by_arm.setdefault(arm, []).append(int(seed))
    assert set(by_arm) == set(P7.P7_ARMS)
    for arm, seeds in by_arm.items():
        assert seeds == list(range(P7.P7_SEED_FIRST, P7.P7_SEED_LAST + 1)), arm
        assert P7.P7_FLOOR_SEED not in seeds


def test_real_mode_parameters_are_the_constants(dry):
    assert "mode: real" in dry.stdout and f"updates: {P7.T_P7}" in dry.stdout
    assert _header(dry, "seeds").split() == [str(s) for s in P7.P7_SEEDS]
    assert _header(dry, "arms").split() == [
        f"{arm}:{P7.P7_CONFIGS[arm]}" for arm in P7.P7_ARMS
    ]
    assert _header(dry, "eval") == (
        f"{P7.P7_EVAL_CONFIG}  n_episodes={P7.P7_N_EVAL}  "
        f"seed={P7.P7_EVAL_SEED}  second_draw_seed={P7.P7_EVAL_SEED_2}"
    )


def test_eval_step_list_equals_the_constants(dry):
    steps = [int(s) for s in _header(dry, "eval_steps").split()]
    assert steps == list(P7.P7_CKPT_EVAL_STEPS)
    assert P7.T_P7 not in steps, "the final step is the run's own eval"


def test_every_arm_config_exists_and_retains_the_whole_eval_window(dry):
    """Retention >= the eval window, from the config each arm trains on: the
    oldest checkpoint the grid evaluates must still be on disk at the end."""
    for pair in _header(dry, "arms").split():
        path = REPO_ROOT / pair.split(":", 1)[1]
        assert path.is_file(), path
        train = load_config(path).train
        oldest_kept = P7.T_P7 - (train.ckpt_max_to_keep - 1) * train.ckpt_interval
        assert oldest_kept <= min(P7.P7_CKPT_EVAL_STEPS), path
        assert all(s % train.ckpt_interval == 0 for s in P7.P7_CKPT_EVAL_STEPS)


def test_script_carries_no_phase7_number_of_its_own():
    """Budget, seeds, episode count and steps reach the script only through
    p7_constants.py, so the registry and the job cannot disagree."""
    numbers = {P7.T_P7, P7.P7_SEED_FIRST, P7.P7_SEED_LAST, P7.P7_N_EVAL}
    numbers |= {P7.P7_SMOKE_SEED, P7.P7_SMOKE_UPDATES, P7.P7_RETENTION}
    numbers |= set(P7.P7_CKPT_EVAL_STEPS)
    found = {int(n) for n in re.findall(r"(?<![\w.])\d+(?![\w.])", _body())}
    assert not (found & numbers), sorted(found & numbers)


# ---------------------------------------------- real mode takes no override


@pytest.mark.parametrize(
    "override",
    [
        {"UPDATES": "2000"},
        {"SEEDS": "1 2 3"},
        {"SEEDS": "101"},
        {"ARMS": "iso:che/configs/p6_iso.yaml"},
        {"EVAL_STEPS": "1000 2000"},
        {"N_EVAL": "64"},
        {"EVAL_SEED": "7"},
        {"EVAL_SEED_2": "0"},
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
    assert not _tagless(r.stdout)


def _tagless(stdout: str) -> list[str]:
    return [ln for ln in stdout.splitlines() if re.fullmatch(TAG_RE, ln)]


def test_real_mode_accepts_a_registered_value_restated(dry):
    r = _run(DRY_RUN="1", UPDATES=str(P7.T_P7), N_EVAL=str(P7.P7_N_EVAL))
    assert _tags(r) == _tags(dry)


@pytest.mark.parametrize("pin", [None, "", "HEAD", "abc123", "g" * 40, "1" * 39])
def test_real_mode_needs_a_pinned_commit(tmp_path, pin):
    """The box has no git history, so the pin is passed in, and a real run
    without a full hash is refused before anything is written."""
    env = {"OUT": str(tmp_path / "grid"), "STOP_AFTER_GUARDS": "1"}
    if pin is not None:
        env["GIT_COMMIT"] = pin
    r = _run(**env)
    assert r.returncode == 1
    assert "pinned commit" in r.stderr
    assert not (tmp_path / "grid").exists()


# ------------------------------------------------------------------ the stamp


def _guards_only(out: Path, **env) -> subprocess.CompletedProcess:
    """Run as far as the stamp and the science-tree guard, then stop: nothing
    is trained, in either mode."""
    return _run(OUT=str(out), STOP_AFTER_GUARDS="1", **env)


def test_stamp_carries_seed_range_steps_pin_and_science_trees(tmp_path):
    out = tmp_path / "grid"
    r = _guards_only(out, GIT_COMMIT=PIN_A)
    assert r.returncode == 0, r.stderr
    assert "Nothing was run" in r.stdout
    stamp = dict(
        ln.split(": ", 1) for ln in (out / "grid_params.txt").read_text().splitlines()
    )
    assert stamp["mode"] == "real" and stamp["phase"] == "7"
    assert int(stamp["updates"]) == P7.T_P7
    assert int(stamp["runs"]) == P7.K_P7 * len(P7.P7_ARMS)
    assert stamp["seeds"].split() == [str(s) for s in P7.P7_SEEDS]
    assert [a.split(":")[0] for a in stamp["arms"].split()] == list(P7.P7_ARMS)
    assert stamp["eval_steps"].split() == [str(s) for s in P7.P7_CKPT_EVAL_STEPS]
    assert (stamp["eval_seed"], stamp["eval_seed_2"]) == (
        str(P7.P7_EVAL_SEED),
        str(P7.P7_EVAL_SEED_2),
    )
    assert stamp["eval_config"] == P7.P7_EVAL_CONFIG
    assert int(stamp["n_eval"]) == P7.P7_N_EVAL
    assert stamp["git_commit"] == PIN_A
    assert {d: stamp[f"tree_{d}"] for d in SCIENCE_DIRS} == _pinned_trees()
    # Guards only: no run directory, no log, no manifest.
    assert sorted(p.name for p in out.iterdir()) == ["grid_params.txt"]


def test_resume_with_matching_parameters_is_allowed(tmp_path):
    out = tmp_path / "grid"
    assert _guards_only(out, GIT_COMMIT=PIN_A).returncode == 0
    r = _guards_only(out, GIT_COMMIT=PIN_A)
    assert r.returncode == 0, r.stderr
    assert "Resuming into" in r.stdout


def test_resume_under_a_different_pin_is_refused(tmp_path):
    """Two commits in one directory are two artifacts merged into one."""
    out = tmp_path / "grid"
    assert _guards_only(out, GIT_COMMIT=PIN_A).returncode == 0
    r = _guards_only(out, GIT_COMMIT=PIN_B)
    assert r.returncode == 1
    assert "DIFFERENT grid parameters" in r.stderr
    assert PIN_A in (out / "grid_params.txt").read_text()


def test_a_smoke_run_cannot_resume_into_a_real_directory(tmp_path):
    out = tmp_path / "grid"
    assert _guards_only(out, GIT_COMMIT=PIN_A).returncode == 0
    r = _guards_only(out, SMOKE="1")
    assert r.returncode == 1
    assert "DIFFERENT grid parameters" in r.stderr


@pytest.mark.parametrize(
    "changed", [{"UPDATES": "100"}, {"EVAL_STEPS": "50"}, {"N_EVAL": "8"}]
)
def test_smoke_resume_with_changed_parameters_is_refused(tmp_path, changed):
    out = tmp_path / "smoke"
    assert _guards_only(out, SMOKE="1").returncode == 0
    r = _guards_only(out, SMOKE="1", **changed)
    assert r.returncode == 1
    assert "DIFFERENT grid parameters" in r.stderr


# ------------------------------------------------------------- smoke refusals


def test_smoke_defaults_are_the_smoke_constants():
    r = _run(SMOKE="1", DRY_RUN="1")
    assert _tags(r) == [f"{arm}_s{P7.P7_SMOKE_SEED}" for arm in P7.P7_ARMS]
    assert "mode: smoke" in r.stdout
    assert f"updates: {P7.P7_SMOKE_UPDATES}" in r.stdout
    assert _header(r, "eval_steps").split() == [str(s) for s in P7.P7_SMOKE_EVAL_STEPS]
    assert f"n_episodes={P7.P7_SMOKE_N_EVAL} " in _header(r, "eval")
    # The real configs, so the box smoke exercises what the grid will train.
    assert _header(r, "arms").split() == [
        f"{arm}:{P7.P7_CONFIGS[arm]}" for arm in P7.P7_ARMS
    ]


def test_smoke_seed_is_not_a_science_seed():
    assert P7.P7_SMOKE_SEED != P7.P7_FLOOR_SEED
    assert P7.P7_SMOKE_SEED not in P7.P7_SEEDS
    assert max(P7.P7_SMOKE_EVAL_STEPS) < P7.P7_SMOKE_UPDATES < P7.T_P7


@pytest.mark.parametrize(
    "seeds",
    [
        str(P7.P7_FLOOR_SEED),
        str(P7.P7_SEED_FIRST),
        str(P7.P7_SEED_LAST),
        "120",
        f"{P7.P7_SMOKE_SEED} {P7.P7_SEED_FIRST}",
        "9002",
    ],
)
def test_smoke_refuses_any_seed_but_the_smoke_seed(seeds):
    r = _run(SMOKE="1", DRY_RUN="1", SEEDS=seeds)
    assert r.returncode == 1
    assert "a smoke run uses seed" in r.stderr
    assert not _tagless(r.stdout)


@pytest.mark.parametrize(
    "first,last,seed", [(101, 140, 101), (101, 140, 140), (5, 9, 7)]
)
def test_smoke_seed_guard_itself_refuses_science_seeds(first, last, seed):
    """The second line of defence, tested directly: were the smoke seed ever
    edited into the registered range, the job would still refuse."""
    for s, want in ((seed, 1), (0, 1), (first - 1, 0), (last + 1, 0)):
        call = f'source "{GUARDS}"; p7_refuse_smoke_seed {s} 0 {first} {last}'
        r = subprocess.run(["bash", "-c", call], capture_output=True, text=True)
        assert r.returncode == want, (s, r.stderr)


@pytest.mark.parametrize(
    "out",
    [
        "che/bench/results/phase7/grid",
        "che/bench/results/phase7/build/smoke",
        "che/bench/results/smoke",
        "p7_smoke",
        "./",
    ],
)
def test_smoke_refuses_an_output_inside_the_repository(out):
    r = _run(SMOKE="1", DRY_RUN="1", OUT=out)
    assert r.returncode == 1
    assert "inside the repository" in r.stderr
    r = _run(SMOKE="1", DRY_RUN="1", OUT=str(REPO_ROOT / out))
    assert r.returncode == 1


def test_smoke_refuses_a_phase7_results_directory_anywhere(tmp_path):
    """Even in another checkout: a smoke artifact never sits where a Phase-7
    result would."""
    r = _run(
        SMOKE="1", DRY_RUN="1", OUT=str(tmp_path / "che/bench/results/phase7/floors")
    )
    assert r.returncode == 1
    assert "phase7 results directory" in r.stderr
    assert _run(SMOKE="1", DRY_RUN="1", OUT=str(tmp_path / "ok")).returncode == 0


def test_script_must_run_from_the_repo_root(tmp_path):
    r = subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={**os.environ, "DRY_RUN": "1"},
    )
    assert r.returncode == 1 and "repo root" in r.stderr


# --------------------------------------------------------------- no peeking


def test_script_computes_no_cross_arm_quantity_and_reads_no_outcome():
    body = _body()
    for forbidden in (
        "m62_report",
        "p6_unblind",
        "p6_post_analysis",
        "p6_secondary",
        "p7_unblind",
        "p7_floor_report",
        "--unblind",
        "floors.json",
        "metrics'",
        'metrics"',
        "completion",
        "survival",
        "mean_return",
    ):
        assert forbidden not in body, (
            f"{forbidden!r} in the grid script: it computes no cross-arm "
            "quantity and reads no outcome"
        )
    # The only keys it reads back from an eval JSON.
    assert set(re.findall(r"s\['(\w+)'\]", body)) == {"ckpt_step", "seed", "n_episodes"}


def test_trainer_and_harness_stdout_never_reach_the_console():
    """Both print per-arm means. Every invocation must send stdout to a log."""
    body = _body()
    calls = re.findall(
        r"python -m che\.(?:train\.ippo|eval\.harness) \\\n(?:.*\\\n)*.*", body
    )
    calls = [c for c in calls if "--help" not in c]
    assert len(calls) == 2, calls
    for call in calls:
        assert re.search(r'> "\$LOGS/[^"]+\.out\.log" 2> "\$LOGS/', call), call


def test_manifest_library_is_reused_unchanged():
    assert 'source "$HERE/lib_run_manifest.sh"' in _body()
    lib = "che/scripts/lib_run_manifest.sh"
    if not _has_commit("ae1c390"):
        pytest.skip("no git history here")
    assert _git(REPO_ROOT, "diff", "--stat", "ae1c390", "--", lib) == ""


# ------------------------------------------------------- the science tree


def _git(cwd: Path, *args: str) -> str:
    r = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


def _has_commit(rev: str) -> bool:
    r = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"],
        cwd=REPO_ROOT,
        capture_output=True,
    )
    return r.returncode == 0


def _pinned_trees() -> dict[str, str]:
    rows = [
        ln.split()
        for ln in TREE_FILE.read_text().splitlines()
        if ln.strip() and not ln.startswith("#")
    ]
    return {sub: h for sub, h in rows}


def _tree_hash(root: Path, sub: str) -> subprocess.CompletedProcess:
    call = f'source "{GUARDS}"; p7_tree_hash "$1" "$2"'
    return subprocess.run(
        ["bash", "-c", call, "_", str(root), sub], capture_output=True, text=True
    )


def _check(root: Path, expected: Path) -> subprocess.CompletedProcess:
    call = f'source "{GUARDS}"; p7_science_tree_check "$1" "$2"'
    return subprocess.run(
        ["bash", "-c", call, "_", str(root), str(expected)],
        capture_output=True,
        text=True,
    )


def test_pin_file_names_exactly_the_three_science_directories():
    assert tuple(_pinned_trees()) == SCIENCE_DIRS


def test_pin_file_is_the_committed_science_tree():
    """The file ships inside the commit it describes, so it must equal HEAD's
    trees: a change to che/env, che/train or che/eval fails here."""
    if not _has_commit("HEAD"):
        pytest.skip("no git history here — identity is asserted before shipping")
    for sub, want in _pinned_trees().items():
        assert _git(REPO_ROOT, "rev-parse", f"HEAD:{sub}") == want, sub


def test_working_files_hash_to_the_pin():
    """What the job itself checks before any run, here and on the box."""
    r = _check(REPO_ROOT, TREE_FILE)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [
        f"tree_{sub}: {h}" for sub, h in _pinned_trees().items()
    ]


def test_recorded_diff_against_the_phase6_tree_is_the_docstring_change():
    text = DIFF_FILE.read_text()
    assert re.findall(r"^diff --git a/(\S+)", text, re.M) == ["che/env/config.py"]
    changed = [
        ln
        for ln in text.splitlines()
        if ln[:1] in "+-" and not ln.startswith(("+++", "---"))
    ]
    assert len(changed) == 4 and all("onfiguration" in ln for ln in changed)
    if not _has_commit(PHASE6_UNBLIND_TREE):
        pytest.skip("no git history here")
    live = _git(REPO_ROOT, "diff", PHASE6_UNBLIND_TREE, "HEAD", "--", *SCIENCE_DIRS)
    assert live == text.strip()


@pytest.fixture
def toy_repo(tmp_path) -> Path:
    root = tmp_path / "toy"
    (root / "pkg" / "sub").mkdir(parents=True)
    (root / "pkg" / "a.py").write_text("A = 1\n")
    (root / "pkg" / "sub" / "b.py").write_text("B = 2\n")
    (root / "other.py").write_text("C = 3\n")
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "toy")
    return root


def test_tree_hash_of_working_files_is_gits_own_tree_hash(toy_repo):
    """The claim the guard rests on: no history is needed. A scratch index
    over the working files reproduces the commit's tree hash exactly, and a
    fresh 'git init' over the same files (the box) gives the same hash."""
    want = _git(toy_repo, "rev-parse", "HEAD:pkg")
    assert _tree_hash(toy_repo, "pkg").stdout.strip() == want
    fresh = toy_repo.parent / "fresh"
    fresh.mkdir()
    subprocess.run(["cp", "-r", str(toy_repo / "pkg"), str(fresh)], check=True)
    _git(fresh, "init", "-q")
    assert _tree_hash(fresh, "pkg").stdout.strip() == want
    # The scratch index left the real one alone.
    assert _git(toy_repo, "status", "--porcelain") == ""


def test_tree_hash_ignores_bytecode_and_sees_everything_else(toy_repo):
    want = _git(toy_repo, "rev-parse", "HEAD:pkg")
    cache = toy_repo / "pkg" / "sub" / "__pycache__"
    cache.mkdir()
    (cache / "b.cpython-312.pyc").write_bytes(b"\x00bytecode")
    (toy_repo / "pkg" / "a.pyc").write_bytes(b"\x00")
    assert _tree_hash(toy_repo, "pkg").stdout.strip() == want, "bytecode must not count"

    (toy_repo / "other.py").write_text("C = 4\n")
    assert _tree_hash(toy_repo, "pkg").stdout.strip() == want, "outside the directory"

    (toy_repo / "pkg" / "sub" / "b.py").write_text("B = 3\n")
    edited = _tree_hash(toy_repo, "pkg").stdout.strip()
    assert edited and edited != want, "an edited file must change the hash"

    (toy_repo / "pkg" / "sub" / "b.py").write_text("B = 2\n")
    assert _tree_hash(toy_repo, "pkg").stdout.strip() == want
    (toy_repo / "pkg" / "new.py").write_text("D = 5\n")
    assert _tree_hash(toy_repo, "pkg").stdout.strip() != want, "an added file counts"


def test_science_tree_check_refuses_a_changed_tree(toy_repo):
    expected = toy_repo.parent / "expected.txt"
    lines = [f"{d} {_git(toy_repo, 'rev-parse', 'HEAD:pkg')}" for d in ("pkg",) * 3]
    expected.write_text("# three rows, as the real file\n" + "\n".join(lines) + "\n")
    assert _check(toy_repo, expected).returncode == 0
    (toy_repo / "pkg" / "a.py").write_text("A = 2\n")
    r = _check(toy_repo, expected)
    assert r.returncode == 1
    assert "differs from the pinned science tree" in r.stderr


def test_science_tree_check_needs_a_git_repository(tmp_path):
    (tmp_path / "pkg").mkdir()
    r = _check(tmp_path, TREE_FILE)
    assert r.returncode == 1 and "git init" in r.stderr


# ------------------------------------------------------------- end to end

# Every control path of the job on a tiny config, on CPU: train, the final
# eval, checkpoint evals from OLDER retained steps, the second draw, archive,
# manifest, resume, the interrupted-run path and the orphan refusal. The
# config retains more checkpoints than the harness's own default of three, so
# this also shows that evaluating the final step first does not prune the
# older checkpoints the later evals and the archive need.
TINY = """\
env:
  grid_size: 16
  n_agents: 4
  horizon: 256
  obs_window: 9
  n_food: 8
theta:
  beta: 0.35
  kappa_A: 0.0
  kappa_B: 0.0
  delta: 0.0
  death_penalty: 0.0
  iota: 0.0
  sigma_s: 1.0
  eta: 0.5
train:
  n_envs: 2
  pop_size: 2
  rollout_len: 32
  n_minibatches: 2
  ckpt_interval: 1
  ckpt_max_to_keep: 5
"""
E2E_UPDATES = 5
E2E_STEP = 1


def _e2e(out: Path, cfg: Path, **over) -> subprocess.CompletedProcess:
    return _run(
        SMOKE="1",
        OUT=str(out),
        SMOKE_CONFIG=str(cfg),
        UPDATES=str(E2E_UPDATES),
        EVAL_STEPS=str(E2E_STEP),
        N_EVAL="4",
        THETA_STAR="che/configs/debug.yaml",
        MIN_FREE_GB="0",
        # A real but trivial test: the pre-flight must genuinely run and pass.
        OWED_TESTS="che/tests/test_p7_grid.py::test_smoke_seed_is_not_a_science_seed",
        **over,
    )


@pytest.mark.slow
def test_end_to_end_runs_evaluates_archives_and_resumes(tmp_path):
    cfg = tmp_path / "tiny.yaml"
    cfg.write_text(TINY)
    out = tmp_path / "smoke"
    r = _e2e(out, cfg)
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-4000:]
    assert "SMOKE COMPLETE" in r.stdout and "THIS IS NOT A RESULT" in r.stdout

    tags = [f"{arm}_s{P7.P7_SMOKE_SEED}" for arm in P7.P7_ARMS]
    for tag in tags:
        for stem in (f"eval_{tag}", f"evalu_{tag}_u{E2E_STEP}", f"eval2_{tag}"):
            assert (out / f"{stem}.json").is_file(), stem
            assert (out / f"{stem}.npz").is_file(), stem
        assert len((out / f"{tag}.jsonl").read_text().splitlines()) == E2E_UPDATES
        assert (out / ".manifest" / f"{tag}.done").is_file()
        assert not (out / f"ckpt_{tag}").exists(), "raw ckpt dir not reclaimed"
        # Every retained step is in the archive, the old ones included.
        listing = subprocess.run(
            ["tar", "--zstd", "-tf", str(out / f"ckpt_{tag}.tar.zst")],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        steps = set(re.findall(rf"^ckpt_{tag}/(\d+)/$", listing, re.M))
        assert steps == {str(s) for s in range(1, E2E_UPDATES + 1)}

    lines = (out / "SHA256_CKPT.txt").read_text().splitlines()
    assert len(lines) == len(tags)
    timings = (out / "timings.txt").read_text().splitlines()
    assert len(timings) == 5 * len(tags)
    assert {t.split("_", 1)[0] for t in timings} == {
        "train",
        "eval",
        "evalu",
        "eval2",
        "archive",
    }
    assert (out / "science_tree_diff_41b11cd.txt").read_text() == DIFF_FILE.read_text()

    # No outcome on the console: neither stream names a metric.
    for stream in (r.stdout, r.stderr):
        for word in ("completion", "survival", "return", "deaths"):
            assert word not in stream, f"{word!r} reached the console"
    # ...while the logs, which nobody reads on the box, do hold the stdout.
    assert (out / "logs" / f"eval_{tags[0]}.out.log").stat().st_size > 0

    # Resume: everything is complete, so nothing is trained.
    r2 = _e2e(out, cfg)
    assert r2.returncode == 0, r2.stdout[-3000:] + r2.stderr[-3000:]
    assert r2.stdout.count("complete and verified") >= len(tags)
    prov = (out / "provenance.txt").read_text()
    assert prov.count("run: Phase-7 grid") == 2, "provenance must accumulate"
    assert "ran_this_invocation: 0   skipped_complete: 3" in prov
    assert (out / "SHA256_CKPT.txt").read_text().splitlines() == lines

    # An interrupted run: no manifest entry, partial artifacts on disk. The
    # re-run costs exactly that one run and starts it from a clean slate.
    victim = tags[1]
    (out / ".manifest" / f"{victim}.done").unlink()
    (out / f"ckpt_{victim}").mkdir()
    (out / f"{victim}.jsonl").write_text('{"update": 1}\n')
    r3 = _e2e(out, cfg)
    assert r3.returncode == 0, r3.stdout[-3000:] + r3.stderr[-3000:]
    assert (
        "ran_this_invocation: 1   skipped_complete: 2"
        in (out / "provenance.txt").read_text()
    )
    assert len((out / f"{victim}.jsonl").read_text().splitlines()) == E2E_UPDATES
    assert len((out / "timings.txt").read_text().splitlines()) == 5 * len(tags)
    assert len((out / "SHA256_CKPT.txt").read_text().splitlines()) == len(tags)

    # An artifact with no verified archive behind it is refused.
    (out / f"evalu_iso_s{P7.P7_SMOKE_SEED + 1}_u{E2E_STEP}.json").write_text("{}")
    r4 = _e2e(out, cfg)
    assert r4.returncode == 1
    assert "ORPHANED ARTIFACT" in r4.stderr
