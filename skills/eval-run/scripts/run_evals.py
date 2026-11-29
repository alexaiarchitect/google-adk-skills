#!/usr/bin/env python3
"""Run ADK evals and produce an exit code that means something.

`adk eval` prints

    Eval Run Summary
    <eval set>:
      Tests passed: 3
      Tests failed: 1

and counts `NOT_EVALUATED` cases in the failed column. Bare `adk eval` exits 0
on every version through 2.12.0 and exits 1 on a failure from 2.13.0; this
wrapper reads the result files and gates (`--min-pass-rate`), so its exit code
is the one to use. Even on 2.13 the bare exit code cannot tell "the agent
regressed" from "the judge was unreachable", nor gate on a pass rate.

This wrapper runs the command, finds the result files it wrote, and reports the
three statuses separately:

    0  every case passed
    1  at least one case failed
    2  the environment could not run it
    3  nothing failed, but some case was never evaluated (with --not-evaluated warn)

    run_evals.py <agent-dir> [--evalset F ...] [--config F] [--cases a,b]
                 [--runs N] [--num-runs N] [--parallelism N]
                 [--print-detailed-results] [--storage gs://...] [--json]
                 [--min-pass-rate P]

`--min-pass-rate P` turns the run into a global-threshold gate: exit 0 when at
least that fraction of all cases scored (passed / every case, NOT_EVALUATED
counted as not passed) passed, 1 below it. Without it any failing case fails
the run. Pair it with `compare_runs.py --max-regressions 0` against the frozen
baseline for the second merge rule.

Relative `--evalset` and `--config` paths are resolved against the caller's
working directory before `adk eval` starts (it runs from the agent's parent
directory, where a relative path would point somewhere else).

`--runs N` runs the whole set N times and keeps each run's results separate, so
`/adk:eval-analyze` can compute pass@k, on every version. That is deliberately
not `AgentEvaluator(num_runs=N)`, which averages scores across runs and hides
the variance.

New in ADK 2.14.0, passed through only to a 2.14.0 or newer runner (refused
with a message on 2.13.0 and earlier, or when the project pins below 2.14):

* `--num-runs N` -> `adk eval --num_runs N`: every case runs N times inside one
  call (it overrides `multi_run_config.num_runs`) and one result file holds an
  entry per run with a `repetition_index`; `multi_run_config` decides the
  verdict across runs. 2.15.0 and later (`287c0b0e6`) also print a case-by-run
  summary table by default (with each pass@k / pass^k value) and persist
  `multi_run_case_summaries`; from 2.15.0 (`b64b540c1`) `adk eval` also prints
  each cross-run criterion's mean over the eval set (report-only) when
  `cross_run_criteria` is configured.
* `--parallelism N` -> `adk eval --parallelism N`: how many cases run at once
  (`e9e8f6156`: flag or argument > config `parallelism` key > default 4);
  through 2.13.0 cases run 4 at a time and the key is ignored.
* `--storage file:///abs/dir` (and `ADK_EVAL_STORAGE_URI` when the flag is
  absent); through 2.13.0 `--eval_storage_uri` takes `gs://` only.

`--print-detailed-results` (alias `--detailed`) passes `--print_detailed_results`
on every version, for per-metric detail. It is not needed for the cross-run
values: from 2.15.0 `adk eval` prints each case's pass@k / pass^k in the
multi-run table by default (`pass@2=0.83  pass^2=0.17`) and the set means under
the pass/fail counts.

A silent turn aborts the run: on 2.9.2 through 2.13.0, a user turn the agent
answers with no event at all is dropped at inference, and scoring then raises
`ValueError: Inferences should match conversations in eval case. Found 1
inferences and 2 conversations in eval case.` (`evaluation/local_eval_service.py`),
so `adk eval` exits 1 with no summary and no result file for ANY case. This
wrapper recognises the message and names the cause. 2.14.0 (`94eb6c4fc`)
records the silent turn as an invocation with no final response instead, which
a trajectory-only metric passes; only a response metric or a rubric catches it
there.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from adk_skills.adk_subprocess import describe_runner, run_adk_eval
from adk_skills.env import (
    ADK_REQUIREMENT,
    detect_backend,
    pinned_adk_version,
    resolve_runner,
    version_at_least,
    version_is_parsable,
    version_is_supported,
)
from adk_skills.eval_config import load_config
from adk_skills.evalset import load_evalset
from adk_skills.layout import detect_layout
from adk_skills.metrics import METRIC_CATALOG, cost_tier
from adk_skills.report import (
    EXIT_FINDINGS,
    EXIT_INCONCLUSIVE,
    EXIT_OK,
    EXIT_USAGE,
)

#: Shown by `--dry-run` and after a real run.
EXIT_CODE_NOTE = (
    "bare `adk eval` exits 0 on every version through 2.12.0 and exits 1 on a "
    "failure from 2.13.0; this wrapper reads the result files and gates "
    "(`--min-pass-rate`), so its exit code is the one to use"
)


#: Shown by `--dry-run`.
PARALLELISM_NOTE = (
    "`adk eval --parallelism N` (--parallelism N here) and a top-level "
    "`parallelism` key are read from 2.14.0 (`e9e8f6156`: flag or argument > "
    "config key > default 4); through 2.13.0 cases run 4 at a time and the "
    "key is ignored"
)


#: Shown by `--dry-run`.
NUM_RUNS_NOTE = (
    "`adk eval --num_runs N` (--num-runs N here, 2.14.0 and later) runs every "
    "case N times in one call, overriding multi_run_config.num_runs, and writes "
    "one result file with a repetition_index per run; --runs N repeats the whole "
    "call on every version and keeps one result file per run; 2.15.0 and "
    "later (`287c0b0e6`) also print a case-by-run summary "
    "table (status, a P/F/C/- strip per run, passed/decided, pass rate, each "
    "cross-run criterion) by default and persist it as multi_run_case_summaries "
    "in the result file, which summarize_results.py and pass_at_k.py read. "
    "From 2.15.0 (`b64b540c1`) `adk eval` also prints each "
    "cross-run criterion's mean over the eval set (report-only) when "
    "cross_run_criteria is configured; summarize_results.py and pass_at_k.py "
    "print the same lines"
)


#: Shown by `--dry-run`.
SILENT_TURN_NOTE = (
    "through 2.13.0 a user turn the agent answers with no event aborts the "
    'whole run (ValueError "Inferences should match conversations in eval '
    'case"; no summary, no result file for any case); fixed in 2.14.0 '
    "(`94eb6c4fc`), which records it as a turn with no final response, which "
    "a trajectory-only metric passes"
)

#: Flags `adk eval` has only from 2.14.0, with what to do on an older runner.
NEW_IN_214 = {
    "--num-runs": (
        "`adk eval --num_runs` is new in 2.14.0; use --runs N, which repeats the "
        "whole set and keeps each run's results for pass_at_k.py"
    ),
    "--parallelism": (
        "`adk eval --parallelism` is new in 2.14.0; through 2.13.0 cases run 4 "
        "at a time, so split the evalset or select cases with --cases"
    ),
    "--storage file://": (
        "a file:// storage URI is new in 2.14.0; through 2.13.0 "
        "--eval_storage_uri takes gs://<bucket> only"
    ),
}

#: (substring of `adk eval` output, what it means and what to do). Checked when a
#: run fails before writing any result file.
FAILURE_HINTS: tuple[tuple[str, str], ...] = (
    (
        "Inferences should match conversations in eval case",
        (
            "a user turn produced no event at all (an agent or callback that returns without "
            "yielding, or a model reply with no content), so ADK through 2.13.0 dropped the turn "
            "and the scorer rejected the case; this aborts the whole `adk eval` call, so no case "
            "was scored. Find the case with `adk run` or /adk:agent-debug, make the agent always "
            "answer (or remove that turn), or run the cases one at a time with --cases. Fixed in "
            "2.14.0 (`94eb6c4fc`), which scores such a turn as one with no final response; add a "
            "response metric or a rubric so it fails there instead of passing"
        ),
    ),
)


def _project_pin(layout) -> str | None:
    """The lowest ADK the project's pyproject.toml / requirements*.txt allow."""
    root = Path(layout.project_root or layout.agent_dir or ".")
    texts = []
    for folder in {root, Path(layout.agent_dir or root)}:
        for name in ("pyproject.toml", "requirements.txt", "requirements-dev.txt"):
            candidate = folder / name
            if candidate.is_file():
                try:
                    texts.append(candidate.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError):
                    pass
    return pinned_adk_version(*texts) if texts else None


