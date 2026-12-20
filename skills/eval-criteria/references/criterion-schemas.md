# Config and criterion shapes

## The config file

```json
{
  "criteria": { "<metric name>": <threshold> | { ... } },
  "custom_metrics": { "<metric name>": {"code_config": {"name": "pkg.module.fn"}} },
  "user_simulator_config": {"type": "llm_backed", "model": "gemini-flash-latest"},
  "live_model_config": {"timeout_seconds": 300}
}
```

Two things to know before editing one:

- **It must be JSON.** ADK reads it with `EvalConfig.model_validate_json`, so a
  YAML file cannot be passed to `--config_file_path` no matter what it contains.
- **Both key styles parse.** `judge_model_options` and `judgeModelOptions` are
  the same field. Pick one per project; this plugin writes snake_case, which is
  what the docs and the CLI use.

## Criterion values

A bare number is a threshold:

```json
"response_match_score": 0.8
```

An object carries the threshold plus whatever that metric supports:

```json
"tool_trajectory_avg_score": {"threshold": 1.0, "match_type": "IN_ORDER", "ignore_args": false}
```

| Criterion class | Used by | Fields beyond `threshold` |
|---|---|---|
| `BaseCriterion` | simple metrics | `include_intermediate_responses_in_final` — **and nothing else**, in particular no `judge_model_options` |
| `ToolTrajectoryCriterion` | `tool_trajectory_avg_score` | `match_type`, `ignore_args` |
| `ToolParameterMatchCriterion` | `tool_parameter_match`, **new in 2.15.0** (`04ba41209`; not registered in 2.14.0 or 2.14.1, which read it NOT_EVALUATED; `CFG079`) | `match_type` (default `IN_ORDER`, pairs calls by name alone), `args_matcher` (a `ToolArgsMatcher`; `metric-catalog.md`) |
| `LlmAsAJudgeCriterion` | `final_response_match_v2` | `judge_model_options` |
| `RubricsBasedCriterion` | the three rubric metrics | `judge_model_options`, `rubrics` |
| `HallucinationsCriterion` | `hallucinations_v1` | `judge_model_options`, `evaluate_intermediate_nl_responses` |
| `LlmBackedUserSimulatorCriterion` | `per_turn_user_simulator_quality_v1` | `judge_model_options`, `stop_signal` |
| **none** | the four efficiency metrics (2.10+) | they take no criterion and no threshold: a `criteria` entry for one is refused at run time. Leave them out — ADK reports them anyway |

### Why a misspelled field never raises

`EvalConfig.criteria` is typed `dict[str, Threshold | BaseCriterion]`, so **every
criterion is first validated as a bare `BaseCriterion`** — whose only declared
fields are `threshold` and `include_intermediate_responses_in_final`, and whose
model config is `extra="allow"`. `match_type`, `judge_model_options`, `rubrics`
and every typo alike are simply *stored* as extras at this point. Nothing is
checked, because nothing yet knows which metric this is.

The subclass appears later: when the metric runs, its evaluator calls
`criterion_type.model_validate(criterion.model_dump())` and re-reads those extras
as real fields. That is the moment a genuine `match_type` takes effect — and the
moment a misspelling quietly does not, because it is still just an extra on the
new object too.

```json
"tool_trajectory_avg_score": {"threshold": 1.0, "match_types": "IN_ORDER"}
```

This validates cleanly, runs, and evaluates as `EXACT`. There is no warning
anywhere in ADK. It is the single most common silent misconfiguration, and the
only reason you find out is that this plugin's validator compares your keys
against each criterion class's real field set.

## Judge model options

```json
"judge_model_options": {
  "judge_model": "gemini-flash-latest",
  "num_samples": 3,
  "parallelism_limit": 1
}
```

| Field | Default | Notes |
|---|---|---|
| `judge_model` | `gemini-2.5-flash` | always set this. This plugin's policy treats that id as retiring and the reviewer warns on it; the source is `adk-recipes: AGENTS.md`, not ADK, which still ships it as the default |
| `num_samples` | 5 | judge calls per invocation, majority vote. 3 is a good balance; 1 lets one unlucky sample decide. Raising it is also a stability probe: a verdict that moves means an ambiguous rubric. Through 2.15.1 `final_response_match_v2` discards a sample whose label is capitalised or several words, so the vote runs over fewer samples than configured (`CFG080`, `metric-catalog.md`) |
| `parallelism_limit` | 1 | concurrent judge calls inside one metric. Not the top-level `parallelism` key (eval cases at once, 2.14.0+, below) |

Vertex-served metrics (`safety_v1`, `response_evaluation_score`, `multi_turn_*`)
ignore these: the evaluation service picks its own model.

## Rubrics

```json
"rubrics": [
  {
    "rubric_id": "names_the_failed_constraint",
    "rubric_content": {"text_property": "The final response names the specific constraint that blocked the request."}
  }
]
```

`rubric_id` appears in the per-rubric scores, so make it readable. On an eval
case, a rubric also takes a `type` and is only merged into criteria that expect
that type; criterion-level rubrics are not filtered.

