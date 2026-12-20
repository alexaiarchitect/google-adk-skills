# Graph workflows, and what they change about evaluation

A prompted agent is asked to follow an order of operations. A graph workflow
*is* the order of operations. That difference is the reason to reach for one,
and it changes what the eval suite has to prove: a step enforced by an edge
needs no eval case to defend it, because the model was never given the chance to
skip it.

The trade is real, though. A graph is harder to change than a paragraph, and an
`LlmAgent` elsewhere in the tree cannot `transfer_to_agent` into a workflow
node. Use a graph where the sequence is a rule (policy check before spend,
validation before write, approval before submission) and a prompted agent where
the sequence is a preference.

## The API surface

`google.adk.workflow` exports exactly these:

| Name | What it is |
|---|---|
| `Workflow` | the graph itself; takes `name` and `edges` |
| `Node` | a graph node's base configuration |
| `BaseNode` | what `START` is an instance of, and what edges connect |
| `FunctionNode` | wraps a plain function as a node |
| `JoinNode` | waits for several branches before continuing |
| `Edge` | an explicit `from_node` / `to_node` / `route` triple |
| `START` | the entry node |
| `DEFAULT_ROUTE` | the route taken when no other matches (`"__DEFAULT__"`) |
| `RetryConfig` | per-node retry policy |
| `node` | decorator form of `FunctionNode` |
| `NodeTimeoutError` | raised when a node exceeds its `timeout` |

A minimal graph, which is what `scaffold_agent.py --workflow` writes:

```python
from google.adk.agents import Agent
from google.adk.apps import App
from google.adk.workflow import START, FunctionNode, Workflow

def normalise_request(node_input: str) -> dict:
    return {"request": (node_input or "").strip()}

def apply_policy(node_input: dict) -> dict:
    return {**node_input, "allowed": True}

reporter = Agent(name="reporter", model=MODEL, instruction=INSTRUCTION, tools=[...])

workflow = Workflow(
    name="claims_agent",
    edges=[(START, FunctionNode(func=normalise_request),
                   FunctionNode(func=apply_policy), reporter)],
)

app = App(name="claims_agent", root_agent=workflow)
```

Each row of `edges` is a chain run in order. A node's return value becomes the
next node's input, so nothing has to be passed through session state — which is
also why a graph is easier to reason about than a set of agents writing to
shared keys. The `@node` decorator is the same thing with the wrapping implicit,
and it takes the per-node settings (`retry_config`, `timeout`,
`rerun_on_resume`, `parameter_binding`).

## Three facts that will bite

**`Workflow` is not a `BaseAgent`.** It is its own Pydantic type.
`App.root_agent` is annotated loosely enough to accept it, which is how the
loader finds it through the `app` export — but anything that expects a
`BaseAgent` (an `AgentTool`, a `sub_agents` list, `transfer_to_agent`) will not
take one. Keep `root_agent = workflow` as an alias if a package `__init__`
re-exports it, but do not assume agent APIs apply.

**One output per node.** A node produces its successor's input once. Emitting a
second `Event.output` from the same node is a runtime error, not a merge, so
build the whole result and return it in one go. `lint_agent.py` checks for a
node body that assigns its output twice.

**One terminal output per workflow.** If several terminal nodes (no outgoing
edge) produce output, finalization raises `WorkflowConfigurationError("Workflow
<name>: multiple terminal nodes produced output (N). ...")`. Route to a single
terminal node, or join first. Everything in `event.output` must be
JSON-serializable. Through 2.16.1 a schema field typed `X | None` without a
default is dropped from validated output when the value is `None`, so the next
node's check (or the agent's own) fails with `Field required`; give such fields
`= None` (2.17.0, `6de0de67c`, keeps the key).

