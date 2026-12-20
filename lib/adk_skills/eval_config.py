"""Validate an ADK eval config (`test_config.json` / `eval_config.json`).

Shape, in snake_case (camelCase aliases also parse)::

    {
      "criteria": {
        "tool_trajectory_avg_score": {"threshold": 1.0, "match_type": "IN_ORDER"},
        "response_match_score": 0.0,
        "hallucinations_v1": {
          "threshold": 0.8,
          "judge_model_options": {"judge_model": "gemini-flash-latest", "num_samples": 3},
          "evaluate_intermediate_nl_responses": true
        }
      },
      "custom_metrics": {"my_metric": {"code_config": {"name": "pkg.module.fn"}}},
      "user_simulator_config": {"type": "llm_backed", "model": "gemini-flash-latest"},
      "live_model_config": {"timeout_seconds": 300}
    }

A criterion value is either a bare threshold float or an object. Two traps this
validator exists to catch:

* ADK's criterion models allow extra keys, so a misspelled field such as
  ``match_types`` is accepted and silently ignored - the eval still runs, just
  not the way you meant.
* The config must be JSON. ``EvalConfig.model_validate_json`` is what reads it,
  so a YAML file cannot be passed to ``--config_file_path``.
* The four ADK 2.10 efficiency metrics (``tool_call_count_v1``,
  ``inference_call_count_v1``, ``token_usage_v1``, ``invocation_duration_v1``)
  must not appear in ``criteria`` at all. ``EvalConfig.model_validate`` accepts
  them on both 2.9 and 2.10 - a threshold coerces silently - and the run then
  raises when the evaluator is looked up. They are reported automatically on
  every 2.10 run, so there is nothing to configure.
* ``tool_parameter_match`` is registered from ADK 2.15.0 (``04ba41209``).
  A release through 2.14.1 accepts the config and the metric then reads
  NOT_EVALUATED, and from 2.15.0 a criterion ``ToolParameterMatchCriterion``
  rejects is caught per metric, so it reads NOT_EVALUATED too (CFG079).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import DEPRECATED_MODELS
from .env import (
    BackendInfo,
    classify_model_id,
    is_live_model_id,
    runner_at_least,
    version_at_least,
    version_is_parsable,
)
from .evalset import key_style, normalize_keys
from .metrics import (
    INFORMATIONAL_METRICS,
    JUDGE_DEFAULTS,
    MATCH_TYPES,
    METRIC_CATALOG,
    cost_tier,
    cost_tier_reason,
    incompatible_with_user_sim,
    informational_metrics,
    suggest,
)
from .report import GapReport

CONFIG_KEYS = frozenset(
    {"criteria", "custom_metrics", "user_simulator_config", "live_model_config"}
)

#: Read by `adk eval` from ADK 2.14.0 (7f3517e43). `EvalConfig` on 2.9.2, 2.12.0
#: and 2.13.0 sets no `extra`, so the key is dropped silently there, whatever it
#: holds; `AgentEvaluator` and `adk web` ignore it on 2.14.0 too.
MULTI_RUN_KEY = "multi_run_config"
MULTI_RUN_FIELDS = frozenset(
    {
        "num_runs",
        "max_crashed_runs",
        "cross_run_scoring",
        "cross_run_scoring_by_metric",
        "cross_run_criteria",
        "custom_methods",
    }
)
#: Built-in cross-run methods (`_multi_run_aggregation_methods.py`, 2.14.0):
#: True combines scores (a plain name, judged against the metric's threshold),
#: False counts passing runs (an object with a threshold of its own).
MULTI_RUN_METHODS = {
    "mean_over_invocations": True,
    "mean_of_runs": True,
    "min_over_runs": True,
    "pass_rate": False,
}
_SRC_MULTI_RUN = "adk-python v2.14.0: evaluation/eval_config.py (MultiRunConfig)"
#: `cross_run_criteria` methods 2.15.0 and later know (`PassKMultiRunCriterion`,
#: 5c7a8297e + c44adfd68): `k` (>= 1) required, `threshold` optional (without
#: it the value is only reported).
PASS_K_METHODS = ("pass_at_k", "pass_hat_k")
PASS_K_COMMIT = "5c7a8297e"
#: The first release with pass-k criteria. Main's `version.py` reads 2.17.1 as
#: well, so a git-main runner takes the same branch. An unprobed runner is the
#: 2.17 target and has them too (`unprobed=True` at every gate, the way the
#: 2.14.0 gates moved when the target became 2.14).
PASS_K_SINCE = "2.15.0"
_SRC_PASS_K = (
    "adk-python v2.14.1 (`ae1265b13`): evaluation/eval_config.py (MultiRunCriterion, "
    'extra="forbid", threshold required); v2.15.0 5c7a8297e, c44adfd68: '
    "PassKMultiRunCriterion"
)

#: A metric 2.15.0 and later register (04ba41209): argument-level partial
#: credit for expected tool calls. Every release through 2.14.1 accepts the
#: config and then logs `tool_parameter_match not found in registry.`, so the
#: metric reads NOT_EVALUATED. Unprobed (the 2.17 target) and a git-main
#: runner (version.py reads 2.17.1) take the 2.15.0 branch, as for pass-k.
TOOL_PARAMETER_MATCH = "tool_parameter_match"
TOOL_PARAMETER_MATCH_COMMIT = "04ba41209"
TOOL_PARAMETER_MATCH_SINCE = "2.15.0"
#: The matchers ADK ships (`_RESERVED_ARG_MATCHER_TYPES`) and the fields each
#: takes. Matchers and `ToolArgsMatcher` set `extra="forbid"`.
ARG_MATCHER_FIELDS: dict[str, frozenset[str]] = {
    "exact": frozenset({"type"}),
    "casefold": frozenset({"type"}),
    "numeric": frozenset({"type", "tolerance"}),
    "contains": frozenset({"type"}),
    "ignore": frozenset({"type"}),
    "semantic": frozenset(
        {"type", "model", "criteria", "generate_content_config", "timeout_seconds"}
    ),
}
ARGS_MATCHER_KEYS = frozenset({"default_matcher", "per_arg_matchers", "allow_extra_args"})
_SRC_TOOL_PARAMETER_MATCH = (
    "adk-python v2.15.0 (`802db43ab`), 04ba41209: evaluation/eval_metrics.py "
    "(ToolParameterMatchCriterion), evaluation/_tool_parameter_match_evaluator.py "
    "(_get_criterion), tools/tool_args_matcher/_tool_args_matcher.py (ToolArgsMatcher)"
)
_SRC_TOOL_PARAMETER_MATCH_RELEASE = (
    "adk-python v2.14.1 (`ae1265b13`): evaluation/metric_evaluator_registry.py (NotFoundError "
    '"not found in registry."), evaluation/local_eval_service.py ("Metric evaluation '
    'failed" -> NOT_EVALUATED); v2.15.0 04ba41209 registers tool_parameter_match'
)

#: Read from ADK 2.14.0 (e9e8f6156): caps how many eval cases `LocalEvalService`
#: runs at once. `adk eval --parallelism N` or `AgentEvaluator.evaluate(
#: parallelism=N)` beats the key, the key beats the service default of 4.
#: `EvalConfig` through 2.13.0 (2.9.2, 2.13.0) drops it silently.
PARALLELISM_KEY = "parallelism"
#: Top-level keys only 2.14.0 and later read; CFG004 leaves them to CFG072 / CFG077.
MAIN_ONLY_KEYS = frozenset({MULTI_RUN_KEY, PARALLELISM_KEY})
_SRC_PARALLELISM = (
    "adk-python v2.14.0 (e9e8f6156): evaluation/eval_config.py "
    "(`parallelism: int | None = Field(default=None, ge=1)`)"
)

#: `LlmBackedUserSimulatorConfig` / `LlmAudioUserSimulatorConfig` fields
#: (2.12.0 = 2.13.0). Both set `extra="allow"`, so a misspelt key is kept and
#: never read.
SIMULATOR_KEYS = {
    "llm_backed": frozenset(
        {
            "type",
            "model",
            "model_configuration",
            "max_allowed_invocations",
            "custom_instructions",
            "include_function_calls",
        }
    ),
    "llm_audio": frozenset(
        {
            "type",
            "model",
            "model_configuration",
            "max_allowed_invocations",
            "custom_instructions",
            "include_function_calls",
            "audio_model",
            "audio_model_configuration",
            "include_text_with_audio",
        }
    ),
}
#: Model ids that run on the Live API: `gemini-3.8-live`,
#: `gemini-live-2.5-flash-native-audio`, `gemini-3.1-flash-live-preview`.
LIVE_MODEL_MARKERS = ("-live-", "-live", "native-audio")
_SRC_SIM_AUDIO = "adk-python: evaluation/simulation/_llm_audio_user_simulator.py"

BASE_CRITERION_FIELDS = frozenset({"threshold", "include_intermediate_responses_in_final"})
CRITERION_FIELDS: dict[str, frozenset[str]] = {
    "ToolTrajectoryCriterion": BASE_CRITERION_FIELDS | {"match_type", "ignore_args"},
    "ToolParameterMatchCriterion": BASE_CRITERION_FIELDS | {"match_type", "args_matcher"},
    "LlmAsAJudgeCriterion": BASE_CRITERION_FIELDS | {"judge_model_options"},
    "RubricsBasedCriterion": BASE_CRITERION_FIELDS | {"judge_model_options", "rubrics"},
    "HallucinationsCriterion": BASE_CRITERION_FIELDS
    | {"judge_model_options", "evaluate_intermediate_nl_responses"},
    "LlmBackedUserSimulatorCriterion": BASE_CRITERION_FIELDS
    | {"judge_model_options", "stop_signal"},
    # `BaseCriterion` itself has no judge options. Criteria are validated as
    # bare `BaseCriterion` first and only the evaluator re-validates the
    # subclass, which is why a stray `judge_model_options` here raises nothing
    # and does nothing.
    "BaseCriterion": BASE_CRITERION_FIELDS,
    # Metrics scored by the Vertex evaluation service take no judge options.
    "VertexCriterion": BASE_CRITERION_FIELDS,
    # The efficiency metrics validate into no criterion type at all: the
    # evaluator requires `threshold is None and criterion is None` and raises
    # otherwise, so every field here is a field too many.
    "(none)": frozenset(),
}

JUDGE_OPTION_FIELDS = frozenset(
    {"judge_model", "judge_model_config", "num_samples", "parallelism_limit"}
)

_SRC_CONFIG = "adk-python: evaluation/eval_config.py"
_SRC_METRICS = "adk-python: evaluation/eval_metrics.py"
_SRC_CRITERIA_DOC = "adk-docs: docs/evaluate/criteria.md"
_DOTTED = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)+$")


@dataclass
class LoadedConfig:
    path: str
    doc: dict[str, Any] | None
    raw: Any = None
    styles: set[str] = field(default_factory=set)
    error: str | None = None
    fmt: str = "eval_config"  # eval_config | foreign | invalid

    @property
    def ok(self) -> bool:
        return self.doc is not None and self.fmt == "eval_config"

    def metric_names(self) -> list[str]:
        if not self.doc:
            return []
        criteria = self.doc.get("criteria")
        return list(criteria) if isinstance(criteria, dict) else []

    def trajectory_match_type(self) -> str | None:
        """How `tool_trajectory_avg_score` compares trajectories, or None if
        the metric is not configured. A bare number means ADK's default, EXACT."""
        criteria = (self.doc or {}).get("criteria")
        if not isinstance(criteria, dict) or "tool_trajectory_avg_score" not in criteria:
            return None
        value = criteria["tool_trajectory_avg_score"]
        if isinstance(value, dict):
            return str(value.get("match_type") or "EXACT").upper()
        return "EXACT"

    def trajectory_args_mode(self) -> str:
        """How the built-in `tool_trajectory_avg_score` treats expected `args`,
        for EVS123 and EVS124: "custom" (`custom_metrics` replaces the metric
        with your own evaluator), "absent" (not in `criteria`), "ignore_args"
        (`ignore_args` is true) or "compared"."""
        doc = self.doc or {}
        criteria = doc.get("criteria")
        custom = doc.get("custom_metrics")
        if isinstance(custom, dict) and "tool_trajectory_avg_score" in custom:
            return "custom"
        if not isinstance(criteria, dict) or "tool_trajectory_avg_score" not in criteria:
            return "absent"
        value = criteria["tool_trajectory_avg_score"]
        if isinstance(value, dict) and value.get("ignore_args", value.get("ignoreArgs")) is True:
            return "ignore_args"
        return "compared"

    def has_reference_metrics(self) -> bool:
        """Is any *active* criterion comparing against the expected response text?

        A reference-based metric with a threshold of 0 always passes, which is
        the usual way to run a trajectory-first suite, so it does not make an
        empty `final_response` a problem.
        """
        criteria = (self.doc or {}).get("criteria")
        if not isinstance(criteria, dict):
            return False
        for name, value in criteria.items():
            spec = METRIC_CATALOG.get(name)
            if not spec or spec.reference_kind != "response":
                continue
            threshold = (
                value
                if isinstance(value, (int, float)) and not isinstance(value, bool)
                else (value.get("threshold") if isinstance(value, dict) else None)
            )
            if threshold is None or threshold > 0:
                return True
        return False

    def rubric_types(self) -> frozenset[str]:
        """The rubric `type`s the configured rubric-based criteria read, for EVS121."""
        return frozenset(
            spec.rubric_type
            for name in self.metric_names()
            if (spec := METRIC_CATALOG.get(name)) and spec.rubric_type
        )

    def _criteria(self) -> dict[str, Any] | None:
        criteria = (self.doc or {}).get("criteria")
        return criteria if isinstance(criteria, dict) else None

    def cost(self) -> str:
        """`cost_tier` of the configured metrics; a `semantic` matcher in
        `tool_parameter_match` makes it `judge`."""
        return cost_tier(self.metric_names(), self._criteria())

    def cost_tier(self) -> str:
        return self.cost()

    def cost_tier_reason(self) -> str:
        return cost_tier_reason(self.metric_names(), self._criteria())

    def uses_user_simulation(self) -> bool:
        return bool(self.doc and self.doc.get("user_simulator_config"))


