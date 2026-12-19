"""Phase-7 UNBLIND: the one-look instrument for Γ₄ and Γ at the second budget.

Design: phase7_design_v1.md sections 2-4 (REGISTERED 2026-12-19). Written,
tested on SYNTHETIC artifacts only, and committed before any Phase-7 run
exists, so no reading rule below could be chosen with a number in view.
Every number it applies comes from che/scripts/p7_constants.py.

What it applies, and where the design registers it:

  FAMILY     {Γ₄, Γ} x {completion, survival} at θ*, Šidák-corrected
             (section 2). Γ₄ = JOINT − ISO-4, Γ = JOINT − ISO.
  STATISTIC  estimate = mean(treatment) − mean(control) over the k seeds of
             each arm; sd = sqrt(s_a²/k + s_b²/k) from the GRID'S OWN per-arm
             seed dispersion, UNPAIRED; normal z; reject iff |z| > z_α; Šidák
             CI = estimate ± z_α·sd; exclusion bound X = (z_α + z_0.8)·sd. The
             t critical value is printed, not applied.
  R1         every member is reported; "rejects negative" needs a rejection,
             and a negative estimate that does not reject is a null.
  R2         composition (Γ₄), per co-primary: the three registered rows.
  R3         persistence (Γ), per co-primary: the four registered rows where
             Phase 6 rejected (survival); where Phase 6 was a null
             (completion), Γ is read as R2 reads Γ₄.
  R4         an asymmetry statement needs |z_null| + z_α < |z_reject|.
  R5         budget robustness: Γ(t) over the registered final-half points;
             robust iff every point estimate shares one nonzero sign. On a
             member that does not reject, UNSTABLE is what a null produces.
  R6         nothing in Phase 6 is relabelled and no Phase-6 artifact is
             opened: the Phase-6 numbers used are constants with ledger rows.
  R7         no new bar: nothing outside the family carries a decision.
  D1-D7      the descriptive blocks (section 4), at the descriptive level,
             not family-corrected, labelled.
  F4, F5     realized power beside every member; seed sd against the floor.

It REFUSES to run unless
  - the freeze record names the current commit, no tracked file differs from
    it and no untracked Python file exists (design S6);
  - the grid and floor stamps are the registration's, field for field, with
    the pinned science tree;
  - every expected run of both artifacts has a manifest entry and an archive
    whose sha256 matches it (lib_run_manifest.sh, re-done here);
  - the floor report exists, is the report of these floors under these
    constants, and its verdict is PROCEED;
  - every eval was taken at the step, seed, episode count and config asked.
A smoke artifact is refused: it is not science and there is nothing to read.

WHAT IT CANNOT SEE is printed in every report (CLAUDE.md, 2026-08-10).

S6, the freeze: once, on a clean tree, at the commit to freeze.

  uv run python -m che.scripts.p7_unblind --freeze \\
      --freeze-record che/bench/results/phase7/analysis_freeze.txt \\
      --out che/bench/results/phase7/unblind \\
      --attest "<the owner's attestation that no Phase-7 mean has been read>"

S7, the one look:

  uv run python -m che.scripts.p7_unblind --unblind \\
      --grid che/bench/results/phase7/grid \\
      --floors che/bench/results/phase7/floors \\
      --freeze-record che/bench/results/phase7/analysis_freeze.txt \\
      --out che/bench/results/phase7/unblind

Every look is appended to <out>/UNBLIND_LOG.txt with the commit and the time:
a second look is a recorded second look, not a silent one.

Exit status: 0 = done, 1 = refused.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import math
import re
import statistics
import subprocess
import sys
from pathlib import Path
from statistics import NormalDist

from che.scripts import p7_constants as P7
from che.scripts import p7_floor_report as FR

_N = NormalDist()
REPO_ROOT = Path(__file__).resolve().parents[2]

GRID_STAMP = "grid_params.txt"
REPORT_JSON = "p7_unblind.json"
REPORT_MD = "p7_unblind_report.md"
LOOK_LOG = "UNBLIND_LOG.txt"
FREEZE_FIELDS = ("phase", "frozen_commit", "frozen_utc", "attestation")
EXIT_OK = 0
EXIT_REFUSED = 1

Z_ALPHA = P7.Z_ALPHA_P7
Z_POWER = P7.Z_POWER_P7
# Descriptive intervals (design section 4): two-sided at the descriptive
# level, NOT family-corrected.
Z_DESC = _N.inv_cdf((1.0 + P7.P7_DESCRIPTIVE_LEVEL) / 2.0)

ALL_METRICS = (*P7.P7_METRICS, *P7.P7_D4_METRICS)
ALL_CONTRASTS = (*P7.P7_CONTRASTS, P7.P7_B_HAT)
# DECISION: D5 names no bin. Curves are binned to this many updates, and the
# report prints every CURVE_PRINT_EVERY-th update; the JSON carries every bin.
# Presentation only: nothing reads a bin as a result.
CURVE_BIN = 100
CURVE_PRINT_EVERY = 500

METRIC_NAME = {
    "completion": "completion",
    "survival_rate": "survival",
    "episode_return": "episode return",
    "deaths_fire": "fire deaths per episode",
}
ARM_NAME = {"iso": "ISO", "joint": "JOINT", "iso4": "ISO-4"}
CONTRAST_NAME = {"gamma4": "Γ₄", "gamma": "Γ", "b_hat": "B̂"}
OUTCOME_TEXT = {"NULL": "null", "REJECTS_POS": "REJECTS +", "REJECTS_NEG": "REJECTS −"}


class Refusal(Exception):
    """A structural refusal: the look does not happen."""


# ------------------------------------------------------------------ the freeze


def _read_fields(path: Path, missing: str) -> dict[str, str]:
    """A "key: value" text record, as the job scripts stamp them."""
    if not path.is_file():
        raise Refusal(f"{path} is missing: {missing}.")
    fields: dict[str, str] = {}
    for line in path.read_text().splitlines():
        key, sep, value = line.partition(": ")
        if not sep:
            raise Refusal(f"unreadable line {line!r} in {path}.")
        fields[key] = value
    return fields


def git_state() -> tuple[str, list[str]]:
    """(HEAD, what differs from it).

    Counted: every tracked file that is modified, staged or deleted, and every
    untracked Python file (run from the repository root, an untracked module
    can shadow an import). NOT counted: other untracked files. The freeze
    record and the report this instrument writes are new files, and neither
    is code that runs."""

    def git(*args: str) -> str:
        try:
            done = subprocess.run(
                ["git", *args],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                check=True,
            )
        except (OSError, subprocess.CalledProcessError) as err:
            raise Refusal(
                f"cannot read the git state ({err}): the freeze cannot be checked."
            ) from err
        return done.stdout

    head = git("rev-parse", "HEAD").strip()
    dirty = []
    for line in git("status", "--porcelain", "--untracked-files=all").splitlines():
        if not line.strip():
            continue
        if line.startswith("??") and not line.rstrip('"').endswith(".py"):
            continue
        dirty.append(line)
    return head, dirty


def read_freeze(path: Path) -> dict[str, str]:
    record = _read_fields(
        path, "the analysis tree has not been frozen (design S6; see --freeze)"
    )
    missing = [key for key in FREEZE_FIELDS if not record.get(key, "").strip()]
    if missing:
        raise Refusal(f"{path} has no {', '.join(missing)}.")
    if record["phase"] != "7":
        raise Refusal(f"{path} is not a Phase-7 freeze record.")
    if not re.fullmatch(r"[0-9a-f]{40}", record["frozen_commit"]):
        raise Refusal(f"{path}: frozen_commit is not a full commit hash.")
    return record


def check_freeze(path: Path) -> dict[str, str]:
    """Design S6: the look runs on the frozen analysis commit, and no other."""
    record = read_freeze(path)
    head, dirty = git_state()
    if head != record["frozen_commit"]:
        raise Refusal(
            f"the current commit is {head}, and the frozen analysis commit is "
            f"{record['frozen_commit']} ({path}). The look runs on the frozen "
            "tree, never on a later one."
        )
    if dirty:
        raise Refusal(
            f"{len(dirty)} path(s) differ from the frozen commit "
            f"(first: {dirty[0].strip()}). The code that reads the grid must be "
            "the code that was frozen."
        )
    return record


def write_freeze(path: Path, out: Path, attestation: str) -> dict[str, str]:
    """S6: record the current commit as the frozen analysis commit.

    The record is written beside the results and stays uncommitted until the
    look is over: committing it would move HEAD off the commit it names."""
    attestation = attestation.strip()
    if not attestation or "\n" in attestation:
        raise Refusal(
            "--attest needs one line: the owner's attestation that no Phase-7 "
            "per-arm or cross-arm mean has been read (design S6)."
        )
    if path.exists():
        raise Refusal(
            f"{path} already exists. A second freeze is never silent: remove "
            "the record deliberately, and say why in the decision log."
        )
    if (out / LOOK_LOG).exists():
        raise Refusal(
            f"{out / LOOK_LOG} exists: a look has been logged. Freezing after "
            "a look is not a freeze."
        )
    head, dirty = git_state()
    if dirty:
        raise Refusal(
            f"{len(dirty)} path(s) differ from HEAD (first: {dirty[0].strip()}). "
            "Commit first: the freeze names a commit, not a working tree."
        )
    record = {
        "phase": "7",
        "frozen_commit": head,
        "frozen_utc": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
        "attestation": attestation,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{key}: {value}\n" for key, value in record.items()))
    return record


# ------------------------------------------------------------------ the stamps


def registered_grid_stamp() -> dict[str, str]:
    """What a real grid job stamps (run_p7_grid.sh, stamp_now), derived from
    the registration. The pinned commit and the science-tree hashes are
    checked separately."""
    return {
        "phase": "7",
        "mode": "real",
        "updates": str(P7.T_P7),
        "runs": str(P7.K_P7 * len(P7.P7_ARMS)),
        "seeds": " ".join(str(seed) for seed in P7.P7_SEEDS),
        "arms": " ".join(f"{arm}:{P7.P7_CONFIGS[arm]}" for arm in P7.P7_ARMS),
        "n_eval": str(P7.P7_N_EVAL),
        "eval_seed": str(P7.P7_EVAL_SEED),
        "eval_seed_2": str(P7.P7_EVAL_SEED_2),
        "eval_config": P7.P7_EVAL_CONFIG,
        "eval_steps": " ".join(str(step) for step in P7.P7_CKPT_EVAL_STEPS),
    }


def check_grid_stamp(stamp: dict[str, str]) -> None:
    """The artifact must be THE registered grid, not merely a grid."""
    want = registered_grid_stamp()
    missing = [key for key in (*want, "git_commit") if key not in stamp]
    if missing:
        raise Refusal(f"the grid stamp has no {', '.join(missing)}.")
    if stamp["mode"] != "real":
        raise Refusal(
            f"the grid stamp says mode {stamp['mode']!r}. A smoke artifact is "
            "not science: this instrument does not read it."
        )
    wrong = [
        f"{key} is {stamp[key]!r}, registered {value!r}"
        for key, value in want.items()
        if stamp[key] != value
    ]
    if wrong:
        raise Refusal(
            "the grid stamp does not match the registration "
            "(che/scripts/p7_constants.py): " + "; ".join(wrong)
        )
    if not re.fullmatch(r"[0-9a-f]{40}", stamp["git_commit"]):
        raise Refusal("the grid stamp carries no pinned commit.")
    for sub, tree in FR.pinned_trees().items():
        if stamp.get(f"tree_{sub}") != tree:
            raise Refusal(
                f"the grid stamp's {sub} tree is not the pinned science tree."
            )


# --------------------------------------------------------------- the manifests


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_manifest(out: Path, tags: list[str]) -> None:
    """lib_run_manifest.sh's manifest_assert_all, re-done off-instance.

    Every expected run has a manifest entry and an archive whose sha256 is
    the one the entry recorded when the run finished; SHA256_CKPT.txt lists
    exactly those archives with those hashes. Existence is not integrity:
    the archives are hashed here, so they must be on this machine."""
    aggregate = out / "SHA256_CKPT.txt"
    if not aggregate.is_file():
        raise Refusal(f"{aggregate} is missing: the job did not finish.")
    listed: dict[str, str] = {}
    for line in aggregate.read_text().splitlines():
        parts = line.split()
        if len(parts) == 2 and re.fullmatch(r"[0-9a-f]{64}", parts[0]):
            listed[Path(parts[1]).name] = parts[0]
    want = {f"ckpt_{tag}.tar.zst" for tag in tags}
    if set(listed) != want:
        odd = sorted(set(listed) ^ want)
        raise Refusal(
            f"{aggregate} does not list exactly the {len(want)} expected "
            f"archives (first difference: {odd[0]})."
        )
    for tag in tags:
        entry = out / ".manifest" / f"{tag}.done"
        archive = out / f"ckpt_{tag}.tar.zst"
        fields = entry.read_text().split() if entry.is_file() else []
        if not fields:
            raise Refusal(f"{out}: {tag} has no manifest entry. Not a complete run.")
        if not (archive.is_file() and archive.stat().st_size > 0):
            raise Refusal(
                f"{archive} is missing or empty. Bring the artifact back in "
                "full: the manifest is verified against the archives."
            )
        if _sha256(archive) != fields[0]:
            raise Refusal(f"{archive} does not match the hash its run recorded.")
        if listed[archive.name] != fields[0]:
            raise Refusal(f"{aggregate} and the manifest entry of {tag} disagree.")


# ------------------------------------------------------------------ the floors


def check_floors(floors_dir: Path) -> tuple[dict[str, str], dict[str, dict]]:
    """The floor artifact and its report (design S3), re-checked.

    Returns the stamp and the floors, RECOMPUTED from the artifact. The report
    on disk must be the report of exactly these floors under the current
    constants, and it must say PROCEED."""
    try:
        stamp = FR.read_stamp(floors_dir)
        mode = FR.check_stamp(stamp)
        if mode != "real":
            raise Refusal(
                "the floor artifact is a smoke artifact. It grades nothing and "
                "this instrument does not read it."
            )
        arms = list(P7.P7_ARMS)
        tags = [
            f"{arm}_rep{rep}" for arm in arms for rep in range(1, P7.P7_FLOOR_REPS + 1)
        ]
        verify_manifest(floors_dir, tags)
        floors = {arm: FR._arm_floor(floors_dir, arm, stamp) for arm in arms}
    except FR.FloorReportError as err:
        raise Refusal(f"floors: {err}") from err

    path = floors_dir / FR.REPORT_JSON
    if not path.is_file():
        raise Refusal(
            f"{path} is missing: the floor report (design S3) has not been "
            "written. Run che.scripts.p7_floor_report first."
        )
    report = json.loads(path.read_text())
    if report.get("mode") != "real":
        raise Refusal(f"{path} is not the report of a real floor artifact.")
    want = {
        "t": P7.T_P7,
        "k": P7.K_P7,
        "sidak_m": P7.SIDAK_M_P7,
        "z_alpha": P7.Z_ALPHA_P7,
        "power_stop": P7.P7_POWER_STOP,
        "targets": dict(P7.P7_TARGETS),
    }
    got = {key: report.get("constants", {}).get(key) for key in want}
    if got != want:
        raise Refusal(f"{path} was written under other constants. Re-run it.")
    for arm in arms:
        for metric in P7.P7_METRICS:
            recorded = report.get("floors", {}).get(arm, {}).get(metric, {}).get("sd")
            if recorded is None or not math.isclose(
                recorded, floors[arm][metric]["sd"], rel_tol=1e-9, abs_tol=1e-15
            ):
                raise Refusal(
                    f"{path} is not the report of this floor artifact "
                    f"({arm} {metric} differs). Re-run it."
                )
    # DECISION: a STOP verdict refuses the look. Design section 5 (F3) puts
    # the STOP before any grid run and hands k back to the owner, so a grid
    # read under a floor report that says STOP is outside the registration.
    if report.get("verdict") != "PROCEED":
        raise Refusal(
            f"the floor report's verdict is {report.get('verdict')!r}, not "
            "PROCEED (design section 5, F3: STOP before any grid run; the "
            "owner re-rules k)."
        )
    return stamp, floors


# ------------------------------------------------------------------- the evals


def read_eval(path: Path, step: int, seed: int) -> dict[str, float]:
    """One eval's per-metric means, with every per-run guard re-applied.

    The grid asserted step, seed and episode count when it wrote the file. A
    reader that trusts that is a reader that would also count a swapped file."""
    if not path.is_file():
        raise Refusal(f"{path.name} is missing: the grid is not complete.")
    summary = json.loads(path.read_text())
    got = (
        summary.get("ckpt_step"),
        summary.get("seed"),
        summary.get("n_episodes"),
        summary.get("config"),
    )
    want = (step, seed, P7.P7_N_EVAL, P7.P7_EVAL_CONFIG)
    if got != want:
        raise Refusal(
            f"{path.name} was evaluated at (step, seed, episodes, config) = "
            f"{got}; the registration says {want}."
        )
    values: dict[str, float] = {}
    for metric in ALL_METRICS:
        try:
            value = float(summary["metrics"][metric]["mean"])
        except (KeyError, TypeError, ValueError) as err:
            raise Refusal(f"{path.name} has no {metric}.") from err
        if not math.isfinite(value):
            raise Refusal(f"{path.name}: {metric} is not finite.")
        values[metric] = value
    return values


def _stem(tag: str, step: int, draw: int) -> str:
    """The file a grid run wrote for this eval (run_p7_grid.sh, eval_stems)."""
    if draw == 2:
        return f"eval2_{tag}"
    if step == P7.T_P7:
        return f"eval_{tag}"
    return f"evalu_{tag}_u{step}"


def load_arms(grid: Path, step: int, draw: int = 1) -> dict[str, dict[str, list]]:
    """Per-seed means of every arm at one step, in seed order. Draw 2 is the
    second eval draw (O4), which exists at the final step only."""
    seed = P7.P7_EVAL_SEED if draw == 1 else P7.P7_EVAL_SEED_2
    arms: dict[str, dict[str, list]] = {}
    for arm in P7.P7_ARMS:
        rows = [
            read_eval(grid / f"{_stem(f'{arm}_s{s}', step, draw)}.json", step, seed)
            for s in P7.P7_SEEDS
        ]
        arms[arm] = {metric: [row[metric] for row in rows] for metric in ALL_METRICS}
    return arms


def _log_curve(path: Path) -> dict[str, dict[int, float]]:
    """One run's training-surface curve per co-primary: the mean of what was
    logged in each CURVE_BIN-update bin. Episode metrics are logged only on
    updates that finished an episode, so a bin averages what it has."""
    if not path.is_file():
        raise Refusal(f"{path.name} is missing: the grid is not complete.")
    bins: dict[str, dict[int, list[float]]] = {m: {} for m in P7.P7_METRICS}
    rows = 0
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        rows += 1
        end = math.ceil(int(row["update"]) / CURVE_BIN) * CURVE_BIN
        for metric in P7.P7_METRICS:
            y = row.get(metric)
            if isinstance(y, int | float) and math.isfinite(y):
                bins[metric].setdefault(end, []).append(float(y))
    if rows != P7.T_P7:
        raise Refusal(
            f"{path.name} logs {rows} updates, not {P7.T_P7}: not a complete run."
        )
    return {
        metric: {end: statistics.fmean(v) for end, v in sorted(per.items())}
        for metric, per in bins.items()
    }


# --------------------------------------------------------------- the statistic


def contrast(control: list[float], treatment: list[float]) -> dict:
    """mean(treatment) − mean(control) between two arms of k seeds, UNPAIRED.

    Graded on the contrast's own SE, sqrt(s_a²/k + s_b²/k), from the two
    arms' seed dispersion (CLAUDE.md, amendment of 2026-08-03). The arms
    share seed integers, and that creates no pairs. Descriptive fields only:
    family_member() adds the decision, and nothing else may."""
    k = len(control)
    if k != len(treatment) or k < 2:
        raise Refusal(f"unbalanced or degenerate arms: {k} and {len(treatment)} seeds.")
    sd_control, sd_treatment = statistics.stdev(control), statistics.stdev(treatment)
    estimate = statistics.fmean(treatment) - statistics.fmean(control)
    sd = FR.sd_contrast(sd_control, sd_treatment, k)
    return {
        "k": k,
        "mean_control": statistics.fmean(control),
        "mean_treatment": statistics.fmean(treatment),
        "sd_control": sd_control,
        "sd_treatment": sd_treatment,
        "estimate": estimate,
        "sd": sd,
        "z": estimate / sd if sd > 0 else None,
        "sign": "+" if estimate > 0 else "-" if estimate < 0 else "0",
        "ci_descriptive": [estimate - Z_DESC * sd, estimate + Z_DESC * sd],
    }


def family_member(c: dict, metric: str) -> dict:
    """The registered decision on one member (design section 2; R1)."""
    if c["z"] is None:
        raise Refusal(
            f"zero seed dispersion in both arms on {metric}: the registered z "
            "is undefined. Not a case the design rules on."
        )
    estimate, sd, z = c["estimate"], c["sd"], c["z"]
    reject = abs(z) > Z_ALPHA
    if not reject:
        outcome = "NULL"  # R1: a negative estimate that does not reject is a null
    else:
        outcome = "REJECTS_POS" if estimate > 0 else "REJECTS_NEG"
    return {
        **c,
        "z_alpha": Z_ALPHA,
        "p_two_sided": 2.0 * (1.0 - _N.cdf(abs(z))),
        "reject": reject,
        "outcome": outcome,
        "ci_sidak": [estimate - Z_ALPHA * sd, estimate + Z_ALPHA * sd],
        "exclusion_x": FR.mde80(sd),
        "target": P7.P7_TARGETS[metric],
        # F4: realized power, from the grid's own dispersion. Reported beside
        # the result and never re-engineered.
        "realized_power": FR.power_at(P7.P7_TARGETS[metric], sd),
    }


def t_critical(dof: int, z: float = Z_ALPHA) -> float:
    """Two-sided t critical value at the family's per-comparison alpha, by the
    Cornish-Fisher expansion of the normal quantile. PRINTED, NOT APPLIED
    (design section 2): the registered statistic is the normal z."""
    g1 = (z**3 + z) / 4
    g2 = (5 * z**5 + 16 * z**3 + 3 * z) / 96
    g3 = (3 * z**7 + 19 * z**5 + 17 * z**3 - 15 * z) / 384
    return z + g1 / dof + g2 / dof**2 + g3 / dof**3


# ------------------------------------------------------------ the reading rules


def _interval(pair: list[float]) -> str:
    return f"[{pair[0]:+.4f}, {pair[1]:+.4f}]"


def read_r2(member: dict, metric: str) -> dict:
    """R2: composition (Γ₄), one co-primary. The registered sentences."""
    name, t = METRIC_NAME[metric], P7.T_P7
    if member["outcome"] == "NULL":
        return {
            "label": "NULL_EXCLUSION",
            "sentence": (
                f"At matched active share, no composition effect on {name} is "
                f"detectable at T = {t}."
            ),
            "note": (
                f"Šidák CI {_interval(member['ci_sidak'])} and X₄ = "
                f"{member['exclusion_x']:.4f} are quoted as an EXCLUSION, never "
                "as an absence."
            ),
        }
    if member["outcome"] == "REJECTS_POS":
        return {
            "label": "COMPOSITION_RAISES",
            "sentence": (
                "At matched active share, training on the couplings together "
                f"raises {name} at T = {t}."
            ),
            "note": (
                f"Stated at abstract level BESIDE Phase 6's T = {P7.P7_D1_STEP} "
                'null. Never "at convergence".'
            ),
        }
    return {
        "label": "JOINT_LOWER",
        "sentence": (
            f"At matched active share, JOINT's {name} is lower than ISO-4's at T = {t}."
        ),
        "note": "",
    }


def read_r3(gamma: dict, gamma4: dict, metric: str) -> dict:
    """R3: persistence (Γ), one co-primary, read against Γ₄ on that metric."""
    name, t = METRIC_NAME[metric], P7.T_P7
    rejected6, row6 = P7.P6_GAMMA_REJECTED[metric]
    if not rejected6:
        # Design section 3, R3, last paragraph: Phase 6's Γ on this metric was
        # a null, so the "Phase-6 sign" rows do not apply and Γ is read as R2
        # reads Γ₄. R2's sentences name Γ₄ and matched active share; these
        # carry R2's structure to JOINT against ISO and are labelled as such.
        basis = (
            f"Phase 6's Γ on {name} was a null ({row6}), so the Phase-6-sign "
            "rows do not apply: read as R2 reads Γ₄. Transposed from R2; not "
            "a registered sentence."
        )
        if gamma["outcome"] == "NULL":
            return {
                "label": "NULL_EXCLUSION",
                "sentence": f"No Γ effect on {name} is detectable at T = {t}.",
                "note": (
                    f"Šidák CI {_interval(gamma['ci_sidak'])} and X = "
                    f"{gamma['exclusion_x']:.4f} are quoted as an EXCLUSION, "
                    f"never as an absence. {basis}"
                ),
            }
        higher = gamma["outcome"] == "REJECTS_POS"
        return {
            "label": gamma["outcome"],
            "sentence": (
                f"JOINT's {name} is {'higher' if higher else 'lower'} than "
                f"ISO's at T = {t}."
            ),
            "note": basis,
        }

    point6, row = P7.P6_POINT_ESTIMATES[("gamma", metric)]
    sign6 = "+" if point6 > 0 else "-"
    if not gamma["reject"]:
        return {
            "label": "NOT_DETECTABLE",
            "sentence": f"The Phase-6 {name} difference is not detectable at T = {t}.",
            "note": (
                f"X = {gamma['exclusion_x']:.4f} is quoted as an EXCLUSION "
                f"(Šidák CI {_interval(gamma['ci_sidak'])}), never as an absence."
            ),
        }
    if gamma["sign"] != sign6:
        return {
            "label": "REVERSAL",
            "sentence": "Reported as a reversal between budgets.",
            "note": (
                f"Γ rejects with sign {gamma['sign']} at T = {t}; Phase 6's Γ "
                f"had sign {sign6} at T = {P7.P7_D1_STEP} ({row}). Both are "
                "reported, each with its budget named (R6)."
            ),
        }
    if gamma4["reject"] and gamma4["sign"] == gamma["sign"]:
        return {
            "label": "PERSISTS_AND_SURVIVES",
            "sentence": (
                f"The gain persists, and at T = {t} it survives the correction."
            ),
            "note": 'R2\'s "rejects +" row applies.',
        }
    why = (
        "Γ₄ rejects with the opposite sign"
        if gamma4["reject"]
        else "Γ₄'s Šidák CI includes 0"
    )
    return {
        "label": "PERSISTS_DOES_NOT_SURVIVE",
        "sentence": (
            f"The Phase-6 gain persists at T = {t} and again does not survive "
            "the inert-share correction."
        ),
        "note": (
            f"{why}. The §7-proposal-1 qualifier, carried over verbatim: no "
            "composition wording without it."
        ),
    }


def read_r4(members: dict[str, dict]) -> dict:
    """R4: the asymmetry falsifier for ONE contrast (metric -> member).

    A statement that one co-primary moves while the other does not needs
    |z_null| + z_α < |z_reject|. Without it each metric is reported
    separately and no asymmetry is claimed."""
    rejecting = [metric for metric in P7.P7_METRICS if members[metric]["reject"]]
    if len(rejecting) != 1:
        return {
            "applicable": False,
            "label": "NOT_APPLICABLE",
            "why": (
                "both co-primaries reject"
                if rejecting
                else "neither co-primary rejects"
            ),
        }
    (moving,) = rejecting
    (still,) = [metric for metric in P7.P7_METRICS if metric != moving]
    lhs = abs(members[still]["z"]) + Z_ALPHA
    rhs = abs(members[moving]["z"])
    return {
        "applicable": True,
        "label": "ASYMMETRY_PERMITTED" if lhs < rhs else "NO_ASYMMETRY_CLAIM",
        "rule": "|z_null| + z_alpha < |z_reject|",
        "null_metric": still,
        "reject_metric": moving,
        "lhs": lhs,
        "rhs": rhs,
        "passes": lhs < rhs,
    }


def read_r5(points: list[dict], member: dict) -> dict:
    """R5: budget-robust iff every point estimate shares one nonzero sign."""
    if [p["t"] for p in points] != list(P7.P7_GAMMA_T_STEPS):
        raise Refusal("R5 reads the registered Γ(t) steps and no others.")
    signs = [p["sign"] for p in points]
    stable = signs[0] != "0" and len(set(signs)) == 1
    return {
        "label": "BUDGET_ROBUST" if stable else "UNSTABLE",
        "stable": stable,
        "signs": signs,
        "t_disagreeing": [p["t"] for p in points if p["sign"] != signs[-1]],
        "member_rejects": member["reject"],
        # Accepted in advance (design R5): on a member that does not reject,
        # chance flips read UNSTABLE, and that is what a null produces.
        "null_caveat": (not stable) and (not member["reject"]),
    }


# ---------------------------------------------------------------- the analysis


def _members(arms: dict, contrasts: tuple, metrics: tuple) -> dict:
    """name -> metric -> contrast(control, treatment). Descriptive fields."""
    return {
        name: {
            metric: contrast(arms[control][metric], arms[treatment][metric])
            for metric in metrics
        }
        for name, treatment, control in contrasts
    }


def learning_curves(grid: Path) -> dict:
    """D5: per arm and co-primary, the seed mean and seed sd of each bin."""
    curves: dict = {metric: {} for metric in P7.P7_METRICS}
    for arm in P7.P7_ARMS:
        runs = [_log_curve(grid / f"{arm}_s{seed}.jsonl") for seed in P7.P7_SEEDS]
        for metric in P7.P7_METRICS:
            rows = []
            for end in sorted(set().union(*(run[metric] for run in runs))):
                values = [run[metric][end] for run in runs if end in run[metric]]
                rows.append(
                    {
                        "update": end,
                        "mean": statistics.fmean(values),
                        "seed_sd": statistics.stdev(values)
                        if len(values) > 1
                        else None,
                        "n_seeds": len(values),
                    }
                )
            curves[metric][arm] = rows
    return curves


def beat_reproducibility(family: dict, at_t: dict, floors: dict) -> dict:
    """F5: seed dispersion against the artifact's own floor, per arm and
    metric; and each member's estimate against the FLOOR-basis sd of its
    contrast. Reported as in Phase 6. The floors are the hurdle; the test
    variance is the seed dispersion."""
    arms: dict = {}
    for arm in P7.P7_ARMS:
        arms[arm] = {}
        for metric in P7.P7_METRICS:
            seed_sd = statistics.stdev(at_t[arm][metric])
            floor_sd = floors[arm][metric]["sd"]
            arms[arm][metric] = {
                "seed_sd": seed_sd,
                "floor_sd": floor_sd,
                "ratio": seed_sd / floor_sd if floor_sd > 0 else None,
            }
    members: dict = {}
    for name, treatment, control in P7.P7_CONTRASTS:
        members[name] = {}
        for metric in P7.P7_METRICS:
            basis = FR.sd_contrast(
                floors[treatment][metric]["sd"], floors[control][metric]["sd"]
            )
            estimate = family[name][metric]["estimate"]
            members[name][metric] = {
                "floor_basis_sd": basis,
                "estimate_over_floor_sd": abs(estimate) / basis if basis > 0 else None,
            }
    return {"arms": arms, "members": members}


def analyse(grid: Path, floors: dict[str, dict]) -> dict:
    """Everything the design registers to be read, from one verified grid."""
    steps = sorted({*P7.P7_GAMMA_T_STEPS, P7.P7_D1_STEP, P7.P7_D2_STEP})
    by_step = {step: load_arms(grid, step) for step in steps}
    at_t = by_step[P7.T_P7]
    second = load_arms(grid, P7.T_P7, draw=2)

    family = {
        name: {metric: family_member(c, metric) for metric, c in per.items()}
        for name, per in _members(at_t, P7.P7_CONTRASTS, P7.P7_METRICS).items()
    }
    r2 = {m: read_r2(family["gamma4"][m], m) for m in P7.P7_METRICS}
    r3 = {m: read_r3(family["gamma"][m], family["gamma4"][m], m) for m in P7.P7_METRICS}
    r4 = {name: read_r4(family[name]) for name in family}
    r5: dict = {}
    for name, treatment, control in P7.P7_CONTRASTS:
        r5[name] = {}
        for metric in P7.P7_METRICS:
            points = [
                {
                    "t": step,
                    **contrast(
                        by_step[step][control][metric],
                        by_step[step][treatment][metric],
                    ),
                }
                for step in P7.P7_GAMMA_T_STEPS
            ]
            verdict = read_r5(points, family[name][metric])
            r5[name][metric] = {"points": points, **verdict}

    d1: dict = {}
    at_d1 = _members(by_step[P7.P7_D1_STEP], ALL_CONTRASTS, P7.P7_METRICS)
    for name, per in at_d1.items():
        d1[name] = {}
        for metric, c in per.items():
            point6, row = P7.P6_POINT_ESTIMATES[(name, metric)]
            low, high = c["ci_descriptive"]
            d1[name][metric] = {
                **c,
                "phase6_point": point6,
                "ledger_row": row,
                "consistent": low <= point6 <= high,
            }
    d7: dict = {}
    for name, per in _members(second, P7.P7_CONTRASTS, P7.P7_METRICS).items():
        d7[name] = {}
        for metric, c in per.items():
            first = family[name][metric]
            d7[name][metric] = {
                **c,
                "first_draw_estimate": first["estimate"],
                "first_draw_ci": first["ci_descriptive"],
                "second_minus_first": c["estimate"] - first["estimate"],
            }
    d6 = {
        arm: {
            metric: {
                "mean": statistics.fmean(at_t[arm][metric]),
                "seed_sd": statistics.stdev(at_t[arm][metric]),
                "headroom": 1.0 - statistics.fmean(at_t[arm][metric]),
            }
            for metric in P7.P7_METRICS
        }
        for arm in P7.P7_ARMS
    }
    return {
        "family": family,
        "r2": r2,
        "r3": r3,
        "r4": r4,
        "r5": r5,
        "descriptive": {
            "d1": d1,
            "d2": _members(by_step[P7.P7_D2_STEP], P7.P7_CONTRASTS, P7.P7_METRICS),
            "d3": _members(at_t, (P7.P7_B_HAT,), P7.P7_METRICS)[P7.P7_B_HAT[0]],
            "d4": _members(at_t, P7.P7_CONTRASTS, P7.P7_D4_METRICS),
            "d5": learning_curves(grid),
            "d6": d6,
            "d7": d7,
        },
        "beat_reproducibility": beat_reproducibility(family, at_t, floors),
        "per_seed": {arm: at_t[arm] for arm in P7.P7_ARMS},
    }


# ------------------------------------------------------------------ the report


def _label(name: str, metric: str) -> str:
    return f"{CONTRAST_NAME[name]} {METRIC_NAME[metric]}"


def _arms_of(name: str) -> str:
    (pair,) = [(t, c) for n, t, c in ALL_CONTRASTS if n == name]
    return f"{ARM_NAME[pair[0]]} − {ARM_NAME[pair[1]]}"


def _z(z: float | None) -> str:
    return "n/a" if z is None else f"{z:+.2f}"


def _sign(sign: str) -> str:
    return "−" if sign == "-" else sign


def _desc_row(label: str, c: dict) -> str:
    return (
        f"| {label} | {c['mean_control']:.4f} | {c['mean_treatment']:.4f} | "
        f"{c['estimate']:+.4f} | {c['sd']:.5f} | {_z(c['z'])} | "
        f"{_interval(c['ci_descriptive'])} |"
    )


def render(res: dict) -> str:
    const, art, an = res["constants"], res["artifacts"], res["analysis"]
    desc = an["descriptive"]
    t, k = const["t"], const["k"]
    level = f"{const['descriptive_level']:.0%}".replace("%", " %")
    flag_at = f"{const['power_flag']:.0%}".replace("%", " %")
    targets = ", ".join(
        f"{METRIC_NAME[m]} {const['targets'][m]}" for m in P7.P7_METRICS
    )
    desc_head = [
        "| contrast | control mean | treatment mean | estimate | sd | z "
        f"| {level} CI |",
        "|---|---|---|---|---|---|---|",
    ]
    L: list[str] = []

    L += [
        f"# Phase-7 UNBLIND: Γ₄ and Γ at θ*, T = {t} (design sections 2-4)",
        "",
        f"- look {res['look']}, {res['timestamp']}",
        f"- frozen analysis commit {res['freeze']['frozen_commit']}",
        f"- S6 attestation ({res['freeze']['frozen_utc']}): "
        f"{res['freeze']['attestation']}",
        f"- grid: {art['grid']}, pinned commit {art['grid_pin']}, card "
        f"{', '.join(art['grid_cards']) or 'not recorded'}",
        f"- floors: {art['floors']}, pinned commit {art['floors_pin']}, card "
        f"{', '.join(art['floors_cards']) or 'not recorded'}",
    ]
    if art["grid_pin"] != art["floors_pin"]:
        L.append(
            "- NOTE: the floors and the grid ran from different pinned commits. "
            "Both stamps carry the pinned science tree."
        )
    L += [
        "",
        f"Family {{Γ₄, Γ}} × {{completion, survival}}, Šidák m = "
        f"{const['sidak_m']}, z_α = {const['z_alpha']:.4f}. Each estimate is "
        f"mean(treatment) − mean(control) over k = {k} seeds per arm "
        f"({const['seed_first']}–{const['seed_last']}, the same integers in "
        "every arm). sd = √(s_a²/k + s_b²/k) from the grid's own per-arm seed "
        "dispersion, UNPAIRED. The statistic is the normal z; a member rejects "
        "iff |z| > z_α. Every interval is CONDITIONAL on the common eval draw "
        f"(eval seed {const['eval_seed']} × {const['n_eval']} episodes at θ*). "
        f'T = {t} is a second fixed budget; never "at convergence".',
        "",
        "## R1: the confirmatory family, every member",
        "",
        "| member | control mean | treatment mean | sd control | sd treatment "
        "| estimate | sd | z | p | decision | Šidák CI | X (MDE80) "
        "| realized power |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, per in an["family"].items():
        for metric, m in per.items():
            flag = " UNDERPOWERED" if m["realized_power"] < const["power_flag"] else ""
            L.append(
                f"| {_label(name, metric)} ({_arms_of(name)}) | "
                f"{m['mean_control']:.4f} | {m['mean_treatment']:.4f} | "
                f"{m['sd_control']:.4f} | {m['sd_treatment']:.4f} | "
                f"{m['estimate']:+.4f} | {m['sd']:.5f} | {m['z']:+.2f} | "
                f"{m['p_two_sided']:.4g} | {OUTCOME_TEXT[m['outcome']]} | "
                f"{_interval(m['ci_sidak'])} | {m['exclusion_x']:.4f} | "
                f"{m['realized_power']:.1%}{flag} |"
            )
    L += [
        "",
        "A negative estimate that does not reject is a null (R1). X = "
        f"(z_α + z_0.8)·sd = {const['mde_factor']:.4f}·sd is an exclusion "
        "bound, never an absence. Realized power (F4) is at the registered "
        f"targets ({targets}), from the grid's own seed dispersion: reported, "
        f"never re-engineered. UNDERPOWERED marks realized power below {flag_at}: "
        "a flag, not a decision.",
        "",
        f"The statistic is the registered normal z. The t critical value at "
        f"{const['t_dof']} degrees of freedom and the same α is "
        f"{const['t_critical']:.4f}, against z_α = {const['z_alpha']:.4f}: "
        "stated, not applied.",
        "",
        "## R2: composition (Γ₄), per co-primary",
        "",
    ]
    for metric, r in an["r2"].items():
        L.append(
            f"- **{METRIC_NAME[metric]}: {r['label']}.** {r['sentence']} "
            f"{r['note']}".rstrip()
        )
    L += ["", "## R3: persistence (Γ), per co-primary", ""]
    for metric, r in an["r3"].items():
        L.append(
            f"- **{METRIC_NAME[metric]}: {r['label']}.** {r['sentence']} "
            f"{r['note']}".rstrip()
        )
    L += ["", "## R4: the asymmetry falsifier, per contrast", ""]
    for name, r in an["r4"].items():
        head = f"- **{CONTRAST_NAME[name]}: {r['label']}.**"
        if not r["applicable"]:
            L.append(
                f"{head} {r['why'].capitalize()}: no asymmetry statement is at issue."
            )
            continue
        moving, still = METRIC_NAME[r["reject_metric"]], METRIC_NAME[r["null_metric"]]
        rule = (
            f"{moving} rejects and {still} does not. |z_null| + z_α = "
            f"{r['lhs']:.3f} against |z_reject| = {r['rhs']:.3f}"
        )
        if r["passes"]:
            L.append(
                f"{head} {rule}: the falsifier passes. A statement that {moving} "
                f"moves while {still} does not is permitted for this contrast."
            )
        else:
            L.append(
                f"{head} {rule}: the falsifier FAILS. Each metric is reported "
                "separately and no asymmetry is claimed."
            )
    steps = const["gamma_t_steps"]
    L += [
        "",
        f"## R5: budget robustness, Γ(t) at t = {steps[0]} … {steps[-1]} "
        f"({len(steps)} points)",
        "",
        f"Budget-robust iff all {len(steps)} point estimates share one nonzero "
        f"sign. The rule reads signs only; the {level} intervals are descriptive. "
        f"t = {t} is the grid's own eval, the family estimate itself.",
        "",
    ]
    for name, per in an["r5"].items():
        for metric, r in per.items():
            L += [
                f"### {_label(name, metric)}: {r['label']}",
                "",
                f"| t | estimate | sd | {level} CI |",
                "|---|---|---|---|",
            ]
            for p in r["points"]:
                L.append(
                    f"| {p['t']} | {p['estimate']:+.4f} | {p['sd']:.5f} | "
                    f"{_interval(p['ci_descriptive'])} |"
                )
            L += [
                "",
                f"signs {' '.join(_sign(s) for s in r['signs'])}; steps whose "
                f"sign differs from T = {t}: {r['t_disagreeing'] or 'none'}.",
            ]
            if r["null_caveat"]:
                L.append(
                    f"This member does not reject at T = {t}. Chance flips read "
                    "UNSTABLE, and this reading is what a null produces, not a "
                    "finding (accepted in advance; design R5)."
                )
            elif r["stable"] and not r["member_rejects"]:
                L.append(
                    f"The rule reads signs only. This member's decision at "
                    f"T = {t} is a null (R1); a stable sign is not a rejection."
                )
            L.append("")
    L += [
        "## R6, R7: what this report does not do",
        "",
        "Phase 7 relabels nothing in Phase 6. Branch B, the inert-share "
        'qualifier and the "sign unstable over the final half" suffix stand as '
        f"the fixed-budget result at T* = {const['d1_step']}; Phase 7 is "
        "reported beside it as a second, longer budget, and where the two "
        "disagree both are reported, each with its budget named. No Phase-6 "
        "artifact was opened: the Phase-6 numbers used here are constants with "
        "their ledger rows. Nothing below this line carries a decision, and no "
        "magnitude threshold is applied to B̂ or to any descriptive item, now "
        "or later.",
        "",
        "## Descriptive blocks: out of family, they decide nothing",
        "",
        f"{level} intervals, NOT family-corrected.",
        "",
        f"### D1: replication of Phase 6 at t = {const['d1_step']}, on seeds "
        f"{const['seed_first']}–{const['seed_last']} (descriptive)",
        "",
        desc_head[0] + " Phase-6 point | reading |",
        desc_head[1] + "---|---|",
    ]
    for name, per in desc["d1"].items():
        for metric, c in per.items():
            reading = "consistent" if c["consistent"] else "NOT consistent"
            L.append(
                _desc_row(f"{_label(name, metric)} ({_arms_of(name)})", c)
                + f" {c['phase6_point']:+.4f} ({c['ledger_row']}) | "
                f"{reading} with Phase 6 |"
            )
    L += [
        "",
        '"Consistent with Phase 6" iff the Phase-6 point estimate lies inside '
        f"the new {level} CI. Caveats: a different rented unit of the same card "
        f"model; at T = {const['d1_step']} dispersion, k = {k} resolves "
        "completion poorly (design Appendix B).",
        "",
        f"### D2: t = {const['d2_step']} (descriptive)",
        "",
        *desc_head,
    ]
    for name, per in desc["d2"].items():
        for metric, c in per.items():
            L.append(_desc_row(f"{_label(name, metric)} ({_arms_of(name)})", c))
    b_hat = P7.P7_B_HAT[0]
    L += [
        "",
        f"### D3: B̂ = {_arms_of(b_hat)} at T = {t} (descriptive; no threshold)",
        "",
        *desc_head,
    ]
    for metric, c in desc["d3"].items():
        L.append(_desc_row(_label(b_hat, metric), c))
    L += [
        "",
        "B̂ = Γ − Γ₄ is determined by the family members and is not in the family.",
        "",
        f"### D4: episode return and fire deaths per episode at T = {t} (descriptive)",
        "",
        *desc_head,
    ]
    for name, per in desc["d4"].items():
        for metric, c in per.items():
            L.append(_desc_row(f"{_label(name, metric)} ({_arms_of(name)})", c))
    L += [
        "",
        "Return is what training optimizes: task reward minus the death penalty.",
        "",
        "### D5: training-surface learning curves, seed mean ± seed sd (descriptive)",
        "",
        "Read from the training logs (training mixture, sampled actions), not "
        f"from the eval at θ*. Each row is the bin of {CURVE_BIN} updates ending "
        "at that update; every bin is in the JSON.",
        "",
    ]
    for metric, per in desc["d5"].items():
        L += [
            f"**{METRIC_NAME[metric]}**",
            "",
            "| update | " + " | ".join(ARM_NAME[arm] for arm in per) + " |",
            "|---|" + "---|" * len(per),
        ]
        ends = sorted({row["update"] for rows in per.values() for row in rows})
        for end in ends:
            if end % CURVE_PRINT_EVERY:
                continue
            cells = []
            for rows in per.values():
                hit = [row for row in rows if row["update"] == end]
                if not hit:
                    cells.append("no data")
                elif hit[0]["seed_sd"] is None:
                    cells.append(f"{hit[0]['mean']:.4f}")
                else:
                    cells.append(f"{hit[0]['mean']:.4f} ± {hit[0]['seed_sd']:.4f}")
            L.append(f"| {end} | " + " | ".join(cells) + " |")
        L.append("")
    L += [
        f"### D6: per-arm θ* means at T = {t}, with headroom (descriptive; no "
        "ceiling threshold)",
        "",
        "| arm | metric | mean | seed sd | headroom (1 − mean) |",
        "|---|---|---|---|---|",
    ]
    for arm, per in desc["d6"].items():
        for metric, v in per.items():
            L.append(
                f"| {ARM_NAME[arm]} | {METRIC_NAME[metric]} | {v['mean']:.4f} | "
                f"{v['seed_sd']:.4f} | {v['headroom']:.4f} |"
            )
    L += [
        "",
        f"### D7: the second eval draw at T = {t} (eval seed "
        f"{const['eval_seed_2']} × {const['n_eval']} episodes; descriptive)",
        "",
        f"| member | first draw | first draw {level} CI | second draw | "
        f"second draw {level} CI | second − first |",
        "|---|---|---|---|---|---|",
    ]
    for name, per in desc["d7"].items():
        for metric, c in per.items():
            L.append(
                f"| {_label(name, metric)} | {c['first_draw_estimate']:+.4f} | "
                f"{_interval(c['first_draw_ci'])} | {c['estimate']:+.4f} | "
                f"{_interval(c['ci_descriptive'])} | "
                f"{c['second_minus_first']:+.4f} |"
            )
    L += [
        "",
        "Shows how much the intervals depend on the common draw. It corrects "
        "nothing: every decision above is read on the first draw.",
        "",
        "## F5: beat-reproducibility hurdle",
        "",
        "The floors are the hurdle, not the test variance.",
        "",
        "| arm | metric | seed sd | floor sd | seed sd / floor sd |",
        "|---|---|---|---|---|",
    ]
    beat = an["beat_reproducibility"]
    for arm, per in beat["arms"].items():
        for metric, v in per.items():
            ratio = "zero floor" if v["ratio"] is None else f"{v['ratio']:.2f}×"
            L.append(
                f"| {ARM_NAME[arm]} | {METRIC_NAME[metric]} | {v['seed_sd']:.5f} | "
                f"{v['floor_sd']:.5f} | {ratio} |"
            )
    L += [
        "",
        "| member | floor-basis sd | \\|estimate\\| / floor-basis sd |",
        "|---|---|---|",
    ]
    for name, per in beat["members"].items():
        for metric, v in per.items():
            ratio = (
                "zero floor"
                if v["estimate_over_floor_sd"] is None
                else f"{v['estimate_over_floor_sd']:.2f}×"
            )
            L.append(
                f"| {_label(name, metric)} | {v['floor_basis_sd']:.5f} | {ratio} |"
            )
    L += [
        "",
        f"A seed/floor ratio below 1 is estimator noise at "
        f"{const['floor_reps']} reps, not a finding.",
        "",
        "## What this instrument is blind to",
        "",
        "- **Arm-symmetric effects.** Every contrast is a difference between "
        "arms. Whatever is present in all arms cancels and is invisible here; "
        "silence about it is not evidence of its absence.",
        "- **The eval draw.** Every decision and interval conditions on one "
        f"common draw (eval seed {const['eval_seed']} × {const['n_eval']} "
        "episodes) and carries training-seed variance only. D7 shows a second "
        "draw; it is descriptive and corrects nothing.",
        "- **Ceiling compression.** Near the ceiling differences compress, and "
        "an exclusion bounds absolute points, not the share of remaining "
        "headroom. D6 reports headroom; no threshold grades it.",
        f"- **NOT a convergence claim.** T = {t} is a second fixed budget. D5 "
        "shows the training-surface curves; nothing here says they are flat.",
        "- **Recorded is not graded.** D1–D7, B̂, return and fire deaths are "
        "outside the family and carry no decision.",
        "- **D1 is cross-unit and cross-phase.** The Phase-6 numbers come from "
        "another rented unit.",
        "- **The unit.** cards.txt records the card model, not the unit. That "
        "every run shared one unit is the run log's statement.",
        "- **Where θ* sits.** θ* is still Medium (design section 10, item 4). "
        "This answers the budget objection only.",
        "- **How the question was chosen.** After the Phase-6 unblind, with "
        "every Phase-6 result known. The outcomes read here were unseen.",
        "",
    ]
    return "\n".join(L)


# -------------------------------------------------------------------- the look


def _cards(out: Path) -> list[str]:
    path = out / "cards.txt"
    if not path.is_file():
        return []
    return sorted(
        {
            line.split("\t")[0]
            for line in path.read_text().splitlines()
            if line.strip() and not line.startswith("#")
        }
    )


def constants() -> dict:
    dof = 2 * P7.K_P7 - 2
    return {
        "t": P7.T_P7,
        "k": P7.K_P7,
        "seed_first": P7.P7_SEED_FIRST,
        "seed_last": P7.P7_SEED_LAST,
        "sidak_m": P7.SIDAK_M_P7,
        "alpha_family": P7.P7_ALPHA_FAMILY,
        "z_alpha": Z_ALPHA,
        "z_power": Z_POWER,
        "mde_factor": Z_ALPHA + Z_POWER,
        "t_dof": dof,
        "t_critical": t_critical(dof),
        "descriptive_level": P7.P7_DESCRIPTIVE_LEVEL,
        "z_descriptive": Z_DESC,
        "targets": dict(P7.P7_TARGETS),
        "power_flag": P7.P7_POWER_STOP,
        "gamma_t_steps": list(P7.P7_GAMMA_T_STEPS),
        "d1_step": P7.P7_D1_STEP,
        "d2_step": P7.P7_D2_STEP,
        "eval_seed": P7.P7_EVAL_SEED,
        "eval_seed_2": P7.P7_EVAL_SEED_2,
        "n_eval": P7.P7_N_EVAL,
        "floor_reps": P7.P7_FLOOR_REPS,
        "phase6_points": {
            f"{name}/{metric}": {"point": point, "ledger_row": row}
            for (name, metric), (point, row) in P7.P6_POINT_ESTIMATES.items()
        },
    }


def run(
    grid: Path, floors_dir: Path, freeze_record: Path, out: Path, unblind: bool
) -> tuple[dict, str]:
    """The look. Every guard runs before a single outcome is read."""
    if not unblind:
        raise Refusal(
            "--unblind was not given. The look is a human-gated step on a "
            "frozen tree (design S6, S7)."
        )
    freeze = check_freeze(freeze_record)
    stamp = _read_fields(grid / GRID_STAMP, "this is not a run_p7_grid.sh directory")
    check_grid_stamp(stamp)
    floor_stamp, floors = check_floors(floors_dir)
    verify_manifest(
        grid, [f"{arm}_s{seed}" for seed in P7.P7_SEEDS for arm in P7.P7_ARMS]
    )
    analysis = analyse(grid, floors)

    log = out / LOOK_LOG
    look = 1 + (len(log.read_text().splitlines()) if log.is_file() else 0)
    res = {
        "phase": 7,
        "instrument": "p7_unblind",
        "look": look,
        "timestamp": _dt.datetime.now(_dt.UTC).isoformat(timespec="seconds"),
        "freeze": freeze,
        "artifacts": {
            "grid": str(grid),
            "grid_pin": stamp["git_commit"],
            "grid_cards": _cards(grid),
            "floors": str(floors_dir),
            "floors_pin": floor_stamp["git_commit"],
            "floors_cards": _cards(floors_dir),
        },
        "constants": constants(),
        "floors": floors,
        "analysis": analysis,
    }
    text = render(res)
    out.mkdir(parents=True, exist_ok=True)
    (out / REPORT_JSON).write_text(json.dumps(res, indent=1) + "\n")
    (out / REPORT_MD).write_text(text)
    decisions = " ".join(
        f"{name}/{metric}={member['outcome']}"
        for name, per in analysis["family"].items()
        for metric, member in per.items()
    )
    with log.open("a") as handle:
        handle.write(
            f"{res['timestamp']}  look {look}  git {freeze['frozen_commit']}  "
            f"grid={grid}  floors={floors_dir}  {decisions}\n"
        )
    return res, text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--freeze",
        action="store_true",
        help="S6: record the current commit as the frozen analysis commit",
    )
    parser.add_argument(
        "--attest", default="", help="with --freeze: the owner's attestation, one line"
    )
    parser.add_argument(
        "--unblind", action="store_true", help="S7: REQUIRED for the look; it is logged"
    )
    parser.add_argument("--grid", type=Path, help="the run_p7_grid.sh directory")
    parser.add_argument("--floors", type=Path, help="the run_p7_floors.sh directory")
    parser.add_argument("--freeze-record", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.freeze:
            if args.unblind:
                raise Refusal(
                    "--freeze and --unblind are two steps (S6 and S7), never "
                    "one command."
                )
            record = write_freeze(args.freeze_record, args.out, args.attest)
            print(f"FROZEN: {record['frozen_commit']} recorded in {args.freeze_record}")
            print("Do not commit the record before the look: the look runs AT this")
            print("commit. Transcribe the attestation into docs/decision_log.md first.")
            return EXIT_OK
        if args.grid is None or args.floors is None:
            raise Refusal("the look needs --grid and --floors.")
        _, text = run(
            args.grid, args.floors, args.freeze_record, args.out, args.unblind
        )
    except Refusal as err:
        print(f"REFUSED: {err}", file=sys.stderr)
        return EXIT_REFUSED
    print(text, end="")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
