# `adk` — Claude Code skills for Google ADK agents and evaluations

Eleven skills for building, reviewing and evaluating Google Agent Development Kit
(Python) agents. Checked against **ADK 2.17** (2.17.1); 2.9 compatible. Python is where
ADK's evaluation tooling lives, so these skills apply even when the production
service is written in Go, Java, TypeScript or Kotlin: the evals stay in Python.

The premise: an agent's instruction is a promise written in prose, and **eval
cases are the only form of that promise a machine can check**. Prose drifts
quietly; a case that stops passing says so. Every skill here exists to keep the
two in step — to get the promise written down as cases, to check the cases say
what their author meant, and to run them somewhere a failure is noticed.

## Install

Run these commands inside Claude Code:

```text
/plugin marketplace add alexaiarchitect/google-adk-skills
/plugin install adk@alexaiarchitect-adk
```

To try a local checkout without installing:

```bash
claude --plugin-dir /path/to/google-adk-skills
```

Then start with `/adk:adk` on any agent directory, or go straight to the skill you
want.

## The skills

| Skill | Use it to |
|---|---|
| `/adk:adk` | discover a project and route to the right skill |
| `/adk:agent-create` | scaffold an eval-ready agent, or add eval scaffolding |
| `/adk:agent-review` | review an agent statically against ADK 2.x rules |
| `/adk:agent-debug` | triage looping, stalling, wrong tools, flakiness |
| `/adk:eval-create` | write eval cases; capture golden traces; migrate legacy files |
| `/adk:eval-criteria` | choose metrics and thresholds; write rubrics |
| `/adk:eval-review` | validate evalsets and configs; measure coverage |
| `/adk:eval-run` | run evals with an exit code that means something |
| `/adk:eval-analyze` | explain results; measure reliability |
| `/adk:eval-simulation` | simulated users, personas, mocked tool backends |
| `/adk:eval-ci` | cost-tiered CI gates; evaluation maturity |

## How they behave

Every skill follows the same five steps: **discover** the project with a script,
**report** what it found, **offer options** with their cost, **confirm** with a
question, then **act and verify**. Nothing is written and nothing billable runs
before you answer.

Costs are always stated up front as a tier: `free` (deterministic, no model
calls), `judge` (Gemini judge calls, multiplied by the sample count), `vertex`
(the Vertex AI Gen AI Evaluation Service).

## Three things worth knowing before you start

**Bare `adk eval` is not a gate.** Through 2.12.0 it exits 0 whatever happened:
it prints a pass/fail summary and returns success either way. From 2.13.0 it
exits 1 when a case fails or none ran, but it still counts never-scored cases as
failures and cannot gate on a pass rate, on regressions against a baseline or on
a budget. Every gate in this plugin goes through a wrapper that reads the result
files instead, so its exit code is the one to trust on every version. A CI step
that calls the command directly is green forever on a 2.12 pin, and
`lint_workflows.py` reports it (`CI001`: an error below 2.13 or with no pin, a
warning from 2.13).

**The judge model defaults to a deprecated id.** Leave `judge_model_options` out
of a config and you get `gemini-2.5-flash` sampled five times per invocation.
Generated configs here always name the model and the sample count.

**A reference-based metric cannot score a simulated conversation.** There is no
fixed expected answer, so trajectory and response matching are unavailable. Keep
a separate config for simulated suites.

**ADK 2.10 added four metrics you cannot configure** (unchanged through 2.14). `tool_call_count_v1`,
`inference_call_count_v1`, `token_usage_v1` and `invocation_duration_v1` are
appended to every eval and reported as informational values — lower is better, no
threshold, no pass or fail. Naming one in `criteria` raises at run time, so this
plugin refuses it (`CFG070`) and reports the values in their own table.

**A judge grades the question its metric asks.** A rubric that asks whether the
agent called or checked something, scored by the final-response metric, is
graded through the final answer rather than as a question about the
trajectory (`CFG075`, info); a compound rubric grades
inconsistently (`RUB006`); and through 2.13.0 the multi-turn trajectory judge
crashes on agents with built-in tools (`CFG076`). Streaming tools only stream
under `run_live` (`AGT081`). The nightly workflow compares each run with its
baseline and fails on a drop in any scored metric's mean
(`compare_runs.py --max-mean-drop`), so drift raises an alert overnight
instead of surfacing in the next pull request; `lint_workflows.py` notes a
scheduled run without that step (`CI007`). Before a climb is trusted, the judge
itself is audited: its stability on repeated scoring, chance-corrected agreement
with human labels, one property per rubric, and two runs that differ only in
`judge_model` compared for divergence (`eval-analyze` `calibration.md`).