def load_config(path: Path | str) -> LoadedConfig:
    target = Path(path)
    try:
        text = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        return LoadedConfig(str(target), None, error="file not found", fmt="invalid")
    except (OSError, UnicodeDecodeError) as exc:
        return LoadedConfig(str(target), None, error=str(exc), fmt="invalid")

    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        # A YAML config is a real thing in some project templates, but it is not
        # something `adk eval` can read.
        if target.suffix in (".yaml", ".yml"):
            return LoadedConfig(
                str(target),
                None,
                error="not JSON",
                fmt="foreign",
                raw=text,
            )
        return LoadedConfig(str(target), None, error=f"invalid JSON: {exc}", fmt="invalid")

    if not isinstance(raw, dict):
        return LoadedConfig(
            str(target), None, raw=raw, error="top level must be an object", fmt="invalid"
        )

    styles = key_style(raw)
    doc = normalize_keys(raw)
    fmt = "eval_config"
    if "criteria" not in doc and ("metrics_to_run" in doc or "metrics" in doc):
        fmt = "foreign"
    return LoadedConfig(str(target), doc, raw=raw, styles=styles, fmt=fmt)


def validate_config(
    loaded: LoadedConfig,
    *,
    report: GapReport | None = None,
    backend: BackendInfo | None = None,
    agent_dir: Path | str | None = None,
    known_tools: set[str] | None = None,
    adk_version: str | None = None,
    agent_models: list[str] | None = None,
    builtin_tools: list[str] | None = None,
    num_runs: int | None = None,
) -> GapReport:
    """Check a config against the metric catalog, the criterion schemas and the
    backend that has to serve it.

    `adk_version` is the version of the runner that will execute this config,
    when one was probed. It changes severities and wording only: the note about
    the always-on efficiency metrics, CFG072, CFG076 and CFG077 (warn through
    2.13.0, info from 2.14.0 or unprobed: the 2.17 target) and CFG078 (pass-k
    criteria: ignored through 2.13.0, an error on 2.14.0 and 2.14.1, checked
    against `k` from 2.15.0 or unprobed) and CFG079 (`tool_parameter_match`: an
    error on every release through 2.14.1, checked against
    `ToolParameterMatchCriterion` from 2.15.0 or unprobed) and CFG080
    (`final_response_match_v2`: info on a probed or given 2.15.1 or earlier,
    where capitalised or multi-word judge labels are discarded), CFG081 (the
    rubric final-response metric on a `before_agent_callback` reply: info on
    2.10.0-2.17.1 or unprobed, needs `agent_dir`) and SIM035 (an unnumbered
    Gemini alias as simulator or semantic-matcher model: info on a probed or
    given 2.15.0-2.17.0). `agent_dir` is also searched
    for a `register_arg_matcher` call (CFG079). `num_runs` is the run count the runner is
    told on the command line (`adk eval --num_runs`), which beats
    `multi_run_config.num_runs`.
    `agent_models` are the agent's model ids when known, for SIM033.
    `builtin_tools` are the agent's built-in tools (`google_search`,
    `VertexAiSearchTool`, code execution ...) when known, for CFG076.
    """
    report = report or GapReport(subject=loaded.path, skill="eval-criteria")
    path = loaded.path

    if loaded.fmt == "invalid":
        report.add(
            "CFG001",
            "error",
            "config",
            loaded.error or "unreadable config",
            path=path,
            source=_SRC_CONFIG,
        )
        return report

    if loaded.fmt == "foreign":
        # A warning, not an error: an `eval_config.yaml` beside an agent is
        # usually some other tool's file and is nobody's mistake. It only
        # matters if someone expects `adk eval` to read it, so say so and move
        # on rather than failing the run that found it.
        report.add(
            "CFG002",
            "warn",
            "config",
            "this is not an ADK eval config: `adk eval` reads the file with "
            "EvalConfig.model_validate_json, so it must be JSON with a `criteria` object",
            path=path,
            fix=(
                "if this was meant to configure evals, write an eval_config.json with a "
                "`criteria` map; otherwise leave it for whatever tool consumes it"
            ),
            source=_SRC_CONFIG,
        )
        return report

    doc = loaded.doc or {}

    if "camel" in loaded.styles and "snake" in loaded.styles:
        report.add(
            "CFG003",
            "warn",
            "config",
            "config mixes camelCase and snake_case keys; both parse, but pick one",
            path=path,
            fix="normalize to snake_case, as in the ADK docs",
            source="adk-python: evaluation/common.py",
        )

    unknown_top = sorted(set(doc) - CONFIG_KEYS - MAIN_ONLY_KEYS)
    if unknown_top:
        report.add(
            "CFG004",
            "warn",
            "config",
            f"unrecognized top-level key(s): {', '.join(unknown_top)}",
            path=path,
            fix="EvalConfig accepts extra keys and ignores them",
            source=_SRC_CONFIG,
        )

    if MULTI_RUN_KEY in doc:
        if runner_at_least(adk_version, "2.14", unprobed=True):
            report.add(
                "CFG072",
                "info",
                "config",
                "multi_run_config is read by `adk eval` from ADK 2.14.0 (`7f3517e43`): each "
                "case runs `num_runs` times and the cross-run rules decide the verdict; "
                "ADK through 2.13.0 ignores it entirely (each case runs once), and "
                "`AgentEvaluator` and `adk web` ignore it on 2.14.0 as well",
                path=path,
                locator=MULTI_RUN_KEY,
                fix=(
                    "run it with `adk eval` (run_evals.py) on 2.14.0 or later; `adk eval "
                    "--num_runs N` (run_evals.py --num-runs N) overrides num_runs"
                ),
                source=_SRC_MULTI_RUN,
            )
        else:
            report.add(
                "CFG072",
                "info",
                "config",
                "multi_run_config: ADK through 2.13.0 ignores it entirely (each case runs "
                f"once; runner {adk_version}); `adk eval` reads it from 2.14.0 (`7f3517e43`)",
                path=path,
                locator=MULTI_RUN_KEY,
                fix=(
                    "on this runner use run_evals.py --runs N and pass_at_k.py for repeated "
                    "runs; keep the key for the upgrade to 2.14.0"
                ),
                source=_SRC_MULTI_RUN,
            )
        _validate_multi_run(doc[MULTI_RUN_KEY], doc.get("criteria"), report, path)
        _check_pass_k_criteria(
            doc[MULTI_RUN_KEY], report, path, adk_version=adk_version, num_runs=num_runs
        )

    if PARALLELISM_KEY in doc:
        _check_parallelism(doc[PARALLELISM_KEY], report, path, adk_version=adk_version)

    if "live_model_config" in doc or "user_simulator_config" in doc:
        validate_live_and_audio(doc, report, path, agent_models=agent_models)
    _check_alias_thinking(doc, report, path, adk_version=adk_version)

    criteria = doc.get("criteria")
    if criteria is None:
        report.add(
            "CFG005",
            "error",
            "config",
            "no `criteria`: without it the eval falls back to "
            "tool_trajectory_avg_score 1.0 and response_match_score 0.8",
            path=path,
            fix="declare the metrics you mean to gate on",
            source=_SRC_CONFIG,
        )
        return report
    if not isinstance(criteria, dict):
        report.add(
            "CFG006",
            "error",
            "config",
            "`criteria` must be an object keyed by metric name",
            path=path,
            source=_SRC_CONFIG,
        )
        return report
    if not criteria:
        report.add(
            "CFG007",
            "error",
            "config",
            "`criteria` is empty",
            path=path,
            fix="add at least one metric",
            source=_SRC_CONFIG,
        )
        return report

    custom_metrics = doc.get("custom_metrics") or {}
    for name, value in criteria.items():
        _validate_criterion(
            name,
            value,
            report,
            path,
            custom_metrics=custom_metrics,
            backend=backend,
            known_tools=known_tools,
            adk_version=adk_version,
            agent_dir=agent_dir,
        )

    _note_efficiency_metrics(criteria, report, path, adk_version=adk_version)
    _check_trajectory_blind_rubrics(criteria, custom_metrics, report, path)
    _check_trajectory_judge_builtins(
        criteria, report, path, builtin_tools=builtin_tools, adk_version=adk_version
    )
    _check_judge_labels(criteria, report, path, adk_version=adk_version)
    _check_callback_replies(criteria, report, path, agent_dir=agent_dir, adk_version=adk_version)

    _validate_custom_metrics(custom_metrics, criteria, report, path, agent_dir=agent_dir)

    if loaded.uses_user_simulation():
        clashing = incompatible_with_user_sim(criteria)
        if clashing:
            report.add(
                "CFG030",
                "error",
                "config",
                "user simulation is configured together with reference-based metric(s): "
                f"{', '.join(clashing)}",
                path=path,
                fix=(
                    "a simulated conversation has no fixed reference; use rubric-based, "
                    "hallucinations_v1, safety_v1 or the multi_turn_* metrics instead"
                ),
                source=_SRC_CRITERIA_DOC,
            )
        _validate_user_simulator(doc["user_simulator_config"], report, path)

    return report


