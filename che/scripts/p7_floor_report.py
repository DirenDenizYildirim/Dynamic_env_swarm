"""Phase-7 floor report: floors, upper-bound power and the one STOP rule.

Design: phase7_design_v1.md section 5 (REGISTERED 2026-12-19). The Phase-7
counterpart of m62_report.py, which stays untouched: it is the provenance of
the Phase-6 floors. Reads the directory run_p7_floors.sh wrote and reports:

  FLOORS  per arm and per co-primary metric, the sd across identical reps at
          one seed. Run-to-run nondeterminism, NOT seed spread.
  POWER   for each member of the registered family, an UPPER BOUND on the
          power at k = K_P7 seeds and the Sidak-corrected z, at the
          registered targets, on the contrast's own SE,
          sqrt((sigma_a^2 + sigma_b^2) / k). An upper bound because the
          confirmatory test's variance is the grid's seed dispersion, which
          contains the floor and more.
  STOP    the ONLY stop rule (F3): the P7_STOP_MEMBER upper-bound power below
          P7_POWER_STOP -> STOP before any grid run; the owner re-rules k.
          Completion members below it carry the pre-stated UNDERPOWERED flag
          and stop nothing.
  DRIFT   over the final P7_DRIFT_TAIL updates, per arm against its own floor
          (F6). REPORTED ONLY: it grades nothing.
  COST    measured train / eval / archive seconds, and the projected cost of
          the floors, the grid and the checkpoint evals at the rate given on
          the command line. An estimate: it changes no verdict.

NO-PEEKING (F2). Outcome means are suppressed MECHANICALLY: one function
reads the per-rep values and returns their dispersion only. No mean, no
per-rep value, no minimum and no maximum reaches stdout, the text report or
the JSON. The raw values stay in the eval files, which this report does not
copy.

WHAT THIS REPORT CANNOT SEE. Floors are identical runs at one seed, so they
say nothing about seed-to-seed spread: the power here is a ceiling, never an
expectation. Drift is read from the training log (training mixture, sampled
actions), not from the eval at theta*.

It REFUSES a directory whose stamp is not the registration's, an incomplete
set of reps, and an eval taken at another step, seed or episode count. It
does not re-hash the archives: the job script and the off-instance pull do.
A smoke artifact (SMOKE=1) goes through the same arithmetic and gets NO
verdict.

Exit status: 0 = PROCEED, or a smoke artifact; 3 = STOP (F3); 1 = refused.

  uv run python -m che.scripts.p7_floor_report --out <dir> --rate <USD/GPU-h>
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from pathlib import Path
from statistics import NormalDist

from che.scripts import p7_constants as P7

_N = NormalDist()
_HOUR = 3600.0

STAMP_NAME = "floor_params.txt"
REPORT_JSON = "floor_report.json"
REPORT_TXT = "floor_report.txt"
SCIENCE_TREE_FILE = Path(__file__).with_name("p7_science_tree.txt")
EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_STOP = 3
TIMED = ("train", "eval", "archive")
RULE = "=" * 72


class FloorReportError(Exception):
    """The directory is not a complete, registered Phase-7 floor artifact."""


# ------------------------------------------------------------- the arithmetic


def sd_contrast(sigma_a: float, sigma_b: float, k: int = P7.K_P7) -> float:
    """SE of a contrast of two k-seed arm means: the COMBINED-variance form
    (CLAUDE.md, amendment of 2026-08-03), never one arm's sigma * sqrt(2/k)."""
    return math.sqrt((sigma_a**2 + sigma_b**2) / k)


def power_at(effect: float, sd: float, z_alpha: float = P7.Z_ALPHA_P7) -> float:
    """Power to detect "effect" at the two-sided family-corrected alpha.

    Phi(effect/sd - z_alpha), as m62_report.py and the design's Appendix B.
    The opposite-tail term Phi(-effect/sd - z_alpha) is left out; at the 0.80
    threshold it is below 1e-8. A zero sd returns 1.0, the limit: identical
    reps bound nothing, and the caller says so.
    """
    # DECISION: 1.0, not NaN, for a zero floor. The rule is "below the
    # threshold -> STOP", identical reps are not below it, and a NaN would
    # read as neither; the report flags the bound as vacuous instead.
    if sd <= 0.0:
        return 1.0
    return _N.cdf(effect / sd - z_alpha)