**What 2.14.0 fixed, and what the checks now say.** A top-level `parallelism`
key and `multi_run_config` are read from 2.14.0 (`adk eval --num_runs` and
`--parallelism` are new) and dropped silently by 2.13.0 (`CFG077`, `CFG072`); an
app directory named like `my-agent` is refused by 2.14.0's `adk create` and by
the loader on every version (`ENV015`); memory tools inside an `AgentTool`
search a fresh, empty store through 2.13.0 and the parent's memory from 2.14.0
(`AGT082`). Those warn only when the runner is 2.13.0 or older.

**Four checks added for 2.14.** `AGT086` (error): an `Enum`-typed tool parameter
compared with a string or `json.dumps`-ed; 2.14.0 passes the enum member, so the
comparison is always false. `AGT087` (warn): `include_thoughts=True`, a
`PlanReActPlanner` or a remote A2A agent in a project graded by a judge metric,
which reads the reasoning as part of the answer through 2.14.1. `CFG078`:
`pass_at_k` / `pass_hat_k` cross-run criteria, which make 2.14.0 and 2.14.1
refuse the whole config. `AGT088` (info): a task marker with a ticket reference
in an instruction or a skill's text, which can send the agent on a detour.
`AGT003` also catches `http_options.base_url` in `generate_content_config`, and
`AGT084` knows Gemini 4 ids.

**New in 2.15.0 (2026-11-19, `802db43ab`).** Every fix the pages used to track
on main shipped. A multi-turn case is scored against each turn's own rubric list
(`EVS121` drops to info); `LlmAgent(max_parallel_workers=...)` exists (`AGT085`
flags only a value below 1 or a missing `parallel_worker=True`); judges skip
thought parts (`AGT087` info); an expected call with no `args` key matches a
recorded `{}` and ADK's own confirmation calls are dropped from both sides
(`EVS123`, `EVS124` info). `pass_at_k` / `pass_hat_k` cross-run criteria load
(`CFG078` checks `k` against the run count), and `adk eval` prints a per-case
multi-run table with each case's pass-k values and every criterion's mean over
the set by default (no `--print_detailed_results` needed), and persists per-case
`multi_run_case_summaries` in the result file. `tool_parameter_match` gives
tool arguments partial credit (`CFG079` checks its `match_type` and matchers).
Every case keeps its session details, sync metric functions run in worker
threads, environments receive the calling context, gain a per-user or
per-session scope and name their working directory from the first request, a
buffered session service writes events in the background, a pre-created
`cached_content` seeds caching from turn 1, and dynamic instructions leave the
system instruction by default. Also new: Gemini 4 models get thinking levels
instead of default token budgets in the optimizers, simulators and semantic
argument matcher; the Gemini API defaults to `v1beta`; a model that refuses
explicit caching warns once and is not retried; the Visual Agent Builder is
removed. One new check: `AGT089` (info), an `McpInstructionProvider` without
`arguments=`, which from 2.15.0 sends the prompt no arguments instead of filling
them from session state.

**New in 2.15.1 (2026-11-24, `4798b7fe4`).** Four fixes. Claude sampling
settings no longer break every call: 2.15.0 and older pass `temperature`,
`top_p` and `top_k` straight to `messages.create`, which anthropic 1.0 and later
reject with a `TypeError` on every request; 2.15.1 drops them with a warning on
Claude API version 2026-10-21 and later (the anthropic 2.x default) and sends
them through `extra_body` otherwise. New check `AGT090` (error on 2.15.0 and
older, warn from 2.15.1, info when thinking or effort is on) flags those
settings on a Claude agent. Dynamic instruction routing now applies only where
the model handles it: live sessions, `support_cfc`, the Interactions API and
LiteLLM providers outside an allowlist go back to `system_instruction`, and the
experimental warning prints only when something is routed. The 2.15.0 change
that saved streamed `RemoteA2aAgent` output without `last_chunk` is reverted
(2.15.0 only), and an Apigee tool call whose arguments are not a JSON object is
dropped and reported as `MALFORMED_FUNCTION_CALL`. No eval or CLI change.

