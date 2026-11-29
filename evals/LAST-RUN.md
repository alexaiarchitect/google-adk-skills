# Last plugin eval run

Claude Code 2.1.334; `claude plugin eval . --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation with-without --max-cost-usd 9 --threshold 0.8 --no-publish -j 2`; 532 s, USD 4.07, partial=False.

Aggregate: 8/10 cases at or above 0.8 with the plugin, overall score 0.80, mean with-minus-without delta +0.25.

| Case | with | without | delta | turns with/without | skill fired | failed graders (with) |
|---|---|---|---|---|---|---|
| `agent-review-drift` | 1.0 | 1.0 | +0.0 | 5/4 | yes | - |
| `analyze-results` | 0.0 | 1.0 | -1.0 | 5/7 | yes | criteria |
| `ci-setup` | 1.0 | 0.5 | +0.5 | 8/6 | yes | - |
| `create-edge-cases` | 1.0 | 1.0 | +0.0 | 10/4 | yes | - |
| `criteria-choice` | 1.0 | 0.0 | +1.0 | 6/4 | yes | - |
| `debug-loop` | 0.0 | 1.0 | -1.0 | 7/4 | yes | criteria |
| `evalset-validate` | 1.0 | 0.0 | +1.0 | 5/4 | yes | - |
| `pass-at-k` | 1.0 | 0.0 | +1.0 | 7/5 | yes | - |
| `routing-ambiguous` | 1.0 | 1.0 | +0.0 | 4/4 | yes | - |
| `simulation` | 1.0 | 0.0 | +1.0 | 16/9 | yes | - |

## Reading it

- Delta zero with both arms passing: `agent-review-drift`, `create-edge-cases` and `routing-ambiguous`. The base model satisfies the criteria grader there too; the plugin's contribution is the deterministic script run, which only a script-use grader measures.
- The plugin lifts the score on `ci-setup` (0.5 to 1.0), `criteria-choice` (0.0 to 1.0), `evalset-validate` (0.0 to 1.0), `pass-at-k` (0.0 to 1.0) and `simulation` (0.0 to 1.0).
- The plugin arm scores lower on `analyze-results` (1.0 without, 0.0 with) and `debug-loop` (1.0 without, 0.0 with); check whether that is one judge vote before changing a skill.
- `analyze-results` is below 0.8 with the plugin (0.0): failed graders criteria.
- `debug-loop` is below 0.8 with the plugin (0.0): failed graders criteria.

## Compared with the previous run

| Case | with before | with now | change | without before | without now | change |
|---|---|---|---|---|---|---|
| `agent-review-drift` | 1.0 | 1.0 | +0.0 | 1.0 | 1.0 | +0.0 |
| `analyze-results` | 1.0 | 0.0 | -1.0 | 1.0 | 1.0 | +0.0 |
| `ci-setup` | 1.0 | 1.0 | +0.0 | 0.5 | 0.5 | +0.0 |
| `create-edge-cases` | 1.0 | 1.0 | +0.0 | 1.0 | 1.0 | +0.0 |
| `criteria-choice` | 1.0 | 1.0 | +0.0 | 1.0 | 0.0 | -1.0 |
| `debug-loop` | 1.0 | 0.0 | -1.0 | 0.0 | 1.0 | +1.0 |
| `evalset-validate` | 1.0 | 1.0 | +0.0 | 0.0 | 0.0 | +0.0 |
| `pass-at-k` | 1.0 | 1.0 | +0.0 | 0.0 | 0.0 | +0.0 |
| `routing-ambiguous` | 1.0 | 1.0 | +0.0 | 1.0 | 1.0 | +0.0 |
| `simulation` | 1.0 | 1.0 | +0.0 | 0.0 | 0.0 | +0.0 |

`analyze-results` and `debug-loop` scored lower. A single run per arm moves with one judge vote, so treat a 0.5 step as a prompt to rerun, not a verdict. Both misses here were split judge votes (`analyze-results` FAIL FAIL PASS, `debug-loop` FAIL PASS FAIL) with the skill fired; rerun unchanged, `debug-loop` scored 1.0 (PASS PASS PASS), `analyze-results` split again (PASS FAIL FAIL, and the without arm failed too) and then scored 1.0 (PASS PASS PASS) on a second rerun. Round total with the USD 0.17 key probe: USD 5.32.

## Rerun of analyze-results, unchanged

`claude plugin eval . --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation with-without --max-cost-usd 1 --threshold 0.8 --no-publish -j 2 --case analyze-results`; 44 s, USD 0.40, partial=False.

| Case | run scores | failed graders per run |
|---|---|---|
| `analyze-results` | 0.0 | criteria |

## Rerun of debug-loop, unchanged

`claude plugin eval . --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation with-without --max-cost-usd 1 --threshold 0.8 --no-publish -j 2 --case debug-loop`; 33 s, USD 0.34, partial=False.

| Case | run scores | failed graders per run |
|---|---|---|
| `debug-loop` | 1.0 | - |

## Second rerun of analyze-results, unchanged

`claude plugin eval . --scaffold --allow-tools Bash Write Edit --trust-plugin --runs 1 --ablation with-without --max-cost-usd 1 --threshold 0.8 --no-publish -j 2 --case analyze-results`; 35 s, USD 0.34, partial=False.

| Case | run scores | failed graders per run |
|---|---|---|
| `analyze-results` | 1.0 | - |

Results JSON and HTML stay outside the repository (`evals/results/` is gitignored); rerun the command above to refresh this file.
