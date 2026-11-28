# The maturity ladder

Five levels, each defined by something checkable rather than by intent.

## L0 — Vibe checks

Nothing replayable states what the agent should do. Quality is someone running it
and reading the output.

The tell: "it looks good" appears in a review. Also L0 — a repository with a
`tests/` directory that only starts the agent and asserts it did not crash.

**To leave.** One happy-path case, then one refusal case. Two cases is the whole
difference between L0 and L1, and the second matters more than the first: a suite
that cannot fail is not measuring anything.

## L1 — Golden traces

Cases exist, replay deterministically, and pass or fail without a human deciding.
A change can now be *checked* rather than inspected.

Still missing: anything that runs them automatically. At L1 the suite gets run
when someone remembers, which in practice means after the bug.

**To leave.** A deterministic config and a PR-tier workflow: `/adk:eval-criteria
--tier pr`, then `/adk:eval-ci --tier pr`. Confirm it gates — a workflow that runs
bare `adk eval` on 2.12 or older is still L1, because it always passes; on 2.13+
it fails on a broken case but still has no pass-rate or regression gate.

## L2 — Automated gates

The suite runs on every change and a failure blocks it. This is the step with the
best return: it moves testing from "before launch" to "on every commit", and it
turns the evalset from documentation into a contract.

Still missing: any notion of how *often* the agent works. At L2 a case that
passes four times in five looks identical to one that always passes.

**To leave.** Repeated runs and a reliability read: `/adk:eval-run --runs 5`, then
`pass_at_k.py`. Add a nightly tier for the judge metrics, and make it compare
with the stored baseline (`compare_runs.py --max-mean-drop`), so a drift between
commits raises an alert instead of waiting for the next PR to trip over it. A
schedule without an alert is still L2.

## L3 — Statistical reliability

Reliability is measured. `pass@1` has a number, fragility is visible, and a flaky
case is distinguishable from a broken one — which matters because they need
different fixes.

At this level thresholds become a decision: 95% for something customer-facing,
higher for anything that moves money.

Still missing: any connection to production. The suite tests what someone thought
to test.

**To leave.** Feed real failures back: capture the session, add it as a
`regression_*` case, and let the suite grow from what actually goes wrong. The
L3 tell is that every eval-affecting PR links a fresh report — a run on its
latest commit — and acting on a red result is routine; running more evals
without changing the agent after them does not move a project up.

## L4 — Continuous observability

Production behaviour is traced, scored, and fed back. Every production failure
becomes an eval case, so the suite converges on reality instead of on
imagination.

What to keep doing here: calibrate. Sample passing cases and check you still
agree they should have passed. Criteria that are too lenient produce a green suite
and a worsening agent, and nothing in the system notices.

What L4 looks like in practice: the same metric names scored in development and
on live traffic — Google's Agent Platform runs online monitors over sampled
traffic or Cloud Trace traces, with dashboards, drift alerts and failure
clustering — with the failing traces turned into cases and every fix graded by
something other than whatever proposed it. A revision can also be scored before
it takes traffic ([shadow-rollout.md](shadow-rollout.md)). The loop, and the
local counterpart of each platform piece: `/adk:eval-analyze`
`improvement-loop.md`.

Alerts at L4 follow the same order as thresholds at L2: broad first, then
narrow. Google's anomaly-detection walkthrough alerts on any detected event over
a short rolling window until the normal level is known, only then filters by
severity, and adds a metric-absence alert on the monitored agents so that silence
from a monitor that stopped is not read as a clean week. Bring agents on one at a
time (telemetry, enable, act on the first findings, then the next agent), and try
it outside production first. Monitoring is not tied to where the agent runs: an
ADK for Python agent on another cloud or on premises is covered once its traces
and logs reach the Google Cloud project (`/adk:agent-debug` `evidence.md` has the
setup), so an L4 claim for a mixed fleet should name which agents report there.

## Discovery and defense

The ladder can also be read as when a project moves from **discovery** mode
(a few inputs, a person judging) to **defense** mode (a suite, thresholds, a gate
that fails the build). L0 is discovery mode that never left: however careful the
reading, nothing learned is replayable. L1 writes the findings down as cases.
**L2 and above are defense**: the suite protects the floor on every change, and
L3–L4 make the floor statistical and grounded in production. Discovery never
stops — at L4 it is where the new cases come from. The frame, and how each
level of metric fits it: `/adk:adk`'s `eval-engineering.md`.

