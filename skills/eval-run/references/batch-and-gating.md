# Batch runs and gating

## Why a manifest

Once there is more than one agent, or more than one tier of evals, "is everything
green?" should be one command with one exit code. The registry says what exists:

```json
{
  "schema": "adk-skills.registry/1",
  "suites": [
    {"name": "trajectory_pr", "tier": "pr", "agent_dir": "app",
     "evalsets": ["tests/eval/evalsets/*.evalset.json"],
     "config": "tests/eval/eval_config.json", "runs": 1},
    {"name": "judge_nightly", "tier": "nightly", "agent_dir": "app",
     "evalsets": ["tests/eval/evalsets/*.evalset.json"],
     "config": "tests/eval/eval_config.nightly.json", "runs": 5,
     "pass_at_1_min": 0.95}
  ]
}
```

Paths are relative to the manifest, and evalsets may be globs. `--tier pr` runs
only the deterministic suites.

## The two tiers

| Tier | Metrics | When | Why |
|---|---|---|---|
| `pr` | `tool_trajectory_avg_score`, `response_match_score`† | every change | no model calls, seconds, and it catches skipped or reordered work |
| `nightly` | rubric metrics, `hallucinations_v1`, `safety_v1`, repeated runs | on a schedule | each costs model calls per invocation per sample |

† **`response_match_score` belongs in the per-change tier only if the wording
is genuinely fixed.** It is ROUGE-1 word overlap, so a correct paraphrase fails
it, and a tier that fails on rewording gets ignored and then disabled. Where the
reference text is not stable, set it to `0.0` and let
`tool_trajectory_avg_score` carry the tier; put `final_response_match_v2` in the
nightly tier when the *meaning* of the answer is what you need to gate on.

The split is about cost and speed, not importance. A judge metric on every push
is slow enough that people stop pushing, and expensive enough that someone
eventually turns it off — which is the worst outcome of the three.

## The exit-code contract

| Code | Meaning | In CI |
|---|---|---|
| 0 | every case passed | green |
| 1 | at least one case failed | red |
| 2 | the environment could not run it | red, and a different fix |
| 3 | nothing failed, but something was never scored | red with `--not-evaluated fail`, amber locally |

Code 3 exists because "the judge was unreachable" and "the agent regressed" are
different problems with different owners. In CI the default is to fail on it: a
suite that silently stops scoring is worse than one that fails loudly.

`run_evals.py --min-pass-rate 0.95` turns the per-case verdict into a global
threshold: the run exits 1 when fewer than 95% of the scored cases passed, even if
you have decided to tolerate an individual failure. The two merge rules (a global
pass threshold and zero regressions) and the budget flags are in `/adk:eval-ci`
`merge-gates.md`.

### In 2.13.0

Bare `adk eval` returns 0 on a failing case on every release through 2.12.0.
From 2.13.0 (`c2ff634`) it exits 1 when any case failed or no case ran, and
`NOT_EVALUATED` counts as failed. 2.13.0 also adds `details.duration_details`
(model, tool and framework seconds, on `invocation_duration_v1`) and Vertex
rubric explanations (`RubricScore` rows with the ids `"explanation"` and
`"error"`) to the result files. **The wrapper stays the recommended command on
every version**: it is computed from the result files, it distinguishes code 2
and code 3, which a single process exit does not, and it is the only one of the
two that gates on `--min-pass-rate`, regressions (`compare_runs.py
--max-regressions`) or budgets.

### Repeated runs in one call (2.14.0)

2.14.0 adds `adk eval --num_runs N`, `--parallelism N` and
`EvalConfig.multi_run_config` (`7f3517e`, `e9e8f6156`): every case runs N times
in one call, each result gets a `repetition_index`, the cross-run verdict comes
from `cross_run_scoring` and `cross_run_criteria` (`pass_rate` with a
`threshold`), and pinned session ids are dropped with a warning when
`num_runs > 1`. `run_evals.py --num-runs N` and `--parallelism N` pass the flags
through on a 2.14+ runner and refuse them on an older one (exit 2, with the
`--runs` alternative). `--runs N` is still the portable batch: it repeats the
whole call on every version and keeps one result file per run, which is what
`pass_at_k.py` and `compare_runs.py` read. Through 2.13.0 `multi_run_config` and
`parallelism` are dropped silently (`CFG072`, `CFG077`). Main after 2.14.0
(`5c7a8297e`) adds `pass_at_k` / `pass_hat_k` cross-run criteria, informational
without a threshold (`run_evals.py --print-detailed-results` shows them); 2.14.0
refuses them (`CFG078`).

