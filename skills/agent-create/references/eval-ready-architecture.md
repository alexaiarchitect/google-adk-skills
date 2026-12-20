# What makes an agent evaluable

Evaluability is decided by structure, not by test effort. Five choices account
for most of it.

## 1. Arguments have contracts

```python
class ClaimRequest(BaseModel):
    claim_id: str = Field(pattern=r"^CLM-[0-9]{6}$")
    cost_centre: Literal["engineering", "sales", "marketing", "operations"]
    amount_usd: float = Field(ge=0.0)

def submit_claim(req: ClaimRequest) -> dict[str, Any]: ...
```

Without this, an eval case can only assert that `submit_claim` was called. With
it, the case asserts *which claim*, *which cost centre*, *how much* — and a
second evaluation axis appears: **argument correctness**. An agent can call
exactly the right tools in exactly the right order with the wrong id, and only
argument-level assertions catch it.

The constraints also do real work at runtime. `Literal` means the model cannot
invent a cost centre. `pattern` means a malformed id fails at the boundary rather
than three calls later, when the failure is much harder to trace.

**An `Enum` annotation changes type in 2.14.0 (breaking).** From 2.14.0 a
parameter annotated `Category` (a plain `Enum`), `Optional[Category]` or
`list[Category]` receives enum **members**, whatever `FUNCTION_TOOL_ARG_VALIDATION`
says (`82fe029`, `58332a2`); through 2.13.0 it receives the string unless that
flag is on. Code written for strings breaks quietly:

```python
class Category(Enum):
    TRAVEL = "travel"

def route_claim(category: Category) -> dict[str, Any]:
    if category == "travel": ...       # always False from 2.14.0
    json.dumps({"c": category})        # TypeError: ... not JSON serializable
    LIMITS[category]                   # KeyError when LIMITS is keyed by strings
    if category == Category.TRAVEL: ... # works on every version once a member arrives
    category.value                      # "travel"
```

`match` on string cases never matches and string methods raise `AttributeError`.
A `(str, Enum)` still compares equal to its value and serialises, but `str()` and
f-strings render `Category.TRAVEL`; `enum.StrEnum` renders the value, so it is the
easiest fix. A value the model gets wrong (`"trvl"`) is passed through as the raw
string with a log line, so handle that too. A callable `require_confirmation`
still receives raw values (`504d5d164`), and a member a tool returns reaches the
model as its value. `lint_agent.py` flags string-style uses (`AGT086`: an error
on 2.14.0, info through 2.13.0).

## 2. Tools return errors; they do not raise

```python
try:
    req = ClaimRequest.model_validate(req)
except ValidationError as exc:
    return {"status": "error", "error": f"schema validation failed: {exc}"}
```

An exception ends the invocation. A returned error is an observation: the model
reads what was wrong and can correct itself. Pair it with a line in the
instruction —

> If a tool returns a schema validation error, read the rule in the message,
> correct the argument, and retry once.

— and a dirty input becomes a self-correction rather than a failed request. In a
trajectory that shows up as a retry, which is exactly why `IN_ORDER` matching
exists.

This is also why ADK itself converts missing arguments and rejected confirmations
into function responses with an `error` key rather than exceptions.

## 3. The docstring is the interface

What the model sees of a tool is its **name, its docstring and its type hints**.
Nothing else. So a docstring is not documentation:

```python
def check_cost_centre_funds(req: FundsRequest) -> dict[str, Any]:
    """Check whether a cost centre can absorb a claim.

    Only call this after `lookup_policy` has confirmed the category is not
    restricted and the amount is within the limit.

    Args:
        req: A FundsRequest naming the cost centre and the claim amount.

    Returns:
        A dict with `status`, `available_usd`, `frozen` and `sufficient`.
    """
```

Most trajectory failures trace back to an ambiguous tool description rather than
to broken logic. Two tools whose descriptions overlap will be confused, and no
amount of instruction tuning fixes that reliably. Descriptions are also what a
policy layer reads: Google's semantic governance policies (Sehrawat, below) deny
calls to a tool with no description, and judge a call only by the conversation,
the instructions, the tool descriptions and the policies, so state limits in the
description in the same terms a policy will use.

## 4. Returns are dicts with a status

