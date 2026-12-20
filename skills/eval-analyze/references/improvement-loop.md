# The improvement loop: from a failing suite to a better agent

A suite that fails tells you the agent is wrong somewhere. Getting from there to a
better agent is its own loop, and it goes wrong in predictable ways: the fix is
graded by whoever wrote it, one noisy score is read as progress, or a metric that
rewrites itself between runs is used to compare two runs. This page sets out the
loop with this plugin's scripts, how to read and schedule it, and what Google's
hosted evaluation platform adds once the agent is live (the `agents-cli eval`
mapping is in `/adk:eval-ci` `merge-gates.md`).

The five-stage shape and the separation rule come from Google's quality-flywheel
post; the after-launch capabilities from the Agent Platform evaluation GA post
(sources below). The mapping onto ADK and onto these scripts is ours.

## Five stages, five scripts

| Stage | What happens | Here |
|---|---|---|
| 1. Prepare data | cases from captured sessions, written by hand, or synthesised by a user simulator | `/adk:eval-create` `gen_cases.py`, `session_to_evalset.py`; `/adk:eval-simulation` `gen_scenarios.py` |
| 2. Run inference | the agent runs every case and leaves a trajectory | `/adk:eval-run` `run_evals.py` (skip it when grading traces you already have) |
| 3. Grade | metrics score each trajectory | the config's `criteria` and `custom_metrics`, written by `/adk:eval-criteria` |
| 4. Analyse failures | read verdicts and rationales; group failures | `summarize_results.py` (quadrant, first divergence, rubric ids); `calibration_sample.py` for the passes |
| 5. Change one thing, compare | a targeted fix, then stages 2 to 4 again against the previous baseline | `compare_runs.py <baseline> <candidate> --min-pass-rate P --max-regressions 0` |

Stage 3 is the only one that always runs: when production traces already exist,
there is nothing to infer, only something to grade. Stage 4 is where most of the
time goes. With a handful of failures, read each one; past roughly ten, group
them first — by quadrant and divergence point from `summarize_results.py`, then
by the shapes in `/adk:agent-debug` `failure-shapes.md` — so that one fix
targets a cluster rather than one case.

Expect several passes before a metric moves. A case still red after one change has not proved the change useless; one that turned green while another turned red has proved nothing yet.

## The proposer never grades its own fix

Whatever proposes a change — a person, an automated optimiser, a coding agent such as the one running this plugin — must not also be the thing that says the change worked. An optimiser that scores itself learns to satisfy the score.

In this plugin that is a protocol rule, not advice:

- **The assistant proposes.** An instruction sentence, a tool description, a threshold — offered as a numbered option with its cost, never applied silently.
- **The scripts and the judge grade.** `run_evals.py` and the config's metrics produce the verdict; `compare_runs.py` turns two verdicts into a delta. The assistant reports what they printed and does not restate a result it would prefer.
- **The user approves.** Nothing is kept until the comparison has been shown and the user has said yes.
- **The cases are not the proposer's to edit.** Changing a golden case so the candidate passes is grading by deletion; `manage_cases.py` refuses it on a frozen suite (`EVS120`), and `/adk:eval-ci` `merge-gates.md` explains why.
- **A new case has to fail without the fix.** Whoever writes both the fix and its test can write a test that never touches the bug. Google's bug-fixing agent (Jia, Liu and Jacobson, below) puts every patch through one gate: a critic that starts from a clean context reads it first, then the new test must pass with the fix and fail with it reverted. Here: run the new `regression_*` case on the old agent and on the new one (`/adk:eval-ci` `tiered-pipeline.md`), and let a fresh session, not the one that wrote the fix, review the change.
- **Lessons are proposals too.** That agent keeps what it learned in a store sorted by kind of defect: a reflection step drafts a lesson from failed attempts and review comments, people approve it, and a run loads only the entries for the defect at hand, because one prompt holding every lesson ends up long and contradictory. Rules that belong to one team's code sit in a short file next to that code. In ADK a skill per failure class (`SkillToolset`, loaded on demand) has that shape; a growing instruction does not.

