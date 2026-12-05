# Last plugin eval run

Claude Code 2.1.337; `claude plugin eval . --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation none --max-cost-usd 9 --threshold 0.8 --no-publish -j 2`; 262 s, USD 2.37, partial=False.

Aggregate: 10/10 cases at or above 0.8 with the plugin, overall score 1.00.

| Case | with | without | delta | turns with/without | skill fired | failed graders (with) |
|---|---|---|---|---|---|---|
| `agent-review-drift` | 1.0 | - | - | 5/- | yes | - |
| `analyze-results` | 1.0 | - | - | 5/- | yes | - |
| `ci-setup` | 1.0 | - | - | 8/- | yes | - |
| `create-edge-cases` | 1.0 | - | - | 8/- | yes | - |
| `criteria-choice` | 1.0 | - | - | 5/- | yes | - |
| `debug-loop` | 1.0 | - | - | 5/- | yes | - |
| `evalset-validate` | 1.0 | - | - | 5/- | yes | - |
| `pass-at-k` | 1.0 | - | - | 8/- | yes | - |
| `routing-ambiguous` | 1.0 | - | - | 4/- | yes | - |
| `simulation` | 1.0 | - | - | 25/- | yes | - |

## Reading it

- Every case is at or above 0.8 with the plugin and no delta is negative.

## Compared with the previous run

| Case | with before | with now | change | without before | without now | change |
|---|---|---|---|---|---|---|
| `agent-review-drift` | 1.0 | 1.0 | +0.0 | 1.0 | - | - |
| `analyze-results` | 0.0 | 1.0 | +1.0 | 1.0 | - | - |
| `ci-setup` | 1.0 | 1.0 | +0.0 | 0.5 | - | - |
| `create-edge-cases` | 1.0 | 1.0 | +0.0 | 1.0 | - | - |
| `criteria-choice` | 1.0 | 1.0 | +0.0 | 0.0 | - | - |
| `debug-loop` | 0.0 | 1.0 | +1.0 | 1.0 | - | - |
| `evalset-validate` | 1.0 | 1.0 | +0.0 | 0.0 | - | - |
| `pass-at-k` | 1.0 | 1.0 | +0.0 | 0.0 | - | - |
| `routing-ambiguous` | 1.0 | 1.0 | +0.0 | 1.0 | - | - |
| `simulation` | 1.0 | 1.0 | +0.0 | 0.0 | - | - |

With the plugin, `analyze-results` and `debug-loop` scored higher than last time. A single run per arm moves with one judge vote, so treat a 0.5 step as a prompt to rerun, not a verdict. The "before" column is the previous round's first run, where both cases were split judge votes that passed on unchanged reruns. This run used `--ablation none`, so there is no without-plugin arm and the without columns are empty. `evals/analyze-results/prompt.md` changed between the runs: it used to say "my last eval run" with ten result files in the fixture, and now names the failing `expense_claims` result file (`app_expense_claims_1730000000.evalset_result.json`); the graders are unchanged and the prompt does not name the cause they look for. No case needed a rerun. Round total with the USD 0.16 key probe: USD 2.53.

Results JSON and HTML stay outside the repository (`evals/results/` is gitignored); rerun the command above to refresh this file.
