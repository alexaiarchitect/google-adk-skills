"""Read ADK eval result files.

`adk eval` and the programmatic services write one file per run to
``<agent_dir>/.adk/eval_history/<app>_<eval_set>_<unix_ts>.evalset_result.json``.
It is a serialized `EvalSetResult`, dumped by field name, so the keys on disk are
snake_case (this parser accepts camelCase too, since the same models are served
over the dev-server API with aliases).

Four statuses, and the last two both need care:

===============  =  ==================================================
PASSED           1  every evaluated metric met its threshold
FAILED           2  at least one metric scored below its threshold
NOT_EVALUATED    3  the metric never produced a score
INFORMATIONAL    4  ADK 2.10: the metric reported a value and no verdict
===============  =  ==================================================

`NOT_EVALUATED` is not a regression: it means the judge could not be reached, no
reference was available, or a rubric list was empty. `adk eval`'s own summary
counts it in the failed column, which is why this parser keeps it separate - the
fix for a NOT_EVALUATED is a configuration fix, not an agent fix. From 2.14.0
(`d1f2add4f`) a rubric sample whose judge response skips a rubric, names
an unknown one, or gives a verdict that contains neither yes nor no is unscored
(score None) instead of averaged away; through 2.13.0 the remaining rubrics are
averaged, which can turn a fail into a pass. Result files keep only the
majority-voted rubric verdicts, never the per-sample ones.

`INFORMATIONAL` (ADK 2.10) is not a regression either, and not a skipped metric:
it is the status of the four always-on efficiency metrics
(``tool_call_count_v1``, ``inference_call_count_v1``, ``token_usage_v1``,
``invocation_duration_v1``), which report a value and never pass or fail a case.
Their entries carry no `threshold` and no `criterion`; `token_usage_v1` adds a
`details.token_usage_details` breakdown. They must be kept out of pass/fail
counts and out of the NOT_EVALUATED bucket, so this parser tags them and the
analyzers report them in their own table.

Two shapes from ADK 2.13+ (absent through 2.12.0) are read when present and
never required:

* `invocation_duration_v1` gains `details.duration_details`
  (`DurationDetails`: `total_seconds`, `model_seconds`, `tool_seconds`,
  `framework_seconds`, each optional; the three parts add up to the total).
* Vertex-served rubric metrics surface the service's verdicts as ordinary
  `rubric_scores`, plus one entry with `rubric_id` "explanation" that carries
  the service's rationale. That entry is an explanation, not a rubric, so it is
  kept out of the verdicts and reported as the metric's rationale.

One shape from ADK 2.14.0 (7f3517e43) is tolerated: with
`multi_run_config.num_runs` (or `adk eval --num_runs`) above 1, one result file
holds one `EvalCaseResult` per run of each case, each carrying a 0-based
`repetition_index`. 2.13.0 and earlier write neither. When an `eval_id`
repeats within one file, each entry is labelled "run k/N" (`repeat`, `repeats`)
and `RunResult.case_groups()` returns the runs of each case together, so a
comparison can take the per-case mean instead of letting the last run win.

One shape from ADK 2.15.0 (`287c0b0e6`) is read when
present: `multi_run_case_summaries`, ADK's own per-case verdict across the runs
(`MultiRunCaseSummary`: `eval_set_id`, `eval_id`, `final_eval_status`,
`num_runs`, `passed_runs`, `failed_runs`, `crashed_runs`, `not_evaluated_runs`,
`pass_rate` over the decided runs, `overall_eval_metric_results`,
`metric_methods`, `cross_run_results` of `MethodResult` `name` / `value` /
`threshold` / `status` / `note`, `max_crashed_runs`). 2.15.0 writes it `null` for
a single run; `null` or absent leaves `RunResult.multi_run_summaries` None and
everything else unchanged. When it is there, the analyzers prefer it to their
own aggregation of the repeated entries.

The mean of each cross-run criterion over the eval set's cases, which `adk eval`
prints under the set's pass/fail counts from 2.15.0 (`b64b540c1`), is
printed only, never persisted: `summarize_cross_run_criteria` recomputes it from
the per-case `cross_run_results`, and `format_cross_run_criterion` renders ADK's
line.
"""

from __future__ import annotations

import json
import re
import statistics
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

RESULT_SUFFIX = ".evalset_result.json"
EVAL_HISTORY_DIR = Path(".adk") / "eval_history"

STATUS_NAMES = {1: "PASSED", 2: "FAILED", 3: "NOT_EVALUATED", 4: "INFORMATIONAL"}

#: `EvalStatus.INFORMATIONAL`, as the integer a result file carries.
INFORMATIONAL_STATUS = "INFORMATIONAL"