**New in 2.16.0 (2026-12-03, `90c839560`).** Everything the pages tracked as
main after 2.15.1 shipped. A `GroundingPlugin` (experimental) checks each final
text answer against fixed facts and attaches citations; a failed workflow child
is retried in place under `Workflow.retry_config`, a child's own policy replaces
the workflow's, and the field is frozen, so assigning it after construction
raises a pydantic `ValidationError` (`AGT091`: error on 2.16, info on 2.15.1 and
older as "breaks on upgrade"); a grid-search optimizer returns the Pareto front
over quality, tokens and latency; `AutoTracingPlugin` drops more credential-named
arguments from spans; `adk deploy agent_engine --update_if_exists` updates a
runtime by display name; the default A2A task store is bounded and serves a task
only to the user who created it; token-threshold compaction counts only the
first hop of a continued Gemini response; the pytest detail table renders empty
cells instead of crashing on them; google-genai 3.x is allowed (the `[eval]`
extra still resolves 2.34). For evals: `final_response_match_v2` reads
capitalised and multi-word judge labels, which through 2.15.1 were discarded as
not found, so one "valid" among four "Invalid" samples passed (`CFG080`, info on
a probed 2.15.1 or older), and `response_match_score` tokenises Thai, Lao, Khmer
and Myanmar text with digits instead of gluing them together. Without a probed
runner the checks now assume 2.16; pass `--adk-version 2.15.1` for a project
still on 2.15.x.

**New in 2.16.1 (2026-12-10, `cac3311a4`).** Three fixes: Gemini 4 Live models
take the Gemini 3 Live path, and `GoogleApiToolset` and `RestApiTool` reload a
rotated mTLS certificate and service-account token. Nothing in evaluation, the
CLI, workflows or plugins changed, so the bugs fixed in 2.17.0 below are live in
2.16.1.

**New in 2.17.0 (2026-12-17, `afe0a2529`).** Everything the pages tracked as
main after 2.16.1 shipped. Fixes for bugs live through 2.16.1: an MCP server's
tool list is read past its first page; two bundled plugins stop ending the plugin
chain when they have nothing to do; `Workflow(graph=...)` is validated like
`edges=`, instead of handing the next node `None` when nested; a custom
`EvalSetResultsManager` with the old three arguments keeps working when a case
runs more than once; `auth_config` given to `node()` or `build_node()` for
something already a node is kept or refused instead of dropped. The checks for
them, `AGT092` (plugin order), `AGT093` (`graph=`), `AGT094` (the results manager)
and `AGT095` (the dropped `auth_config`), now warn only on a runner at 2.16.1 or
older; without a probed runner they assume 2.17. Classifier routing gains several
questions per node and Vertex AI for `GeminiDecisionsClassifier`, whose default
model becomes `gemini-decision-2` (thresholds tuned on `gemini-decision-1` need
recalibrating, or pin `model="gemini-decision-1"`); on 2.16.1 the new arguments
are ignored or refused (`AGT097`), and two classifiers imported from
`google.adk.labs.classifiers` fail on every version (`AGT096`). For evals: a
rubric verdict is read from its first word, so one that merely contains "yes"
(an echoed `[yes|no]`) no longer passes; an evalset can seed earlier turns in
`session_input.events`, which 2.16.1 ignores without an error (`EVS126`);
environment simulation keeps one state per session instead of one per engine.
Two changes break callers: file URIs arriving over A2A reach the model only under
a `FileUriPolicy`, and an OAuth answer must carry the matching `state`. Also:
live sessions can update their instruction and tools mid-call, workflow resume no
longer replays a failed attempt's result, `BaseEnvironment.release()` frees an
environment, MCP skips mTLS for non-HTTPS URLs, a workflow tool that paused for
auth and then for confirmation no longer asks for the credential again, a
single-turn agent node runs over a buffered session service, and a request that
mixes a built-in tool (`google_search`, `url_context`, code execution) with
function tools goes to Gemini 3 or later through the Gemini API (per the commit,
those requests were refused before; Vertex AI requests are unchanged). Two
heuristic infos apply to every version: a confirmation gate whose error path lets
the call through (`AGT098`), and seeded session state named like the expected
answer (`EVS125`).

**New in 2.17.1 (2026-12-17, `a30fa28f4`).** Two changes. Gemini names without
a version number (`gemini-flash-latest`, `gemini-pro-latest`,
`gemini-flash-lite-latest`) count as current models (`8921b94f3`). Two things
follow for this plugin's own default model. An agent on one of those aliases
with a search tool (`google_search`, `VertexAiSearchTool` without
`bypass_multi_tools_limit=True`, `EnterpriseWebSearchTool`) and sub-agents it
can transfer to raises `ValueError` on its first turn through 2.17.0 and runs
from 2.17.1; on Gemini 1.x and 2.x ids it raises on every version (`AGT099`,
error; info for a search sub-agent that cannot transfer back to its parent). And
the user simulators, Environment Simulation and the semantic argument matcher
send those aliases a thinking level instead of the default thinking budget,
which upstream says Gemini 4 on Vertex AI rejects (`SIM035`, info, for a runner
before 2.17.1; the rejection was not measured here). LiteLLM proxy models also
receive the session id as a header (`012496b02`). A git build of main reports
2.17.1 too, and the checks treat it as that release; pass `--adk-version main`
to check against main instead.