## Cost, before you spend it

A judge metric costs one model call **per invocation per sample**:

```
cases x turns per case x judge metrics x num_samples x runs
```

Twenty cases, two turns, two rubric metrics, three samples is 240 calls per run.
With `--runs 5` (or `--num-runs 5` on 2.14.0) for pass@k, 1200. Say the number out loud before running it; it
is usually the whole argument for the tiering.

## Deferred capacity for a bulk run

Since 2.10.0 (Preview, allowlisted Google Cloud projects only) a run can ask for
off-peak Gemini capacity: `RunConfig(service_tier=ServiceTier.DEFERRED)`, with
`from google.adk.agents import RunConfig` and `from google.adk.models import
ServiceTier` (`flex`, `standard`, `priority`, `deferred`; 2.9.2 has no such field
and rejects it as an extra input). adk-docs names "a bulk evaluation run" as a use
case. What it takes, measured on 2.13.0:

- the model must be `Gemini(model=..., use_interactions_api=True)`; any other
  model logs `run_config.service_tier=... has no effect for agent ...` once per
  run and runs on standard capacity;
- deferred with `StreamingMode.SSE` is a `ValidationError` when the `RunConfig`
  is built; each model turn queues on its own and there is no client deadline, so
  wrap the run in `asyncio.timeout()` and accept that a timeout forfeits work
  already billed.

**No eval entry point passes it on.** `adk eval`, `AgentEvaluator`,
`LocalEvalService`, `InferenceConfig` and `EvalConfig` take no `RunConfig` or
service tier on 2.13.0 or 2.14.0 (read at `70e1cbde7`, an ancestor of the tag); non-live inference calls
`runner.run_async` without one. A deferred bulk eval is therefore your own loop:
drive a `Runner` with the deferred `RunConfig` over each case's user turns, keep
the sessions, then score them — `EvaluationGenerator.convert_events_to_eval_invocations`
turns a session's events into invocations that `LocalEvalService.evaluate` scores
as `InferenceResult`s, and `/adk:eval-create` `session_to_evalset.py` turns a
recorded session into a readable case for review. This path was read from the
2.13.0 source, not run (no allowlisted project), so try it on two cases before a
thousand. For the tiers in `run_registry.py`, keep `adk eval` on standard
capacity; deferred suits the nightly bulk set, where hours of queueing cost
nothing.

## Repeated runs

`--runs N` runs the suite N times, keeping each run's results as its own file,
which is what `pass_at_k.py` needs. Do not reach for
`AgentEvaluator(num_runs=N)` here: it averages scores and hides the variance.

How many: 5 while iterating, 10-20 before a release, 50-100 to qualify something
that spends money or talks to a person.

## Failing usefully

When a batch fails, report in this order:

1. **which suite**, so someone knows where to look;
2. **which cases**, by id;
3. **never-scored cases separately**, with the likely cause;
4. the result files, so `/adk:eval-analyze` can say why.

"3 of 24 failed" is a status. "`edge_frozen_cost_centre_no_submit` failed in the
nightly suite; the trajectory diverged at call 2" is a bug report.

---

Sources: this plugin's `run_registry.py` and `run_evals.py`;
`adk-python: cli/cli_tools_click.py` (the exit-code fix is commit `c2ff634`, in
`v2.13.0`; bare `adk eval` measured at exit 0 on 2.12.0 and exit 1 on 2.13.0 with
a failing case), `cli/cli_eval.py`, `evaluation/eval_config.py` (multi-run
`7f3517e` and `parallelism` `e9e8f6156`, in 2.14.0; pass-k `5c7a8297e` on main `efc7717bf`),
`evaluation/agent_evaluator.py`; "Evaluating AI agents: moving past the vibe
check", Google Developers Blog,
https://developers.googleblog.com/evaluating-ai-agents-moving-past-the-vibe-check/
(the global-threshold merge rule). Deferred capacity: `adk-docs:
docs/agents/models/google-gemini/deferred-schedule.md` (Python v2.10.0,
Preview); `adk-python: agents/run_config.py` (`service_tier`, the SSE validator),
`models/_service_tier.py`, `flows/llm_flows/context/_interactions.py:175`,
`evaluation/evaluation_generator.py` (`convert_events_to_eval_invocations`, no
`run_config` on non-live inference), measured on 2.9.2 and 2.13.0 and read at
`70e1cbde7`.