def refuse_new_flags(args, version: str | None, pin: str | None) -> str | None:
    """Why the 2.14.0-only flags cannot run here, or None. A probed runner
    decides; without one a project pin below 2.14 does; an unparsable version
    (`main`) is taken as newer."""
    asked = []
    if args.num_runs is not None:
        asked.append("--num-runs")
    if args.parallelism is not None:
        asked.append("--parallelism")
    if args.storage and args.storage.startswith("file://"):
        asked.append("--storage file://")
    if not asked:
        return None
    decided, label = (
        (version, f"the runner is ADK {version}")
        if version
        else (pin, f"the project pins google-adk {pin}")
    )
    if not decided or not version_is_parsable(decided) or version_at_least(decided, "2.14"):
        return None
    return "; ".join(
        f"{flag} needs ADK 2.14.0 or later and {label}: {NEW_IN_214[flag]}" for flag in asked
    )


def failure_hint(output: str) -> str | None:
    """The hint for a known `adk eval` failure in its output, or None."""
    for pattern, hint in FAILURE_HINTS:
        if pattern in (output or ""):
            return hint
    return None


def absolute(path: str | None) -> str | None:
    """`adk eval` runs with the agent's parent as its working directory, so a
    path relative to the caller's directory must be made absolute first; a
    string that names no file (an eval-set id) is passed through unchanged."""
    if not path:
        return path
    candidate = Path(path)
    return str(candidate.resolve()) if candidate.exists() else path