#: The per-type token counts `token_usage_v1` reports under
#: `details.token_usage_details`, nested: total = input (prompt, of which cached,
#: plus tool use) + output (candidates plus reasoning).
TOKEN_USAGE_FIELDS = (
    "total_tokens",
    "input_tokens",
    "prompt_tokens",
    "cached_tokens",
    "tool_use_tokens",
    "output_tokens",
    "candidates_tokens",
    "reasoning_tokens",
)

#: `DurationDetails` (ADK 2.13+): where an invocation's seconds went.
DURATION_FIELDS = ("total_seconds", "model_seconds", "tool_seconds", "framework_seconds")

#: The rubric id Vertex rubric verdicts use for the service's rationale.
EXPLANATION_RUBRIC_ID = "explanation"


def cache_hit_ratio(usage: dict[str, Any] | None) -> float | None:
    """`cached_tokens / prompt_tokens` from a `token_usage_details` breakdown.

    `cached_tokens` is nested inside `prompt_tokens`, so this is the share of
    the prompt the context cache served. None when either count is unreported
    (ADK 2.9 has no efficiency metrics at all; a model may not report cached
    tokens) or the prompt is empty: unknown is not zero.
    """
    if not usage:
        return None
    cached = usage.get("cached_tokens")
    prompt = usage.get("prompt_tokens")
    if not isinstance(cached, (int, float)) or not isinstance(prompt, (int, float)) or prompt <= 0:
        return None
    return round(float(cached) / float(prompt), 4)


#: `<app_name>_<eval_set_id>_<timestamp>`. Both ids may contain underscores, so
#: only the trailing timestamp can be split off reliably; the eval set id comes
#: from the file contents.
_RESULT_NAME = re.compile(r"^(?P<stem>.+)_(?P<ts>\d+(?:\.\d+)?)\.evalset_result\.json$")


def status_name(value: Any) -> str:
    """Normalize a status that may arrive as 1, "PASSED" or "EvalStatus.PASSED"."""
    if isinstance(value, bool):
        return "UNKNOWN"
    if isinstance(value, int):
        return STATUS_NAMES.get(value, f"UNKNOWN({value})")
    text = str(value or "").strip()
    if not text:
        return "UNKNOWN"
    if text.isdigit():
        return STATUS_NAMES.get(int(text), f"UNKNOWN({text})")
    return text.rsplit(".", 1)[-1].upper()


def _get(node: dict[str, Any], *names: str, default: Any = None) -> Any:
    """Field lookup that tolerates snake_case or camelCase keys."""
    for name in names:
        if name in node:
            return node[name]
        camel = re.sub(r"_([a-z])", lambda m: m.group(1).upper(), name)
        if camel in node:
            return node[camel]
    return default


@dataclass
class MetricResult:
    name: str
    score: float | None
    threshold: float | None
    status: str
    rubric_scores: list[dict[str, Any]] = field(default_factory=list)
    #: `token_usage_v1` only: the eight nested per-type counts.
    token_usage: dict[str, float] = field(default_factory=dict)
    #: `invocation_duration_v1` on ADK 2.13+: model / tool /
    #: framework seconds. Empty when the run did not report the split.
    duration: dict[str, float] = field(default_factory=dict)
    #: A Vertex rubric metric's overall rationale (the "explanation" entry).
    explanation: str | None = None

    @property
    def passed(self) -> bool:
        return self.status == "PASSED"

    @property
    def informational(self) -> bool:
        """Reported for tracking, never a verdict (ADK 2.10 efficiency metrics).

        Recognized from the status the file carries, not from the metric name, so
        an efficiency metric ADK adds later is handled without a catalog update.
        """
        return self.status == INFORMATIONAL_STATUS

    @property
    def margin(self) -> float | None:
        if self.score is None or self.threshold is None:
            return None
        return round(self.score - self.threshold, 4)

    def failed_rubrics(self) -> list[str]:
        """Rubric ids the judge answered no to (score below 0.5)."""
        out: list[str] = []
        for entry in self.rubric_scores:
            score = entry.get("score")
            if score is not None and score < 0.5:
                out.append(str(entry.get("rubric_id", "?")))
        return out

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["margin"] = self.margin
        data["failed_rubrics"] = self.failed_rubrics()
        data["informational"] = self.informational
        return data