**Pass `edges=`, not a ready-made `graph=`.** Through 2.16.1 `Workflow(graph=Graph(...))` is accepted without the checks `edges=` gets: a node `START` cannot reach passes, and the terminal nodes are never worked out, so a nested `graph=` workflow hands the next node `None` instead of its result (measured; the same nodes under `edges=` hand over the value): an untyped node works on that `None`, one typed `node_input: str` fails with a `ValidationError`. If you must hand over a graph, call `graph.validate_graph()` first. `AGT093` reports it on 2.16.1 and older: warn when the workflow is nested, info otherwise. 2.17.0 (`2fbd38dfb`) validates both, also on `model_copy(update={"graph": ...})`; a `graph=` workflow whose branches end in several nodes that produce output then needs a `JoinNode`.

**Retries and timeouts** (adk-docs `graphs/retry.md`, Python since 2.0.0). `RetryConfig` defaults to 5 attempts counting the first (0 or 1 disables retries), a 1 s first wait, 60 s at most, doubling each time, jitter 1.0, and every error retried unless `exceptions` names classes (subclasses match). Give `exceptions` a list (`["TimeoutError"]` or `[TimeoutError]`): through 2.17.1 a bare string is split into characters and never matches, so nothing is retried, a dict contributes its keys, and a bare class raises `TypeError` at construction on every release; main (`0b1ab1175`) rejects all three (`AGT101`, measured). `timeout` is per attempt, not for the whole node; a timed-out attempt is retried only when the policy covers `NodeTimeoutError`, so list it whenever you list exceptions, and without a policy a timeout fails the node at once. The attempt count is not saved: after a human-in-the-loop pause or a restart the node starts again at attempt 1. Retry only transient errors, on the node that calls the flaky service, and keep that node idempotent. A workflow-wide policy goes in the constructor, `Workflow(..., retry_config=RetryConfig(...))`: from 2.16.0 the field is frozen, and `lint_agent.py` reports a later assignment as `AGT091` (below).

**Throttling an agent worker.** `parallel_worker=True` runs a node once per item of a list input; on an `LlmAgent` node it exists since 2.0.0, and `@node(...)` / `Node(...)` accept `max_parallel_workers=N` since 2.4.0. `LlmAgent` has no `max_parallel_workers` field through 2.14.1: any value, even `None`, fails with `Extra inputs are not permitted` (measured on 2.14.0), so an agent worker cannot be throttled there. 2.15.0 (`5e4f0e18c`) adds it (at least 1, only with `parallel_worker=True`). `lint_agent.py` reports misuse as `AGT085`.

**`mode='chat'` agents belong after `START`.** An agent node that expects to talk
to a user needs the user's turn as its input. Placed deeper in a chain, its
input is whatever the previous node returned, which is not a conversation.

**Confirmation on a function node (2.12).** `@node(require_confirmation=True)` (or a predicate), `build_node(...)` and `FunctionNode(require_confirmation=...)` pause for a yes/no before the function runs, like `FunctionTool(require_confirmation=...)`: approval runs it once; rejection skips it and emits `{"error": "This tool call is rejected."}`. `@node` then defaults `rerun_on_resume=True`; `FunctionNode` raises `WorkflowConfigurationError` with `rerun_on_resume=False`. Absent on 2.9–2.11. Eval both branches: one case approves, one rejects and expects no side effect. Credentials work the same way: `auth_config=` on `@node(...)`, on `FunctionNode(...)` or on `node(<plain function>, ...)` asks the user to sign in before the function runs, and needs `rerun_on_resume=True`. Handed to `node()` or `build_node()` around something that is already a node (a `FunctionNode`, an `@node` function, an `LlmAgent`, a tool), 2.16.1 drops it without an error and the node runs unauthenticated; 2.17.0 (`137176d22`) keeps it on a function node that reruns on resume and raises `WorkflowConfigurationError` for the rest. `AGT095` reports it (warn through 2.16.1, error from 2.17.0). When a plain agent only needs the user to pick one of several options, no graph is needed: adk-docs' "Get user choice" page (`e0e44e221`) covers `get_user_choice`, a long-running tool that stops the run until the client sends the choice back.

## Evaluating a graph

