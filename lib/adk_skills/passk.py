"""Reliability across repeated runs: pass@k and fragility.

An LLM agent is not deterministic, so one green run is one sample, not a result.
The question a suite should answer is not "does it work" but "how often does it
work, and where is it fragile".

Through 2.14.1 ADK has no pass@k of its own: `adk eval` runs each case once
unless `multi_run_config` says otherwise, and `AgentEvaluator(num_runs=N)`
*averages* metric scores across runs, which hides the variance this module is
looking for (2.15.0 adds `pass_at_k` / `pass_hat_k` cross-run criteria). So the
plugin can run the same eval set several times with a single run each, and
aggregates here on every version. A result file that carries ADK's own
`multi_run_case_summaries` (2.15.0 and later, `287c0b0e6`)
supplies a case's counts instead: passed over decided runs, ADK's `pass_rate`,
with crashed and not-evaluated runs reported apart.

`PassKReport.cross_run_means` gives the mean of pass rate, pass@k and pass^k over
the eval set's cases, the lines `adk eval` 2.15.0 and later print for
`cross_run_criteria` (`b64b540c1`), computed here from the plugin's own per-case
counts so they read the same on every version. Report-only.

`pass@k` is the probability that at least one of *k* independent attempts passes,
estimated without bias from *n* observed runs of which *c* passed::

    pass@k = 1 - C(n - c, k) / C(n, k)

Read two numbers together: **pass@1** is how the agent behaves in production, one
shot per user request. The gap between pass@1 and pass@k is **fragility** - how
much the agent depends on being lucky or on retrying.

How many runs: 5 separates "usually works" from "often fails", but not 95% from
90%. Use 5 while iterating, 10-20 before a release, and 50-100 when qualifying
something that spends money or touches a person.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from .results import (
    CrossRunCriterionSummary,
    cross_run_means_reading,
    summarize_cross_run_criteria,
)

RELIABLE = 0.95
MARGINAL = 0.70

DEFAULT_KS = (1, 3, 5)

RUN_GUIDANCE = {
    "iterating": 5,
    "pre_release": 20,
    "qualification": 50,
}


def pass_at_k(n: int, c: int, k: int) -> float:
    """Unbiased pass@k for `c` passing runs out of `n`, in product form."""
    if n <= 0 or k <= 0:
        return 0.0
    if c <= 0:
        return 0.0
    k = min(k, n)
    if n - c < k:
        return 1.0
    probability = 1.0
    for i in range(k):
        probability *= (n - c - i) / (n - i)
    return 1.0 - probability


def classify(rate: float) -> str:
    """Label a pass@1 rate."""
    if rate >= RELIABLE:
        return "RELIABLE"
    if rate >= MARGINAL:
        return "MARGINAL"
    return "UNRELIABLE"


def runs_needed(goal: str = "iterating") -> int:
    return RUN_GUIDANCE.get(goal, 5)


def resolution_warning(n: int) -> str | None:
    """What a given run count can and cannot distinguish."""
    if n < 3:
        return (
            f"{n} run(s) cannot measure reliability at all; it only tells you the agent "
            "can pass once"
        )
    if n < 10:
        return (
            f"{n} runs separate 'usually works' from 'often fails', but not 95% from 90%; "
            "use 10-20 before a release"
        )
    if n < 50:
        return f"{n} runs give a usable pre-release estimate; 50+ for release qualification"
    return None


@dataclass
class CaseReliability:
    eval_id: str
    runs: int
    passes: int
    statuses: list[str] = field(default_factory=list)
    pass_at: dict[int, float] = field(default_factory=dict)
    #: Set when ADK's multi-run summary supplied (some of) the counts: `runs`
    #: is then the decided runs, and these are the runs it left undecided.
    from_adk_summary: bool = False
    crashed_runs: int = 0
    not_evaluated_runs: int | None = None
    #: The cross-run criteria ADK reported, as dicts (name, value, threshold, status, note).
    cross_run_results: list[dict[str, Any]] = field(default_factory=list)
    #: Passed + failed runs (crashed and not-evaluated runs left out, as ADK
    #: does); None means every run counted was decided.
    decided_runs: int | None = None

    @property
    def decided(self) -> int:
        return self.runs if self.decided_runs is None else self.decided_runs

    def cross_run_values(self, ks: Iterable[int]) -> list[dict[str, Any]]:
        """This case's pass rate, pass@k and pass^k (k > 1) over its decided
        runs, with ADK's names and ADK's None when fewer than k runs were
        decided (`_multi_run_aggregation_methods.py`, 2.15.0 and later)."""
        decided, passed = self.decided, min(self.passes, self.decided)
        k_values = [k for k in ks if k > 1]
        out = [{"name": "pass_rate", "value": passed / decided if decided else None}]
        out.extend(
            {
                "name": f"pass@{k}",
                "value": (
                    1.0 - math.comb(decided - passed, k) / math.comb(decided, k)
                    if decided >= k
                    else None
                ),
            }
            for k in k_values
        )
        out.extend(
            {
                "name": f"pass^{k}",
                "value": (math.comb(passed, k) / math.comb(decided, k) if decided >= k else None),
            }
            for k in k_values
        )
        return out

    @property
    def pass_rate(self) -> float:
        return self.passes / self.runs if self.runs else 0.0

    @property
    def tag(self) -> str:
        return classify(self.pass_rate)

    @property
    def not_evaluated(self) -> int:
        if self.not_evaluated_runs is not None:
            return self.not_evaluated_runs
        return sum(1 for status in self.statuses if status == "NOT_EVALUATED")

    @property
    def fragility(self) -> float:
        """How much a retry buys: pass@k_max minus pass@1."""
        if not self.pass_at:
            return 0.0
        best = max(self.pass_at)
        return round(self.pass_at[best] - self.pass_at.get(1, 0.0), 4)

    @property
    def flaky(self) -> bool:
        return 0 < self.passes < self.runs

    def to_dict(self) -> dict[str, Any]:
        return {
            "eval_id": self.eval_id,
            "runs": self.runs,
            "passes": self.passes,
            "pass_rate": round(self.pass_rate, 4),
            "tag": self.tag,
            "flaky": self.flaky,
            "not_evaluated": self.not_evaluated,
            "pass_at": {str(k): round(v, 4) for k, v in sorted(self.pass_at.items())},
            "fragility": self.fragility,
            "statuses": self.statuses,
            **(
                {
                    "source": "adk_multi_run_summary",
                    "crashed_runs": self.crashed_runs,
                    "cross_run_results": self.cross_run_results,
                }
                if self.from_adk_summary
                else {}
            ),
        }


@dataclass
class PassKReport:
    eval_set_id: str
    runs: int
    ks: list[int]
    cases: list[CaseReliability] = field(default_factory=list)
    perfect_runs: int = 0
    run_paths: list[str] = field(default_factory=list)
    warning: str | None = None
    #: With ADK's multi-run summary: the fewest runs any summarized case had
    #: (its `num_runs`, summed over the files); None without one.
    runs_per_case: int | None = None

    @property
    def suite_pass_at(self) -> dict[int, float]:
        """Whole-suite reliability: a run counts only if every case passed."""
        return {k: pass_at_k(self.runs, self.perfect_runs, k) for k in self.ks}

    @property
    def weakest(self) -> list[CaseReliability]:
        return sorted(self.cases, key=lambda c: (c.pass_rate, c.eval_id))

    @property
    def unreliable(self) -> list[CaseReliability]:
        return [case for case in self.cases if case.tag != "RELIABLE"]

    @property
    def all_reliable(self) -> bool:
        return bool(self.cases) and not self.unreliable

    @property
    def cross_run_means_source(self) -> str:
        """Where `cross_run_means` comes from: ADK's per-case `cross_run_results`
        when one result file carries ADK's multi-run summary with them, else the
        plugin's own per-case counts."""
        if self.runs == 1 and any(case.cross_run_results for case in self.cases):
            return "adk"
        return "plugin"

    def cross_run_means(self) -> list[CrossRunCriterionSummary]:
        """The mean of each cross-run criterion over the cases: the lines `adk
        eval` prints for `cross_run_criteria` from 2.15.0 (`b64b540c1`).
        From ADK's own per-case results when one file carries them; otherwise
        pass rate, pass@k and pass^k (each k > 1 asked for) from this report's
        counts. Report-only."""
        if self.cross_run_means_source == "adk":
            return summarize_cross_run_criteria(self.cases)
        return summarize_cross_run_criteria(case.cross_run_values(self.ks) for case in self.cases)

    def cross_run_means_label(self) -> str:
        if self.cross_run_means_source == "adk":
            return (
                "from ADK's per-case `cross_run_results`; `adk eval` 2.15.0 and later "
                "print these lines and do not persist them"
            )
        files = f"{self.runs} result file{'s' if self.runs != 1 else ''}"
        return f"computed by this plugin from {files}; ADK 2.15.0 and later print the same line"

    def cross_run_means_lines(self) -> list[str]:
        means = self.cross_run_means()
        if not means:
            return []
        return [
            (
                f"Mean over the eval set's {len(self.cases)} case(s), per criterion "
                f"({self.cross_run_means_label()}; report-only, the exit code does not change):"
            ),
            *(f"- {m.line}" for m in means),
            *(["", reading] if (reading := cross_run_means_reading(means)) else []),
        ]

    def to_dict(self) -> dict[str, Any]:
        return {
            "eval_set_id": self.eval_set_id,
            "runs": self.runs,
            "run_paths": self.run_paths,
            "ks": self.ks,
            "thresholds": {"reliable": RELIABLE, "marginal": MARGINAL},
            "perfect_runs": self.perfect_runs,
            "suite_pass_at": {str(k): round(v, 4) for k, v in self.suite_pass_at.items()},
            "cases": [case.to_dict() for case in self.weakest],
            "all_reliable": self.all_reliable,
            "warning": self.warning,
            "cross_run_means": {
                "source": self.cross_run_means_source,
                "label": self.cross_run_means_label(),
                "criteria": [m.to_dict() for m in self.cross_run_means()],
            },
            **({"runs_per_case": self.runs_per_case} if self.runs_per_case is not None else {}),
        }

    def to_md(self) -> str:
        title = (
            f"{self.runs_per_case} run(s) per case ({self.runs} result file(s), ADK "
            "multi-run summary)"
            if self.runs_per_case is not None
            else f"{self.runs} run(s)"
        )
        lines = [
            f"## Reliability over {title} — `{self.eval_set_id or 'suite'}`",
            "",
        ]
        if self.warning:
            lines.extend([f"> {self.warning}", ""])

        header = "| case | passed | pass@1 | " + " | ".join(f"pass@{k}" for k in self.ks if k != 1)
        lines.append(header + " | fragility | verdict |")
        lines.append("|---" * (4 + max(0, len(self.ks) - 1)) + "|---|")
        for case in self.weakest:
            cells = [
                f"`{case.eval_id}`",
                f"{case.passes}/{case.runs}",
                f"{case.pass_at.get(1, 0.0):.2f}",
            ]
            cells.extend(f"{case.pass_at.get(k, 0.0):.2f}" for k in self.ks if k != 1)
            cells.append(f"{case.fragility:+.2f}")
            cells.append(case.tag)
            lines.append("| " + " | ".join(cells) + " |")

        suite = self.suite_pass_at
        lines.extend(
            [
                "",
                (
                    f"Whole-suite: {self.perfect_runs}/{self.runs} runs had every case pass "
                    f"(suite pass@1 {suite.get(1, 0.0):.2f})."
                ),
            ]
        )
        means = self.cross_run_means_lines()
        if means:
            lines.extend(["", *means, ""])
        summarized = [case for case in self.cases if case.from_adk_summary]
        if summarized:
            lines.append(
                "ADK's multi-run summary (`multi_run_case_summaries`, 2.15.0 and later) "
                "supplied the counts for "
                + ", ".join(f"`{c.eval_id}`" for c in summarized)
                + ": passed over decided runs, so pass@1 is ADK's pass rate; crashed and "
                "not-evaluated runs are left out of it."
            )
            for case in summarized:
                undecided = []
                if case.crashed_runs:
                    undecided.append(f"{case.crashed_runs} crashed")
                if case.not_evaluated:
                    undecided.append(f"{case.not_evaluated} not evaluated")
                rules = [
                    f"`{r['name']}` {'n/a' if r.get('value') is None else format(r['value'], 'g')}"
                    f" -> {r['status']}"
                    for r in case.cross_run_results
                ]
                if undecided or rules:
                    lines.append(
                        f"- `{case.eval_id}`: "
                        + "; ".join(([", ".join(undecided)] if undecided else []) + rules)
                    )
        flaky = [case for case in self.cases if case.flaky]
        if flaky:
            lines.append(
                "Flaky case(s) to investigate first: "
                + ", ".join(f"`{case.eval_id}`" for case in flaky)
            )
        return "\n".join(lines)


