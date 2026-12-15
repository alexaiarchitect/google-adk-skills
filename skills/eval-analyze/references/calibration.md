# Calibrating a judge against human judgement

A judge metric produces a number. Whether that number means anything is an
empirical question, and the only way to answer it is to score some cases by hand
and compare. Calibration is that comparison, done on a schedule rather than when
something already looks wrong.

The failure it prevents is specific and common: a suite that has been green for
months while the judge silently stopped discriminating — because the model
behind it changed, because the rubric was loosened to make a case pass, or
because the threshold was tuned down one afternoon and never revisited. Nothing
in the run output distinguishes "the agent is good" from "the judge says yes to
everything".

## When to calibrate

| Trigger | Why |
|---|---|
| a new judged metric is added | you do not yet know what its scores mean |
| a rubric is edited | the rubric *is* the specification the judge applies |
| the judge model id changes | a different model is a different judge |
| a threshold is moved | the number that gates has changed meaning |
| periodically — monthly, or every 50 runs | drift is gradual and nothing announces it |
| the suite has been 100% green for a long time | the most likely explanation is that it stopped testing |

The last row is the one people skip. A suite that never fails is not evidence
of quality; it is an untested instrument.

## How many cases

Sample **10 to 20 cases** per calibration round. Small enough that a person
actually does it, large enough that a systematic disagreement shows up.

Sample across outcomes, not just failures:

- **Passing cases matter more than failing ones.** A failure gets investigated
  anyway. A false pass is invisible, and it is the one that lets a regression
  through.
- **Include cases near the threshold.** A case scoring 0.81 against a threshold
  of 0.8 is where the judge's discrimination is actually being tested; one
  scoring 0.99 tells you nothing.
- **Include at least one refusal case.** Judges are systematically generous to
  fluent refusals, whether or not the refusal was correct.

`calibration_sample.py` draws such a sample from the result history, weighted
towards the margin rather than uniformly.

## How to score

Score blind, before looking at what the judge said. Reading the judge's score
first anchors the human score to it, and the comparison becomes worthless.

For each sampled case, record:

1. the human verdict (pass / fail) and one sentence of reasoning;
2. the judge's score and status;
3. whether they agree.

One person is enough to detect gross miscalibration. Two, scoring
independently, is what you need before concluding the *rubric* is the problem —
if two humans disagree with each other, the rubric is ambiguous and the judge's
inconsistency is a symptom rather than the disease.

The labels come from someone who knows the domain, never from another model, and
the labelling tool shows no suggested verdict (Melnyk and Sood, below). Before you
revise a rubric's wording, hold back part of the labelled cases, with at least one
failure for each rubric, and do not look at them while you iterate; grade them once
with the final wording. A rubric tuned on the cases it is judged on looks better
than it is.

## Reading the result

Agreement is the fraction of sampled cases where human and judge reached the
same verdict.

| Agreement | Reading |
|---|---|
| ≥ 90% | calibrated; re-check on the next trigger |
| 70–90% | look at the disagreements as a group before changing anything |
| < 70% | the metric is not measuring what you think; do not gate on it |

Count the two directions separately, per rubric and per revision: failures
caught (of the cases a person failed) and passes kept (of those a person passed).
When failures are rare, raw agreement hides a judge that misses most of them, and
a tighter wording that catches every failure can start failing good cases; a
revision is better only if neither count drops.

Then sort the disagreements, because the two directions have different fixes:

**Judge passes, human fails (false pass).** The dangerous direction. Usually the
rubric is too vague to fail anything — "the response is helpful" cannot be
failed — or it describes a quality rather than a checkable property. Fix the
rubric so it names an observable: what must be present, what must be absent.

**Judge fails, human passes (false fail).** Usually the rubric encodes a
preference about wording rather than a requirement about content, or the case's
reference response is stale. Fix the rubric, or fix the case.

## What to change, and what not to

The correct response to disagreement is almost always **to fix the rubric**,
because the rubric is the specification and the judge is only applying it.

Moving the threshold is the response people reach for first, and it is usually
wrong: it changes how many cases pass without changing what the metric measures,
so it converts a visible disagreement into an invisible one. Move a threshold
only when the scores are *well ordered* — good cases really do score higher than
bad ones — and the cut is simply in the wrong place.

