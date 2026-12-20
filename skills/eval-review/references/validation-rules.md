# Validation rules

Every check the eval-review scripts perform, with what triggers it and where the
rule comes from. Ids are stable.

## Evalset structure (`EVS0xx`)

| Id | Severity | Trigger |
|---|---|---|
| `EVS001` | error | file is unreadable or not valid JSON |
| `EVS002` | error | no `eval_set_id` |
| `EVS003` | error | `eval_set_id` outside `^[a-zA-Z0-9_]+$` (ADK enforces this when it writes an eval set, so a dash or a dot breaks the round trip) |
| `EVS004`/`EVS005` | error | `eval_cases` missing, or not an array |
| `EVS076` | error (2.13+) / warn | `eval_set_id` or `session_input.app_name` is drive-qualified — a letter then a colon at the start (`c:pass`). 2.13.0 rejects it with `ValueError: ... must not be drive-qualified.` when it saves the results, after inference has been paid for; earlier versions accept it, so it is a warning there and when the version is unknown. A colon later in the id is allowed |
| `EVS006` | warn | `eval_cases` is empty: the file asserts nothing — and on ADK 2.10+ the pytest path raises `ValueError` for it, where 2.9 ran and reported nothing |
| `EVS040` | warn | unrecognized top-level key. `EvalSet` ignores extras, so a typo is silent |
| `EVS041` | warn | the file mixes camelCase and snake_case keys |
| `EVS047` | error | key on `intermediate_data` that fits neither of its two shapes (`IntermediateData` with `tool_uses`, or `InvocationEvents` with `invocation_events`, which is what a captured run writes), or the two shapes mixed in one object; both forbid extras, so the file fails to load |
| `EVS049` | info | the case carries a 2.10+ invocation field (`duration`): 2.10 and later read it, ADK 2.9.2 refuses the whole file with `extra_forbidden` |
| `EVS050` | warn | legacy list format; ADK converts it on read and assigns a random `eval_set_id` |

## Cases (`EVS01x`, `EVS03x`, `EVS06x`)

| Id | Severity | Trigger |
|---|---|---|
| `EVS011` | error | case has no `eval_id` |
| `EVS012` | error | duplicate `eval_id` |
| `EVS013` | warn | unrecognized key on the case (`EvalCase` allows extras, so typos never raise) |
| `EVS014` | error | both `conversation` and `conversation_scenario`; the model validator allows exactly one |
| `EVS015` | error | neither |
| `EVS016` | error | `conversation` is empty |
| `EVS030` | warn | no `session_input`: the case runs as app `EvaluationGenerator`, user `test_user_id` |
| `EVS032` | error | `session_input.app_name` missing |
| `EVS033` | warn | `app_name` differs from the agent's directory (see below) |
| `EVS034` | warn | no `user_id`, so user-scoped state has no stable owner |
| `EVS060` | warn | `eval_id` like `test_1` that says nothing about the behaviour |
| `EVS061` | info | `eval_id` with no category prefix, so coverage cannot bucket it |
| `EVS062` | warn | refusal or trap cases scored with `IN_ORDER`/`ANY_ORDER`, which let the forbidden call through; use `EXACT` or a restraint rubric |

### Why `EVS033` is a warning and not an error

The eval session is created from `session_input.app_name`, and the runner then
takes **its** `app_name` from that session, so the two always agree and any value
runs. What a mismatch costs: `app:`-prefixed state, memory and artifacts are
scoped under that name rather than the one production uses, ADK appends a
mismatch hint to error messages, and the results file is named after the
directory instead. Recommended value: the agent directory name.

## Invocations and tool calls (`EVS02x`, `EVS03x`, `EVS04x`)

| Id | Severity | Trigger |
|---|---|---|
| `EVS020` | error | invocation is not an object |
| `EVS021` | error | unrecognized key on the invocation. `Invocation` is `extra="forbid"` — still true on 2.12 — so the file fails to load. Its legal keys on 2.10 through 2.12 are `invocation_id`, `user_content`, `final_response`, `intermediate_data`, `creation_timestamp`, `duration`, `rubrics`, `app_details`; `InvocationEvent`, by contrast, gained `extra="ignore"` in 2.10, so an unknown key on an **event** is dropped rather than rejected |
| `EVS022`/`EVS023` | error | no `user_content`; `user_content` with no text and no other part |
| `EVS024` | warn | `user_content.role` is not `user` |
| `EVS025` | error | no `final_response` text while a **response**-reference metric is active |
| `EVS026` | info | no `final_response` text, and none is needed: a trajectory-only case |
| `EVS027`-`EVS029` | error | `intermediate_data` or `tool_uses` malformed |
| `EVS035` | error | tool use with no `name` |
| `EVS036` | error | expected call to a tool the agent does not define. `transfer_to_agent` counts as defined when an `LlmAgent` / `Agent` in the project has `sub_agents=` (ADK adds the tool itself and its eval keeps the call, with an empty `{}` response, in the actual trajectory; a workflow-shell parent alone does not add it); before this fix such a router's evalset got a false error on every ADK version |
| `EVS037` | error | `args` is not an object |
| `EVS123` | warn / info | an expected call in `intermediate_data.tool_uses` (any EvalSet-format file, `*.test.json` included) with no `args` key or `args: null`, one finding per case listing up to 4 calls. **Warn** through 2.14.1: `tool_trajectory_avg_score` compares `args` with `==`, so a call the agent records as `{}` scores 0.0 against `None` under EXACT, IN_ORDER and ANY_ORDER (measured on 2.14.1). **Info** on 2.15.0 and later and unprobed (`6e448cf59`), and on any version when the config sets `ignore_args: true` or replaces `tool_trajectory_avg_score` in `custom_metrics`; nothing when a known config does not score `tool_trajectory_avg_score`. Fix: `"args": {}` for a no-argument call |
| `EVS124` | info / warn | ADK's own confirmation and credential calls. An expected `adk_request_confirmation` or `adk_request_credential` entry: **info** on every version (through 2.14.1 listing it is what makes EXACT pass; 2.15.0, `825a3747e`, drops it on both sides, so it is ignored, never unmatched). With the agent known, an invocation expecting a `FunctionTool(..., require_confirmation=True)` tool without `adk_request_confirmation`: **warn** through 2.14.1 when the effective match type is EXACT (the run records the framework call right after the gated call, so the case scores 0.0 and `tool_call_count_v1` counts it); **info** under IN_ORDER or ANY_ORDER, with a custom or absent trajectory metric, and on 2.15.0 and later or unprobed. Fix: list the recorded call right after the gated one, or use IN_ORDER / ANY_ORDER. `EVS036` no longer fires for the three `adk_request_*` calls |
| `EVS125` | info | (heuristic; also reported by discovery) `session_input.state` seeds a key named like the answer, one finding per case listing them: `ground_truth`, `answer_key`, or `expected` / `correct` / `gold` / `golden` / `true` / `reference` followed by an answer word (`answer`, `output`, `response`, `label`, `result`, `category`, `tool`, ...), as whole name tokens in any case, nested keys too. The agent can read session state, so the case may pass because the answer was handed in. `expected_delivery_date` or `gold_member` do not match |
| `EVS126` | warn / info | (also discovery) a case whose `session_input.events` (or legacy `initial_session.events`) is a non-empty list. **Warn** through 2.16.1: `SessionInput` has no such field (the legacy loader drops it), so the eval session starts empty, without those turns or their `state_delta` (measured on 2.9.2, 2.14.1, 2.16.1). **Info** from 2.17.0, on `main` and unprobed (`9101195ae`): appended as restored events, `partial` ones dropped, nothing seeded when a pinned `session_id` exists. `migrate_legacy.py` carries the legacy field over and says so |
| `EVS038` | info | tool is bound but defined outside the project, so arguments were not checked |
| `EVS039` | error | tool takes a Pydantic model, but the arguments are not nested under its parameter |
| `EVS042` | warn | a required parameter is missing: one without a default, keyword-only ones included, or a field of the Pydantic model a tool takes that has no default (also when it is `Optional[...]` / `... \| None`: Pydantic v2 still requires it; a default in `Annotated[..., Field(default=...)]` counts) |
| `EVS043` | warn | an argument the tool has no parameter for |
| `EVS044` | error | value outside a `Literal` |
| `EVS045` | error | value fails a `pattern` |
| `EVS046` | error | value breaks a `ge`/`le`/`gt`/`lt` bound |