@dataclass
class InvocationResult:
    index: int
    user_text: str = ""
    actual_tools: list[dict[str, Any]] = field(default_factory=list)
    expected_tools: list[dict[str, Any]] = field(default_factory=list)
    actual_text: str = ""
    expected_text: str = ""
    metrics: list[MetricResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "user_text": self.user_text,
            "actual_tools": [t.get("name") for t in self.actual_tools],
            "expected_tools": [t.get("name") for t in self.expected_tools],
            "metrics": [m.to_dict() for m in self.metrics if not m.informational],
            "efficiency": [m.to_dict() for m in self.metrics if m.informational],
        }


@dataclass
class CaseResult:
    eval_id: str
    status: str
    eval_set_id: str = ""
    session_id: str = ""
    metrics: list[MetricResult] = field(default_factory=list)
    invocations: list[InvocationResult] = field(default_factory=list)
    #: ADK 2.14.0 and later (multi-run): the 0-based run index, else None.
    repetition_index: int | None = None
    #: Set when the same `eval_id` appears more than once in one file:
    #: this entry is run `repeat` of `repeats` (1-based).
    repeat: int | None = None
    repeats: int | None = None

    @property
    def run_label(self) -> str | None:
        """ "run k/N" for a repeated case, None for a case run once."""
        if self.repeat is None or self.repeats is None:
            return None
        return f"run {self.repeat}/{self.repeats}"

    @property
    def passed(self) -> bool:
        return self.status == "PASSED"

    @property
    def not_evaluated(self) -> bool:
        return self.status == "NOT_EVALUATED"

    def metric(self, name: str) -> MetricResult | None:
        for result in self.metrics:
            if result.name == name:
                return result
        return None

    def failing_metrics(self) -> list[MetricResult]:
        return [m for m in self.metrics if m.status == "FAILED"]

    def unevaluated_metrics(self) -> list[MetricResult]:
        return [m for m in self.metrics if m.status == "NOT_EVALUATED"]

    def gate_metrics(self) -> list[MetricResult]:
        """The metrics that can actually pass or fail this case."""
        return [m for m in self.metrics if not m.informational]

    def efficiency_metrics(self) -> list[MetricResult]:
        """The informational efficiency metrics, in the order ADK reported them."""
        return [m for m in self.metrics if m.informational]

    def token_usage(self) -> dict[str, float]:
        """`token_usage_v1`'s per-type breakdown for this case, or `{}` when the
        run did not report one (ADK 2.9, or a case that never ran)."""
        metric = self.metric("token_usage_v1")
        return dict(metric.token_usage) if metric else {}

    def duration_split(self) -> dict[str, float]:
        """Model / tool / framework seconds for this case, or `{}` on every
        version through 2.12.0, which reports only the total."""
        metric = self.metric("invocation_duration_v1")
        return dict(metric.duration) if metric else {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "eval_id": self.eval_id,
            "status": self.status,
            "eval_set_id": self.eval_set_id,
            "session_id": self.session_id,
            **(
                {"repetition_index": self.repetition_index}
                if self.repetition_index is not None
                else {}
            ),
            **({"run_label": self.run_label} if self.run_label else {}),
            "metrics": [m.to_dict() for m in self.gate_metrics()],
            "efficiency": [m.to_dict() for m in self.efficiency_metrics()],
            "invocations": [i.to_dict() for i in self.invocations],
        }


@dataclass
class MethodResult:
    """How one rule judged the runs of a case (`MethodResult`, 2.15.0 and later):
    a cross-run criterion, or the method a metric was judged with."""

    name: str
    value: float | None
    threshold: float | None
    status: str
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class MultiRunSummary:
    """ADK's persisted verdict for one case across its runs
    (`MultiRunCaseSummary`, 2.15.0 and later, `287c0b0e6`)."""

    eval_id: str
    status: str
    eval_set_id: str = ""
    num_runs: int = 0
    passed_runs: int = 0
    failed_runs: int = 0
    crashed_runs: int = 0
    not_evaluated_runs: int = 0
    #: Passed over decided (passed + failed) runs; None when no run was decided.
    pass_rate: float | None = None
    max_crashed_runs: int = 0
    metrics: list[MetricResult] = field(default_factory=list)
    metric_methods: dict[str, MethodResult] = field(default_factory=dict)
    cross_run_results: list[MethodResult] = field(default_factory=list)

    @property
    def decided_runs(self) -> int:
        return self.passed_runs + self.failed_runs

    def to_dict(self) -> dict[str, Any]:
        return {
            "eval_id": self.eval_id,
            "eval_set_id": self.eval_set_id,
            "status": self.status,
            "num_runs": self.num_runs,
            "passed_runs": self.passed_runs,
            "failed_runs": self.failed_runs,
            "crashed_runs": self.crashed_runs,
            "not_evaluated_runs": self.not_evaluated_runs,
            "decided_runs": self.decided_runs,
            "pass_rate": self.pass_rate,
            "max_crashed_runs": self.max_crashed_runs,
            "metrics": [m.to_dict() for m in self.metrics],
            "metric_methods": {k: v.to_dict() for k, v in self.metric_methods.items()},
            "cross_run_results": [r.to_dict() for r in self.cross_run_results],
        }