def mde80(sd: float, z_alpha: float = P7.Z_ALPHA_P7) -> float:
    """The 80 %-power minimum detectable effect (CLAUDE.md, 2026-08-02)."""
    return (z_alpha + P7.Z_POWER_P7) * sd


def _slope(points: list[tuple[int, float]]) -> float:
    """OLS slope of y on the UPDATE NUMBER, so per update by construction.

    Episode metrics are logged only on updates that finished an episode, so
    the series is gappy; a regression on position would return a slope per
    logged point (the M6.2 defect m62_report.py records)."""
    n = len(points)
    mx = sum(x for x, _ in points) / n
    my = sum(y for _, y in points) / n
    den = sum((x - mx) ** 2 for x, _ in points)
    if not den:
        return 0.0
    return sum((x - mx) * (y - my) for x, y in points) / den


# ------------------------------------------------------------------ the stamp


def read_stamp(out: Path) -> dict[str, str]:
    path = out / STAMP_NAME
    if not path.is_file():
        raise FloorReportError(
            f"{path} is missing: this is not a run_p7_floors.sh directory."
        )
    stamp: dict[str, str] = {}
    for line in path.read_text().splitlines():
        key, sep, value = line.partition(": ")
        if not sep:
            raise FloorReportError(f"unreadable stamp line {line!r} in {path}")
        stamp[key] = value
    return stamp


def registered_stamp() -> dict[str, str]:
    """What a real floor job stamps, derived from the registration. The pinned
    commit and the science-tree hashes are checked separately."""
    return {
        "phase": "7",
        "job": "floors",
        "mode": "real",
        "updates": str(P7.T_P7),
        "reps": str(P7.P7_FLOOR_REPS),
        "runs": str(P7.P7_FLOOR_REPS * len(P7.P7_ARMS)),
        "floor_seed": str(P7.P7_FLOOR_SEED),
        "arms": " ".join(f"{arm}:{P7.P7_CONFIGS[arm]}" for arm in P7.P7_ARMS),
        "n_eval": str(P7.P7_N_EVAL),
        "eval_seed": str(P7.P7_EVAL_SEED),
        "eval_config": P7.P7_EVAL_CONFIG,
    }


def pinned_trees() -> dict[str, str]:
    if not SCIENCE_TREE_FILE.is_file():
        raise FloorReportError(f"{SCIENCE_TREE_FILE} is missing.")
    rows = [
        line.split()
        for line in SCIENCE_TREE_FILE.read_text().splitlines()
        if line.strip() and not line.startswith("#")
    ]
    return {sub: tree for sub, tree in rows}


def _positive_int(stamp: dict[str, str], key: str) -> int:
    if not re.fullmatch(r"[1-9]\d*", stamp[key]):
        raise FloorReportError(
            f"stamp {key} is {stamp[key]!r}, not a positive integer."
        )
    return int(stamp[key])