def aggregate(
    runs: Sequence[Any],
    *,
    ks: Iterable[int] = DEFAULT_KS,
    eval_set_id: str | None = None,
) -> PassKReport:
    """Build a reliability report from several `RunResult`s of the same eval set."""
    run_list = list(runs)
    k_values = sorted({int(k) for k in ks if int(k) >= 1})
    report = PassKReport(
        eval_set_id=eval_set_id or (run_list[0].eval_set_id if run_list else ""),
        runs=len(run_list),
        ks=k_values,
        run_paths=[run.path for run in run_list],
    )
    if not run_list:
        report.warning = "no result files found for this eval set"
        return report

    report.warning = resolution_warning(len(run_list))

    by_case: dict[str, list[str]] = {}
    # eval_id -> [decided, passed, crashed, not evaluated, cross-run results]
    summarized: dict[str, list[Any]] = {}
    plain: dict[str, list[str]] = {}
    for run in run_list:
        summaries = {s.eval_id: s for s in getattr(run, "multi_run_summaries", None) or []}
        for case in run.cases:
            by_case.setdefault(case.eval_id, []).append(case.status)
            if case.eval_id not in summaries:
                plain.setdefault(case.eval_id, []).append(case.status)
        for eval_id, summary in summaries.items():
            by_case.setdefault(eval_id, [])
            counts = summarized.setdefault(eval_id, [0, 0, 0, 0, []])
            counts[0] += summary.decided_runs
            counts[1] += summary.passed_runs
            counts[2] += summary.crashed_runs
            counts[3] += summary.not_evaluated_runs
            counts[4].extend(r.to_dict() for r in summary.cross_run_results)
        if run.is_clean:
            report.perfect_runs += 1

    for eval_id, statuses in sorted(by_case.items()):
        own = plain.get(eval_id, [])
        passes = sum(1 for status in own if status == "PASSED")
        runs_seen = len(own)
        reliability = CaseReliability(
            eval_id=eval_id, runs=runs_seen, passes=passes, statuses=statuses
        )
        decided_own = sum(1 for status in own if status in ("PASSED", "FAILED"))
        reliability.decided_runs = decided_own
        if eval_id in summarized:
            decided, passed, crashed, not_evaluated, cross = summarized[eval_id]
            reliability.from_adk_summary = True
            reliability.runs = runs_seen + decided
            reliability.passes = passes + passed
            reliability.crashed_runs = crashed
            reliability.not_evaluated_runs = not_evaluated + sum(
                1 for status in own if status == "NOT_EVALUATED"
            )
            reliability.cross_run_results = cross
            reliability.decided_runs = decided_own + decided
        reliability.pass_at = {
            k: pass_at_k(reliability.runs, reliability.passes, k) for k in k_values
        }
        report.cases.append(reliability)

    if summarized:
        per_case = {eval_id: 0 for eval_id in summarized}
        for run in run_list:
            for summary in getattr(run, "multi_run_summaries", None) or []:
                per_case[summary.eval_id] += summary.num_runs
        report.runs_per_case = min(per_case.values())
        report.warning = resolution_warning(max(report.runs, report.runs_per_case))

    missing = [
        case.eval_id
        for case in report.cases
        if case.runs != report.runs and not case.from_adk_summary
    ]
    if missing:
        note = (
            "case(s) missing from some runs (an eval set changed between runs, or a run "
            f"crashed): {', '.join(missing[:5])}"
        )
        report.warning = f"{report.warning}; {note}" if report.warning else note
    return report