#: How to read the per-criterion means over an eval set (printed once under them).
CROSS_RUN_MEANS_READING = (
    "Reading the pair: with the same mean pass rate, a lower mean pass^k means the failures "
    "are concentrated in a few cases rather than spread across all of them."
)


def cross_run_means_reading(means: Iterable[CrossRunCriterionSummary]) -> str | None:
    # The reading sentence, only when a pass@k or pass^k mean is there to compare with.
    if any(m.name.startswith(("pass^", "pass@")) for m in means):
        return CROSS_RUN_MEANS_READING
    return None


@dataclass
class CrossRunCriterionSummary:
    """One cross-run criterion's mean over an eval set's cases, as `adk eval`
    prints it from 2.15.0 (`CrossRunCriterionSummary`, `b64b540c1`)."""

    name: str
    mean: float | None
    num_cases_with_value: int
    num_cases: int

    @property
    def line(self) -> str:
        return format_cross_run_criterion(self)

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "line": self.line}


def _cross_run_entries(case: Any) -> list[tuple[str, float | None]]:
    """(name, value) of a case's cross-run results, from a `MultiRunSummary`,
    a `CaseReliability`, a dict, or a bare list of results."""
    entries = (
        case.get("cross_run_results")
        if isinstance(case, dict)
        else (case if isinstance(case, list) else getattr(case, "cross_run_results", None))
    )
    out = []
    for entry in entries or []:
        if isinstance(entry, dict):
            name, value = entry.get("name"), entry.get("value")
        else:
            name, value = getattr(entry, "name", None), getattr(entry, "value", None)
        number = _number(value)
        out.append((str(name), number))
    return out


def summarize_cross_run_criteria(cases: Iterable[Any]) -> list[CrossRunCriterionSummary]:
    """The mean of each cross-run criterion over one eval set's cases, in config
    order, the way `adk eval` 2.15.0 and later compute it (`b64b540c1`).

    The i-th cross-run result of every case is the same criterion, so results are
    grouped by (position, name). A `None` value (fewer decided runs than the
    criterion's k, or no decided run) is left out of the mean, and so is a case
    with no cross-run results at all (run once and not judged), which still counts
    in `num_cases`. Empty when no case has a cross-run result.
    """
    case_list = list(cases)
    values: dict[tuple[int, str], list[float]] = {}
    for case in case_list:
        for index, (name, value) in enumerate(_cross_run_entries(case)):
            bucket = values.setdefault((index, name), [])
            if value is not None:
                bucket.append(value)
    return [
        CrossRunCriterionSummary(
            name=name,
            mean=statistics.mean(found) if found else None,
            num_cases_with_value=len(found),
            num_cases=len(case_list),
        )
        for (_, name), found in sorted(values.items())
    ]


def format_cross_run_criterion(summary: CrossRunCriterionSummary) -> str:
    """ADK's line for one criterion's mean over the eval set:
    `pass_rate: 0.75 (mean over 2 cases)`, `pass^2: 1.00 (mean over 1 of 2 cases)`,
    `pass_rate: 0.67 (mean over 1 case)`, `pass_rate: n/a (no case had a value)`."""
    if summary.mean is None:
        return f"{summary.name}: n/a (no case had a value)"
    if summary.num_cases_with_value == summary.num_cases:
        cases = "1 case" if summary.num_cases == 1 else f"{summary.num_cases} cases"
    else:
        cases = f"{summary.num_cases_with_value} of {summary.num_cases} cases"
    return f"{summary.name}: {summary.mean:.2f} (mean over {cases})"


def run_strip(group: Iterable[CaseResult]) -> str:
    """One letter per run, in run order, the way main's summary table prints
    it: P passed, F failed, C crashed (failed with no metric result), - neither."""
    ordered = sorted(
        enumerate(group),
        key=lambda pair: (pair[1].repetition_index is None, pair[1].repetition_index or 0, pair[0]),
    )
    letters = []
    for _, case in ordered:
        if case.status == "PASSED":
            letters.append("P")
        elif case.status == "FAILED":
            letters.append("F" if case.gate_metrics() else "C")
        else:
            letters.append("-")
    return "".join(letters)