def nearest_config(layout, evalsets: list) -> tuple:
    """The ADK config closest to the evalsets being run, plus the others found.

    `adk eval` only auto-discovers `test_config.json` beside a single evalset; a
    project with both a `tests/eval/eval_config.json` and an agent-level
    `test_config.json` should get the neighbour, not the first in path order.
    """
    candidates = [
        c for c in layout.configs if Path(c).name in ("test_config.json", "eval_config.json")
    ]
    if not candidates:
        return None, []
    evalset_dirs = [Path(e).resolve().parent for e in evalsets]

    def distance(config: str) -> int:
        cdir = Path(config).resolve().parent
        best = 99
        for edir in evalset_dirs:
            hops = 0
            probe = edir
            while probe != probe.parent:
                if probe == cdir:
                    best = min(best, hops)
                    break
                probe = probe.parent
                hops += 1
        return best

    ordered = sorted(candidates, key=lambda c: (distance(c), c))
    return ordered[0], ordered[1:]


def estimate_judge_calls(config_doc: dict, cases: int, turns: int) -> int:
    """Roughly how many judge calls a run will make, so cost is stated up front."""
    total = 0
    for name, value in (config_doc.get("criteria") or {}).items():
        spec = METRIC_CATALOG.get(name)
        if not spec or not spec.needs_judge:
            continue
        samples = 5
        if isinstance(value, dict):
            options = value.get("judge_model_options") or {}
            samples = options.get("num_samples", 5) if isinstance(options, dict) else 5
        total += max(cases, 1) * max(turns, 1) * samples
    return total


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("path", nargs="?", default=".", help="agent directory or project root")
    parser.add_argument(
        "--evalset", action="append", default=[], help="repeatable; default: all found"
    )
    parser.add_argument("--config", help="eval config (required by the recipes layout)")
    parser.add_argument("--cases", help="comma-separated eval ids to run")
    parser.add_argument(
        "--runs", type=int, default=1, help="repeat the whole set N times, for pass@k"
    )
    parser.add_argument(
        "--num-runs",
        type=int,
        metavar="N",
        help=(
            "adk eval --num_runs N (ADK 2.14.0+): run every case N times in "
            "one call; overrides multi_run_config.num_runs. From 2.15.0 "
            "adk eval also prints each cross-run criterion's mean "
            "over the eval set (report-only) when cross_run_criteria is "
            "configured"
        ),
    )
    parser.add_argument(
        "--parallelism",
        type=int,
        metavar="N",
        help=(
            "adk eval --parallelism N (ADK 2.14.0+): cases run at once; "
            "beats the config's `parallelism` key (default 4)"
        ),
    )
    parser.add_argument(
        "--print-detailed-results",
        "--detailed",
        action="store_true",
        dest="detailed",
        help="pass --print_detailed_results (every version)",
    )
    parser.add_argument(
        "--storage",
        help=(
            "--eval_storage_uri: gs://bucket/prefix on every version (through "
            "2.13.0 only gs://); 2.14.0 also takes file:///abs/dir and reads "
            "ADK_EVAL_STORAGE_URI when the flag is absent"
        ),
    )
    parser.add_argument(
        "--not-evaluated",
        choices=("fail", "warn"),
        default="fail",
        help="how to treat cases that were never scored (default: fail)",
    )
    parser.add_argument("--timeout", type=float, default=1800.0)
    parser.add_argument("--dry-run", action="store_true", help="print the commands and stop")
    parser.add_argument(
        "--min-pass-rate",
        type=float,
        metavar="P",
        help=(
            "gate on a global pass threshold (0..1, e.g. 0.95) instead of "
            "requiring every case to pass"
        ),
    )
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    target = Path(args.path)
    if not target.exists():
        print(f"error: {target} does not exist", file=sys.stderr)
        return EXIT_USAGE
    if args.min_pass_rate is not None and not 0.0 <= args.min_pass_rate <= 1.0:
        print("error: --min-pass-rate is a fraction between 0 and 1", file=sys.stderr)
        return EXIT_USAGE
    for flag, value in (("--num-runs", args.num_runs), ("--parallelism", args.parallelism)):
        if value is not None and value < 1:
            print(f"error: {flag} must be at least 1 (adk eval rejects {value})", file=sys.stderr)
            return EXIT_USAGE

    layout = detect_layout(target)
    if not layout.agent_dir:
        print(
            f"error: no ADK agent under {target}"
            + (
                f"; found {len(layout.sibling_agents)} agents, pick one"
                if layout.sibling_agents
                else ""
            ),
            file=sys.stderr,
        )
        return EXIT_USAGE

    evalsets = [absolute(e) for e in (args.evalset or layout.evalsets)]
    if not evalsets:
        print(
            f"error: no evalsets found under {target}. Write some with /adk:eval-create",
            file=sys.stderr,
        )
        return EXIT_USAGE

    # A flat-turn legacy file crashes `adk eval` inside ADK (KeyError 'data').
    for evalset in evalsets:
        loaded_set = load_evalset(evalset)
        if loaded_set.is_flat_legacy:
            print(
                f"error: {Path(evalset).name} is a flat-turn legacy file that `adk eval` "
                "cannot read (KeyError 'data'). Migrate it first: "
                "/adk:eval-create migrate_legacy.py, or run it through the pytest path.",
                file=sys.stderr,
            )
            return EXIT_USAGE

    config = absolute(args.config)
    if not config:
        config, alternatives = nearest_config(layout, evalsets)
        if alternatives:
            print(
                f"note: using {Path(config).name} next to the evalsets; other configs found: "
                f"{', '.join(Path(a).name for a in alternatives)}",
                file=sys.stderr,
            )
    # `adk eval` auto-discovers only `test_config.json` beside a single evalset.
    if config and layout.eval_command_needs_explicit_config():
        pass  # we always pass it explicitly anyway
    elif not config:
        print(
            "note: no eval config found; ADK will use its defaults "
            "(tool_trajectory_avg_score 1.0, response_match_score 0.8)",
            file=sys.stderr,
        )

    config_doc = {}
    if config and Path(config).exists():
        loaded = load_config(config)
        if loaded.ok and loaded.doc:
            config_doc = loaded.doc
    criteria_doc = (
        config_doc.get("criteria") if isinstance(config_doc.get("criteria"), dict) else {}
    )
    metrics = list(criteria_doc)
    tier = cost_tier(metrics, criteria_doc) if metrics else "free"

    cases = [c.strip() for c in (args.cases or "").split(",") if c.strip()]

    if args.dry_run:
        # Show the command before any credential gate: the point of a dry run is
        # to see what would run, including on a machine that cannot run it.
        runner = resolve_runner(layout.agent_dir, layout.project_root, probe=False)
        refusal = refuse_new_flags(args, runner.adk_version, _project_pin(layout))
        if refusal:
            print(f"error: {refusal}", file=sys.stderr)
            return EXIT_USAGE
        prefix = runner.adk_argv() if runner.available else ["adk"]
        for run_index in range(args.runs):
            for evalset in evalsets:
                target_spec = f"{evalset}:{','.join(cases)}" if cases else evalset
                command = [*prefix, "eval", str(layout.agent_dir), str(target_spec)]
                if config:
                    command.append(f"--config_file_path={config}")
                if args.detailed:
                    command.append("--print_detailed_results")
                if args.storage:
                    command.append(f"--eval_storage_uri={args.storage}")
                if args.num_runs is not None:
                    command.append(f"--num_runs={args.num_runs}")
                if args.parallelism is not None:
                    command.append(f"--parallelism={args.parallelism}")
                print(" ".join(command))
        if not runner.available:
            print(
                "note: no interpreter with google.adk was found; the command above assumes "
                "`adk` on PATH",
                file=sys.stderr,
            )
        print(f"note: {EXIT_CODE_NOTE}", file=sys.stderr)
        print(f"note: {NUM_RUNS_NOTE}", file=sys.stderr)
        print(f"note: {PARALLELISM_NOTE}", file=sys.stderr)
        print(f"note: {SILENT_TURN_NOTE}", file=sys.stderr)
        if args.detailed:
            print(
                "note: --print_detailed_results prints per-metric detail (every version); "
                "from 2.15.0 the cross-run values (pass@k / pass^k) print in the multi-run "
                "table without it",
                file=sys.stderr,
            )
        if args.min_pass_rate is not None:
            print(
                f"note: gating on a pass rate of at least {args.min_pass_rate:.1%}", file=sys.stderr
            )
        return EXIT_OK

    backend = detect_backend(layout.agent_dir)
    if tier == "vertex" and not backend.vertex_ready:
        print(
            "error: the config uses a metric scored by the Vertex AI evaluation service, "
            "which needs GOOGLE_API_KEY, or GOOGLE_CLOUD_PROJECT + GOOGLE_CLOUD_LOCATION "
            "with ADC. Fix the agent's .env, or run a deterministic config.",
            file=sys.stderr,
        )
        return EXIT_USAGE
    if tier != "free" and not backend.judge_ready:
        print(
            "error: the config uses a judge metric but no backend is configured.", file=sys.stderr
        )
        return EXIT_USAGE

    # Resolving a runner probes interpreters, so only do it when we will run.
    runner = resolve_runner(layout.agent_dir, layout.project_root)
    if not runner.available:
        print(f"error: {runner.note}", file=sys.stderr)
        return EXIT_USAGE
    if runner.adk_version and not version_is_supported(runner.adk_version):
        print(f"error: ADK {runner.adk_version} found; these skills target 2.x", file=sys.stderr)
        return EXIT_USAGE
    refusal = refuse_new_flags(args, runner.adk_version, _project_pin(layout))
    if refusal:
        print(f"error: {refusal}", file=sys.stderr)
        return EXIT_USAGE

    runs: list[dict] = []
    totals = {"passed": 0, "failed": 0, "not_evaluated": 0}
    result_files: list[str] = []

    for run_index in range(args.runs):
        for evalset in evalsets:
            outcome = run_adk_eval(
                layout.agent_dir,
                [str(evalset)],
                runner=runner,
                config=config,
                cases=cases,
                detailed=args.detailed,
                storage_uri=args.storage,
                timeout=args.timeout,
                num_runs=args.num_runs,
                parallelism=args.parallelism,
            )
            runs.append(
                {
                    "run": run_index + 1,
                    "evalset": Path(evalset).name,
                    **outcome.to_dict(),
                }
            )
            totals["passed"] += outcome.passed
            totals["failed"] += outcome.failed
            totals["not_evaluated"] += outcome.not_evaluated
            result_files.extend(outcome.new_result_files)

            if outcome.missing_eval_extra:
                print(
                    "error: the eval extra is not installed. "
                    f'Install with: pip install "{ADK_REQUIREMENT}"',
                    file=sys.stderr,
                )
                return EXIT_USAGE
            if not outcome.command.ok and not outcome.new_result_files:
                print(
                    f"error: the run failed before producing results:\n{outcome.command.tail()}",
                    file=sys.stderr,
                )
                hint = failure_hint(outcome.command.combined)
                if hint:
                    print(f"hint: {hint}", file=sys.stderr)
                return EXIT_USAGE

    failing = sorted({case for run in runs for case in run["failing_cases"]})
    skipped = sorted({case for run in runs for case in run["not_evaluated_cases"]})

    scored = totals["passed"] + totals["failed"] + totals["not_evaluated"]
    pass_rate = round(totals["passed"] / scored, 4) if scored else None
    if args.min_pass_rate is not None:
        # The global threshold replaces "every case passes": a NOT_EVALUATED
        # case counts against the rate, never for it.
        exit_code = (
            EXIT_OK if pass_rate is not None and pass_rate >= args.min_pass_rate else EXIT_FINDINGS
        )
    elif totals["failed"]:
        exit_code = EXIT_FINDINGS
    elif skipped:
        exit_code = EXIT_FINDINGS if args.not_evaluated == "fail" else EXIT_INCONCLUSIVE
    else:
        exit_code = EXIT_OK

    payload = {
        "agent_dir": layout.agent_dir,
        "runner": describe_runner(runner),
        "config": config,
        "metrics": metrics,
        "cost_tier": tier,
        "evalsets": [Path(e).name for e in evalsets],
        "runs": args.runs,
        "totals": totals,
        "pass_rate": pass_rate,
        "min_pass_rate": args.min_pass_rate,
        "failing_cases": failing,
        "not_evaluated_cases": skipped,
        "result_files": result_files,
        "exit_code": exit_code,
        "detail": runs,
    }

    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"Runner:   {payload['runner']}")
        print(f"Config:   {config or '(ADK defaults)'}  [cost tier: {tier}]")
        print(
            f"Evalsets: {', '.join(payload['evalsets'])}"
            + (f"  cases: {', '.join(cases)}" if cases else "")
        )
        print(f"Runs:     {args.runs}")
        print()
        print(
            f"passed {totals['passed']}   failed {totals['failed']}   "
            f"not evaluated {totals['not_evaluated']}"
        )
        if args.min_pass_rate is not None:
            rate = "n/a" if pass_rate is None else f"{pass_rate:.1%}"
            print(
                f"  pass rate {rate} against a floor of {args.min_pass_rate:.1%}: "
                + ("PASS" if exit_code == EXIT_OK else "FAIL")
            )
        if failing:
            print(f"  failed: {', '.join(failing)}")
        if skipped:
            print(f"  never scored: {', '.join(skipped)}")
            print(
                "  a NOT_EVALUATED case is a configuration problem, not a regression: "
                "an unreachable judge, a missing reference, or an empty rubric list"
            )
        if result_files:
            print()
            print(
                f"{len(result_files)} result file(s) written; explain them with /adk:eval-analyze"
            )
        print(f"note: {EXIT_CODE_NOTE}", file=sys.stderr)
        if args.runs > 1:
            print(f"Reliability across {args.runs} runs: /adk:eval-analyze pass_at_k.py")

    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