**Main after 2.17.1 (`0a39bd4e6`, unreleased).** What the plugin acts on. An
`after_agent_callback` or `before_agent_callback` that only sets
`actions.escalate`, `transfer_to_agent` or `skip_summarization` has that action
dropped through 2.17.1, so a `LoopAgent` runs to `max_iterations`; writing a
state key in the same callback makes it take effect (`9cce97796`; `AGT100`,
warn through 2.17.1). `RetryConfig(exceptions=...)` given a string is split
into characters and never retries through 2.17.1, and main rejects it; a bare
exception class raises on every release (`0b1ab1175`; `AGT101`).
`rubric_based_final_response_quality_v1` cannot score a reply produced by a
`before_agent_callback` on 2.10.0-2.17.1 and the case comes back not evaluated
(`e75abd740`; `CFG081`, info). Metric results gain `rationale` and `metadata`
for the judge's reasoning, so 2.17.1 and older cannot load a result file main
wrote (`cf5334bf6`). Unknown keys under a YAML tool's `args` are dropped without
an error through 2.17.1 and refused on main (`cb2629cf9`); `token_usage_v1`
counts a LiteLLM reasoning model's reasoning tokens twice through 2.17.1
(`4959b1851`); `McpToolset(require_confirmation=...)` gates `load_mcp_resource`
only on main (`5c12a7feb`, read in source). One heuristic info for every
version: a tool parameter named `user_id`, `account_id`, `tenant_id` or
`customer_id`, which the model fills, so the caller's identity should come from
`tool_context` (`AGT102`).

**One check for the pytest path: `ENV016`.** With tabulate older than 0.10 in
the runner's environment (a 0.9.x pin or lock), `AgentEvaluator`'s detail table,
on by default, raises `TypeError: NoneType takes no arguments` after scoring on
every run of 2.10.0-2.15.1, so a pytest eval reports that instead of its
verdict and writes no CSV. Discovery and `run_pytest_eval.py` warn when the
project has a pytest eval file (info otherwise), `check_env.py` notes it; the fix is `tabulate>=0.10`,
`print_detailed_results=False` or ADK 2.16.0. `adk eval` is not affected.

**Two quiet costs the review names.** Two skills on one agent described in
mostly the same words (`AGT083`): the model picks a skill from its name and
description alone, so the broader one takes the other's requests. And a
`max_output_tokens` under 1024 on a thinking Gemini model (`AGT084`): the cap is
a ceiling on thoughts and answer together, so hard turns come back truncated.
Both are info findings. Separately, through 2.13.0 a user turn the agent answers
with no event aborts a whole `adk eval` run with no case scored; `run_evals.py`
recognises it and says what to change.

## Requirements

Python 3.10+ for the plugin's own scripts, which are **standard library only** and
never import `google.adk`. That is deliberate: a review has to work on a project
whose environment is broken.

Anything that actually runs ADK resolves an interpreter in this order:

1. `$ADK_PYTHON`
2. a virtualenv at or above the agent
3. the interpreter owning an `adk` on `PATH`
4. `uv run --with "google-adk[eval]==2.17.*"`

```bash
# either
brew install uv
# or
python3 -m venv .venv && .venv/bin/pip install "google-adk[eval]==2.17.*"
export ADK_PYTHON=.venv/bin/python
```

## Backend

Evaluation defaults to Vertex AI, configured in the **agent's own** `.env`, which
is the file ADK reads:

```dotenv
GOOGLE_GENAI_USE_VERTEXAI=TRUE
GOOGLE_CLOUD_PROJECT=your-project
GOOGLE_CLOUD_LOCATION=us-central1
MODEL_NAME=gemini-flash-latest
```

A Gemini API key works for judge metrics and for the Vertex-served ones too —
`safety_v1`, `response_evaluation_score`, `multi_turn_*` — because the evaluation
facade reads `GOOGLE_API_KEY` before any project. A project buys Workload
Identity in CI and the Vertex-hosted session, memory and artifact services, not
extra metrics. Check before you run a suite:

```bash
python3 skills/adk/scripts/check_env.py <agent-dir> --config <config>
```

## Beyond the evalset

