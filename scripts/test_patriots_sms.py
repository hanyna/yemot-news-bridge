"""Run with python3 -m unittest discover -s scripts -p 'test_patriots_sms.py'."""
import contextlib
import io
import json
import os
import unittest
from datetime import datetime
from unittest.mock import patch

import patriots_audit as audit
import patriots_sms as sms


class TestAlerts(unittest.TestCase):
    def run_check(self, run, failed=1, errors=None, version="v14",
                  now="2026-12-25T06:17:00+00:00"):
        full = {"version": version, "failed": failed, "last_run": run,
                "errors": errors, "found": ["24.12", "23.12", "21.12"]}
        report = {"body": "<!-- line-status " + json.dumps({"patriots": full}) + " -->"}
        with patch.dict(os.environ, {"SMS_TEST": "0", "GITHUB_EVENT_NAME": "schedule"}), \
                patch.object(sms, "datetime", wraps=datetime) as clock, \
                patch.object(sms, "status_issue", return_value=report), \
                patch.object(sms, "send_sms", return_value=(True, None)) as sender, \
                contextlib.redirect_stdout(io.StringIO()):
            clock.now.return_value = datetime.fromisoformat(now)
            sms.main()
            self.assertLessEqual(sender.call_count, 1)
            return sender.call_args.args[0] if sender.called else ""

    def test_dec24_recovered(self):
        self.assertEqual(self.run_check("2026-12-25T04:55:06Z", 0, {}), "")

    def test_multiple_dates_but_one_failure(self):
        msg = self.run_check("2026-12-25T04:55:06Z", errors={"2026-12-19": "details"})
        self.assertIn("19.12", msg)
        for value in ("24.12", "23.12", "21.12", "details"):
            self.assertNotIn(value, msg)

    def test_two_failures(self):
        msg = self.run_check("2026-12-25T04:31:00Z", 2, {"2026-12-24": "", "2026-12-23": ""})
        self.assertIn("24.12, 23.12", msg)

    def test_missing_or_inconsistent_dates(self):
        for errors in (None, {}, {"2026-02-30": ""}, {"2026-12-23": "", "2026-12-24": ""}):
            msg = self.run_check("2026-12-25T04:55:06Z", errors=errors)
            self.assertIn("פרק אחד", msg)
            self.assertNotRegex(msg, r"\d\d\.\d\d")

    def test_overnight_failure_is_not_a_morning_failure(self):
        msg = self.run_check("2026-12-24T22:12:50Z", errors={"2026-12-24": ""})
        self.assertIn("טרם התקבל", msg)
        self.assertNotIn("נכשלה", msg)

    def test_elapsed_or_unknown(self):
        for value in ("2026-12-23T04:55:06Z", "invalid", "2026-12-25T04:40:00"):
            self.assertTrue(self.run_check(value, 0))

    def test_legacy_writer(self):
        self.assertFalse(self.run_check("2026-12-25T04:55:06Z", version=None))

    def test_summer(self):
        msg = self.run_check("2026-07-01T03:32:00Z", now="2026-07-01T05:17:00+00:00")
        self.assertIn("פרק אחד", msg)

    def test_late_night_and_early_morning(self):
        for stamp in ("2026-12-25T02:44:00+00:00", "2026-12-25T21:44:00+00:00"):
            self.assertFalse(self.run_check("2026-12-24T22:12:50Z", now=stamp))


    def test_line_gap_despite_clean_vm(self):
        with patch.dict(os.environ, {"PATRIOTS_PENDING": "2026-12-22"}):
            msg = self.run_check("2026-12-25T04:55:06Z", 0, {})
            self.assertIn("22.12", msg)

    def test_combined_message(self):
        with patch.dict(os.environ, {"PATRIOTS_PENDING": "2026-12-22"}):
            msg = self.run_check("2026-12-25T04:55:06Z", 2, {"2026-12-22": "", "2026-12-23": ""})
            self.assertEqual(msg.count("22.12"), 1)
            self.assertIn("23.12", msg)

    def test_resolved_vm_alert(self):
        with patch.dict(os.environ, {"PATRIOTS_RESTORED": "2026-12-22"}):
            msg = self.run_check("2026-12-25T04:55:06Z", 1, {"2026-12-22": ""})
            self.assertFalse(msg)


class TestAnnouncements(unittest.TestCase):
    def test_lengths(self):
        self.assertEqual(audit.minutes("פרק, באורך שעה ו 33 דקות."), 93)
        self.assertEqual(audit.minutes("פרק, באורך שעה ו 23 דקות."), 83)
        self.assertEqual(audit.minutes("פרק, באורך שעתיים."), 120)
        self.assertIsNone(audit.minutes("2026"))

    def test_only_finished(self):
        index = ("feed=" + audit.FEED + "?start=21:00&len=93\n"
                 "p abcdef0123456789 100 1798000000 3\n"
                 "p abcdef0123456780 102 1798100000 2\n")
        with patch.object(audit, "read_text", side_effect=[index, "פרק, באורך שעה ו 23 דקות."]) as reader:
            rows = audit.inspect_line()
            self.assertIn("pending", rows[0])
            self.assertIn("intro_minutes=83", rows[1])
            self.assertEqual([c.args[0] for c in reader.call_args_list], ["podcast.txt", "00101.tts"])

    def test_wrong_feed(self):
        with patch.object(audit, "read_text", return_value="feed=other"), self.assertRaises(ValueError):
            audit.inspect_line()


if __name__ == "__main__":
    unittest.main()