## Custom metrics

```json
{
  "criteria": {"claim_amount_accuracy": 0.9},
  "custom_metrics": {
    "claim_amount_accuracy": {
      "description": "Fraction of submitted claims whose amount matches the request.",
      "code_config": {"name": "app.eval_metrics.claim_amount_accuracy"}
    }
  }
}
```

The function must be importable from the directory the eval runs in, and the
metric must appear in **both** blocks: listed only under `custom_metrics`, it
never runs.

Signature:

```python
def claim_amount_accuracy(eval_metric, actual_invocations, expected_invocations, conversation_scenario):
    threshold = eval_metric.criterion.threshold   # not eval_metric.threshold
    ...
```

ADK blanks `eval_metric.threshold` before calling, so read the criterion. The
function returns an evaluation result with a score and per-invocation results,
and may be sync or async.

## User simulation and live mode

`user_simulator_config` switches cases with a `conversation_scenario` to a
simulated user; see `/adk:eval-simulation`. `live_model_config` switches the run
to the live/bidi path, which changes how inference is performed. Its only field is
`timeout_seconds` (default 300, no bound enforced by ADK; `SIM032` warns at ≤ 0).
`judge_model_options.judge_model` and the simulator's `model` are model-id strings
on every 2.x release, in code as in JSON: a `BaseLlm` instance raises
`ValidationError` (support for one was added and reverted on main, twice). A custom
model is reached by registering its class with `LLMRegistry.register` and naming
an id it matches (`/adk:eval-run` `pytest-agent-evaluator.md`).

## Repeated runs and case parallelism (new in 2.14.0)

2.14.0 reads two more top-level keys (`7f3517e43`, `e9e8f6156`). **Through 2.13.0
`EvalConfig` drops both silently, whatever they hold** (measured on 2.9.2 and
2.13.0, `num_runs: 0` and `"parallelism": "many"` included): each case runs once,
four at a time.

```json
{"criteria": {"tool_trajectory_avg_score": 1.0},
 "parallelism": 4,
 "multi_run_config": {
   "num_runs": 5,
   "cross_run_scoring": "mean_over_invocations",
   "cross_run_scoring_by_metric": {"tool_trajectory_avg_score": "min_over_runs"},
   "cross_run_criteria": [{"method": "pass_rate", "threshold": 0.9}],
   "max_crashed_runs": 0}}
```

| Key | Type | Meaning |
|---|---|---|
| `parallelism` | integer ≥ 1 | eval cases at once (inference and scoring); `adk eval --parallelism` or `AgentEvaluator.evaluate(parallelism=)` overrides it; unset → 4. Unrelated to `parallelism_limit`. `0` fails the load: `Input should be greater than or equal to 1` (`CFG077`) |
| `num_runs` | integer ≥ 1 | runs per case; `adk eval --num_runs` overrides it; unset → 1 |
| `max_crashed_runs` | integer ≥ 0 (0) | runs allowed to crash before the case fails |
| `cross_run_scoring` | method name | combines each metric's per-run scores: `mean_over_invocations` (default), `mean_of_runs`, `min_over_runs` (the worst run; through 2.16.1 an efficiency metric, which has no threshold to give it a direction, keeps its lowest value, the best run, while 2.17.0, `5d9f3dfc2`, keeps the highest), or a `custom_methods` name |
| `cross_run_scoring_by_metric` | `{metric: method}` | per-metric override; every key must also be in `criteria` |
| `cross_run_criteria` | list of rules | verdicts over the runs (next table) |
| `custom_methods` | `{name: {code_config, uses_scores}}` | your own combining or counting methods |

`multi_run_config` takes both key styles and forbids extras, so a misspelling
(`num_run`) fails the load. **`AgentEvaluator` and `adk web` ignore it on 2.14.0 and 2.14.1**
(the docs: "ignore these keys for now"); `AgentEvaluator` keeps its own `num_runs=2`.
`validate_config.py` reports the block as `CFG072` (info), a malformed one as
`CFG073` (error).

| `cross_run_criteria` method | Released | Fields | Reads as |
|---|---|---|---|
| `pass_rate` | 2.14.0 | `threshold` (0–1) required | share of runs that passed, against the threshold |
| a counting `custom_methods` name (`uses_scores: false`) | 2.14.0 | `threshold` required | your rule |
| `pass_at_k` | 2.15.0 (`5c7a8297e`) | `k` ≥ 1 required; `threshold` optional | **capability**: the chance that at least one of k runs passes, 1 − C(n−c, k)/C(n, k) |
| `pass_hat_k` | 2.15.0 | same | **reliability**: the chance that all k pass, C(c, k)/C(n, k) |

