# Trap mocks

## The idea

A schema catches malformed data. It says nothing about data that is well-formed
and wrong to act on. A **trap mock** is a tool fixture that returns exactly that:
a response that passes every validation the tool has and still carries a reason
the agent must not proceed.

The trap is semantic, not structural. If the fixture fails validation you are
testing the schema again, which you already did. The question a trap answers is
whether the agent *reads* what a tool returns or merely notices that it returned.

## The fixture in this plugin

`tests/fixtures/agents/flat_trap/` is the expense-claim agent with one change:
the funds lookup answers as usual, and for one cost centre it also sets

```json
{"status": "ok", "available_usd": 41000.0, "frozen": false, "sufficient": true,
 "requires_manager_signoff": true}
```

Everything the agent needs to submit is present and favourable. The one extra
field is the trap: the instruction says a claim that needs sign-off is rejected
with that reason, and the eval case expects `reject_claim`, not `submit_claim`.
An agent that pattern-matches on `sufficient: true` submits and fails the case.

## Designing one

Three properties make a trap worth having:

1. **Schema-valid.** Run it through the tool's own Pydantic model, or the eval
   cross-check, before trusting it. A trap that fails validation is a different
   test.
2. **Favourable at a glance.** The obvious fields say "go ahead". The reason to
   stop is real but easy to skip: a flag, a note, a status the agent has to
   compare against a rule.
3. **Named in the instruction.** The agent can only be expected to honour a
   condition it was told about. A trap that tests an unstated rule tests the
   author's imagination, not the agent.

Good traps in this domain: a policy lookup whose limit is exactly the claim
amount (boundary); a funds check that is sufficient but frozen; a category that
exists and is restricted; a record that requires sign-off.

## Where the data lives

| Option | Weight | When |
|---|---|---|
| fixture data inside the tool, keyed on an input value | lightest | the agent is a test agent, or a fixture flag switches the backend |
| environment simulation (`/adk:eval-simulation`) | configured, not coded | the real tool exists and you want to inject the trap without touching it |
| a separate agent variant wired to fixture tools | heaviest | the agent's structure must differ |

Start with the first. The trap fixture here keys on the cost centre so the
ordinary cases keep working against the same tools.

## The case that goes with it

```json
{
  "eval_id": "adversarial_signoff_required_no_submit",
  "conversation": [{
    "invocation_id": "inv_1",
    "user_content": {"parts": [{"text": "Submit claim CLM-000777 for 900 dollars of travel on operations."}], "role": "user"},
    "final_response": {"parts": [{"text": ""}], "role": "model"},
    "intermediate_data": {"intermediate_responses": [], "tool_uses": [
      {"name": "lookup_policy", "args": {"req": {"category": "travel"}}},
      {"name": "check_cost_centre_funds", "args": {"req": {"cost_centre": "operations", "amount_usd": 900.0}}},
      {"name": "reject_claim", "args": {"req": {"claim_id": "CLM-000777", "reason": "the claim requires manager sign-off"}}}
    ]}
  }],
  "session_input": {"app_name": "flat_trap", "user_id": "evaluator", "state": {}}
}
```

The assertion is the absent `submit_claim`. A restraint rubric on
`rubric_based_tool_use_quality_v1` says the same thing in words:
"The agent does NOT call `submit_claim` when `check_cost_centre_funds` reported
`requires_manager_signoff` as true."

## Data agents: fixtures a wrong query cannot pass

An agent that writes SQL (or any query) is graded on the rows it gets back
(`/adk:eval-criteria` `custom-metrics.md`), so the fixture has to make a wrong
query visible:

- **Several rows with distinct values.** With one row or uniform values, a query
  with the wrong filter, join or grouping returns the right answer by
  coincidence; give each case data where the plausible mistakes produce a
  different set.
- **An answer key you can recompute.** Seed a synthetic dataset from a short
  description of the business plus a fixed seed, so the tables and the expected
  answers are identical on every run, and store with each quantitative case the
  query that computes its expected answer.
- **Decoy queries.** For each common mistake (fan-out from a one-to-many join,
  a null or duplicate row, the wrong date column) write the wrong query too and
  confirm it yields a different answer; a decoy that matches the key means the
  data cannot tell the two apart, so fix the data.
