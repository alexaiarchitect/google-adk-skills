#!/usr/bin/env python3
"""Validate an ADK eval config against the metric catalog and the backend.

Catches the quiet failures: a metric name that does not exist, a threshold
outside the metric's range (a threshold below the minimum can never fail), a
criterion field ADK accepts and ignores, a judge model left to a deprecated
default, a Vertex-only metric with no project configured, rubrics that ask a
judge for a 1-5 rating, and user simulation combined with a metric that needs a
fixed reference. Cross-checks against the agent: a rubric about actions where
no metric grades the trajectory (CFG075), and the multi-turn trajectory judge
on an agent with a built-in tool, which crashes through ADK 2.13.0 (CFG076:
warn through 2.13.0, info from 2.14.0). A top-level `parallelism` key (CFG077)
is read from ADK 2.14.0: a warning through 2.13.0 (cases still run 4 at a
time), an info from 2.14.0, and an error on every version when 2.14.0 would
reject the value (< 1 or not a whole number). `multi_run_config` (CFG072 info,
CFG073 errors) is read by `adk eval` from 2.14.0 and ignored through 2.13.0.
A `pass_at_k` / `pass_hat_k` entry in `cross_run_criteria` (CFG078) is
ignored through 2.13.0 (warn), fails the whole config load on 2.14.0 and 2.14.1 (error),
and from 2.15.0 (also `main`, or unprobed) needs `k` >= 1 and no more than
the run count (`--num-runs`, else `num_runs`, else 1), and is informational
without a `threshold` (info; 2.15.0 prints its value by default).
`criteria.tool_parameter_match` (CFG079) is an error through 2.14.1 (no
release before 2.15.0 registers it: the metric reads NOT_EVALUATED); from
2.15.0 (also `main`, or unprobed) a `match_type`, matcher `type` or `tolerance`
that `ToolParameterMatchCriterion` rejects is an error (an unknown `type` is an
info when the agent project calls `register_arg_matcher`), and IN_ORDER, the
default, is an info. `final_response_match_v2` on a probed or given runner
through 2.15.1 (CFG080, info) discards judge samples whose label is capitalised
or several words ("Valid", "partially valid"); 2.16.0 (`f9c5331fb`) reads them,
and `main` or an unprobed runner stays silent. `rubric_based_final_response_quality_v1`
with an agent whose `before_agent_callback` can return content (CFG081, info,
needs the agent directory): from 2.10.0 through 2.17.1 and unprobed, the cases
that callback answers come back NOT_EVALUATED; `e75abd740` (main after 2.17.1)
scores them. A user simulator or `semantic` argument-matcher `model` that is an
unnumbered Gemini alias (`gemini-flash-latest`, ...) with no thinking config of
its own (SIM035, info) on a probed or given runner from 2.15.0 through 2.17.0,
which sends it the default thinking budget; 2.17.1 (`8921b94f3`) sends a level.

Without a probed runner or `--adk-version`, version-aware findings (CFG071,
CFG072, CFG076, CFG077, CFG078, CFG079, CFG081) are written for the 2.17 target.

    validate_config.py <config.json> [--agent-dir DIR] [--adk-version V]
                       [--num-runs N] [--format json|md]

Exit codes: 0 clean, 1 findings, 2 bad target.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from adk_skills.env import detect_backend, resolve_runner
from adk_skills.eval_config import load_config, validate_config
from adk_skills.layout import detect_layout
from adk_skills.report import EXIT_FINDINGS, EXIT_OK, EXIT_USAGE, GapReport
from adk_skills.tools_ast import (
    agent_model_ids,
    builtin_model_tools,
    extract_module,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("path", help="eval config file, or an agent directory to find one in")
    parser.add_argument("--agent-dir", help="agent, for tool names and backend detection")
    parser.add_argument(
        "--no-backend",
        action="store_true",
        help="skip backend checks (useful in CI where credentials differ)",
    )
    parser.add_argument(
        "--no-probe",
        action="store_true",
        help=(
            "do not look for an interpreter with google.adk; version-specific "
            "notes are then written for the version this plugin targets"
        ),
    )
    parser.add_argument(
        "--adk-version", help="the ADK version this config will run on, instead of probing"
    )
    parser.add_argument(
        "--num-runs",
        type=int,
        help=(
            "the `adk eval --num_runs N` the run will use (run_evals.py "
            "--num-runs); it beats multi_run_config.num_runs for CFG078"
        ),
    )
    parser.add_argument("--format", choices=("json", "md"), default="md")
    parser.add_argument("--json", action="store_const", const="json", dest="format")
    parser.add_argument("--strict", action="store_true", help="treat warnings as failures")
    args = parser.parse_args(argv)

    target = Path(args.path)
    if not target.exists():
        print(f"error: {target} does not exist", file=sys.stderr)
        return EXIT_USAGE

    layout = detect_layout(args.agent_dir or (target if target.is_dir() else target.parent))
    config_path = target
    if target.is_dir():
        candidates = [
            p for p in layout.configs if Path(p).name in ("test_config.json", "eval_config.json")
        ]
        if not candidates:
            print(f"error: no eval config under {target}", file=sys.stderr)
            return EXIT_USAGE
        config_path = Path(candidates[0])

    agent_dir = args.agent_dir or layout.agent_dir
    known_tools = None
    builtin_tools = None
    facts = None
    if agent_dir and Path(agent_dir).exists():
        facts = extract_module(agent_dir)
        known_tools = facts.bound_tool_names or None
        builtin_tools = builtin_model_tools(facts) or None

    backend = None if args.no_backend else detect_backend(agent_dir or target.parent)
    agent_models = (
        agent_model_ids(facts, backend.model_name if backend else None)
        if facts is not None
        else None
    )

    # Which ADK will run this config decides seven findings only: CFG071 (the
    # four efficiency metrics exist from 2.10 on), CFG072 (multi_run_config is
    # read from 2.14.0), CFG076 (the multi-turn trajectory judge crashes on
    # built-in tools through 2.13.0), CFG077 (the `parallelism` key is read from
    # 2.14.0), CFG078 (pass-k criteria exist from 2.15.0) and CFG079
    # (`tool_parameter_match`, 2.15.0 and later), CFG080 (judge labels
    # `final_response_match_v2` discards through 2.15.1). An unprobed runner is
    # taken to be the 2.17 target.
    adk_version = args.adk_version
    if adk_version is None and not args.no_probe:
        runner = resolve_runner(agent_dir or layout.agent_dir, layout.project_root)
        adk_version = runner.adk_version

    loaded = load_config(config_path)
    report = GapReport(subject=str(config_path), skill="eval-criteria")
    report.discovered = {
        "config": str(config_path),
        "metrics": loaded.metric_names(),
        "cost_tier": loaded.cost(),
        "cost_tier_reason": loaded.cost_tier_reason(),
        "uses_user_simulation": loaded.uses_user_simulation(),
        "needs_response_reference": loaded.has_reference_metrics(),
        "agent_dir": agent_dir,
        "backend": backend.backend if backend else "not checked",
        "adk_version": adk_version or "not detected",
    }
    validate_config(
        loaded,
        report=report,
        backend=backend,
        agent_dir=agent_dir,
        known_tools=known_tools,
        adk_version=adk_version,
        agent_models=agent_models,
        builtin_tools=builtin_tools,
        num_runs=args.num_runs,
    )

    print(report.render(args.format))
    if report.has_errors():
        return EXIT_FINDINGS
    if args.strict and report.count("warn"):
        return EXIT_FINDINGS
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
