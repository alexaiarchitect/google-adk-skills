# The workflows

## PR tier

```yaml
name: ADK evals (PR)

on:
  pull_request:
  push:
    branches: [main]
  workflow_dispatch:

concurrency:
  group: adk-evals-pr-${{ github.ref }}
  cancel-in-progress: true

permissions:
  contents: read
  id-token: write          # required for Workload Identity

jobs:
  deterministic:
    runs-on: ubuntu-latest
    timeout-minutes: 20
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: pip
      - run: pip install "google-adk[eval]==2.16.*"
      - uses: google-github-actions/auth@v2
        with:
          workload_identity_provider: ${{ vars.WIF_PROVIDER }}
          service_account: ${{ vars.WIF_SERVICE_ACCOUNT }}
      - env:
          MODEL_NAME: ${{ vars.MODEL_NAME || 'gemini-flash-latest' }}
          GOOGLE_GENAI_USE_VERTEXAI: "TRUE"
          GOOGLE_CLOUD_PROJECT: ${{ vars.GOOGLE_CLOUD_PROJECT }}
          GOOGLE_CLOUD_LOCATION: ${{ vars.GOOGLE_CLOUD_LOCATION }}
        run: |
          python3 .github/adk-skills/skills/eval-run/scripts/run_evals.py app \
            --config tests/eval/eval_config.json \
            --not-evaluated fail
      - if: always()
        uses: actions/upload-artifact@v4
        with:
          name: eval-history-pr
          path: app/.adk/eval_history/
          if-no-files-found: ignore
```

The parts that matter, and why:

| Line | Why |
|---|---|
| `run_evals.py`, not `adk eval` | `adk eval` exits 0 whatever happened through 2.12.0; from 2.13.0 it exits 1 on a failure but cannot gate on a pass rate, regressions or budgets |
| `--not-evaluated fail` | a never-scored case means the gate broke |
| `id-token: write` | without it, Workload Identity auth fails before any eval runs |
| `upload-artifact` with `if: always()` | a red pipeline with no artifact teaches nobody anything |
| `concurrency` with `cancel-in-progress` | superseded runs stop costing time |
| a pinned ADK version | otherwise behaviour changes without a commit |

## Nightly tier

Same shape, plus:

```yaml
on:
  schedule:
    - cron: "0 3 * * *"
  workflow_dispatch:
    inputs:
      runs:
        description: "Runs per eval set (5 for a check, 20+ before a release)"
        default: "5"

# ...
      - run: |
          python3 .../run_evals.py app \
            --config tests/eval/eval_config.nightly.json \
            --runs "${{ github.event.inputs.runs || '5' }}" \
            --not-evaluated fail

      - name: Alert on a drop against the baseline
        if: always() && hashFiles('eval_baseline/**/*.evalset_result.json') != ''
        run: |
          python3 .../compare_runs.py eval_baseline app/.adk/eval_history --latest \
            --max-mean-drop 0.05 >> "$GITHUB_STEP_SUMMARY"

      - if: always()
        run: |
          python3 .../pass_at_k.py --dir app/.adk/eval_history >> "$GITHUB_STEP_SUMMARY" || true

      - if: failure()
        run: |
          python3 .../summarize_results.py app --latest >> "$GITHUB_STEP_SUMMARY" || true
```

The reliability table and the failure explanation go into the **job summary**,
where they are visible without downloading anything. `|| true` on those steps
keeps a reporting failure from masking the eval result.

**The drift step is the alert.** It compares tonight's newest run with result
files committed under `eval_baseline/` (`gen_workflows.py --baseline-dir`), and
exits 1 when any scored metric's mean over the shared cases falls by more than
0.05 on that metric's own scale; GitHub's failed-run notification (or a Cloud
Scheduler / cron job on the same exit code) does the rest. It is skipped until a
baseline is committed; refresh the baseline deliberately when a change is
accepted, never to silence the alert. Alert on the drop, not on a low absolute,
and read the per-case table in the summary before trusting the mean.

**Expensive suites on purpose.** The nightly tier also has `workflow_dispatch`,
so a judged suite can be run for a pull request by hand. A PR comment trigger
(`issue_comment` matching `/run-evals`) or a label, or `paths:` limited to the
agent's instruction, tools and eval files, are the other ways to spend only when
the change can move a judged score. Whatever triggers it, the PR links that
run's report, from its latest commit (`merge-gates.md`).