@dataclass
class RunResult:
    path: str
    eval_set_id: str = ""
    app_name: str | None = None
    timestamp: float | None = None
    cases: list[CaseResult] = field(default_factory=list)
    error: str | None = None
    #: `multi_run_case_summaries` (2.15.0 and later); None when the file has
    #: none (every release through 2.14.1, and single runs, which write `null`).
    multi_run_summaries: list[MultiRunSummary] | None = None

    def multi_run_summary(self, eval_id: str) -> MultiRunSummary | None:
        for summary in self.multi_run_summaries or []:
            if summary.eval_id == eval_id:
                return summary
        return None

    @property
    def ok(self) -> bool:
        return self.error is None

    @property
    def passed(self) -> int:
        return sum(1 for case in self.cases if case.status == "PASSED")

    @property
    def failed(self) -> int:
        return sum(1 for case in self.cases if case.status == "FAILED")

    @property
    def not_evaluated(self) -> int:
        return sum(1 for case in self.cases if case.status == "NOT_EVALUATED")

    @property
    def is_clean(self) -> bool:
        """Every case passed, nothing skipped."""
        return bool(self.cases) and self.failed == 0 and self.not_evaluated == 0

    def efficiency(self) -> dict[str, dict[str, Any]]:
        """Mean of each informational metric across the cases that reported it.

        ADK already averages per invocation within a case; this averages those
        case values, so the figure is per invocation, not per run. For
        `token_usage_v1`, 2.13.0 averages over every invocation; 2.14.0
        (`5e52b21a8`) leaves no-usage turns out, so the same run reads higher there.
        """
        totals: dict[str, list[float]] = {}
        usage: dict[str, dict[str, float]] = {}
        for case in self.cases:
            for metric in case.efficiency_metrics():
                if metric.score is not None:
                    totals.setdefault(metric.name, []).append(float(metric.score))
                if metric.token_usage:
                    usage[metric.name] = metric.token_usage
        out: dict[str, dict[str, Any]] = {}
        for name, scores in totals.items():
            out[name] = {
                "mean": round(sum(scores) / len(scores), 4),
                "cases": len(scores),
                "min": min(scores),
                "max": max(scores),
            }
            if name in usage:
                out[name]["token_usage_details"] = usage[name]
        split = self.duration_means()
        if split and "invocation_duration_v1" in out:
            out["invocation_duration_v1"]["duration_details"] = split
        return out

    def duration_means(self) -> dict[str, float]:
        """Mean model / tool / framework seconds across the cases that reported
        the split; `{}` when none did (unknown, not zero)."""
        values: dict[str, list[float]] = {}
        for case in self.cases:
            for key, value in case.duration_split().items():
                values.setdefault(key, []).append(value)
        return {key: round(sum(v) / len(v), 4) for key, v in values.items() if v}

    def token_means(self) -> dict[str, Any]:
        """Mean prompt / cached / output / total tokens per case, and the run's
        cache-hit ratio (summed cached over summed prompt).

        Each mean covers only the cases that reported that count, and is None
        when none did: a 2.9 run, or a model that reports no cached tokens,
        leaves the figure unknown rather than zero.
        """
        keys = ("prompt_tokens", "cached_tokens", "output_tokens", "total_tokens")
        values: dict[str, list[float]] = {key: [] for key in keys}
        cached_sum = prompt_sum = 0.0
        both = 0
        for case in self.cases:
            usage = case.token_usage()
            for key in keys:
                if key in usage:
                    values[key].append(usage[key])
            if "cached_tokens" in usage and usage.get("prompt_tokens"):
                cached_sum += usage["cached_tokens"]
                prompt_sum += usage["prompt_tokens"]
                both += 1
        out: dict[str, Any] = {
            key: (round(sum(found) / len(found), 4) if found else None)
            for key, found in values.items()
        }
        out["cache_hit_ratio"] = round(cached_sum / prompt_sum, 4) if both and prompt_sum else None
        return out

    def case_groups(self) -> dict[str, list[CaseResult]]:
        """Every case's entries by `eval_id`, in file order: one entry for a
        case run once, N for a multi-run file (ADK 2.14.0 and later)."""
        groups: dict[str, list[CaseResult]] = {}
        for case in self.cases:
            groups.setdefault(case.eval_id, []).append(case)
        return groups

    @property
    def repeated(self) -> bool:
        return any(len(group) > 1 for group in self.case_groups().values())

    def case(self, eval_id: str) -> CaseResult | None:
        for case in self.cases:
            if case.eval_id == eval_id:
                return case
        return None

    def summary(self) -> dict[str, Any]:
        out = {
            "path": self.path,
            "eval_set_id": self.eval_set_id,
            "app_name": self.app_name,
            "timestamp": self.timestamp,
            "cases": len(self.cases),
            "passed": self.passed,
            "failed": self.failed,
            "not_evaluated": self.not_evaluated,
            "efficiency": self.efficiency(),
            "cache_hit_ratio": self.token_means()["cache_hit_ratio"],
        }
        if self.multi_run_summaries is not None:
            groups = self.case_groups()
            out["multi_run_case_summaries"] = [
                {**s.to_dict(), "runs": run_strip(groups.get(s.eval_id, []))}
                for s in self.multi_run_summaries
            ]
            out["cross_run_means"] = [
                m.to_dict() for m in summarize_cross_run_criteria(self.multi_run_summaries)
            ]
        return out

    def to_dict(self) -> dict[str, Any]:
        return {**self.summary(), "case_results": [c.to_dict() for c in self.cases]}