Pages that fold a Google article into the plugin's own commands (the first five
added in the 2.13 sync, the next five in the sync with main after 2.13.0, the
next three in the sync with main through 2026-11-02, the next four in the sync
with main through 2026-11-04, the next two in the sync with main through
2026-11-05, the next one in the 2.14 sync, the next two in the 2.14.1 sync, the next two
in the 2.15 sync, the next one, covering two articles, in the 2.15.1 sync, the next two,
covering two articles, in the sync with main through 2026-12-01, the next one in the 2.16 sync, the next four,
covering three articles, in the sync with main through 2026-12-08, the next five, covering six articles, in the
2.16.1 sync, the last eight, covering nine articles, in the 2.17 sync):

| Page | Covers |
|---|---|
| `skills/eval-analyze/references/improvement-loop.md` | the five-stage improvement loop on this plugin's scripts, why whatever proposes a fix never grades it, deltas over absolute judge scores, one stable custom metric beside the adaptive ones, and what the hosted platform (`agents-cli eval`, online monitors) adds after launch |
| `skills/eval-simulation/references/user-simulation.md` | live and voice evals: `llm_audio` with its real defaults, `live_model_config`, voices and personas, `adk web`'s Live toggle |
| `skills/eval-create/references/case-taxonomy.md` | the `resume` category: simulating idle time by seeding `session_input.state`, hold-at-gate and proceed-from-step cases |
| `skills/agent-create/references/state-and-memory.md` | long-running agents: a step machine in state, `{key}` / `{key?}` placeholders, tools as checkpoints, resuming with a `state_delta` |
| `skills/eval-create/references/behavioral-tests.md` | policies as contracts: enforce outside the model, test the enforcement deterministically |
| `skills/eval-ci/references/merge-gates.md` | Day 0/1/2, the two merge rules (`--min-pass-rate`, `--max-regressions 0`), frozen golden suites, token/latency/tool-call budgets |
| `skills/eval-create/references/behavioral-tests.md` | pytest assertions on discrete actions, one failure mode at a time, batch pass rates (`gen_test_eval.py --behavioral`) |
| `skills/agent-create/references/skills-and-progressive-disclosure.md` | ADK `SkillToolset` skills: `SKILL.md` limits, L1/L2/L3, lifecycles, 2.12 script artifacts, activation evals |
| `skills/agent-create/references/context-engineering.md` | the compiled-view model: compaction, `include_contents`, agents as tools, artifacts |
| `skills/agent-create/references/live-agents.md` (new) | voice agents that never go silent: streaming and non-blocking tools, `stop_streaming`, barge-in, `response_scheduling`, why their evals need `live_model_config` (`AGT081`) |
| `skills/eval-analyze/references/improvement-loop.md` | hill-climbing: per-case tables over means, a constant judge across model swaps, scheduled runs that alert on a drop, trajectory over summary, live and plan-only runs, golden sets |
| `skills/eval-criteria/references/rubric-authoring.md` | atomic expectations (`RUB006`), action rubrics need a trajectory view (`CFG075`), built-in tools and the multi-turn judge (`CFG076`) |
| `skills/eval-ci/references/merge-gates.md` | cheap deterministic gates first, a fresh eval report per PR, expensive suites on demand, the `agents-cli eval` mapping |
| `skills/agent-create/references/workflow-graphs.md` | remote A2A steps: an explicit step enum, an unreachable remote held for manual review, deterministic validators audited by repetition |
| `skills/eval-analyze/references/calibration.md` | auditing the judge: five biases, stability, chance-corrected agreement, decomposed rubrics, two judges compared with `compare_runs.py` |
| `skills/agent-create/references/context-engineering.md` | heavy generation (a UI catalog) in its own sub-agent, client-side validation, retry with the error then fall back |
| `skills/agent-create/references/app-and-plugins.md` | tiered actions: read-only tools unattended, changes behind `require_confirmation`, constraints in the execution layer rather than the prompt |
| `skills/agent-create/references/skills-and-progressive-disclosure.md` | evaluating skills: trigger collisions and negative sibling cases (`AGT083`), paired with/without runs at three repetitions, deleting a skill that is pure context tax, clean sandboxes, habits over documentation, a thin discovery skill |
| `skills/agent-review/references/model-policy.md` | an output cap is not a thinking budget (`AGT084`), a fast model at low thinking before a router, caches per model; `workflow-graphs.md`: classifier routing with one yes/no question per factor and cost per successful task |
| `skills/eval-ci/references/merge-gates.md` | gate, then score: hard checks first, correctness, efficiency and security kept apart, per-constraint versus per-case rates, a held-out set; long-horizon deliverable cases in `case-taxonomy.md` |
| `skills/agent-create/references/skills-and-progressive-disclosure.md` | a discovery skill that loads specialised skills on demand, guardrail skills that validate CLI syntax before a state-changing call |
| `skills/adk/references/environment.md` | what ADK 2.12 loads lazily and why a server needs a warm-up request; `eval-analyze` `reliability.md`: timing a speed change with an instant model, a hidden benchmark, identical requests and medians, then reviewing what an agent proposed; ADK's own `.agents/skills` as the L1/L2/L3 example |
| `skills/eval-analyze/references/improvement-loop.md` | automated prompt or skill search: paired candidate and baseline runs, a holdout the search never sees, the answer leak, plateaus and slow model windows; held-out cases in `merge-gates.md` |
| `skills/agent-create/references/context-engineering.md` | pruning what the agent reads: task markers for closed tickets, obsolete specs and stale docs in instructions and skill references cause unprompted detours; check the ticket and file history before deleting (`AGT088`; also `skills-and-progressive-disclosure.md`, `diagnosis.md`) |
| `skills/eval-create/references/case-taxonomy.md` | injected-instruction cases: a tool result that carries an instruction, graded on the final state by a deterministic check, each run labelled never read, resisted or carried out; a benign baseline first (`behavioral-tests.md`); detection reported over carried-out and over all harmful runs, no-result sessions apart (`eval-analyze` `reliability.md`); tiered layers in `agent-create` `app-and-plugins.md` |
| `skills/agent-create/references/app-and-plugins.md` | semantic policies at the gateway: dry-run first, a description on every tool, the facts a policy needs in the instruction, hard bounds kept in a callback (also `eval-ready-architecture.md`); cross-cloud anomaly findings as tool-scoping rules: rate-limit listing tools, check refund arguments against pasted override text (`eval-create` `behavioral-tests.md`), the telemetry setup for agents outside Google Cloud (`agent-debug` `evidence.md`, `eval-ci` `maturity.md`) |
| `skills/agent-debug/references/evidence.md` | production sessions in BigQuery: full tool-invocation trees and per-turn token splits from `BigQueryAgentAnalyticsPlugin`; deciding what conversation content is logged (`agent-create` `app-and-plugins.md`); eval results beside production telemetry and clustered recurring failures (`eval-analyze` `improvement-loop.md`) |
| `skills/agent-create/references/app-and-plugins.md` | the gateway layer outside the agent process: a default check that each tool call matches what the user asked, dry-run verdicts in the logs before enforcement, one registered identity per agent instead of a shared key, `ModelArmorPlugin` as the in-process counterpart (also `agent-review` `review-checklist.md`, `eval-create` `behavioral-tests.md`) |
| `skills/eval-criteria/references/custom-metrics.md` | a custom metric over what a query tool returned: results read with `get_all_tool_responses` (actual invocations have no `.tool_responses`), aliases, column order and precision normalised, numeric-looking ids kept as strings, row order only for a ranking, optional extra columns; `ignore_args` on the trajectory beside it (`metric-catalog.md`) |
| `skills/eval-create/references/trap-mocks.md` | fixtures for data agents: several distinct rows so a wrong query cannot match, seeded synthetic data with recomputable answer keys, decoy queries for common mistakes, questions about invented metrics as hallucination cases; seeded generation in `eval-simulation` `environment-simulation.md`, ranking configurations by trend in `eval-analyze` `improvement-loop.md` |
| `skills/eval-create/references/behavioral-tests.md` | runaway token use: spike, self-summary and loop cases graded on per-case model calls, tool calls and tokens, with a heavy legitimate twin a flat cap would fail; token-misuse findings replayed as cases (`agent-debug` `evidence.md`), a callback that ends a flagged session (`agent-create` `app-and-plugins.md`), efficiency metrics read against each case's own budget (`eval-criteria` `metric-catalog.md`) |
| `skills/eval-simulation/references/user-simulation.md` | users who know more than they say: state the agent must infer, events on a timeline, runs that span days without a virtual clock, retrying from just before a late failure; a user whose state changes (`personas.md`); memory that keeps too little or too much (`eval-create` `memory-tests.md`) |
| `skills/eval-analyze/references/calibration.md` | keeping the judge's evidence honest: product guides instead of one score, no hindsight, findings that point at a message and a tool call, claimed changes no tool made |
| `skills/eval-ci/references/tiered-pipeline.md` | proving a new regression case: it must fail on the agent without the fix and pass with it; lessons approved by people and loaded by failure class (`eval-analyze` `improvement-loop.md`) |
| `skills/agent-create/references/app-and-plugins.md` | background callers: two separate grants, no broad project roles, keyless identity; a release check that an ungranted caller is refused (`eval-ci` `shadow-rollout.md`) |
| `skills/agent-create/references/workflow-graphs.md` | decision models: routing and gating as typed classification, where each classifier is imported from (`AGT096`), a labelled set per decision point, thresholds from the cost of each error; a confirmation gate on a call's arguments that fails closed (`app-and-plugins.md`, `AGT098`); pass, confirm and classifier-down cases (`eval-create` `managing-evalsets.md`) |
| `skills/eval-create/references/trap-mocks.md` | sealing the eval environment: no answer in fixture ids or seeded state (`EVS125`), canaries in the answer key, mocks that cannot succeed silently, a grader the agent cannot edit (two articles); independent judges and their override rate (`eval-analyze` `calibration.md`); an agent's own report checked against the trace (`behavioral-tests.md`) |
| `skills/agent-create/references/live-agents.md` | evaluating voice and video agents: time-aligned recordings, turn-taking, state-changing actions, pronunciation, what the user heard before a barge-in |
| `skills/eval-analyze/references/calibration.md` | tuning metrics to a domain: expert labels, a held-back set while revising rubric wording, failures caught and passes kept counted apart, rerun before editing; conditional rubrics that pass when their condition never comes up (`eval-criteria` `rubric-authoring.md`); one sub-agent per check, checks combined in code (`custom-metrics.md`); the adaptive judge as triage (`improvement-loop.md`) |
| `skills/eval-ci/references/workflows.md` | `agents-cli eval grade` gates only with `--fail-under` |
| `skills/agent-create/references/runtime-controls.md` (new) | limits in callbacks, not the instruction: a loop breaker over `temp:` state with polling tools exempt, a spend cap with a transaction guard, `ReflectAndRetryToolPlugin` kept away from non-idempotent writes, identity from `tool_context` (`AGT102`), the eval case and benign twin for each; the loop fix in `agent-debug` `failure-shapes.md` now points here |
| `skills/eval-create/references/adversarial-cases.md` | someone else's id named in the request (`AGT102`), a value the user volunteers that the agent stores without its check; a constraint that never reaches a sub-agent wrapped as a tool (`memory-tests.md`) |
| `skills/eval-create/references/golden-traces.md` | agents that write need an end-state check in code and a trajectory grader; each grader checked on a do-nothing run and a reference run before the first paid run (`eval-review` `quality-review.md`, `eval-criteria` `custom-metrics.md`); an ablation read from the trajectory (`agent-create` `skills-and-progressive-disclosure.md`) |
| `skills/eval-analyze/references/reliability.md` | comparing two versions: the unchanged agent's run-to-run noise first, the same case-set revision, efficiency only on cases both pass, process counters (no-tool turns, answers without the query, first-call solves), a paired test before claiming a gain |
| `skills/eval-ci/references/maturity.md` | promoting a searched candidate through three gates (same cases, fresh cases, sealed cases under harm limits that veto any score), a log of rejected candidates, a simulated user from another model family (`eval-simulation` `user-simulation.md`), a named owner who acts on a regression |
| `skills/eval-analyze/references/diagnosis.md` | findings from production sweeps: clusters checked against full transcripts, citations instead of confidence, unchecked sessions never counted clean, random sampling beside anomaly filters; replayed turns drift once outside state moves (`agent-debug` `evidence.md`, which also corrects what `--replay` takes) |
| `skills/eval-ci/references/shadow-rollout.md` | scoring live turns off the request path, one score per invocation id so a retried job cannot count twice, load tests that change one setting at a time |
| `skills/eval-criteria/references/custom-metrics.md` | assertions on a generated query and its returned rows, a judge only for nuance (one sentence) |