def check_stamp(stamp: dict[str, str]) -> str:
    """Return the mode ("real" or "smoke"), or refuse.

    A real artifact must carry the registration field for field, a full pinned
    commit and the pinned science tree. A smoke artifact must carry the smoke
    seed: a directory trained at a science seed is never reported as smoke.
    """
    want = registered_stamp()
    missing = [key for key in (*want, "git_commit") if key not in stamp]
    if missing:
        raise FloorReportError(f"the stamp has no {', '.join(missing)}.")
    if (stamp["phase"], stamp["job"]) != (want["phase"], want["job"]):
        raise FloorReportError("the stamp is not a Phase-7 floor stamp.")
    mode = stamp["mode"]
    if mode == "real":
        wrong = [
            f"{key} is {stamp[key]!r}, registered {value!r}"
            for key, value in want.items()
            if stamp[key] != value
        ]
        if wrong:
            raise FloorReportError(
                "the stamp does not match the registration "
                "(che/scripts/p7_constants.py): " + "; ".join(wrong)
            )
        if not re.fullmatch(r"[0-9a-f]{40}", stamp["git_commit"]):
            raise FloorReportError("a real floor artifact needs a pinned commit.")
        for sub, tree in pinned_trees().items():
            if stamp.get(f"tree_{sub}") != tree:
                raise FloorReportError(
                    f"the stamp's {sub} tree is not the pinned science tree."
                )
    elif mode == "smoke":
        if stamp["floor_seed"] != str(P7.P7_SMOKE_SEED):
            raise FloorReportError(
                f"a smoke artifact is trained at seed {P7.P7_SMOKE_SEED}; "
                f"this one says {stamp['floor_seed']!r}."
            )
        names = [pair.split(":", 1)[0] for pair in stamp["arms"].split()]
        if names != list(P7.P7_ARMS):
            raise FloorReportError(f"the stamp's arms are {names}, not {P7.P7_ARMS}.")
        if stamp["eval_seed"] != want["eval_seed"]:
            raise FloorReportError("the stamp's eval seed is not the registered one.")
        reps = _positive_int(stamp, "reps")
        runs = _positive_int(stamp, "runs")
        _positive_int(stamp, "updates")
        _positive_int(stamp, "n_eval")
        if reps < 2 or runs != reps * len(names):
            raise FloorReportError("the stamp's reps and runs do not describe a floor.")
    else:
        raise FloorReportError(f"unknown stamp mode {mode!r}.")
    return mode


# ------------------------------------------------------------ what is on disk


def check_archives_listed(out: Path, tags: list[str]) -> None:
    """SHA256_CKPT.txt is written last by the job, from its verified manifest:
    every expected run listed, and nothing else, means the job finished."""
    path = out / "SHA256_CKPT.txt"
    if not path.is_file():
        raise FloorReportError(f"{path.name} is missing: the floor job did not finish.")
    listed = set()
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) == 2 and re.fullmatch(r"[0-9a-f]{64}", parts[0]):
            listed.add(Path(parts[1]).name)
    want = {f"ckpt_{tag}.tar.zst" for tag in tags}
    if listed != want:
        odd = sorted(listed ^ want)
        raise FloorReportError(
            f"{path.name} does not list exactly the {len(want)} expected archives "
            f"(first difference: {odd[0]})."
        )


def _arm_floor(out: Path, arm: str, stamp: dict[str, str]) -> dict[str, dict]:
    """One arm's floors: the sample sd across its identical reps.

    THE ONLY FUNCTION THAT READS AN OUTCOME VALUE FROM AN EVAL. The per-rep
    values enter here and only their dispersion leaves: no mean, no per-rep
    value, no minimum and no maximum is returned, printed or written (F2).
    """
    want = (int(stamp["updates"]), int(stamp["eval_seed"]), int(stamp["n_eval"]))
    values: dict[str, list[float]] = {metric: [] for metric in P7.P7_METRICS}
    for rep in range(1, int(stamp["reps"]) + 1):
        path = out / f"eval_{arm}_rep{rep}.json"
        if not path.is_file():
            raise FloorReportError(
                f"{path.name} is missing: the floor set is incomplete."
            )
        summary = json.loads(path.read_text())
        got = (summary.get("ckpt_step"), summary.get("seed"), summary.get("n_episodes"))
        if got != want:
            raise FloorReportError(
                f"{path.name} was evaluated at (step, seed, episodes) = {got}; "
                f"the stamp says {want}."
            )
        for metric in P7.P7_METRICS:
            value = float(summary["metrics"][metric]["mean"])
            if not math.isfinite(value):
                raise FloorReportError(f"{path.name}: {metric} is not finite.")
            values[metric].append(value)
    return {
        metric: {"sd": statistics.stdev(v), "range": max(v) - min(v), "n": len(v)}
        for metric, v in values.items()
    }


def _rep_slope(path: Path, key: str, tail: int) -> float | None:
    """Per-update slope of one training-log channel over the final "tail"
    updates. Only the slope leaves; None if the window holds under 3 points."""
    points = []
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        y = row.get(key)
        if isinstance(y, int | float) and math.isfinite(y):
            points.append((int(row["update"]), float(y)))
    if not points:
        return None
    last = points[-1][0]
    window = [(u, y) for u, y in points if u > last - tail]
    return _slope(window) if len(window) >= 3 else None


