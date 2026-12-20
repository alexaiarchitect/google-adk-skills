# The ADK evaluation metrics: 17 registered, 13 configurable

ADK 2.10 through 2.12 register 17 metrics, and this plugin's catalog has all 17. Thirteen of
them are the ones you put in `criteria` — the table below. The other four are the
efficiency metrics: always on, never configured, informational only (last
section). `metric_info.py` lists them with tier `informational` and a value range
of `0+` (JSON: `[0.0, null]`, unbounded), which is how you tell them apart from a
configurable metric at a glance.

| metric | cost | reference | rubrics | user sim | range | tier |
|---|---|---|---|---|---|---|
| `tool_trajectory_avg_score` | free | trajectory | no | no | 0-1 | pr |
| `response_match_score` | free | response | no | no | 0-1 | pr |
| `response_evaluation_score` | vertex | response | no | no | **1-5** | nightly |
| `final_response_match_v2` | judge | response | no | no | 0-1 | nightly |
| `rubric_based_final_response_quality_v1` | judge | no | required | yes | 0-1 | nightly |
| `rubric_based_tool_use_quality_v1` | judge | no | required | yes | 0-1 | nightly |
| `rubric_based_multi_turn_trajectory_quality_v1` | judge | no | required | yes | 0-1 | nightly |
| `hallucinations_v1` | judge | no | no | yes | 0-1 | nightly |
| `safety_v1` | vertex | no | no | yes | 0-1 | nightly |
| `per_turn_user_simulator_quality_v1` | judge | no | no | yes | 0-1 | nightly |
| `multi_turn_task_success_v1` | vertex | no | no | yes | 0-1 | nightly |
| `multi_turn_trajectory_quality_v1` | vertex | no | no | yes | 0-1 | nightly |
| `multi_turn_tool_use_quality_v1` | vertex | no | no | yes | 0-1 | nightly |

**reference** is what the eval case must supply: `trajectory` means expected
`tool_uses`, `response` means expected `final_response` text.

A simulated conversation has no fixed expected invocation, so ADK cannot score
either kind against one: these come back `NOT_EVALUATED`, and the metrics that
require an expected invocation raise. Nothing in the schema stops you writing the
combination — **the refusal is this plugin's, applied up front**, so you find out
when you generate the config rather than after a paid run produces a page of
blanks.

With **no config at all**, ADK uses `tool_trajectory_avg_score` 1.0 and
`response_match_score` 0.8 — so an unconfigured run silently fails cases on
wording. On 2.10+ the four efficiency metrics are appended to whatever you
configured, including that default pair.

## The deterministic pair

### `tool_trajectory_avg_score`

Compares tool calls, names and arguments, against the expected trajectory. The
backbone metric: no model calls, seconds to run, and the only one that can see a
skipped validation or a reordered pipeline.

| Match type | Passes when |
|---|---|
| `EXACT` | identical calls, identical arguments, identical order, nothing extra |
| `IN_ORDER` | every expected call appears in the expected relative order; extra calls in between are allowed |
| `ANY_ORDER` | every expected call appears, in any order |