## Authentication

**Workload Identity Federation** is the right default: no key material, and the
token is scoped to the run.

| Kind | Name | Value |
|---|---|---|
| variable | `WIF_PROVIDER` | `projects/N/locations/global/workloadIdentityPools/POOL/providers/PROVIDER` |
| variable | `WIF_SERVICE_ACCOUNT` | the service account email |
| variable | `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION` | your project and region |

The service account needs **Vertex AI User**. The job needs `id-token: write`.

**An API key** is simpler: put it in the `GOOGLE_API_KEY` secret. It serves
judge metrics *and* the Vertex-backed ones — `safety_v1`,
`response_evaluation_score`, `multi_turn_*` — because the evaluation facade reads
the key before any project. What it gives up is Workload Identity itself: a
long-lived secret in the repository rather than a short-lived minted token, plus
the Vertex-hosted session, memory and artifact services.

Never inline a key. A credential in a workflow file is in the repository history
permanently; the linter treats it as an error.

## Where the scripts live in CI

The workflows call this plugin's scripts by path, defaulting to
`.github/adk-skills/skills`. Either vendor the plugin there (a submodule or a
copied directory), or pass `--scripts-path` pointing at wherever it lives.

If you would rather not vendor anything, use the project's own pytest suite
instead — `pytest tests/eval` gates correctly on its own, because
`AgentEvaluator` raises.

## Projects whose production code is not ADK Python

A service written in Go, Java, TypeScript or Kotlin still gets its eval gate from
Python: ADK's evaluation tooling lives in the Python reference implementation and
scores trajectories against golden datasets end to end, whatever language serves
production. A team on Google's Agents CLI may run `agents-cli eval run` (or
`eval grade` over traces) in the same job instead; its extension system is
experimental, so pin the CLI version and commit the extension lockfile
(`agents-cli-extensions.yaml`) and the vendored `extensions/` directory, or CI
and a laptop run different code. A LangChain project on the first-party
extension keeps `eval grade|compare|analyze` but not `eval dataset|optimize`,
which need an ADK agent object. `agents-cli eval grade` gates only when given
`--fail-under <metric>=<value>`; without it the step prints that the result is not
gated and passes whatever the scores (Ippolito and Secchi, below). Either way the
gate rules here hold: a real exit code, never-scored counted as a failure, history
uploaded.

## Conformance

An optional third workflow replays recorded transcripts to catch drift. Worth
having on an agent that is stable, noisy on one under active development, since
every intentional change needs the recordings regenerated.

---

Sources: this plugin's workflow templates;
`google-github-actions/auth` documentation; `adk-python: cli/cli_tools_click.py`
(bare `adk eval` exit code measured on 2.12.0 and 2.13.0). Other languages and
agents-cli: Karl Weinmeister, "One Agent Development Kit, five languages",
https://cloud.google.com/blog/topics/developers-practitioners/one-agent-development-kit-five-languages;
The drift alert: Ippolito and Secchi, "Hill-Climbing Agent Quality with Agents
CLI Evaluation", Google Developers Blog, 2026-10-28,
https://developers.googleblog.com/hill-climbing-agent-quality-with-agents-cli-evaluation/;
manual triggers for expensive checks: Samborski, "Behind the scenes, two months
later: How we ship Google Agent Skills like products", Google Cloud Blog,
2026-10-29,
https://cloud.google.com/blog/topics/developers-practitioners/behind-the-scenes-two-months-later-how-we-ship-google-agent-skills-like-products.
Ippolito and Secchi, "Powering the Agent Development Lifecycle with any
framework, from ADK to LangChain and beyond",
https://developers.googleblog.com/powering-the-agent-development-lifecycle-with-any-framework-from-adk-to-langchain-and-beyond/.
`--fail-under`: Pier Paolo Ippolito and Elia Secchi, "Running LangGraph, Claude Agent
SDK, and custom hooks with Agents CLI", Google Cloud Blog, 2026-12-15 (the blog's
feed date; the page shows December 16),
https://cloud.google.com/blog/topics/developers-practitioners/run-langgraph-claude-agent-sdk-agents-with-agents-cli/
(about Agents CLI, not ADK; paraphrased, no phrase quoted).
