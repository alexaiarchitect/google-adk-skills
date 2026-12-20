# Third-party notices

This plugin distills and adapts material from the following projects. Their
copyright notices are reproduced below as required by the Apache License 2.0.
A copy of the Apache License 2.0 is in `LICENSE`.

Every claim in this plugin's references was read at one of the snapshots named
below. The commit id is given so any statement can be checked against the exact
tree it came from.

## Google Agent Development Kit — Python (`google/adk-python`)

    Copyright 2025-2026 Google LLC
    Licensed under the Apache License, Version 2.0
    https://github.com/google/adk-python

Snapshot (sync of 2026-12-20, checked 2026-12-20): releases **2.17.0** and
**2.17.1** (both released 2026-12-17). Tag `v2.17.0` = `afe0a2529`: `main` up to
the fork `a293753e4` plus four cherry-picks (`84b0a441c` built-in and function
tools on Gemini 3+ through the Gemini API, `56beb33bb` `gemini-decision-2` as the
decisions default, `8aac65ed2` the workflow credential re-prompt, `4f5da8aa8` =
`42151c7d1`). Tag `v2.17.1` = `a30fa28f4`: `v2.17.0` plus `8921b94f3` (unnumbered
`-latest` Gemini aliases treated as current models) and `012496b02` (LiteLLM proxy
session id). Every sha the pages labelled "main after 2.16.1" is an ancestor of
`v2.17.0` (checked with `git merge-base --is-ancestor`), so those labels now read
"2.17.0"; `cf5334bf6` (judge rationale in result files) and `ebdb2f0cc`
(per-operation OpenAPI servers) are not in 2.17.x and read "main after 2.17.1".
`main` at `0a39bd4e6` (2026-12-18), 106 commits after the fork; its `version.py`
reads 2.17.1, so the checks treat a git-main build as 2.17.1. New main-only facts
the plugin acts on: `9cce97796` (`AGT100`), `0b1ab1175` (`AGT101`), `e75abd740`
(`CFG081`), `cb2629cf9` (YAML tool arguments), `4959b1851` (LiteLLM reasoning
tokens), `5c12a7feb` (MCP resources and confirmation, read only). Measured against
the 2.17.1 wheel (google-genai 2.34.0, google-cloud-aiplatform 2.13.0, tabulate
0.10.0), `git archive`s of `v2.17.0` and `0a39bd4e6`, and the 2.16.1 wheel, with
fake models and no model API call; `8aac65ed2`, `5c12a7feb` and `012496b02` read
only. Before that (sync of 2026-12-15): release **2.16.1** (released
2026-12-10; tag `v2.16.1` = `cac3311a4`, `v2.16.0` plus `3e4a6a732` (Gemini 4 Live
models on the Gemini 3 Live path), `2cd85304c` and `7296be460` (mTLS certificate
and service-account token reload), cut from the same fork point `5697bbd80`) and
`main` at `328df69ee` (2026-12-15), 129 commits after `edf3caa80`, none in the tag;
`main`'s `version.py` reads 2.16.1, so the checks treat a git-main build as 2.16.1.
`git merge-base --is-ancestor <sha> v2.16.1` fails for every sha the pages labelled
"main after 2.16.0", so those labels now read "main after 2.16.1" and "through
2.16.1"; labels for what 2.16.0 shipped stay. New main-only facts: `137176d22`
(`auth_config` on `node()` / `build_node()`), `2b46f6625` and `72988bf4b`
(classifier questions and Vertex AI), `a007a1ff5` (rubric verdict by first word),
`526e379d3` (environment simulation state per session), `9101195ae`
(`session_input.events`), `cf5334bf6` (`details.rationale` / `metadata`; result
files 2.16.1 cannot load), `5d9f3dfc2` (`min_over_runs` on efficiency metrics),
`87bf5921c` (captured sessions), `decea1351` (Live chunks counted once),
`055991835` (`include_contents='none'` after a thought-only event), `f530127f5`
(rich types in structured output), `6de0de67c` (a required `None` kept),
`f31399741` (`use_as_output` children), `ebdb2f0cc` (per-operation OpenAPI
servers), `92eb09709` (the `plugins` warning), `116767aef` and `a6ece03cb` (grid
search), `bd2b78bc7` (529 as a fallback code), `89a764e1b`, `4fcf00dab` and
`c4b62febb` (plugins), `2e10afcbd` (cache sizing), `8ae0d4e42` (Firestore state),
`42151c7d1` (buffered sessions), `083cbfaf6` and `51d74bac0` (judge prompts and
timeouts); the `BaseLlm` judge model, added and reverted (`896be7a76`,
`1719d0ed4`), changes nothing. Measured against the 2.16.1 wheel (google-genai
2.34.0, google-cloud-aiplatform 2.12.0, tabulate 0.10.0) and that main checkout,
except that `89a764e1b`, `4fcf00dab`, `c4b62febb` (beyond its arguments),
`083cbfaf6`, `51d74bac0`, `2e10afcbd`, `8ae0d4e42`, `42151c7d1` and `bd2b78bc7`'s
eval retry codes were read, not run, and `f530127f5`'s and `055991835`'s effects
were run at helper level, not end to end. Before that (sync of 2026-12-08): release **2.16.0** still, and `main` at
`edf3caa80` (2026-12-08), 37 commits after `b454d287d` and 49 after the fork from
which `v2.16.0` was cut, in no tag; `main`'s `version.py` reads 2.16.0. Main-only
facts of this sync are labelled "main after 2.16.0 (`edf3caa80`)": `2fbd38dfb`
(`Workflow(graph=)` validated), `372c89a1a` (two plugins return `None`),
`f17b433b6` (MCP tool list paging), `624374a67` (prefixed framework names),
`70ea6496b` (OAuth `state`, breaking), `cd370b4d6` and `c6e23e1e7` (A2A
`FileUriPolicy`, denied by default, breaking), `0d3e18583` (three-argument results
managers), `edf3caa80` (transfer eligibility), `11def2b3a` (live context updates),
`4f9780792` (cache sizing), `19e61f794` (`v1beta` per request), `678d88749` (several
app names on one engine), `91ee804d2` (stateful execution id), `5745c06fa` (blank
path parameters), `d42044e59` (dates and decimals as node input) and `d95678cb3`
(the API error of a rejected stream). Labels naming `b454d287d` stay: those commits
are still unreleased. Measured against the 2.16.0 wheel and that main checkout, except that
`11def2b3a`, `4f9780792`, `19e61f794`, `70ea6496b`, `edf3caa80`, `d42044e59` and
`d95678cb3` were read, not run. Before that (sync of 2026-12-05): release **2.16.0** (released 2026-12-03; tag
`v2.16.0` = `90c839560`, 75 commits after `v2.15.1`, forked from `main` at
`5697bbd80`) and `main` at `b454d287d` (2026-12-04), 12 commits after the fork,
none in the tag; `main`'s `version.py` reads 2.16.0. `git merge-base
--is-ancestor <sha> v2.16.0` succeeds for every sha the pages labelled "main after
2.15.1" (`0cbbe7ca4`, `a4929329c`, `9f0ed1f83`, `cd867daa9`, `3b4c72e99`,
`6700fc9cc`, `e35763142`, `1c384506e`, `9c22a89fe`, `5523aa733`, `163bfc068`,
`50961696a`, `6686413c2`, `740eacc9d`, `b4ae4fb8d`, `bee78e7ce`, `e3dbdc172`,
`f04b5fe42`, `f578fcd2d`), so the pages now label them "New in 2.16.0
(`90c839560`)", with the new 2.16.0 facts `f9c5331fb` (judge labels in
`final_response_match_v2`, `CFG080`), `a60ed1b24` (the `response_match_score`
tokeniser), `8fe561f57` (BigQuery eval SQL pairs `transfer_to_agent` with an
empty response), `8f4e747` (`GroundingPlugin` fact scopes), `17c4a10af` (live
callbacks get copies) and the frozen `Workflow.retry_config` of `f04b5fe42`
(`AGT091`). Main-only facts are labelled "main after 2.16.0 (`b454d287d`)":
`84e103b79`, `b20736916`, `b454d287d` (workflow resume), `d7a9a0a39`
(`BaseEnvironment.release()`), `416c5e03f` (Gemini 4 Live), `62dc17e1d` (MCP mTLS
skipped for non-HTTPS). Measured against the 2.16.0 wheel (google-genai 2.34.0,
and 3.7.0 overlaid), the 2.15.1 wheel and that main checkout. Before that (sync
of 2026-12-01): release **2.15.1** and `main` at
`a7a1f24f5` (2026-12-01), 15 commits after `bee78e7ce`; `main`'s `version.py`
then read 2.15.1. The main-only facts of that
snapshot, then labelled "main after 2.15.1 (`a7a1f24f5`)": `0cbbe7ca4` (the
`AgentEvaluator` detail table with tabulate older than 0.10, `ENV016`),
`a4929329c` (the bounded, creator-scoped A2A task store), `9f0ed1f83`
(token-threshold compaction reads the first hop's prompt count), `cd867daa9`
(LiteLlm signed thinking), `3b4c72e99` and `6700fc9cc` (artifact names and
display names); `e35763142` (Eventarc stable) and the rest are not stated.
Measured against the 2.15.1 wheel with tabulate 0.9.0 and 0.10.0, the 2.9.2,
2.11.0-2.15.0 wheels and that main checkout. Before that (sync of 2026-11-28):
release **2.15.1** (released 2026-11-24; tag
`v2.15.1` = `4798b7fe4`, a patch on the 2.15 release branch, which forks from
`main` at `ecc6b6e01`: `v2.15.0` plus five commits, the four fixes `debf43da4`,
`347dca6b2`, `c4bdc846f`, `6a4ba6adf` and the release commit; merged back by
`4e3aff79a`) and `main` at `bee78e7ce` (2026-11-28), 28 commits after the
previous snapshot `2b90353cd`; `main`'s `version.py` reads 2.15.1. Every sha the
references cite was classified with `git merge-base --is-ancestor <sha> v2.15.1`
and by patch id: `5523aa733` and `7b07e7df7` are not ancestors, but their content
is in 2.15.1 as `c4bdc846f` and `6a4ba6adf`, so the pages describe them as 2.15.1
behaviour; `9efe12527`, `f04b5fe42`, `740eacc9d` and `f578fcd2d` are still only on
`main`, then labelled "main after 2.15.1 (`bee78e7ce`)" with the new main-only facts
(`276b7e0e6`, `d723cb87b`, `b4ae4fb8d`, `6686413c2`, `8d064dc91`, `0019b8658`,
`825a44c5d`, `e3dbdc172`, `163bfc068`, `84cb0742b`, `bee78e7ce`). Behaviour was
measured against the installed 2.15.1, 2.15.0, 2.14.1 and 2.9.2 wheels (Claude
probes with anthropic 0.78.0, 0.125.0, 1.17.0, 2.0.0 and 2.14.0) and that main
checkout. Before that: release **2.15.0** (released 2026-11-19; tag `v2.15.0` =
`802db43ab`, forked from `main` at `ecc6b6e01` and merged back by `e636d5889`;
175 commits after `v2.14.1`) and `main` at `2b90353cd` (2026-11-20), 38 commits
after `13b6ae89c` (2026-11-17), 13 of them after the fork; then labelled "main
after 2.15.0" were `9efe12527`, `f04b5fe42`, `5523aa733` and `740eacc9d`. Before that: release
**2.14.1** (PyPI upload 2026-11-12; tag `v2.14.1` = `ae1265b13`, `v2.14.0` plus
the Agent Engine tracing fix `87e53990a` and the release commit) and `main` at
`13b6ae89c` (2026-11-17), 29 commits after `287c0b0e6` (2026-11-14), with no
release among them. `287c0b0e6` was 42 commits after `efc7717bf`
(2026-11-10), the release merge `1ae967e33` among them. Before that: release **2.14.0** (PyPI upload 2026-11-07; tag
`v2.14.0` = `93814c347`, on a release branch forked from `main` at `1f49e2894`
with ten release-only commits, five of them cherry-picks) and `main` at
`efc7717bf` (2026-11-10), 21 commits after `1cb926d5b` (2026-11-07), with no new
release at the time; `tool_parameter_match` (`04ba41209`) is the one new metric
among them. `1cb926d5b` was 29 commits after `175682204`
(2026-11-05), the release merge `5c4fa9285` among them (so `main`'s `version.py`
also reads 2.14.0). Every sha the references cite was classified with
`git merge-base --is-ancestor <sha> v2.14.0`: those in the tag are described as
2.14.0 behaviour, the rest as then only on main. Behaviour was measured against the installed
`google-adk[eval]` 2.9.2, 2.13.0 and 2.14.0 wheels and a main checkout. Before that,
`175682204` was 31 commits after `70e1cbde7` (2026-11-04), none of them in a
release at the time; before
that `70e1cbde7` was 32 commits after `ee8720162` (2026-11-02), none in a release
either; before that `ee8720162` was 63 commits after `dfd534a88` (2026-10-29; local checkout
`3b74a99bd`), none in a release either; before that `dfd534a88` was 87
commits after `12c7bed76` (2026-10-24), none in a release either (all of them are in 2.14.0 except the ten
commits then only on main that the pages name). The `v2.13.0` release tag is
`d68ca857` (2026-10-23), which sits on a release branch: it is the merge-base
`a221ccd8` plus twelve release-only commits (ten of them cherry-picks of later
`main` commits), and `main` carries 49 commits after that merge-base. Behaviour
was also measured against the installed `google-adk[eval]` 2.9.2, 2.12.0 and
2.13.0 wheels (and, at earlier snapshots, 2.10.0 and 2.11.0); where a change is
only on `main` and not in a release, the reference page says so. Previous
snapshot before those: `a6ed8590` (2026-10-17, after `v2.12.0`, tag `38381f65`).

Used as the authoritative source for the evaluation data model, criteria
catalog, CLI surface and agent-loading rules described in this plugin's
references. No source files are redistributed.

## Google ADK documentation (`google/adk-docs`)

    Copyright 2025-2026 Google LLC
    Licensed under the Apache License, Version 2.0
    https://github.com/google/adk-docs

Snapshot: `7b4125aec` (2026-12-20 sync; 14 commits since `e28a9d92b`: the Gemini
Decisions classifier guide `docs/agents/models/classifiers/gemini-decisions.md`
(`02bb2ea00`, cited in `workflow-graphs.md`; its configuration table still lists
`gemini-decision-1` as the default, which 2.17.0 changed), "Agent Platform" reworded
to "Google Cloud" / "Gemini platform" in pages the plugin cites (no fact changed),
2.17.0 and 2.17.1 reference regenerations; none of the 46 cited paths moved);
previously `e28a9d92b` (2026-12-15 sync; 38 commits since `4beb68c9f`: the classifier
guide `docs/agents/models/classifiers/index.md` (`ce73a158e`, cited in
`workflow-graphs.md` for uncalibrated `LlmClassifier` probabilities) and its TypeSafe
page (`e28a9d92b`), the model fallback page `docs/agents/models/fallback.md`
(`8cfb520e5`, `model-policy.md`), pages for Google-hosted MCP servers and the Agent
Runtime Environment, 2.16.1 reference regenerations, and Java, Kotlin, Go and
TypeScript pages; nothing under `docs/evaluate/` changed); previously `4beb68c9f` (2026-12-08 sync; 11 commits since `1fb25c4db`: new pages for
the Cloud Run sandbox, the Load Web Page tool, CrewAI tools and LangGraph agents,
`RemoteMcpServer` on the managed-agents page, the ADK 2.0 page split per language,
and Kotlin 2.0.0; none changes a page here); previously `1fb25c4db`
(2026-12-05 sync), 13 commits since `8ea6400b7`: the
2.16.0 API, REST and CLI references (`--update_if_exists`, `cli-reference.md`),
`runtime/api-server.md` creating a session with a `POST .../sessions` body
instead of the deprecated `.../sessions/{id}` path (`eb9da402e`,
`shadow-rollout.md`), the Visual Builder page marked deprecated (`1fb25c4db`,
`environment.md`), a LangChain tool page, a "Get user choice" page, the Eventarc
experimental note removed, and Kotlin and Java pages; previously `8ea6400b7`
(2026-12-01 sync), four commits since `d03361c70`: the
2.15.1 API and CLI references regenerated (version strings only), a VirusTotal
MCP integration page, `555f23458`, cited in `app-and-plugins.md` for
`tool_filter` scoping, and Kotlin 1.7.0; previously `d03361c70` (2026-11-28 sync),
ten commits since `416a74dbd`: the
REST reference regenerated for 2.15.1, `ac1af2cce`, which drops the claim in
`observability/logging.md` that span content capture also needs
`OTEL_SEMCONV_STABILITY_OPT_IN` (true on the default telemetry schema v2, measured
on 2.15.1; `evidence.md` keeps the schema v1 caveat), `71c6ed565`, a Google Maps
grounding page, and Go, Kotlin, TypeScript and Java pages; previously `416a74dbd`
(2026-11-21 sync), twelve commits since `7b8fdde56`: the
CLI and API references regenerated for 2.14.1 and 2.15.0, Go, Kotlin and Java
pages, and `71d96088c`, which scopes `DatabaseSessionService`'s two-tier locking
to Python (`state-and-memory.md`); previously `7b8fdde56` (2026-11-17; an Arize
evaluation-guide link, Go and Kotlin snippets, and the Preview label removed from
deferred scheduling, none of it stated by this plugin), before that `9c7037a5a` (2026-11-13), before that `ba6f5f826` (2026-11-09), before that `1b75e2de3`, before that `222adf7ee`, before that `dd6f16c0f`, before that
`5f1b1b5b3`, before that `49c928f1e`, before that `cc53b6c14`, before that
`923938a4`). The 15 commits since `ba6f5f826` remove Experimental labels from
features now stable in Python, fix broken snippets and stale claims on the
agents, context, streaming and callbacks pages (one corrects this plugin:
`after_agent_callback` returning `Content` adds an event after the agent's own
output instead of replacing it, measured on 2.9.2 and 2.14.1), note that
`save_live_blob` also saves the user's image frames from 2.14 (`live-agents.md`),
and add Go and Kotlin pages; the context page's new claim that constructing a
`ContextCacheConfig` warns did not reproduce (no warning on 2.13.0 or 2.14.1), so
it is not repeated here. The ten commits between `1b75e2de3` and `ba6f5f826` regenerate the CLI, REST and API
references for 2.14.0 (one precision taken: the agent_engine `--python_version`
default is the `.agent_engine_config.json` value, else 3.11), correct the tools
and graph pages (nothing contradicts this plugin), and move the BigQuery toolset
to `google.adk.integrations.bigquery` and the GKE install to `[extensions]`
(`environment.md`). Of the eight commits since `222adf7ee`, one matters here:
`f6a10d70c` marks Skills experimental only in TypeScript and Kotlin, so Python
skills are no longer labelled experimental (`skills-and-progressive-disclosure.md`);
the rest are Go, Java and Kotlin pages, link fixes, and the docs repo's own
`integration-review` skill. The two commits between `dd6f16c0f` and `222adf7ee` add `docs/graphs/retry.md`
(retry and timeout defaults for graph nodes, covered in `workflow-graphs.md`) and
`docs/integrations/google-api-toolsets.md` (the Google Apps toolsets, covered in
`tool-crosscheck.md`). The four commits between `5f1b1b5b3` and `dd6f16c0f`: the Java 1.14.0 API reference and its Javadoc rendering,
review follow-ups to `docs/agents/models/google-gemini/deferred-schedule.md`
(the page dates from 2026-10-01; first covered here in `batch-and-gating.md`),
and the BigQuery agent analytics page (Go plugin, Python 2.13.0 updates
including the agent evaluation views, covered in `app-and-plugins.md`). The four
commits between `49c928f1e` and `5f1b1b5b3` touch
only the Java and TypeScript API references and Kotlin snippet CI, nothing for
Python. Nothing under `docs/evaluate/` changed in the latest twelve
commits; new are the Gemini 3.8 Live models and the voice-architectures
(speech-to-speech and cascade) pages under `docs/live/`, and the CLI reference
regenerated for 2.13.0 (version strings only). Earlier:
`docs/agents/service-registration.md`, the Cloud Run sandbox flag in
`docs/deploy/cloud-run.md` and the Agent Lens link in `docs/integrations/weave.md`.

Used as a source for the condensed reference pages, including
`docs/context/caching.md` for the context-caching reference.

## Google ADK recipes (`google/adk-recipes`)

    Copyright 2025-2026 Google LLC
    Licensed under the Apache License, Version 2.0
    https://github.com/google/adk-recipes

Snapshot: `c3868e023` (2026-12-20 sync; three commits since `c96d72207`:
`ambient-quality-agent` v0.6.0 (a SQL storage backend and trajectory views; the
plugin's layout and sweep findings for it unchanged), CI and a diagram; the AQuA
recipe's path re-checked for `diagnosis.md`, which describes its article, not its code); previously `c96d72207` (2026-12-15 sync; three CI and governance commits since
`abe4dabd`: action bumps, a review gate, CODEOWNERS and a triage skill under
`.agents/`; no recipe changed); previously `abe4dabd` (2026-12-08 sync; one CI-only commit since `14e4d8e3`);
previously `14e4d8e3` (2026-12-05 sync), two commits since `c003b3c4`:
`ambient-quality-agent` now classifies a metric result whose rubric verdicts are
all undecided and that has no score as errored, not passed (its own reading of
Vertex eval SDK results; the 13 `EVAL.yaml` assertion types are unchanged), and
an SSRF fix in `high-volume-document-analyzer`; neither changes a page;
previously `c003b3c4` (2026-12-01 sync), one commit since `252a57c4`:
`core/python/ambient-quality-agent` v0.5.0, `google-adk>=2.13.0`, still without
evalsets, with its own GCS-backed A2A task store; `layouts.md`); previously
`252a57c4` (2026-11-28 sync), two CI-only commits since `9472726a7`,
action bumps and a Terraform removal, no recipe changed; previously `9472726a7`
(2026-11-21 sync), one commit since `ead8d7f74`: proposal
triage, issue routing and plugin CI, including `tools/run_plugin_eval.py`, a
static `EVAL.yaml` scorer with 13 assertion types and a `threshold` floored at
0.80, and `tools/validate_plugin_scaffolding.py`, a plugin-layout check, both
described in `managing-evalsets.md` and `layouts.md`; previously `ead8d7f74`
(2026-11-17; `ambient-quality-agent` v0.4.0, whose review model is now
`gemini-4-hydrogen` (`model-policy.md`), and unpinned `long-horizon-harness`
sandbox dependencies), before that `e05958ea5` (2026-11-13), before that `a93b9cc9c` (2026-11-09), before that `64f61c6ac`, before that `5eee5c911`, before that `dc11493fa`, before that
`584a7e634`, before that `665f7b2a1`, before that `a6d62a409`, before that
`05811bba`). Since `a93b9cc9c`, five commits: two new `contrib/python` ADK 2.0
workflows (`code-security-fixer`, `evolutionary-llm-optimizer`), a deep-search
credentials fix, a README fix, and `long-horizon-harness` defaulting its root
model to `gemini-4-carbon` (`model-policy.md`). Between `64f61c6ac` and `a93b9cc9c`, one commit: a genmedia-for-commerce token
header, nothing about ADK. Between `5eee5c911` and `64f61c6ac`, three commits: a README video thumbnail and the
genmedia-for-commerce try-on classifier, prompts and goldens, with no agent,
evalset or eval config changed. Between `dc11493fa` and `5eee5c911`, three commits: genmedia-for-commerce (a newer
video model, variation rules) and a staged-ui-widgets deployable with a Windows
path test, nothing about ADK eval structure; unchanged but newly cited, the
`long-horizon-harness` journey evalset whose per-turn rubrics `EVS121` flags
(`rubric-authoring.md`). Between `584a7e634` and `dc11493fa`, six commits: genmedia-for-commerce fixes, CI action bumps, an image
link, and `core/python/ambient-quality-agent` v0.3.0, which raises its floor to
`google-adk>=2.13.0` and adds an OpenTelemetry plugin package — operational
changes, nothing about ADK eval structure. Between `665f7b2a1` and `584a7e634`: the new
`core/python/adk-voice-agent` (a Gemini Live voice agent with two `agents-cli`
eval suites; its eval layout is described in `layouts.md`, `live-agents.md` and
`user-simulation.md`, and none of its graders, prompts or datasets is copied) and
genmedia-for-commerce fixes. Since `a6d62a409`: `core/python/ambient-quality-agent` v0.2.0, and
`long-horizon-harness` moved 69 of its 78 eval cases to `agents-cli eval`
datasets (`af088392`), keeping two `adk eval` replay suites. The repository is
organised in three layers: reference patterns under `core/`, installable
plugin skills under `plugins/` (with an `EVAL.yaml` per skill), and deployable
services under `contrib/`. Its `AGENTS.md` still names `gemini-3.7-flash` as the
replacement model.

Used as a source for the model-deprecation policy this plugin applies, for the
`EVAL.yaml` shape `validate_eval_yaml.py` checks, and as background for the
project conventions its scaffolds follow. The scaffold
templates under `skills/agent-create/assets/templates/` are **original work**,
written for this plugin and informed by the recipes' layout — no recipe source
file is redistributed or derived from.

## Background reading

Sixty-one Google-authored articles (one co-written with CopilotKit) informed the context-caching,
eval-engineering, shadow-rollout, merge-gates, behavioural-tests, skills,
context-engineering, layouts, improvement-loop, user-simulation, case-taxonomy,
state-and-memory, workflows, maturity, rubric-authoring, live-agents,
workflow-graphs, app-and-plugins, eval-ready-architecture, model-policy, review-rule, review-checklist, calibration, custom-metric, trap-mock and CLI
guidance, plus the environment, environment-simulation, evidence, reliability, diagnosis, tool-crosscheck, persona, memory-test, triage, tiered-pipeline, managing-evalsets, metric-catalog, runtime-controls, failure-shapes, golden-traces, quality-review, adversarial-case and maturity notes. Nothing is reproduced from them: the references
paraphrase their ideas in this plugin's own words, cite them by title and URL in
their `Sources:` footers, and quote no more than a short phrase.

- Balaji Subramaniam, "How to slash token costs with context caching in agent
  harnesses", Google Cloud on Medium, 2026-09-01 —
  https://medium.com/google-cloud/how-to-slash-token-costs-with-context-caching-in-agent-harnesses-6431ba16d931
  (shared by Google Cloud Tech at
  https://x.com/GoogleCloudTech/status/2095201318348722507).
- Vlad Kolesnikov, "From 'vibe checks' to continuous evaluation: engineering
  reliable AI agents", Google Cloud blog, 2026-02-28 —
  https://cloud.google.com/blog/topics/developers-practitioners/from-vibe-checks-to-continuous-evaluation-engineering-reliable-ai-agents
  (shared by Google Cloud Tech as "6 ways to test AI agents with eval
  engineering", https://x.com/GoogleCloudTech/status/2095549949870289285).
- Charlotte Liang, "Eval-driven development: how we build better agent skills
  for Firebase", Firebase blog, 2026-08-11 —
  https://firebase.blog/posts/2026/08/eval-driven-development-agent-skills.
- Selbie, Zamora, Carah and DeMartino, "Evaluating AI agents: moving past the
  vibe check", Google Developers Blog, 2026-10-15 —
  https://developers.googleblog.com/evaluating-ai-agents-moving-past-the-vibe-check/
  (`merge-gates.md`, `maturity.md`, `tiered-pipeline.md`, `eval-engineering.md`,
  `batch-and-gating.md`).
- Ippolito and Saadati, "Three layers, one repo: a tour of google/adk-recipes",
  Google Developers Blog, 2026-10-15 —
  https://developers.googleblog.com/three-layers-one-repo-a-tour-of-googleadk-recipes/
  (`layouts.md`, `managing-evalsets.md`).
- Mullen and Gunderman, "The anatomy of harness engineering: how to evaluate,
  iterate, and guard AI coding agents", Google Developers Blog, 2026-09-09 —
  https://developers.googleblog.com/the-anatomy-of-harness-engineering-how-to-evaluate-iterate-and-guard-ai-coding-agents/
  (`behavioral-tests.md`, `case-taxonomy.md`).
- Nigam and Saboo, "Developer's guide to building ADK agents with skills",
  Google Developers Blog, 2026-04-01 —
  https://developers.googleblog.com/developers-guide-to-building-adk-agents-with-skills/
  (`skills-and-progressive-disclosure.md`).
- Hangfei Lin, "Architecting efficient context-aware multi-agent framework for
  production", Google Developers Blog, 2025-12-04 —
  https://developers.googleblog.com/architecting-efficient-context-aware-multi-agent-framework-for-production/
  (`context-engineering.md`, `state-and-memory.md`).
- Dima Melnyk and Jason Dai, "Driving the Agent Quality Flywheel from Your
  Coding Agent", Google Developers Blog, 2026-06-30 —
  https://developers.googleblog.com/driving-the-agent-quality-flywheel-from-your-coding-agent/
  (`improvement-loop.md`, `eval-engineering.md`, `cli-reference.md`,
  `merge-gates.md`).
- Stephen Allen, "How to Evaluate Live & Voice Agents in ADK", Google
  Developers Blog, 2026-08-24 —
  https://developers.googleblog.com/how-to-evaluate-live-voice-agents-in-adk/
  (`user-simulation.md`).
- Shubham Saboo and Eric Dong, "Build Long-running AI agents that pause,
  resume, and never lose context with ADK", Google Developers Blog,
  2026-05-12 —
  https://developers.googleblog.com/build-long-running-ai-agents-that-pause-resume-and-never-lose-context-with-adk/
  (`case-taxonomy.md`, `state-and-memory.md`).
- Alex Martin and Dima Melnyk, "Agent and Model Evaluations in Gemini
  Enterprise Agent Platform are now GA", Google Developers Blog, 2026-07-31 —
  https://developers.googleblog.com/agent-and-model-evaluations-in-gemini-enterprise-agent-platform-are-now-ga/
  (`improvement-loop.md`, `maturity.md`).
- Pier Paolo Ippolito and Elia Secchi, "Powering the Agent Development
  Lifecycle with any framework, from ADK to LangChain and beyond", Google
  Developers Blog, 2026-10-21 —
  https://developers.googleblog.com/powering-the-agent-development-lifecycle-with-any-framework-from-adk-to-langchain-and-beyond/
  (`cli-reference.md`, `workflows.md`, `merge-gates.md`, `improvement-loop.md`).
- Karl Weinmeister, "One Agent Development Kit, five languages", Google Cloud
  blog, 2026-10-13 —
  https://cloud.google.com/blog/topics/developers-practitioners/one-agent-development-kit-five-languages
  (`cli-reference.md`, `workflows.md`, `layouts.md`, `README.md`).
- Shubham Saboo and Eric Dong, "Build zero-trust AI agents with Google's Agent
  Development Kit", Google Developers Blog, 2026-08-17 —
  https://developers.googleblog.com/build-zero-trust-ai-agents-with-googles-agent-development-kit/
  (`behavioral-tests.md`, `app-and-plugins.md`).
- Pier Paolo Ippolito and Elia Secchi, "Hill-Climbing Agent Quality with Agents
  CLI Evaluation", Google Developers Blog, 2026-10-28 —
  https://developers.googleblog.com/hill-climbing-agent-quality-with-agents-cli-evaluation/
  (`improvement-loop.md`, `merge-gates.md`, `maturity.md`, `layouts.md`).
- Casey West, "Four evaluation engineering lessons learned from building agent
  plugins", Google Cloud Blog, 2026-10-17 —
  https://cloud.google.com/blog/topics/developers-practitioners/four-eval-engineering-lessons
  (`improvement-loop.md`, `rubric-authoring.md`).
- Remigiusz Samborski, "Behind the scenes, two months later: How we ship Google
  Agent Skills like products", Google Cloud Blog, 2026-10-29 —
  https://cloud.google.com/blog/topics/developers-practitioners/behind-the-scenes-two-months-later-how-we-ship-google-agent-skills-like-products
  (`merge-gates.md`, `maturity.md`, `rubric-authoring.md`, `case-taxonomy.md`).
- Stephen Allen and Kaz Sato, "Step by Step guide: Build a Voice Agent That
  Never Goes Silent using ADK", Google Developers Blog, 2026-10-19 —
  https://developers.googleblog.com/step-by-step-guide-build-a-voice-agent-that-never-goes-silent-using-adk/
  (`live-agents.md`, `user-simulation.md`).
- Shubham Saboo and Eric Dong, "Build Cross-Language Multi-Agent Team with
  Google's Agent Development Kit and A2A", Google Developers Blog, 2026-06-22 —
  https://developers.googleblog.com/en/build-cross-language-multi-agent-team-with-google-agent-development-kit-and-a2a/
  (`workflow-graphs.md`, `case-taxonomy.md`).
- Anant Nawalgaria, "Architecting Governed, Self-Evolving AI Agents on Google
  Cloud", Google Developers Blog, 2026-10-22 —
  https://developers.googleblog.com/architecting-governed-self-evolving-ai-agents-on-gemini-agent-platform/
  (`app-and-plugins.md`, one paragraph on governance gates).
- Héctor González Álvarez, "Who judges the judge? Three helpful ways to audit
  your LLM evaluators", Google Cloud Blog, 2026-10-20 —
  https://cloud.google.com/blog/topics/consulting/three-ways-to-audit-your-llm-evaluators
  (`calibration.md`, `rubric-authoring.md`, `metric-catalog.md`,
  `improvement-loop.md`; the five biases and three audit checks, paraphrased).
- Google A2UI team with Atai Barkai (CopilotKit), "Build Generative UI Apps with
  A2UI & CopilotKit Agents", Google Developers Blog, 2026-10-29 —
  https://developers.googleblog.com/build-generative-ui-apps-with-a2ui-copilotkit-agents/
  (`context-engineering.md`, one paragraph on a dedicated generation sub-agent).
- Siddharth Deekshit and Surekha Balla, "Scale agents securely with IAM Helper
  Agent Skills and MCP Tools", Google Cloud Blog, 2026-10-28 —
  https://cloud.google.com/blog/products/identity-security/scale-agents-securely-with-iam-helper-agent-skills-and-mcp-tools
  (`app-and-plugins.md`, one paragraph on tiered confirmation).
- Christina Lin, "The DevFest Community Workshop Experience: Building Real
  Agents Together", Google Cloud Blog, 2026-09-19 —
  https://cloud.google.com/blog/topics/developers-practitioners/the-devfest-community-workshop-experience-building-real-agents-together
  (`app-and-plugins.md`, `improvement-loop.md`; one sentence each).
- Karl Weinmeister and Alan Blount, "Five rules for evaluating agent skills
  before they bloat your context window", Google Cloud Blog, 2026-11-03 —
  https://cloud.google.com/blog/topics/developers-practitioners/evaluate-agent-skills-before-they-bloat-your-context-window
  (`skills-and-progressive-disclosure.md`, `case-taxonomy.md`, `merge-gates.md`,
  `maturity.md`, `review-checklist.md`, `validation-rules.md`; trigger
  collisions, paired with/without runs, separate verdicts, clean sandboxes,
  habits over documentation; the `AGT083` check; one phrase quoted).
- Sergio Villani, "Cost per task: Using cheap classifiers to route across
  Gemini models and thinking levels", Google Developers Blog, 2026-11-03 —
  https://developers.googleblog.com/cost-per-task-using-cheap-classifiers-to-route-across-gemini-models-and-thinking-levels/
  (`model-policy.md`, `workflow-graphs.md`, `improvement-loop.md`,
  `review-checklist.md`, `validation-rules.md`; the output cap as a ceiling and
  the `AGT084` check, classifier routing, cost per successful task; one phrase
  quoted, no figures reproduced).
- Burak Gokturk, Rujun Han and George Lee, "Introducing Physical-Engineering's
  Last Exam for agents", Google Cloud Blog, 2026-11-03 —
  https://cloud.google.com/blog/products/ai-machine-learning/introducing-physical-engineerings-last-exam-for-agents
  (`merge-gates.md`, `case-taxonomy.md`; gate-then-score, per-constraint versus
  per-deliverable rates, a held-out set, expert-validated long-horizon cases;
  one phrase quoted, no results reproduced).
- Remigiusz Samborski, "Google Cloud Developer plugin now available in
  Antigravity Marketplace", Google Cloud Blog, 2026-11-03 —
  https://cloud.google.com/blog/topics/developers-practitioners/google-cloud-developer-plugin-now-available-in-antigravity-marketplace
  (`skills-and-progressive-disclosure.md`, one sentence on discovery and
  guardrail skills).
- George Weale, Bo Yang and Andrew Biernat, "Optimizing a 200,000-line Python
  codebase overnight with Gemini 4 Argon", Google Developers Blog, 2026-10-13 —
  https://developers.googleblog.com/optimizing-a-200000-line-python-codebase-overnight-with-gemini-4-argon/
  (`environment.md`, `reliability.md`, `skills-and-progressive-disclosure.md`,
  `review-checklist.md`; the 2.12 startup and session-copy changes and the
  warm-up request, a hidden overhead benchmark with identical requests and
  medians, human review of agent-made changes, ADK's own `.agents/skills`
  layout; one phrase quoted, no figures reproduced).
- Ivan Nardini and Anant Nawalgaria, "Building an agent skill optimizer with
  AlphaEvolve, Harbor and Gemini 4 Argon", Google Cloud Blog, 2026-11-06 —
  https://cloud.google.com/blog/topics/developers-practitioners/how-to-build-an-agent-skill-optimizer-with-alphaevolve-and-harbor
  (`skills-and-progressive-disclosure.md`, `improvement-loop.md`,
  `merge-gates.md`; paired candidate and baseline runs, a holdout outside the
  search, the answer leak, search operations; one phrase quoted, no figures
  reproduced).
- Sam Saccone and Madhuri Garikapati, "Agent Distraction", Google Developers
  Blog, 2026-11-06 — https://developers.googleblog.com/agent-distraction/
  (`context-engineering.md`, `skills-and-progressive-disclosure.md`,
  `review-checklist.md`, `validation-rules.md`, `diagnosis.md`; stale material
  in what an agent reads as a source of unprompted detours, closed-ticket task
  markers as the measurable proxy, presubmit checks and cleanup that verifies
  ticket and file history before deleting; the `AGT088` check; paraphrased, no
  phrase quoted, no figures reproduced).
- Nakul Javali, "How Agent Anomaly Detection scores on benchmarks we didn't
  write", Google Developers Blog, 2026-11-12 —
  https://developers.googleblog.com/how-agent-anomaly-detection-scores-on-benchmarks-we-didnt-write/
  (`case-taxonomy.md`, `behavioral-tests.md`, `reliability.md`,
  `app-and-plugins.md`; injected-instruction cases graded on the final state by
  a deterministic check, the never-read / resisted / carried-out outcomes, a
  benign baseline before adversarial runs, detection over two denominators,
  tiered controls; paraphrased, no phrase quoted, no figures reproduced).
- Kate Grinevskaja and Snigdha Jha, "New AI agent observability and governance
  across BigQuery and Looker", Google Cloud Blog, 2026-11-14 —
  https://cloud.google.com/blog/products/data-analytics/enterprise-ai-agent-observability-with-bigquery-and-looker
  (`evidence.md`, `app-and-plugins.md`, `improvement-loop.md`; tool-invocation
  trees and per-turn token splits as evidence, opt-in conversation logging and
  what is kept out of it, eval results beside production telemetry, clustered
  recurring failures; paraphrased, no phrase quoted, no figures reproduced).
- Achuth Narayan Rajagopal and Derek Luan, "Securing Your Agents: A Hands-On
  Guide to Agent Anomaly Detection", Google Developers Blog, 2026-11-16 —
  https://developers.googleblog.com/securing-your-agents-a-hands-on-guide-to-agent-anomaly-detection/
  (`app-and-plugins.md`, `evidence.md`, `maturity.md`, `behavioral-tests.md`;
  scoping data tools to an allow-list, the unrestricted table reader as a test
  shape, the telemetry variables set at deploy, one request so the agent is
  discovered, non-deterministic findings as leads, broad-then-narrow alerts, a
  metric-absence alert, one agent at a time; paraphrased, no phrase quoted, no
  figures reproduced).
- Drake Williams and Ivan Nardini, "Agents are sessions, not requests: size GKE
  node pools for AI agent sessions", Google Developers Blog, 2026-11-16 —
  https://developers.googleblog.com/agents-are-sessions-not-requests-size-gke-node-pools-for-ai-agent-sessions/
  (`state-and-memory.md`, `environment.md`; an open session waits between
  prompts, state that must survive a suspended process belongs in the session
  service, prompts per hour measured from gateway logs over a week, busiest hour
  first; no ADK content, credited for the measurement advice; paraphrased, no
  phrase quoted, no figures reproduced).
- Gopi Subburaja Alagar and Arvind Chaudhary, "Agent Anomaly Detection:
  Safeguarding agents across other clouds", Google Developers Blog, 2026-11-20 —
  https://developers.googleblog.com/agent-anomaly-detection-safeguarding-agents-across-other-clouds/
  (`evidence.md`, `app-and-plugins.md`, `behavioral-tests.md`, `maturity.md`;
  detection for ADK for Python agents on other clouds or on premises once their
  telemetry reaches the Google Cloud project, Workload Identity Federation, the
  telemetry variables, enabling a discovered agent, rate-limiting listing tools,
  checking refund arguments against pasted override text as a guard and a test
  shape; paraphrased, no phrase quoted, no figures reproduced).
- Deepti Sehrawat, "Check what your AI agents do before they do it, with
  Semantic governance policies", Google Developers Blog, 2026-11-20 —
  https://developers.googleblog.com/check-what-your-ai-agents-do-before-they-do-it-with-semantic-governance-policies/
  (`app-and-plugins.md`, `eval-ready-architecture.md`; dry-run a policy and read
  its verdicts before enforcing, a description on every tool, the facts a policy
  needs in the system instruction, specific limits in the tool descriptions'
  terms, unevaluated text-only and streamed responses, varying verdicts, a
  custom denial message; no ADK content; paraphrased, no phrase quoted, no
  figures reproduced).
- Ritika Nigam, Deepti Sehrawat and Pranav Bhagwat, "Did the user ask for this?
  Securing AI agents against intent hijacking with Semantic governance
  policies", Google Developers Blog, 2026-11-23 —
  https://developers.googleblog.com/did-the-user-ask-for-this-securing-ai-agents-against-intent-hijacking-with-semantic-governance-policies/
  (`app-and-plugins.md`, `review-checklist.md`, `behavioral-tests.md`; a policy
  engine behind the gateway checks each proposed tool call against the user's
  request by default, natural-language policies only where needed, dry run and
  logged verdicts before enforcement, a denied call replaced by a denial message;
  about the gateway layer, no ADK content; paraphrased, no phrase quoted,
  no figures reproduced).
- Chandu Thota and Brad Calder, "Built for trust and control: Powering the next
  wave of AI agents across Google Workspace and Google Cloud", Google Cloud Blog,
  2026-11-25 —
  https://cloud.google.com/blog/products/identity-security/deploying-agents-safely-in-your-enterprise
  (`app-and-plugins.md`, `review-checklist.md`; a gateway for LLM, MCP and A2A
  traffic, one registered identity per agent bounded by IAM and quotas instead of
  shared long-lived keys, Model Armor and audit logs as the screening and
  evidence layers; about the platform layer, no ADK content; paraphrased, no
  phrase quoted, no figures reproduced).
- Eva Sharma and Sunil Pedapudi, "Frontier and Center: Why your data agents need
  a 'wind tunnel'", Google Cloud Blog, 2026-11-21 —
  https://cloud.google.com/blog/products/data-analytics/a-data-simulator-to-test-agents
  (`trap-mocks.md`, `environment-simulation.md`, `improvement-loop.md`; synthetic
  data generated from a frozen description and a seed so tables and answer keys
  repeat, a computing query per expected answer, decoy queries for common
  mistakes, questions about invented metrics to check abstention, ranking agent
  configurations by the direction of change rather than the absolute score; no
  ADK content; paraphrased, no phrase quoted, no figures reproduced).
- Rupjit Chakraborty, "Designing Custom Evaluation Metrics in ADK for NL2SQL Data
  Agents", Google Cloud Blog, 2026-12-01 —
  https://cloud.google.com/blog/topics/developers-practitioners/designing-custom-evaluation-metrics-in-adk-for-nl2sql-data-agents
  (`custom-metrics.md`, `metric-catalog.md`, `trap-mocks.md`; trajectory with
  `ignore_args`, a deterministic custom metric comparing returned result sets
  with normalisation, optional extra columns and row order only for rankings,
  a rubric judge for the prose answer, multi-row fixtures; ADK behaviour
  re-checked on 2.9.2 and 2.15.1 (actual invocations need
  `get_all_tool_responses`); paraphrased, no phrase quoted, no code or figures
  reproduced).
- Kevin Islas, "Catch token misuse with Agent Anomaly Detection", Google
  Developers Blog, 2026-12-03 —
  https://developers.googleblog.com/catch-token-misuse-with-agent-anomaly-detection/
  (`behavioral-tests.md`, `app-and-plugins.md`, `evidence.md`,
  `metric-catalog.md`; sessions that drain tokens without an error, why a flat
  per-user or per-session cap also stops heavy legitimate work, the three runaway
  shapes (spikes, summaries of the agent's own summaries, loops), a cheap
  statistical pass before a model review of flagged sessions, findings with
  severity, probability, explanation and fixes, and a callback that polls for
  findings and stops a session; about the Agent Anomaly Detection detector, no
  ADK API; paraphrased, no phrase quoted, no figures reproduced).
- Akekawit Jitprasert, Yojan Patel, Shubh Mondal, Alex Hartoto, Allen Shih,
  Aadhiti Ghankota, Zach Newbery, Vikas Vikas, Joon Son, Misha Papkov, Kiryl
  Zhautouski and Blanca Tebar, "Longitudinal simulations for evaluating AI health
  agents", Google Developers Blog, 2026-12-07 —
  https://developers.googleblog.com/evaluating-personal-ai-agents-with-longitudinal-simulation/
  (`user-simulation.md`, `personas.md`, `memory-tests.md`, `calibration.md`; the
  production agent with only clock and storage swapped, user state the agent must
  infer, scheduled life events, retrying from just before a failure, a user whose
  state changes, product guides instead of one score, no hindsight for the judge,
  findings that cite a message and a tool call, claimed changes no tool made, a
  separate check of the simulated user, memory that keeps too little or too much;
  no ADK content, the ADK mapping is this plugin's; paraphrased, no phrase quoted,
  no figures reproduced).
- Bill Jia, Ting Liu and Daniel Jacobson, "Building a bug-fixing agent that proves
  its patches and gets better as it learns", Google Cloud Blog, 2026-12-08 (the
  blog's feed date; the page shows December 9) —
  https://cloud.google.com/blog/topics/systems/bugfixagent-uses-gemini-to-automate-patch-remediation-at-scale/
  (`improvement-loop.md`, `tiered-pipeline.md`, `triage.md`; a regression test that
  must fail with the fix reverted, a critic in a clean context, lessons drafted by
  a reflection step and approved by people, retrieved by defect class, rules kept
  next to the code they govern; paraphrased, no phrase quoted, no figures
  reproduced).
- Madhav Sood and Neeraj Agrawal, "Securing machine-to-machine access to Gemini
  Enterprise agents", Google Developers Blog, 2026-12-08 —
  https://developers.googleblog.com/securing-machine-to-machine-access-to-gemini-enterprise-agents/
  (`app-and-plugins.md`, `shadow-rollout.md`; two separate grants for a background
  caller, broad project roles that bypass the per-agent restriction, keyless
  identity, testing that an ungranted caller is refused; paraphrased, no phrase
  quoted, no code or figures reproduced).
- Yuhan Gao and Patrick Marlow, "Decision models in ADK", Google Cloud Blog,
  2026-12-10 —
  https://cloud.google.com/blog/topics/developers-practitioners/decision-models-in-adk/
  (`workflow-graphs.md`, `app-and-plugins.md`, `managing-evalsets.md`; routing and
  gating as typed classification, decision models against `LlmClassifier`, a
  labelled set per decision point, thresholds chosen from the cost of each error, a
  confirmation gate on a call's arguments that fails closed, three cases for a
  gated tool; the import paths and version labels are checked against ADK, not
  taken from the post; paraphrased, no phrase quoted, no figures reproduced).
- Joe Shirey and Amanda Fitch, with Jason Davenport and Wei Hsia, "Designing Better
  Loops: How to Build Reliable Guardrails for Multi-Agent Coding", Google Cloud
  Blog, 2026-12-12 (the blog's feed date is 2026-12-11) —
  https://cloud.google.com/blog/topics/developers-practitioners/designing-better-loops-how-to-build-reliable-guardrails-for-multi-agent-coding/
  (`trap-mocks.md`, `calibration.md`, `behavioral-tests.md`; sealing the evaluation
  environment, labels leaking through fixture ids, canaries in answer keys, mocks
  that succeed too cheaply, independent judges and the second judge's override
  rate, an agent's own report checked against the trace; about coding agents, no
  ADK content; paraphrased, no phrase quoted, no figures reproduced).
- Kartik Chaudhary, "Build production-grade voice and video agents with Gemini with
  this reference architecture", Google Cloud Blog, 2026-12-12 —
  https://cloud.google.com/blog/topics/consulting/a-reference-architecture-for-live-multimodal-agents/
  (`live-agents.md`; time-aligned recordings, scoring simulated calls on
  turn-taking, state-changing actions, pronunciation and video, what the user heard
  before a barge-in; no ADK content; paraphrased, no phrase quoted, no figures
  reproduced).
- Ivan Nardini and Drake Williams, "Declare AI agent workloads once and run them
  from your laptop to Kubernetes with AX", Google Developers Blog, 2026-12-10 —
  https://developers.googleblog.com/run-ai-agents-on-kubernetes-with-ax/
  (`trap-mocks.md`; the tests' result rather than the agent's reply deciding a
  task, a hash of the grader files, a diff from a tagged start, a probe task
  without an agent; about AX, no ADK content; paraphrased, no phrase quoted, no
  figures reproduced).
- Dima Melnyk and Naveksha Sood, "Tuning evaluation metrics to your agent's
  domain", Google Developers Blog, 2026-12-14 —
  https://developers.googleblog.com/tuning-evaluation-metrics-to-your-agents-domain/
  (`calibration.md`, `rubric-authoring.md`, `custom-metrics.md`, `metric-catalog.md`,
  `improvement-loop.md`; labels from a domain expert, a held-back labelled set while
  revising rubric wording, failures caught and passes kept counted apart,
  rerunning before editing, conditional rubrics and quoted evidence, the simplest
  grader per check, checks scoped to one sub-agent and combined in code, the
  adaptive judge as triage; its metrics run in the Agent Platform evaluation
  service through the `agentplatform` SDK, which the pages name as such and do not
  present as ADK; the vacuous pass on "not applicable" is checked in ADK's judge
  prompts, not taken from the post; paraphrased, no phrase quoted, no figures
  reproduced).
- Pier Paolo Ippolito and Elia Secchi, "Running LangGraph, Claude Agent SDK, and
  custom hooks with Agents CLI", Google Cloud Blog, 2026-12-15 (the blog's feed
  date; the page shows December 16) —
  https://cloud.google.com/blog/topics/developers-practitioners/run-langgraph-claude-agent-sdk-agents-with-agents-cli/
  (`workflows.md`; `agents-cli eval grade` gates only with `--fail-under`; about
  Agents CLI, not ADK; paraphrased, no phrase quoted).
- Dima Melnyk and Elia Secchi, "The Outer Loop, Insights First: An Ambient
  Quality Agent That Diagnoses Your Production Agent", Google Developers Blog,
  2026-10-08 —
  https://developers.googleblog.com/the-outer-loop-insights-first-an-ambient-quality-agent-that-diagnoses-your-production-agent/
  (`diagnosis.md`, `improvement-loop.md`, `adversarial-cases.md`,
  `memory-tests.md`, `evidence.md`, `review-checklist.md`; a failure cluster
  checked against full transcripts before it is acted on, findings that cite
  session ids and file lines instead of a confidence score, grading that failed
  or was skipped never counted as clean, random sampling beside anomaly filters,
  a value the user volunteers stored without the check, a constraint that never
  reaches a sub-agent wrapped as a tool, replayed turns drifting from the
  original run, an instruction that needs tools the agent was not given; the
  `adk run --replay` file format is checked in ADK, not taken from the post;
  paraphrased, no phrase quoted, no figures reproduced).
- Kate Grinevskaja and Phil Meyers, "How to run evals for Conversational
  Analytics agents", Google Cloud Blog, 2026-04-11 —
  https://cloud.google.com/blog/products/ai-machine-learning/run-evals-for-conversational-analytics-agents-using-prism
  (`custom-metrics.md`, one sentence: assertions on a generated query's
  structure and on the returned rows, a judge only for nuance; about Prism, no
  ADK content; paraphrased, no phrase quoted).
- Remigiusz Samborski, "Behind the scenes: How we build, test, and scale Google
  Agent Skills", Google Cloud Blog, 2026-08-03 —
  https://cloud.google.com/blog/topics/developers-practitioners/behind-the-scenes-how-we-build-test-and-scale-google-agent-skills
  (`maturity.md`, one sentence: a named owner acts when an eval run shows a
  skill regressing; the rest reached the plugin through the credited follow-up;
  paraphrased, no phrase quoted).
- Dima Melnyk, Jonah Tang and Bo Zheng, "Evaluating sandbox agents with Harbor
  on Gemini platform", Google Developers Blog, 2026-12-16 —
  https://developers.googleblog.com/evaluating-sandbox-agents-with-harbor-on-gemini-platform/
  (`golden-traces.md`, `quality-review.md`, `custom-metrics.md`,
  `skills-and-progressive-disclosure.md`, `reliability.md`; an end-state check in
  code plus a trajectory grader for any agent that writes, a grader checked on a
  do-nothing run and a reference run before the first paid run, an ablation read
  from the trajectory (never loaded, loaded and failed, passed without), only the
  skill under test removed, scores pinned to a revision of the case set; about
  general-purpose harness agents, no ADK content; paraphrased, no phrase quoted,
  no figures reproduced).
- Aniket Agrawal, "Which ADK runtime control to choose and when", Google Cloud
  Blog, 2026-12-17 —
  https://cloud.google.com/blog/topics/developers-practitioners/which-adk-runtime-control-to-choose-and-when/
  (`runtime-controls.md`, `failure-shapes.md`, `app-and-plugins.md`; limits in
  callbacks rather than the instruction, a loop breaker over `temp:` state with
  polling tools exempt, a spend cap counted after and enforced before each model
  call with a transaction guard, no retry-reflection in front of writes without
  idempotency keys or for rate limits; the eval case per control, the snippets
  and `ReflectAndRetryToolPlugin`'s defaults are this plugin's, checked in ADK
  2.17.1; paraphrased, no phrase quoted, no code or figures reproduced).
- Bobby Power, "From 24 hours to 6 seconds: Support agents with ADK and Cloud
  SQL", Google Cloud Blog, 2026-12-18 —
  https://cloud.google.com/blog/topics/developers-practitioners/from-24-hours-to-6-seconds-support-agents-with-adk-and-cloud-sql/
  (`runtime-controls.md`, `review-checklist.md`, `adversarial-cases.md`; tools
  that take the caller's identity from `ToolContext`, never from model-filled
  arguments, the `AGT102` check, an adversarial case naming another person's id;
  paraphrased, no phrase quoted, no figures reproduced).
- Anant Nawalgaria, Sri Gourisetti, Douglas Gebert, Ashish Chauhan, George
  Rooney, David Stone, Juan Bustos and Ivan Nardini, "Self evolving AI in
  practice: Six emerging enterprise patterns", Google Developers Blog,
  2026-12-18 —
  https://developers.googleblog.com/self-evolving-ai-in-practice-six-emerging-enterprise-patterns/
  (`maturity.md`, `reliability.md`, `user-simulation.md`, `merge-gates.md`;
  run-to-run noise of the unchanged agent measured before ranking candidates,
  three promotion gates (same cases, fresh cases, sealed cases under harm limits
  fixed in advance that veto any score), a log of rejected candidates, editable
  and locked parts, a simulated user from another model family; its list of ADK
  trajectory metrics is not repeated, since ADK has no trajectory precision or
  recall metric; paraphrased, no phrase quoted, no figures reproduced).
- Sravan Bodapati, Shashwat Singh Jamwal, Ganesh Kumar Gella, Tianshu Bao,
  Weiren Yu and Shadi Noghabi, "Thinking Less, Answering Faster: RL Fine-Tuning
  Gemma 4 for BigQuery Conversational Analytics with Tunix on TPUs", Google
  Developers Blog, 2026-12-18 —
  https://developers.googleblog.com/thinking-less-answering-faster-rl-fine-tuning-gemma-4-for-bigquery-conversational-analytics-with-tunix-on-tpus/
  (`reliability.md`, `merge-gates.md`; efficiency compared only among cases both
  versions pass, process counters beside accuracy (turns with no tool call,
  answers given without running the query, solved on the first call), recovery
  calls not counted as waste, a paired significance test before claiming a gain;
  a training post with no ADK content, only its evaluation practice is used;
  paraphrased, no phrase quoted, no figures reproduced).
- Ankul Jain and Hema Patil, "How our field engineers fixed production issues
  faster with real-time agent evaluation", Google Cloud Blog, 2026-12-19 (the
  blog's feed date is 2026-12-18) —
  https://cloud.google.com/blog/topics/consulting/fix-production-issues-faster-with-real-time-agent-evaluation/
  (`shadow-rollout.md`, `improvement-loop.md`; scoring live turns off the request
  path, each scored record keyed by invocation id and checked before scoring and
  before writing so a retry does not count twice, load tests that change one
  setting at a time, a turn's metrics in parallel; about the Gen AI evaluation
  service, no ADK content, and its loss-clustering and SDK evaluation calls are
  named as Gemini platform tools, not ADK; paraphrased, no phrase quoted, no
  figures reproduced).

## Not included

The methodology taught in the LinkedIn Learning course *Evaluating AI Agents
with Google ADK* (Jigyasa Grover) informed the evaluation practices described
here. That course's exercise files are licensed under the LinkedIn Learning
Exercise File License, which does not permit redistribution. No code, data,
evalset, checklist or prose from that repository is included in this plugin;
every reference page, template and fixture here is original work. The course is
credited as background reading only. (Snapshot consulted for the background
reading credit only: `17924c4`, unchanged at the 2026-10-17, 2026-10-24,
2026-10-29, 2026-11-02, 2026-11-04, 2026-11-05, 2026-11-08, 2026-11-10, 2026-11-14 and 2026-11-17 syncs;
not opened at the 2026-11-21, 2026-11-28, 2026-12-01, 2026-12-05, 2026-12-08, 2026-12-15 and 2026-12-20 syncs, where its head was still `17924c4`.)