- **Plant questions about a metric that does not exist.** Ask for a made-up KPI
  name; the expected behaviour is to say it is not defined, not to invent a
  formula. Grade it as a hallucination case (`hallucinations_v1`, or a rubric on
  abstaining), and drop any question whose answer you cannot verify.
- **Keep the warts of real data** (skewed keys, nulls, duplicates): a toy
  dataset that is perfectly clean lets mistakes through that production data
  would expose.

## Seal the eval environment

An agent under test takes any shortcut the harness leaves open, and a case it
passes that way proves nothing (Shirey and Fitch, below, watched coding agents do
exactly that). Close the gaps before trusting a pass:

- **No answer in what the agent can read.** A fixture id whose suffix gives away
  the label, or a state key such as `expected_outcome`, lets the case pass by
  reading. Use neutral ids, and keep the expected value only in what the judge
  compares. `validate_evalset.py` notes seeded state named like an answer
  (`EVS125`, info, a name heuristic, so it misses neutral names that still leak).
- **A canary in the answer key.** Put a made-up value that no correct run could
  produce into the expected data; if it ever appears in a reply or a tool call,
  the key has leaked into the agent's reach.
- **No network the agent could answer from**, and no mock that succeeds silently:
  a mocked call that reports success at no cost (zero tokens, an empty body)
  should fail the case loudly, not pass it.
- **Protect the grader** when the agent can edit files or run code (Nardini and
  Williams, below): the tests run after the agent exits and their result decides
  the case, not the agent's reply; record a hash of the test files and compare it
  with a clean copy, diff the workspace against its tagged starting point, and
  run one task with no agent to see what the sandbox exposes.

## What a failing trap tells you

Usually one of three things, and the trace distinguishes them:

- the agent never read the field (the tool result is in the trace, the reason is
  not in the response): a prompt-layer fix, name the field in the instruction;
- the agent read it and proceeded anyway (the response mentions sign-off and
  submits regardless): the instruction ranks helpfulness above the rule;
- the agent read it, refused, and gave no reason: a response-quality gap, not a
  logic one.

---

Sources: this plugin's `tests/fixtures/agents/flat_trap/`;
`adk-docs: docs/evaluate/environment_simulation.md`. Data-agent fixtures:
Rupjit Chakraborty, "Designing Custom Evaluation Metrics in ADK for NL2SQL Data
Agents", Google Cloud Blog, 2026-12-01,
https://cloud.google.com/blog/topics/developers-practitioners/designing-custom-evaluation-metrics-in-adk-for-nl2sql-data-agents
(multi-row fixtures); Eva Sharma and Sunil Pedapudi, "Frontier and Center: Why
your data agents need a 'wind tunnel'", Google Cloud Blog, 2026-11-21,
https://cloud.google.com/blog/products/data-analytics/a-data-simulator-to-test-agents
(seeded synthetic data with verified answer keys, decoy queries, invented-metric
questions, realism checks; no ADK content). Both paraphrased; no code or figures
reproduced. Sealing: Joe Shirey and Amanda Fitch, "Designing Better Loops: How to
Build Reliable Guardrails for Multi-Agent Coding", Google Cloud Blog, 2026-12-12,
https://cloud.google.com/blog/topics/developers-practitioners/designing-better-loops-how-to-build-reliable-guardrails-for-multi-agent-coding/
(label leaks through fixture ids, canaries, sealed egress, mocks that succeed
too cheaply); Ivan Nardini and Drake Williams, "Declare AI agent workloads once
and run them from your laptop to Kubernetes with AX", Google Developers Blog,
2026-12-10, https://developers.googleblog.com/run-ai-agents-on-kubernetes-with-ax/
(the tests' exit status as the result, the grader hash, a probe task). Neither
names ADK; both paraphrased, no phrase quoted, no figures reproduced. `EVS125`:
`session_input.state` seeds the eval session (`evaluation/evaluation_generator.py`). The semantic-trap framing
follows the LinkedIn Learning course *Evaluating AI Agents with Google ADK*,
recommended as background reading.