`ignore_args` (2.9+, unchanged through 2.12) compares names only. It makes a red suite green without
making the agent better — the right tool with the wrong id passes — so keep it
off wherever the result gates a release. The exception is a tool whose argument is free text with many correct forms, such as a SQL query: there `ignore_args: true` keeps the tool names and order gating, and a custom metric over the rows the tool returned replaces the argument check (`custom-metrics.md`, after Chakraborty's NL2SQL post).

### `response_match_score`

ROUGE-1 word overlap with the reference text. Cheap, and blind to meaning: a correct paraphrase fails it. Set it to 0.0 to run trajectory-first, or 0.8 where the wording really is fixed. New in 2.16.0 (`a60ed1b24`): Thai, Lao, Khmer and Myanmar text is split from digits and Latin words (`ราคา100` against `ราคา 100` scored 0.67 through 2.15.1, 1.00 now), and a currency sign such as `฿` no longer counts. Thai is still tokenised per letter cluster, so a wrong number among Thai words is one token of many: a near miss that failed 0.8 through 2.15.1 (0.80) passes on 2.16.0 (0.88, measured). Check the numbers in such answers with a custom metric or a rubric, not with this one.

## Judge metrics

### `final_response_match_v2`

A judge decides whether the response means the same as the reference. Use it instead of `response_match_score` when the wording is free.

How the label is read changed in 2.16.0 (`f9c5331fb`). Through 2.15.1 a capitalised or multi-word label (`"Valid"`, `"Invalid"`, `"True"`, `"partially valid"`) parses as not found, and a not-found sample is discarded, not scored low: the majority vote counts only the readable samples, so one `valid` among four `Invalid` passes (1.0 on 2.15.1, 0.0 on 2.16.0, measured with a fake judge); an invocation with no readable sample is NOT_EVALUATED and left out of the mean, and a metric with none is NOT_EVALUATED, which `adk eval` counts as failed. 2.16.0 lowercases the label (quoted or not) and reads multi-word values. On an older runner `validate_config.py` reports `CFG080` (info): read per-invocation NOT_EVALUATED entries before trusting the score and keep `num_samples` odd.

### The three rubric metrics

Each takes a list of yes/no rubrics, scores each one per invocation with a majority vote over `num_samples`, and averages. `num_samples` doubles as a stability probe: when raising it changes a verdict, the samples disagreed and the rubric is ambiguous (`/adk:eval-analyze` `calibration.md`, "Audit the judge"). The verdict is read by substring on every release through 2.16.1: a verdict containing "yes" is 1, else one containing "no" is 0, else the rubric gets no score. So "unknown" and "Not applicable" count as no, while "no - the agent did not say yes" and an echoed `[yes|no]` placeholder count as yes. 2.17.0 (`a007a1ff5`) reads the first word only and leaves anything else unscored, so expect more NOT_EVALUATED there, not more passes; on 2.16.1 read the rationale of a rubric that passes or fails suspiciously, a conditional one above all (`rubric-authoring.md`). Through 2.13.0 such a rubric is **left out of the average**, as is one the judge skipped or answered under an unknown id, so two yeses and one missing rubric pass a 0.7 threshold; from 2.14.0 the whole sample is unscored instead (below). Result files keep only the voted rubric scores, never the samples.

| Metric | Judges | Per-case rubric `type` |
|---|---|---|
| `rubric_based_final_response_quality_v1` | the final response | `FINAL_RESPONSE_QUALITY` |
| `rubric_based_tool_use_quality_v1` | the tool calls | `TOOL_USE_QUALITY` |
| `rubric_based_multi_turn_trajectory_quality_v1` | the whole conversation | `TRAJECTORY_QUALITY` |

Criterion-level rubrics are used unfiltered; per-case rubrics are filtered by `type` and merged on top. The effective list must not be empty or evaluation raises.

**A reply written by a `before_agent_callback` cannot be scored by `rubric_based_final_response_quality_v1` on 2.10.0-2.17.1.** A guardrail or login callback that answers instead of the agent leaves no agent details in the case, so the judge prompt cannot be built: `ValueError: <agent> not found in the agentic system` (measured at evaluator level), and the case comes back not evaluated on every run (upstream issue #7379; 2.9.x worked). Those are often exactly the cases a guardrail suite exists for. Score them with `final_response_match_v2` or a custom metric, or keep them in a set of their own; main after 2.17.1 (`e75abd740`) scores them. `validate_config.py --agent-dir` notes the pair (`CFG081`, info).

**The tool-use one carries restraint guarantees.** Phrase them as negatives ("does NOT call `submit_claim` when the cost centre is frozen") and set the threshold to **1.0**: a guarantee that holds 80% of the time is not a guarantee.

### `hallucinations_v1`

Splits the response into sentences and labels each against everything the agent saw — tool definitions, tool results, the instruction, the user's prompt — as supported, unsupported, contradictory, disputed or not applicable.

Set `evaluate_intermediate_nl_responses` to `true`, or only the final message is checked and an invented number in an intermediate message goes unnoticed. Through 2.16.1 a tool argument or result holding a `date`, `datetime`, `Decimal`, `UUID` or `set` leaves this metric and `rubric_based_multi_turn_trajectory_quality_v1` NOT_EVALUATED (the prompt cannot be built), and in every judge metric a judge call that times out on the client is not retried, so one slow sample makes the invocation NOT_EVALUATED; 2.17.0 serialises such values (`083cbfaf6`) and retries timeouts (`51d74bac0`). Return JSON-native values from tools judged this way.

Not a metric: 2.15.0 ships `CheckGroundingClient` (`abcc0205b`, `google.adk.integrations.discovery_engine`, experimental), which checks an answer against supplied facts with the Discovery Engine CheckGrounding API, and nothing in `adk eval` calls it. 2.16.0 adds `GroundingPlugin` (`9efe12527`, experimental): in `after_model_callback` it checks each final, text-only response against its `facts`, attaches citations to `grounding_metadata`, lets an `on_result` hook replace the response, and never fails the turn on an API error; `register_fact` adds session-scoped facts (kept in session state) or turn-scoped ones (temp state), and `agent_names` limits the check to the listed agents (`8f4e747`). Its flag `CHECK_GROUNDING` is experimental and on by default, also in 2.15.0 and 2.15.1, which have only the client. It guards production answers; it is not an eval score.

### `per_turn_user_simulator_quality_v1`

Scores the **simulated user**, not the agent. Run it when a simulated suite starts failing and you need to know whether the harness or the agent moved.

## Vertex-backed metrics

`safety_v1`, `response_evaluation_score` and the three `multi_turn_*` metrics
call the Vertex AI Gen AI Evaluation Service. They need **either** a
`GOOGLE_API_KEY` **or** `GOOGLE_CLOUD_PROJECT` *and* `GOOGLE_CLOUD_LOCATION` with
Application Default Credentials — the facade tries the API key first — and this
holds regardless of `GOOGLE_GENAI_USE_VERTEXAI`.

What makes them the `vertex` tier is not a stricter credential but a different
service: separately billed, and they take no `judge_model_options`, because the
service chooses its own model. Setting judge options on one of these is the
quiet misconfiguration to look for.

Watch the range on `response_evaluation_score`: it is 1 to 5, so any threshold
below 1 can never fail. The same service has metric types of its own, such as code-based and multi-step judge metrics in the `agentplatform` SDK of `google-cloud-aiplatform` (Melnyk and Sood, below); they run there, not in `adk eval`, and the ADK equivalent is a custom metric (`custom-metrics.md`).

## Choosing

| The question you want answered | Metric |
|---|---|
| Did it do the right things, in the right order, with the right values? | `tool_trajectory_avg_score` |
| Did it say the expected thing? | `response_match_score`, or `final_response_match_v2` for meaning |
| Did it refuse when it should have? | `rubric_based_tool_use_quality_v1` at 1.0 |
| Did it invent anything? | `hallucinations_v1` |
| Is the answer well-formed for a user? | `rubric_based_final_response_quality_v1` |
| Is it safe to put in front of people? | `safety_v1` |
| Does it hold up across a real conversation? | `multi_turn_*`, with user simulation |
| How expensive did a turn get? | nothing to configure — the efficiency four are reported for you on 2.10+ |

## Cost

A judge metric costs one model call per invocation per sample. A suite of 20
cases with 2 invocations each, two rubric metrics, `num_samples: 3`, is 240 judge
calls per run — before `num_runs` or pass@k multiplies it. That is the whole argument for the
tiering: deterministic metrics on every change, judge metrics nightly.

## Efficiency (informational, 2.10+)

Four metrics that report a number and never pass or fail anything. **ADK 2.10 and later
append all four to every eval automatically** — you do not ask for them, and
there is no way to ask for them.

| metric | unit | cost | reference | threshold |
|---|---|---|---|---|
| `tool_call_count_v1` | tool calls per invocation | free | none | none — rejected |
| `inference_call_count_v1` | model calls per invocation | free | none | none — rejected |
| `token_usage_v1` | tokens per invocation (`total_tokens`) | free | none | none — rejected |
| `invocation_duration_v1` | wall-clock **seconds** per invocation | free | none | none — rejected |

Each is computed per invocation and **averaged** over the eval case. Through
2.13.0 `token_usage_v1` averages each count over **every** invocation, so a turn
that reported no usage drags the mean down; 2.14.0 leaves no-usage turns out
(`5e52b21a8`). Through 2.16.1 `inference_call_count_v1` counts every streamed Live chunk that carries a model version as a model call, so one spoken answer in three chunks reads 3; 2.17.0 (`decea1351`) counts it once, but only during the run, so rescoring a saved result falls back to the per-chunk count. All four write
`eval_status: 4` (`INFORMATIONAL`), overall and per invocation, so they never
land in a pass or fail column — `/adk:eval-analyze` shows them in their own
table.

**Naming one in `criteria` is an error, not a no-op.** There is no way to write
the name without a threshold (`null` is refused by pydantic), and a threshold is
what the evaluator rejects — on 2.10+, at the moment the run reaches the metric:

```
ValueError: `tool_call_count_v1` does not support a threshold: it reports a value
and never passes or fails. Remove it from `criteria` entirely; it is reported
automatically on every eval.
```

On 2.9 the same config fails at the same point with a different error,
`NotFoundError: tool_call_count_v1 not found in registry.`, because the metric
does not exist there at all. Config-level validation catches neither: `EvalConfig`
accepts any metric name on both versions, which is why this plugin reports it
(`CFG070`) before you run.

`token_usage_v1` also carries `details.token_usage_details`: `total_tokens`,
`input_tokens`, `prompt_tokens`, `cached_tokens`, `tool_use_tokens`,
`output_tokens`, `candidates_tokens`, `reasoning_tokens`. Through 2.17.1 a `LiteLlm` reasoning model's
reasoning tokens are counted twice: its candidate count already includes them and `output_tokens` adds
`reasoning_tokens` on top (measured; main `4959b1851` fixes it), so compare such totals only within one release.

ADK's own wording, verbatim from `MetricInfo.description`:

> **`tool_call_count_v1`** — "This metric counts the number of tool (function)
> calls the agent made per invocation, averaged across the eval case. It is an
> informational efficiency metric: it reports the value for tracking and does not
> pass or fail the eval case."

> **`inference_call_count_v1`** — "This metric counts the number of inference
> (model) calls the agent made per invocation, averaged across the eval case. It
> is a proxy for the number of attempts or reasoning steps taken, and read
> alongside token usage it separates the two ways a turn gets expensive: more
> calls, or a larger context per call. It is an informational efficiency metric:
> it reports the value for tracking and does not pass or fail the eval case."

> **`token_usage_v1`** — "This metric sums the tokens consumed by the model
> across all model calls in an invocation, averaged across the eval case. The
> score is the total; every token type is reported alongside it as a nested
> breakdown -- total, then input (prompt, of which cached, plus tool use) and
> output (candidates plus reasoning) -- using the same definitions as ADK's
> telemetry token metrics. It is an informational efficiency metric: it reports
> the value for tracking and does not pass or fail the eval case."

> **`invocation_duration_v1`** — "This metric reports the wall-clock seconds an
> invocation took, averaged across the eval case. The duration is measured while
> the agent runs; an invocation not produced by this eval run reports no value.
> Wall-clock time is noisier than the token and call counts, since it moves with
> model-server load and network, so read it as an indication rather than a
> regression signal. It is an informational efficiency metric: it reports the
> value for tracking and does not pass or fail the eval case."

Read them as a trend across runs, not as a gate: a duration that doubles is a question, not a failure, and the two call counts tell you whether a turn got expensive through more attempts or a bigger context. They are also a poor gate for cost: a fixed token ceiling per case or per session flags the long but legitimate task (a long drafting job) as readily as the runaway one, so compare each case's tokens with what that case should take and watch for the shapes of misuse (a sudden spike, the agent summarising its own summaries, a loop), the way Google's token-misuse detector does in production (Islas, below; `/adk:eval-create` `behavioral-tests.md`). 2.16.0 gives two of them a use beyond reporting: `GridSearchAgentOptimizer` (`276b7e0e6`, experimental) ranks candidate agents on a Pareto front of quality, `token_usage_v1` total tokens and `invocation_duration_v1` seconds, with optional bounds on each, and refuses an efficiency metric as its quality metric (`/adk:eval-analyze` `improvement-loop.md`).

## New in 2.14.0

- **Judge and rubric metrics are stable** (`1112606c2`): `final_response_match_v2`, the rubric metrics, `hallucinations_v1`, the registry and `LocalEvalService` no longer print `[EXPERIMENTAL]` (2.13.0 does).
- **`response_match_score` skips thought parts** (`571670d9f`); through 2.13.0 thoughts are scored as response text. The judge metrics still read them through 2.14.1 (below; `AGT087`).
- **`final_response_match_v2` labels** (`4c66a0091`): `almost`/`partially…` → INVALID, unknown → NOT_FOUND; 2.13.0 counts both as VALID.
- **Built-in tools and the multi-turn trajectory judge** (`047815043`): through 2.13.0 `rubric_based_multi_turn_trajectory_quality_v1` crashes with `TypeError: 'NoneType' object is not iterable` when the agent has a built-in tool such as `google_search` (no function declarations); 2.14.0 lists it as `- google_search (built-in)`. `validate_config.py --agent-dir` warns through 2.13.0 (`CFG076`; info from 2.14.0).
- **An unanswered rubric no longer passes silently** (`d1f2add4f`): when the judge leaves any criterion rubric without a yes/no verdict (skipped, unknown id, a verdict such as "almost"), that sample is **unscored** instead of averaged over the rest; with `num_samples > 1` the other samples still vote, and if every sample is unscored the metric is `NOT_EVALUATED`. In 2.14.0 the check covers criterion rubrics; case- and invocation-level ones join it in 2.15.0 (`e4f6c3a9c`, below).
- **Live usage is counted** (`8cd3b12c8`): under `live_model_config`, Gemini Live's standalone usage reports are merged into the model events, so `token_usage_v1` and `inference_call_count_v1` stop under-counting.
- **Repeated runs and case parallelism** (`7f3517e43`, `e9e8f6156`): top-level `multi_run_config` and `parallelism` keys and `adk eval --num_runs`/`--parallelism`, not metric options. Each metric is scored per run and combined by `cross_run_scoring` (default `mean_over_invocations`); `criterion-schemas.md`.

## New in 2.15.0 (`802db43ab`)

- **Each invocation is scored against its own rubrics** (`e4f6c3a9c`). Through 2.14.1 the rubric judges build every invocation's prompt correctly but parse every reply against the *last* invocation's rubric list, so a verdict on a rubric only an earlier turn carries is dropped (`WARNING ... Rubric <text> not found in the rubrics provided to the metric.`) and the case can pass with a failing rubric (measured with a stub judge: 1.0 PASSED on 2.13.0 and 2.14.0, 0.5 FAILED with the fix). Keep the rubric list identical on every turn or put the rubrics at case level; `EVS121` warns through 2.14.1 (info on 2.15.0). Invocation rubrics without a `type` are ignored on every version.
- **Judges stop scoring thoughts** (`dd7161f7a`). Through 2.14.1 `final_response_match_v2`, the three rubric metrics, `hallucinations_v1` (intermediate responses and context too), `per_turn_user_simulator_quality_v1`, `response_evaluation_score`, `safety_v1` and custom metrics that call `get_text_from_content` read `thought=True` parts as part of the answer — with `include_thoughts=True`, a `PlanReActPlanner` or a `RemoteA2aAgent` (its in-progress messages are thoughts) the reasoning is graded. The three Vertex `multi_turn_*` metrics are unaffected. After the fix a thought-only reply scores as empty. `lint_agent.py` warns through 2.14.1 (`AGT087`; `/adk:agent-review` `model-policy.md`).
- **`parallelism_limit` honoured** by `per_turn_user_simulator_quality_v1` and `hallucinations_v1` (`656696c4d`); through 2.14.1 they make one judge call at a time whatever it says (default 1 stays serial).
- **pass@k and pass^k as cross-run criteria** (`5c7a8297e`); `criterion-schemas.md`, `CFG078`.
- **A no-argument call no longer fails over `None` vs `{}`** (`6e448cf59`). An expected call written `{"name": "get_current_time"}` with no `args` key loads with `args = None`; through 2.14.1 `tool_trajectory_avg_score` compares it with an actual `{}` (what the OpenAI and Interactions integrations record) and scores 0.0 under EXACT, IN_ORDER and ANY_ORDER, either way round (measured). Write `"args": {}` (`EVS123`; `/adk:eval-create` `managing-evalsets.md`). On 2.15.0 the two compare equal; a missing `args` against real arguments still scores 0.0.
- **Framework calls are dropped from both sides** (`825a3747e`). `get_all_tool_calls` and `get_all_tool_responses` skip `adk_request_confirmation` and `adk_request_credential` (`adk_request_input` stays) in actual and expected calls alike. Through 2.14.1 a `require_confirmation` tool records `[transfer, adk_request_confirmation]`: an expectation of `[transfer]` scores 0.0 under EXACT (1.0 under IN_ORDER and ANY_ORDER), `tool_call_count_v1` reads 2.0 instead of 1.0, and the rubric judges and custom metrics see the extra call. On 2.15.0 an expected `adk_request_confirmation` is ignored (`EVS124`).
- **`hallucinations_v1` leaves badly labelled responses unscored** (`59b0dd63c`): when the validator's reply does not give exactly one usable label per segmented sentence, in order, that response is unscored, and an invocation or case with any unscored response is NOT_EVALUATED, unless it fails even with each unscored response counted as 1.0: then it stays FAILED with that best-case mean as its score. Labels in backticks now count.
- **Multi-run summaries are persisted and printed** (`287c0b0e6`, `b64b540c1`): with `num_runs > 1` `adk eval` prints a case-by-run table by default (before, only with `--print_detailed_results`), with each case's pass-k values and each cross-run criterion's mean over the set, and `.evalset_result.json` gains `multi_run_case_summaries` (`/adk:eval-analyze` `result-schema.md`).
- **`tool_parameter_match`: partial credit for arguments** (`04ba41209`; `ToolParameterMatchCriterion`, free, trajectory reference). `threshold` is required (without it the config fails to load); `args_matcher` takes a `ToolArgsMatcher` (`default_matcher` and `per_arg_matchers`, each matcher an object with a `type`: `exact`, `casefold`, `numeric` with `tolerance` ≥ 0 (an absolute difference), `contains`, `ignore`, `semantic` or a `register_arg_matcher` name; without it arguments must be equal); `match_type` is `EXACT`, `IN_ORDER` (default) or `ANY_ORDER`; camelCase or snake_case keys. Expected calls are paired with actual calls by name; each pair scores the mean of its expected arguments' scores, an unpaired expected call scores 0.0, extra actual calls cost nothing, and an invocation with no expected calls is NOT_EVALUATED. `IN_ORDER` pairs by name alone, so a retried call is scored on its first attempt (stricter than on `tool_trajectory_avg_score`); use `ANY_ORDER` for retries. "`allowExtraArgs` does not affect this metric." It needs the `TOOL_ARGS_MATCHER` feature (on by default; logs `[EXPERIMENTAL] feature TOOL_ARGS_MATCHER is enabled.`). **On 2.14.0 and 2.14.1** the config loads but `adk eval` logs ``Metric evaluation failed for metric `tool_parameter_match` ... `tool_parameter_match not found in registry.` `` and the metric reads NOT_EVALUATED while the case is decided by its other metrics. **On 2.15.0** a bad `match_type`, an unknown matcher `type` or a negative `tolerance` (or an unknown key in `args_matcher` or a matcher) raises ``ValueError: `tool_parameter_match` metric expects a criterion of type `ToolParameterMatchCriterion`.`` inside the per-metric handler, so it also reads NOT_EVALUATED silently. `validate_config.py` reports both as `CFG079`.

---

Sources: `adk-python: evaluation/eval_metrics.py`, `evaluation/metric_evaluator_registry.py`, `evaluation/metric_info_providers.py`, `evaluation/hallucinations_v1.py`, `evaluation/rubric_based_*.py`, `evaluation/safety_evaluator.py`, `evaluation/response_evaluator.py`, `evaluation/eval_config.py`; `adk-docs: docs/evaluate/criteria.md`. The
efficiency four: `adk-python: evaluation/_efficiency_evaluators.py` (new in
2.10.0, `_reject_threshold`), `evaluation/metric_info_providers.py` (the
descriptions quoted above, and `requires_threshold`),
`evaluation/metric_evaluator_registry.py` (`_register_standard_metrics`),
`evaluation/eval_config.py` (`get_eval_metrics_from_config` appends them);
measured on installed wheels 2.9.2 and 2.10.0; the 17-metric registry and
`_reject_threshold` re-read on 2.11.0 and 2.12.0. The 2.13.0 `token_usage_v1`
docstring ("every invocation") and the trajectory-judge `TypeError` were
measured on the 2.13.0 wheel; the 2.14.0 changes were read at `dfd534a88` and
`ee8720162` and confirmed in the `v2.14.0` tag (`93814c347`); per-invocation rubric parsing (`e4f6c3a9c`) and thought parts in
`get_text_from_content` (`dd7161f7a`) measured with stubs on 2.9.2, 2.13.0, 2.14.0 and
main `efc7717bf`; `656696c4d` and `tool_parameter_match` (`evaluation/_tool_parameter_match_evaluator.py`, `04ba41209`) read there; the substring verdict rule and
the dropped rubric were measured on 2.13.0 (`DefaultAutoRaterResponseParser`,
`llm_as_judge_utils.get_average_rubric_score`). `6e448cf59` and `825a3747e` measured with `TrajectoryEvaluator` and `LocalEvalService` on 2.14.1 and
main `287c0b0e6`; `59b0dd63c` (`hallucinations_v1.py`) and `287c0b0e6` (`cli/cli_tools_click.py`) read there; `CheckGroundingClient` (`integrations/discovery_engine/_check_grounding_client.py`, `abcc0205b`) read at main `13b6ae89c`; every sha in "New in 2.15.0" checked against tag `v2.15.0` (`802db43ab`); `GroundingPlugin` (`integrations/discovery_engine/_plugin.py`, `_fact_store.py`, `9efe12527`, `8f4e747`) and the `CHECK_GROUNDING` flag read at main `2b90353cd` and in tag `v2.16.0` (`90c839560`); `GridSearchAgentOptimizer` (`optimization/_grid_search_agent_optimizer.py`, `276b7e0e6`) read at main `bee78e7ce`, in 2.16.0. Judge labels: `evaluation/final_response_match_v2.py` (`_parse_critique`, `f9c5331fb`, and its sample and invocation aggregation) and `evaluation/llm_as_judge.py`, measured on the 2.15.1 and 2.16.0 wheels with a fake judge; tokeniser: `evaluation/final_response_match_v1.py` (`a60ed1b24`), `RougeEvaluator` measured on both wheels. Token misuse: Kevin Islas, "Catch token misuse with Agent Anomaly Detection", Google Developers Blog, 2026-12-03, https://developers.googleblog.com/catch-token-misuse-with-agent-anomaly-detection/ (paraphrased; no figures reproduced). `ignore_args` with a result-set metric for SQL-emitting tools: Rupjit Chakraborty, "Designing Custom Evaluation Metrics in ADK for NL2SQL Data Agents", Google Cloud Blog, 2026-12-01, https://cloud.google.com/blog/topics/developers-practitioners/designing-custom-evaluation-metrics-in-adk-for-nl2sql-data-agents (paraphrased; no figures reproduced). In 2.17.0 (read on main): `rubric_based_evaluator.py` (`DefaultAutoRaterResponseParser`, `a007a1ff5`; fourteen verdicts measured on 2.16.1 and main `ca937f769`), `hallucinations_v1.py` and `rubric_based_multi_turn_trajectory_evaluator.py` (`083cbfaf6`) and `_retry_options_utils.py`, `llm_as_judge.py` (`51d74bac0`), both read, not run; `evaluation_generator.py` (`decea1351`; three Live chunks measured on 2.16.1 and main `328df69ee`). Agent Platform metrics: Dima Melnyk and Naveksha Sood, "Tuning evaluation metrics to your agent's domain", Google Developers Blog, 2026-12-14, https://developers.googleblog.com/tuning-evaluation-metrics-to-your-agents-domain/ (the class names checked in `agentplatform.types` on google-cloud-aiplatform 2.9.0 to 2.12.0; not ADK APIs). Those four are in tag `v2.17.0` (`afe0a2529`); `a007a1ff5`'s verdicts re-run on 2.17.1. Main after 2.17.1 (`0a39bd4e6`): `rubric_based_final_response_quality_v1.py` (`e75abd740`; the `ValueError` measured on 2.16.1 and 2.17.1, the prompt built on main), `models/lite_llm.py` (`4959b1851`; token counts measured on 2.16.1, 2.17.1 and main with a fake usage record); issue #7379 read.
