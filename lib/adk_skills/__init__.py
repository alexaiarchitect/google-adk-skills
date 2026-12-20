"""Stdlib-only helpers shared by the `adk` plugin's skill scripts.

Nothing in this package imports `google.adk`. Agent code is read with `ast`,
never executed, so every validator runs in any Python 3.10+ interpreter even
when the target project's virtualenv is missing or broken. Scripts that truly
need ADK shell out through :mod:`adk_skills.adk_subprocess`.
"""

__version__ = "0.1.0"

# The ADK release this plugin's rules were checked against.
ADK_TARGET = "2.17"

# The oldest release still expected to work. Everything the plugin does runs on
# 2.9 as well; where behaviour differs (the efficiency metrics, the
# `AgentEvaluator` zero-case error, skill lifecycles from 2.10, an optional
# rubric `text_property` and `adk run --state_file` from 2.12, the `adk eval` exit
# code and drive-qualified ids from 2.13, Enum members as tool arguments,
# `multi_run_config` and `adk eval --num_runs` / `--parallelism` from 2.14,
# pass@k / pass^k criteria, `tool_parameter_match`, `LlmAgent.max_parallel_workers`,
# the trajectory and judge fixes and `McpInstructionProvider(arguments=)` from
# 2.15, Claude sampling settings on anthropic 1.x / 2.x from 2.15.1, a frozen
# `Workflow.retry_config` (`f04b5fe42`, AGT091), judge labels that
# `final_response_match_v2` reads in any case or as several words (`f9c5331fb`,
# CFG080) and the `AgentEvaluator` detail table without the tabulate crash
# (`0cbbe7ca4`, ENV016) from 2.16.0) the findings say which release they mean.
# A gate for something 2.17.0 or earlier ships answers "newer" for an unprobed
# runner, since the `==2.17.*` pin installs 2.17.1 (released 2026-12-17, tag
# `a30fa28f4`: 2.17.0 plus the unnumbered-Gemini-alias fix `8921b94f3` and the
# LiteLLM proxy session id `012496b02`). 2.17.0 (tag `afe0a2529`) ships the
# fixes for the bugs live through 2.16.1: the plugin order (`372c89a1a`,
# AGT092), an unvalidated `Workflow(graph=)` (`2fbd38dfb`, AGT093), the
# three-argument results manager (`0d3e18583`, AGT094), `auth_config` on
# `node()` / `build_node()` (`137176d22`, AGT095), the classifier arguments of
# `2b46f6625` / `72988bf4b` (AGT097) and `session_input.events` (`9101195ae`,
# EVS126). The `-latest` aliases count as current Gemini models from 2.17.1
# (AGT099, SIM035). Main after the fork reports 2.17.1 in version.py too, so a
# main-only gate compares against "2.17.2" (AGT100, AGT101, CFG081), and a git
# build of main is treated like the release.
ADK_MIN_SUPPORTED = "2.9"

# Model policy (see skills/agent-review/references/model-policy.md).
DEFAULT_MODEL = "gemini-flash-latest"
DEPRECATED_MODELS = ("gemini-2.0-flash", "gemini-2.5-flash")