More rules:

- **Rerun before you edit.** After a miss, score the same case again with the
  rubric unchanged. A second miss puts the gap in the rubric; a verdict that moves
  is judge noise (stability, below), and rewording would chase it.
- **Re-grade the labelled set before switching judge models**, so a new judge is
  not read as an agent regression.

- **Never edit an eval case to resolve a disagreement**, unless the case itself
  turned out to be wrong and you can say why. A case adjusted to agree with the
  judge no longer specifies anything.
- **Record the round.** Date, sample size, agreement rate, what changed. The
  value of calibration is the trend: a single round says the judge is fine
  today, a sequence of rounds says whether it is drifting.

## Audit the judge before you trust a climb

Calibration asks whether the judge agrees with people. Google's "Who judges the
judge?" gives the reason to ask more: judges are "not objective arbiters of
truth" but models with habits of their own. Five are worth naming, because each
has a counter in how a suite is built:

| Habit | What it looks like | Counter |
|---|---|---|
| length | a longer, confident answer outscores a short correct one | rubrics that name an observable, not a quality; a short correct reply in the calibration sample |
| position | a verdict on two options changes when they are swapped | ADK's judges grade one response against rubrics or a reference, not a pair; keep a custom judge that way, or score both orders |
| halo | clean formatting earns credit for content it lacks | one property per rubric (`RUB006`), so formatting cannot carry a factual rubric |
| leniency | a judge that says yes readily looks fine on a mostly good dataset and misses the bad outputs | failing and unsafe cases in the sample, and chance-corrected agreement (below) |
| self-preference | a judge rates its own model family's output higher | a judge from another family than the agent's model, or a second judge (below) |

Then three checks, cheapest first.