The same rule covers a harness that patches the agent itself: a recap of Google's DevFest workshops describes self-patching harnesses that update runtime behaviour only after an eval passes the change. That is the only safe shape: the patch is a proposal, the frozen suite is the gate, and nothing ships on the patcher's own say-so.

## Trust the delta, not the number

A model-based score is a judgement, not ground truth. The post's phrase is "treat the scores as a strong directional signal": a 0.64 on its own means little, but the same suite scoring 0.64 before and 0.81 after, with no case flipped to failed, means a lot. So:

- compare a candidate with a baseline from the same suite, config and judge, never with last month's number;
- gate the merge on the comparison (`compare_runs.py --max-regressions 0`), and on a floor (`--min-pass-rate`) only as a backstop;
- when a judge metric is involved, compare batches (`run_evals.py --runs 5`, `pass_at_k.py`) rather than single runs, or one noisy run decides.
- when a change is about cost (a cheaper model, a router, a lower thinking level), compare **cost per passing case** — every token the run spent, retries and thinking included, divided by the cases that passed — not price per token; `summarize_results.py`'s token columns give the numerator.
- when you rank agent configurations on synthetic or simulated data, rank them by the direction each moves against a shared baseline, not by their absolute scores: such a test bed is built to reproduce which way accuracy moves on real data, not the real-data number (Sharma and Pedapudi, below; fixtures in `/adk:eval-create` `trap-mocks.md`).

## Adaptive metrics need a stable partner

ADK's adaptive judges — the managed `multi_turn_task_success_v1` and
`multi_turn_trajectory_quality_v1`, and per-case rubrics generated for each
prompt — write their criteria afresh for every case and run. That makes them good
broad health signals and poor before/after instruments: the rubric that failed
the baseline may not be the rubric that scores the candidate.

Pair them with **one stable custom metric for the behaviour under change**,
whose rule is fixed for the length of the experiment:

- a code metric where the property is checkable — scaffold it with
  `/adk:eval-criteria` `gen_custom_metric.py --name ... --kind sync`;
- or a single fixed rubric sentence on `rubric_based_final_response_quality_v1`,
  scored yes or no.

Give it named outcomes you can count (for a revision request: honoured, ignored,
partly honoured, no revision asked), and decide the action threshold before the
first run — the post acted when more than a fifth of cases came back "ignored".
A task-success score of 0.80 can hide the one criterion out of five you were
trying to fix; a count of "ignored" cannot. Treat the adaptive judge as triage
(Melnyk and Sood, below): its verdict can flip between identical runs, and it can
fail a session whose right outcome was that nothing happened (a declined card
reported plainly) or accept a refusal no tool forced. Do not climb on it or alert
on each failure it reports, but keep it running: it finds what fixed checks miss.

## Make sure the judge can see the tools

A judge that does not know which tools the agent has will mark legitimate calls
as unexpected. ADK's rubric and groundedness judges read the tool declarations
from the invocation's `app_details`, which `adk eval` records during inference;
an invocation without them is presented to the judge as "Agent has no tools."
That happens when grading traces recorded elsewhere, or a custom LLM-judge
metric that builds its own prompt. Check the judge's input before trusting a
trajectory-quality drop, and when the declarations cannot be supplied, compare
runs on task success and the stable custom metric instead of trajectory quality.

## Two worked examples, in the expense-claim domain

**Stale values in the final reply.** A claimant files CLM-000412 for 900 dollars,
then says "sorry, make that 650". The agent calls
`submit_claim(claim_id="CLM-000412", amount_usd=650)` — the state is right — and
then writes "Your claim for 900 dollars has been submitted." Trajectory metrics
pass; a task-success judge scores it high because four of five criteria hold.
The stable metric is a code check: the amount in the final reply equals the
`amount_usd` of the last `submit_claim` call in `intermediate_data`. Twenty
revision cases (amount, cost centre, category, date, a withdrawn claim) give a
countable "ignored" rate. The fix is one instruction rule — reconcile the final
reply with the latest value the user gave — and `compare_runs.py` shows whether
the ignored rate fell without flipping any other case.