# ---------------------------------------------------------------------------
# discovery
# ---------------------------------------------------------------------------


def find_result_files(target: Path | str) -> list[str]:
    """Result files under an agent directory, a project, or a history directory."""
    root = Path(target)
    if root.is_file() and root.name.endswith(RESULT_SUFFIX):
        return [str(root)]
    if not root.is_dir():
        return []
    if root.name == "eval_history":
        return sorted(str(p) for p in root.glob(f"*{RESULT_SUFFIX}"))
    found = [
        str(p)
        for p in root.rglob(f"*{RESULT_SUFFIX}")
        if ".venv" not in p.parts and "node_modules" not in p.parts
    ]
    return sorted(found)


def parse_result_name(path: Path | str, *, eval_set_id: str | None = None) -> dict[str, Any]:
    """Pull what the file name can tell us: the stem and the timestamp.

    `<app_name>_<eval_set_id>_<timestamp>` cannot be split on underscores alone,
    since both ids may contain them. Pass `eval_set_id` (read from the file) to
    recover the app name.
    """
    target = Path(path)
    match = _RESULT_NAME.match(target.name)
    if not match:
        return {}
    stem = match.group("stem")
    info: dict[str, Any] = {"stem": stem, "timestamp": float(match.group("ts"))}
    if eval_set_id and stem.endswith(f"_{eval_set_id}"):
        info["app_name"] = stem[: -(len(eval_set_id) + 1)]
        info["eval_set_id"] = eval_set_id
    elif eval_set_id:
        info["eval_set_id"] = eval_set_id
    return info


def result_identity(path: Path | str) -> dict[str, Any]:
    """App name, eval set id and timestamp for a result file, reading the file
    for the authoritative eval set id."""
    eval_set_id = None
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(raw, str):
            raw = json.loads(raw)
        if isinstance(raw, dict):
            eval_set_id = _get(raw, "eval_set_id")
    except (OSError, ValueError, UnicodeDecodeError):
        pass
    info = parse_result_name(path, eval_set_id=eval_set_id)
    info.setdefault("eval_set_id", eval_set_id or info.get("stem", ""))
    return info


def _content_text(content: Any) -> str:
    if not isinstance(content, dict):
        return ""
    parts = content.get("parts") or []
    return "".join(
        part.get("text", "") for part in parts if isinstance(part, dict) and part.get("text")
    )


def _tool_calls(invocation: Any) -> list[dict[str, Any]]:
    """Expected/actual tool calls, from either intermediate_data shape."""
    if not isinstance(invocation, dict):
        return []
    data = _get(invocation, "intermediate_data")
    calls: list[dict[str, Any]] = []
    if isinstance(data, dict):
        for tool in _get(data, "tool_uses", default=[]) or []:
            if isinstance(tool, dict):
                calls.append({"name": tool.get("name"), "args": tool.get("args") or {}})
        # The InvocationEvents shape keeps calls inside events instead.
        for event in _get(data, "invocation_events", default=[]) or []:
            if not isinstance(event, dict):
                continue
            content = event.get("content") or {}
            for part in (content.get("parts") or []) if isinstance(content, dict) else []:
                call = (
                    part.get("function_call") or part.get("functionCall")
                    if isinstance(part, dict)
                    else None
                )
                if isinstance(call, dict):
                    calls.append({"name": call.get("name"), "args": call.get("args") or {}})
    return calls