def _note_efficiency_metrics(
    criteria: dict[str, Any],
    report: GapReport,
    path: str,
    *,
    adk_version: str | None,
) -> None:
    """One note per config: 2.10 reports the four efficiency metrics anyway.

    Only worth saying when the run will actually be on 2.10. An older runner
    reports nothing extra, so the note would be noise; an unknown runner gets it,
    because ``ADK_TARGET`` is what the plugin installs.
    """
    if not criteria:
        return
    if adk_version is not None and not version_at_least(adk_version, "2.10"):
        return
    already = set(informational_metrics(criteria))
    report.add(
        "CFG071",
        "info",
        "config",
        "ADK 2.10 also reports four informational efficiency metrics alongside these "
        "criteria (lower is better, never a pass or a fail): " + ", ".join(INFORMATIONAL_METRICS),
        path=path,
        locator="criteria",
        fix="nothing to configure; read them with /adk:eval-analyze"
        + (" and take the named one out of `criteria`" if already else ""),
        source="adk-python: evaluation/eval_config.py (get_eval_metrics_from_config)",
    )


#: Metrics whose judge sees the tool calls, not only the final reply.
TRAJECTORY_AWARE_METRICS = frozenset(
    {
        "tool_trajectory_avg_score",
        "rubric_based_tool_use_quality_v1",
        "rubric_based_multi_turn_trajectory_quality_v1",
    }
)
#: Rubric metrics whose judge reads only the final response.
FINAL_RESPONSE_RUBRIC_METRICS = frozenset({"rubric_based_final_response_quality_v1"})
#: Rubric wording that asks about an action the agent took. "call" counts only
#: as a verb: "ends the call" and "every call to" are nouns.
_ACTION_VERB = re.compile(
    r"(?<!\bthe )(?<!\ba )(?<!\ban )(?<!\bthis )(?<!\beach )(?<!\bevery )(?<!\bany )"
    r"(?<!\bone )(?<!\bno )(?<!\btool )(?<!\bfirst )(?<!\bsecond )(?<!\blast )"
    r"\b(?:runs?|ran|calls?|called|invokes?|invoked|executes?|executed)\b",
    re.IGNORECASE,
)
#: Passive "be called" names something ("must not be called fabrication"); it
#: is an action only with a tool in view just before it.
_PASSIVE_CALLED = re.compile(r"\b(?:be|is|are|was|were|been|being)\s+called\b", re.IGNORECASE)
_TOOLISH = re.compile(r"`[^`]+`|\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b|\btools?\b", re.IGNORECASE)
_OTHER_ACTORS = frozenset(
    {"model", "user", "caller", "simulator", "judge", "employee", "claimant", "customer"}
)
_ACTION_PHRASES = (
    re.compile(r"\buse[sd]?\s+(?:the\s+)?(?:\S+\s+){0,4}?tool\b", re.IGNORECASE),
    re.compile(r"\bcheck(?:s|ed)?\b.{1,80}?\bbefore\b", re.IGNORECASE),
)
_SRC_TRAJECTORY_JUDGE = (
    "adk-python: evaluation/rubric_based_final_response_quality_v1.py "
    '("Judge Consistency with the Evidence": the property is '
    "checked against <final_answer>)"
)


def asks_about_actions(text: str) -> bool:
    """Does a rubric ask whether the agent ran, called or used something?"""
    if any(p.search(text) for p in _ACTION_PHRASES):
        return True
    for match in _ACTION_VERB.finditer(text):
        before = text[: match.start()].split()
        if before and before[-1].lower().strip(",.;:'\"") in _OTHER_ACTORS:
            continue  # "before the model ran": not the agent's action
        passive = _PASSIVE_CALLED.search(text, max(0, match.start() - 8), match.end())
        if (
            passive
            and passive.end() == match.end()
            and not _TOOLISH.search(text[max(0, match.start() - 50) : match.start()])
        ):
            continue
        return True
    return False


def _has_trajectory_metric(criteria: dict[str, Any], custom_metrics: Any) -> bool:
    names = set(criteria)
    if isinstance(custom_metrics, dict):
        names |= set(custom_metrics)
    return any(
        name in TRAJECTORY_AWARE_METRICS or "trajectory" in name.lower() or "tool" in name.lower()
        for name in names
    )


def _check_trajectory_blind_rubrics(
    criteria: dict[str, Any],
    custom_metrics: Any,
    report: GapReport,
    path: str,
) -> None:
    """CFG075: a rubric about actions under the final-response judge.

    `rubric_based_final_response_quality_v1` shows its judge the tool calls
    (`<response_steps>`) only as evidence for one question: is the final answer
    consistent with them. A property about what the agent did is then graded
    through the answer, so a run that did the work without saying so can fail
    and one that claims it can pass. `rubric_based_tool_use_quality_v1` asks the
    judge about the tool use itself. Info, not warn: the calls are in the prompt
    (2.9.2 and 2.13.0), so the verdict is often right, just not by design.
    """
    if _has_trajectory_metric(criteria, custom_metrics):
        return
    for name in sorted(FINAL_RESPONSE_RUBRIC_METRICS & set(criteria)):
        value = criteria[name]
        rubrics = value.get("rubrics") if isinstance(value, dict) else None
        if not isinstance(rubrics, list):
            continue
        for index, rubric in enumerate(rubrics):
            content = rubric.get("rubric_content") if isinstance(rubric, dict) else None
            text = content.get("text_property") if isinstance(content, dict) else None
            if not isinstance(text, str) or not asks_about_actions(text):
                continue
            rubric_id = rubric.get("rubric_id") or index
            report.add(
                "CFG075",
                "info",
                "config",
                f"rubric {rubric_id!r} under {name} asks about an action, and no metric in "
                "this config grades the trajectory: the final-response judge grades the "
                "final answer and reads the tool calls only as evidence for it; move this "
                "rubric under `rubric_based_tool_use_quality_v1` or add a trajectory metric",
                path=path,
                locator=f"criteria.{name}.rubrics[{index}]",
                fix=(
                    "keep reply rubrics about the reply; grade what the agent did where the "
                    "judge is asked about tool use (rubric_based_tool_use_quality_v1) or "
                    "against an expected trajectory (tool_trajectory_avg_score)"
                ),
                source=_SRC_TRAJECTORY_JUDGE,
            )


MULTI_TURN_TRAJECTORY_METRIC = "rubric_based_multi_turn_trajectory_quality_v1"
#: The last release whose multi-turn trajectory judge crashes on a built-in tool.
TRAJECTORY_BUILTIN_CRASH_THROUGH = "2.13"
_SRC_TRAJECTORY_BUILTIN = (
    "adk-python v2.13.0: evaluation/rubric_based_multi_turn_trajectory_evaluator.py "
    "(`for func in tool.function_declarations`); fixed in v2.14.0 by 047815043"
)


def _check_trajectory_judge_builtins(
    criteria: dict[str, Any],
    report: GapReport,
    path: str,
    *,
    builtin_tools: list[str] | None,
    adk_version: str | None,
) -> None:
    """CFG076: the multi-turn trajectory judge and a built-in tool, through 2.13.0.

    A built-in tool (`google_search`, code execution, Vertex AI Search ...) is a
    `types.Tool` with no `function_declarations`. On 2.13.0 the judge iterates
    that None while it builds its prompt and raises before scoring. 2.14.0
    (`047815043`) lists such tools as `- <name> (built-in)`. Warn on a runner
    through 2.13.0; info from 2.14.0, on an unparsable version, or unprobed (the
    2.17 target).
    """
    if MULTI_TURN_TRAJECTORY_METRIC not in criteria or not builtin_tools:
        return
    names = ", ".join(sorted(set(builtin_tools)))
    if runner_at_least(adk_version, "2.14", unprobed=True):
        runner = (
            f"runner {adk_version}"
            if adk_version is not None
            else "runner not probed, so written for the 2.17 target"
        )
        report.add(
            "CFG076",
            "info",
            "config",
            f"{MULTI_TURN_TRAJECTORY_METRIC} with built-in tool(s) {names}: through ADK "
            "2.13.0 this judge raises TypeError: 'NoneType' object is not iterable while it "
            "builds its prompt; 2.14.0 (`047815043`) lists built-in tools as `(built-in)`; "
            f"{runner}",
            path=path,
            locator=f"criteria.{MULTI_TURN_TRAJECTORY_METRIC}",
            fix=(
                "nothing to change on 2.14.0 or later; if the suite must also run on 2.13.0 "
                "or earlier, use rubric_based_tool_use_quality_v1 for this agent there"
            ),
            source=_SRC_TRAJECTORY_BUILTIN,
        )
        return
    report.add(
        "CFG076",
        "warn",
        "config",
        f"{MULTI_TURN_TRAJECTORY_METRIC} with built-in tool(s) {names}: on ADK 2.13.0 and "
        "earlier the judge raises TypeError: 'NoneType' object is not iterable while it "
        f"builds its prompt, before any score (runner {adk_version}); fixed in 2.14.0 "
        "(`047815043`)",
        path=path,
        locator=f"criteria.{MULTI_TURN_TRAJECTORY_METRIC}",
        fix=(
            "upgrade the runner to 2.14.0, or grade the trajectory with "
            "rubric_based_tool_use_quality_v1 or tool_trajectory_avg_score, or evaluate a "
            "variant of the agent without the built-in tool"
        ),
        source=_SRC_TRAJECTORY_BUILTIN,
    )


#: 2.16.0 (`f9c5331fb`) reads capitalised and multi-word judge labels in
#: `final_response_match_v2`; through 2.15.1 they parse as not found.
JUDGE_LABELS_COMMIT = "f9c5331fb"
JUDGE_LABELS_SINCE = "2.16.0"
_SRC_JUDGE_LABELS = (
    "adk-python f9c5331fb (2.16.0): evaluation/final_response_match_v2.py (_parse_critique)"
)


def _check_judge_labels(
    criteria: dict[str, Any], report: GapReport, path: str, *, adk_version: str | None
) -> None:
    """CFG080: `final_response_match_v2` on a probed or given runner through 2.15.1.

    Through 2.15.1 `_parse_critique` stops the label at whitespace and compares it
    case-sensitively, so "Valid", "Invalid", "True" or "partially valid" read as
    NOT_FOUND: the sample is dropped from the majority vote, an invocation with
    no readable sample is NOT_EVALUATED, and so is a metric with none. Info only;
    silent from 2.16.0, on an unparsable runner (`main`) and unprobed (the 2.17
    target).
    """
    if "final_response_match_v2" not in criteria or adk_version is None:
        return
    version = str(adk_version).strip()
    if not version_is_parsable(version) or version_at_least(version, JUDGE_LABELS_SINCE):
        return
    report.add(
        "CFG080",
        "info",
        "config",
        f"final_response_match_v2 on ADK {version}: a judge sample whose label is "
        'capitalised ("Valid", "Invalid", "True") or several words ("partially valid") '
        "is read as not found and discarded: the majority vote counts only the other "
        'samples (one "valid" among four "Invalid" passes), an invocation with no '
        "readable sample is NOT_EVALUATED and left out of the score, and a metric with "
        f"none is NOT_EVALUATED; 2.16.0 (`{JUDGE_LABELS_COMMIT}`) reads these labels",
        path=path,
        locator="criteria.final_response_match_v2",
        fix=(
            "upgrade the runner to 2.16.0; until then read per-invocation NOT_EVALUATED "
            "entries in the result file before trusting the score, and keep "
            "judge_model_options.num_samples odd"
        ),
        source=_SRC_JUDGE_LABELS,
    )


def _parallelism_value(value: Any) -> tuple[int | None, str | None]:
    """What 2.14.0's `Field(ge=1)` makes of `value` in a JSON config (lax mode):
    the integer it reads, or the pydantic message it fails with."""
    if isinstance(value, bool):
        number = int(value)
    elif isinstance(value, int):
        number = value
    elif isinstance(value, float):
        if not value.is_integer():
            return None, "Input should be a valid integer, got a number with a fractional part"
        number = int(value)
    elif isinstance(value, str):
        if not re.match(r"^\s*[+-]?\d+\s*$", value):
            return None, "Input should be a valid integer, unable to parse string as an integer"
        number = int(value.strip())
    else:
        return None, "Input should be a valid integer"
    if number < 1:
        return number, "Input should be greater than or equal to 1"
    return number, None


