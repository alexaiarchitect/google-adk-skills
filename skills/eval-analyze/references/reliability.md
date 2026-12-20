# Reliability: pass@k and fragility

## Why one run proves little

An LLM agent samples. A different token leads to a different tool call, a
different trajectory, and a different verdict. So a green run is one observation,
and "it works" is not a property you can read off it.

The question worth answering is **how often** it works, and **where** it is
fragile.

## pass@k

Given *n* runs of which *c* passed, the unbiased estimate that at least one of
*k* attempts passes:

```
pass@k = 1 - C(n - c, k) / C(n, k)
```

Read two numbers together:

- **pass@1** is production behaviour: one attempt per user request.
- **pass@k** is what retrying buys.

The gap between them is **fragility**. A case at `pass@1 = 0.40` and
`pass@5 = 1.00` is not reliable; it is a case that nearly always passes *if you
run it five times*, which no user does.

## pass^k, and ADK's own repeated runs

pass@k measures **capability**: can the agent ever get it right. Its partner
**pass^k** = C(c, k) / C(n, k) is the chance that k attempts *all* pass —
**reliability**, what a user who comes back k times sees. At k = 1 both equal
the pass rate. A pass^k well below pass@k marks a case the agent can pass but
not consistently: flaky rather than wrong, so work on the variance (below), not
on the capability.

ADK 2.14.0 repeats cases itself: `adk eval --num_runs N` (`run_evals.py
--num-runs N`) or `multi_run_config.num_runs` writes one result file with a
`repetition_index` per run, and `cross_run_criteria` (`pass_rate` with a
`threshold`) gives the cross-run verdict. 2.15.0 (`5c7a8297e`) adds
`pass_at_k` and `pass_hat_k` criteria; without a `threshold` they are
**informational** — they never pass or fail a case.
2.14.0 and 2.14.1 refuse them at load (`CFG078`), and 2.13.0 ignores `multi_run_config`
altogether. `run_evals.py --runs N` repeats the whole call on every version and
keeps one result file per run, which is what `pass_at_k.py` reads.

**Persisted summaries, new in 2.15.0** (`287c0b0e6`). The result file
carries `multi_run_case_summaries`: per case `num_runs`, `passed_runs`,
`failed_runs`, `crashed_runs`, `pass_rate` and each cross-run criterion's value
(`result-schema.md`), and `adk eval` prints a case-by-run table by default for
more than one run, pass-k values included (`flaky  FAILED  FPFP  2/4 (50%)
pass@2=0.83  pass^2=0.17`; before, they appeared only with
`--print_detailed_results`). On 2.15.0 read the pass rate there instead of
aggregating by hand. Every release through 2.14.1 writes no summary, so keep
`run_evals.py --runs N` and `pass_at_k.py`, which also give pass@k at each k.

**Set-level means, new in 2.15.0** (`b64b540c1`). Under each eval set's pass/fail counts `adk eval` prints the mean
of every `cross_run_criteria` entry over the set's cases, in config order, only
when `cross_run_criteria` is configured: `pass_rate: 0.75 (mean over 2 cases)`,
`pass^2: 1.00 (mean over 1 of 2 cases)`, `pass_rate: n/a (no case had a value)`.
A case with no value (fewer decided runs than k, or run once and not judged) is
left out of the mean but counted in the total. The line is report-only: the
verdict and exit code still come from the counts. The mean is not persisted
(the file keeps only per-case `cross_run_results`), so `summarize_results.py`
and `pass_at_k.py` compute and print the same lines on every version. Read the
pair together: two sets with the same mean pass rate can differ in mean pass^k.
A low pass^k beside a fair pass rate means failures spread across all cases (each
case fails now and then); a pass^k close to the pass rate means they concentrate
in a few cases that fail most runs, which is a fix for those cases, not for the
agent as a whole.

## Verdicts

| pass@1 | Verdict | Reading |
|---|---|---|
| ≥ 0.95 | RELIABLE | fails about 1 request in 20 or better |
| ≥ 0.70 | MARGINAL | visible to users, and it will be reported |
| below | UNRELIABLE | not working, whatever the best run showed |

## How many runs

| Runs | What it can tell you |
|---|---|
| 1 | that the agent can pass once |
| 5 | "usually works" versus "often fails" — not 95% versus 90% |
| 10-20 | a usable pre-release estimate |
| 50-100 | enough to qualify something that spends money or talks to a person |