**1. Stability.** Score identical output several times: wide swings mean the
rubric is ambiguous, not that the agent is flaky. ADK votes over `num_samples`
judge calls per invocation but writes only the voted verdict (2.9.2 and 2.13.0),
so the spread has to be re-measured: run the suite twice with the same config, or
again with `num_samples` raised, and compare with `compare_runs.py`. A rubric
whose verdict flips on a case whose response and tool calls did not change (both
are in the result files' `actual_invocation`) is ambiguous: rewrite it
(`/adk:eval-criteria` `rubric-authoring.md`) rather than raising `num_samples` to
outvote it. Through 2.13.0 also check that every rubric id is in `rubric_scores`:
a rubric the judge skipped is left out of the average instead of failing
(`result-schema.md`).

**2. Human alignment, chance-corrected.** Raw agreement (the table above)
flatters a lenient judge: on a sample where nine cases in ten should pass, a judge
that passes everything agrees 90% of the time and has caught nothing. Report
Cohen's kappa beside it, from the same sample: with `p_o` the observed agreement,
`p_h` and `p_j` the human's and the judge's pass rates, and
`p_e = p_h·p_j + (1 − p_h)(1 − p_j)` the agreement chance alone would give,
`κ = (p_o − p_e) / (1 − p_e)`. The judge above scores κ = 0. As this plugin's rule
of thumb, treat κ below about 0.6 as not calibrated whatever the raw figure says.
`calibration_sample.py` draws passing and marginal cases; add failing and refusal
cases by hand so `p_e` is not close to 1.

**3. More than one judge.** Two halves. *Decomposed judging*, one judge per
criterion instead of one verdict on everything, is what ADK's rubric metrics do
when each rubric holds one property; `RUB006` (a compound rubric) and `CFG075`
(an action rubric under the final-response judge with no trajectory metric) are
the mechanical checks. *Two judges*: run the suite with two configs that differ
only in `judge_model`, ideally from different model families, and compare them:
`compare_runs.py <judge-A-run> <judge-B-run> --max-mean-drop 0.1` fails when a
judged metric's mean is more than 0.1 lower under judge B; swap the arguments to
catch a rise. Each run re-runs the agent, so first measure the spread between two
runs with the *same* judge; only divergence beyond it is the judges disagreeing.
On a nightly schedule that pair is the alarm that one judge has drifted, and the
trigger for a calibration round. Keep the judges independent: a second judge that
reads the first one's verdict tends to confirm it, more so when both come from one
model family or the weaker model goes first (Shirey and Fitch saw it in reviewer
agents, below). So never pass judge A's rationale to judge B, and report how often
B overturns A: a second judge that never disagrees adds cost, not assurance.

**Keep the judge's evidence honest.** Google's health-coach team grades weeks of
simulated use with a judge bound by rules worth checking yours against
(Jitprasert et al., below; not an ADK project):

- **Product guides instead of one score.** Short notes written by the people who
  own the feature say what a user expects, what the agent should look at first and
  how replies usually go wrong. In ADK each line becomes one rubric, so a failure
  names the expectation it broke.
- **No hindsight.** A reply is judged on what was known when it was written.
  `rubric_based_final_response_quality_v1` is shown a single invocation, so it
  cannot look ahead, nor back. `rubric_based_multi_turn_trajectory_quality_v1`
  reads the whole conversation: word its rubrics as of the turn ("asks for the cost
  centre if the user has not given it **by then**").
- **Every finding points at a message and a tool call.** ADK's multi-turn judge is
  told to name the turn that broke a property; in your human sample, count a
  verdict whose rationale points at nothing as a disagreement.
- **A claimed change needs the call that makes it.** "Your claim is withdrawn"
  without a `withdraw_claim` call is a failure however well it reads. That is
  checkable in code: a custom metric over the reply and `get_all_tool_calls`.

## After calibration

Re-run the suite with the corrected rubric and compare pass rates. A rubric that
was too vague will typically fail cases that used to pass — that is the fix
working, not a regression. Say so explicitly when reporting it, or the change
gets rolled back by whoever sees the suite go red.

Sources: `adk-docs/docs/evaluate/criteria.md` (rubric-based criteria, judge model
options and `num_samples`); `adk-python/src/google/adk/evaluation/
rubric_based_final_response_quality_v1.py` and `llm_as_judge.py` (how a judge
score is produced and aggregated); `adk-python/src/google/adk/evaluation/
eval_result.py` (the per-metric scores a sample is drawn from). Background
reading: the LinkedIn Learning course "Evaluating AI Agents with Google ADK",
which covers judging agent output with model-based metrics. The judge audit (the
five biases, stability, chance-corrected agreement, decomposed and multiple
judges) is paraphrased from Héctor González Álvarez, "Who judges the judge? Three
helpful ways to audit your LLM evaluators", Google Cloud Blog, 2026-10-20,
https://cloud.google.com/blog/topics/consulting/three-ways-to-audit-your-llm-evaluators
(one phrase quoted; the mapping onto ADK, kappa and the 0.6 rule are this
plugin's). Voted-only verdicts and skipped rubrics: `evaluation/local_eval_service.py`
and `rubric_based_evaluator.py`, measured on 2.9.2 and 2.13.0. Rules for the judge's
evidence: Akekawit Jitprasert et al., "Longitudinal simulations for evaluating AI health agents", Google Developers Blog, 2026-12-07, https://developers.googleblog.com/evaluating-personal-ai-agents-with-longitudinal-simulation/
(no ADK content; paraphrased, no phrase quoted, no figures reproduced); what each
ADK judge is shown: `rubric_based_final_response_quality_v1.py`
(`format_auto_rater_prompt`) and `rubric_based_multi_turn_trajectory_evaluator.py`
(the prompt, `_assemble_dialogue_history`) at tag `v2.16.0`. Labels, the held-back
set, caught and kept counts, rerunning before editing: Dima Melnyk and Naveksha
Sood, "Tuning evaluation metrics to your agent's domain", Google Developers Blog,
2026-12-14, https://developers.googleblog.com/tuning-evaluation-metrics-to-your-agents-domain/
(its metrics run in the Agent Platform evaluation service, not `adk eval`;
paraphrased, no phrase quoted, no figures reproduced). Independent judges: Joe
Shirey and Amanda Fitch, "Designing Better Loops: How to Build Reliable Guardrails
for Multi-Agent Coding", Google Cloud Blog, 2026-12-12,
https://cloud.google.com/blog/topics/developers-practitioners/designing-better-loops-how-to-build-reliable-guardrails-for-multi-agent-coding/
(about coding agents, no ADK content; paraphrased, no phrase quoted, no figures
reproduced).