The `adk-recipes` three-layer layout and its plugin-skill `EVAL.yaml` format are
in `skills/adk/references/layouts.md` and `skills/eval-create/references/managing-evalsets.md`.

## Layouts

All three are detected automatically:

```
recipes:  <project>/app/agent.py          + <project>/tests/eval/{eval_config.json,evalsets/}
flat:     <agent>/agent.py                + <agent>/{*.test.json,test_config.json}
src:      <project>/src/<pkg>/agent.py    (agents-cli projects; `src/` is the agents dir)
```

agents-cli datasets (`tests/eval/datasets/*.json` with `tests/eval/eval_config.yaml`)
are detected and listed, but not read or validated: they are not ADK evalsets.

The difference that matters: in the flat layout `test_config.json` sits beside the
evalset, so `adk eval` finds it. In the recipes layout the config must always be
passed with `--config_file_path`.

## Development

```bash
python3 -m pytest tests -q          # the plugin's own tests
claude plugin validate . --strict
# the skills' own behavioural suite (Claude Code 2.1.318+), smoke run:
claude plugin eval . --scaffold --allow-tools Bash Write Edit --trust-plugin \
  --runs 1 --ablation with-without --max-cost-usd 30 --threshold 0.8 --no-publish
```

Each case in `evals/` runs with and without the plugin: a delta of zero means the
skill never fired, and two equal passes mean the skill adds nothing. Case layout
and how to read a run: [`evals/README.md`](evals/README.md).