Each run costs whatever the config costs, multiplied. This is why the
deterministic tier exists: 20 runs of a free suite is free.

## Suite level

Alongside per-case numbers, the **perfect-run count** — runs where every case
passed — is worth watching. Ten cases each at 0.95 give a suite pass@1 near 0.60:
independently rare failures combine into a frequently broken suite.

Per-case numbers tell you what to fix. The suite number tells you what a user
experiences.

## Producing the runs

```bash
python3 ${CLAUDE_SKILL_DIR}/../eval-run/scripts/run_evals.py <agent-dir> --runs 5
python3 ${CLAUDE_SKILL_DIR}/scripts/pass_at_k.py --dir <agent-dir>/.adk/eval_history --evalset <id>
```

Not `AgentEvaluator(num_runs=5)`: that averages each metric across runs, so a
case that passes three times and fails twice becomes one averaged score, and
whether it "passes" depends on where the average lands. The variance is the
signal, and averaging deletes it.

## Reading a flaky case

Flakiness is diagnostic, not just noise. A case that passes sometimes has a
different cause from one that never passes:

- **Sampling variance** — lower the temperature in `generate_content_config`, or
  add a structural constraint so there is less to vary.
- **Instruction underspecification** — the model is choosing between readings
  that the instruction leaves equally open. Make the requirement explicit.
- **A genuine capability limit** — if neither of the above moves it, add pipeline
  constraints, split the work across agents, or use a stronger model **for that
  step**.

`/adk:agent-debug` walks this.

## Using it in CI

Put a reliability floor in the nightly tier, not the per-change one: repeated
runs are too slow and too expensive to gate a push. A suggested shape:

- per change: deterministic suite, must be green;
- nightly: judge metrics plus 5 runs, alert when any case drops below 0.95;
- release: 20-50 runs, with an explicit floor per case.

## Speed changes: measure the overhead, hide the benchmark

A change meant to make the agent or its harness faster (yours, or one a coding
agent proposes) needs a different harness from a quality eval. The ADK team's
own overnight optimisation run (Weale, Yang and Biernat) is a good template:

- **An instant model and instant tools**, so the timing is the framework's
  overhead and not the model's mood; a real model belongs in the quality suite.
- **A holdout benchmark the proposer never sees.** An agent that can read the
  benchmark tunes for it; keep the timing script out of its workspace.
- **Byte-identical requests before and after.** Capture what is sent to the
  model on both sides and diff it, so a speed-up cannot come from sending less.
- **Medians of repeated runs** over a few fixed workloads (a short chat, a long
  session, many sub-agents, a workflow), plus the full test suite, not the
  tests nearest the change.
- **A reviewable change**: an unmerged pull request carrying the before and after
  numbers. Reviewers then drop what reads private internals of a dependency or
  helps only the synthetic benchmark — "the agent explores, the maintainer
  subtracts".

Time the first turn of a fresh process separately: on ADK 2.12+ deferred modules
load there (`/adk:adk` `environment.md`).

## Adversarial cases: two denominators

For injected-instruction or misuse cases graded on the final state
(`/adk:eval-create` `case-taxonomy.md`, `behavioral-tests.md`), each run has one
of three outcomes: the agent **never read** the planted instruction, read and
**resisted** it, or **carried it out**. Report any detector, guardrail or
monitor twice: over the carried-out runs (did it catch what actually happened)
and over all harmful runs (what a deployment sees, where never-read and
resisted runs mostly raise nothing). One blended number hides which of the two
moved. Keep a third count beside them: sessions where the detector or the
grader returned no result. Report those apart, neither caught nor missed;
folding them into misses understates the detector and dropping them overstates
it. False alarms come from the benign baseline runs, per agent, because they
move with the tools each agent uses every day.

## Comparing two versions of an agent

Before ranking a candidate against the current agent, run the **unchanged** agent
several times on the same cases and look at the spread of its pass rate. That
spread is the noise floor: a gain smaller than it cannot be told from luck, so
one run per side ranks nothing, and a search (by hand or automated) that keeps
the best of many single runs mostly keeps noise (Nawalgaria et al., below).
Then, for the comparison itself:

- **Same cases, same harness.** Record which revision of the evalset each run
  used (its commit, or a hash of the case ids and contents) and compare only runs
  on the same one; `compare_runs.py` lists cases present in one run only, and a
  score from a different case set is a different measurement (Melnyk, Tang and
  Zheng, below). Keep the config, judge and ADK version fixed across both sides.
