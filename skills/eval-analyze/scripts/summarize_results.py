#!/usr/bin/env python3
"""Explain an eval result: what failed, where it diverged, and what that means.

For each failing case it reports:

* the **quadrant** - trajectory score against response score. The dangerous
  combination is a good answer over a bad trajectory: the agent skipped work and
  said the right thing anyway, and every text-only metric passes it.
* the **divergence point** - the earliest call where actual and expected part
  company. Everything after it is downstream noise, so that is where a fix
  belongs.
* **rubric verdicts**, by id, so a judge failure names the property that failed.
* **NOT_EVALUATED** separately from failure, because "the judge was unreachable"
  and "the agent regressed" need different fixes. From ADK 2.14.0
  (`d1f2add4f`) a rubric sample whose judge response skips a rubric, names an
  unknown one, or gives a verdict that contains neither yes nor no is unscored
  (score None) instead of averaged away; through 2.13.0 the remaining rubrics
  are averaged, which can turn a fail into a pass.
* the **efficiency** figures ADK 2.10+ reports on every run (tool calls,
  inference calls, tokens, seconds per invocation) in their own table. They carry
  `eval_status` 4 (`INFORMATIONAL`): a value, never a verdict, so they are not
  counted as passes, failures or skips. The `cached` column and the cache-hit
  ratio (`cached_tokens / prompt_tokens`) show whether context caching served
  part of the prompt; both read "n/a" when the run did not report them (ADK 2.9
  has no efficiency metrics). To compare two runs, use `compare_runs.py`.
* **repeated runs** of one case inside one result file (ADK 2.14.0 and later,
  `multi_run_config.num_runs` or `adk eval --num_runs` above 1) are labelled "run k/N", by
  `repetition_index` when the file carries it.
* ADK's own **multi-run summary** when the file carries one
  (`multi_run_case_summaries`, 2.15.0 and later, `287c0b0e6`): per case the
  final status, the runs strip (P passed, F failed, C crashed, - neither),
  passed over decided runs with the pass rate, and each cross-run criterion.
  It is preferred to the per-run counts: the exit code follows its final
  statuses. A `null` or absent field (every release through 2.14.1; single runs)
  changes nothing. Under the set's pass/fail counts across runs it prints the
  mean of each cross-run criterion over the set's cases, the lines `adk eval`
  2.15.0 and later print (`b64b540c1`) but never persist
  (`pass_rate: 0.75 (mean over 2 cases)`, `pass^2: 1.00 (mean over 1 of 2
  cases)`, `pass_rate: n/a (no case had a value)`). Report-only: the exit code
  does not change. For files without the summary, `pass_at_k.py` prints the
  same lines from its own per-case counts.

    summarize_results.py <agent-dir | result.json | --dir eval_history>
                         [--latest] [--eval-id ID] [--format json|md]

Exit codes: 0 all passed, 1 failures, 3 nothing failed but something was never
scored, 2 nothing to read.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from adk_skills.layout import detect_layout
from adk_skills.report import (
    EXIT_FINDINGS,
    EXIT_INCONCLUSIVE,
    EXIT_OK,
    EXIT_USAGE,
)
from adk_skills.results import (
    CaseResult,
    RunResult,
    cache_hit_ratio,
    cross_run_means_reading,
    find_result_files,
    latest_per_evalset,
    parse_result,
    run_strip,
    summarize_cross_run_criteria,
)
from adk_skills.trajectory import cascade_suspect, diff, quadrant

TRAJECTORY_METRIC = "tool_trajectory_avg_score"
RESPONSE_METRICS = ("response_match_score", "final_response_match_v2", "response_evaluation_score")

INFERENCE_FAILED_CAUSES = (
    (
        "the model could not be reached: an invalid or missing API key, no Application "
        "Default Credentials, or a project without the Vertex AI API enabled"
    ),
    "the model id does not exist or is not available in this project or region",
    "a tool raised instead of returning an error, which ends the invocation",
    "the agent module failed to import (check with /adk:agent-review's load_agent.py)",
)

NOT_EVALUATED_CAUSES = (
    (
        "the judge model could not be reached (credentials, quota, or a Vertex-only "
        "metric without a project)"
    ),
    "no reference response, for a metric that compares against one",
    "an empty rubric list: criterion-level rubrics plus type-matching per-case rubrics",
    (
        "from ADK 2.14.0 (`d1f2add4f`): every judge sample left a rubric without a "
        "yes/no verdict (skipped it, named an unknown rubric, or answered neither yes nor no); "
        "through 2.13.0 the remaining rubrics are averaged instead"
    ),
)


def _cache_entry(case: CaseResult) -> dict | None:
    """Cached and prompt tokens for the case, and their ratio; None when the run
    reported no token breakdown."""
    usage = case.token_usage()
    if not usage:
        return None
    return {
        "cached_tokens": usage.get("cached_tokens"),
        "prompt_tokens": usage.get("prompt_tokens"),
        "cache_hit_ratio": cache_hit_ratio(usage),
    }


def analyze_case(case: CaseResult) -> dict:
    trajectory = case.metric(TRAJECTORY_METRIC)
    response = next((case.metric(name) for name in RESPONSE_METRICS if case.metric(name)), None)

    entry: dict = {
        "eval_id": case.eval_id,
        **(
            {"run_label": case.run_label, "repetition_index": case.repetition_index}
            if case.run_label
            else {}
        ),
        "status": case.status,
        # Gate metrics only. The informational ones report a value and never a
        # verdict, so mixing them in would read as extra passes.
        "metrics": [m.to_dict() for m in case.gate_metrics()],
        "efficiency": [m.to_dict() for m in case.efficiency_metrics()],
        "cache": _cache_entry(case),
        "failing_metrics": [m.name for m in case.failing_metrics()],
        "unevaluated_metrics": [m.name for m in case.unevaluated_metrics()],
        # A failed case with no metric results at all did not score badly: the run
        # never got far enough to score. Different problem, different fix.
        "inference_failed": case.status == "FAILED" and not case.gate_metrics(),
    }

    if trajectory and response:
        entry["quadrant"] = quadrant(
            trajectory.score,
            response.score,
            trajectory_threshold=trajectory.threshold or 1.0,
            response_threshold=response.threshold or 0.8,
        )

    divergences = []
    for invocation in case.invocations:
        if not invocation.expected_tools:
            continue
        result = diff(invocation.expected_tools, invocation.actual_tools)
        if result.match:
            continue
        payload = {"turn": invocation.index + 1, **result.to_dict()}
        cascade = cascade_suspect(result)
        if cascade:
            payload["cascade"] = cascade.to_dict()
        divergences.append(payload)
    if divergences:
        entry["divergences"] = divergences

    rubrics = []
    for metric in case.gate_metrics():
        for score in metric.rubric_scores:
            rubrics.append(
                {
                    "metric": metric.name,
                    "rubric_id": score.get("rubric_id"),
                    "score": score.get("score"),
                    "rationale": score.get("rationale"),
                }
            )
    if rubrics:
        entry["rubric_scores"] = rubrics
    explanations = [
        {"metric": metric.name, "explanation": metric.explanation}
        for metric in case.gate_metrics()
        if metric.explanation
    ]
    if explanations:
        # Vertex rubric metrics (ADK 2.13+) add one rationale for the
        # whole verdict as rubric_id "explanation"; it is not a rubric.
        entry["rubric_explanations"] = explanations
    return entry


#: The unit each efficiency metric (ADK 2.10+) reports, per invocation.
EFFICIENCY_UNITS = {
    "tool_call_count_v1": "tool calls",
    "inference_call_count_v1": "model calls",
    "token_usage_v1": "tokens",
    "invocation_duration_v1": "seconds",
}


def efficiency_table(metrics: list[dict]) -> list[str]:
    """The informational efficiency metrics, kept out of the pass/fail reading.

    Lower is better and there is no threshold, so there is nothing to compare
    against except the same figure from an earlier run.
    """
    if not metrics:
        return []
    lines = [
        "",
        (
            "**Efficiency (informational, lower is better).** Reported by ADK 2.10+ on every "
            "run, per invocation, averaged over the case (`token_usage_v1`: 2.13.0 averages "
            "over every invocation; 2.14.0 leaves no-usage turns out). No "
            "thresholds, no pass or fail: "
            "compare against your own earlier runs (`compare_runs.py`)."
        ),
        "",
        "| metric | value | unit | cached |",
        "|---|---|---|---|",
    ]
    ratio_line = None
    for metric in metrics:
        score = "n/a" if metric["score"] is None else f"{metric['score']:g}"
        cached = "-"
        usage = metric.get("token_usage") or {}
        if metric["name"] == "token_usage_v1":
            value = usage.get("cached_tokens")
            cached = "n/a" if value is None else f"{value:g}"
            ratio = cache_hit_ratio(usage)
            ratio_line = (
                f"Cache-hit ratio: {ratio:.1%} of prompt tokens came from the context cache "
                f"(cached {usage['cached_tokens']:g} / prompt {usage['prompt_tokens']:g})."
                if ratio is not None
                else "Cache-hit ratio: n/a (no cached or prompt token count reported)."
            )
        lines.append(
            f"| `{metric['name']}` | {score} | "
            f"{EFFICIENCY_UNITS.get(metric['name'], 'per invocation')} | {cached} |"
        )
    if ratio_line:
        lines.append("")
        lines.append(ratio_line)
    for metric in metrics:
        split = metric.get("duration") or {}
        if split:
            parts = ", ".join(
                f"{key.replace('_seconds', '')} {split[key]:g}s"
                for key in ("model_seconds", "tool_seconds", "framework_seconds")
                if key in split
            )
            lines.append("")
            lines.append(
                f"Duration split ({metric['name']}): {parts} "
                "(the parts add up to the total; reported by ADK 2.13+)."
            )
    for metric in metrics:
        usage = metric.get("token_usage") or {}
        if usage:
            lines.append("")
            lines.append(
                "Token breakdown (nested: total = input, of which prompt, of which cached, "
                "plus tool use; and output, of which candidates and reasoning): "
                + ", ".join(f"{key} {value:g}" for key, value in usage.items())
            )
    return lines


def _fmt(value) -> str:
    return "n/a" if value is None else f"{value:g}"


def multi_run_section(run: RunResult, eval_ids: set[str]) -> list[str]:
    """ADK's own per-case verdict across runs (2.15.0 and later), when the
    file carries `multi_run_case_summaries`; nothing otherwise."""
    summaries = [s for s in run.multi_run_summaries or [] if s.eval_id in eval_ids]
    if not summaries:
        return []
    groups = run.case_groups()
    lines = ["## Across runs (ADK's multi-run summary)", ""]
    every = run.multi_run_summaries or []
    verdicts = [s.status for s in every]
    lines.append(
        f"`{run.eval_set_id}` across runs: {verdicts.count('PASSED')} passed, "
        f"{verdicts.count('FAILED')} failed of {len(every)} case(s) (ADK's verdict "
        "per case)."
    )
    means = summarize_cross_run_criteria(every)
    if means:
        lines.append("")
        lines.append(
            "Mean of each cross-run criterion over the eval set's cases (from ADK's "
            "per-case `cross_run_results`; `adk eval` 2.15.0 and later print these lines and "
            "do not persist them; report-only, the exit code does not change):"
        )
        lines.extend(f"- {m.line}" for m in means)
        reading = cross_run_means_reading(means)
        if reading:
            lines.extend(["", reading])
    lines.extend(
        [
            "",
            "| case | status | runs | passed/decided | pass rate | crashed | not evaluated |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for s in summaries:
        rate = "n/a" if s.pass_rate is None else f"{s.pass_rate:.0%}"
        strip = run_strip(groups.get(s.eval_id, [])) or "-"
        lines.append(
            f"| `{s.eval_id}` | {s.status} | `{strip}` | {s.passed_runs}/"
            f"{s.decided_runs} | {rate} | {s.crashed_runs} (max "
            f"{s.max_crashed_runs}) | {s.not_evaluated_runs} |"
        )
    for s in summaries:
        rules = [*s.cross_run_results, *(m for _, m in sorted(s.metric_methods.items()))]
        if not rules:
            continue
        lines.append("")
        lines.append(f"`{s.eval_id}`:")
        for rule in s.cross_run_results:
            note = f" ({rule.note})" if rule.note else ""
            lines.append(
                f"- cross-run `{rule.name}` {_fmt(rule.value)} vs "
                f"{_fmt(rule.threshold)} -> {rule.status}{note}"
            )
        for metric, rule in sorted(s.metric_methods.items()):
            note = f" ({rule.note})" if rule.note else ""
            lines.append(
                f"- `{metric}` by `{rule.name}` {_fmt(rule.value)} vs "
                f"{_fmt(rule.threshold)} -> {rule.status}{note}"
            )
    lines.append("")
    return lines


def render(run: RunResult, cases: list[dict], *, filtered: bool = False) -> str:
    lines = [f"# {Path(run.path).name}", ""]
    lines.append(
        f"`{run.eval_set_id}`: **{run.passed} passed, {run.failed} failed, "
        f"{run.not_evaluated} never scored** of {len(run.cases)} case(s)."
    )
    if run.multi_run_summaries:
        lines.append(
            "The file holds ADK's multi-run summary (`multi_run_case_summaries`, "
            "2.15.0 and later): the counts above are per run, and the verdict per "
            'case is the one under "Across runs".'
        )
    elif run.repeated:
        groups = run.case_groups()
        lines.append(
            f"The file holds repeated runs ({len(groups)} distinct case(s)); the "
            "counts above are per run. Per-case means: `compare_runs.py`."
        )
    ratio = run.token_means()["cache_hit_ratio"]
    if ratio is not None:
        lines.append(f"Context cache served {ratio:.1%} of this run's prompt tokens.")
    if filtered:
        lines.append("")
        lines.append(f"Showing {len(cases)} of them.")
    lines.append("")
    lines.extend(multi_run_section(run, {entry["eval_id"] for entry in cases}))

    for entry in cases:
        marker = {"PASSED": "PASS", "FAILED": "FAIL", "NOT_EVALUATED": "SKIP"}.get(
            entry["status"], "?"
        )
        label = f" ({entry['run_label']})" if entry.get("run_label") else ""
        lines.append(f"## [{marker}] `{entry['eval_id']}`{label}")
        lines.append("")
        for metric in entry["metrics"]:
            score = "-" if metric["score"] is None else f"{metric['score']:.3f}"
            threshold = "-" if metric["threshold"] is None else f"{metric['threshold']:g}"
            lines.append(f"- `{metric['name']}` {score} vs {threshold} -> {metric['status']}")
            for rubric in metric.get("failed_rubrics") or []:
                lines.append(f"  - rubric not met: `{rubric}`")
            if metric.get("explanation"):
                lines.append(f"  - judge's explanation: {metric['explanation']}")

        lines.extend(efficiency_table(entry.get("efficiency") or []))

        if entry.get("quadrant"):
            q = entry["quadrant"]
            if q.get("quadrant"):
                lines.append("")
                lines.append(f"**{q['quadrant']}: {q['label']}** - {q['reading']}.")
                lines.append(f"What to do: {q['action']}.")

        for divergence in entry.get("divergences", []):
            lines.append("")
            lines.append(f"**Turn {divergence['turn']}**: {divergence['explanation']}")
            lines.append(f"- expected: {' -> '.join(divergence['expected']) or '(none)'}")
            lines.append(f"- actual:   {' -> '.join(divergence['actual']) or '(none)'}")
            for mismatch in divergence.get("arg_mismatches", []):
                lines.append(
                    f"- argument mismatch in `{mismatch['tool']}`: "
                    f"expected {mismatch['expected']}, got {mismatch['actual']}"
                )
            if divergence.get("cascade"):
                lines.append(f"- {divergence['cascade']['detail']}")
                lines.append(f"  Fix: {divergence['cascade']['fix']}")

        if entry.get("inference_failed"):
            lines.append("")
            lines.append(
                "**The run failed before any metric could score it** - there are no "
                "metric results at all, so this is not a score regression. Usual "
                "causes:"
            )
            for cause in INFERENCE_FAILED_CAUSES:
                lines.append(f"- {cause}")

        if entry["status"] == "NOT_EVALUATED" or entry["unevaluated_metrics"]:
            lines.append("")
            lines.append(
                "**Never scored.** This is a configuration problem, not a regression. Usual causes:"
            )
            for cause in NOT_EVALUATED_CAUSES:
                lines.append(f"- {cause}")
        lines.append("")

    failing = [c for c in cases if c["status"] == "FAILED"]
    if failing and all(c.get("inference_failed") for c in failing):
        lines.append("## Next")
        lines.append("")
        lines.append(
            "- Nothing was scored, so there is nothing to diagnose about the agent's "
            "behaviour yet. Fix the environment first: "
            "`check_env.py <agent-dir> --config <config>`."
        )
        return "\n".join(lines)
    if failing:
        lines.append("## Next")
        lines.append("")
        lines.append("- Fix the **first** divergence in each case; later calls follow from it.")
        lines.append("- Triage which layer to fix with `/adk:agent-debug`.")
        lines.append(
            "- Before trusting a fix, re-run several times: "
            "`/adk:eval-run --runs 5`, then `pass_at_k.py`."
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("path", nargs="?", default=".", help="agent dir, project, or a result file")
    parser.add_argument("--dir", help="an eval_history directory")
    parser.add_argument("--latest", action="store_true", help="only the newest run per eval set")
    parser.add_argument("--eval-id", help="only this case")
    parser.add_argument("--format", choices=("json", "md"), default="md")
    parser.add_argument("--json", action="store_const", const="json", dest="format")
    args = parser.parse_args(argv)

    source = Path(args.dir) if args.dir else Path(args.path)
    if not source.exists():
        print(f"error: {source} does not exist", file=sys.stderr)
        return EXIT_USAGE

    files = find_result_files(source)
    if not files and source.is_dir():
        layout = detect_layout(source)
        for history in layout.eval_history_dirs:
            files.extend(find_result_files(history))
    if not files:
        print(
            f"error: no eval results under {source}. Run some with /adk:eval-run.", file=sys.stderr
        )
        return EXIT_USAGE

    if args.latest:
        files = list(latest_per_evalset(files).values())

    runs = [parse_result(path) for path in sorted(set(files))]
    runs = [run for run in runs if run.ok]
    if not runs:
        print("error: no readable result files", file=sys.stderr)
        return EXIT_USAGE

    payloads = []
    any_failed = any_skipped = False
    for run in runs:
        cases = [
            analyze_case(case)
            for case in run.cases
            if not args.eval_id or case.eval_id == args.eval_id
        ]
        if not cases:
            continue
        # ADK's own verdict across runs, when the file has one, decides the case.
        summarized = {s.eval_id: s.status for s in run.multi_run_summaries or []}
        verdicts = [summarized.get(c["eval_id"], c["status"]) for c in cases]
        any_failed = any_failed or "FAILED" in verdicts
        any_skipped = any_skipped or "NOT_EVALUATED" in verdicts
        payloads.append({"run": run.summary(), "cases": cases, "_run": run})

    if not payloads:
        print(f"error: no case matched {args.eval_id!r}", file=sys.stderr)
        return EXIT_USAGE

    if args.format == "json":
        print(json.dumps([{"run": p["run"], "cases": p["cases"]} for p in payloads], indent=2))
    else:
        for index, payload in enumerate(payloads):
            if index:
                print()
            print(render(payload["_run"], payload["cases"], filtered=bool(args.eval_id)))

    if any_failed:
        return EXIT_FINDINGS
    return EXIT_INCONCLUSIVE if any_skipped else EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