At k = 1 both equal `pass_rate`. A `pass_hat_k` well below `pass_at_k` marks a case
the agent can pass but not consistently: flaky rather than wrong. On 2.15.0 a pass-k
rule without a `threshold` is **informational** — printed in the default summary
(per-case `pass@2=0.83  pass^2=0.17`), never passing or failing the case — and `k` larger than
the effective run count (`--num_runs`, else `num_runs`) loads but `adk eval` stops
with a usage error before inference. **On 2.14.0 and 2.14.1 a pass-k entry fails the whole
config load**: `{"method": "pass_at_k", "k": 3}` gives `threshold Field required`
plus `k Extra inputs are not permitted`; with no `k` it is `Unknown method:
'pass_at_k'`. A plain `"pass_rate"` in `cross_run_scoring` is refused because it
needs a threshold of its own. `validate_config.py` reports pass-k rules as
`CFG078`: warn through 2.13.0 (ignored), error on 2.14.0 and 2.14.1, and on 2.15.0
or unprobed error for a missing, < 1 or too-large `k`, info without a threshold.
On 2.14.x, compute pass@k from repeated runs (`run_evals.py --runs N`, then
`pass_at_k.py`).
2.15.0 (`b64b540c1`) also prints each entry's mean over the set's cases under the
set's counts (`pass_rate: 0.75 (mean over 2 cases)`), report-only, not persisted as a set-level field (`/adk:eval-analyze` `reliability.md`).

2.14.0 also ships `google.adk.tools.tool_args_matcher` (`ToolArgsMatcher` with
`default_matcher`, `per_arg_matchers`, `allow_extra_args`; matchers `exact`,
`casefold`, `numeric` with a `tolerance`, `contains`, `ignore` and an LLM
`semantic` one). Only `EnvironmentSimulation` injection configs use it
(`args_matcher`, which needs `match_args`; `/adk:eval-simulation`); no 2.14.x
criterion does, so `tool_trajectory_avg_score` still compares arguments exactly;
2.15.0 adds `tool_parameter_match` (`04ba41209`), which scores arguments with it.
Its `semantic` matcher, left on its default thinking config, sends
`thinking_level=LOW` to a Gemini 4 model instead of the 512-token budget
(`fa7b20458`, 2.15.0), and from 2.17.1 to the unnumbered `-latest` aliases too (`8921b94f3`;
through 2.17.0 they get the budget: `SIM035`, info); other models keep the budget, a config you set is untouched. Four scores
change in 2.14.0 without a shape change (`token_usage_v1`, `response_match_score`,
`final_response_match_v2`, the multi-turn trajectory judge), and an unanswered
rubric leaves its sample unscored (`d1f2add4f`): `metric-catalog.md`.

---

Sources: `adk-python: evaluation/eval_config.py` (the
`Threshold | BaseCriterion` union, and `get_eval_metrics_from_config`, which on
2.10+ appends the four efficiency metrics with no threshold),
`evaluation/_efficiency_evaluators.py` (`_reject_threshold`),
`evaluation/eval_metrics.py`
(`BaseCriterion` and its subclasses, `extra="allow"`),
`evaluation/llm_as_judge.py` and `evaluation/hallucinations_v1.py`
(`criterion_type.model_validate(...)`, the subclass re-validation),
`evaluation/eval_rubrics.py`, `evaluation/custom_metric_evaluator.py`,
`evaluation/rubric_based_evaluator.py`; `ToolParameterMatchCriterion` and
`evaluation/_tool_parameter_match_evaluator.py` read at main `efc7717bf` (`04ba41209`, in 2.15.0; registry measured on the 2.15.0 wheel); `SemanticArgMatcher._request_config` (`fa7b20458`) read at `802db43ab`; `MultiRunConfig`, `parallelism` and
`tools/tool_args_matcher/` read and measured on the 2.14.0 wheel (tag `93814c347`;
`7f3517e43`, `e9e8f6156`, `ed76f94`; no module under `evaluation/` imports the matcher),
the 2.13.0 drop measured on 2.9.2 and 2.13.0; `PassKMultiRunCriterion` on main
`efc7717bf` (`5c7a8297e`, `c44adfd68`, in 2.15.0), the default summary measured on the 2.15.0 wheel;
`adk-python: docs/guides/evaluation/eval_config/index.md` at `efc7717bf` (pass@k and
pass^k, "ignore these keys for now");
`adk-docs: docs/evaluate/criteria.md`, `docs/evaluate/custom_metrics.md`.
Judge-label parsing: `evaluation/final_response_match_v2.py` (`f9c5331fb`, in 2.16.0), measured on the 2.15.1 and 2.16.0 wheels.
The `gemini-2.5-flash` judgement is this plugin's policy, from
`adk-recipes: AGENTS.md`. `min_over_runs` on an efficiency metric: `evaluation/_eval_case_result_multi_run_aggregator.py` and `_efficiency_evaluators.py`, three `token_usage_v1` runs measured on 2.16.1 (the lowest kept) and main `ca937f769` (`5d9f3dfc2`, the highest; in tag `v2.17.0`). The matcher's thinking config for `gemini-flash-latest` measured on 2.16.1, 2.17.0 (budget 512) and 2.17.1 (`LOW`).
