"""All requests and SMS delivery are stubbed out."""
import contextlib
import io
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

import line_health as h
import patriots_sms as sms

NOW = datetime.fromisoformat("2026-12-28T06:17:00+00:00")
DAY = "2026-12-28"


def event(counts, run="100", updated="2026-12-28T06:11:00Z", user="github-actions[bot]"):
    meta = {"run": run, "updated": updated, "health": {DAY: counts},
            "verifying": 2, "unsafe": "token=SECRET"}
    return {"user": {"login": user}, "number": 1,
            "body": "<!-- line-status " + json.dumps(meta) + " -->"}


class TestHealth(unittest.TestCase):
    def test_distinct_runs_and_allowlist(self):
        row = event({"remote/absent/final": 2, "download/timeout/retry": 7,
                     "upload/ok/accepted": 3, "token=SECRET": 4, "upload/ok/verified": -1})
        stale = event({"remote/absent/final": 1}, updated="2026-12-28T05:22:00Z")
        fake = event({"upload/limit/final": 1000}, run="500", user="someone")
        previous = event({"remote/absent/final": 1}, run="101", updated="2026-12-27T11:00:00Z")
        summary, alert = h.summarize([row, row, stale, fake, previous], NOW)
        self.assertIn("אימות בקו", alert)
        self.assertIn("3.", alert)
        self.assertIn("ממתינים לאימות 2", summary)
        self.assertNotIn("SECRET", summary)
        self.assertNotIn("1000", summary)
        self.assertNotIn("המתנה", alert)

    def test_retry_and_auth_do_not_trigger_sms(self):
        row = event({"access/denied/retry": 3, "remote/denied/unknown": 5,
                     "convert/invalid/queued": 1, "remote/ok/verified": 9})
        summary, alert = h.summarize([row], NOW)
        self.assertFalse(alert)
        self.assertIn("גישה נדחתה", summary)

    def test_day_boundary_and_dst(self):
        row = event({"upload/server/final": 1})
        self.assertFalse(h.summarize([row], datetime.fromisoformat("2026-12-28T05:59:59+00:00"))[1])
        for month, day, hours in [(3, 27, 23), (10, 25, 25)]:
            start, end, _ = h.collect([], datetime(2026, month, day, 9, tzinfo=h.IL))
            self.assertEqual(end.timestamp()-start.timestamp(), hours*3600)

    def test_incomplete_directory_is_not_an_incident(self):
        row = event({"remote/missing/final": 6, "remote/header/verified": 1,
                     "timing/pts/recovered": 1, "timing/pts/queued": 2})
        report, alert = h.summarize([row], NOW)
        self.assertFalse(alert)
        self.assertIn("לא הופיע ברשימה הישנה", report)
        self.assertIn("כותרת הקובץ", report)
        self.assertIn("תזמון שמע", report)

    def test_missing_report(self):
        for row in [None, {}, {"body": "?"}]:
            summary, alert = h.summarize([row], NOW)
            self.assertIn("אין נתוני בדיקה", summary)
            self.assertFalse(alert)

    def test_history_timeout_stays_visible(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"summary"
            with patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": str(path)}), contextlib.redirect_stdout(io.StringIO()):
                h.daily_report(event({}), NOW, Mock(side_effect=TimeoutError), "owner/repo")
            self.assertIn("חלקיים", path.read_text())

    def test_same_day_guard(self):
        run = {"id": 40, "workflow_id": 13, "created_at": "2026-12-28T06:17:00Z"}
        def allowed(rows, attempt="1"):
            gh = Mock(side_effect=[run, {"workflow_runs": rows}])
            with patch.dict(os.environ, {"GITHUB_RUN_ID": "40", "GITHUB_RUN_ATTEMPT": attempt}):
                return h.first_schedule_today(gh, "owner/repo", NOW)
        self.assertTrue(allowed([run]))
        self.assertFalse(allowed([run], "2"))
        self.assertFalse(allowed([run, dict(run, id=39)]))
        self.assertTrue(allowed([run, dict(run, id=39, created_at="2026-12-27T07:00:00Z")]))

    def test_shared_delivery_once(self):
        with patch.dict(os.environ, {"LINE_HEALTH": "1", "GITHUB_EVENT_NAME": "schedule",
                                    "SMS_TEST": "0", "GITHUB_STEP_SUMMARY": ""}), \
                patch.object(sms, "gh", return_value=[]), \
                patch.object(sms, "datetime", wraps=datetime) as clock, \
                patch.object(sms, "status_issue", return_value=event({"remote/absent/final": 2})), \
                patch.object(sms, "send_sms", return_value=(True, "")) as sender, \
                patch.object(h, "first_schedule_today", side_effect=[True, False]), \
                contextlib.redirect_stdout(io.StringIO()):
            clock.now.return_value = NOW
            sms.main()
            sms.main()
            sender.assert_called_once()
            self.assertIn("אימות בקו", sender.call_args.args[0])