Nothing about the evalset schema changes — the cases still assert a trajectory
of tool calls with their arguments, because the tools bound to an `Agent` node
are called the same way. What changes is *which* cases you need:

- **Drop the ordering cases the graph now guarantees.** A case whose only
  purpose was proving that `lookup_policy` runs before `submit_claim` is testing
  the framework once an edge enforces it. Delete it deliberately, and say why in
  the commit.
- **Keep every case about the agent node's judgement.** Refusals, phrasing,
  argument values and anything the model still decides are exactly as untrusted
  as before.
- **Add cases for the function nodes' branches.** They are ordinary Python, so
  they are better covered by ordinary unit tests than by an eval case — an eval
  case that exists only to exercise deterministic code is slow and expensive for
  no extra information.

When a graph run misbehaves, `adk run --jsonl` tells you which node produced
each event: the key is `nodeInfo.path`. That is the first thing to read, because
"the model did the wrong thing" and "the wrong node ran" look identical in the
text output. `/adk:agent-debug`'s `run_jsonl.py` captures the trace and
`analyze_trace.py` reads it.

## Remote steps (A2A) and the fail-safe state

A step owned by another team or another language can run as a remote service over the Agent2Agent protocol. `RemoteA2aAgent(name=..., description=..., agent_card=<card object, URL or file>)` (`google.adk.agents.remote_a2a_agent`, `pip install "google-adk[a2a]"`; experimental through 2.13.0, stable from 2.14.0) wraps it as a local sub-agent; the card is served at `/.well-known/agent.json`, and `timeout` defaults to 600 s. Google's cross-language contract-review example puts one between a Gemini extraction agent and a report agent, with a Go validator that uses no model at all. Four habits from it make such a pipeline evaluable:

- **An explicit step enum in state** (`INGESTED`, `EXTRACTED`,
  `COMPLIANCE_PENDING`, ..., `MANUAL_REVIEW`, `APPROVED`), written by each step,
  so a case can assert where the run stopped, not only what it said.
- **An unreachable remote is a state, not a crash.** On 2.13.0 a failed call
  does not raise: `RemoteA2aAgent` yields an event whose `error_message` starts
  `A2A request failed:` (metadata `a2a:error`), and a sequential pipeline runs
  the next step anyway. Write the hold yourself — a node or callback that sees
  the error or the missing result, checkpoints state and sets `MANUAL_REVIEW` —
  and keep the remote's timeout below your own run budget.
- **Deterministic validators are audited by repetition.** Identical inputs must
  give identical verdicts; test that with unit tests, not judged cases.
- **Narrow agents are easier to evaluate** than one agent holding every tool:
  each gets its own suite, and the remote is replaced by a fixture in the
  others. Fault-injection cases (remote delayed, remote crashed → expected
  hold) are in `/adk:eval-create` `case-taxonomy.md`.

**New in 2.14.0: A2A is stable** (`95d4a5660`). Through 2.13.0 constructing `RemoteA2aAgent`, `A2aAgentExecutor` and the other A2A classes warns `[EXPERIMENTAL] RemoteA2aAgent: ADK Implementation for A2A support ...` (a `UserWarning` on instantiation, not import; `ADK_SUPPRESS_A2A_EXPERIMENTAL_FEATURE_WARNINGS=1` silences it); 2.14.0 prints nothing, and the knob is a no-op. `adk generate_agent_card` (`875e2aef7`, needs `google-adk[a2a]`) builds each app's card from the agent itself, run from the agents directory: it prints the cards as JSON with the RPC URL `http://127.0.0.1:8000/a2a/<app>` unless `--protocol`, `--host` and `--port` say otherwise, and `--create-file` writes `<app>/agent.json`, so the card you serve can be generated instead of hand-kept (`/adk:eval-run` `cli-reference.md`). Cancelling an A2A task reaches the running invocation (`14765ab2b`, `abd8f0f69`): the remote's tools and model calls stop, dangling tool calls are sealed with `INVOCATION_ABORTED`, and the task reports `CANCELED` (through 2.13.0 the work kept running and the task read `FAILED`). A task completes when the run recovers from an error inside it (`512d56b22`; through 2.13.0 a fault case whose remote retries and succeeds can read `FAILED`). `RemoteA2aAgent` always sends the `A2A-Version` header from its own HTTP client (`e44b31675`; with a2a-sdk 1.3 and a factory without its own client, 2.13.0 can send none, which an A2A v1 server reads as protocol 0.3 and rejects). The remote agent's in-progress messages arrive as thoughts, which the judge metrics grade as the answer through 2.14.1 (`AGT087`, `/adk:agent-review` `model-policy.md`).

