# Custom metrics

A custom metric is a Python function ADK calls instead of one of its own
evaluators. It is the right tool for a **deterministic business invariant** the
catalog cannot express, and the wrong tool for almost everything else.

## When it is the right answer

Reach for one when all three hold:

1. The check is **objective** — two people reading the same trace agree on the
   answer, so a judge is overkill and would only add variance.
2. It is **not already a metric**. Trajectory, exact and fuzzy response match,
   rubric judgement, groundedness and safety are covered; check the catalog
   first.
3. It is about **this agent's domain**, not about agents in general. "The
   submitted claim id equals the one in the user's message" is a real invariant;
   "the answer is good" is a rubric.

Do **not** write a custom metric that calls a model: it is a judge with no
sampling, no rubric and no check against human judgement, and it drifts unseen.
If judgement is needed, use `rubric_based_*` and write the rubric.

## The call contract

ADK resolves `custom_function_path` with `importlib.import_module` and calls the
result with four positional arguments:

```python
def my_metric(
    eval_metric: EvalMetric,
    actual_invocations: list[Invocation],
    expected_invocations: Optional[list[Invocation]] = None,
    conversation_scenario: Optional[ConversationScenario] = None,
) -> EvaluationResult:
```

| Argument | What it holds |
|---|---|
| `eval_metric` | the metric as configured — see the threshold gotcha below |
| `actual_invocations` | what the agent did, one entry per turn; `intermediate_data` is an `InvocationEvents`, which has no `.tool_responses` (read it with `get_all_tool_responses`, below) |
| `expected_invocations` | the golden trace, or `None` for a scenario case |
| `conversation_scenario` | the scenario, for user-simulation cases |

The return may be an `EvaluationResult` **or** an awaitable of one:
`_CustomMetricEvaluator` checks `inspect.isawaitable` and awaits it, so an
`async def` works with no extra registration. **New in 2.15.0**
(`67b217d00`): a sync function runs in `asyncio.to_thread`, several at once up to
`parallelism`, with no running event loop, so it must not touch shared mutable
state or call `asyncio.get_running_loop()`.

## The threshold gotcha

```python
eval_metric = self._eval_metric.model_copy(deep=True)
eval_metric.threshold = None          # <- before your function is called
eval_result = self._metric_function(eval_metric, ...)
```

`eval_metric.threshold` is **always `None`** inside a custom metric. The
configured number is on the criterion:

```python
threshold = eval_metric.criterion.threshold
```

Code that reads `eval_metric.threshold` either raises on the comparison or,
worse, treats every case as passing. Always go through `criterion`, and fall
back to a module-level default when the config named the metric without one.

## The return shape

```python
EvaluationResult(
    overall_score=0.75,
    overall_eval_status=EvalStatus.PASSED,
    per_invocation_results=[
        PerInvocationResult(
            actual_invocation=...,
            expected_invocation=...,
            score=1.0,
            eval_status=EvalStatus.PASSED,
        ),
        ...
    ],
)
```

`EvalStatus` is `PASSED = 1`, `FAILED = 2`, `NOT_EVALUATED = 3`.

- **Emit one `PerInvocationResult` per invocation.** Without them the result
  file can say the case failed but not which turn.
- **Return `NOT_EVALUATED` when there is nothing to score**, rather than 0.0.
  A case the metric could not judge and a case the agent failed are different
  facts; collapsing them is how a suite that stopped working looks green. This
  plugin's scripts separate the two, but only if the metric tells the truth.

## Registration

Two entries, one in each top-level key: `criteria` decides that the metric runs
and with what threshold, `custom_metrics` says where its function lives.

```json
{
  "criteria": {
    "claim_id_matches_request": 1.0
  },
  "custom_metrics": {
    "claim_id_matches_request": {
      "code_config": {"name": "app.metrics.claim_id_matches_request"},
      "description": "The submitted claim id is the one the user gave."
    }
  }
}
```

`code_config.name` is split at its last dot and imported, so the module part must
import from wherever the evaluation runs. Put the module **inside the agent
package** (`app/metrics.py` → `app.metrics`); a module at the project root only
imports when the working directory happens to be right, which CI will eventually
get wrong. `validate_config.py` resolves the path (CFG055) and says so when it
cannot.

**The old shape fails late.** A `custom_function_path` key inside the `criteria`
entry is accepted (criteria allow extra keys) and ignored, so the run then fails
with "not found in registry" (2.9.2 and 2.11.0). `gen_custom_metric.py` prints the
two-entry snippet and keeps it in the module as `CONFIG_SNIPPET`.

For more than a one-line description, `metric_info` takes a whole `MetricInfo`.
Its value range sits **inside** `metric_value_info.interval`:

```json
"metric_info": {
  "metric_name": "claim_id_matches_request",
  "description": "The submitted claim id is the one the user gave.",
  "metric_value_info": {"interval": {"min_value": 0.0, "max_value": 1.0}}
}
```

