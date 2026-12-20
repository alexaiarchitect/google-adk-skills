# Diagnosing a failure

## Start with the quadrant

Two scores, four outcomes:

| | Response good | Response weak |
|---|---|---|
| **Trajectory good** | Q1 | Q2 |
| **Trajectory weak** | **Q3** | Q4 |

### Q1 — both good

Nothing to fix. The case earns its place as a regression guard.

### Q2 — good trajectory, weak response

The agent did the right work and described it in unexpected words. Usually the
metric rather than the agent: `response_match_score` is word overlap, so a
correct paraphrase fails it.

Ask first whether the wording is part of the contract. If it is, fix the
instruction's output format. If it is not, either set the threshold to 0 and gate
on trajectory, or move to `final_response_match_v2`, which judges meaning.

### Q3 — weak trajectory, good response

**The one that matters.** The answer reads well; the agent skipped or reordered
work to produce it. Every text-only metric passes this, which is exactly why a
suite without trajectory matching can be green while the agent quietly stops
validating anything.

Two questions:

1. **Was the answer grounded at all?** If the agent skipped a lookup and still
   produced a number, where did the number come from? Add `hallucinations_v1`.
2. **Why was skipping allowed?** Usually the instruction states the step but not
   its necessity. Add the explicit ordering rule and the matching prohibition,
   then add a restraint rubric so the absence is asserted in words too.

### Q4 — both weak

The honest failure, and the easiest. Go to the divergence point.

## Then the divergence point

The earliest call where actual and expected part company. Everything after it is
consequence.

| Kind | What it means | Where the fix usually is |
|---|---|---|
| `missing` | a required call never happened | the instruction: the step is not stated as required |
| `extra` | a call that should not have happened | the instruction: the prohibition is missing |
| `wrong_tool` | a different tool at that position | tool descriptions that overlap |
| `arg_mismatch` | right tool, wrong values | the schema, or the docstring describing that argument |

## Cascading errors

An `arg_mismatch` at call 1 followed by several correct-looking calls. The
trajectory looks almost right and the outcome is wrong, because step one
normalized an input incorrectly and nothing revalidated it downstream.

This is the hardest failure to read, and the most commonly misfixed: the symptom
is at the end, so that is where people look. Two fixes, both at the start:
tighten the schema or the docstring for that argument, and assert it explicitly
in the eval case so the failure surfaces at call 1 next time.

## Rubric failures

A rubric metric reports per-rubric scores with the judge's rationale. Read the
rationale before changing anything: it separates two different problems.

- **The agent failed the property.** Fix the agent.
- **The judge misread the rubric.** Fix the rubric: it is probably compound,
  subjective, or asking about something the transcript cannot settle. See
  `/adk:eval-criteria`.

A rubric that fails intermittently across otherwise identical runs is usually the
second kind, and `num_samples: 1` makes it worse.

**A judge that grades reasoning.** Through 2.14.1 the judge metrics read
`thought=True` parts as part of the answer, so on an agent with
`include_thoughts=True`, a `PlanReActPlanner` or a remote A2A sub-agent the
rationale can quote the reasoning rather than the reply. That is a harness
problem, not an agent one (`AGT087`; `/adk:agent-review` `model-policy.md`).

## Repeated-run numbers

With several runs per case (`--runs N`, or `--num_runs N` on 2.14.0), read
pass@k as capability and pass^k as reliability (`reliability.md`): high pass@k
with low pass^k is a flaky case, not a wrong one. An **informational** criterion
— an efficiency metric, or on 2.15.0 a pass-k rule with no `threshold` — never
fails a case, whatever its value; its number shows in the summary's
informational table (on 2.15.0 the per-case multi-run table) or with
`--print_detailed_results`.

**Detours.** A trajectory with extra steps and tokens that no part of the prompt
asked for — a lookup of an old ticket, an edit to code outside the task — often
traces back to stale notes in what the agent read: task markers for closed
tickets, obsolete specs. Clean the source (`AGT088`; `/adk:agent-create`
`context-engineering.md`) before tightening the instruction.

## Hallucination labels

`hallucinations_v1` labels each sentence:

| Label | Reading |
|---|---|
| unsupported | the agent filled a gap from training data |
| contradictory | the context said otherwise and the agent overrode it |
| disputed | the sources disagree; fix the data before the agent |

A **true** statement can be unsupported, and it should still fail: this time it
was right by luck, next time the real value will be different.

## Findings from production sessions

When failures come from a sweep over production sessions rather than from a
suite (a judge reading sampled traces, clustered by a model), three habits from
Google's ambient quality agent keep a hypothesis from passing for a finding
(Melnyk and Secchi, below):

- **Check a cluster before acting on it.** Read a few of its full
  transcripts, and drop it when they do not show the pattern. The usual
  false positives: the user explicitly asked for the shortcut the judge flagged,
  or the clustering merged look-alike failures from two different sub-agents.
- **Cite, do not score confidence.** Write each finding as actual versus
  expected for the one sub-agent whose instruction or tools it breaks, and attach
  the session ids it occurred in and the file and line ranges of the code it
  blames, at the revision that served those sessions. A citation that does not
  resolve is a rejected finding; a model's own confidence number proves nothing.
- **Unchecked is not clean.** Sessions whose grading errored, traces that were
  empty or not captured, and clusters past the verification budget are listed on
  the run as not checked. Counting them as passing hides exactly the regressions
  the sweep exists to find. The same rule offline: a case never scored is not a
  pass (`/adk:eval-ci`).

Sample sessions at random as well as on anomalies (errors, retries, slow turns,
thumbs-down): filters on structural signals return many copies of the same
timeout and miss a silent failure in a slice where every signal looks normal. A
verified finding becomes a `regression_*` case (`improvement-loop.md`).

## Deciding what to do next

| Reading | Next |
|---|---|
| a deterministic failure with a clear divergence | `/adk:agent-debug` to pick the layer |
| passes sometimes | `/adk:eval-run --runs 5`, then `pass_at_k.py`; compare pass@k with pass^k |
| the metric is measuring the wrong thing | `/adk:eval-criteria` |
| the case describes behaviour nobody wants | `/adk:eval-create`, deliberately |
| fixed | add a regression case before moving on |

---

Sources: this plugin's `lib/adk_skills/trajectory.py`;
`adk-python: evaluation/trajectory_evaluator.py`, `evaluation/hallucinations_v1.py`,
`evaluation/llm_as_judge_utils.py` (thought parts read through 2.14.1, skipped from
2.15.0, `dd7161f7a`), `docs/guides/evaluation/eval_config/index.md` at `efc7717bf`
(pass@k and pass^k). Detours: Sam Saccone and Madhuri Garikapati, "Agent
Distraction", Google Developers Blog, 2026-11-06,
https://developers.googleblog.com/agent-distraction/ (paraphrased; no figures
reproduced).
Production findings: Dima Melnyk and Elia Secchi, "The Outer Loop, Insights
First: An Ambient Quality Agent That Diagnoses Your Production Agent", Google
Developers Blog, 2026-10-08,
https://developers.googleblog.com/the-outer-loop-insights-first-an-ambient-quality-agent-that-diagnoses-your-production-agent/
(paraphrased, no phrase quoted, no figures reproduced; the agent itself is the
`adk-recipes` `core/python/ambient-quality-agent` recipe, `/adk:adk` `layouts.md`).
The quadrant and divergence-point framing follows the LinkedIn Learning course
*Evaluating AI Agents with Google ADK*, recommended as background reading.