def _arm_drift(out: Path, arm: str, stamp: dict[str, str], floor: dict) -> dict:
    """Drift over the final window per metric, against the arm's OWN floor."""
    # DECISION: both co-primaries. Design F6 names no metric and m62_report.py
    # reported completion only; floors are per-metric, so each metric's drift
    # is set against its own floor. Reported only, whichever is shown.
    tail = P7.P7_DRIFT_TAIL
    result: dict[str, dict | None] = {}
    for metric in P7.P7_METRICS:
        slopes = []
        for rep in range(1, int(stamp["reps"]) + 1):
            path = out / f"{arm}_rep{rep}.jsonl"
            if not path.is_file():
                raise FloorReportError(
                    f"{path.name} is missing: the floor set is incomplete."
                )
            slope = _rep_slope(path, metric, tail)
            if slope is not None:
                slopes.append(slope)
        if not slopes:
            result[metric] = None
            continue
        drift = statistics.fmean(slopes) * tail
        sd = floor[metric]["sd"]
        result[metric] = {
            "drift": drift,
            "floor_sd": sd,
            "ratio": abs(drift) / sd if sd > 0 else None,
            "reps": len(slopes),
        }
    return result


def read_timings(out: Path, tags: list[str]) -> dict[str, list[int]]:
    path = out / "timings.txt"
    if not path.is_file():
        raise FloorReportError(f"{path.name} is missing: the floor job did not finish.")
    seen: dict[str, int] = {}
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) >= 2 and re.fullmatch(r"\d+s", parts[1]):
            seen[parts[0]] = int(parts[1][:-1])
    timings: dict[str, list[int]] = {}
    for kind in TIMED:
        missing = [tag for tag in tags if f"{kind}_{tag}" not in seen]
        if missing:
            raise FloorReportError(
                f"{path.name} has no {kind} time for {missing[0]} "
                f"({len(missing)} of {len(tags)} runs missing)."
            )
        timings[kind] = [seen[f"{kind}_{tag}"] for tag in tags]
    return timings


# ---------------------------------------------------------- the report itself


def power_table(floors: dict[str, dict]) -> list[dict]:
    """Every member of the registered family, on the floors. Flags:

    STOP_RULE_FIRES / STOP_RULE_CLEAR  the one member the STOP rule reads
    UNDERPOWERED                       a completion member below the threshold
    BELOW_NO_CONSEQUENCE               any other member below it: reported
    """
    rows = []
    for name, treatment, control in P7.P7_CONTRASTS:
        for metric in P7.P7_METRICS:
            sd = sd_contrast(
                floors[treatment][metric]["sd"], floors[control][metric]["sd"]
            )
            target = P7.P7_TARGETS[metric]
            power = power_at(target, sd)
            below = power < P7.P7_POWER_STOP
            if (name, metric) == P7.P7_STOP_MEMBER:
                flag = "STOP_RULE_FIRES" if below else "STOP_RULE_CLEAR"
            elif not below:
                flag = ""
            elif metric == "completion":
                flag = "UNDERPOWERED"
            else:
                flag = "BELOW_NO_CONSEQUENCE"
            rows.append(
                {
                    "contrast": name,
                    "treatment": treatment,
                    "control": control,
                    "metric": metric,
                    "sd_contrast": sd,
                    "ci_half_width": P7.Z_ALPHA_P7 * sd,
                    "mde80": mde80(sd),
                    "target": target,
                    "power_upper_bound": power,
                    "flag": flag,
                }
            )
    return rows


def timing_summary(timings: dict[str, list[int]], updates: int) -> dict:
    median = {kind: float(statistics.median(v)) for kind, v in timings.items()}
    return {
        "updates": updates,
        "n_runs": len(timings["train"]),
        "train_s_median": median["train"],
        "train_s_per_update": median["train"] / updates,
        "eval_s_median": median["eval"],
        "archive_s_median": median["archive"],
        "run_s": sum(median.values()),
    }