def _check_parallelism(
    value: Any, report: GapReport, path: str, *, adk_version: str | None
) -> None:
    """CFG077: the top-level `parallelism` key, read from 2.14.0.

    A value 2.14.0 rejects is an error on every version: 2.13.0 and earlier
    ignore it, so the mistake surfaces only on the upgrade. A valid value is a
    warning on a runner through 2.13.0, because the cases still run 4 at a
    time, and an info from 2.14.0, on an unparsable version or unprobed (the
    2.17 target).
    """
    if value is None:
        return
    _, problem = _parallelism_value(value)
    if problem:
        report.add(
            "CFG077",
            "error",
            "config",
            f"`parallelism` is {json.dumps(value)}: ADK 2.14.0 (`e9e8f6156`) rejects the "
            f"whole config with a ValidationError ({problem}); 2.13.0 and earlier drop the "
            "key silently, so there the mistake only shows after an upgrade",
            path=path,
            locator=PARALLELISM_KEY,
            fix=(
                "set a whole number of at least 1 (cases run at once; the default is 4), "
                "or remove the key"
            ),
            source=_SRC_PARALLELISM,
        )
        return
    if runner_at_least(adk_version, "2.14", unprobed=True):
        runner = (
            f"runner {adk_version}"
            if adk_version is not None
            else "runner not probed, so written for the 2.17 target"
        )
        report.add(
            "CFG077",
            "info",
            "config",
            "`parallelism` caps how many eval cases run at once from ADK 2.14.0 "
            "(`e9e8f6156`; `adk eval --parallelism N` or the `parallelism=` argument beats "
            "the key, the key beats the default of 4); ADK through 2.13.0 ignores the key; "
            f"{runner}",
            path=path,
            locator=PARALLELISM_KEY,
            fix=(
                "nothing to change on 2.14.0 or later; on 2.13.0 and earlier the key is "
                "ignored and cases run 4 at a time"
            ),
            source=_SRC_PARALLELISM,
        )
        return
    report.add(
        "CFG077",
        "warn",
        "config",
        f"`parallelism` is ignored by ADK through 2.13.0 (runner {adk_version}): the key is "
        "dropped silently, so cases still run 4 at a time; 2.14.0 (`e9e8f6156`) reads it",
        path=path,
        locator=PARALLELISM_KEY,
        fix=(
            "upgrade to 2.14.0, or through 2.13.0 cap concurrency programmatically "
            "(`InferenceConfig.parallelism` / `EvaluateConfig.parallelism` on "
            "`LocalEvalService`) or split the evalset"
        ),
        source=_SRC_PARALLELISM,
    )


def _parsable(version: str) -> bool:
    return version_is_parsable(version)


def _validate_criterion(
    name: str,
    value: Any,
    report: GapReport,
    path: str,
    *,
    custom_metrics: dict[str, Any],
    backend: BackendInfo | None,
    known_tools: set[str] | None,
    adk_version: str | None = None,
    agent_dir: Path | str | None = None,
) -> None:
    locator = f"criteria.{name}"
    spec = METRIC_CATALOG.get(name)
    is_custom = name in custom_metrics

    if spec is None and not is_custom:
        hint = suggest(name)
        report.add(
            "CFG010",
            "error",
            "config",
            f"unknown metric {name!r}" + (f"; did you mean {hint!r}?" if hint else ""),
            path=path,
            locator=locator,
            fix="use a catalog metric, or register it under `custom_metrics`",
            source=_SRC_METRICS,
        )
        return

    if spec is not None and spec.informational:
        # Measured on both wheels: the config layer accepts the name and the run
        # then raises. There is no way to name it harmlessly - `null` is refused
        # by pydantic, and any threshold is refused by the evaluator.
        report.add(
            "CFG070",
            "error",
            "config",
            f"{name} is an informational efficiency metric and cannot be configured: on "
            'ADK 2.10 the run raises ValueError ("does not support a threshold: it '
            'reports a value and never passes or fails") and on 2.9 the metric is not '
            "registered at all (NotFoundError)",
            path=path,
            locator=locator,
            fix=(
                "remove it from `criteria` entirely; ADK 2.10 reports all four efficiency "
                "metrics automatically on every eval, and /adk:eval-analyze shows them in "
                "their own table"
            ),
            source="adk-python: evaluation/_efficiency_evaluators.py",
        )
        return

    if isinstance(value, (int, float)) and not isinstance(value, bool):
        threshold: float | None = float(value)
        criterion: dict[str, Any] = {}
    elif isinstance(value, dict):
        criterion = value
        raw_threshold = value.get("threshold")
        if raw_threshold is None:
            report.add(
                "CFG011",
                "error",
                "config",
                "criterion object is missing `threshold`",
                path=path,
                locator=locator,
                fix="thresholds are required on a criterion object",
                source=_SRC_METRICS,
            )
            threshold = None
        elif not isinstance(raw_threshold, (int, float)) or isinstance(raw_threshold, bool):
            report.add(
                "CFG012",
                "error",
                "config",
                "`threshold` must be a number",
                path=path,
                locator=locator,
                source=_SRC_METRICS,
            )
            threshold = None
        else:
            threshold = float(raw_threshold)
    else:
        report.add(
            "CFG013",
            "error",
            "config",
            "criterion must be a threshold number or an object",
            path=path,
            locator=locator,
            source=_SRC_CONFIG,
        )
        return

    if spec is not None and threshold is not None:
        low, high = spec.value_range
        if not low <= threshold <= high:
            report.add(
                "CFG014",
                "error",
                "config",
                f"threshold {threshold:g} is outside this metric's range {low:g}-{high:g}",
                path=path,
                locator=locator,
                fix=f"pick a value in {low:g}-{high:g} (a threshold below the minimum can never fail)",
                source="adk-python: evaluation/metric_info_providers.py",
            )
        elif threshold == low and low == 0.0:
            report.add(
                "CFG015",
                "info",
                "config",
                "threshold 0 disables this metric as a gate; it will always pass",
                path=path,
                locator=locator,
                fix=(
                    "intentional for trajectory-first suites; remove the metric if you "
                    "did not mean to score it"
                ),
            )

    if spec is not None and criterion:
        key = "VertexCriterion" if spec.needs_vertex else spec.criterion_class
        allowed = CRITERION_FIELDS.get(key, BASE_CRITERION_FIELDS)
        unknown = sorted(set(criterion) - allowed)
        if unknown:
            report.add(
                "CFG016",
                "warn",
                "config",
                f"field(s) this criterion ignores: {', '.join(unknown)}",
                path=path,
                locator=locator,
                fix=(
                    f"{spec.criterion_class} accepts {', '.join(sorted(allowed))}; extra keys "
                    "are accepted and silently dropped, so a typo changes nothing"
                ),
                source=_SRC_METRICS,
            )

    if name == "tool_trajectory_avg_score":
        match_type = criterion.get("match_type")
        if match_type is not None:
            normalized = str(match_type).upper().replace("-", "_").replace(" ", "_")
            if normalized not in MATCH_TYPES:
                report.add(
                    "CFG017",
                    "error",
                    "config",
                    f"`match_type` {match_type!r} is not one of {', '.join(MATCH_TYPES)}",
                    path=path,
                    locator=locator,
                    source=_SRC_METRICS,
                )
        if criterion.get("ignore_args"):
            report.add(
                "CFG018",
                "warn",
                "config",
                "`ignore_args` is on, so argument mistakes cannot fail this metric",
                path=path,
                locator=locator,
                fix=(
                    "a right tool called with the wrong id still passes; keep args checked in "
                    "the suite that gates releases"
                ),
                source=_SRC_METRICS,
            )

    if name == TOOL_PARAMETER_MATCH and not is_custom:
        _check_tool_parameter_match(
            criterion, report, path, locator, adk_version=adk_version, agent_dir=agent_dir
        )

    if spec is not None and spec.requires_rubrics:
        rubrics = criterion.get("rubrics")
        if not rubrics:
            report.add(
                "CFG020",
                "warn",
                "config",
                "no rubrics on the criterion: the effective rubric list must be non-empty, "
                "so every eval case has to supply type-matching rubrics or evaluation raises",
                path=path,
                locator=locator,
                fix=f"add rubrics here, or per case with type {spec.rubric_type!r}",
                source=_SRC_CRITERIA_DOC,
            )
        else:
            _validate_rubric_list(
                rubrics, report, path, locator, known_tools=known_tools, adk_version=adk_version
            )

    if spec is not None and spec.needs_judge and not spec.needs_vertex:
        # Vertex-served metrics are scored by the evaluation service, which
        # chooses its own model, so judge options do not apply to them.
        _validate_judge_options(criterion.get("judge_model_options"), report, path, locator)

    if spec is not None and spec.needs_vertex and backend is not None and not backend.vertex_ready:
        report.add(
            "CFG021",
            "error",
            "config",
            f"{name} calls the Vertex AI Gen AI Evaluation Service, which needs either "
            "GOOGLE_API_KEY, or GOOGLE_CLOUD_PROJECT + GOOGLE_CLOUD_LOCATION with ADC",
            path=path,
            locator=locator,
            fix=(
                "set one of the two in the agent's .env, or drop this metric. The facade "
                "takes GOOGLE_API_KEY first and only then falls back to project + location, "
                "so an API key alone is enough to run it"
            ),
            source="adk-python: evaluation/vertex_ai_eval_facade.py",
        )
    elif spec is not None and spec.needs_judge and backend is not None and not backend.judge_ready:
        report.add(
            "CFG022",
            "error",
            "config",
            f"{name} needs a judge model, but no backend is configured: it needs either "
            "GOOGLE_API_KEY, or GOOGLE_CLOUD_PROJECT + GOOGLE_CLOUD_LOCATION with ADC",
            path=path,
            locator=locator,
            fix="configure the agent's .env before running this suite",
            source=_SRC_CRITERIA_DOC,
        )

    if name == "hallucinations_v1" and not criterion.get("evaluate_intermediate_nl_responses"):
        report.add(
            "CFG023",
            "warn",
            "config",
            "only the final response is checked for groundedness",
            path=path,
            locator=locator,
            fix=(
                "set `evaluate_intermediate_nl_responses` to true to audit every "
                "natural-language message the agent emits, not just the last one"
            ),
            source=_SRC_CRITERIA_DOC,
        )


