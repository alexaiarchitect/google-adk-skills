"""Backend, `.env`, model-policy and Python-runner detection.

ADK looks for an agent's `.env` starting at the agent directory and walking up
to the filesystem root, taking the first one it finds
(``cli/utils/envs.py::_walk_to_root_until_found``). A repository-root `.env` is
therefore loaded for every agent below it, which is how most real projects are
arranged. Two backends exist:

* **Vertex AI** — ``GOOGLE_GENAI_USE_VERTEXAI=TRUE`` plus
  ``GOOGLE_CLOUD_PROJECT`` and ``GOOGLE_CLOUD_LOCATION``, authenticated by
  Application Default Credentials.
* **Gemini API (AI Studio)** — ``GOOGLE_API_KEY`` (or ``GEMINI_API_KEY``).

The metrics served by the Vertex AI Gen AI Evaluation Service accept *either*:
``vertex_ai_eval_facade.py`` reads ``GOOGLE_API_KEY`` first and only falls back
to project + location, so an API key alone can run ``safety_v1`` and the
``multi_turn_*`` metrics. They still bill differently, which is why the `vertex`
cost tier stays.

Scripts that need `google.adk` itself never assume it is importable in the
interpreter running this plugin. `resolve_runner` finds one that has it.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from . import ADK_TARGET, DEFAULT_MODEL, DEPRECATED_MODELS

#: Pin used when the runner has to install ADK on the fly.
ADK_REQUIREMENT = f"google-adk[eval]=={ADK_TARGET}.*"

_ENV_LINE = re.compile(r"""^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$""")

#: Model ids that are alias-style and therefore never go stale.
ALIAS_MODELS = ("gemini-flash-latest", "gemini-pro-latest", "gemini-flash-lite-latest")


def read_dotenv(path: Path | str) -> dict[str, str]:
    """Parse a `.env` file. Deliberately small: no interpolation, no plugins."""
    values: dict[str, str] = {}
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return values
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _ENV_LINE.match(line)
        if not match:
            continue
        key, value = match.group(1), match.group(2).strip()
        if value and value[0] in "\"'" and value[-1:] == value[0]:
            value = value[1:-1]
        else:
            value = value.split(" #", 1)[0].strip()
        values[key] = value
    return values


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


@dataclass
class BackendInfo:
    """Which GenAI backend an agent is configured for, and what is missing."""

    backend: str = "unknown"  # vertex | api_key | unknown
    source: str | None = None  # the .env file the values came from
    project: str | None = None
    location: str | None = None
    has_api_key: bool = False
    use_vertex: bool = False
    model_name: str | None = None
    missing: list[str] = field(default_factory=list)
    #: `.env` files that are actually loadable, nearest first.
    env_files: list[str] = field(default_factory=list)
    #: `.env.example` and friends: documentation, never configuration.
    example_files: list[str] = field(default_factory=list)
    values: dict[str, str] = field(default_factory=dict)

    @property
    def vertex_ready(self) -> bool:
        """Can the Vertex-served metrics (`safety_v1`, `multi_turn_*`, …) run?

        `vertex_ai_eval_facade.py` takes `GOOGLE_API_KEY` if it is set and only
        then falls back to `GOOGLE_CLOUD_PROJECT` + `GOOGLE_CLOUD_LOCATION`
        with ADC, so either credential is enough.
        """
        return bool((self.project and self.location) or self.has_api_key)

    @property
    def judge_ready(self) -> bool:
        """Can judge-model metrics run at all?"""
        return self.vertex_ready or self.has_api_key

    @property
    def vertex_credential(self) -> str | None:
        """Which credential the Vertex facade would pick, in its own order."""
        if self.has_api_key:
            return "GOOGLE_API_KEY"
        if self.project and self.location:
            return "GOOGLE_CLOUD_PROJECT + GOOGLE_CLOUD_LOCATION (ADC)"
        return None

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("values", None)
        data["vertex_ready"] = self.vertex_ready
        data["judge_ready"] = self.judge_ready
        data["vertex_credential"] = self.vertex_credential
        return data


def detect_backend(agent_dir: Path | str | None, *, include_os_environ: bool = True) -> BackendInfo:
    """Read backend configuration for an agent from its `.env`, then the process
    environment. Values in `.env` win, because that is what ADK loads."""
    info = BackendInfo()
    merged: dict[str, str] = {}

    if include_os_environ:
        for key in (
            "GOOGLE_GENAI_USE_VERTEXAI",
            "GOOGLE_CLOUD_PROJECT",
            "GOOGLE_CLOUD_LOCATION",
            "GOOGLE_API_KEY",
            "GEMINI_API_KEY",
            "MODEL_NAME",
            "GOOGLE_APPLICATION_CREDENTIALS",
            "GOOGLE_GENAI_USE_ENTERPRISE",
        ):
            if os.environ.get(key):
                merged[key] = os.environ[key]

    if agent_dir:
        # Mirror `cli/utils/envs.py`: start at the agent directory, walk to the
        # filesystem root, first `.env` wins. Anything farther up is shadowed.
        directory = Path(agent_dir).resolve()
        for folder in (directory, *directory.parents):
            example = folder / ".env.example"
            if example.is_file():
                info.example_files.append(str(example))
            candidate = folder / ".env"
            if candidate.is_file() and info.source is None:
                info.env_files.append(str(candidate))
                info.source = str(candidate)
                values = read_dotenv(candidate)
                if values:
                    merged.update(values)

    info.values = merged
    info.use_vertex = _truthy(merged.get("GOOGLE_GENAI_USE_VERTEXAI")) or _truthy(
        merged.get("GOOGLE_GENAI_USE_ENTERPRISE")
    )
    info.project = merged.get("GOOGLE_CLOUD_PROJECT") or None
    info.location = merged.get("GOOGLE_CLOUD_LOCATION") or None
    info.has_api_key = bool(merged.get("GOOGLE_API_KEY") or merged.get("GEMINI_API_KEY"))
    info.model_name = merged.get("MODEL_NAME") or None

    if info.use_vertex:
        info.backend = "vertex"
        if not info.project:
            info.missing.append("GOOGLE_CLOUD_PROJECT")
        if not info.location:
            info.missing.append("GOOGLE_CLOUD_LOCATION")
    elif info.has_api_key:
        info.backend = "api_key"
    else:
        info.backend = "unknown"
        info.missing.append(
            "either GOOGLE_API_KEY, or GOOGLE_CLOUD_PROJECT + GOOGLE_CLOUD_LOCATION "
            "with GOOGLE_GENAI_USE_VERTEXAI=TRUE and ADC"
        )
    return info


def dotenv_flag(agent_dir: Path | str | None, name: str) -> bool | None:
    """Is `name` truthy in the `.env` ADK would load for this agent?

    Same lookup as :func:`detect_backend` (the first `.env` from the agent
    directory up); the process environment is deliberately not consulted, since
    what is exported in the reviewer's shell says nothing about the run. None
    when there is no `.env` at all.
    """
    if not agent_dir:
        return None
    directory = Path(agent_dir).resolve()
    for folder in (directory, *directory.parents):
        candidate = folder / ".env"
        if candidate.is_file():
            return _truthy(read_dotenv(candidate).get(name))
    return None


def dotenv_value(agent_dir: Path | str | None, name: str) -> str | None:
    """The raw value of `name` in the `.env` ADK would load for this agent
    (the first one from the agent directory up), or None."""
    if not agent_dir:
        return None
    directory = Path(agent_dir).resolve()
    for folder in (directory, *directory.parents):
        candidate = folder / ".env"
        if candidate.is_file():
            return read_dotenv(candidate).get(name)
    return None


#: Optional environment variables worth knowing about, with what each does.
#: None of them is needed to run evals; check_env.py reports the ones set.
OPTIONAL_KNOBS: dict[str, str] = {
    "ADK_SUPPRESS_EXPERIMENTAL_FEATURE_WARNINGS": (
        "silences ADK's [EXPERIMENTAL] warnings (the YAML loader's through 2.13.0, dropped "
        "in 2.14.0; the feature registry's from 2.13; 48 `@experimental` APIs still warn on "
        "2.14.0). It does not silence the `LlmAgentConfig is deprecated` DeprecationWarning"
    ),
    "ADK_SUPPRESS_A2A_EXPERIMENTAL_FEATURE_WARNINGS": (
        "silenced the A2A [EXPERIMENTAL] warnings through 2.13.0; still read but a no-op "
        "from 2.14.0, where A2A is no longer experimental"
    ),
    "ADK_ENABLE_SKILL_LIFECYCLE": "turns on skill lifecycles (unload_skill), experimental",
    "ADK_TELEMETRY_SCHEMA_VERSION_OPT_IN": "otel_semconv_1_36 brings back the v1 span schema from 2.13 (call_llm, llm_request)",
    "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT": "SPAN_ONLY puts prompts and responses on the v2 spans (2.13 and later)",
}


#: Knobs ADK still reads but that change nothing on the target release: shown
#: when set, never suggested.
NOOP_KNOBS = frozenset({"ADK_SUPPRESS_A2A_EXPERIMENTAL_FEATURE_WARNINGS"})


#: One sentence every script uses when it has to say what is missing, so the
#: instruction the user reads is the same wherever they meet it.
BACKEND_REQUIREMENT = (
    "needs either GOOGLE_API_KEY, or GOOGLE_CLOUD_PROJECT + GOOGLE_CLOUD_LOCATION with ADC"
)


#: Live API model ids: `gemini-3.8-live`, `gemini-3.8-live-extended-thinking`,
#: `gemini-3.1-flash-live-preview`, `gemini-live-2.5-flash-native-audio`,
#: `gemini-2.5-flash-native-audio-preview-12-2025` (adk-docs docs/live/models.md).
_LIVE_MODEL = re.compile(r"(?:^|[-/])live(?:-|$)|native-audio", re.IGNORECASE)


def is_live_model_id(model: str | None) -> bool:
    """Does a model id name a Live API model?"""
    return bool(model) and bool(_LIVE_MODEL.search(str(model)))


def classify_model_id(model: str | None) -> str:
    """Grade a model id against this plugin's model policy.

    ``alias`` future-proof (``gemini-flash-latest``), ``deprecated`` retired or
    retiring, ``preview`` a preview id that will disappear, ``pinned`` a dated
    or versioned id that will age, ``env`` resolved at runtime, ``unknown``.
    """
    if model is None or model == "":
        return "unknown"
    if model in ALIAS_MODELS or model.endswith("-latest"):
        return "alias"
    if model in DEPRECATED_MODELS:
        return "deprecated"
    if "preview" in model or "-exp" in model:
        return "preview"
    if model.startswith(("gemini-", "claude-", "publishers/")):
        return "pinned"
    return "unknown"


@dataclass
class RunnerSpec:
    """How to invoke a Python that can import `google.adk`."""

    kind: str  # explicit | venv | system | uv | missing
    argv: list[str] = field(default_factory=list)
    source: str | None = None
    adk_version: str | None = None
    note: str | None = None
    #: True when we actually imported google.adk with this interpreter. A
    #: candidate found by path alone may not have ADK installed at all.
    verified: bool = False
    #: The `tabulate` the runner imports (`importlib.metadata`, so a
    #: PYTHONPATH shadow counts); None when it is not installed or the runner
    #: was not probed (ENV016).
    tabulate_version: str | None = None
    #: Whether the runner's `evaluation/agent_evaluator.py` carries the
    #: `0cbbe7ca4` detail-table fix (2.16.0); None when unknown (ENV016).
    detail_table_fixed: bool | None = None

    @property
    def available(self) -> bool:
        return self.kind != "missing"

    def python_argv(self) -> list[str]:
        return list(self.argv)

    def adk_argv(self) -> list[str]:
        """Argv prefix that runs the `adk` CLI through this runner."""
        return [*self.argv, "-m", "google.adk.cli"]

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["available"] = self.available
        return data


#: One interpreter start answers three questions: the ADK version (first
#: line, what every caller of `_has_adk` reads), the installed `tabulate` and
#: whether `AgentEvaluator._print_details` has the 2.16.0 `0cbbe7ca4` fix (ENV016).
#: The two extra lines are best effort: a missing tabulate or an unreadable
#: source file prints an empty value, never an error.
_RUNNER_PROBE = "\n".join(
    [
        "import google.adk as a, os",
        "print(a.version.__version__)",
        "try:",
        "    import importlib.metadata as m; print('tabulate=' + m.version('tabulate'))",
        "except Exception:",
        "    print('tabulate=')",
        "try:",
        "    p = os.path.join(os.path.dirname(a.__file__), 'evaluation', 'agent_evaluator.py')",
        (
            "    print('detail_fix=' + ('1' if 'threshold if threshold is not None else \"\"' "
            "in open(p, encoding='utf-8').read() else '0'))"
        ),
        "except Exception:",
        "    print('detail_fix=')",
    ]
)


@dataclass
class RunnerProbe:
    """What `_probe_runner` learned from one interpreter."""

    adk_version: str | None = None
    tabulate_version: str | None = None
    detail_table_fixed: bool | None = None


def parse_runner_probe(stdout: str) -> RunnerProbe:
    """Read `_RUNNER_PROBE`'s answer.

    `tabulate=` / `detail_fix=` lines are picked out by their keys; the ADK
    version is the last other non-empty line (so a stray print during the
    import does not become the version). A one-line answer (an old stand-in,
    an odd interpreter) leaves both extra facts None.
    """
    result = RunnerProbe()
    plain: list[str] = []
    for raw in (stdout or "").splitlines():
        line = raw.strip()
        if line.startswith("tabulate="):
            result.tabulate_version = line.partition("=")[2].strip() or None
        elif line.startswith("detail_fix="):
            value = line.partition("=")[2].strip()
            result.detail_table_fixed = {"1": True, "0": False}.get(value)
        elif line:
            plain.append(line)
    result.adk_version = plain[-1] if plain else None
    return result


def _probe_runner(argv: list[str], *, timeout: float = 90.0) -> RunnerProbe | None:
    """Probe `argv` for ADK, tabulate and the detail-table fix; None when it
    cannot import google.adk."""
    try:
        proc = subprocess.run(
            [*argv, "-c", _RUNNER_PROBE],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    probe = parse_runner_probe(proc.stdout)
    return probe if probe.adk_version else None


def _has_adk(argv: list[str], *, timeout: float = 90.0) -> str | None:
    """Return the ADK version importable by `argv`, else None."""
    probe = _probe_runner(argv, timeout=timeout)
    return probe.adk_version if probe else None


def candidate_pythons(
    agent_dir: Path | str | None, project_root: Path | str | None = None
) -> list[tuple[str, list[str], str]]:
    """Interpreters worth probing, most specific first."""
    candidates: list[tuple[str, list[str], str]] = []

    explicit = os.environ.get("ADK_PYTHON")
    if explicit:
        candidates.append(("explicit", [explicit], "$ADK_PYTHON"))

    roots: list[Path] = []
    for base in (agent_dir, project_root):
        if not base:
            continue
        path = Path(base).resolve()
        roots.extend([path, *path.parents][:4])
    seen: set[Path] = set()
    for root in roots:
        if root in seen:
            continue
        seen.add(root)
        for venv in (".venv", "venv", ".env"):
            python = root / venv / "bin" / "python"
            if python.is_file():
                candidates.append(("venv", [str(python)], str(python)))
            win = root / venv / "Scripts" / "python.exe"
            if win.is_file():
                candidates.append(("venv", [str(win)], str(win)))

    adk_cli = shutil.which("adk")
    if adk_cli:
        candidates.append(("system", [os.environ.get("PYTHON", "python3")], f"PATH ({adk_cli})"))
    return candidates


def resolve_runner(
    agent_dir: Path | str | None = None,
    project_root: Path | str | None = None,
    *,
    probe: bool = True,
    allow_uv: bool = True,
) -> RunnerSpec:
    """Find a Python that can import ADK, or say how to get one.

    Order: ``$ADK_PYTHON`` → a virtualenv at or above the agent → the
    interpreter that owns an ``adk`` on PATH → ``uv run --with`` (which
    installs ADK into a throwaway environment) → missing.
    """
    for kind, argv, source in candidate_pythons(agent_dir, project_root):
        if not probe:
            return RunnerSpec(
                kind=kind,
                argv=argv,
                source=source,
                verified=False,
                note="not verified: run without --no-probe to confirm google.adk imports",
            )
        probe = _probe_runner(argv)
        if probe:
            return RunnerSpec(
                kind=kind,
                argv=argv,
                source=source,
                adk_version=probe.adk_version,
                verified=True,
                tabulate_version=probe.tabulate_version,
                detail_table_fixed=probe.detail_table_fixed,
            )

    uv = shutil.which("uv")
    if allow_uv and uv:
        argv = [uv, "run", "--with", ADK_REQUIREMENT, "python"]
        return RunnerSpec(
            kind="uv",
            argv=argv,
            source=f"{uv} run --with {ADK_REQUIREMENT}",
            verified=True,
            note="first run downloads ADK into a temporary environment",
        )

    return RunnerSpec(
        kind="missing",
        argv=[],
        source=None,
        note=(
            "No interpreter with google.adk. Install uv (`brew install uv`) for "
            f'`uv run --with "{ADK_REQUIREMENT}"`, or create a venv: '
            f'`python3 -m venv .venv && .venv/bin/pip install "{ADK_REQUIREMENT}"`, '
            "then re-run with ADK_PYTHON=.venv/bin/python."
        ),
    )


def adk_version(runner: RunnerSpec) -> str | None:
    if runner.adk_version:
        return runner.adk_version
    if not runner.available:
        return None
    return _has_adk(runner.argv)


def _version_tuple(version: str) -> tuple[int, ...]:
    """`"2.10.0rc1"` -> `(2, 10, 0)`. Non-numeric tails are dropped rather than
    guessed at, so a pre-release compares equal to its release."""
    parts: list[int] = []
    for chunk in version.strip().split("."):
        digits = ""
        for char in chunk:
            if char.isdigit():
                digits += char
            else:
                break
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def _release_key(version: str) -> tuple[int, ...]:
    """`_version_tuple` padded to three components for comparisons, so a two-part
    release equals its `.0`: `2.16` == `2.16.0`, `2.15` < `2.15.1`. A version
    with no leading number stays empty, older than any release."""
    parts = _version_tuple(version)
    return parts + (0,) * (3 - len(parts)) if parts else parts


def version_is_supported(version: str | None) -> bool:
    """This plugin targets ADK 2.x: 2.9 through 2.16 are all supported."""
    if not version:
        return False
    return version.split(".", 1)[0] == ADK_TARGET.split(".", 1)[0]


def version_at_least(version: str | None, minimum: str = ADK_TARGET) -> bool:
    """Is `version` at least `minimum`, comparing numerically per component?

    `"2.9.2"` is **older** than `"2.10.0"`, which a string comparison gets
    wrong, and that pair is exactly the one every 2.10-only behaviour turns on.
    `"2.16"` equals `"2.16.0"` (`pip` reads them as the same release). An
    unknown version is not assumed to be new enough.
    """
    if not version:
        return False
    return _release_key(version) >= _release_key(minimum)


def version_is_parsable(version: str | None) -> bool:
    """`2.15`, `2.15.0`: a plain release number. `main`, `2.16.0.dev1` or a
    git sha are not, and the version-aware checks take those as newer than
    any release this plugin has measured."""
    return bool(version) and bool(re.match(r"^\d+\.\d+(?:\.\d+)?$", str(version).strip()))


def runner_at_least(version: str | None, minimum: str, *, unprobed: bool) -> bool:
    """Does the runner have what `minimum` first shipped?

    None (nothing probed, no `--adk-version`) answers `unprobed`, which each
    rule sets from what ADK_TARGET has; an unparsable version (`main`, a dev
    build) counts as newer; a release number is compared numerically.
    """
    if version is None or not str(version).strip():
        return unprobed
    if not version_is_parsable(version):
        return True
    return version_at_least(str(version).strip(), minimum)


# -- ENV016: AgentEvaluator's detail table and tabulate < 0.10 ----------------------

#: tabulate 0.10.0 (2026-03-04) is the first release whose `maxcolwidths`
#: handles a column of `None` cells.
TABULATE_FIXED = "0.10"
#: `AgentEvaluator` has threshold-less efficiency metrics on every run from here.
DETAIL_TABLE_EVERY_RUN_SINCE = "2.10.0"
#: The first release with `0cbbe7ca4` (2.16.0, 2026-12-03); it or anything newer
#: (or an unparsable `main`) counts as fixed when the source marker is unknown.
DETAIL_TABLE_FIX_SINCE = "2.16.0"
ENV016_FIX = (
    "pip install 'tabulate>=0.10' (0.10.0 was released 2026-03-04) in the runner's environment{cmd}, "
    "or pass `print_detailed_results=False` to `AgentEvaluator.evaluate` / "
    "`evaluate_eval_set` until the runner is 2.16.0 (`0cbbe7ca4`)"
)
ENV016_SOURCE = (
    "adk-python `0cbbe7ca4` (2.16.0): evaluation/agent_evaluator.py "
    "(`_print_details`, `maxcolwidths=25`); tabulate 0.9.0"
)
_ENV016_EFFECT = (
    "`AgentEvaluator`'s detail table (`print_detailed_results=True`, the default) raises "
    "`TypeError: NoneType takes no arguments` after scoring {when}, so the pytest eval "
    "reports that TypeError instead of its result: the real `AssertionError` with the "
    "failed cases is lost and the `output_file` CSV is not written"
)
_ENV016_EVERY_RUN = (
    "on every run since 2.10.0 (`2d428ead3`), because the always-on "
    "efficiency metrics have no threshold and their cell is `None`"
)


def tabulate_is_old(version: str | None) -> bool:
    """A parsable tabulate version below 0.10 (`0.9`, `0.9.0`, `0.8.10`)."""
    if not version:
        return False
    parsed = _release_key(version)
    return bool(parsed) and parsed < _release_key(TABULATE_FIXED)


def detail_table_crash_finding(
    runner: RunnerSpec | None,
    *,
    has_pytest_evals: bool,
    running: bool = False,
    path: str | None = None,
) -> dict[str, Any] | None:
    """ENV016 as `GapReport.add` keyword arguments, or None.

    warn: a probed tabulate below 0.10, no `0cbbe7ca4` fix, ADK 2.10.0 or later,
    and a pytest eval suite (`running`: `run_pytest_eval.py` is about to run
    one). info: the same on 2.9.x (only a metric unscored in every invocation
    trips it) or with no pytest eval files yet. Nothing for tabulate 0.10+, no
    tabulate (AgentEvaluator then reports its own missing-dependency error), an
    unprobed or `uv` runner (a fresh `uv run --with` resolves tabulate 0.10),
    or a runner with the fix. `adk eval` stopped using tabulate for its detail
    output in 2.12.0 and drops all-`None` columns before that: never ENV016.
    """
    if runner is None or not runner.verified or runner.kind == "uv":
        return None
    version = runner.adk_version
    if not version or not tabulate_is_old(runner.tabulate_version):
        return None
    if runner.detail_table_fixed or runner_at_least(version, DETAIL_TABLE_FIX_SINCE, unprobed=True):
        return None
    every_run = runner_at_least(version, DETAIL_TABLE_EVERY_RUN_SINCE, unprobed=False)
    head = f"tabulate {runner.tabulate_version} in the runner's environment (ADK {version}): "
    if every_run:
        effect = (
            _ENV016_EFFECT.format(when="on a column of `None` cells") + "; " + _ENV016_EVERY_RUN
        )
    else:
        effect = (
            _ENV016_EFFECT.format(when="when a metric produces no score for any invocation")
            + "; from 2.10.0 (`2d428ead3`) every run hits it"
        )
    severity = "warn" if every_run and (running or has_pytest_evals) else "info"
    if severity == "info" and every_run:
        effect += (
            "; this project has no pytest eval suite yet, so it matters once one "
            "uses `AgentEvaluator`"
        )
    effect += ". `adk eval` is not affected"
    python = shlex.join(runner.argv) if runner.argv else ""
    cmd = f": `{python} -m pip install 'tabulate>=0.10'`" if python else ""
    return {
        "id": "ENV016",
        "severity": severity,
        "area": "environment",
        "message": head + effect,
        "path": path,
        "fix": ENV016_FIX.format(cmd=cmd),
        "source": ENV016_SOURCE,
    }


def default_judge_model(backend: BackendInfo | None = None) -> str:
    """The judge model generated configs should name explicitly."""
    if backend and backend.model_name:
        return backend.model_name
    return DEFAULT_MODEL


#: A `google-adk` requirement with its specifier: `google-adk[eval]>=2.14,<3`,
#: `google-adk==2.14.0`, `"google-adk[eval]==2.14.*"` in a `uv run --with`, or
#: Poetry's `google-adk = "^2.14"`. `google-adk-community` and other packages
#: whose name only starts with `google-adk` are not matched.
_ADK_REQUIREMENT = re.compile(
    r"""google[-_]adk(?![\w-])(?:\[[^\]]*\])?\s*(?:=\s*["'])?\s*"""
    r"""((?:===?|~=|>=|<=|!=|[<>^~])\s*[\d][\w.*]*(?:\s*,\s*(?:===?|~=|>=|<=|!=|[<>^~])\s*[\d][\w.*]*)*)""",
    re.IGNORECASE,
)
_SPEC_CLAUSE = re.compile(r"(===?|~=|>=|<=|!=|[<>^~])\s*([\d][\w.*]*)")


def pinned_adk_version(*texts: str) -> str | None:
    """The lowest ADK version a project's pins allow, or None when nothing pins it.

    Each text is the content of a `pyproject.toml`, a `requirements*.txt` or a
    CI workflow. Every `google-adk` requirement found contributes its lower
    bound (`>=`, `==`, `~=`, `^`, `>`, with a trailing `.*` dropped); upper
    bounds and exclusions are ignored. The lowest bound wins, because a check
    that depends on the version must hold for every release the pins accept.
    """
    bounds: list[str] = []
    for text in texts:
        for match in _ADK_REQUIREMENT.finditer(text or ""):
            for operator, version in _SPEC_CLAUSE.findall(match.group(1)):
                if operator in ("<", "<=", "!="):
                    continue
                version = version.rstrip("*").rstrip(".")
                if version and _version_tuple(version):
                    bounds.append(version)
    if not bounds:
        return None
    return min(bounds, key=_version_tuple)