## Day 0, Day 1, Day 2

Google's "moving past the vibe check" post names three stages that map onto the
ladder: Day 0 (journeys, scenarios, reading traces) is L0 until something is
written down; Day 1 (automated layers and a frozen golden set) is L1 to L2; Day 2
(CI merge rules, traces in a warehouse, dashboards) is L2 to L4. The mapping,
the two merge rules and the four anti-patterns: [merge-gates.md](merge-gates.md).

## Honest self-assessment

Most projects are between L0 and L1 and believe they are at L2, usually because a
workflow exists. Two checks settle it:

1. Is there a case whose expected behaviour is a **refusal**? Without one, the
   suite cannot detect an agent that says yes to everything.
2. Does the CI step gate on something other than bare `adk eval`? On a pin
   through 2.12 it has never failed and never will; on 2.13+ it fails on a
   broken case but cannot hold a pass-rate floor or catch a regression.

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/assess_maturity.py <repo-root>
```

reports the level with its evidence and the next concrete step.

Two habits that separate an L2 gate from a laptop ritual, from Google's
skill-evaluation write-up. **Evals run in CI or a container, not on a
developer's machine**: cached credentials, an exported project id or a warm shell
let a run pass that would fail anywhere else, and a busy machine changes timings
and with them the agent's choices. And **a model upgrade is a change like any
other**: re-run the gating suite on the new model before switching, keep the
correctness, efficiency and security verdicts separate
([merge-gates.md](merge-gates.md), "Gate, then score"), and retire the cases,
instructions or skills that the new model no longer needs.

---

Sources: this plugin's `assess_maturity.py`. The maturity ladder follows the
LinkedIn Learning course *Evaluating AI Agents with Google ADK*, recommended as
background reading. The discovery/defense reading is from Vlad Kolesnikov,
"From 'vibe checks' to continuous evaluation: engineering reliable AI agents",
Google Cloud blog, 2026-02-28,
https://cloud.google.com/blog/topics/developers-practitioners/from-vibe-checks-to-continuous-evaluation-engineering-reliable-ai-agents.
The Day 0/1/2 mapping is from Selbie, Zamora, Carah and DeMartino, "Evaluating AI
agents: moving past the vibe check", Google Developers Blog, 2026-10-15,
https://developers.googleblog.com/evaluating-ai-agents-moving-past-the-vibe-check/.
The L4 picture draws on Martin and Melnyk, "Agent and Model Evaluations in Gemini
Enterprise Agent Platform are now GA", Google Developers Blog, 2026-07-31,
https://developers.googleblog.com/agent-and-model-evaluations-in-gemini-enterprise-agent-platform-are-now-ga/.
The scheduled drift alert and "acting on results" are from Ippolito and Secchi,
"Hill-Climbing Agent Quality with Agents CLI Evaluation", 2026-10-28,
https://developers.googleblog.com/hill-climbing-agent-quality-with-agents-cli-evaluation/;
fresh evidence per PR from Samborski, "Behind the scenes, two months later: How
we ship Google Agent Skills like products", Google Cloud Blog, 2026-10-29,
https://cloud.google.com/blog/topics/developers-practitioners/behind-the-scenes-two-months-later-how-we-ship-google-agent-skills-like-products.
CI not laptops and the model-upgrade re-run: Weinmeister and Blount, "Five rules
for evaluating agent skills before they bloat your context window", Google Cloud
Blog, 2026-11-03,
https://cloud.google.com/blog/topics/developers-practitioners/evaluate-agent-skills-before-they-bloat-your-context-window
(paraphrased).
Broad-then-narrow alerts, the metric-absence alert and one agent at a time: Achuth
Narayan Rajagopal and Derek Luan, "Securing Your Agents: A Hands-On Guide to Agent
Anomaly Detection", Google Developers Blog, 2026-11-16,
https://developers.googleblog.com/securing-your-agents-a-hands-on-guide-to-agent-anomaly-detection/
(paraphrased; no figures reproduced). Off-Google runtimes: Gopi Subburaja Alagar
and Arvind Chaudhary, "Agent Anomaly Detection: Safeguarding agents across other
clouds", Google Developers Blog, 2026-11-20,
https://developers.googleblog.com/agent-anomaly-detection-safeguarding-agents-across-other-clouds/
(paraphrased).