A `status` key gives the model something unambiguous to branch on, and gives
rubric and groundedness metrics something to check the response against. A bare
string forces both to infer.

## 5. An `App` is exported

```python
root_agent = Agent(...)
app = App(name="app", root_agent=root_agent)
```

The loader looks for `app` first. More importantly, plugins, context caching,
event compaction and resumability only reach a run — including an eval run —
through an `App`. An agent exporting only `root_agent` cannot use any of them in
evaluation.

## 6. Built-in tools beside function tools and sub-agents

A Gemini built-in tool (`google_search`, `url_context`, code execution) is run by
the model service, not by ADK, and older models cannot combine it with function
calling. Two shapes fail before any eval case scores:

- **A search tool on an agent with sub-agents it can transfer to.** ADK adds a
  `transfer_to_agent` function, and for a model it parses as older than Gemini 3
  it raises `ValueError` on the first turn when the agent holds `google_search`,
  `GoogleSearchTool()` or `VertexAiSearchTool()` without
  `bypass_multi_tools_limit=True`, or `EnterpriseWebSearchTool`. Numbered
  Gemini 1.x and 2.x ids raise on every version; the unnumbered `-latest`
  aliases (this plugin's default) raise through 2.17.0 and run from 2.17.1
  (`8921b94f3`, measured). Sub-agents in `mode="task"` or `"single_turn"` are
  not transfer targets. A search agent that is itself a sub-agent gets no
  `transfer_to_agent` on such models, so it cannot hand back to its parent.
  `lint_agent.py` reports both (`AGT099`: error; info for the sub-agent shape).
  Fix: `bypass_multi_tools_limit=True` (ADK then wraps search in its own agent),
  a Gemini 3 or later id, or ADK 2.17.1 on an alias.
- **Built-in and function tools in one request to Gemini 3+ through the Gemini
  API.** Through 2.16.1 ADK did not ask the API to accept the mix, which it
  refuses (per the commit; not measured here); 2.17.0 (`84b0a441c`) sets the flag
  for every model it does not parse as Gemini 1.x or 2.x. Vertex AI requests are
  unchanged.

## And one thing not to rely on

If an evaluation depends on behaviour the model *chose* rather than behaviour it
was *required* to produce, the evaluation rests on nothing. A model that tidies
"Engineering Dept." into `engineering` today may not tomorrow, and the eval case
that relied on it will fail for a reason nobody wrote down. Encode the
requirement in a schema, or state it in the instruction; do not discover it in a
passing test and assume it will hold.

## Also worth doing

- **A baseline behavioural test.** Before the tools exist, assert that the agent
  with no tools produces an empty trajectory. It proves the agent degrades
  gracefully rather than fabricating capabilities, and it is the simplest eval
  case you will ever write.
- **Deterministic fixture data** behind the tools while you are building, so a
  trajectory is reproducible and a failing case means something.

---

Sources: `adk-python: tools/function_tool.py` (`_preprocess_args`, Enum members
measured on 2.9.2, 2.13.0 and 2.14.0; `_enum_members_to_values` for
`require_confirmation`), `agents/llm_agent.py`,
`apps/app.py`, `flows/llm_flows/functions.py`; built-in tools: `flows/llm_flows/extensions/_agent_transfer.py` (`_get_incompatible_builtin_tool_error`, `_get_transfer_targets`), `utils/_model_name_utils.py` (`8921b94f3`, tag `v2.17.1`; the `ValueError` and the transfer tool measured on 2.16.1, 2.17.0 and 2.17.1 with a fake model), `models/google_llm.py` (`_mixes_server_side_and_function_tools`, `84b0a441c` in tag `v2.17.0`; the request flag measured, the API's refusal read in the commit only);
`adk-docs: docs/tools-custom/function-tools.md`, `docs/agents/llm-agents.md`,
`docs/apps/index.md`. The eval-ready framing follows the LinkedIn Learning course
*Evaluating AI Agents with Google ADK*, recommended as background reading.
Descriptions as a policy surface: Deepti Sehrawat, "Check what your AI agents do
before they do it, with Semantic governance policies", Google Developers Blog,
2026-11-20,
https://developers.googleblog.com/check-what-your-ai-agents-do-before-they-do-it-with-semantic-governance-policies/
(no ADK content; paraphrased).