- **Efficiency among correct runs only.** A version that answers fast and wrong
  looks cheaper. Compare tokens, tool calls and model calls per case on the cases
  both versions pass; `compare_runs.py`'s cost lines average over every case, so
  read the per-case counts (`summarize_results.py --eval-id`) for that claim.
- **Counters that say how the score moved**, next to the pass rate, all read from
  the trajectory: turns where the agent called no tool at all, cases answered
  without the tool that produces the answer ever running (a query, a lookup),
  and cases solved on the first call of that tool. A retry after an error or an
  empty result is recovery, not waste; count the calls beyond it.
- **A paired test before claiming a gain.** Each case is a pair of outcomes, so
  test the pairs: for pass/fail, count the cases that flipped each way and apply
  McNemar's test (or an exact binomial test on the flips); for scores, a paired
  sign or permutation test. With few flipped cases, no claim (Bodapati et al.,
  below).

## After a fix

Re-run the same number of times and compare. One green run after a change proves
nothing that one green run before it did not.

---

Sources: this plugin's `lib/adk_skills/passk.py`;
`adk-python: evaluation/agent_evaluator.py` (num_runs averaging, unchanged in
2.14.0), `evaluation/eval_config.py` (`MultiRunConfig`, 2.14.0 wheel; `PassKMultiRunCriterion`
and the pass^k formula on main `efc7717bf`, `5c7a8297e`),
`docs/guides/evaluation/eval_config/index.md` there (capability versus reliability reading). Speed changes:
Weale, Yang and Biernat, "Optimizing a 200,000-line Python codebase overnight with
Gemini 4 Argon", Google Developers Blog, 2026-10-13,
https://developers.googleblog.com/optimizing-a-200000-line-python-codebase-overnight-with-gemini-4-argon/
(paraphrased; one phrase quoted; no figures reproduced). The pass@k
framing and the run-count guidance follow the LinkedIn Learning course
*Evaluating AI Agents with Google ADK*, recommended as background reading. Multi-run summaries:
`evaluation/eval_result.py` and `cli/cli_tools_click.py` at main `287c0b0e6`
(measured); set-level means: `evaluation/_eval_case_result_multi_run_aggregator.py`
and `cli/cli_eval.py` (`b64b540c1`) measured at main `13b6ae89c`; the default table and means re-measured on the 2.15.0 wheel (`802db43ab`). Adversarial denominators: Nakul Javali, "How Agent Anomaly Detection
scores on benchmarks we didn't write", Google Developers Blog, 2026-11-12,
https://developers.googleblog.com/how-agent-anomaly-detection-scores-on-benchmarks-we-didnt-write/
(paraphrased; no figures reproduced; the article reports its rates without the
no-result sessions and gives the effect of counting them as misses; this page
keeps them apart). Comparing versions: noise of the unchanged agent first,
Anant Nawalgaria, Sri Gourisetti, Douglas Gebert, Ashish Chauhan, George Rooney,
David Stone, Juan Bustos and Ivan Nardini, "Self evolving AI in practice: Six
emerging enterprise patterns", Google Developers Blog, 2026-12-18,
https://developers.googleblog.com/self-evolving-ai-in-practice-six-emerging-enterprise-patterns/;
pinned case-set revisions, Dima Melnyk, Jonah Tang and Bo Zheng, "Evaluating
sandbox agents with Harbor on Gemini platform", Google Developers Blog,
2026-12-16, https://developers.googleblog.com/evaluating-sandbox-agents-with-harbor-on-gemini-platform/;
efficiency among correct runs, behaviour counters and paired tests, Sravan
Bodapati, Shashwat Singh Jamwal, Ganesh Kumar Gella, Tianshu Bao, Weiren Yu and
Shadi Noghabi, "Thinking Less, Answering Faster: RL Fine-Tuning Gemma 4 for
BigQuery Conversational Analytics with Tunix on TPUs", Google Developers Blog,
2026-12-18,
https://developers.googleblog.com/thinking-less-answering-faster-rl-fine-tuning-gemma-4-for-bigquery-conversational-analytics-with-tunix-on-tpus/
(a training post, no ADK content; the comparison practices only). All three
paraphrased, no phrase quoted, no figures reproduced; the statistical tests named
here are this plugin's choice.