def projection(timing: dict, rate: float) -> dict:
    """Projected GPU time and cost of every Phase-7 run at "rate" USD/GPU-h.

    One run at T_P7 = train scaled to T_P7 updates + one eval + one archive.
    A checkpoint eval and the second eval draw each cost one eval (design
    section 6). Setup and storage are not included.

    DECISION: the comparison with the authorization is stated in the report
    and changes neither the verdict nor the exit status. Design section 5
    calls F3 the only STOP rule of the floor report; the cost gate (section 7,
    S2) is the owner's, and a projection is an estimate, never a trigger.
    """
    run_s = (
        timing["train_s_per_update"] * P7.T_P7
        + timing["eval_s_median"]
        + timing["archive_s_median"]
    )
    eval_s = timing["eval_s_median"]
    n_arms = len(P7.P7_ARMS)
    grid_runs = P7.K_P7 * n_arms
    items = (
        ("floors (S3)", P7.P7_FLOOR_REPS * n_arms, run_s),
        ("grid (S4)", grid_runs, run_s),
        ("checkpoint evals", grid_runs * len(P7.P7_CKPT_EVAL_STEPS), eval_s),
        ("second eval draw (O4)", grid_runs, eval_s),
    )
    rows = [
        {
            "item": item,
            "count": count,
            "gpu_h": count * seconds / _HOUR,
            "usd": count * seconds / _HOUR * rate,
        }
        for item, count, seconds in items
    ]
    total_usd = sum(row["usd"] for row in rows)
    return {
        "rate_usd_per_h": rate,
        "run_s_at_t": run_s,
        "scaled": timing["updates"] != P7.T_P7,
        "rows": rows,
        "total_gpu_h": sum(row["gpu_h"] for row in rows),
        "total_usd": total_usd,
        "authorization_usd": P7.P7_AUTHORIZATION_USD,
        "within_authorization": total_usd <= P7.P7_AUTHORIZATION_USD,
    }


def build_report(out: Path, rate: float) -> dict:
    stamp = read_stamp(out)
    mode = check_stamp(stamp)
    arms = [pair.split(":", 1)[0] for pair in stamp["arms"].split()]
    tags = [
        f"{arm}_rep{rep}" for arm in arms for rep in range(1, int(stamp["reps"]) + 1)
    ]
    check_archives_listed(out, tags)

    floors = {arm: _arm_floor(out, arm, stamp) for arm in arms}
    power = power_table(floors)
    (member,) = [
        row for row in power if (row["contrast"], row["metric"]) == P7.P7_STOP_MEMBER
    ]
    stop = member["flag"] == "STOP_RULE_FIRES"
    if mode == "smoke":
        verdict = "NONE (smoke)"
    else:
        verdict = "STOP" if stop else "PROCEED"
    timing = timing_summary(read_timings(out, tags), int(stamp["updates"]))
    return {
        "phase": 7,
        "instrument": "p7_floor_report",
        "mode": mode,
        "stamp": stamp,
        "constants": {
            "t": P7.T_P7,
            "k": P7.K_P7,
            "sidak_m": P7.SIDAK_M_P7,
            "z_alpha": P7.Z_ALPHA_P7,
            "z_power": P7.Z_POWER_P7,
            "power_stop": P7.P7_POWER_STOP,
            "targets": dict(P7.P7_TARGETS),
            "stop_member": list(P7.P7_STOP_MEMBER),
            "drift_tail": P7.P7_DRIFT_TAIL,
        },
        "floors": floors,
        "power": power,
        "stop_rule": {
            "member": list(P7.P7_STOP_MEMBER),
            "power_upper_bound": member["power_upper_bound"],
            "threshold": P7.P7_POWER_STOP,
            "stop": stop,
        },
        "verdict": verdict,
        "drift": {arm: _arm_drift(out, arm, stamp, floors[arm]) for arm in arms},
        "timing": timing,
        "projection": projection(timing, rate),
    }


