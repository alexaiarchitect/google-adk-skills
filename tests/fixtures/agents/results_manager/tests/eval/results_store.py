"""Where this project keeps eval results (fixture: three-argument managers).

`MemoryResults` and `CountingResults` were written for ADK 2.14. From 2.15.0 a
multi-run eval passes `multi_run_case_summaries=` as well, so both raise
TypeError after the last run (AGT094 error on 2.15.0-2.16.0; info on `main`,
which has 0d3e18583; nothing before 2.15.0). `SummaryResults` and
`ForwardingResults` take the keyword and are never flagged.
"""

from google.adk.evaluation.eval_set_results_manager import EvalSetResultsManager
from google.adk.evaluation.local_eval_set_results_manager import LocalEvalSetResultsManager


class MemoryResults(EvalSetResultsManager):
    """Keeps results in a dict."""

    def __init__(self):
        self.saved = {}

    def save_eval_set_result(self, app_name, eval_set_id, eval_case_results):
        self.saved.setdefault((app_name, eval_set_id), []).append(eval_case_results)

    def get_eval_set_result(self, app_name, eval_set_result_id):
        raise NotImplementedError

    def list_eval_set_results(self, app_name):
        return [eval_set_id for name, eval_set_id in self.saved if name == app_name]


class CountingResults(LocalEvalSetResultsManager):
    """Writes the usual files and counts them."""

    count = 0

    def save_eval_set_result(self, app_name, eval_set_id, eval_case_results):
        super().save_eval_set_result(app_name, eval_set_id, eval_case_results)
        self.count += 1


class SummaryResults(MemoryResults):
    """Takes the keyword and keeps it."""

    def save_eval_set_result(
        self, app_name, eval_set_id, eval_case_results, multi_run_case_summaries=None
    ):
        self.saved[app_name, eval_set_id] = (eval_case_results, multi_run_case_summaries)


class ForwardingResults(LocalEvalSetResultsManager):
    """Hands whatever it gets to the local manager."""

    def save_eval_set_result(self, app_name, eval_set_id, eval_case_results, **kwargs):
        super().save_eval_set_result(app_name, eval_set_id, eval_case_results, **kwargs)