Scripts are exercised as subprocesses, the way a skill runs them. ADK-backed
scripts run against a fake interpreter in `tests/fixtures/bin/`, so the suite
needs no network and no credentials.

CI comes from [alexaiarchitect/plugin-ci](https://github.com/alexaiarchitect/plugin-ci)
(reusable workflows pinned by commit in `.github/workflows/ci.yml`): pytest on
Ubuntu and macOS, `claude plugin validate --strict`, ruff, shellcheck and shfmt,
actionlint and zizmor, the pre-commit hooks in `.pre-commit-config.yaml`, Cisco
skill-scanner over `skills/` (`.skill-scanner-policy.yaml` holds the scoped
suppressions, each with a reason and, except the two local-bytecode-cache entries,
an expiry) and gitleaks over the history. Locally: `pipx install pre-commit &&
pre-commit install`; the `plugin-pytest` hook runs the suite with the first
Python that can import pytest (`.venv/bin/python` is tried before `python3`, or
set `PLUGIN_CI_PYTHON`), and the skill-scanner hook needs a `python3.13` on PATH.

## Attribution

ADK behaviour is cited from `google/adk-python`, `google/adk-docs` and
`google/adk-recipes` (Apache-2.0) — see `THIRD_PARTY_NOTICES.md`. Every reference
page ends with the files it was distilled from, so any claim about ADK can be
checked.

The context-caching, eval-engineering, shadow-rollout, merge-gates,
behavioural-tests, skills, context-engineering, layouts, improvement-loop,
user-simulation, case-taxonomy, state-and-memory, workflows, maturity,
rubric-authoring, live-agents, workflow-graphs, app-and-plugins, eval-ready-architecture, model-policy, review-checklist, environment, environment-simulation, custom-metrics, metric-catalog, trap-mocks, evidence, reliability, calibration, personas, memory-tests, triage, tiered-pipeline, shadow-rollout, managing-evalsets, runtime-controls, failure-shapes, golden-traces, quality-review, adversarial-cases and diagnosis pages draw on
Google-authored articles (on context caching in agent harnesses, continuous
evaluation, eval-driven development at Firebase, moving past the vibe check,
harness engineering, building ADK agents with skills, context-aware multi-agent
design, the `adk-recipes` tour, the agent quality flywheel, live and voice
evaluation, long-running resumable agents, the Agent Platform evaluation GA,
Agents CLI for any framework, ADK in five languages, zero-trust agents,
hill-climbing with Agents CLI evaluation, four eval-engineering lessons,
shipping Agent Skills like products, voice agents that never go silent,
cross-language A2A teams, governed self-evolving agents, evaluating agent
skills, cost per task with classifier routing, Physical-Engineering's Last Exam,
the Google Cloud Developer plugin, optimising ADK's own codebase overnight,
an agent skill optimizer, agent distraction by stale code comments, a hands-on
guide to agent anomaly detection, sizing node pools for agent sessions,
anomaly detection for agents on other clouds, semantic governance policies,
intent-hijacking checks at the gateway, agent identity and gateways across
Workspace and Google Cloud, a data simulator for testing data agents, custom
metrics for NL2SQL agents, catching token misuse with anomaly detection,
longitudinal simulations of a health coach, a bug-fixing agent that proves its
patches, machine-to-machine access to Gemini Enterprise agents, decision models
in ADK, guardrails for multi-agent coding loops, a reference architecture for
voice and video agents, agent workloads declared once with AX, tuning evaluation
metrics to an agent's domain, other frameworks under Agents CLI, an ambient
quality agent for production sessions, evals for Conversational Analytics agents,
how Google builds and tests Agent Skills, sandbox agents evaluated with Harbor,
choosing ADK runtime controls, support agents on ADK and Cloud SQL, patterns for
self-evolving agents, RL fine-tuning Gemma 4 for conversational analytics, and
real-time evaluation of production turns; sixty-one in all), paraphrased and
cited by title and URL; the list is in `THIRD_PARTY_NOTICES.md`.

The evaluation practices described here — trajectory over final answer, the case
taxonomy, the branch-coverage rule, restraint rubrics, pass@k, the failure
taxonomy, the maturity ladder — were informed by the LinkedIn Learning course
*Evaluating AI Agents with Google ADK* by Jigyasa Grover, recommended as
background reading. Its exercise files are not redistributable, so nothing from
that repository is included: every reference, template and fixture here is
original work, and the fixtures use an unrelated domain.