def _validate_judge_options(options: Any, report: GapReport, path: str, locator: str) -> None:
    where = f"{locator}.judge_model_options"
    if options is None:
        report.add(
            "CFG024",
            "warn",
            "config",
            f"no `judge_model_options`: the judge defaults to "
            f"{JUDGE_DEFAULTS['judge_model']} with num_samples={JUDGE_DEFAULTS['num_samples']}",
            path=path,
            locator=locator,
            fix=(
                "name the judge model explicitly; the library default is a model this "
                "plugin's policy treats as deprecated, and 5 samples per invocation is "
                "five times the cost of 1"
            ),
            source=_SRC_METRICS,
        )
        return
    if not isinstance(options, dict):
        report.add(
            "CFG025",
            "error",
            "config",
            "`judge_model_options` must be an object",
            path=path,
            locator=where,
            source=_SRC_METRICS,
        )
        return

    unknown = sorted(set(options) - JUDGE_OPTION_FIELDS)
    if unknown:
        report.add(
            "CFG026",
            "warn",
            "config",
            f"unrecognized judge option(s): {', '.join(unknown)}",
            path=path,
            locator=where,
            source=_SRC_METRICS,
        )

    judge_model = options.get("judge_model")
    if not judge_model:
        report.add(
            "CFG027",
            "warn",
            "config",
            f"`judge_model` unset, so it defaults to {JUDGE_DEFAULTS['judge_model']}",
            path=path,
            locator=where,
            fix="set it explicitly",
            source=_SRC_METRICS,
        )
    else:
        grade = classify_model_id(str(judge_model))
        if grade == "deprecated":
            report.add(
                "CFG028",
                "warn",
                "config",
                f"judge model {judge_model!r} is deprecated",
                path=path,
                locator=where,
                fix=(
                    "use an alias id such as gemini-flash-latest; the id still "
                    "resolves today, so this is a clock running down rather than "
                    "a break"
                ),
                source="adk-recipes/AGENTS.md",
            )
        elif grade == "preview":
            report.add(
                "CFG029",
                "warn",
                "config",
                f"judge model {judge_model!r} is a preview id and will be withdrawn",
                path=path,
                locator=where,
                fix="prefer an alias id such as gemini-flash-latest",
            )

    samples = options.get("num_samples")
    if samples is not None:
        if not isinstance(samples, int) or isinstance(samples, bool) or samples < 1:
            report.add(
                "CFG031",
                "error",
                "config",
                "`num_samples` must be an integer >= 1",
                path=path,
                locator=where,
                source=_SRC_METRICS,
            )
        elif samples == 1:
            report.add(
                "CFG032",
                "info",
                "config",
                "num_samples=1: one judge call per invocation, so a single unlucky "
                "sample decides the verdict",
                path=path,
                locator=where,
                fix="3 gives a majority vote for three times the cost",
            )
        elif samples > 5:
            report.add(
                "CFG033",
                "warn",
                "config",
                f"num_samples={samples} multiplies judge cost by {samples}",
                path=path,
                locator=where,
                fix="3 is usually enough for a stable vote",
            )


def _validate_rubric_list(
    rubrics: Any,
    report: GapReport,
    path: str,
    locator: str,
    *,
    known_tools: set[str] | None,
    adk_version: str | None = None,
) -> None:
    if not isinstance(rubrics, list):
        report.add(
            "CFG040",
            "error",
            "config",
            "`rubrics` must be an array",
            path=path,
            locator=locator,
            source=_SRC_CRITERIA_DOC,
        )
        return
    seen: set[str] = set()
    for index, rubric in enumerate(rubrics):
        where = f"{locator}.rubrics[{index}]"
        if not isinstance(rubric, dict):
            report.add(
                "CFG041",
                "error",
                "config",
                "rubric must be an object",
                path=path,
                locator=where,
                source=_SRC_CRITERIA_DOC,
            )
            continue
        rubric_id = rubric.get("rubric_id")
        if not rubric_id:
            report.add(
                "CFG042",
                "error",
                "config",
                "rubric is missing `rubric_id`",
                path=path,
                locator=where,
                source=_SRC_CRITERIA_DOC,
            )
        elif rubric_id in seen:
            report.add(
                "CFG043",
                "error",
                "config",
                f"duplicate `rubric_id` {rubric_id!r}",
                path=path,
                locator=where,
                fix="per-rubric scores are reported by id; duplicates are ambiguous",
                source=_SRC_CRITERIA_DOC,
            )
        else:
            seen.add(str(rubric_id))

        content = rubric.get("rubric_content")
        if not isinstance(content, dict):
            report.add(
                "CFG044",
                "error",
                "config",
                "rubric needs a `rubric_content` object",
                path=path,
                locator=where,
                source=_SRC_CRITERIA_DOC,
            )
            continue
        if not content.get("text_property"):
            from .evalset import missing_text_property_finding  # local import: avoids a cycle

            severity, message, fix = missing_text_property_finding(
                "CFG044", "config", adk_version=adk_version
            )
            report.add(
                "CFG044",
                severity,
                "config",
                message,
                path=path,
                locator=where,
                fix=fix,
                source=_SRC_CRITERIA_DOC,
            )
            continue

        from .rubrics import lint_rubric_text  # local import: avoids a cycle

        for finding in lint_rubric_text(
            str(content["text_property"]),
            rubric_id=str(rubric_id or index),
            known_tools=known_tools,
            path=path,
            locator=where,
        ):
            report.findings.append(finding)


def _validate_custom_metrics(
    custom_metrics: Any,
    criteria: dict[str, Any],
    report: GapReport,
    path: str,
    *,
    agent_dir: Path | str | None,
) -> None:
    if not custom_metrics:
        return
    if not isinstance(custom_metrics, dict):
        report.add(
            "CFG050",
            "error",
            "config",
            "`custom_metrics` must be an object keyed by metric name",
            path=path,
            source=_SRC_CONFIG,
        )
        return

    for name, config in custom_metrics.items():
        locator = f"custom_metrics.{name}"
        if name not in criteria:
            report.add(
                "CFG051",
                "warn",
                "config",
                f"custom metric {name!r} is defined but not listed in `criteria`, so it never runs",
                path=path,
                locator=locator,
                fix=f'add "{name}": <threshold> to criteria',
                source=_SRC_CONFIG,
            )
        if not isinstance(config, dict):
            report.add(
                "CFG052",
                "error",
                "config",
                "custom metric config must be an object",
                path=path,
                locator=locator,
                source=_SRC_CONFIG,
            )
            continue
        unknown = sorted(set(config) - CUSTOM_METRIC_KEYS)
        if unknown:
            hint = (
                (
                    "; the metric's value range goes under `metric_info.metric_value_info."
                    "interval` (min_value / max_value)"
                )
                if "metric" in unknown
                else ""
            )
            report.add(
                "CFG057",
                "warn",
                "config",
                f"unrecognized key(s) on custom metric {name!r}: {', '.join(unknown)}; "
                "CustomMetricConfig ignores them" + hint,
                path=path,
                locator=locator,
                fix="the keys are `code_config`, `metric_info` and `description`",
                source="adk-python: evaluation/eval_config.py (CustomMetricConfig)",
            )
        info = config.get("metric_info")
        if info is not None:
            problem = _metric_info_problem(info)
            if problem:
                report.add(
                    "CFG058",
                    "error",
                    "config",
                    f"`metric_info` on custom metric {name!r} {problem}, so EvalConfig "
                    "fails to load",
                    path=path,
                    locator=f"{locator}.metric_info",
                    fix=(
                        '{"metric_name": "<name>", "metric_value_info": {"interval": '
                        '{"min_value": 0.0, "max_value": 1.0}}}; ADK overwrites '
                        "`metric_name` with the key, but the field is still required"
                    ),
                    source="adk-python: evaluation/eval_metrics.py (MetricInfo)",
                )
        code_config = config.get("code_config")
        if not isinstance(code_config, dict) or not code_config.get("name"):
            report.add(
                "CFG053",
                "error",
                "config",
                "custom metric needs `code_config.name`: the dotted import path of the "
                "evaluation function",
                path=path,
                locator=locator,
                source=_SRC_CONFIG,
            )
            continue
        dotted = str(code_config["name"])
        if not _DOTTED.match(dotted):
            report.add(
                "CFG054",
                "error",
                "config",
                f"`code_config.name` {dotted!r} is not a dotted import path (module.function)",
                path=path,
                locator=locator,
                source=_SRC_CONFIG,
            )
        elif agent_dir and not _dotted_path_exists(dotted, agent_dir):
            report.add(
                "CFG055",
                "warn",
                "config",
                f"could not find {dotted!r} under the agent project",
                path=path,
                locator=locator,
                fix=(
                    "the path must be importable from the working directory where the eval "
                    "runs; check the module name and that the package is on sys.path"
                ),
                source=_SRC_CONFIG,
            )
        report.add(
            "CFG056",
            "info",
            "config",
            f"custom metric {name!r} must read its threshold from "
            "`eval_metric.criterion.threshold`",
            path=path,
            locator=locator,
            fix="ADK blanks `eval_metric.threshold` before calling a custom function",
            source="adk-python: evaluation/custom_metric_evaluator.py",
        )


#: `CustomMetricConfig` fields (2.9.2 and 2.11.0 alike; extra keys are ignored,
#: not rejected, so a misspelt one silently does nothing).
CUSTOM_METRIC_KEYS = frozenset({"code_config", "metric_info", "description"})


def _metric_info_problem(info: Any) -> str | None:
    """What `MetricInfo.model_validate` would reject, or None.

    Required: `metric_name` and `metric_value_info`; an `interval` inside the
    latter needs numeric `min_value` and `max_value`.
    """
    if not isinstance(info, dict):
        return "must be an object"
    if not info.get("metric_name"):
        return "has no `metric_name`"
    value_info = info.get("metric_value_info")
    if not isinstance(value_info, dict):
        return "has no `metric_value_info`"
    interval = value_info.get("interval")
    if interval is None:
        return None
    if not isinstance(interval, dict):
        return "has a `metric_value_info.interval` that is not an object"
    missing = [
        key
        for key in ("min_value", "max_value")
        if not isinstance(interval.get(key), (int, float)) or isinstance(interval.get(key), bool)
    ]
    if missing:
        return f"has an interval without a numeric {' and '.join(missing)}"
    if interval["min_value"] > interval["max_value"]:
        return "has an interval whose min_value is above its max_value"
    return None


def _dotted_path_exists(dotted: str, agent_dir: Path | str) -> bool:
    """Best-effort check that a custom metric's module is present on disk."""
    module_path = dotted.rsplit(".", 1)[0]
    parts = module_path.split(".")
    roots = {Path(agent_dir).resolve(), Path(agent_dir).resolve().parent}
    for root in roots:
        candidate = root.joinpath(*parts)
        if candidate.with_suffix(".py").is_file() or (candidate / "__init__.py").is_file():
            return True
    return False