**Also in 2.14.0 (workflow).** A node that delegates its output (`ctx.run_node(..., use_as_output=True)`) forwards the parent event's text, images, errors and approval requests with only the duplicate output cleared (`efec445a4`); through 2.13.0 that event was dropped, so an approval case through such a node can hang on 2.13.0. Through 2.16.1 a node that only awaits that call and returns nothing hands its successors `None`, not the child's output: return the child's result yourself (2.17.0, `f31399741`, passes it on). A slow rerun node no longer makes its replayed siblings wait out the barrier timeout (`3565ad3dd`), and resuming a session stored by ADK 2.10 or older strips a Markdown code fence from a schema reply instead of failing with `WorkflowDataError` (`f4fa73e80`).

**New in 2.15.0 (`802db43ab`).** A workflow used as a tool by a single-turn sub-agent keeps the delegation pending while it waits for input (`601281049`; through 2.14.1 the delegator gets `{'result': None}` and the answer never resumes the workflow). A single-turn agent node sees its own `node_input` as `user_content` (`175682204`). A resumed `wait_for_output` node that already finished waiting is not rerun with the input it handled (`ba142cf8e`; a custom node waiting on the user then needs `rerun_on_resume=True`), and a resumed sub-agent's run is keyed by its event path (`75fc85319`). Remote A2A peers no longer receive uncaught exception text (`d61f4281d`; `ADK_DEBUG_ERRORS=1` restores it), and `finish_task` arguments resolve from a unary task's history (`1cb926d5b`). Cancelling the task that consumes `run_async` without an `abort_signal` (a server whose client disconnects) no longer seals the calls the run is still waiting on: pending long-running calls and confirmation, credential and input requests stay open, so a later approval resumes them (`e1e231cb3`; through 2.14.1 they are recorded as aborted and an approval still runs the tool). A node that calls `ctx.run_node` without `rerun_on_resume=True` still raises `ValueError` as on 2.14.1, but the message now names the node: ``Node '<name>' calls ctx.run_node but has rerun_on_resume=False; set rerun_on_resume=True on it`` (`ba43b4f0a`). A `RequestInput` whose schema accepts only strings keeps a text answer as text (`b989d6849`: `94103`, `true` or `null` stay strings instead of being JSON-parsed). Interrupts closed by an error function response, such as an abort seal, are cleared, so a resumed workflow no longer waits on them (`efc7717bf`). A route list that matches several edges to one target (a routing map `{"billing": handle, "refund": handle}`) runs that target once, and a `JoinNode` reached that way fires once (`dc7d7431a`; through 2.14.1 once per matched edge). A `single_turn` `LlmAgent` node with sub-agents no longer reruns its transfer target as a separate hop, so the next node gets the target's reply instead of `None` and the target's model is called once (`b4126cddb`). A successful `finish_task` ends the task agent's turn, so its and the plugins' `after_agent_callback` run (`fa647fcc1`; still not in a live session, nor when `transfer_to_agent` is called in the same turn). `LlmAgent.clone()` builds `finish_task` and sub-agent tools for the clone's own sub-agents, mode and `output_schema` (`61a4dc642`); a custom sub-agent tool still wraps the original sub-agent. Node status checkpoints are coalesced per scheduler tick, so the branches of a parallel fan-out start concurrently (`6dbe5bb6d`). A streamed `RemoteA2aAgent` reply is persisted even without a `last_chunk` marker (`dbae28d3c`).