Without `metric_info` ADK assumes a 0–1 range. `MetricInfo`, `MetricValueInfo`
and `Interval` forbid unknown keys, so `min_value` at the top of `metric_info`
fails loudly; a key spelled `metric` is not a field of `CustomMetricConfig` and is
dropped, leaving default info. `validate_config.py` catches both: `CFG057` (warn,
an unrecognized key, pointing at `metric_info.metric_value_info.interval`) and
`CFG058` (error, no `metric_name` or `metric_value_info`, or non-numeric bounds).

## Trajectory precision and recall

`tool_trajectory_avg_score` answers one question per invocation with a 1 or a 0,
and its three match types differ only in what they forgive:

| Built-in | Extra calls | Missing calls | Order |
|---|---|---|---|
| `EXACT` | fail | fail | must match |
| `IN_ORDER` | allowed | fail | must match |
| `ANY_ORDER` | allowed | fail | ignored |

Two things none of them can say: **"no extra calls, in any order"**, and **"how
much of the expected work was done"**. Precision and recall say both:

- **precision** = matched calls / actual calls — falls when the agent does
  something nobody asked for. At threshold 1.0 it is a deterministic restraint
  check.
- **recall** = matched calls / expected calls — falls when the agent skips
  expected work, and gives partial credit for a long trajectory that was mostly
  right.

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/gen_custom_metric.py --name trajectory_precision \
    --out app/metrics_precision.py --kind trajectory-precision [--with-args]
