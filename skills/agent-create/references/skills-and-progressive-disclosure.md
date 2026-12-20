# Skills in ADK agents: progressive disclosure, lifecycles, evals

An ADK skill is a folder (or an inline object) holding a task's instructions and the files that go with them, which the agent loads only when the task comes up. `SkillToolset` turns a set of skills into tools. The point is the context window: a long procedure the agent needs once a week should not sit in every request. The format follows the agentskills.io spec, the one Claude Code skills use too.

## Anatomy of a skill

```
claim-policy/
├── SKILL.md          # frontmatter + instructions (required)
├── references/       # read on demand with load_skill_resource
├── assets/           # templates, data
└── scripts/          # run with run_skill_script
```

`SKILL.md` starts with YAML frontmatter, checked by `models.Frontmatter`:

| Field | Rule (2.12.0, measured) |
|---|---|
| `name` | required; lowercase kebab-case (`a-z`, `0-9`, single hyphens, none leading or trailing), at most 64 characters; **must equal the directory name** for `load_skill_from_dir` |
| `description` | required; non-empty, at most 1024 characters |
| `license`, `compatibility` | optional strings |
| `allowed_tools` | optional string; `allowed-tools` is accepted as the alias |
| `metadata` | optional dict; extra keys allowed. ADK reads `adk_additional_tools` (a list of tool names the skill contributes once loaded) and `adk_inject_state` (`true` substitutes `{var}` from session state into the instructions) |

Unknown top-level keys are allowed (`extra="allow"`). A bad name or an over-long description raises a `ValidationError` at import, so the agent never loads; a name that differs from its folder raises `ValueError: Skill name 'x' does not match directory name 'y'`. From 2.14.0 the `---` delimiters must be whole lines (`25105b4`) and an unreadable `SKILL.md` is reported to `on_error`. The adk-docs Skills page (`f6a10d70c`) no longer labels Python skills experimental, only TypeScript and Kotlin; the lifecycle flag below is separate.

The body is the instructions. Keep it under about 500 lines and push detail into `references/`, which the agent reads only when a step says to.