**A disclosure footer nobody wrote.** The instruction says every reply ends with
the tools used ("Tools used: lookup_policy, submit_claim"). A broad run with no
hypothesis shows the work is right in nearly every case and the footer is in
almost none — a failure no trajectory metric can see. The stable metric is a
regex over the final reply; the fix is a short, explicit paragraph naming the
footer's exact form. A rule that was 0% compliant can reach near-100% in one
cycle; a guard case keeps it there.

## After launch: the same metrics, on live traffic

Google's Agent Platform evaluation service (generally available) uses one engine
and one set of metrics in development and in production. What it adds beyond a
local suite:

| Capability | What it does | The local counterpart |
|---|---|---|
| Experiments | a dataset plus metrics plus scores, run locally or server-side with artefacts kept in Cloud Storage | an evalset, a config and `.adk/eval_history/`; `--eval_storage_uri gs://` |
| Online monitors | grade a sample of live traffic or Cloud Trace traces continuously, with dashboards and drift alerts | none in this plugin; the shadow gate in `/adk:eval-ci` `shadow-rollout.md` scores a revision before it takes traffic |
| Issue clustering | groups failures against a failure taxonomy you supply | `summarize_results.py` quadrants plus `failure-shapes.md`, by hand |
| Case generator, user and environment simulators | synthesise cases from instructions and tools, play personas, mock tool backends | `/adk:eval-simulation` |
| Metric registry | built-in, adaptive-rubric and custom (code or judge) metrics, versioned per organisation | `custom_metrics` in a config under version control |

Using the same metric names in development and production is what closes the
loop: a monitored drop in task success arrives as traces, the failing ones
become `regression_*` cases (`session_to_evalset.py`), and the next change is
graded on them locally. That is maturity **L4** in `/adk:eval-ci` `maturity.md`.

**Put the eval results beside the telemetry.** When production sessions already land in BigQuery (`BigQueryAgentAnalyticsPlugin`, `/adk:agent-debug` `evidence.md`), load each suite run into a dated table in the same dataset: then one query sets a case's pre-release score next to how the same behaviour fares on live traffic, and a change that passed locally but regressed in production shows in one place. Cluster recurring production failures there too (summarise error rows with a model, embed them and group near neighbours), and turn each large cluster into one `regression_*` case rather than one case per session, after checking it against full transcripts and with unscored sessions kept out of the clean count ([diagnosis.md](diagnosis.md)); when a judge's scores are loaded beside the telemetry, key each by invocation id so a retried scoring job cannot count twice (`/adk:eval-ci` `shadow-rollout.md`).

## Read the per-case table, not the mean

Google's hill-climbing walkthrough makes the point with two unrelated changes:
a persona prompt pasted in by mistake, and a swap to a cheaper model. Both cut
the mean by the same amount. The per-case view told them apart: the bad prompt
made the agent stop calling its weather tool and invent conditions, while the
cheaper model held the tool cases and hedged on an off-topic question. The same
number, two different decisions — revert the first; weigh the second against
how often production traffic looks like the case it broke. The bad prompt also
compiled and passed lint, unit and type checks; only the eval saw it.

- Read `compare_runs.py`'s per-case deltas before its summary line; a flat mean can hide a fixed case and a broken one.
- **Keep the judge constant across a model swap.** Change the agent's model and the judge's together and the delta measures both. Pin `judge_model_options.judge_model` for the length of the experiment. A constant judge is only as good as its audit: check its stability and, on a schedule, run a second judge beside it (`calibration.md`, "Audit the judge").
- A fair model comparison is each model with its own best prompt: a cheaper model plus a tuned prompt against the stronger model plus its prompt, on the same suite and judge.
- Keep the full result files; a per-case table cannot be rebuilt from a score.

## Schedule it, and alert on the drop