def _metric_results(entries: Iterable[Any]) -> list[MetricResult]:
    results: list[MetricResult] = []
    for entry in entries or []:
        if not isinstance(entry, dict):
            continue
        criterion = _get(entry, "criterion") or {}
        threshold = _get(entry, "threshold")
        if threshold is None and isinstance(criterion, dict):
            threshold = criterion.get("threshold")
        details = _get(entry, "details") or {}
        token_usage: dict[str, float] = {}
        rubric_scores = []
        duration: dict[str, float] = {}
        explanation: str | None = None
        if isinstance(details, dict):
            split = _get(details, "duration_details") or {}
            if isinstance(split, dict):
                for key in DURATION_FIELDS:
                    value = _get(split, key)
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        duration[key] = float(value)
            usage = _get(details, "token_usage_details") or {}
            if isinstance(usage, dict):
                for key in TOKEN_USAGE_FIELDS:
                    value = _get(usage, key)
                    if isinstance(value, (int, float)) and not isinstance(value, bool):
                        token_usage[key] = float(value)
            for score in _get(details, "rubric_scores", default=[]) or []:
                if isinstance(score, dict) and _get(score, "rubric_id") == EXPLANATION_RUBRIC_ID:
                    explanation = score.get("rationale") or explanation
                    continue
                if isinstance(score, dict):
                    rubric_scores.append(
                        {
                            "rubric_id": _get(score, "rubric_id"),
                            "score": score.get("score"),
                            "rationale": score.get("rationale"),
                        }
                    )
        results.append(
            MetricResult(
                name=str(_get(entry, "metric_name", default="?")),
                score=_get(entry, "score"),
                threshold=threshold,
                status=status_name(_get(entry, "eval_status")),
                rubric_scores=rubric_scores,
                token_usage=token_usage,
                duration=duration,
                explanation=explanation,
            )
        )
    return results


def parse_result(path: Path | str) -> RunResult:
    """Read one `*.evalset_result.json`."""
    target = Path(path)
    meta = parse_result_name(target)
    run = RunResult(path=str(target), timestamp=meta.get("timestamp"))
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except FileNotFoundError:
        run.error = "file not found"
        return run
    except json.JSONDecodeError as exc:
        run.error = f"invalid JSON: {exc}"
        return run
    except (OSError, UnicodeDecodeError) as exc:
        run.error = str(exc)
        return run

    # Older files were written as a JSON-encoded string containing JSON.
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            run.error = "unrecognized result format"
            return run
    if not isinstance(raw, dict):
        run.error = "result file must contain an object"
        return run

    run.eval_set_id = str(_get(raw, "eval_set_id", default="") or "")
    named = parse_result_name(target, eval_set_id=run.eval_set_id or None)
    run.app_name = named.get("app_name")
    if _get(raw, "creation_timestamp"):
        run.timestamp = _get(raw, "creation_timestamp")

    for entry in _get(raw, "eval_case_results", default=[]) or []:
        if not isinstance(entry, dict):
            continue
        case = CaseResult(
            eval_id=str(_get(entry, "eval_id", default="?")),
            status=status_name(_get(entry, "final_eval_status")),
            eval_set_id=str(_get(entry, "eval_set_id", default=run.eval_set_id) or ""),
            session_id=str(_get(entry, "session_id", default="") or ""),
            metrics=_metric_results(_get(entry, "overall_eval_metric_results", default=[])),
        )
        for index, per in enumerate(
            _get(entry, "eval_metric_result_per_invocation", default=[]) or []
        ):
            if not isinstance(per, dict):
                continue
            actual = _get(per, "actual_invocation") or {}
            expected = _get(per, "expected_invocation") or {}
            case.invocations.append(
                InvocationResult(
                    index=index,
                    user_text=_content_text(
                        _get(expected, "user_content") or _get(actual, "user_content")
                    ),
                    actual_tools=_tool_calls(actual),
                    expected_tools=_tool_calls(expected),
                    actual_text=_content_text(_get(actual, "final_response")),
                    expected_text=_content_text(_get(expected, "final_response")),
                    metrics=_metric_results(_get(per, "eval_metric_results", default=[])),
                )
            )
        repetition = _get(entry, "repetition_index")
        if isinstance(repetition, int) and not isinstance(repetition, bool):
            case.repetition_index = repetition
        run.cases.append(case)
    _label_repeats(run)
    summaries = _get(raw, "multi_run_case_summaries")
    if isinstance(summaries, list):
        run.multi_run_summaries = [
            _multi_run_summary(entry, run.eval_set_id)
            for entry in summaries
            if isinstance(entry, dict)
        ]
    return run


def _number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _method_result(entry: Any, name: str | None = None) -> MethodResult | None:
    if not isinstance(entry, dict):
        return None
    note = _get(entry, "note")
    return MethodResult(
        name=str(_get(entry, "name", default=name or "?") or name or "?"),
        value=_number(_get(entry, "value")),
        threshold=_number(_get(entry, "threshold")),
        status=status_name(_get(entry, "status")),
        note=str(note) if note is not None else None,
    )


