#!/usr/bin/env python3
"""Compare two eval runs: did the change help, hurt, or just cost less?

Eval-driven development is a loop: write the case first, take a baseline run,
change the agent, run again, and compare. This is the compare step. It puts the
two runs side by side:

* **pass rate** (passed / cases) and the cases that **flipped** - passed to
  failed is a regression whatever the averages say, failed to passed is a fix;
* **cost and speed** from the efficiency metrics ADK 2.10+ reports on every
  run: mean prompt, cached and output tokens per invocation, the uncached part
  of the prompt (prompt minus cached: what is billed at the full input rate),
  the cache-hit ratio (`cached_tokens / prompt_tokens`), mean seconds, tool
  calls and model calls per invocation, each with its delta;
* **metric means**: each scored metric's mean, baseline and candidate, over
  the cases both runs scored on it, on the metric's own scale;
* a one-line **verdict**.

Read the per-case table before trusting a mean. Two different changes can land
on the same mean with different cases failing, and a mean can hold steady while
one important case breaks; the flips say which cases moved, the mean only says
by how much on average.

A run from ADK 2.9 has no efficiency metrics, and a model may not report cached
tokens; those figures read "n/a", never 0, and the pass/fail comparison still
stands.

Each side is a result file, or a directory (an `eval_history`, an agent dir or a
project) from which `--latest` takes the newest run of each eval set; `--evalset`
keeps one eval set. Cases are matched by `eval_id`. A file that holds several
runs of one case (ADK 2.14.0 and later, `multi_run_config` / `--num_runs`) counts
that case once, with the per-case mean: its share of the pass rate is the
fraction of its runs that passed, its efficiency figures are the means over its
runs, and it counts as passed for the flip comparison only when every run
passed (failed when any run failed).

    compare_runs.py <baseline> <candidate> [--latest] [--evalset ID] [--json]
                    [--min-pass-rate P] [--max-regressions N]
                    [--max-mean-prompt-tokens T] [--max-mean-seconds S]
                    [--max-mean-tool-calls C] [--max-mean-drop D]

**Merge gates.** Two rules make a comparison a CI gate: a global pass threshold
on the candidate (`--min-pass-rate 0.95`) and no regressions on the cases both
runs share (`--max-regressions`, default 0: any case that passed in the baseline
and fails in the candidate fails the gate, and so does a falling pass rate).
With `--max-regressions N` above 0, up to N flipped cases are tolerated and the
pass-rate floor is left to `--min-pass-rate`. Cost and speed are gates too: the
budget flags fail the comparison when the candidate's mean prompt tokens,
seconds or tool calls per invocation exceed the limit. A figure the run did not
report ("n/a": ADK 2.9, or a model with no usage data) never fails a budget; it
is listed as unchecked.

**Drift alert.** `--max-mean-drop D` fails the comparison when any scored
metric's mean over the shared cases falls by more than D on that metric's own
scale (0.05 on a 0-1 judge score is five points; on a 1-5 custom judge it is a
twentieth of a point). It is meant for a scheduled run against a fixed
baseline: alert on a drop, not on a low absolute. Off by default.

Exit codes: 0 every gate holds, 1 a gate failed (a regression, the pass rate
below the floor, a budget exceeded, or a metric mean that fell by more than
`--max-mean-drop`), 2 nothing to compare.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from adk_skills.layout import detect_layout
from adk_skills.report import EXIT_FINDINGS, EXIT_OK, EXIT_USAGE
from adk_skills.results import (
    CaseResult,
    RunResult,
    case_metric_scores,
    find_result_files,
    latest_per_evalset,
    parse_result,
    result_identity,
    shared_metric_means,
)

#: Figures compared per invocation, with the efficiency metric each comes from.
#: Token figures come from `token_usage_v1`'s breakdown; lower is better for all.
CALL_METRICS = {
    "duration_s": "invocation_duration_v1",
    "tool_calls": "tool_call_count_v1",
    "model_calls": "inference_call_count_v1",
}
TOKEN_FIGURES = {
    "prompt_tokens": "prompt_tokens",
    "cached_tokens": "cached_tokens",
    "output_tokens": "output_tokens",
}
LABELS = {
    "pass_rate": "pass rate",
    "prompt_tokens": "prompt tokens / invocation",
    "cached_tokens": "cached tokens / invocation",
    "uncached_prompt_tokens": "uncached prompt tokens / invocation",
    "output_tokens": "output tokens / invocation",
    "cache_hit_ratio": "cache-hit ratio",
    "duration_s": "seconds / invocation",
    "tool_calls": "tool calls / invocation",
    "model_calls": "model calls / invocation",
}


class UsageError(Exception):
    pass


def load_side(source: Path, *, latest: bool, evalset: str | None) -> list[RunResult]:
    """The runs one side of the comparison stands for."""
    if not source.exists():
        raise UsageError(f"{source} does not exist")
    files = find_result_files(source)
    if not files and source.is_dir():
        for history in detect_layout(source).eval_history_dirs:
            files.extend(find_result_files(history))
    if evalset:
        files = [f for f in files if result_identity(f).get("eval_set_id") == evalset]
    if not files:
        scope = f" for eval set {evalset!r}" if evalset else ""
        raise UsageError(f"no eval results{scope} under {source}")
    if latest:
        files = list(latest_per_evalset(files).values())
    else:
        seen: dict[str, int] = {}
        for path in files:
            key = result_identity(path).get("eval_set_id") or path
            seen[key] = seen.get(key, 0) + 1
        repeated = sorted(key for key, count in seen.items() if count > 1)
        if repeated:
            raise UsageError(
                f"{source} holds several runs of {', '.join(repeated)}; pass --latest, "
                "or name the two result files"
            )
    runs = [parse_result(path) for path in sorted(set(files))]
    runs = [run for run in runs if run.ok]
    if not runs:
        raise UsageError(f"no readable result files under {source}")
    return runs


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 4) if values else None


def _case_key(case: CaseResult, duplicated: set[str]) -> str:
    return f"{case.eval_set_id}/{case.eval_id}" if case.eval_id in duplicated else case.eval_id


def _group_status(group: list[CaseResult]) -> str:
    """One status for a case's runs: PASSED only when every run passed."""
    statuses = [case.status for case in group]
    if all(status == "PASSED" for status in statuses):
        return "PASSED"
    if "FAILED" in statuses:
        return "FAILED"
    return "NOT_EVALUATED" if "NOT_EVALUATED" in statuses else statuses[0]