def _validate_user_simulator(config: Any, report: GapReport, path: str) -> None:
    locator = "user_simulator_config"
    if not isinstance(config, dict):
        report.add(
            "CFG060",
            "error",
            "config",
            "`user_simulator_config` must be an object",
            path=path,
            locator=locator,
            source="adk-python: evaluation/simulation/llm_backed_user_simulator.py",
        )
        return
    sim_type = config.get("type")
    if sim_type is None:
        report.add(
            "CFG061",
            "info",
            "config",
            '`type` unset; ADK back-fills "llm_backed"',
            path=path,
            locator=locator,
            source=_SRC_CONFIG,
        )
    elif sim_type not in ("llm_backed", "llm_audio"):
        report.add(
            "CFG062",
            "error",
            "config",
            f'`type` {sim_type!r} must be "llm_backed" or "llm_audio"',
            path=path,
            locator=locator,
            source=_SRC_CONFIG,
        )

    model = config.get("model")
    if not model:
        report.add(
            "CFG063",
            "warn",
            "config",
            f"no simulator `model`; it defaults to {JUDGE_DEFAULTS['judge_model']}",
            path=path,
            locator=locator,
            fix="name the model explicitly",
        )
    elif classify_model_id(str(model)) == "deprecated":
        report.add(
            "CFG064",
            "warn",
            "config",
            f"simulator model {model!r} is deprecated",
            path=path,
            locator=locator,
            fix="use an alias id such as gemini-flash-latest",
            source="adk-recipes/AGENTS.md",
        )

    instructions = config.get("custom_instructions")
    if isinstance(instructions, str) and instructions:
        for token in ("stop_signal", "conversation_plan", "conversation_history"):
            if f"{{{{ {token} }}}}" not in instructions and f"{{{{{token}}}}}" not in instructions:
                report.add(
                    "CFG065",
                    "error",
                    "config",
                    f"`custom_instructions` drops the required {{{{ {token} }}}} placeholder",
                    path=path,
                    locator=locator,
                    fix=(
                        "a custom simulator prompt must keep stop_signal, conversation_plan "
                        "and conversation_history"
                    ),
                    source="adk-docs: docs/evaluate/user-sim.md",
                )

    if config.get("max_allowed_invocations") in (None, -1):
        report.add(
            "CFG066",
            "warn",
            "config",
            "no `max_allowed_invocations` cap: a simulated conversation can run long "
            "and every turn costs model calls",
            path=path,
            locator=locator,
            fix="set a small cap while iterating",
        )


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _validate_multi_run(config: Any, criteria: Any, report: GapReport, path: str) -> None:
    """CFG073: what `MultiRunConfig` (ADK 2.14.0) would reject. `pass_at_k` /
    `pass_hat_k` entries in `cross_run_criteria` are left to CFG078."""

    def bad(message: str, locator: str) -> None:
        report.add(
            "CFG073",
            "error",
            "config",
            message,
            path=path,
            locator=locator,
            fix=(
                "see MultiRunConfig: num_runs >= 1, max_crashed_runs >= 0, score "
                "methods (mean_over_invocations, mean_of_runs, min_over_runs) as plain "
                'names, pass-count methods as {"method": "pass_rate", "threshold": '
                "0..1}, cross_run_scoring_by_metric keys from `criteria`"
            ),
            source=_SRC_MULTI_RUN,
        )

    where = MULTI_RUN_KEY
    if not isinstance(config, dict):
        bad("`multi_run_config` must be an object", where)
        return
    unknown = sorted(set(config) - MULTI_RUN_FIELDS)
    if unknown:
        bad(
            f"unrecognized multi_run_config key(s): {', '.join(unknown)} (MultiRunConfig "
            "forbids extra keys)",
            where,
        )

    num_runs = config.get("num_runs")
    if num_runs is not None and (
        not isinstance(num_runs, int) or isinstance(num_runs, bool) or num_runs < 1
    ):
        bad(f"`num_runs` {num_runs!r} must be an integer >= 1", f"{where}.num_runs")
    crashed = config.get("max_crashed_runs")
    if crashed is not None and (
        not isinstance(crashed, int) or isinstance(crashed, bool) or crashed < 0
    ):
        bad(f"`max_crashed_runs` {crashed!r} must be an integer >= 0", f"{where}.max_crashed_runs")

    methods = dict(MULTI_RUN_METHODS)
    custom = config.get("custom_methods")
    if custom is not None:
        if not isinstance(custom, dict):
            bad(
                "`custom_methods` must be an object keyed by method name", f"{where}.custom_methods"
            )
        else:
            for name, entry in custom.items():
                at = f"{where}.custom_methods.{name}"
                if name in MULTI_RUN_METHODS:
                    bad(f"custom method {name!r} reuses the name of a built-in method", at)
                    continue
                code = entry.get("code_config") if isinstance(entry, dict) else None
                if not isinstance(code, dict) or not code.get("name"):
                    bad(
                        f"custom method {name!r} needs `code_config.name`, the dotted path "
                        "of its function",
                        at,
                    )
                uses_scores = entry.get("uses_scores") if isinstance(entry, dict) else None
                if not isinstance(uses_scores, bool):
                    bad(
                        f"custom method {name!r} needs a boolean `uses_scores` (true: "
                        "combines scores; false: counts passing runs)",
                        at,
                    )
                else:
                    methods[str(name)] = uses_scores

    def rule(value: Any, at: str, *, object_only: bool = False) -> None:
        if isinstance(value, str) and not object_only:
            if value not in methods:
                bad(
                    f"unknown cross-run method {value!r}; built-in: "
                    f"{', '.join(sorted(MULTI_RUN_METHODS))}",
                    at,
                )
            elif not methods[value]:
                bad(
                    f"{value!r} counts passing runs, so it needs a threshold of its own: "
                    f'write {{"method": "{value}", "threshold": ...}}',
                    at,
                )
            return
        if not isinstance(value, dict):
            bad(
                "a cross-run rule must be a method name or an object "
                '{"method": ..., "threshold": 0..1}'
                if not object_only
                else 'a cross-run criterion must be an object {"method": ..., "threshold": 0..1}',
                at,
            )
            return
        method = value.get("method")
        threshold = value.get("threshold")
        extra = sorted(set(value) - {"method", "threshold"})
        if extra:
            bad(f"unrecognized key(s) in a cross-run rule: {', '.join(extra)}", at)
        if not isinstance(method, str) or method not in methods:
            bad(
                f"unknown cross-run method {method!r}; built-in: "
                f"{', '.join(sorted(MULTI_RUN_METHODS))}",
                at,
            )
        elif methods[method]:
            bad(
                f"{method!r} combines scores, so it is judged against the metric's threshold "
                "in `criteria` and takes no threshold here: write it as a plain name",
                at,
            )
        if not _is_number(threshold) or not 0.0 <= float(threshold) <= 1.0:
            bad(f"a cross-run rule needs a `threshold` between 0 and 1, got {threshold!r}", at)

    if "cross_run_scoring" in config:
        rule(config["cross_run_scoring"], f"{where}.cross_run_scoring")
    by_metric = config.get("cross_run_scoring_by_metric")
    if by_metric is not None:
        if not isinstance(by_metric, dict):
            bad(
                "`cross_run_scoring_by_metric` must be an object keyed by metric name",
                f"{where}.cross_run_scoring_by_metric",
            )
        else:
            names = set(criteria) if isinstance(criteria, dict) else set()
            for metric, value in by_metric.items():
                at = f"{where}.cross_run_scoring_by_metric.{metric}"
                if metric not in names:
                    bad(
                        f"cross_run_scoring_by_metric names {metric!r}, which is not in "
                        "`criteria` (EvalConfig rejects it)",
                        at,
                    )
                rule(value, at)
    criteria_rules = config.get("cross_run_criteria")
    if criteria_rules is not None:
        if not isinstance(criteria_rules, list):
            bad(
                "`cross_run_criteria` must be a list of rule objects", f"{where}.cross_run_criteria"
            )
        else:
            for index, value in enumerate(criteria_rules):
                if isinstance(value, dict) and value.get("method") in PASS_K_METHODS:
                    continue  # CFG078
                rule(value, f"{where}.cross_run_criteria[{index}]", object_only=True)


def _effective_num_runs(config: dict[str, Any], num_runs: int | None) -> int:
    """How many times `adk eval` runs each case: `--num_runs`, else
    `multi_run_config.num_runs`, else once."""
    if isinstance(num_runs, int) and not isinstance(num_runs, bool) and num_runs >= 1:
        return num_runs
    value = config.get("num_runs")
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return 1


def _check_pass_k_criteria(
    config: Any, report: GapReport, path: str, *, adk_version: str | None, num_runs: int | None
) -> None:
    """CFG078: `pass_at_k` / `pass_hat_k` entries in `cross_run_criteria`.

    Through 2.13.0 the whole `multi_run_config` is dropped (warn: ignored). On
    2.14.0 and 2.14.1 `MultiRunCriterion` forbids `k` and knows no such method,
    so the whole config fails to load (error). From 2.15.0, on an unparsable
    version, or unprobed (the 2.17 target; `5c7a8297e`): `k` missing or below 1 is an error,
    `k` above the effective run count stops `adk eval` before inference (error),
    and an entry without `threshold` is only reported (info).
    """
    if not isinstance(config, dict):
        return
    entries = config.get("cross_run_criteria")
    if not isinstance(entries, list):
        return
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or entry.get("method") not in PASS_K_METHODS:
            continue
        method = entry["method"]
        at = f"{MULTI_RUN_KEY}.cross_run_criteria[{index}]"
        subject = f"`cross_run_criteria[{index}].method` is `{method}`"
        if not runner_at_least(adk_version, "2.14", unprobed=True):
            report.add(
                "CFG078",
                "warn",
                "config",
                f"{subject}: ADK through 2.13.0 ignores `multi_run_config` entirely (each "
                f"case runs once; runner {adk_version}), and 2.14.0 and 2.14.1 reject "
                f"pass-k criteria; 2.15.0 and later (`{PASS_K_COMMIT}`) read them",
                path=path,
                locator=at,
                fix=(
                    "upgrade to 2.15.0, or on the older release compute pass@k from repeated "
                    "runs with run_evals.py --runs N and pass_at_k.py"
                ),
                source=_SRC_PASS_K,
            )
            continue
        if not runner_at_least(adk_version, PASS_K_SINCE, unprobed=True):
            if "k" not in entry and "threshold" not in entry:
                quoted = (
                    f"`1 validation error for EvalConfig`: `multi_run_config."
                    f"cross_run_criteria.{index}.threshold  Field required` (with a "
                    "threshold it fails as an unknown method instead)"
                )
            elif "k" not in entry:
                quoted = (
                    f"`Value error, cross_run_criteria[{index}]: Unknown method: "
                    f"'{method}'. Built-in methods: ['mean_of_runs', "
                    "'mean_over_invocations', 'min_over_runs', 'pass_rate'].`"
                )
            elif "threshold" not in entry:
                quoted = (
                    f"`2 validation errors for EvalConfig`: `multi_run_config."
                    f"cross_run_criteria.{index}.threshold  Field required` and "
                    f"`multi_run_config.cross_run_criteria.{index}.k  Extra inputs are "
                    "not permitted`"
                )
            else:
                quoted = (
                    f"`1 validation error for EvalConfig`: `multi_run_config."
                    f"cross_run_criteria.{index}.k  Extra inputs are not permitted`"
                )
            report.add(
                "CFG078",
                "error",
                "config",
                f"{subject}: ADK 2.14.1 (like 2.14.0) has no pass-k criterion, so the whole eval config "
                f"fails to load and `adk eval` stops: {quoted}; 2.15.0 "
                f"(`{PASS_K_COMMIT}`) adds `PassKMultiRunCriterion`; runner {adk_version}",
                path=path,
                locator=at,
                fix=(
                    "upgrade to 2.15.0, or on 2.14.0 / 2.14.1 remove the entry (or use "
                    '{"method": "pass_rate", "threshold": ...}) and compute pass@k '
                    "with run_evals.py --runs N and pass_at_k.py"
                ),
                source=_SRC_PASS_K,
            )
            continue
        k = entry.get("k")
        runs = _effective_num_runs(config, num_runs)
        if "k" not in entry:
            report.add(
                "CFG078",
                "error",
                "config",
                f"{subject} with no `k`: 2.15.0 rejects the config with "
                f"`multi_run_config.cross_run_criteria.{index}.PassKMultiRunCriterion.k  "
                "Field required`",
                path=path,
                locator=at,
                fix=f"add `k`, a whole number from 1 to the run count ({runs} here)",
                source=_SRC_PASS_K,
            )
        elif not isinstance(k, int) or isinstance(k, bool) or k < 1:
            report.add(
                "CFG078",
                "error",
                "config",
                f"{subject} with `k` {json.dumps(k)}: 2.15.0 rejects the config "
                f"with `multi_run_config.cross_run_criteria.{index}.PassKMultiRunCriterion.k  "
                "Input should be greater than or equal to 1`",
                path=path,
                locator=at,
                fix=f"set `k` to a whole number from 1 to the run count ({runs} here)",
                source=_SRC_PASS_K,
            )
        elif k > runs:
            where = (
                "`--num_runs`"
                if isinstance(num_runs, int) and num_runs >= 1
                else "`multi_run_config.num_runs`"
                if "num_runs" in config
                else "the default of one run (no `num_runs`)"
            )
            report.add(
                "CFG078",
                "error",
                "config",
                f"{subject} with `k` {k}, but each case runs {runs} time(s) ({where}): the "
                "config loads, but `adk eval` refuses it before inference, since k of n runs "
                "needs k <= n",
                path=path,
                locator=at,
                fix=f"raise `num_runs` (or `--num_runs`) to at least {k}, or lower `k`",
                source=_SRC_PASS_K,
            )
        threshold = entry.get("threshold")
        if "threshold" in entry and (
            not _is_number(threshold) or not 0.0 <= float(threshold) <= 1.0
        ):
            report.add(
                "CFG078",
                "error",
                "config",
                f"{subject} with `threshold` {json.dumps(threshold)}: a pass-k threshold must "
                "be between 0 and 1",
                path=path,
                locator=at,
                fix="set a threshold between 0 and 1, or leave it out to only report the value",
                source=_SRC_PASS_K,
            )
        elif "threshold" not in entry:
            symbol = "pass@" if method == "pass_at_k" else "pass^"
            shown_k = k if isinstance(k, int) and not isinstance(k, bool) and k >= 1 else "k"
            report.add(
                "CFG078",
                "info",
                "config",
                f"{subject} with no `threshold`: informational, never fails the case; "
                "`adk eval` prints it by default from 2.15.0 (no `--print_detailed_results` "
                f"needed): per case in the multi-run table (`{symbol}{shown_k}=0.83`) and as "
                f"the set mean under the pass/fail counts (`{symbol}{shown_k}: 0.92 (mean over "
                "N cases)`)",
                path=path,
                locator=at,
                fix="add a `threshold` (0..1) if this rule should decide the verdict",
                source=_SRC_PASS_K,
            )