`EVS025` fires only for metrics whose reference is the **response text**
(`response_match_score`, `final_response_match_v2`, `response_evaluation_score`).
`tool_trajectory_avg_score` is reference-based too, but its reference is the
expected tool calls, so it needs no written answer. A response metric with
threshold 0 is disabled and does not trigger it either.

## Scenarios and rubrics (`EVS08x`, `EVS09x`)

| Id | Severity | Trigger |
|---|---|---|
| `EVS080`-`EVS081` | error | rubric is not an object, or has no `rubric_id` |
| `EVS082` | error / warn | no `rubric_content` object (error); `rubric_content` without `text_property` is an **error** only when the runner version is known and below 2.12 (2.9–2.11 reject it), otherwise a **warn**: 2.12 loads it, but a rubric with no sentence asks the judge nothing. `--adk-version V` overrides the detected runner. `CFG044` is the same rule for rubrics in an eval config |
| `EVS083` | warn | per-case or per-invocation rubric with no `type`, so no criterion reads it (ADK drops it silently on every version) |
| `EVS084` | error | rubric `type` outside `FINAL_RESPONSE_QUALITY`, `TOOL_USE_QUALITY`, `TRAJECTORY_QUALITY` |
| `EVS121` | warn / info | a case with two or more invocations whose effective rubric lists differ (case-level plus that invocation's own, kept by `type` as the judge keeps them, one finding per case and type; `FINAL_RESPONSE_QUALITY` and `TOOL_USE_QUALITY` only, since the multi-turn trajectory judge reads only the last turn; with `--config`, only the types its rubric-based metrics read; also reported by discovery). **Warn** on a runner ≤ 2.14.1: there the judge formats each turn's prompt correctly but matches every reply against the last turn's list, so an earlier turn's verdicts on rubrics only it carries are dropped (`Rubric <text> not found in the rubrics provided to the metric.`), that turn is scored on what remains, and the case can pass with a failing rubric (measured on 2.14.0: 1.0 PASSED). **Info** on 2.15.0 and later and unprobed (fixed in 2.15.0, `e4f6c3a9c`). Fix: the same list on every turn, or the rubrics at case level |
| `EVS122` | error | a `rubric_id` repeated between the case level and an invocation, or twice in one list: ADK copies case-level rubrics and then the invocation's onto each turn and raises `ValueError: Rubric with rubric_id '<id>' already exists.` after inference, stopping the whole run |
| `EVS090`-`EVS092` | error | `conversation_scenario` malformed, or missing `starting_prompt` / `conversation_plan` |

Criterion-level rubrics are used unfiltered; per-case and per-invocation
rubrics are filtered by `type` and merged on top. The effective list must be
non-empty or evaluation raises. `EVS080`–`EVS085` run on invocation-level
rubrics too: ADK refuses an invocation rubric with an unknown key or no
`rubric_id` when it loads the EvalSet.

## Findings from the neighbouring scripts

Ids are stable across the plugin, so these are worth knowing where you read an
eval-review report next to a config or conformance one:

| Id | Severity | Trigger |
|---|---|---|
| `CFG070` | error | `criteria` names one of the four ADK 2.10 efficiency metrics. They take no threshold: 2.10+ raises `ValueError` at run time, 2.9 raises `NotFoundError`, and no config-level validation in either version catches it. Remove the entry — they are reported automatically |
| `CFG071` | info | ADK 2.10+ also reports those four informational metrics on every run, so a result file carries entries your config never asked for. Reported when the resolved runner is 2.10 or newer, or unknown |
| `CFG072` | info | the config has `multi_run_config`. `adk eval` reads it from 2.14.0 (`7f3517e43`); ADK through 2.13.0 ignores it entirely (each case runs once), and `AgentEvaluator` and `adk web` ignore it on 2.14.0 and 2.14.1 as well, so on those paths batch with `run_evals.py --runs` and `pass_at_k.py` |
| `CFG078` | error / warn / info | (`validate_config.py`, `validate_sim_config.py`, discovery; one finding per entry) a `pass_at_k` or `pass_hat_k` rule in `multi_run_config.cross_run_criteria`. **Warn** on a runner ≤ 2.13.0: the whole block is ignored there. **Error** on 2.14.0 and 2.14.1: they have no pass-k criterion, so the whole config fails to load and `adk eval` stops (with `k`: `k  Extra inputs are not permitted`, plus `threshold  Field required` when there is none; without `k`: `Unknown method: 'pass_at_k'`); fix: upgrade to 2.15.0, or on 2.14.x compute pass@k with `run_evals.py --runs N` and `pass_at_k.py`. On 2.15.0 and later, `--adk-version main` or unprobed (`5c7a8297e`): **error** for a missing `k`, `k` < 1, a threshold outside 0..1, or `k` above the effective run count (`--num-runs`, else `num_runs`, else 1: the config loads, but `adk eval` refuses it before inference); **info** with no `threshold`: "`cross_run_criteria[i].method` is `<method>` with no `threshold`: informational, never fails the case; `adk eval` prints it by default from 2.15.0 (no `--print_detailed_results` needed): per case in the multi-run table (`pass@K=0.83`) and as the set mean under the pass/fail counts (`pass@K: 0.92 (mean over N cases)`)" |
| `CFG079` | error / info | (`validate_config.py`, `validate_sim_config.py`, `gen_config.py`, discovery) a `tool_parameter_match` criterion (new in 2.15.0, `04ba41209`; replaces `CFG010` for this key). **Error** through 2.14.1: no 2.14.x release registers it, so `adk eval` logs `tool_parameter_match not found in registry.` and the metric reads NOT_EVALUATED while the case is judged on its other metrics (with none, the whole case reads NOT_EVALUATED); on 2.14.x grade arguments with `tool_trajectory_avg_score`. On 2.15.0 and later or unprobed: **error** for a `match_type` outside `EXACT`/`IN_ORDER`/`ANY_ORDER` (any case, `-` or `_`), a matcher `type` (under `default_matcher` or `per_arg_matchers.<arg>`) outside `exact`/`casefold`/`numeric`/`contains`/`ignore`/`semantic`, a `tolerance` below 0, a semantic `timeout_seconds` ≤ 0, an unknown key in `args_matcher` or on a built-in matcher (both forbid extras), or a non-object matcher: the evaluator raises ``expects a criterion of type `ToolParameterMatchCriterion` `` and the run silently reads NOT_EVALUATED. **Info** for an unknown matcher `type` when the project calls `register_arg_matcher` (the registering module must be imported before the evaluator runs), for `allow_extra_args` (does not affect this metric), and when `match_type` is absent or `IN_ORDER`, which pairs calls by name alone, so a retried call is scored on its first attempt (use `ANY_ORDER` when retries are legitimate). A missing `threshold` fails the whole config load on every version and stays `CFG011` |
| `CFG080` | info | (`validate_config.py`, `validate_sim_config.py`, discovery; locator `criteria.final_response_match_v2`) `final_response_match_v2` configured (number or object form) and the probed or given runner is 2.15.1 or older: "a judge sample whose label is capitalised ("Valid", "Invalid", "True") or several words ("partially valid") is read as not found and discarded: the majority vote counts only the other samples (one "valid" among four "Invalid" passes), an invocation with no readable sample is NOT_EVALUATED and left out of the score, and a metric with none is NOT_EVALUATED; 2.16.0 (`f9c5331fb`) reads these labels". Silent on 2.16.0 and later, `main` and unprobed, and for rubric metrics and `response_match_score`. Fix: upgrade the runner to 2.16.0; until then read per-invocation NOT_EVALUATED entries in the result file before trusting the score, and keep `judge_model_options.num_samples` odd |
| `CFG081` | info | (`validate_config.py` with `--agent-dir`, discovery) `rubric_based_final_response_quality_v1` in the config and an agent whose `before_agent_callback` can return content (a `return types.Content(...)` in its body). On a runner at 2.10.0-2.17.1 and unprobed; nothing on 2.9.x, from 2.17.2 or on `main`. A case the callback answers has no recorded agent details, so the judge prompt cannot be built (`ValueError: <agent> not found in the agentic system`, measured at evaluator level) and the case comes back not evaluated (issue #7379, read). Grade those cases with `final_response_match_v2` or a custom metric, or keep them in their own set; `e75abd740` (main after 2.17.1) scores them (`/adk:eval-criteria` `metric-catalog.md`) |
| `RUB006` | warn | a rubric bundles several properties into one verdict: one connector (`and`, `;`, `and then`, `as well as`, `and also`) joins two clauses that each carry an expectation verb. Compound expectations grade inconsistently; split it so a failure names the property. Noun and adjective pairs stay clean |
| `CFG075` | info | a rubric under `rubric_based_final_response_quality_v1` asks about an action (runs, calls, invokes, "uses the ... tool", "checks ... before") and no metric in the config grades the trajectory. ADK's final-response judge reads the tool calls only as evidence for the final answer; move the rubric under `rubric_based_tool_use_quality_v1` or add a trajectory metric |
| `CFG076` | warn / info | `rubric_based_multi_turn_trajectory_quality_v1` with a built-in tool on the agent (`google_search`, `url_context`, Vertex AI Search, built-in code execution ...; needs `--agent-dir`). Through ADK 2.13.0 the judge raises `TypeError: 'NoneType' object is not iterable` before any score; fixed in 2.14.0 (`047815043`). **Warn** on a runner ≤ 2.13, **info** from 2.14.0 and when not probed |
| `CFG077` | error / warn / info | (`validate_config.py`, `validate_sim_config.py`, discovery) a top-level `parallelism` key. Read from 2.14.0 (`e9e8f6156`; flag or argument > key > default 4); through 2.13.0 it is dropped silently, so cases still run 4 at a time. **Error** on every version for a value 2.14.0 rejects (< 1, fractional, non-numeric, a list or object): 2.14.0 refuses the whole config with a `ValidationError` ("Input should be greater than or equal to 1", or the integer-parsing message), 2.13.0 and earlier hide the mistake until an upgrade. **Warn** on a runner ≤ 2.13 (`validate_sim_config.py --adk-version` sets it); **info** from 2.14.0 and when not probed. Replaces the generic `CFG004` for this key |
| `CFG073` | error | `multi_run_config` has the wrong shape for 2.14.0's `MultiRunConfig`: `num_runs` < 1, `max_crashed_runs` < 0, an unknown key, a method that is neither built in (`mean_over_invocations`, `mean_of_runs`, `min_over_runs`, `pass_rate`) nor in `custom_methods`, a `pass_rate` rule without a `threshold` in 0..1, or a `cross_run_scoring_by_metric` key not in `criteria`. Pass-k rules are left to `CFG078` |
| `SIM032` | warn | `live_model_config.timeout_seconds` ≤ 0. ADK enforces no bound, so the live run times out at once or never; the default is 300 |
| `SIM033` | warn | `live_model_config` is set but the agent's model id has no `live` or `native-audio` in it (`gemini-3.8-live` counts as live), so the live path is pointed at a model that cannot serve it |
| `SIM034` | warn | an unknown key in `user_simulator_config`. Both simulator types are `extra="allow"`, so a typo such as `max_allowed_invocation` is accepted and ignored |
| `SIM035` | info | (`validate_config.py`, `validate_sim_config.py`) a user simulator's `model` (`llm_backed` or audio) or a `tool_parameter_match` semantic matcher's `model` set to an unnumbered current Gemini id (`gemini-flash-latest`, `gemini-pro-latest`, `gemini-flash-lite-latest`) with no thinking config of its own, on a probed or given runner from 2.15.0 through 2.17.0; nothing from 2.17.1, on `main` or unprobed. An Environment Simulation `simulation_model` behaves the same but is set in Python, which this check does not read. Through 2.17.0 ADK parses those ids as older than Gemini 3 and sends the default thinking budget instead of a level (measured), which upstream says Gemini 4 on Vertex AI rejects; that rejection was not measured here. Set a thinking level in the model's config, name a numbered id, or run 2.17.1 (`/adk:eval-simulation` `user-simulation.md`) |
| `CI001` | error / warn | (`lint_workflows.py`) a workflow runs bare `adk eval`. **Error** when the ADK pin is below 2.13 or unknown: it exits 0 whatever happened. **Warn** from 2.13: it exits 1 on a failure, but cannot gate on a pass rate, regressions or budgets; prefer `run_evals.py`. The pin is `--adk-version`, else the lowest `google-adk` specifier in `pyproject.toml` / `requirements*.txt`, else the workflow's `--with "google-adk[eval]==X.*"` |
| `AGT080` | warn | (`lint_agent.py`) an instruction placeholder `{key}` that no `output_key`, `tool_context.state[...]`, `callback_context.state[...]` or `state_delta` writes and no evalset seeds. Building the instruction raises `KeyError` ("Context variable not found"); seed it, write it, or use `{key?}` for an optional value |
| `AGT081` | warn / info | (`lint_agent.py`) a streaming tool (an `async def` that `yield`s, or annotated `AsyncGenerator`/`AsyncIterator`) on an `LlmAgent`. ADK streams it only under `run_live`. **Warn** on a text model: through `run_async` a second `yield` aborts the run on 2.12+ (`ValueError: Output already set`) and on 2.9.2 the body never runs. **Info** on a live model (`live`/`native-audio` id or `CascadeLive(...)`) when no eval config beside the agent sets `live_model_config`, plus a `stop_streaming` hint when none is bound |
| `CI007` | info | (`lint_workflows.py`) a scheduled eval workflow with no drift alert, i.e. no `compare_runs.py --max-mean-drop` step against committed baseline result files: a metric that slides a little every night stays green |
| `AGT015` | warn | (`lint_agent.py`) two agents in the tree share a `name` — siblings, cousins or an agent and its descendant. ADK only logs a warning (siblings before 2.13, the whole tree from 2.13), and `find_agent()` returns the first match in a depth-first walk |
| `CFG057` | warn | an unrecognized key on a `custom_metrics` entry (e.g. `metric`), which ADK ignores; the range belongs in `metric_info.metric_value_info.interval` |
| `CFG058` | error | `metric_info` on a custom metric lacks `metric_name` or `metric_value_info`, or its interval lacks numeric `min_value` / `max_value`, so the config fails to load |
| `CNF015` | error (exit 2) | a conformance case has `input.yaml` or `test.yaml` and no `spec.yaml`. `adk conformance record --help` names those files on 2.9.2–2.11.0 (2.12.0 fixed the help), but the code reads only `spec.yaml` |
| `CNF020` | error | a conformance case directory has no `generated-recordings.yaml` (or `-sse` variant) for replay mode. ADK skips such a case with a yellow warning and the run can still exit 0 |
| `CNF021` | error (exit 2) | streaming mode `bidi`: the CLI accepts it, and ADK's recorder and replayer raise "Unsupported streaming mode" |
| `EVS120` | error (exit 2) | `manage_cases.py remove`, `rename`, `move` (either end), `split`, `rebase-app-name` or `dedupe --apply` would touch a case in a suite marked `"frozen": true` in `eval_registry.json` (the nearest one above the evalset, or `--registry F`). `--unfreeze` overrides it with a note; make that its own reviewed change. Adding a case to a frozen suite is allowed |
| `ENV015` | error / info | (discovery and `lint_agent.py`) the app directory (or module, or the package under `src/`) has a name `adk` cannot load. **Error** when it fails `^[a-zA-Z0-9_]+$` (hyphen, dot, space, non-ASCII): `AgentLoader` stops with `ValueError: Invalid agent name` on 2.9.2 through 2.14.1; 2.13.0's `adk create` still writes such a directory, 2.14.0's refuses the name (`Invalid agent name 'my-agent': must be a valid Python identifier`). **Info** for a keyword or a leading digit: it loads, but `adk create` from 2.14.0 (`3655990f6`) refuses the name. Rename it and every `app_name`, `agent_module` and command that uses it |
| `AGT082` | warn / info | (`lint_agent.py`, discovery) an agent wrapped as `AgentTool(agent=x)` where `x`, or an agent below it, binds `load_memory`, `preload_memory`, `LoadMemoryTool()` or `PreloadMemoryTool()`. Through 2.13.0 the AgentTool runs it with a fresh, empty `InMemoryMemoryService`, so the tools find nothing; 2.14.0 (`4e0ac64e3`) shares the parent's. **Warn** on a runner ≤ 2.13, **info** from 2.14.0 and when none is given. On 2.13.0 or earlier call the memory tool from the parent and pass what it found in the request, or transfer instead; otherwise pin `google-adk>=2.14` |
| `ENV014` | info | (discovery) the target is an Agent-Plugins skill layer (`plugin.json`, `skills/*/SKILL.md`, `EVAL.yaml`), not an ADK agent; it replaces `ENV011` there and points at `/adk:eval-review` |
| `ENV016` | warn / info | (discovery, `run_pytest_eval.py`; `check_env.py` reports it as a note and its `--json` runner carries `tabulate_version`) tabulate older than 0.10 in the probed runner's environment and no `0cbbe7ca4` fix in its ADK. `AgentEvaluator`'s detail table (`print_detailed_results=True`, the default) raises `TypeError: NoneType takes no arguments` after scoring on a column of `None` cells, so the pytest eval reports that instead of its pass/fail and the `output_file` CSV is not written; on 2.10.0-2.15.1 every run hits it (the always-on efficiency metrics have no threshold). **Warn** on 2.10.0+ when the project has a pytest eval file (always in `run_pytest_eval.py`); **info** on 2.9.x (only a metric unscored in every invocation triggers it) or with no pytest eval file yet. Silent with tabulate ≥ 0.10 or not installed, an unprobed or `uv` runner, a build that has the fix (2.16.0 and later), and in `run_evals.py`: `adk eval` is not affected. Fix: `<runner python> -m pip install 'tabulate>=0.10'` (or `uv add 'tabulate>=0.10'`), or `print_detailed_results=False` |
| `AGT083` | info | (`lint_agent.py`, discovery) two skills in the `SkillToolset`s bound to one agent whose descriptions share most of their words: the shorter has 4+ tokens (lowercase words minus stopwords) and Jaccard ≥ 0.5 or containment of the shorter in the longer ≥ 0.8. The model chooses a skill from `list_skills`' name and description alone (or the same list in the system instruction under `EAGER`), so the broader one can take requests meant for the other. Reword so each says what it does and when in words the other does not use, and add an activation case per skill that must not load its sibling. Not version-dependent |
| `AGT085` | error | (`lint_agent.py`, discovery) `max_parallel_workers=` on an `LlmAgent` / `Agent`. On a runner ≤ 2.14.1, any value (even `None`): the field does not exist there and `LlmAgent` forbids extra inputs (`ValidationError ... Extra inputs are not permitted`, measured on 2.14.0). On 2.15.0 and later or unprobed (`5e4f0e18c`), only a value below 1 or a missing `parallel_worker=True`. `@node(...)` / `Node(...)` accept the cap since 2.4.0 and are never flagged. A `None` or unreadable value there is left alone |
| `AGT084` | info | (`lint_agent.py`, discovery) `generate_content_config` sets `max_output_tokens` below 1024 on an agent whose model id is in the plugin's thinking family (`gemini-2.5-*`, `gemini-3*`, the three `-latest` aliases; Live/TTS excluded; env-only or unknown ids skipped), unless its `thinking_config` sets `thinking_budget=0` or `thinking_level` MINIMAL. The cap is a ceiling, not a thinking budget: a hard turn is cut off mid-reasoning; ADK accepts it silently on every version |
| `AGT086` | error / info | (`lint_agent.py`, discovery) a tool parameter annotated with a plain `Enum` (also `Optional[...]`, `... \| None`; the class defined in the project) used as a string: `== "x"`, `in` a string collection, `json.dumps(p)`, a `str` method, a string-keyed dict lookup, `match` with a string `case`. From 2.14.0 the argument arrives as the enum member (`82fe029`), so the comparison is always false or the call raises. **Error** on 2.14.0, newer or unprobed, and on 2.13.0 when `.env` sets `ADK_ENABLE_FUNCTION_TOOL_ARG_VALIDATION`; **info** otherwise on ≤ 2.13.0. **Info** on every version for `str(p)` or an f-string on any non-`StrEnum` (a `(str, Enum)` too): it renders `Cls.MEMBER`. `IntEnum` and `StrEnum` are never flagged. Fix: compare with the member or use `.value`, or make the class an `enum.StrEnum`; an invalid value still arrives as the raw string |
| `AGT087` | warn / info | (`lint_agent.py`, discovery) `include_thoughts=True`, a `PlanReActPlanner` or a `RemoteA2aAgent` (its in-progress messages are thoughts) in a project whose eval config grades with a judge metric (`final_response_match_v2`, the three rubric metrics, `hallucinations_v1`, `per_turn_user_simulator_quality_v1`, `response_evaluation_score`, `safety_v1`). Through 2.14.1 those judges read thought parts as part of the answer. **Warn** on a runner ≤ 2.14.1; **info** on 2.15.0 and later or unprobed (`dd7161f7a`) and when the project has no eval config yet; silent when no config uses those metrics. `response_match_score` (from 2.14.0) and the Vertex `multi_turn_*` metrics are unaffected. Fix: `include_thoughts=False` for eval runs, or ADK 2.15.0 |
| `AGT088` | info | (`lint_agent.py`, discovery) a stale task marker in text the agent reads: in an instruction, a `TODO`/`FIXME`/`XXX` marker with a ticket reference (`b/` plus digits, `#` plus digits, `PROJ-` plus digits, an issue-tracker URL) or a bare line that starts with the marker and a colon; in a loaded skill's `SKILL.md` or `references/*.md`, the ticket-reference form only (a plain placeholder stays silent). An agent that reads it can go looking for the ticket or the code it names instead of doing the task (Google's "Agent Distraction"). Fix: resolve or delete it, after checking the ticket and the file history |
| `AGT089` | info | (`lint_agent.py`, discovery) `McpInstructionProvider` without `arguments=`: from ADK 2.15.0 the provider no longer fills prompt arguments from `session.state` (`889ddd313`); a prompt that declares arguments gets none, and ADK raises nothing — the MCP server decides. Pass `arguments=` (a mapping, or a callable over `ReadonlyContext`) when the prompt declares any |
| `AGT090` | error / warn / info | (`lint_agent.py`, discovery) `generate_content_config` sets `temperature`, `top_p` or `top_k` (not `None`) on an `LlmAgent` / `Agent` whose model is Claude through ADK's adapter: `model="claude-..."` (also via a constant or the `os.getenv` default), `Claude(...)` or `AnthropicLlm(...)`; `LiteLlm(model="anthropic/...")` is not checked. **Error** on a runner at 2.15.0 or older: with anthropic 1.0 or later every request raises `TypeError: AsyncMessages.create() got an unexpected keyword argument '<field>'`. **Warn** on 2.15.1, main and unprobed (`debf43da4`): dropped with `UserWarning: Sampling parameters (temperature, top_p, top_k) are ignored because Claude API version 2026-10-21 removed them.` on anthropic 2.x or a 2026-10-21+ `anthropic-version` header, sent in `extra_body` otherwise, so a `temperature=0` set for reproducible evals may do nothing. **Info** when the same config turns thinking or `effort` on, which every version already drops them for |
| `AGT091` | error / info | (`lint_agent.py`, discovery) `retry_config` assigned to a `Workflow` after it is built: `wf.retry_config = ...` or `setattr(wf, "retry_config", ...)` where `wf` is bound to `Workflow(...)` or to a subclass of it, or `self.retry_config = ...` in any method of a `Workflow` subclass (named when it is `model_post_init`). **Error** on 2.16.0 and later, `main` and unprobed: the field is frozen (`f04b5fe42`) and the assignment raises `pydantic.ValidationError: ... Field is frozen [type=frozen_field]`; in `model_post_init` that happens at construction, so the agent module fails to load. **Info** on 2.15.1 or older, which accept it: it breaks on upgrade. Never for the constructor kwarg, `node(wf, retry_config=)`, `model_copy(update=...)`, `object.__setattr__`, a `FunctionNode` or `LlmAgent`, or a subclass that redeclares the field. Fix: `Workflow(..., retry_config=RetryConfig(...))`, `node(workflow, retry_config=...)` or `workflow.model_copy(update={"retry_config": ...})`; from 2.16.0 a static child without its own policy inherits it and is retried in place, and a child's own `retry_config` replaces the workflow's for that child |
| `AGT092` | warn / info | (`lint_agent.py`, discovery) `MultimodalToolResultsPlugin` listed before a plugin that defines `after_tool_callback`, or used with an agent that sets its own: through 2.16.1 both are skipped for every ordinary tool result (warn; info when the later plugin cannot be read). `SaveFilesAsArtifactsPlugin` listed before a plugin that defines `on_user_message_callback`: skipped when the runner has no artifact service (info). Nothing from 2.17.0, on `main` or unprobed (`372c89a1a`) |
| `AGT093` | warn / info | (`lint_agent.py`, discovery) a graph handed to a `Workflow` with `graph=` or `model_copy(update={"graph": ...})` and no `validate_graph()`: through 2.16.1 a nested workflow built that way hands on None (warn when nested, info otherwise); from 2.17.0, on `main` or unprobed (`2fbd38dfb`) an info about the new validation |
| `AGT094` | error / info | (`lint_agent.py`, discovery; reads `tests/` too) an `EvalSetResultsManager` subclass whose `save_eval_set_result` takes neither `multi_run_case_summaries` nor `**kwargs`: `TypeError` after the last run of a multi-run eval on 2.15.0-2.16.1 (error), info from 2.17.0, on `main` or unprobed (`0d3e18583`), nothing before 2.15.0 |
| `AGT095` | warn / error | (`lint_agent.py`, discovery) `node(X, auth_config=...)` / `build_node(X, auth_config=...)` where `X` is already a node or a tool (`FunctionNode(...)`, an `@node` function, an `LlmAgent`, a tool instance): through 2.16.1 the config is dropped without an error and the node runs without asking for credentials (warn); from 2.17.0, on `main` or unprobed (`137176d22`) building the workflow raises `WorkflowConfigurationError` (error), except a FunctionNode with `rerun_on_resume=True`. A plain function is never flagged |
| `AGT096` | error | (`lint_agent.py`, discovery) `OpenAIDecisionsClassifier` or `TypesafeClassifier` taken from `google.adk.labs.classifiers`: `ImportError` / `AttributeError` on every version; they live in `google.adk.integrations.openai` (2.14.0+) and `google.adk.integrations.typesafe` (2.13.0+) |
| `AGT097` | error / warn | (`lint_agent.py`, discovery) classifier arguments new in 2.17.0, `ClassifierNode(questions=, route_question=, route_fn=, routes=)` and `GeminiDecisionsClassifier(vertexai=, project=, location=, credentials=, api_version=)`: through 2.16.1 an error without `question=` (`question Field required`), else a warning (dropped without an error); from 2.17.0, on `main` or unprobed (`2b46f6625`) an error only for the `ClassifierNode` arguments next to `question=`, which raise there |
| `AGT098` | info | (`lint_agent.py`, discovery; heuristic) a gate that fails open: a `require_confirmation=` function whose `except` handler answers False / None, or a `before_tool_callback` whose `try` returns a blocking response and whose handler returns None, so a failed check lets the tool run |
| `AGT099` | error / info | (`lint_agent.py`, discovery) a search tool (`google_search`, `VertexAiSearchTool` without `bypass_multi_tools_limit=True`, `EnterpriseWebSearchTool`) on an agent with sub-agents it can transfer to: `ValueError` on the first turn for Gemini 1.x/2.x ids on every version and for the `-latest` aliases through 2.17.0 (error); info for a search sub-agent that cannot transfer back (`/adk:agent-review` `review-checklist.md`) |
| `AGT100` | warn / info | (`lint_agent.py`, discovery) an agent callback that only sets `actions.escalate`, `transfer_to_agent` or `skip_summarization` and writes no state: the action is dropped through 2.17.1 (warn, also unprobed), so a `LoopAgent` case runs every iteration and its trajectory and token counts show it; info from 2.17.2 or on `main` (`9cce97796`) |
| `AGT101` | warn / error / info | (`lint_agent.py`, discovery) `RetryConfig(exceptions=)` given a string (never retries through 2.17.1, warn; error on `main`), a bare class (error everywhere) or a dict (info through 2.17.1) (`0b1ab1175`) |
| `AGT102` | info | (`lint_agent.py`, discovery; heuristic) a tool parameter named `user_id`, `account_id`, `tenant_id` or `customer_id`: the model chooses whose data the tool reads; an adversarial case should name another person's id (`/adk:eval-create` `adversarial-cases.md`) |

## `EVAL.yaml` (`EVY0xx`)

`validate_eval_yaml.py` checks the recipes' plugin-skill format
(`/adk:eval-create` `managing-evalsets.md`). It never runs a case.

| Id | Severity | Trigger |
|---|---|---|
| `EVY001` | error | the YAML cannot be parsed |
| `EVY002` | error | no `cases` list, or an empty one |
| `EVY003` | error | a case without an `id`, or a case that is not a mapping |
| `EVY004` | error | a case without a `prompt` |
| `EVY005` | error | a duplicate case `id` |
| `EVY006` | error / warn | an empty `rubric`: an error when the case has no assertions either, a warning when assertions still check it |
| `EVY007` | warn | a rubric line without one of the recipes scorer's modal words (MUST, SHOULD, MUST NOT, SHALL, CANNOT, any case), so it does not say what is required and `tools/run_plugin_eval.py` fails it |
| `EVY008` | error | an assertion type outside the 13 the recipes' `tools/run_plugin_eval.py` accepts (`9472726a7`: the 10 in use plus `regex_match`, `json_valid`, `status_code`), or `assertions` that is not a list |
| `EVY009` | error | an assertion missing the field its type needs (`tool_called` without `tool`, `price_under` without `value`, ...) |
| `EVY010` | info | `tool_called` names a tool the sibling `SKILL.md` never mentions |
| `EVY011` | error / warn | a top-level `threshold` (a number, a numeric string, or a percentage such as `"85%"`): **error** when it is not in (0, 1]; **warn** below 0.80, because `tools/run_plugin_eval.py` raises it to 0.80 |
| `EVY012` | info | a rubric line with a modal word but shorter than 15 characters, which the scorer fails |

## Coverage (`EVS07x`, `GAP-*`)

| Id | Severity | Trigger |
|---|---|---|
| `EVS070` | warn | the instruction yields no testable rules |
| `EVS073` | warn | (`coverage_matrix.py`, discovery) skills the agent registers that no case loads with `load_skill`. Reported only when the agent registers skills and at least one case exists |
| `EVS075` | info | (`validate_evalset.py --agent-dir`) a case seeds a `session_input.state` key that no instruction placeholder, tool or callback in the agent reads: the seed probably has a typo, or the agent stopped using the key. Prefixes `app:` / `user:` / `temp:` are compared without the prefix |
| `EVS074` | warn | (`validate_evalset.py`) a case expects `load_skill` (or a prefixed `*_load_skill`) with a `skill_name` the agent does not register. Silent when the registered set is unknowable (a registry, GCS, a list built at runtime) or there is no `SkillToolset` |
| `GAP-BRANCH` | gap | fewer cases than branches + 1 |
| `GAP-RULE-<n>` | gap | a specific branch with no matching case |
| `GAP-SHAPE` | gap | no adversarial case, no multi-turn case, or too few narrow ones |
| `GAP-TOOLS` | gap | a tool no case ever exercises |

## Argument comparison semantics

Trajectory matching compares arguments as dictionaries, so:

- `2499` and `2499.0` are equal (both Python numbers);
- `2499` and `"2499"` are not;
- key order does not matter, nesting does.

---

Sources: `adk-python: evaluation/eval_case.py` (the per-model `extra` settings and
`Invocation.duration`, read on the 2.10.0 wheel), `evaluation/agent_evaluator.py`
(the empty-eval-set `ValueError`, 2.10+; absent from 2.9), `evaluation/eval_set.py`,
`evaluation/common.py`, `evaluation/local_eval_sets_manager.py`,
`evaluation/evaluation_generator.py`, `evaluation/trajectory_evaluator.py`,
`runners.py`, `tools/function_tool.py`, `flows/llm_flows/functions.py`,
`evaluation/_path_validation.py` (the drive-qualified rule, `29bb053`, in
`v2.13.0`, measured through `adk eval` on 2.12.0 and 2.13.0),
`evaluation/simulation/_llm_audio_user_simulator.py` and `LiveModelConfig`
(measured on 2.12.0 and 2.13.0), `MultiRunConfig` in the 2.14.0 wheel (`CFG072`,
`CFG073`; the pass-k errors of `CFG078` measured there; `PassKMultiRunCriterion` on
main `efc7717bf`, `5c7a8297e`; `CFG079`: `ToolParameterMatchCriterion` and
`evaluation/_tool_parameter_match_evaluator.py` at main `efc7717bf`, `04ba41209`, the registry error measured on 2.14.0),
`utils/instructions_utils.py` (`inject_session_state`),
`agents/base_agent.py` (`validate_sub_agents_unique_names`, `6031bb1`),
`evaluation/rubric_based_final_response_quality_v1.py` (`CFG075`: `<response_steps>`
in the prompt, read on 2.9.2 and 2.13.0),
`evaluation/rubric_based_multi_turn_trajectory_evaluator.py` (`CFG076`: the
`TypeError` measured on 2.13.0, fix `047815043` in 2.14.0),
`flows/llm_flows/tools/_agent_tools.py` (`AGT081`); `evaluation/eval_config.py`
(`CFG077`, `e9e8f6156`, in 2.14.0; the dropped key measured on 2.9.2 and
2.13.0); `cli/utils/agent_loader.py` (`ENV015`, measured on 2.9.2, 2.13.0 and 2.14.0) and
`cli/cli_create.py` (`3655990f6`, in 2.14.0); `tools/agent_tool.py` (`AGT082`, measured on
2.13.0 and 2.14.0, `4e0ac64e3`); `tools/function_tool.py` (`AGT086`, `_preprocess_args`,
measured on 2.9.2, 2.13.0 and 2.14.0; `82fe029`, `58332a2`);
`evaluation/llm_as_judge_utils.py` (`AGT087`, `get_text_from_content` measured on
2.14.0; `dd7161f7a`, in 2.15.0); `skills/prompt.py` and `tools/skill_toolset.py`
(`AGT083`, measured on 2.9.2 and 2.13.0); `AGT083` and `AGT084` motivated by
Weinmeister and Blount, "Five rules for evaluating agent skills before they bloat
your context window", Google Cloud Blog, 2026-11-03,
https://cloud.google.com/blog/topics/developers-practitioners/evaluate-agent-skills-before-they-bloat-your-context-window,
and Villani, "Cost per task: Using cheap classifiers to route across Gemini models
and thinking levels", Google Developers Blog, 2026-11-03,
https://developers.googleblog.com/cost-per-task-using-cheap-classifiers-to-route-across-gemini-models-and-thinking-levels/;
rubric atomicity
(`RUB006`) from Samborski, "Behind the scenes, two months later: How we ship
Google Agent Skills like products", Google Cloud Blog, 2026-10-29,
https://cloud.google.com/blog/topics/developers-practitioners/behind-the-scenes-two-months-later-how-we-ship-google-agent-skills-like-products;
`adk-docs: docs/evaluate/criteria.md`, `docs/evaluate/index.md`.
`EVS121`: `evaluation/llm_as_judge.py` and `evaluation/rubric_based_evaluator.py`
(the dropped verdict measured with a stub judge on 2.9.2, 2.13.0 and 2.14.0; fix
`e4f6c3a9c`, in 2.15.0, not in 2.14.0 or 2.14.1); `EVS122` and invocation-rubric loading:
`evaluation/local_eval_service.py`, `evaluation/eval_case.py` (2.13.0);
`AGT085`: `agents/llm_agent.py` (the `ValidationError` measured on 2.9.2, 2.13.0
and 2.14.0; `5e4f0e18c`, in 2.15.0); `EVS123` and `EVS124`: `evaluation/trajectory_evaluator.py` (`6e448cf59`) and
`evaluation/eval_case.py` (`825a3747e`), measured on 2.14.1 and main `287c0b0e6` (both in 2.15.0), `workflow/_node.py` (`199d95481`, `v2.4.0`).
`AGT088` motivated by Sam Saccone and Madhuri Garikapati, "Agent Distraction",
Google Developers Blog, 2026-11-06, https://developers.googleblog.com/agent-distraction/
(paraphrased; no figures reproduced). `EVY007`, `EVY011`, `EVY012`: `adk-recipes: tools/run_plugin_eval.py` at `9472726a7`. `AGT089`: `agents/mcp_instruction_provider.py` (`889ddd313`, in 2.15.0; 2.14.1 filled declared arguments from state). `AGT090`: `models/anthropic_llm.py` (`_build_anthropic_kwargs`, `_client_rejects_sampling`; 2.15.1 `debf43da4`, main `1c384506e`), probed with anthropic 0.78.0 to 2.14.0. `ENV016`: `evaluation/agent_evaluator.py` `_print_details` (`maxcolwidths=25`, `4284c6190`), fixed by `0cbbe7ca4` in 2.16.0 (`90c839560`; the 2.16.0 runner probes with the fix); reproduced with tabulate 0.9.0 on 2.9.2 and 2.11.0-2.15.1. `AGT091`: `workflow/_workflow.py` (`retry_config` `Field(frozen=True)`, `f04b5fe42`, in 2.16.0), the `ValidationError` measured on the 2.16.0 wheel and the assignment accepted on 2.15.1. `CFG080`: `evaluation/final_response_match_v2.py` (`_parse_critique`, `f9c5331fb`, in 2.16.0), labels and aggregation measured with a fake judge on the 2.15.1 and 2.16.0 wheels. `EVS036` and `transfer_to_agent`: `evaluation/evaluation_generator.py` (kept in actual tool calls), measured on 2.15.1 and 2.16.0 with `tests/integration/fixture/trip_planner_agent`. `AGT092`-`AGT094`: `plugins/multimodal_tool_results_plugin.py` and `save_files_as_artifacts_plugin.py` (`372c89a1a`), `workflow/_workflow.py` (`2fbd38dfb`), `evaluation/local_eval_service.py` (`0d3e18583`), each read and measured on the 2.16.0 wheel and main `edf3caa80`, reproduced on 2.16.1. `AGT095`-`AGT097`: `workflow/utils/_workflow_graph_utils.py` (`137176d22`), `labs/classifiers/`, `integrations/{openai,typesafe}/` (`2b46f6625`, `72988bf4b`), measured on 2.13.0-2.16.1 and main `328df69ee`; all six fixes in tag `v2.17.0` (`afe0a2529`), re-run on 2.17.1. `EVS042`: `tools/function_tool.py`, `tools/_function_parameter_parse_util.py`, measured on 2.9.2, 2.14.1, 2.16.1. `EVS126`: `evaluation/eval_case.py` (`SessionInput`), `evaluation/evaluation_generator.py`, `9101195ae` (in `v2.17.0`), measured on 2.9.2, 2.14.1, 2.16.1, 2.17.1 and main. `AGT099`-`AGT101`, `SIM035`, `CFG081`: `flows/llm_flows/extensions/_agent_transfer.py` and `utils/_model_name_utils.py` (`8921b94f3`, tag `v2.17.1`), `tools/tool_args_matcher/_semantic_arg_matcher.py`, `evaluation/simulation/` (the thinking config measured on 2.16.1, 2.17.0, 2.17.1), `9cce97796`, `workflow/_retry_config.py` (`0b1ab1175`) and `evaluation/rubric_based_final_response_quality_v1.py` (`e75abd740`) on main `0a39bd4e6`, measured on 2.16.1, 2.17.1 and main; issue #7379 read with `gh issue view`.