def _group_mean_metric(group: list[CaseResult], name: str) -> float | None:
    scores = [
        float(m.score)
        for case in group
        for m in [case.metric(name)]
        if m is not None and isinstance(m.score, (int, float))
    ]
    return _mean(scores)


def side_stats(runs: list[RunResult]) -> dict[str, Any]:
    """Pass rate and mean efficiency figures over every case in the runs."""
    groups = [group for run in runs for group in run.case_groups().values()]
    cases = [group[0] for group in groups]
    ids = [case.eval_id for case in cases]
    duplicated = {i for i in ids if ids.count(i) > 1}
    statuses = {_case_key(group[0], duplicated): _group_status(group) for group in groups}
    pass_means = {
        _case_key(group[0], duplicated): sum(1 for case in group if case.passed) / len(group)
        for group in groups
    }

    tokens: dict[str, list[float]] = {name: [] for name in TOKEN_FIGURES}
    calls: dict[str, list[float]] = {name: [] for name in CALL_METRICS}
    uncached: list[float] = []
    cached_sum = prompt_sum = 0.0
    ratio_cases = 0
    for group in groups:
        usage = _group_usage(group)
        for name, key in TOKEN_FIGURES.items():
            if key in usage:
                tokens[name].append(usage[key])
        if "cached_tokens" in usage and "prompt_tokens" in usage:
            uncached.append(usage["prompt_tokens"] - usage["cached_tokens"])
        if "cached_tokens" in usage and usage.get("prompt_tokens"):
            cached_sum += usage["cached_tokens"]
            prompt_sum += usage["prompt_tokens"]
            ratio_cases += 1
        for name, metric_name in CALL_METRICS.items():
            value = _group_mean_metric(group, metric_name)
            if value is not None:
                calls[name].append(value)

    passed = sum(1 for status in statuses.values() if status == "PASSED")
    figures: dict[str, Any] = {
        "pass_rate": (round(sum(pass_means.values()) / len(pass_means), 4) if pass_means else None),
        **{name: _mean(values) for name, values in tokens.items()},
        "uncached_prompt_tokens": _mean(uncached),
        "cache_hit_ratio": round(cached_sum / prompt_sum, 4)
        if ratio_cases and prompt_sum
        else None,
        **{name: _mean(values) for name, values in calls.items()},
    }
    return {
        "runs": [Path(run.path).name for run in runs],
        "eval_sets": sorted({run.eval_set_id for run in runs}),
        "cases": len(cases),
        "passed": passed,
        "failed": sum(1 for status in statuses.values() if status == "FAILED"),
        "not_evaluated": sum(1 for status in statuses.values() if status == "NOT_EVALUATED"),
        "repeated_cases": {
            key: {"runs": len(group), "pass_mean": round(pass_means[key], 4)}
            for group in groups
            if len(group) > 1
            for key in [_case_key(group[0], duplicated)]
        },
        "figures": figures,
        "statuses": statuses,
        "metric_scores": {
            _case_key(group[0], duplicated): case_metric_scores(group) for group in groups
        },
    }


