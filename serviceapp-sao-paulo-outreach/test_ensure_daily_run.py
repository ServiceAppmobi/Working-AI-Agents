import datetime
import unittest
from unittest.mock import patch

import ensure_daily_run as watchdog


class DailyRunTests(unittest.TestCase):
    now = datetime.datetime(2026, 12, 4, 12, 45, tzinfo=datetime.timezone.utc)

    def test_completed_full_run_is_not_repeated(self):
        steps = [{"name": name, "conclusion": "success"} for name in watchdog.REQUIRED_STEPS]
        with patch.object(watchdog, "pages", side_effect=[
            iter([{"id": 1, "status": "completed", "conclusion": "success"}]),
            iter([{"steps": steps}]),
        ]):
            self.assertEqual(watchdog.check_runs(self.now), "completed")

    def test_report_only_does_not_count_as_full_run(self):
        with patch.object(watchdog, "pages", side_effect=[
            iter([{"id": 1, "status": "completed", "conclusion": "success"}]),
            iter([{"steps": [{"name": "Email full contact report to owner", "conclusion": "success"}]}]),
        ]):
            self.assertEqual(watchdog.check_runs(self.now), "missing")

    def test_running_workflow_is_not_duplicated(self):
        with patch.object(watchdog, "pages", return_value=iter([{"status": "in_progress"}])):
            self.assertEqual(watchdog.check_runs(self.now), "running")

    def test_missing_run_dispatches_once(self):
        with patch.object(watchdog, "check_runs", return_value="missing"), \
             patch.object(watchdog, "api") as api, \
             patch.dict("os.environ", {"DRY_RUN": "false", "GITHUB_REF_NAME": "main"}):
            watchdog.main()
        api.assert_called_once_with(
            "actions/workflows/serviceapp-sp-collect.yml/dispatches",
            {"ref": "main", "inputs": {"report_only": "false"}},
        )

    def test_dry_run_never_dispatches(self):
        with patch.object(watchdog, "check_runs", return_value="missing"), \
             patch.object(watchdog, "api") as api, \
             patch.dict("os.environ", {"DRY_RUN": "true"}):
            watchdog.main()
        api.assert_not_called()


if __name__ == "__main__":
    unittest.main()