Run a larger regression set nightly (`/adk:eval-ci` `gen_workflows.py --tier nightly`, baseline result files committed under `--baseline-dir`) and compare: `compare_runs.py <baseline> <candidate> --max-mean-drop D` exits 1 when a scored metric's mean falls by more than `D`, and the scheduler turns that exit code into the alert. Alert on a drop, not on a low absolute: a suite at 0.7 for months is a known state, a fall from 0.85 to 0.7 overnight is news. The hosted counterpart is `agents-cli eval compare` plus a threshold script; the walkthrough's own warning applies to both — "A file nobody looks at is not an alert."

`agents-cli eval optimize` (GEPA) hill-climbs the prompt only, for ADK projects only, and can overfit to the wording of the metric it climbs. Treat its output as a proposal: in this plugin's protocol it is the proposer, the frozen suite and the user are the graders.

## Grade the trajectory, not the summary

A judge that reads only the final reply grades the agent's closing pitch. In
Google's plugin-evaluation lessons, a rubric asked whether the agent checked a
command's syntax before running it; the agent did, as its first step, but its
reply talked about data loss instead, and the reply-only judge failed it. That
applies to any judge that truly sees only the reply (a custom or hosted judge,
`final_response_match_v2`). ADK's `rubric_based_final_response_quality_v1`
does see the tool calls, but only as evidence for the final answer. So a rubric
that asks "did it call / run / check X" belongs under
`rubric_based_tool_use_quality_v1` or beside a trajectory metric;
`validate_config.py` notes it (`CFG075`, info) otherwise.

Keep turn structure when reading a failure: tools dispatched together in one
turn can run before guidance that arrives in the next (a skill's instructions,
a retrieved policy), which a flattened call list hides. Read `intermediate_data`
per invocation and `analyze_trace.py` per event.

## Live and plan-only runs

The same lessons pair two conditions. A **live** run (sandboxed credentials,
real tools) tests execution and restraint, but stops at the first permission
error. A **plan-only** run (no credentials; the agent explains what it would
do) exposes the reasoning a live run cut short; about half their important
findings came from the difference. Here: keep a plan-only variant of the
evalset for agents with destructive tools — the same prompts, the destructive
tools mocked by environment simulation or replaced by a "describe your plan"
turn, graded by rubric — and diff its failures against the live suite's.
`--dry-run` and `--no-backend` are not plan-only runs; they never call the
model.

## Automated search over a prompt or a skill

An optimiser that rewrites an instruction or a skill and keeps what scores better is the proposer at scale, so the rules above apply with more force. Google's skill-optimizer write-up (Nardini and Nawalgaria) treats the skill text as the thing searched and the agent's runs on real tasks as the judge, and its section "Make the score trustworthy" comes down to:

- **Paired baseline runs.** Every candidate runs beside the current version on the same cases in the same window, and the score is the difference; a candidate run alone mostly measures how slow the model was that hour.
- **A holdout the search never sees.** Keep a slice of cases out of the loop and check only the winner on it; a big gain on the search cases that disappears on the holdout is a leak (the candidate has learned the answers), not an improvement.
- **Feedback, not just a score.** Short notes on why each failed case failed are what the proposer learns from; `summarize_results.py`'s per-case table and rubric verdicts are that note.
- **Operations.** Pause scoring when model latency spikes, cap or rotate full run logs before they fill a disk, and stop when several rounds bring no better candidate; the search plateaus.

The user still approves the winner here, with the holdout comparison in front of them.