**New in 2.15.1 (2026-11-24, `4798b7fe4`).** The streamed-output persistence of `dbae28d3c` is reverted (`c4bdc846f`, main `5523aa733`; it displayed streamed output twice): only 2.15.0 saves streamed `RemoteA2aAgent` output without `last_chunk`, while 2.14.1, 2.15.1 and main do not, so an A2A eval that reads the stored session can differ on 2.15.0 alone.

**New in 2.16.0 (`90c839560`, 2026-12-03).** A failed workflow child is retried in place: a static child without its own policy inherits `Workflow.retry_config`, its siblings keep running, and a child failure no longer retries the whole workflow (`f04b5fe42`). A child's own `retry_config` replaces the workflow's for that child: a failure outside its `exceptions`, or one that exhausts its `max_attempts`, fails the child with no fallback to the workflow's policy. Detached children (`asyncio.create_task(ctx.run_node(...))`) and a parallel worker's `timeout` are not retried by the workflow policy, and a child with both `timeout` and `retry_config` can run up to `max_attempts`² times. The field is frozen: `wf.retry_config = X` after construction (`None` included), or `self.retry_config = X` in a subclass's `model_post_init`, raises `pydantic.ValidationError: 1 validation error for Workflow ... Field is frozen [type=frozen_field]` (measured; 2.15.1 accepts both). In `model_post_init` that happens at construction, so `adk eval`, `adk web` and `AgentEvaluator` stop at agent load. Three routes work: the constructor kwarg, `node(wf, retry_config=...)` (a new `Workflow`) and `wf.model_copy(update={"retry_config": ...})`; `FunctionNode` and `LlmAgent` objects stay assignable. `AGT091` flags the assignment: error on 2.16.0 or unprobed, info on 2.15.1 and older ("breaks on upgrade"). The A2A executor re-raises a `CancelledError` from the runner instead of swallowing it (`50961696a`). The default A2A task store, used by `to_a2a(...)` without `task_store` and by `get_fast_api_app(a2a=True)` (`adk web --a2a`, `adk api_server --a2a`) without `task_store_uri` or with `memory://`, is bounded and creator-scoped (`a4929329c`): at most 10,000 tasks (least recently saved evicted), a finished, failed, canceled or rejected task dropped an hour after its last save, and a task served only to the user who first saved it (unauthenticated callers share one scope; another user's `get` finds nothing). Through 2.15.1 the default `InMemoryTaskStore` keeps every task until the process exits and, on a2a-sdk 0.3, returns a task to any caller holding its id. Pass your own `task_store=` (a `DatabaseTaskStore` to persist) or `task_store_uri=`; the CLI has no task-store flag. New in 2.17.0 (`b454d287d`): a resumed workflow no longer replays a failed attempt's result (`84e103b79`), a single-turn node gets its input back on resume (`b20736916`), and `rerun_on_resume` survives `Node.model_copy` (`b454d287d`).

**New in 2.17.0 (`edf3caa80`): A2A file URIs are denied by default** (`cd370b4d6`, `c6e23e1e7`, breaking). The model backend fetches a file URI with the agent's credentials, not the caller's, so through 2.16.1 a caller, or a remote agent's reply, can name any object your agent may read (`gs://private-bucket/payroll.csv` reaches the model as `file_data`, measured). 2.17.0 replaces each one with a text placeholder naming the file. Allow what you mean to with `file_uri_policy=FileUriPolicy.allow_prefixes("gs://shared-bucket/inbox/")` (`google.adk.a2a.converters`) on `A2aAgentExecutorConfig` for incoming requests and on `A2aRemoteAgentConfig` for replies; `on_disallowed` can also drop the part or reject the request, and a config with both a policy and a custom `a2a_part_converter` raises `ValueError`. On 2.16.1 check the URI yourself in a custom converter. Eval both sides: a file from the allowed prefix is used, one from elsewhere is not read. Also in 2.17.0, a dict or list holding dates, `Decimal` or `UUID` values reaches a task or single-turn agent as JSON instead of failing with `TypeError` (`d42044e59`).