def render(report: dict, out: Path) -> str:
    stamp, const = report["stamp"], report["constants"]
    mode, timing, proj = report["mode"], report["timing"], report["projection"]
    threshold = f"{const['power_stop']:.0%}"
    member = " ".join(const["stop_member"])
    flag_text = {
        "": "",
        "STOP_RULE_FIRES": f"STOP-RULE MEMBER: below {threshold}",
        "STOP_RULE_CLEAR": f"STOP-RULE MEMBER: at or above {threshold}",
        "UNDERPOWERED": "UNDERPOWERED (pre-stated flag; stops nothing)",
        "BELOW_NO_CONSEQUENCE": (
            f"below {threshold} (reported; no registered consequence)"
        ),
    }
    lines: list[str] = []
    add = lines.append

    add(RULE)
    add(f"PHASE 7 — FLOOR REPORT (design section 5)   [{mode}]")
    add(RULE)
    add(f"artifact: {out}")
    add(f"pinned commit: {stamp['git_commit']}")
    add(
        f"{stamp['reps']} identical reps x {len(report['floors'])} arms at seed "
        f"{stamp['floor_seed']}, {stamp['updates']} updates"
    )
    add(
        f"eval: seed {stamp['eval_seed']} x {stamp['n_eval']} episodes at "
        f"{stamp['eval_config']}"
    )
    if mode == "smoke":
        add("")
        add("SMOKE ARTIFACT — NOT A FLOOR. The arithmetic below is exercised, not")
        add("measured: nothing here describes Phase-7 floors, and there is no verdict.")
    add("")
    add("NO-PEEKING (F2): outcome means are suppressed mechanically. Dispersion only.")

    add("")
    add(
        "FLOORS — sd across identical reps at one seed "
        "(nondeterminism, not seed spread)"
    )
    add(f"  {'arm':<7}{'metric':<16}{'n':>3}{'sd (FLOOR)':>13}{'range':>10}")
    for arm, per_metric in report["floors"].items():
        for metric, floor in per_metric.items():
            add(
                f"  {arm:<7}{metric:<16}{floor['n']:>3}"
                f"{floor['sd']:>13.5f}{floor['range']:>10.5f}"
            )

    add("")
    add(
        f"POWER — an UPPER BOUND, on the floors (k = {const['k']}, "
        f"Sidak m = {const['sidak_m']}, z_alpha = {const['z_alpha']:.4f})"
    )
    add("  The confirmatory test's variance is the grid's seed dispersion, which")
    add("  contains the floor and more: realized power can only be lower.")
    add(
        f"  {'member':<24}{'sd(G)':>9}{'CI +/-':>9}{'MDE80':>9}"
        f"{'target':>9}{'power':>8}"
    )
    for row in report["power"]:
        note = flag_text[row["flag"]]
        if row["sd_contrast"] == 0:
            note = (note + "  [zero floor: the bound is vacuous]").strip()
        add(
            f"  {row['contrast']:<8}{row['metric']:<16}{row['sd_contrast']:>9.5f}"
            f"{row['ci_half_width']:>9.4f}{row['mde80']:>9.4f}{row['target']:>9.4f}"
            f"{row['power_upper_bound']:>8.1%}  {note}".rstrip()
        )

    add("")
    add(
        f"DRIFT — final {const['drift_tail']} updates, per arm against its own "
        "floor (F6)"
    )
    add("  REPORTED ONLY. It grades nothing: the plateau criterion is retired.")
    add("  Read from the training log (training mixture), not the eval at theta*.")
    add(
        f"  {'arm':<7}{'metric':<16}{'drift':>10}{'floor sd':>11}"
        f"{'|drift|/floor':>15}{'reps':>6}"
    )
    for arm, per_metric in report["drift"].items():
        for metric, drift in per_metric.items():
            if drift is None:
                add(f"  {arm:<7}{metric:<16}  not computed (under 3 logged points)")
                continue
            ratio = "zero floor" if drift["ratio"] is None else f"{drift['ratio']:.2f}x"
            add(
                f"  {arm:<7}{metric:<16}{drift['drift']:>+10.4f}"
                f"{drift['floor_sd']:>11.5f}{ratio:>15}{drift['reps']:>6}"
            )

    add("")
    add(
        f"MEASURED TIME — medians over {timing['n_runs']} runs of "
        f"{timing['updates']} updates"
    )
    add(
        f"  train    {timing['train_s_median']:>9.1f} s   "
        f"({timing['train_s_per_update']:.4f} s/update, compile included)"
    )
    add(f"  eval     {timing['eval_s_median']:>9.1f} s")
    add(f"  archive  {timing['archive_s_median']:>9.1f} s")
    add(f"  per run  {timing['run_s']:>9.1f} s")

    add("")
    add(
        f"PROJECTED COST at ${proj['rate_usd_per_h']:.3f} per GPU-hour — an "
        "estimate; it changes no verdict"
    )
    add(
        f"  one run at T = {const['t']}: {proj['run_s_at_t']:.0f} s "
        "(train scaled to T, plus one eval and one archive)"
    )
    if proj["scaled"]:
        add(
            f"  CAVEAT: this artifact ran {timing['updates']} updates, "
            f"not {const['t']}."
        )
        add("  Train time is scaled linearly, so one-off compile time is multiplied")
        add("  too (over-projects); archive time is as measured, on fewer")
        add("  checkpoints than a full run retains (under-projects).")
    add(f"  {'item':<24}{'count':>7}{'GPU-h':>9}{'USD':>9}")
    for row in proj["rows"]:
        add(
            f"  {row['item']:<24}{row['count']:>7}"
            f"{row['gpu_h']:>9.2f}{row['usd']:>9.2f}"
        )
    add(f"  {'total':<24}{'':>7}{proj['total_gpu_h']:>9.2f}{proj['total_usd']:>9.2f}")
    margin = proj["authorization_usd"] - proj["total_usd"]
    if proj["within_authorization"]:
        add(
            f"  authorization (O2): ${proj['authorization_usd']:.2f} — the projection "
            f"is WITHIN it, by ${margin:.2f}"
        )
    else:
        add(
            f"  authorization (O2): ${proj['authorization_usd']:.2f} — the projection "
            f"is ABOVE it, by ${-margin:.2f}"
        )
        add("  Design section 7 (S2): above the authorization -> STOP, and the owner")
        add("  re-rules. That gate is the owner's; the verdict below reads F3 only.")
    add("  Not included: per-rental setup and storage.")

    add("")
    add("WHAT THIS REPORT CANNOT SEE")
    add("  - seed-to-seed spread: floors are identical runs at one seed, so the")
    add("    power above is a ceiling, never an expectation")
    add("  - any outcome level or cross-arm difference: means are suppressed")
    add("  - drift at theta*: drift is read from the training log")

    add("")
    add(RULE)
    bound = report["stop_rule"]["power_upper_bound"]
    if mode == "smoke":
        add(
            "VERDICT: NONE — a smoke artifact. "
            "The STOP rule (F3) reads real floors only."
        )
    elif report["stop_rule"]["stop"]:
        add("VERDICT (F3, the only STOP rule): STOP")
        add(f"  {member} upper-bound power {bound:.1%} is below {threshold}.")
        add("  No grid run. The owner re-rules k.")
    else:
        add("VERDICT (F3, the only STOP rule): PROCEED")
        add(f"  {member} upper-bound power {bound:.1%} is at or above {threshold}.")
        add("  The grid (S4) still needs the owner's go-ahead.")
    add(RULE)
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", required=True, help="the run_p7_floors.sh directory")
    parser.add_argument(
        "--rate",
        required=True,
        type=float,
        help="price of the rented unit in USD per GPU-hour (no default: say it)",
    )
    args = parser.parse_args(argv)
    if not (math.isfinite(args.rate) and args.rate > 0):
        parser.error("--rate must be a positive number of USD per GPU-hour")
    out = Path(args.out)
    try:
        report = build_report(out, args.rate)
    except FloorReportError as err:
        print(f"REFUSED: {err}", file=sys.stderr)
        return EXIT_REFUSED
    text = render(report, out)
    (out / REPORT_JSON).write_text(json.dumps(report, indent=1) + "\n")
    (out / REPORT_TXT).write_text(text)
    print(text, end="")
    return EXIT_STOP if report["verdict"] == "STOP" else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