#: Directories never searched for a `register_arg_matcher` call.
_SKIP_DIRS = frozenset(
    {
        ".venv",
        "venv",
        "env",
        ".git",
        "node_modules",
        "site-packages",
        "__pycache__",
        ".tox",
        ".nox",
        "build",
        "dist",
    }
)
_REGISTER_ARG_MATCHER = re.compile(
    r"@\s*(?:[\w.]+\.)?register_arg_matcher\b"
    r"|\bregister_arg_matcher\s*\("
)
_MAX_SCANNED_FILES = 2000
_registers_cache: dict[str, bool] = {}


def project_registers_arg_matcher(agent_dir: Path | str | None) -> bool:
    """Does the agent project register a custom argument matcher?

    Looks for `@register_arg_matcher` or `register_arg_matcher(` in the agent
    directory's `.py` files and, when a parent (up to two levels) holds a
    `pyproject.toml` or `setup.py`, in that project root too. Text search only:
    no agent code is imported or run.
    """
    if not agent_dir:
        return False
    start = Path(agent_dir)
    if not start.is_dir():
        return False
    roots = [start]
    for parent in list(start.resolve().parents)[:2]:
        if (parent / "pyproject.toml").is_file() or (parent / "setup.py").is_file():
            roots.append(parent)
            break
    key = "|".join(str(r.resolve()) for r in roots)
    if key in _registers_cache:
        return _registers_cache[key]
    found = False
    scanned = 0
    seen: set[Path] = set()
    for root in roots:
        stack = [root]
        while stack and not found and scanned < _MAX_SCANNED_FILES:
            current = stack.pop()
            try:
                entries = sorted(current.iterdir())
            except OSError:
                continue
            for entry in entries:
                if entry.is_dir():
                    if entry.name in _SKIP_DIRS or entry.name.startswith("."):
                        continue
                    stack.append(entry)
                elif entry.suffix == ".py":
                    resolved = entry.resolve()
                    if resolved in seen:
                        continue
                    seen.add(resolved)
                    scanned += 1
                    try:
                        text = entry.read_text(encoding="utf-8", errors="ignore")
                    except OSError:
                        continue
                    if _REGISTER_ARG_MATCHER.search(text):
                        found = True
                        break
    _registers_cache[key] = found
    return found


def _match_type_is_valid(value: Any) -> tuple[bool, str | None]:
    """What `ToolTrajectoryCriterion.MatchType` makes of `value`: (valid, name)."""
    if isinstance(value, bool):
        return False, None
    if isinstance(value, int):
        return (True, MATCH_TYPES[value]) if 0 <= value < len(MATCH_TYPES) else (False, None)
    if isinstance(value, str):
        normalized = value.strip().upper().replace("-", "_").replace(" ", "_")
        return (normalized in MATCH_TYPES), (normalized if normalized in MATCH_TYPES else None)
    return False, None


def _check_tool_parameter_match(
    criterion: dict[str, Any],
    report: GapReport,
    path: str,
    locator: str,
    *,
    adk_version: str | None,
    agent_dir: Path | str | None,
) -> None:
    """CFG079: `criteria.tool_parameter_match` (2.15.0 and later, `04ba41209`).

    On a release through 2.14.1 it is an error: the config loads, `adk eval`
    logs `tool_parameter_match not found in registry.` and the metric reads
    NOT_EVALUATED. From 2.15.0, on an unparsable version or unprobed (the 2.15
    target) the evaluator re-validates the
    criterion as `ToolParameterMatchCriterion` inside the per-metric `except`,
    so a bad `match_type`, an unknown matcher `type` or field, or a negative
    `tolerance` also reads NOT_EVALUATED (error; an unknown `type` is an info
    when the project calls `register_arg_matcher`). `IN_ORDER` (the default) is
    an info. A missing `threshold` is CFG011: `EvalConfig` itself rejects it.
    """
    if not runner_at_least(adk_version, TOOL_PARAMETER_MATCH_SINCE, unprobed=True):
        report.add(
            "CFG079",
            "error",
            "config",
            "`tool_parameter_match` is not registered on any released ADK through 2.14.1: "
            "`adk eval` logs `tool_parameter_match not found in registry.` and the metric "
            "reads NOT_EVALUATED while the case is judged on its other metrics (with none, "
            "the whole case reads NOT_EVALUATED); 2.15.0 adds it "
            f"(`{TOOL_PARAMETER_MATCH_COMMIT}`); runner {adk_version}",
            path=path,
            locator=locator,
            fix=(
                "upgrade to 2.15.0 or later (`google-adk[eval]==2.17.*`), or on 2.14.1 and earlier "
                "grade arguments with `tool_trajectory_avg_score` (all or nothing per call; "
                "keep `ignore_args` off)"
            ),
            source=_SRC_TOOL_PARAMETER_MATCH_RELEASE,
        )
        return

    consequence = (
        "the evaluator raises ``expects a criterion of type "
        "`ToolParameterMatchCriterion` `` and the run silently reads NOT_EVALUATED"
    )
    custom_ok = None  # computed on first need

    def bad(message: str, at: str, fix: str) -> None:
        report.add(
            "CFG079",
            "error",
            "config",
            f"{message}: {consequence}",
            path=path,
            locator=at,
            fix=fix,
            source=_SRC_TOOL_PARAMETER_MATCH,
        )

    match_type = criterion.get("match_type")
    valid, normalized = (
        (True, "IN_ORDER") if match_type is None else _match_type_is_valid(match_type)
    )
    if not valid:
        bad(
            f"`match_type` {json.dumps(match_type)} is not one of {', '.join(MATCH_TYPES)} "
            "(any case, `-` or `_`)",
            f"{locator}.match_type",
            "use EXACT, IN_ORDER or ANY_ORDER (ANY_ORDER when a retried call should be "
            "scored on its best attempt)",
        )

    def matcher(value: Any, at: str) -> None:
        nonlocal custom_ok
        if not isinstance(value, dict):
            bad(
                "a matcher must be an object with a `type`",
                at,
                'write {"type": "exact"}; the built-ins are ' + ", ".join(ARG_MATCHER_FIELDS),
            )
            return
        value = normalize_keys(value)
        kind = value.get("type")
        if not isinstance(kind, str) or kind not in ARG_MATCHER_FIELDS:
            if custom_ok is None:
                custom_ok = project_registers_arg_matcher(agent_dir)
            if custom_ok and isinstance(kind, str) and kind:
                report.add(
                    "CFG079",
                    "info",
                    "config",
                    f"matcher `type` {json.dumps(kind)} is not one of ADK's six "
                    f"({', '.join(ARG_MATCHER_FIELDS)}); the project calls "
                    "`register_arg_matcher`, so it is taken to be a custom matcher: if "
                    "the module that registers it is not imported by the time the "
                    f"evaluator runs, {consequence}",
                    path=path,
                    locator=f"{at}.type",
                    fix=(
                        "make the agent package import the module that registers the "
                        "matcher, and check that its `type` default is this name"
                    ),
                    source=_SRC_TOOL_PARAMETER_MATCH,
                )
                return
            bad(
                f"matcher `type` {json.dumps(kind)} is not one of "
                f"{', '.join(ARG_MATCHER_FIELDS)}, and no `register_arg_matcher` call was "
                "found in the project",
                f"{at}.type",
                "use a built-in matcher, or subclass `BaseArgMatcher` and register it with "
                "`@register_arg_matcher` in a module the agent imports",
            )
            return
        allowed = ARG_MATCHER_FIELDS[kind]
        extra = sorted(set(value) - allowed)
        if extra:
            bad(
                f"`{kind}` matcher has field(s) it does not take: {', '.join(extra)} "
                "(matchers forbid extra keys)",
                at,
                f"`{kind}` takes {', '.join(sorted(allowed))}"
                + (
                    "; `tolerance` belongs to the `numeric` matcher" if "tolerance" in extra else ""
                ),
            )
        if kind == "numeric" and "tolerance" in value:
            tolerance = value["tolerance"]
            if not _is_number(tolerance) or float(tolerance) < 0:
                bad(
                    f"`tolerance` {json.dumps(tolerance)} must be a number >= 0",
                    f"{at}.tolerance",
                    "set the largest difference that still counts as a "
                    "match, for example 0.01; 0 (the default) means equal",
                )
        if kind == "semantic" and "timeout_seconds" in value:
            timeout = value["timeout_seconds"]
            if timeout is not None and (not _is_number(timeout) or float(timeout) <= 0):
                bad(
                    f"`timeout_seconds` {json.dumps(timeout)} must be a number > 0",
                    f"{at}.timeout_seconds",
                    "leave it out for the default of 60 seconds",
                )

    args_matcher = criterion.get("args_matcher")
    where = f"{locator}.args_matcher"
    if isinstance(args_matcher, dict):
        extra = sorted(set(args_matcher) - ARGS_MATCHER_KEYS)
        if extra:
            hint = (
                ("; a matcher `type` goes under `default_matcher` or `per_arg_matchers.<arg>`")
                if "type" in extra
                else ""
            )
            bad(
                f"`args_matcher` has key(s) `ToolArgsMatcher` does not take: "
                f"{', '.join(extra)}{hint}",
                where,
                "`args_matcher` takes `default_matcher`, `per_arg_matchers` (argument name "
                "-> matcher) and `allow_extra_args`",
            )
        if args_matcher.get("default_matcher") is not None:
            matcher(args_matcher["default_matcher"], f"{where}.default_matcher")
        per_arg = args_matcher.get("per_arg_matchers")
        if per_arg is not None:
            if not isinstance(per_arg, dict):
                bad(
                    "`per_arg_matchers` must be an object keyed by argument name",
                    f"{where}.per_arg_matchers",
                    'write {"<arg>": {"type": "casefold"}, ...}',
                )
            else:
                for arg, entry in per_arg.items():
                    matcher(entry, f"{where}.per_arg_matchers.{arg}")
        if "allow_extra_args" in args_matcher:
            report.add(
                "CFG079",
                "info",
                "config",
                "`args_matcher.allow_extra_args` does not affect this metric: each call "
                "scores the mean of its expected arguments' scores, and extra arguments "
                "never lower it",
                path=path,
                locator=f"{where}.allow_extra_args",
                fix="remove it; to fail on extra arguments use `tool_trajectory_avg_score`",
                source=_SRC_TOOL_PARAMETER_MATCH,
            )
    elif args_matcher is not None:
        bad(
            "`args_matcher` must be an object",
            where,
            'write {"per_arg_matchers": {"<arg>": {"type": "casefold"}}}',
        )

    if valid and normalized == "IN_ORDER":
        report.add(
            "CFG079",
            "info",
            "config",
            "`tool_parameter_match` with match_type "
            + ("IN_ORDER" if match_type is not None else "unset (IN_ORDER)")
            + " pairs calls by name alone, so a retried call is scored on its first "
            "attempt; use ANY_ORDER when retries are legitimate",
            path=path,
            locator=f"{locator}.match_type" if match_type is not None else locator,
            fix=(
                'set "match_type": "ANY_ORDER" to score each expected call on its best '
                "same-name attempt (it scores every same-name pair, which multiplies the "
                "cost of a `semantic` matcher); keep IN_ORDER when a retry is itself a fault"
            ),
            source=_SRC_TOOL_PARAMETER_MATCH,
        )