## Routing with a classifier (labs)

A routing or gating choice inside an agent (which branch, is this call safe, does
this need the bigger model) is a classification, and a typed one beats free text
parsed afterwards: a `Choice` can only return one of your labels (Gao and Marlow,
below). `google.adk.labs.classifiers.ClassifierNode` (experimental, since 2.13.0)
routes a graph by asking one `BaseClassifier` one question — a `Binary` (route
`True` / `False` at `threshold`, default 0.5) or a `Choice` (route = label). Graph
validation refuses a label with no edge, and an edge for a label never emitted,
before anything runs. `LlmClassifier` (same module) asks a model; its
probabilities are what the model states, not calibrated, so validate a threshold
on labelled data. Decision models score all options in one pass with calibrated
probabilities, fast enough for a check on every tool call: `TypesafeClassifier`
(TypeSafe's Jev models, `TYPESAFE_API_KEY`) from
`google.adk.integrations.typesafe` (2.13.0), `OpenAIDecisionsClassifier` from
`google.adk.integrations.openai` (2.14.0), and `GeminiDecisionsClassifier` from
`google.adk.labs.classifiers` (2.16.0, `b4ae4fb8d`; the default in ADK's
classifier samples): model `gemini-decision-1` through 2.16.1 and `gemini-decision-2` from 2.17.0 (`56beb33bb`; full-range probabilities, so a threshold tuned on decision 1 needs recalibrating on the labelled set, or pin `model="gemini-decision-1"`; adk-docs' `gemini-decisions.md` still lists decision 1 as the default), `Binary`, `Choice` and `Score`
questions each with `instructions`, all in one request, blocked input answered
with a `RefusalAnswer`, 30 s default timeout. Importing either integration class
from `labs.classifiers` fails on every version (`AGT096`, error). Through 2.16.1
`GeminiDecisionsClassifier` serves the Gemini Developer API only (key from
`GOOGLE_API_KEY`, then `GEMINI_API_KEY`). 2.17.0 adds Vertex AI
(`vertexai=True`, `project=`, `location=` `global` by default or `us` / `eu`, `credentials=`,
`api_version=`; `72988bf4b`) and several questions per node (`questions=` with
`route_question=` or `route_fn=` and `routes=`; `2b46f6625`). 2.16.1 ignores
those arguments without an error, or refuses `questions=` without `question=`;
2.17.0 refuses `route_fn=` beside a single `question=` (`AGT097`). Write against
`BaseClassifier`, so another classifier is a one-line change, and pin the ADK
version: labs APIs change. A classifier is a layer, not the only safeguard for a
destructive action. The usual job is a cheap model in front of an expensive one,
or a gate on tool arguments (`app-and-plugins.md`). Lessons from Google's
write-up of the first (Villani, below) and the decision-models post:

- **Ask atomic yes/no questions, one per factor** (needs a lookup? spans several files? ambiguous?) rather
  than one broad "simple or complex" choice, which tends to send nearly everything down one path. In ADK that
  is a chain of `Binary` nodes, each with its own edge.
- **Evaluate each decision point on its own labelled set** before trusting it, with cases it was never tuned
  on: a keyword or length heuristic fits the prompts it was tuned on and falls apart on new ones. Compare
  candidate classifiers on accuracy and on latency per decision, choose a `Binary` threshold from the cost of
  each error (higher where a false alarm is expensive, lower where a miss is) with the reason written next to
  it, and re-run the set whenever the classifier changes, since stated and calibrated probabilities need
  different thresholds (`/adk:eval-create` `case-taxonomy.md`, `managing-evalsets.md`).
- **Measure cost per successful task**, everything spent (loop turns, retries, thinking) divided by the cases
  that pass, not price per token.
- **Route short, self-contained turns only.** A context cache belongs to one model, so switching models
  mid-conversation loses or duplicates it; keep long, context-heavy turns on one model. And try one fast model
  at a low thinking level first: a router is worth building only if that baseline fails.

## Choosing between a graph and the deprecated workflow agents

`SequentialAgent`, `ParallelAgent` and `LoopAgent` still exist and are deprecated. A graph does everything
they do, with explicit routing, per-node retries and typed hand-offs. The one reason to keep a prebuilt
workflow agent is that it *is* a `BaseAgent`, so an `LlmAgent` can transfer into it — which a `Workflow`
cannot offer. If that transfer is not needed, prefer the graph. A `LoopAgent` stops when a sub-agent escalates; through 2.17.1 an
agent callback that sets `actions.escalate` and writes no state is dropped, so the loop runs to `max_iterations` (`AGT100`, `runtime-controls.md`).

---

Sources: `adk-python/src/google/adk/workflow/__init__.py` (the exported names);
`adk-python/src/google/adk/workflow/_workflow.py` and `_graph.py` (`Workflow`
fields, `Edge`); `adk-python/src/google/adk/workflow/_function_node.py`
(`FunctionNode`, `node`); `adk-python/src/google/adk/apps/app.py`
(`App.root_agent`); `adk-python/contributing/samples/workflows/use_as_output/
agent.py` (the `edges=[(START, ...)]` form); `adk-docs/docs/graphs/index.md` and
`adk-docs/docs/graphs/data-handling.md` (node output, the single-output rule,
routing); `workflow/_workflow.py` (terminal-output finalization),
`workflow/_errors.py`, `workflow/_function_node.py`, `workflow/_node.py`
(`require_confirmation`, `988fd1a`, in `v2.12.0`); `a2a/agent/_remote_a2a_agent.py`
(`AGENT_CARD_WELL_KNOWN_PATH`, `DEFAULT_TIMEOUT`, the `A2A request failed`
error events) and `agents/sequential_agent.py`, read in the 2.13.0 wheel;
`cli/_cli_generate_agent_card.py`, `a2a/executor/` and `a2a/_compat.py`
(`875e2aef7`, `14765ab2b`, `abd8f0f69`, `e44b31675`), `workflow/` (`efec445a4`,
`3565ad3dd`, `f4fa73e80`) and `a2a/` (`95d4a5660`, `512d56b22`), all in 2.14.0 (tag
`93814c347`; `adk generate_agent_card --help` read on the 2.14.0 wheel); in 2.15.0 (read at main
`287c0b0e6`, confirmed in tag `802db43ab`): `agents/llm_agent.py` (`5e4f0e18c`), `workflow/` (`601281049`, `175682204`,
`ba142cf8e`, `75fc85319`, `ba43b4f0a`, `b989d6849`, `efc7717bf`), `a2a/` (`d61f4281d`, `1cb926d5b`), `runners.py` and `utils/_runner_utils.py` (`e1e231cb3`) and `events/_interrupts.py` (`efc7717bf`); also in 2.15.0: `workflow/_graph.py` (`dc7d7431a`), `workflow/_llm_agent_wrapper.py` (`b4126cddb`, `fa647fcc1`), `agents/llm/task/_finish_task_tool.py` (`fa647fcc1`), `agents/llm_agent.py` (`61a4dc642`), `workflow/_workflow.py` (`6dbe5bb6d`), `a2a/agent/_remote_a2a_agent.py` (`dbae28d3c`); the revert in tag `v2.15.1` (`c4bdc846f`, main `5523aa733`; `last_chunk` counted in the 2.14.1, 2.15.0, 2.15.1 and main files); in 2.16.0 (tag `90c839560`, first read at main `bee78e7ce`): `workflow/_workflow.py` (`retry_config: RetryConfig | None = Field(default=None, frozen=True)`), `_node_runner.py`, `_base_node.py` (`f04b5fe42`; the frozen field, constructor, `node()` and `model_copy` routes measured on the 2.16.0 and 2.15.1 wheels; `tests/unittests/workflow/test_workflow_failures.py` for child-replaces-parent and detached children), `a2a/executor/` (`50961696a`), `labs/classifiers/` (`GeminiDecisionsClassifier`, `b4ae4fb8d`), `a2a/utils/_bounded_task_store.py`, `cli/service_registry.py`, `cli/utils/service_factory.py` (`a4929329c`; a2a-sdk not installed, read only); main `b454d287d`: `workflow/` resume (`84e103b79`, `b20736916`, `b454d287d`); main `edf3caa80`: `workflow/_workflow.py` (`2fbd38dfb`), `a2a/converters/_file_uri_policy.py`, `part_converter.py` and `docs/guides/a2a/converters/file_uri_policy/index.md` (`cd370b4d6`, `c6e23e1e7`), `utils/content_utils.py` (`d42044e59`, read only), the nested `graph=` output and the default file-URI handling measured on the 2.16.0 wheel and that checkout (a2a-sdk 1.4.1), the `graph=` output again on 2.16.1; in 2.17.0 (read at main `ca937f769`, `328df69ee`, confirmed in tag `v2.17.0` = `afe0a2529`): `workflow/utils/_workflow_graph_utils.py` (`137176d22`; dropped and refused `auth_config` measured on 2.16.1 and main), `workflow/_dynamic_node_scheduler.py`, `_node_runner.py` (`f31399741`; `None` and the child's output measured), `utils/_schema_utils.py`, `tools/set_model_response_tool.py` (`6de0de67c`; the dropped key measured); the A2A warning (gone on
2.14.0), the `max_parallel_workers` rejection and `parallel_worker=True` measured on
2.9.2, 2.13.0 and 2.14.0. Retries: `adk-docs/docs/graphs/retry.md` (`24c196a1b`); user choice: `adk-docs: docs/human-input/user-choice.md` (`e0e44e221`).
Classifiers: `labs/classifiers/_classifier_node.py`, `__init__.py` and
`integrations/typesafe/` read in the 2.13.0 wheel; `OpenAIDecisionsClassifier`
(`aa98d180b`) is in 2.14.0; the imports, ignored arguments and `question Field
required` measured on 2.13.0, 2.14.1, 2.16.1 and main `328df69ee` (`2b46f6625`, `72988bf4b`, in `v2.17.0`); `labs/classifiers/_gemini_decisions_classifier.py` at tag `v2.17.1` (`_DEFAULT_MODEL`, `_VERTEX_MULTI_REGIONS`; `56beb33bb`, the default measured on 2.16.1, 2.17.0 and 2.17.1); `workflow/_retry_config.py` (`0b1ab1175` on main `0a39bd4e6`; the string, class and dict values measured on 2.16.1, 2.17.1 and main); `adk-docs: docs/agents/models/classifiers/index.md` (`ce73a158e`, limitations), `typesafe-jev.md` (`e28a9d92b`) and `gemini-decisions.md` (`02bb2ea00`). Gao and Marlow, "Decision
models in ADK", Google Cloud Blog, 2026-12-10,
https://cloud.google.com/blog/topics/developers-practitioners/decision-models-in-adk/
(paraphrased, no phrase quoted, no figures reproduced). Villani, "Cost per task: Using cheap classifiers to
route across Gemini models and thinking levels", Google Developers Blog, 2026-11-03, https://developers.googleblog.com/cost-per-task-using-cheap-classifiers-to-route-across-gemini-models-and-thinking-levels/ (paraphrased; no figures reproduced).
Remote steps: Saboo and Dong, "Build Cross-Language Multi-Agent Team with Google's Agent Development Kit and A2A", Google Developers Blog, 2026-06-22, https://developers.googleblog.com/en/build-cross-language-multi-agent-team-with-google-agent-development-kit-and-a2a/.
Background reading: the LinkedIn Learning course "Evaluating AI Agents with Google ADK", for the evaluation methodology these cases follow.