def _multi_run_summary(entry: dict[str, Any], eval_set_id: str) -> MultiRunSummary:
    methods = _get(entry, "metric_methods") or {}
    cross = _get(entry, "cross_run_results") or []
    return MultiRunSummary(
        eval_id=str(_get(entry, "eval_id", default="?") or "?"),
        status=status_name(_get(entry, "final_eval_status")),
        eval_set_id=str(_get(entry, "eval_set_id", default=eval_set_id) or eval_set_id),
        num_runs=_count(_get(entry, "num_runs")),
        passed_runs=_count(_get(entry, "passed_runs")),
        failed_runs=_count(_get(entry, "failed_runs")),
        crashed_runs=_count(_get(entry, "crashed_runs")),
        not_evaluated_runs=_count(_get(entry, "not_evaluated_runs")),
        pass_rate=_number(_get(entry, "pass_rate")),
        max_crashed_runs=_count(_get(entry, "max_crashed_runs")),
        metrics=_metric_results(_get(entry, "overall_eval_metric_results", default=[]) or []),
        metric_methods={
            str(name): result
            for name, value in (methods.items() if isinstance(methods, dict) else [])
            if (result := _method_result(value, str(name))) is not None
        },
        cross_run_results=[
            r for r in (_method_result(e) for e in (cross if isinstance(cross, list) else [])) if r
        ],
    )


def _label_repeats(run: RunResult) -> None:
    """Number the entries of every `eval_id` that repeats within the file,
    by `repetition_index` when present, else in file order."""
    for group in run.case_groups().values():
        if len(group) < 2:
            continue
        ordered = sorted(
            enumerate(group),
            key=lambda pair: (
                pair[1].repetition_index is None,
                pair[1].repetition_index or 0,
                pair[0],
            ),
        )
        for position, (_, case) in enumerate(ordered, start=1):
            case.repeat = position
            case.repeats = len(group)


def latest_per_evalset(paths: Iterable[Path | str]) -> dict[str, str]:
    """Newest result file for each eval set id."""
    newest: dict[str, tuple[float, str]] = {}
    for path in paths:
        meta = result_identity(path)
        eval_set = meta.get("eval_set_id") or Path(path).stem
        stamp = meta.get("timestamp")
        if stamp is None:
            try:
                stamp = Path(path).stat().st_mtime
            except OSError:
                stamp = 0.0
        current = newest.get(eval_set)
        if current is None or stamp > current[0]:
            newest[eval_set] = (float(stamp), str(path))
    return {key: value[1] for key, value in sorted(newest.items())}


def group_runs(paths: Iterable[Path | str], *, eval_set_id: str | None = None) -> list[RunResult]:
    """Parse several result files, oldest first, optionally for one eval set."""
    runs: list[RunResult] = []
    for path in paths:
        if eval_set_id and result_identity(path).get("eval_set_id") != eval_set_id:
            continue
        runs.append(parse_result(path))
    runs.sort(key=lambda r: (r.timestamp or 0.0, r.path))
    return runs


def case_metric_scores(group: Iterable[CaseResult]) -> dict[str, float]:
    """Each gate metric's score for one case, averaged over the case's runs.

    Informational efficiency metrics and metrics with no numeric score (a case
    that was not evaluated) are left out.
    """
    values: dict[str, list[float]] = {}
    for case in group:
        for metric in case.gate_metrics():
            if isinstance(metric.score, (int, float)) and not isinstance(metric.score, bool):
                values.setdefault(metric.name, []).append(float(metric.score))
    return {name: sum(found) / len(found) for name, found in values.items()}


def shared_metric_means(
    baseline: dict[str, dict[str, float]],
    candidate: dict[str, dict[str, float]],
) -> dict[str, dict[str, Any]]:
    """Per metric: the baseline and candidate mean over the cases both runs
    scored on it, the delta (candidate minus baseline, on the metric's own
    scale) and how many cases that is.

    Both inputs map a case key to `case_metric_scores`. Restricting to shared
    cases keeps an added or removed case from moving a mean on its own; a mean
    still hides which cases moved, so read it next to the per-case flips.
    """
    names = sorted(
        {name for scores in (*baseline.values(), *candidate.values()) for name in scores}
    )
    out: dict[str, dict[str, Any]] = {}
    for name in names:
        keys = sorted(
            key
            for key in set(baseline) & set(candidate)
            if name in baseline[key] and name in candidate[key]
        )
        if not keys:
            continue
        before = sum(baseline[key][name] for key in keys) / len(keys)
        after = sum(candidate[key][name] for key in keys) / len(keys)
        out[name] = {
            "baseline": round(before, 4),
            "candidate": round(after, 4),
            "delta": round(after - before, 4),
            "cases": len(keys),
        }
    return out