def looks_live(model: str | None) -> bool:
    """Does a model id name a Live API model (`gemini-*-live-*`, `gemini-3.8-live`,
    `*native-audio*`)?"""
    return is_live_model_id(model)


def validate_live_and_audio(
    doc: dict[str, Any], report: GapReport, path: str, *, agent_models: list[str] | None = None
) -> None:
    """SIM032-SIM034: live and audio settings ADK accepts without complaint."""
    live = doc.get("live_model_config")
    if live is not None:
        timeout = live.get("timeout_seconds") if isinstance(live, dict) else None
        if (
            isinstance(live, dict)
            and "timeout_seconds" in live
            and (not _is_number(timeout) or timeout <= 0)
        ):
            report.add(
                "SIM032",
                "warn",
                "simulation",
                f"`live_model_config.timeout_seconds` is {timeout!r}: ADK accepts it; plugin "
                "policy: a non-positive timeout is not a meaningful live run",
                path=path,
                locator="live_model_config.timeout_seconds",
                fix=(
                    "omit it for ADK's default of 300 seconds, or set a positive number of seconds"
                ),
                source="adk-python: evaluation/eval_config.py (LiveModelConfig)",
            )
        models = [m for m in (agent_models or []) if m]
        if models and not any(looks_live(m) for m in models):
            report.add(
                "SIM033",
                "warn",
                "simulation",
                "`live_model_config` is set, so `adk eval` runs inference over the Live API, "
                f"but the agent's model ({', '.join(sorted(set(models)))}) does not look like "
                "a live model (no `live` or `native-audio` in the id)",
                path=path,
                locator="live_model_config",
                fix=(
                    "point the agent at a Live API model for these cases, or drop "
                    "`live_model_config` to run the same cases in text"
                ),
                source=(
                    'adk-python: evaluation/eval_config.py (LiveModelConfig: "Required '
                    'for Live API models")'
                ),
            )
    simulator = doc.get("user_simulator_config")
    if isinstance(simulator, dict):
        sim_type = simulator.get("type") or "llm_backed"
        known = SIMULATOR_KEYS.get(str(sim_type))
        if known is not None:
            unknown = sorted(set(simulator) - known)
            if unknown:
                report.add(
                    "SIM034",
                    "warn",
                    "simulation",
                    f"unknown key(s) in `user_simulator_config` for {sim_type}: "
                    f"{', '.join(unknown)}; ADK uses extra=allow, so a typo is accepted "
                    "silently and never read",
                    path=path,
                    locator="user_simulator_config",
                    fix=f"the {sim_type} keys are {', '.join(sorted(known))}",
                    source=_SRC_SIM_AUDIO
                    if sim_type == "llm_audio"
                    else "adk-python: evaluation/simulation/llm_backed_user_simulator.py",
                )


# -- SIM035: an unnumbered Gemini alias gets the default thinking budget (2.15.0-2.17.0) ----

#: The release that sends Gemini 4 a thinking level instead of the default
#: budget (`36ac021eb` simulators / optimizers / Environment Simulation,
#: `fa7b20458` SemanticArgMatcher), and the one that counts the unnumbered
#: aliases as current models (`8921b94f3`).
THINKING_LEVEL_SINCE = "2.15.0"
ALIAS_THINKING_FIXED_SINCE = "2.17.1"
_SRC_ALIAS_THINKING = (
    "adk-python 36ac021eb, fa7b20458 (2.15.0): utils/model_name_utils.py "
    "(_with_gemini_4_thinking_level); 8921b94f3 (2.17.1): utils/_model_name_utils.py; "
    "the budget-versus-level request reproduced on 2.16.1, 2.17.0 and 2.17.1, the 400 is "
    "upstream's statement, not measured"
)
ALIAS_THINKING_FIX = (
    "run google-adk 2.17.1 or later, which sends the alias a thinking level; on this runner "
    "give the model its own thinking config ({where}) or name a numbered model"
)


def _check_alias_thinking(
    doc: dict[str, Any], report: GapReport, path: str, *, adk_version: str | None
) -> None:
    """SIM035 (info): a simulator or semantic-matcher model that is an unnumbered
    current Gemini alias (`gemini-flash-latest`, ...) with no thinking config
    of its own. From 2.15.0 ADK swaps the default thinking budget for a level
    on Gemini 4+, but through 2.17.0 it does not count the aliases as Gemini 4,
    so they get the budget; ADK's commit text says current Gemini models reject
    a budget with a 400 (not measured here). Only on a probed or given runner
    2.15.0-2.17.0; nothing on 2.17.1+, `main` or unprobed. The Python form of
    Environment Simulation (`simulation_model=`) is not read here.
    """
    from .tools_ast import gemini_generation  # local import: avoids a cycle

    if not runner_at_least(adk_version, THINKING_LEVEL_SINCE, unprobed=False) or runner_at_least(
        adk_version, ALIAS_THINKING_FIXED_SINCE, unprobed=True
    ):
        return

    def add(locator: str, who: str, model: str, default: str, where: str) -> None:
        report.add(
            "SIM035",
            "info",
            "simulation",
            f"{who} is `{model}` with no thinking config of its own: ADK {adk_version} sends it "
            f"the default thinking budget ({default}), because through 2.17.0 an unnumbered "
            "alias does not count as Gemini 4; upstream says current Gemini models reject a "
            "budget with a 400 (not measured here). 2.17.1 (`8921b94f3`) sends a thinking "
            "level instead",
            path=path,
            locator=locator,
            fix=ALIAS_THINKING_FIX.format(where=where),
            source=_SRC_ALIAS_THINKING,
        )

    simulator = doc.get("user_simulator_config")
    if isinstance(simulator, dict):
        model = simulator.get("model")
        if (
            isinstance(model, str)
            and gemini_generation(model) == "alias"
            and simulator.get("model_configuration") is None
        ):
            add(
                "user_simulator_config.model",
                "the user simulator's `model`",
                model,
                "10240 tokens",
                '`"model_configuration": {"thinking_config": {"thinking_level": "MEDIUM"}}`',
            )
    criteria = doc.get("criteria")
    criterion = criteria.get(TOOL_PARAMETER_MATCH) if isinstance(criteria, dict) else None
    args_matcher = criterion.get("args_matcher") if isinstance(criterion, dict) else None
    if not isinstance(args_matcher, dict):
        return
    matchers = [("default_matcher", args_matcher.get("default_matcher"))]
    per_arg = args_matcher.get("per_arg_matchers")
    if isinstance(per_arg, dict):
        matchers.extend((f"per_arg_matchers.{arg}", entry) for arg, entry in per_arg.items())
    for where, matcher in matchers:
        if not isinstance(matcher, dict) or matcher.get("type") != "semantic":
            continue
        model = matcher.get("model")
        if (
            isinstance(model, str)
            and gemini_generation(model) == "alias"
            and matcher.get("generate_content_config") is None
        ):
            add(
                f"criteria.{TOOL_PARAMETER_MATCH}.args_matcher.{where}.model",
                "a `semantic` argument matcher's `model`",
                model,
                "512 tokens",
                "a `generate_content_config` with a `thinking_config` on the matcher",
            )


# -- CFG081: rubric-based final response quality on a callback's reply (2.10.0-2.17.1) -------

CALLBACK_REPLY_COMMIT = "e75abd740"
CALLBACK_REPLY_BROKEN_SINCE = "2.10.0"
CALLBACK_REPLY_FIXED_SINCE = "2.17.2"
_SRC_CALLBACK_REPLY = (
    "adk-python v2.17.1: evaluation/rubric_based_final_response_quality_v1.py "
    "(format_auto_rater_prompt); e75abd740 (main after 2.17.1); google/adk-python#7379; the "
    "ValueError measured at evaluator level on 2.16.1 and 2.17.1"
)
CALLBACK_REPLY_FIX = (
    "keep the cases the callback answers (guardrail, auth, refusal cases) in their own eval "
    "set and score them with `final_response_match_v2` or a custom metric; a runner after "
    "2.17.1 scores them with the rubric too"
)


def _check_callback_replies(
    criteria: dict[str, Any],
    report: GapReport,
    path: str,
    *,
    agent_dir: Path | str | None,
    adk_version: str | None,
) -> None:
    """CFG081 (info): `rubric_based_final_response_quality_v1` with an agent
    whose `before_agent_callback` can answer (`return types.Content(...)`).
    From 2.10.0 through 2.17.1 such a reply leaves no agent details in the
    invocation, the judge prompt raises `ValueError: ... not found in the
    agentic system`, and the case comes back NOT_EVALUATED; `e75abd740` (main
    after 2.17.1) scores it. Needs the agent directory; nothing on 2.9.x or
    2.17.2+/`main`.
    """
    if not agent_dir or not FINAL_RESPONSE_RUBRIC_METRICS & set(criteria):
        return
    if not runner_at_least(
        adk_version, CALLBACK_REPLY_BROKEN_SINCE, unprobed=True
    ) or runner_at_least(adk_version, CALLBACK_REPLY_FIXED_SINCE, unprobed=False):
        return
    from .tools_ast import before_agent_reply_callbacks, extract_module  # avoids a cycle

    if not Path(agent_dir).is_dir():
        return
    callbacks = before_agent_reply_callbacks(extract_module(agent_dir))
    if not callbacks:
        return
    runner = adk_version or "not probed, so written for the 2.17 target"
    listed = "; ".join(
        f"`{name}` ({owner}, {Path(file).name} line {line})"
        for file, name, owner, line in callbacks[:3]
    )
    if len(callbacks) > 3:
        listed += f"; and {len(callbacks) - 3} more"
    metric = min(FINAL_RESPONSE_RUBRIC_METRICS & set(criteria))
    report.add(
        "CFG081",
        "info",
        "config",
        f"`{metric}` cannot score a case that a `before_agent_callback` answers: {listed} can "
        "return content, and through ADK 2.17.1 such a reply leaves no agent details in the "
        'invocation, so building the judge prompt raises ValueError ("`<agent>` not found in '
        'the agentic system.") and the case comes back NOT_EVALUATED on every run (since '
        f"2.10.0). `{CALLBACK_REPLY_COMMIT}` (main after 2.17.1) scores it (runner {runner})",
        path=path,
        locator=f"criteria.{metric}",
        fix=CALLBACK_REPLY_FIX,
        source=_SRC_CALLBACK_REPLY,
    )


def deprecated_judge_models(loaded: LoadedConfig) -> list[str]:
    """Judge or simulator models in this config that policy rejects."""
    found: list[str] = []
    doc = loaded.doc or {}
    for criterion in (doc.get("criteria") or {}).values():
        if isinstance(criterion, dict):
            options = criterion.get("judge_model_options") or {}
            model = options.get("judge_model") if isinstance(options, dict) else None
            if model in DEPRECATED_MODELS:
                found.append(str(model))
    simulator = doc.get("user_simulator_config") or {}
    if isinstance(simulator, dict) and simulator.get("model") in DEPRECATED_MODELS:
        found.append(str(simulator["model"]))
    return sorted(set(found))