**New in 2.16.0 (`90c839560`): a grid search in ADK.** `GridSearchAgentOptimizer` (`276b7e0e6`; not exported from `google.adk.optimization`, so import `GridSearchAgentOptimizer, GridSearchAgentOptimizerConfig` from the private `google.adk.optimization._grid_search_agent_optimizer`; experimental flag `GRID_SEARCH_AGENT_OPTIMIZER`, on by default) clones the agent once per grid point with `clone_agent_with_params` (`d723cb87b`; keys such as `model`, `instruction`, `generate_content_config.temperature`, `generate_content_config.thinking_config.thinking_budget`, `sub_agents.<Name>.<field>`, `tools.<Name>.<field>`; upstream issue #8418, open through 2.16.1 and fixed in 2.17.0 by `116767aef`: an override can silently miss or overreach when one agent is used at two levels of the tree, when a `BuiltInPlanner` also sets thinking, or when two agents share a name, so check a candidate's resolved config before trusting its score; 2.17.0 refuses duplicate names with `ValueError`), scores every candidate on the same examples through a sampler such as `LocalEvalSampler` (the `train` split by default, `max_concurrent_candidates=4`), and returns the feasible Pareto front over quality (higher) and mean total tokens per example and mean seconds per turn (lower, from `token_usage_v1` / `invocation_duration_v1`; a candidate that reports none counts as worst). `min_quality_score`, `max_total_tokens` and `max_latency_sec` bound the front; `quality_metric` may not name an efficiency metric (`ValueError`). Through 2.16.1 it is exhaustive, not adaptive (2.17.0 adds an opt-in `scheduler="successive_halving"`, `a6ece03cb`, which falls back to exhaustive on a small grid and refuses the token and latency bounds), and it scores on the examples it searched, so the holdout rule above still applies. A temperature grid on a Claude agent on 2.15.1 with anthropic 2.x scores identical candidates: the setting is dropped (`/adk:agent-review` `model-policy.md`).

## Golden sets outlast models

Models, harnesses and tools change every few months; an expert-curated golden suite is the stable reference across them. Freeze it (`"frozen": true`, `EVS120`), grow it from production failures, and re-take the baseline on a model change rather than editing cases. One impressive demo is what the lessons call a "vanity metric": it proves the agent can, not that it does.

---

Sources: Dima Melnyk and Jason Dai, "Driving the Agent Quality Flywheel from Your
Coding Agent", Google Developers Blog, 2026-06-30,
https://developers.googleblog.com/driving-the-agent-quality-flywheel-from-your-coding-agent/
(the five stages, the separation of proposer and grader, deltas over absolutes,
adaptive metrics paired with a stable custom one, the tool-schema caveat, and the
two case studies, retold here in this plugin's domain; paraphrased). Alex Martin
and Dima Melnyk, "Agent and Model Evaluations in Gemini Enterprise Agent Platform
are now GA", Google Developers Blog, 2026-07-31,
https://developers.googleblog.com/agent-and-model-evaluations-in-gemini-enterprise-agent-platform-are-now-ga/
(experiments, online monitors, issue clustering, simulators, metric registry).
Ippolito and Secchi, "Powering the Agent Development Lifecycle with any
framework, from ADK to LangChain and beyond", Google Developers Blog, 2026-10-21,
https://developers.googleblog.com/powering-the-agent-development-lifecycle-with-any-framework-from-adk-to-langchain-and-beyond/
(the `eval` subcommands). `adk-python: evaluation/llm_as_judge_utils.py`
(`get_tool_declarations_as_json_str`), `evaluation/rubric_based_tool_use_quality_v1.py`,
`evaluation/rubric_based_final_response_quality_v1.py` ("Agent has no tools."),
`evaluation/app_details.py`, `evaluation/evaluation_generator.py` (recording
`app_details`), at `12c7bed76`. This plugin's `summarize_results.py`,
`compare_runs.py`, `calibration_sample.py`, `gen_custom_metric.py`,
`manage_cases.py`. Per-case reading, the constant judge, scheduling, the
threshold alert and `eval optimize`: Ippolito and Secchi, "Hill-Climbing Agent
Quality with Agents CLI Evaluation", Google Developers Blog, 2026-10-28,
https://developers.googleblog.com/hill-climbing-agent-quality-with-agents-cli-evaluation/.
Trajectory over summary, turn structure, live and plan-only runs, golden sets:
Casey West, "Four evaluation engineering lessons learned from building agent
plugins", Google Cloud Blog, 2026-10-17,
https://cloud.google.com/blog/topics/developers-practitioners/four-eval-engineering-lessons
(both paraphrased; one short phrase quoted from each). Eval-gated self-patching:
Christina Lin, "The DevFest Community Workshop Experience: Building Real Agents
Together", Google Cloud Blog, 2026-09-19,
https://cloud.google.com/blog/topics/developers-practitioners/the-devfest-community-workshop-experience-building-real-agents-together.
Cost per passing case: Villani, "Cost per task: Using cheap classifiers to route
across Gemini models and thinking levels", Google Developers Blog, 2026-11-03,
https://developers.googleblog.com/cost-per-task-using-cheap-classifiers-to-route-across-gemini-models-and-thinking-levels/
(paraphrased). Judge audit: "Who judges the judge? Three helpful ways to audit your LLM
evaluators", Google Cloud Blog, 2026-10-20 (`calibration.md`). Automated search:
Nardini and Nawalgaria, "Building an agent skill optimizer with AlphaEvolve,
Harbor and Gemini 4 Argon", Google Cloud Blog, 2026-11-06,
https://cloud.google.com/blog/topics/developers-practitioners/how-to-build-an-agent-skill-optimizer-with-alphaevolve-and-harbor
(paraphrased; one phrase quoted; no figures reproduced). Grid search: `adk-python: optimization/_grid_search_agent_optimizer.py` (`276b7e0e6`) and `optimization/_agent_tree_cloner.py` (`d723cb87b`) at main `bee78e7ce`, both in tag `v2.16.0` (`90c839560`; the private import and the experimental flag measured on the 2.16.0 wheel), neither in `v2.15.1`; google/adk-python issue #8418 ("optimization: clone_agent_with_params misses an agent shared across levels, drops planner thinking fields, and ignores duplicate names", open on 2026-12-05). Eval results beside production telemetry and clustered failures: Kate Grinevskaja and Snigdha Jha, "New AI agent observability and governance across BigQuery and Looker", Google Cloud Blog, 2026-11-14, https://cloud.google.com/blog/products/data-analytics/enterprise-ai-agent-observability-with-bigquery-and-looker (paraphrased; no figures reproduced). Ranking on synthetic data by trend: Eva Sharma and Sunil Pedapudi, "Frontier and Center: Why your data agents need a 'wind tunnel'", Google Cloud Blog, 2026-11-21, https://cloud.google.com/blog/products/data-analytics/a-data-simulator-to-test-agents (no ADK content; paraphrased; no figures reproduced). Tests that must fail without the fix, the clean-context critic and approved lessons by defect class: Bill Jia, Ting Liu and Daniel Jacobson, "Building a bug-fixing agent that proves its patches and gets better as it learns", Google Cloud Blog, 2026-12-08, https://cloud.google.com/blog/topics/systems/bugfixagent-uses-gemini-to-automate-patch-remediation-at-scale/ (an internal system, not built on ADK as far as the post says; paraphrased, no phrase quoted, no figures reproduced). In 2.17.0 (read at main `ca937f769`, in tag `v2.17.0`): `116767aef`, `a6ece03cb` (the `scheduler` and `seed` fields checked present on main and 2.17.1, absent on 2.16.1). Adaptive judge as triage: Dima Melnyk and Naveksha Sood, "Tuning evaluation metrics to your agent's domain", Google Developers Blog, 2026-12-14, https://developers.googleblog.com/tuning-evaluation-metrics-to-your-agents-domain/ (paraphrased, no phrase quoted, no figures reproduced). Checked clusters and the unscored count (Melnyk and Secchi, "The Outer Loop, Insights First: An Ambient Quality Agent That Diagnoses Your Production Agent", Google Developers Blog, 2026-10-08) and one score per invocation (Jain and Patil, "How our field engineers fixed production issues faster with real-time agent evaluation", Google Cloud Blog, 2026-12-19) are credited in `diagnosis.md` and `/adk:eval-ci` `shadow-rollout.md`.
