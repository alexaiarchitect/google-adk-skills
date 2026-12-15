# Last plugin eval run

Claude Code 2.1.348; `claude plugin eval . --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation none --max-cost-usd 9 --threshold 0.8 --no-publish -j 2`; 249 s, USD 2.34, partial=False.

Aggregate: 10/10 cases at or above 0.8 with the plugin, overall score 1.00.

| Case | with | without | delta | turns with/without | skill fired | failed graders (with) |
|---|---|---|---|---|---|---|
| `agent-review-drift` | 1.0 | - | - | 5/- | yes | - |
| `analyze-results` | 1.0 | - | - | 7/- | yes | - |
| `ci-setup` | 1.0 | - | - | 7/- | yes | - |
| `create-edge-cases` | 1.0 | - | - | 10/- | yes | - |
| `criteria-choice` | 1.0 | - | - | 6/- | yes | - |
| `debug-loop` | 1.0 | - | - | 8/- | yes | - |
| `evalset-validate` | 1.0 | - | - | 5/- | yes | - |
| `pass-at-k` | 1.0 | - | - | 6/- | yes | - |
| `routing-ambiguous` | 1.0 | - | - | 4/- | yes | - |
| `simulation` | 1.0 | - | - | 17/- | yes | - |

## Reading it

- Every case is at or above 0.8 with the plugin and no delta is negative.

## Compared with the previous run

| Case | with before | with now | change | without before | without now | change |
|---|---|---|---|---|---|---|
| `agent-review-drift` | 1.0 | 1.0 | +0.0 | - | - | - |
| `analyze-results` | 1.0 | 1.0 | +0.0 | - | - | - |
| `ci-setup` | 1.0 | 1.0 | +0.0 | - | - | - |
| `create-edge-cases` | 1.0 | 1.0 | +0.0 | - | - | - |
| `criteria-choice` | 1.0 | 1.0 | +0.0 | - | - | - |
| `debug-loop` | 1.0 | 1.0 | +0.0 | - | - | - |
| `evalset-validate` | 1.0 | 1.0 | +0.0 | - | - | - |
| `pass-at-k` | 1.0 | 1.0 | +0.0 | - | - | - |
| `routing-ambiguous` | 1.0 | 1.0 | +0.0 | - | - | - |
| `simulation` | 1.0 | 1.0 | +0.0 | - | - | - |

No case's plugin-arm score changed. A single run per arm moves with one judge vote, so treat a 0.5 step as a prompt to rerun, not a verdict.

Results JSON and HTML stay outside the repository (`evals/results/` is gitignored); rerun the command above to refresh this file.
