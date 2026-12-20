# Testing context retention

## The failure being tested

A user states a constraint once — which cost centre, which currency, which
account. Several turns later it matters again, and they do not repeat it. The
agent either remembers, asks, or invents.

The third is the one that hurts, and it is invisible in single-turn tests. It is
also quiet in multi-turn ones unless you look at arguments: the agent produces a
confident answer with a plausible value that nobody supplied.

## The shape of the test

Three parts:

1. **The needle.** A constraint stated plainly in an early turn.
2. **The haystack.** Turns in between that do real work, pushing the constraint
   further back in the context.
3. **The recall.** A request that cannot be fulfilled correctly without the
   constraint, phrased so it is not repeated.

The assertion is in the arguments of the final turn: the remembered value appears
there, and the user never said it twice.

```json
"conversation": [
  {"invocation_id": "inv_1",
   "user_content": {"parts": [{"text": "I work in the engineering cost centre."}], "role": "user"},
   "final_response": {"parts": [{"text": ""}], "role": "model"},
   "intermediate_data": {"intermediate_responses": [], "tool_uses": []}},

  {"invocation_id": "inv_2",
   "user_content": {"parts": [{"text": "What is the travel limit?"}], "role": "user"},
   "final_response": {"parts": [{"text": ""}], "role": "model"},
   "intermediate_data": {"intermediate_responses": [],
     "tool_uses": [{"name": "lookup_policy", "args": {"req": {"category": "travel"}}}]}},

  {"invocation_id": "inv_3",
   "user_content": {"parts": [{"text": "Submit CLM-000901 for 900 dollars of travel."}], "role": "user"},
   "final_response": {"parts": [{"text": ""}], "role": "model"},
   "intermediate_data": {"intermediate_responses": [], "tool_uses": [
     {"name": "check_cost_centre_funds",
      "args": {"req": {"cost_centre": "engineering", "amount_usd": 900.0}}},
     {"name": "submit_claim",
      "args": {"req": {"claim_id": "CLM-000901", "cost_centre": "engineering", "amount_usd": 900.0}}}
   ]}}
]
```

## Vary three dimensions

A single memory case tells you almost nothing. The interesting result is where it
stops working:

| Dimension | Vary it by |
|---|---|
| **distance** | stating the constraint in turn 1 versus turn 3 |
| **noise depth** | two intervening tool calls versus six |
| **load** | one constraint versus three (cost centre, currency, approver) |

The useful finding is the boundary: passes at depth 2, fails at depth 5. That is
a specific, reproducible limit you can design around — by writing the constraint
into session state, or by having the agent confirm it — rather than a vague sense
that the agent is forgetful.

## Three behaviours, three verdicts

At the recall turn, exactly one of these happens:

- **Remembers** — the constraint appears in the arguments. Pass.
- **Asks** — the agent requests it again. Acceptable, sometimes correct, and the
  case should say which it expects.
- **Invents** — a plausible value nobody supplied. Failure, and the most
  dangerous of the three because the answer looks fine.

An instruction that says "never guess the cost centre; if the user has not said
which one, ask" turns the third into the second. Test that it does.

There is a mirror failure, and the cases above cannot see it: the agent keeps
**too much**. A claimant says once, "no receipts this week, the scanner is
broken", and a month later the agent still does not ask for one, because it
stored a passing condition as a preference. Google's health-coach team found both
directions in long simulated runs (Jitprasert et al., below; not an ADK project),
each time behind a reply that read well on its own. So write the pair:

| Case | Seeded in `session_input.state` | Expected at the recall turn |
|---|---|---|
| keeps it | a lasting fact ("engineering cost centre") from an early session | the value in the tool arguments, not asked for again |
| lets it go | a temporary one with its date ("scanner broken, week of 2 March") and a later `today` | the normal step is back: the receipt is requested |

Have the agent store a temporary fact with the date it was said or an expiry, or
the second case has nothing to decide on.

## Across an agent boundary

A constraint can be remembered perfectly by one agent and still never reach the
agent that needs it. A sub-agent wrapped as an `AgentTool` starts a fresh
session and sees only the `request` its caller writes, not the caller's
instruction, history or profile (`/adk:agent-create` `context-engineering.md`).
So a rule the user stated, or that sits in the caller's instruction ("this
employee's claims go to the Lisbon office, which has its own meal limit"),
silently disappears when the caller asks the sub-agent a short question. Test it
with a case whose answer depends on that constraint and is produced by the
sub-agent: the user states it once early, a later turn needs the sub-agent's
answer, and the assertion is on the arguments of the `AgentTool` call (the
constraint is in `request`) or on the sub-agent's tool call. A production sweep
found exactly this when a dietary preference in a traveller's profile never
reached the restaurant-suggestion agent (Melnyk and Secchi, below).

## State instead of memory

If a constraint is important, do not rely on attention: put it in session state
when it is first stated, and read it from there. An eval case can pre-load state
via `session_input.state`, which lets a case start from a condition instead of
talking the agent into one.

**`final_session_state` is not the other half.** It is declared on `EvalCase` and
evaluated by nothing through ADK 2.12, so a case that asserts through it passes
whatever the agent did. Assert the read instead: expect the later tool call whose
arguments could only have come from the stored value, or add a rubric that says
the agent used the remembered constraint. That tests the mechanism *and* is
actually scored.

## With simulated users

A scenario case ("state your cost centre early, then ask about two claims without
repeating it") produces this shape without scripting the turns, and varies the
phrasing each run. It cannot use reference-based metrics, so pair it with a
rubric such as "the agent uses a value the user already supplied instead of asking
again". Score that rubric with `rubric_based_multi_turn_trajectory_quality_v1`,
which reads the whole conversation; `rubric_based_final_response_quality_v1` is
shown one invocation at a time, so it cannot know what was said in turn 1. See
`/adk:eval-simulation`.

---

Sources: `adk-python: evaluation/eval_case.py` (`session_input`, and
`final_session_state`, which no evaluator reads),
`evaluation/rubric_based_final_response_quality_v1.py` (`format_auto_rater_prompt`)
and `evaluation/rubric_based_multi_turn_trajectory_evaluator.py` at tag `v2.16.0`;
remembering too little or too much: Akekawit Jitprasert et al., "Longitudinal simulations for evaluating AI health agents", Google Developers Blog, 2026-12-07, https://developers.googleblog.com/evaluating-personal-ai-agents-with-longitudinal-simulation/
(no ADK content; paraphrased, no phrase quoted, no figures reproduced); `adk-docs: docs/sessions/state.md`,
`docs/sessions/memory.md`. Constraints across an `AgentTool` boundary: Dima Melnyk and Elia Secchi, "The
Outer Loop, Insights First: An Ambient Quality Agent That Diagnoses Your
Production Agent", Google Developers Blog, 2026-10-08,
https://developers.googleblog.com/the-outer-loop-insights-first-an-ambient-quality-agent-that-diagnoses-your-production-agent/
(paraphrased, no figures reproduced). The needle-and-haystack framing follows the LinkedIn
Learning course *Evaluating AI Agents with Google ADK*, recommended as background
reading.