**Keep what the skill points to current.** Every file a skill links is text the agent reads and may act on. A note about a long-fixed bug, a task marker for a closed ticket or a superseded spec in `references/` can send it on a detour nobody asked for (Google's "Agent Distraction"). Treat a skill's references like code under review: resolve or delete such notes once the ticket history and the file history confirm they are dead. `lint_agent.py` reports a task marker with a ticket reference in a loaded skill's `SKILL.md` or `references/` (`AGT088`, info; `context-engineering.md`, "Prune what the agent reads").

## Three levels of disclosure

| Level | What | When it is in context | Budget |
|---|---|---|---|
| **L1** metadata | each skill's `name` and `description` | always: `list_skills` output, or the system instruction in `EAGER` mode | about 100 tokens per skill |
| **L2** instructions | the `SKILL.md` body | after `load_skill` | under about 5k tokens |
| **L3** resources | `references/`, `assets/`, `scripts/` | after `load_skill_resource` or `run_skill_script` | only what the step needs |

The **description is the trigger**. It is all the model sees before deciding to load, so it must say what the skill does and when to use it, in words a user's request would match. "Helps with claims" never activates; "Checks an expense claim against the travel and meals policy before submission" does.

**A worked example: ADK's own repository.** `google/adk-python` keeps eleven skills for the coding agents that work on it in `.agents/skills/`. Each `SKILL.md` is a short index (46 to 239 lines) whose routing table sends a question to one of its `references/*.md` files (up to seventeen per skill), and the long material lives only there: L1 the description, L2 the index, L3 the reference a step names. That layout is what let an unattended coding agent follow the maintainers' conventions on its second overnight run after missing them on the first (Weale, Yang and Biernat, below).

## The tools `SkillToolset` generates

```python
from google.adk.skills import load_skill_from_dir, models
from google.adk.tools.skill_toolset import SkillToolset

policy = load_skill_from_dir(pathlib.Path(__file__).parent / "skills" / "claim-policy")
toolset = SkillToolset(skills=[policy])
root_agent = Agent(name="claims_agent", model=MODEL, instruction=..., tools=[toolset])
```

| Tool | Arguments | Present |
|---|---|---|
| `list_skills` | none | `LAZY` discovery only (the default) |
| `load_skill` | `skill_name` | always |
| `load_skill_resource` | `skill_name`, `file_path` (e.g. `references/limits.md`) | always |
| `run_skill_script` | `skill_name`, `file_path`, optional `args`, `short_options`, `positional_args` | always; needs a `code_executor` or an `environment` to actually run |
| `search_skills` | `query` | only with a `registry` |
| `unload_skill` | `skill_name` | only with `ADK_ENABLE_SKILL_LIFECYCLE=1` |

**`run_skill_script` with an `environment` changed in 2.14.0 (breaking, `ff61524`).** It takes `args`, `short_options` and `positional_args` like the `code_executor` path; through 2.13.0 it took a `command` string, and from 2.14.0 a call passing `command` returns `INVALID_ARGUMENTS`. Scripts run from the skill's directory, and only `.py`, `.sh` and `.bash` run (`UNSUPPORTED_SCRIPT_TYPE` otherwise). Update evalsets and instructions that expect the `command` shape.

An eval case that expects a skill to activate expects the call
`load_skill` with `{"skill_name": "claim-policy"}`. The argument is
`skill_name`, not `name`. **New in 2.15.0** (`c41bc42fb`):
the `load_skill` result gains `resources`, the skill's bundled paths
(`references/...`, `assets/...`, `scripts/...`; omitted when there are none), so
the model can find L3 files without `SKILL.md` listing each one.

Constructor (2.12.0): `SkillToolset(skills=None, *, registry, code_executor,
environment, skills_folder, script_timeout=300, save_output_artifacts=False,
additional_tools, tool_name_prefix, tool_filter, discovery_mode=LAZY,
lifecycle_config=None)`. `code_executor` and `environment` are mutually
exclusive; `skills_folder` needs an `environment` and an absolute path; duplicate
skill names raise. `discovery_mode` and `lifecycle_config` arrived in 2.10;
`save_output_artifacts` in 2.12. 2.9 has the rest.

## Four ways to supply skills

| Pattern | How | Use for |
|---|---|---|
| **Inline** | `models.Skill(frontmatter=models.Frontmatter(name=..., description=...), instructions="...", resources=models.Resources(references={...}, assets={...}, scripts={...}))` | a short skill that belongs with the code |
| **File-based** | `load_skill_from_dir(path)` for one folder, `load_skills_from_dir(path)` for every folder under it; 2.16.0 (`6686413c2`) adds `load_skill_from_markdown(markdown, *, resources=None)` (`from google.adk.skills import load_skill_from_markdown`; an ImportError on 2.15.1) for a `SKILL.md` held as a string, with no directory-name check and `ValueError` on missing or malformed frontmatter | the normal case; reviewable as Markdown |
| **External** | `load_skill_from_gcs_dir(bucket_name=..., skills_base_path=..., skill_id=...)`, or a `SkillRegistry` (e.g. `GCPSkillRegistry`) passed as `registry=` | skills shared across agents or teams |
| **Meta** | a skill whose instructions write new skills (a "skill creator") | letting the agent grow its own catalogue; review its output like code before loading it |

All loaders are in `google.adk.skills` (`_async` variants exist). Generated or
downloaded skills are code that runs inside your agent: read them, test them,
and pin the version you reviewed.

## Discovery and lifecycle (2.10+)

**Discovery.** `SkillDiscoveryMode.LAZY` (default) offers `list_skills`, costing
a model step before the first load and keeping names out of the system
instruction; right for a large or changing catalogue. `EAGER` drops `list_skills`
and injects the catalogue into the system instruction as XML, so the model can
call `load_skill` straight away; right for a few stable skills. Registry skills
are reachable only through `search_skills` in either mode.

**Lifecycle.** `lifecycle_config=SkillLifecycleConfig(...)`:

| Field | Default | Meaning |
|---|---|---|
| `enabled` | `True` | `False` keeps every skill active for the session regardless |
| `default_mode` | `PERSISTENT` | `PERSISTENT` stays active; `BOUNDED` also counts against the cap; `EPHEMERAL` is released when the turn that loaded it ends (under `run_live` it behaves as persistent) |
| `max_active_skills` | 5 | how many `BOUNDED` skills may be active per agent; loading past it releases the least recently loaded; below 1 raises `ValueError` |
| `skill_overrides` | `{}` | per-skill modes, by name |
| `revalidate_skills` | `False` | re-check active skills against their source each request; costs a lookup per skill per turn and invalidates the prompt cache when one changed; from 2.15.0 a changed skill is rewritten into the environment at its next script run, not the next request |

**The environment copy, new in 2.15.0** (`d94b5e214`, `5f2f2279c`). `run_skill_script` keeps the written skill's digest in `.adk_skill_hash` in the skill's folder and reads it on every script run: with `revalidate_skills` a differing digest rewrites the skill before the script runs (a failed write fails the run); without it the copy is kept unless the script is missing. Request building no longer writes skills, so a file read straight from the environment stays the old version until that skill's next script run (`load_skill_resource` is unaffected), and each environment gets one extra rewrite after the upgrade.

**The experimental flag is narrower than it sounds.** `ADK_ENABLE_SKILL_LIFECYCLE=1`
(experimental, off by default) gates exactly three things: the `unload_skill`
tool, the sentence about it in the default skill instruction, and pruning an
unloaded skill's instructions from later requests. The modes, the cap and the
overrides work without it, measured on 2.12.0.

Lifecycles trade context for repeat loads. A skill released every turn is
reloaded every turn; put that in the eval (a two-turn case expecting
`load_skill` twice) before you rely on it.

## Script outputs as artifacts (2.12)

`SkillToolset(..., code_executor=..., save_output_artifacts=True)` saves files a
skill script writes as artifacts in the artifact service, instead of leaving them
in the sandbox. Caps: 5 MiB per file, 16 MiB per run, 50 files. Only supported
with `code_executor`; combined with `environment` it raises `ValueError`. The
run needs an artifact service; the dev UI and the eval generator create an
in-memory one when none is given. Artifacts keep large outputs out of the chat history, which is the
[context-engineering.md](context-engineering.md) principle.

## What the review checks

`/adk:agent-review` and `lint_agent.py` detect `SkillToolset(...)`, inline
`models.Skill(...)` and `load_skill_from_dir` / `load_skills_from_dir` with a
literal path, read each `SKILL.md`, and report:

| Id | Severity | Finding |
|---|---|---|
| `AGT070` | **error** | invalid skill frontmatter: no `SKILL.md` or the skill directory is missing; `name` missing, not lowercase kebab-case, over 64 characters, or different from the directory name; `description` empty or over 1024 characters; `compatibility` over 500; `metadata` values of the wrong type; ADK raises at import (`ValidationError` or `ValueError`), so the agent never loads |
| `AGT071` | warn | a skill body over 500 lines or about 5k tokens (characters / 4); it is loaded whole on `load_skill`; move detail into `references/` |
| `AGT072` | info | the agent instruction repeats at least 40% of a skill's distinct non-blank lines (12+ characters) verbatim; the procedure is paid for on every request, which defeats progressive disclosure; keep it in the skill only |
| `AGT073` | info | a skill description shorter than 40 characters; the description is all the model sees before loading, so it drives activation; say what the skill does and when |
| `AGT074` | info | `lifecycle_config` uses `BOUNDED` / `EPHEMERAL` or `skill_overrides` while the agent's `.env` lacks `ADK_ENABLE_SKILL_LIFECYCLE`; a known runner below 2.10 adds that `SkillLifecycleConfig` exists only from 2.10; the modes and the cap work without the flag; it adds `unload_skill` and pruning of released skills' instructions (experimental) |
| `AGT075` | **error** | `SkillLifecycleConfig(max_active_skills < 1)`, literal or through a constant; ADK raises `ValueError` at construction |
| `AGT088` | info | a task marker with a ticket reference in a loaded skill's `SKILL.md` or `references/*.md` (a plain placeholder stays silent); resolve or delete it |
| `AGT083` | info | two skills on one agent whose descriptions share most of their words (the shorter has 4+ tokens; Jaccard ≥ 0.5 or containment ≥ 0.8); the model routes on name and description alone, so the broader one can take the other's requests; reword each in words the other does not use, and add a negative sibling activation case |

`load_skill`, `list_skills` and `load_skill_resource` count as known tools when
an evalset expects them, so coverage and tool cross-checks do not flag them.

## Evaluating a skill-equipped agent

Three scopes, from the Firebase team's eval-driven skill development
(`/adk:adk` `eval-engineering.md` maps them onto agents without skills):

1. **One skill**, 5 to 10 cases: given the skill is loaded, does the agent follow
   it? Expect the tool calls the skill's steps prescribe.
2. **Activation**: does the right request load the right skill, and an unrelated
   request load none? This is the description under test.
3. **End to end**: the whole journey, skills and all, as an ordinary evalset.

Activation has its own category in `/adk:eval-create`. In a `gen_cases.py` spec a
turn's `tools` list can name a skill instead of a tool call:

```json
[{"eval_id": "activation_claim_policy_hotel",
  "turns": [{"user": "Is a 900 EUR hotel night within policy?",
             "tools": [{"skill": "claim-policy"},
                       {"name": "lookup_limit", "args": {"category": "hotel"}}],
             "response": ""}]}]
```

`{"skill": "claim-policy"}` expands to the call `load_skill` with
`{"skill_name": "claim-policy"}` (prefixed when the toolset sets
`tool_name_prefix`; `"skill": "..."` on the turn itself puts the load first). The template
`eval-create/assets/templates/evalsets/activation.evalset.json` holds a positive
and a negative case. `coverage_matrix.py` reports a registered skill no case
activates (`EVS073`), and `validate_evalset.py` warns when a case expects
`load_skill` for a skill the agent does not register (`EVS074`). Score activation
with `tool_trajectory_avg_score` in `IN_ORDER` or `ANY_ORDER` mode, so a
`list_skills` call before the load does not fail the case.

**Collisions before cost.** The model picks a skill from its `name` and `description` alone: `list_skills` returns only those two fields (and `SkillDiscoveryMode.EAGER` puts the same list into the system instruction), and `load_skill` takes any name. So two failures happen before any body is read: **under-triggering** (the description says how the skill works, not what the user asks for) and **sibling hijacking** (a broad phrase in a neighbouring skill takes requests meant for this one). `AGT083` is the mechanical half — two registered skills whose descriptions share most of their words. The behavioural half is a negative activation case per sibling pair: a request meant for skill A expects `load_skill` for A and must not load B (`/adk:eval-create` `case-taxonomy.md`). Google's open-source `skill-reach` (`reach lint`, `reach overlap`, `reach eval --runs 3`) does the same for coding-agent skill folders, and pairs with a prose-level scanner for injection and exfiltration risks.

**With and without, three times.** One green run is not an evaluation. Run each case in two arms — the same prompt and a clean sandbox, without the skill and with it — at least three times each, and read the delta:

- **delta zero** usually means the skill never loaded; check activation before
  rewriting the body;
- **both arms pass equally fast**: the model already knows this, so the skill is
  "pure context tax" — delete it;
- **both pass, the skill arm with fewer turns or tokens**: an efficiency win, a
  separate signal from pass rate; keep both numbers.

The pass rate gives the verdict and the trajectory the reason (Melnyk, Tang and Zheng, below): a skill-arm failure that never called `load_skill` is a description problem, since the model picks a skill from its description alone; one that loaded the skill and still failed is a body problem;
a pass without the skill means the case does not need it, so change the case or retire the skill. With several skills on the agent, remove only the one under test, and read how the no-skill arm fails (asked, guessed or kept searching) as part of the result.

For an ADK agent the arms are two agent builds (one without the toolset) over one evalset, run with `run_evals.py --runs 3`; this plugin's own suite does the same for its skills (`evals/README.md` in the plugin root). Run the arms in CI or a container, never on a laptop: cached credentials, exported project ids and shell history let the no-skill arm pass for the wrong reason. Re-run the matrix on every model upgrade and delete the skills whose delta has dropped to zero.

**Tuned skills: paired, held out, checked for leaks.** When a skill is tuned over many rounds, by hand or by an automated search, three habits from Google's skill-optimizer write-up keep the score honest (Nardini and Nawalgaria, below):

- run each candidate beside the current skill on the same tasks in the same window and score the difference, since model latency moves both arms together;
- keep some tasks out of the tuning entirely and check the winner on them once, at the end;
- distrust a skill that scores far above the baseline on the tuning tasks and falls back on the held-out ones: it has usually absorbed the answers.

Do not assume a hand-written skill helps; theirs made no measurable difference against no skill. What paid was the agent's most common failure turned into rules (running out of time: keep a working result in place early, stop as soon as the check passes), which is the habits point below.

**Habits, not documentation.** Skills that paste reference tables the model already knows add almost nothing and push the constraints that matter out of view. The ones that pay encode habits: check a command's flags at the leaf sub-command before anything that changes state, use least-privilege credentials, ask before a billable change. A thin discovery skill that loads the specialised ones on demand keeps the catalogue small, as Google's Cloud Developer plugin does with its gateway skill and its guardrail skills that validate CLI syntax and block destructive or key-downloading calls. `AGT072` catches the opposite move, the procedure copied into the instruction.

---

Sources: Nigam and Saboo, "Developer's guide to building ADK agents with
skills", Google Developers Blog, 2026-04-01,
https://developers.googleblog.com/developers-guide-to-building-adk-agents-with-skills/
(the format, L1/L2/L3 and their budgets, the four patterns; paraphrased);
Charlotte Liang, "Eval-driven development: how we build better agent skills for
Firebase", Firebase blog, 2026-08-11,
https://firebase.blog/posts/2026/08/eval-driven-development-agent-skills (the
three scopes). Weinmeister and Blount, "Five rules for evaluating agent
skills before they bloat your context window", Google Cloud Blog, 2026-11-03,
https://cloud.google.com/blog/topics/developers-practitioners/evaluate-agent-skills-before-they-bloat-your-context-window
(collisions, the paired ablation, the deletion rule, clean sandboxes, habits;
paraphrased, one phrase quoted); Samborski, "Google Cloud Developer plugin now
available in Antigravity Marketplace", Google Cloud Blog, 2026-11-03,
https://cloud.google.com/blog/topics/developers-practitioners/google-cloud-developer-plugin-now-available-in-antigravity-marketplace
(the discovery and guardrail skills; paraphrased); Nardini and Nawalgaria,
"Building an agent skill optimizer with AlphaEvolve, Harbor and Gemini 4 Argon",
Google Cloud Blog, 2026-11-06,
https://cloud.google.com/blog/topics/developers-practitioners/how-to-build-an-agent-skill-optimizer-with-alphaevolve-and-harbor
(paired candidate and baseline, holdout, the answer leak; paraphrased, no
figures reproduced); Weale, Yang and Biernat, "Optimizing a 200,000-line Python
codebase overnight with Gemini 4 Argon", Google Developers Blog, 2026-10-13,
https://developers.googleblog.com/optimizing-a-200000-line-python-codebase-overnight-with-gemini-4-argon/
(the `.agents/skills` layout as used; paraphrased); Sam Saccone and Madhuri
Garikapati, "Agent Distraction", Google Developers Blog, 2026-11-06,
https://developers.googleblog.com/agent-distraction/ (stale references as detours;
paraphrased, no figures reproduced). `adk-python: .agents/skills/` counted at
`175682204`; `RunSkillScriptTool` (`ff61524`), frontmatter delimiters (`25105b4`)
from the 2.14.0 CHANGELOG and wheel; `adk-docs: docs/skills/index.md` at `1b75e2de3`. `list_skills` output
(`skills/prompt.py`) measured on 2.9.2 and 2.13.0. `adk-python: tools/skill_toolset.py`
(tools, `SkillDiscoveryMode`, `SkillLifecycleMode`, `SkillLifecycleConfig`, the
artifact caps; `save_output_artifacts` is commit `beaef0d`, in `v2.12.0`),
`skills/models.py`, `skills/_utils.py`, `features/_feature_registry.py`
(`SKILL_LIFECYCLE`), `contributing/samples/environment_and_skills/`; every
signature, tool schema and validation error above measured on the installed
2.12.0 wheel, with 2.9.2 and 2.11.0 compared for the constructor. The `resources` key: `tools/skill_toolset.py` (`LoadSkillTool`) at main `287c0b0e6`; `.adk_skill_hash` (`_SKILL_HASH_MARKER_FILE`) measured at main `13b6ae89c`; `c41bc42fb`, `d94b5e214` and `5f2f2279c` are all in tag `v2.15.0` (`802db43ab`). `load_skill_from_markdown`: `skills/__init__.py` and `skills/_utils.py` at main `bee78e7ce` (`6686413c2`), in tag `v2.16.0` (`90c839560`; the import measured on the 2.16.0 wheel). Reading an ablation from the trajectory: Dima Melnyk, Jonah Tang and Bo Zheng, "Evaluating sandbox agents with Harbor on Gemini platform", Google Developers Blog, 2026-12-16, https://developers.googleblog.com/evaluating-sandbox-agents-with-harbor-on-gemini-platform/ (about harness agents, no ADK content; paraphrased, no figures reproduced).