```

`--kind trajectory-precision` and `--kind trajectory-recall` write the metric with
one `PerInvocationResult` per turn. Calls match as a **multiset**, order ignored,
by name (and arguments with `--with-args`); a turn with no expected trajectory (a
user-simulation turn) is `NOT_EVALUATED`. The generator prints both config entries.

When to prefer them:

| Need | Use |
|---|---|
| the pipeline order is the rule | `tool_trajectory_avg_score` `EXACT` or `IN_ORDER` |
| no unrequested side effects, order irrelevant | precision at 1.0 (plus recall at 1.0 for "exactly these, any order") |
| long or exploratory trajectories, where all-or-nothing hides progress | recall with a threshold below 1.0, nightly |

They are computation-level metrics: free, deterministic, fit for the PR tier,
and a complement to `tool_trajectory_avg_score`, which stays where order matters.

## Comparing what a tool returned: result sets

When a tool's arguments are free text (a SQL query, a search expression), two correct answers rarely match character for character: exact-match trajectory arguments fail valid rewrites, and `response_match_score` (ROUGE-1) penalises a correct summary worded differently. Google's NL2SQL write-up (Chakraborty, below) splits the job in three: `tool_trajectory_avg_score` with `ignore_args: true` for whether the right tools ran in the right order (`metric-catalog.md`), a deterministic custom metric over what the query **returned**, and a rubric judge for the prose answer only. The middle layer, built from `gen_custom_metric.py --kind sync`:

- **Read results with `get_all_tool_responses(invocation.intermediate_data)`** (`google.adk.evaluation.eval_case`, present on 2.9.2). It returns `FunctionResponse`s (`.name`, `.response` dict) for actual (`InvocationEvents`) and expected (`IntermediateData`) invocations alike, `[]` for none; from 2.15.0 it leaves out `adk_request_confirmation` and `adk_request_credential` responses. `get_all_tool_calls_with_responses` pairs each call with its result.
- **Compare the named tool's last result** in the actual and expected invocation; `NOT_EVALUATED` when the expected one has none.
- **Normalise what legitimately varies**: column aliases, column order, float precision (round to a fixed scale). Keep identifiers that only look numeric, such as leading-zero codes and 64-bit ids, as strings: a float cast turns `00123` into 123 and merges ids above 2**53.
- **Row order counts only when the question asks for a ranking** ("top five", "sorted by"); otherwise compare rows as a multiset. Decide per case, not for the whole suite.
- **Extra columns**: an `allow_superset`-style switch in the metric module lets a result with the expected columns plus others pass; keep it off where the column list is the specification.
- **The fixture decides whether a pass means anything**: several rows with distinct values, so a wrong filter or join returns a different set (`/adk:eval-create` `trap-mocks.md`). Google's open-source Prism tool for Conversational Analytics agents (Grinevskaja and Meyers, below; not ADK) checks the same two layers, the generated query's structure and the returned rows and row count, and keeps a judge for the nuance that neither catches.

Register it as above. With the module at the project root rather than in the agent package, the write-up's route is `PYTHONPATH=. adk eval <agent> <evalset> --config_file_path eval_config.json`; the in-package module stays the sturdier choice. Before the first paid run, give it a do-nothing run, which must score 0, and a reference run, which must score 1 (`/adk:eval-review` `quality-review.md`).

## One sub-agent, several checks

Use the simplest grader per check (Melnyk and Sood, below): code for a rule visible
in the trace, a fixed yes/no rubric for a judgement that applies to every session,
and a judge that first extracts each conversation's goals only when they differ.

- **Scope it to one sub-agent.** Every `InvocationEvent` in
  `invocation.intermediate_data.invocation_events` carries `author`, the agent
  that produced it: keep the user's turns, the hand-offs and that sub-agent's
  events, so a failure is charged to the agent that caused it.
- **Combine in code, not in a judge.** Weights and must-pass rules (any must-pass
  check failing fails the case) computed in the metric are stable between runs.
  Keep each check's own result as well: fixing one bug can expose another, and a
  blended score hides which one moved.

## Optional: a `MetricInfo` provider function

A function named `<metric>_metric_info()` returning a `MetricInfo` (name, one-line description, `metric_value_info` interval) makes the metric legible in the dev UI and in metric listings; ADK scores the metric without one.

**`requires_threshold` (2.10+)**, a `MetricInfo` field, defaults to `True`; only
ADK's four efficiency metrics set it `False` (a value with an `INFORMATIONAL`
status, no verdict). A custom metric decides from `criterion.threshold`, so leave
the default alone.

## Cost and tier

A custom metric is deterministic, so it costs nothing and belongs in the
**pull-request tier**: the check runs on every change instead of nightly, and its rule stays fixed between runs, which makes it the before/after instrument beside adaptive judges (`/adk:eval-analyze` `improvement-loop.md`).

Sources: `adk-python/src/google/adk/evaluation/custom_metric_evaluator.py`
(the call signature, the awaitable handling, and the `threshold = None` line);
`adk-python/src/google/adk/evaluation/evaluator.py` (`EvaluationResult`,
`PerInvocationResult`, `EvalStatus`);
`custom_metric_evaluator.py` at main `efc7717bf` (`asyncio.to_thread`, `67b217d00`, in 2.15.0);
`adk-python/src/google/adk/evaluation/eval_metrics.py` (`EvalMetric`,
`BaseCriterion`, `MetricInfo`, `MetricValueInfo`, `Interval`);
`adk-python/src/google/adk/evaluation/eval_config.py` (`CustomMetricConfig`:
`code_config`, `metric_info`, `description`, identical on 2.9.2 and 2.11.0) and
`docs/guides/evaluation/eval_config/index.md` (the `metric_value_info.interval`
shape, main);
`adk-docs/docs/evaluate/custom_metrics.md`. Verified against live ADK 2.9.2 and
2.10.0 installs by driving a generated metric through `_CustomMetricEvaluator`;
the `custom_metrics` shape validated on 2.11.0. The precision/recall framing for
trajectories is from Vlad Kolesnikov, "From 'vibe checks' to continuous
evaluation: engineering reliable AI agents", Google Cloud blog, 2026-02-28,
https://cloud.google.com/blog/topics/developers-practitioners/from-vibe-checks-to-continuous-evaluation-engineering-reliable-ai-agents.
Graders per check, sub-agent scope, combining in code: Dima Melnyk and Naveksha Sood, "Tuning evaluation metrics to your agent's domain", Google Developers Blog, 2026-12-14, https://developers.googleblog.com/tuning-evaluation-metrics-to-your-agents-domain/ (its metrics run in the Agent Platform evaluation service; paraphrased, no phrase quoted, no figures reproduced); `InvocationEvent.author`: `evaluation/eval_case.py` at tag `v2.16.1`. The result-set pattern is from Rupjit Chakraborty, "Designing Custom Evaluation Metrics in ADK for NL2SQL Data Agents", Google Cloud Blog, 2026-12-01, https://cloud.google.com/blog/topics/developers-practitioners/designing-custom-evaluation-metrics-in-adk-for-nl2sql-data-agents (paraphrased; no code or figures reproduced); `get_all_tool_responses` and the `InvocationEvents` shape: `evaluation/eval_case.py` (`5a485b01c`; confirmation filtering `825a3747e`, 2.15.0), measured on 2.9.2 and 2.15.1.
Query and row assertions: Kate Grinevskaja and Phil Meyers, "How to run evals for Conversational Analytics agents", Google Cloud Blog, 2026-04-11, https://cloud.google.com/blog/products/ai-machine-learning/run-evals-for-conversational-analytics-agents-using-prism (about Prism, no ADK content; paraphrased, no phrase quoted). Grader self-check: Melnyk, Tang and Zheng, "Evaluating sandbox agents with Harbor on Gemini platform", Google Developers Blog, 2026-12-16, https://developers.googleblog.com/evaluating-sandbox-agents-with-harbor-on-gemini-platform/ (paraphrased).
Background reading: the LinkedIn Learning course "Evaluating AI Agents with Google ADK", for the criteria methodology these metrics extend.