def _group_usage(group: list[CaseResult]) -> dict[str, float]:
    """The token breakdown of a case, averaged key by key over its runs."""
    if len(group) == 1:
        return group[0].token_usage()
    values: dict[str, list[float]] = {}
    for case in group:
        for key, value in case.token_usage().items():
            values.setdefault(key, []).append(value)
    return {key: sum(v) / len(v) for key, v in values.items()}


def compare(baseline: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    deltas: dict[str, dict[str, Any]] = {}
    for name in LABELS:
        before = baseline["figures"].get(name)
        after = candidate["figures"].get(name)
        delta = round(after - before, 4) if before is not None and after is not None else None
        relative = (
            round(delta / before, 4) if delta is not None and before not in (None, 0) else None
        )
        deltas[name] = {
            "baseline": before,
            "candidate": after,
            "delta": delta,
            "relative": relative,
        }

    before_status, after_status = baseline["statuses"], candidate["statuses"]
    flips: list[dict[str, str]] = []
    for key in sorted(set(before_status) & set(after_status)):
        if before_status[key] != after_status[key]:
            change = (
                "regressed"
                if after_status[key] == "FAILED"
                else "fixed"
                if after_status[key] == "PASSED"
                else "changed"
            )
            flips.append(
                {
                    "eval_id": key,
                    "baseline": before_status[key],
                    "candidate": after_status[key],
                    "change": change,
                }
            )
    added = sorted(set(after_status) - set(before_status))
    removed = sorted(set(before_status) - set(after_status))

    rate = deltas["pass_rate"]
    rate_dropped = rate["delta"] is not None and rate["delta"] < 0
    regressed = [f for f in flips if f["change"] == "regressed"]
    return {
        "deltas": deltas,
        "metric_means": shared_metric_means(
            baseline.get("metric_scores", {}), candidate.get("metric_scores", {})
        ),
        "flips": flips,
        "added_cases": added,
        "removed_cases": removed,
        "pass_rate_dropped": rate_dropped,
        "regressed_cases": [f["eval_id"] for f in regressed],
        "regression": rate_dropped or bool(regressed),
        "verdict": verdict(deltas, flips, rate_dropped, regressed),
    }


#: Budget flag -> the figure it caps (all per invocation, lower is better).
BUDGETS = {
    "max_mean_prompt_tokens": "prompt_tokens",
    "max_mean_seconds": "duration_s",
    "max_mean_tool_calls": "tool_calls",
}


def evaluate_gates(
    candidate: dict[str, Any],
    result: dict[str, Any],
    *,
    min_pass_rate: float | None = None,
    max_regressions: int = 0,
    budgets: dict[str, float | None] | None = None,
    max_mean_drop: float | None = None,
) -> list[dict[str, Any]]:
    """One row per gate: what it checks, the limit, the value, and whether it holds.

    A gate whose figure is unknown ("n/a") holds, with `checked` False, so a
    2.9 run is never failed for lacking efficiency metrics.
    """
    gates: list[dict[str, Any]] = []
    regressed = len(result["regressed_cases"])
    holds = regressed <= max_regressions and not (
        max_regressions == 0 and result["pass_rate_dropped"]
    )
    gates.append(
        {
            "gate": "max_regressions",
            "limit": max_regressions,
            "value": regressed,
            "pass_rate_dropped": result["pass_rate_dropped"],
            "checked": True,
            "passed": holds,
        }
    )
    if min_pass_rate is not None:
        rate = candidate["figures"].get("pass_rate")
        gates.append(
            {
                "gate": "min_pass_rate",
                "limit": min_pass_rate,
                "value": rate,
                "checked": rate is not None,
                "passed": rate is None or rate >= min_pass_rate,
            }
        )
    for flag, figure in BUDGETS.items():
        limit = (budgets or {}).get(flag)
        if limit is None:
            continue
        value = candidate["figures"].get(figure)
        gates.append(
            {
                "gate": flag,
                "limit": limit,
                "value": value,
                "figure": figure,
                "checked": value is not None,
                "passed": value is None or value <= limit,
            }
        )
    if max_mean_drop is not None:
        means = result.get("metric_means") or {}
        dropped = {name: row for name, row in means.items() if -row["delta"] > max_mean_drop}
        worst = min((row["delta"] for row in means.values()), default=None)
        gates.append(
            {
                "gate": "max_mean_drop",
                "limit": max_mean_drop,
                "value": worst,
                "metrics": sorted(dropped),
                "checked": bool(means),
                "passed": not dropped,
            }
        )
    return gates


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def verdict(
    deltas: dict[str, dict[str, Any]],
    flips: list[dict[str, str]],
    rate_dropped: bool,
    regressed: list[dict[str, str]],
) -> str:
    rate = deltas["pass_rate"]
    if rate_dropped or regressed:
        parts = []
        if rate_dropped:
            parts.append(
                f"pass rate fell from {_pct(rate['baseline'])} to {_pct(rate['candidate'])}"
            )
        if regressed:
            parts.append(
                f"{len(regressed)} case(s) flipped to failed: "
                + ", ".join(f["eval_id"] for f in regressed)
            )
        return "REGRESSION: " + "; ".join(parts)
    fixed = [f for f in flips if f["change"] == "fixed"]
    lead = (
        f"IMPROVED: pass rate {_pct(rate['baseline'])} -> {_pct(rate['candidate'])}"
        if rate["delta"] and rate["delta"] > 0
        else f"NO REGRESSION: pass rate {_pct(rate['candidate'])}"
    )
    if fixed:
        lead += f", {len(fixed)} case(s) fixed"
    costs = []
    token_figure = (
        "uncached_prompt_tokens"
        if deltas["uncached_prompt_tokens"]["relative"] is not None
        else "prompt_tokens"
    )
    for name in (token_figure, "duration_s"):
        relative = deltas[name]["relative"]
        if relative is not None and relative != 0:
            costs.append(f"{LABELS[name].split(' /')[0]} {relative:+.1%}")
    ratio = deltas["cache_hit_ratio"]
    if ratio["candidate"] is not None and ratio["candidate"] != ratio["baseline"]:
        costs.append(f"cache-hit ratio {_pct(ratio['baseline'])} -> {_pct(ratio['candidate'])}")
    return lead + (f"; {', '.join(costs)}" if costs else "")


def _fmt(name: str, value: float | None) -> str:
    if value is None:
        return "n/a"
    if name in ("pass_rate", "cache_hit_ratio"):
        return f"{value:.1%}"
    return f"{value:g}"


def _gate_line(gate: dict[str, Any]) -> str:
    name = gate["gate"]
    if name == "max_regressions":
        extra = (
            " (and the pass rate fell)"
            if gate.get("pass_rate_dropped") and gate["limit"] == 0
            else ""
        )
        return (
            f"- {'PASS' if gate['passed'] else 'FAIL'} regressions: {gate['value']} "
            f"(allowed {gate['limit']}){extra}"
        )
    if name == "max_mean_drop":
        if not gate["checked"]:
            return (
                f"- PASS metric means: no metric scored on both sides, not checked "
                f"(allowed drop {gate['limit']:g})"
            )
        failing = f"; fell too far: {', '.join(gate['metrics'])}" if gate["metrics"] else ""
        return (
            f"- {'PASS' if gate['passed'] else 'FAIL'} metric means: worst delta "
            f"{gate['value']:+g} (allowed drop {gate['limit']:g}){failing}"
        )
    if name == "min_pass_rate":
        return (
            f"- {'PASS' if gate['passed'] else 'FAIL'} pass rate {_pct(gate['value'])} "
            f"(floor {gate['limit']:.1%})"
        )
    value = "n/a, not checked" if not gate["checked"] else f"{gate['value']:g}"
    return (
        f"- {'PASS' if gate['passed'] else 'FAIL'} {LABELS[gate['figure']]}: {value} "
        f"(budget {gate['limit']:g})"
    )


def render(baseline: dict[str, Any], candidate: dict[str, Any], result: dict[str, Any]) -> str:
    lines = ["# Run comparison", ""]
    lines.append(
        f"- baseline: {', '.join(baseline['runs'])} ({baseline['passed']}/"
        f"{baseline['cases']} passed)"
    )
    lines.append(
        f"- candidate: {', '.join(candidate['runs'])} ({candidate['passed']}/"
        f"{candidate['cases']} passed)"
    )
    if baseline["eval_sets"] != candidate["eval_sets"]:
        lines.append(
            f"- note: the eval sets differ ({', '.join(baseline['eval_sets'])} vs "
            f"{', '.join(candidate['eval_sets'])}); cases are matched by eval_id"
        )
    lines += ["", f"**{result['verdict']}**", ""]
    if result.get("gates"):
        lines += ["## Gates", ""] + [_gate_line(gate) for gate in result["gates"]] + [""]
    lines += ["| figure | baseline | candidate | delta |", "|---|---|---|---|"]
    for name, row in result["deltas"].items():
        if row["delta"] is None:
            delta = "n/a"
        elif name in ("pass_rate", "cache_hit_ratio"):
            delta = f"{row['delta'] * 100:+.1f} pts"
        else:
            delta = f"{row['delta']:+g}" + (
                f" ({row['relative']:+.1%})" if row["relative"] is not None else ""
            )
        lines.append(
            f"| {LABELS[name]} | {_fmt(name, row['baseline'])} | "
            f"{_fmt(name, row['candidate'])} | {delta} |"
        )
    lines.append("")
    lines.append(
        "Lower is better for every efficiency figure except the cache-hit ratio. "
        '"n/a" means the run did not report it (ADK 2.9 has no efficiency '
        "metrics), not zero."
    )
    if result.get("metric_means"):
        lines += [
            "",
            "## Metric means (shared cases)",
            "",
            "| metric | cases | baseline | candidate | delta |",
            "|---|---|---|---|---|",
        ]
        for name, row in result["metric_means"].items():
            lines.append(
                f"| {name} | {row['cases']} | {row['baseline']:g} | "
                f"{row['candidate']:g} | {row['delta']:+g} |"
            )
        lines += [
            "",
            (
                "A mean hides which cases moved: read the cases that changed below "
                "before trusting it."
            ),
        ]
    if result["flips"]:
        lines += ["", "## Cases that changed", ""]
        for flip in result["flips"]:
            lines.append(
                f"- `{flip['eval_id']}`: {flip['baseline']} -> {flip['candidate']} "
                f"({flip['change']})"
            )
    if result["added_cases"] or result["removed_cases"]:
        lines += ["", "## Cases in only one run", ""]
        for key in result["added_cases"]:
            lines.append(f"- `{key}`: new in the candidate")
        for key in result["removed_cases"]:
            lines.append(f"- `{key}`: missing from the candidate")
    if result["regression"] or not result.get("gates_passed", True):
        lines += [
            "",
            "## Next",
            "",
            (
                "- Read each regressed case with `summarize_results.py --eval-id <id>`; "
                "fix the first divergence."
            ),
            (
                "- One run is one sample: re-run both sides a few times "
                "(`/adk:eval-run --runs 5`, then `pass_at_k.py`) before trusting a "
                "small difference."
            ),
        ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("baseline", help="result file, eval_history dir, agent dir or project")
    parser.add_argument("candidate", help="result file, eval_history dir, agent dir or project")
    parser.add_argument(
        "--latest", action="store_true", help="for a directory, use the newest run of each eval set"
    )
    parser.add_argument("--evalset", help="compare only this eval set id")
    parser.add_argument("--format", choices=("json", "md"), default="md")
    parser.add_argument("--json", action="store_const", const="json", dest="format")
    parser.add_argument(
        "--min-pass-rate",
        type=float,
        metavar="P",
        help="fail when the candidate's pass rate is below P (0..1, e.g. 0.95)",
    )
    parser.add_argument(
        "--max-regressions",
        type=int,
        default=0,
        metavar="N",
        help=(
            "fail when more than N shared cases flip from passed to failed "
            "(default 0: none, and the pass rate may not fall)"
        ),
    )
    parser.add_argument(
        "--max-mean-prompt-tokens",
        type=float,
        metavar="T",
        help=(
            "fail when the candidate averages more than T prompt tokens "
            "per invocation (n/a never fails)"
        ),
    )
    parser.add_argument(
        "--max-mean-seconds",
        type=float,
        metavar="S",
        help=(
            "fail when the candidate averages more than S seconds per invocation (n/a never fails)"
        ),
    )
    parser.add_argument(
        "--max-mean-tool-calls",
        type=float,
        metavar="C",
        help=(
            "fail when the candidate averages more than C tool calls per "
            "invocation (n/a never fails)"
        ),
    )
    parser.add_argument(
        "--max-mean-drop",
        type=float,
        metavar="D",
        help=(
            "fail when any scored metric's mean over the shared cases falls "
            "by more than D on the metric's own scale (e.g. 0.05); off by "
            "default"
        ),
    )
    args = parser.parse_args(argv)
    if args.min_pass_rate is not None and not 0.0 <= args.min_pass_rate <= 1.0:
        print("error: --min-pass-rate is a fraction between 0 and 1", file=sys.stderr)
        return EXIT_USAGE
    if args.max_mean_drop is not None and args.max_mean_drop < 0:
        print("error: --max-mean-drop cannot be negative", file=sys.stderr)
        return EXIT_USAGE
    if args.max_regressions < 0:
        print("error: --max-regressions cannot be negative", file=sys.stderr)
        return EXIT_USAGE

    try:
        baseline = side_stats(
            load_side(Path(args.baseline), latest=args.latest, evalset=args.evalset)
        )
        candidate = side_stats(
            load_side(Path(args.candidate), latest=args.latest, evalset=args.evalset)
        )
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    if not baseline["cases"] or not candidate["cases"]:
        print("error: one of the runs has no cases to compare", file=sys.stderr)
        return EXIT_USAGE

    result = compare(baseline, candidate)
    result["gates"] = evaluate_gates(
        candidate,
        result,
        min_pass_rate=args.min_pass_rate,
        max_regressions=args.max_regressions,
        budgets={
            "max_mean_prompt_tokens": args.max_mean_prompt_tokens,
            "max_mean_seconds": args.max_mean_seconds,
            "max_mean_tool_calls": args.max_mean_tool_calls,
        },
        max_mean_drop=args.max_mean_drop,
    )
    result["gates_passed"] = all(gate["passed"] for gate in result["gates"])
    if args.format == "json":
        print(
            json.dumps(
                {
                    "baseline": {
                        k: v for k, v in baseline.items() if k not in ("statuses", "metric_scores")
                    },
                    "candidate": {
                        k: v for k, v in candidate.items() if k not in ("statuses", "metric_scores")
                    },
                    **result,
                },
                indent=2,
            )
        )
    else:
        print(render(baseline, candidate, result))
    return EXIT_OK if result["gates_passed"] else EXIT_FINDINGS


if __name__ == "__main__":
    raise SystemExit(main())
