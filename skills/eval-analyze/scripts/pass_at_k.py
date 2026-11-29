#!/usr/bin/env python3
"""Measure reliability across repeated runs.

One green run is one sample. An LLM agent is not deterministic, so the useful
question is not "does it work" but "how often, and where is it fragile".

`pass@1` is what a user gets: one attempt per request. `pass@k` is the chance
that at least one of k attempts succeeds. The gap between them is **fragility** -
how much the agent depends on being lucky or on retrying.

Through 2.14.1 ADK has no pass@k of its own. `adk eval` runs each case once, and
`AgentEvaluator(num_runs=N)` averages scores across runs, which hides exactly the
variance this measures. So produce the runs with `/adk:eval-run --runs N`, which
keeps each run's results separate, then aggregate here. ADK 2.14.0 adds
`multi_run_config` (`num_runs`, `cross_run_scoring`, `pass_rate` criteria) and
`adk eval --num_runs`, read by `adk eval` only (2.13.0 and earlier ignore the
key); `pass_at_k` / `pass_hat_k` criteria come in 2.15.0 (`5c7a8297e`,
CFG078). This script works on every version. A result file that
carries ADK's `multi_run_case_summaries` (2.15.0 and later, `287c0b0e6`) gives
each case's counts directly: passed over decided runs, so pass@1 is ADK's
`pass_rate`, with crashed and not-evaluated runs and the cross-run criteria
listed under the table; without it (every release through 2.14.1) nothing changes.

Under the whole-suite line it prints the mean of each cross-run criterion over
the eval set's cases, the lines `adk eval` 2.15.0 and later print for
`cross_run_criteria` (`b64b540c1`) and never persist (`pass_rate: 0.75 (mean over
2 cases)`, `pass^3: 0.41 (mean over 11 of 12 cases)`, `pass_rate: n/a (no case
had a value)`): from ADK's per-case `cross_run_results` when one result file
carries them, otherwise computed by this plugin from the result files (pass
rate, then pass@k and pass^k for each --k above 1). Report-only: the exit code
does not change.

    pass_at_k.py --dir <eval_history> [--evalset ID] [--last N] [--k 1,3,5]

Exit codes: 0 every case reliable, 1 something is not, 2 nothing to read.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))

from adk_skills.layout import detect_layout
from adk_skills.passk import DEFAULT_KS, RUN_GUIDANCE, aggregate
from adk_skills.report import EXIT_FINDINGS, EXIT_OK, EXIT_USAGE
from adk_skills.results import find_result_files, group_runs, result_identity


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("path", nargs="?", default=".", help="agent dir, project, or history dir")
    parser.add_argument("--dir", help="an eval_history directory")
    parser.add_argument("--evalset", help="eval set id (required when several are present)")
    parser.add_argument("--last", type=int, help="use only the most recent N runs")
    parser.add_argument("--k", default=",".join(str(k) for k in DEFAULT_KS))
    parser.add_argument("--format", choices=("json", "md"), default="md")
    parser.add_argument("--json", action="store_const", const="json", dest="format")
    args = parser.parse_args(argv)

    source = Path(args.dir) if args.dir else Path(args.path)
    if not source.exists():
        print(f"error: {source} does not exist", file=sys.stderr)
        return EXIT_USAGE

    files = find_result_files(source)
    if not files and source.is_dir():
        for history in detect_layout(source).eval_history_dirs:
            files.extend(find_result_files(history))
    if not files:
        print(f"error: no eval results under {source}", file=sys.stderr)
        return EXIT_USAGE

    eval_set_id = args.evalset
    if not eval_set_id:
        present = {result_identity(path).get("eval_set_id") for path in files}
        present.discard(None)
        if len(present) > 1:
            print(
                f"error: several eval sets here ({', '.join(sorted(present))}); pass --evalset",
                file=sys.stderr,
            )
            return EXIT_USAGE
        eval_set_id = next(iter(present), None)

    runs = group_runs(files, eval_set_id=eval_set_id)
    runs = [run for run in runs if run.ok]
    if args.last:
        runs = runs[-args.last :]
    if not runs:
        print(f"error: no readable runs for {eval_set_id!r}", file=sys.stderr)
        return EXIT_USAGE

    try:
        ks = [int(k) for k in args.k.split(",") if k.strip()]
    except ValueError:
        print("error: --k must be comma-separated integers", file=sys.stderr)
        return EXIT_USAGE

    report = aggregate(runs, ks=ks, eval_set_id=eval_set_id)

    if args.format == "json":
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(report.to_md())
        print()
        if report.unreliable:
            print(
                "Read `pass@1` as production behaviour: one attempt per request. A case at "
                "0.40 fails three requests in five, whatever `pass@5` says."
            )
            print()
            print("Next:")
            print(
                "  - take the weakest case to /adk:agent-debug: a case that sometimes passes "
                "is a different diagnosis from one that never does"
            )
            print("  - after a fix, re-run and compare, rather than trusting one green run")
        else:
            print(
                f"Every case is reliable over {report.runs} run(s). For a release decision, "
                f"{RUN_GUIDANCE['qualification']} runs distinguish 95% from 99%; "
                f"{report.runs} cannot."
            )

    return EXIT_OK if report.all_reliable else EXIT_FINDINGS


if __name__ == "__main__":
    raise SystemExit(main())
