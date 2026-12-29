import hashlib
import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import patriots_reconcile as r

DAY = "2026-12-22"
ID = "BVnV6NnbgFY"
ROW = {"base": 115, "ready": True, "seconds": 7023.362, "minutes": 93, "size": 112373838,
       "intro_hash": hashlib.sha256("פרק, באורך שעה ו 33 דקות.".encode()).hexdigest()}
SRC = {"id": ID, "seconds": 4691}


def item(d, code=ID, secs=4691):
    return {"id": code, "duration": secs, "title": f"הפטריוטים עם ינון מגל | {d} | התוכנית המלאה"}


def listing():
    return [item("23.12.2026", "lgeYBYtqzn0", 4783), item("22.12"), item("21.12.2026", "EXz_HAjJtTk", 4532)]


class Inventory(unittest.TestCase):
    def test_stalled_episode_in_morning_report(self):
        from datetime import timedelta
        today = datetime.now(r.audit.IL).date()
        days = [(today - timedelta(days=n)).isoformat() for n in (0, 1, 8)]
        entries = {day: {"line": dict(ROW, ready=False, seconds=0), "source": SRC,
                         "status": "unverified"} for day in days}
        with tempfile.TemporaryDirectory() as d:
            output = Path(d) / "out"
            with patch.dict(os.environ, {"GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(Path(d) / "summary")}):
                r.finish(entries)
            self.assertIn("review=" + days[1] + "\n", output.read_text())
            self.assertIn("pending=\n", output.read_text())

    def test_repaired_dvr(self):
        row = dict(ROW, seconds=5580.0)
        edited = dict(SRC, seconds=5518)
        self.assertEqual(r.classify(row, edited), "recording")
        self.assertEqual(r.classify(dict(row, minutes=92), edited), "mismatch")
        self.assertEqual(r.classify(dict(row, seconds=5560), edited), "mismatch")
        self.assertEqual(r.classify(row, dict(SRC, seconds=5581)), "matches")
        self.assertEqual(r.classify(row, dict(SRC, seconds=5600)), "mismatch")

    def test_date_in_official_order(self):
        self.assertEqual(r.match(listing(), date.fromisoformat(DAY)), SRC)
        self.assertEqual(r.match(listing(), date(2026, 12, 23))["seconds"], 4783)

    def test_dont_guess_year(self):
        self.assertIsNone(r.match(listing()[1:], date.fromisoformat(DAY)))
        self.assertIsNone(r.match(listing()[::-1], date.fromisoformat(DAY)))
        self.assertIsNone(r.match(listing(), date(2025, 12, 22)))

    def test_reject_collision(self):
        self.assertIsNone(r.match([item("22.12.2026"), item("22.12.2026", "zzzzzzzzzzz")], date.fromisoformat(DAY)))

    def test_reject_clips(self):
        self.assertIsNone(r.parse_listing(item("22.12.2026", secs=240)))
        self.assertIsNone(r.parse_listing(dict(item("22.12"),live_status="is_live")))
        self.assertIsNone(r.parse_listing(dict(item("22.12"),title="תוכנית אחרת | 22.12 | התוכנית המלאה")))

    def test_actual_duration(self):
        self.assertEqual(r.classify(ROW, SRC), "recording")
        self.assertEqual(r.classify(dict(ROW, seconds=4690), SRC), "matches")
        self.assertEqual(r.classify(dict(ROW, seconds=4300), SRC), "mismatch")
        self.assertEqual(r.classify(dict(ROW, minutes=78), SRC), "mismatch")
        self.assertEqual(r.classify(dict(ROW, ready=False), SRC), "unverified")
        self.assertEqual(r.classify(ROW, None), "possible_recording")

    def test_clock(self):
        env = {"GITHUB_REF":"refs/heads/main", "GITHUB_REPOSITORY":"hanyna/yemot-news-bridge",
               "GITHUB_RUN_ATTEMPT":"1", "GITHUB_EVENT_NAME":"schedule", "PATRIOTS_APPLY":"1"}
        with patch.dict(os.environ, env, clear=True), patch.object(r, "datetime") as dt:
            dt.now.return_value = datetime(2026, 12, 26, 8, 17)
            self.assertTrue(r.live_window())
            for k,v in (("GITHUB_EVENT_NAME","push"),("GITHUB_REF","refs/heads/other"),
                        ("GITHUB_RUN_ATTEMPT","2"),("PATRIOTS_APPLY","0")):
                with patch.dict(os.environ,{k:v}):
                    self.assertFalse(r.live_window())
            dt.now.return_value = datetime(2026, 12, 26, 23, 42)
            self.assertFalse(r.live_window())

    def test_line_mapping(self):
        first = "feed="+r.audit.FEED+"?start=21:00&len=93&keep=7\n"
        stamp = int(datetime(2026,12,22,21,0,tzinfo=r.audit.IL).timestamp())
        record = f"p {r.episode_id(DAY)} 115 {stamp} 3\n"
        self.assertEqual(r.index_rows(first+record)[DAY]["base"],115)
        for bad in (first+record+record, first.replace("93","90")+record, first+record.replace(r.episode_id(DAY), "bad")):
            with self.assertRaises(ValueError):
                r.index_rows(bad)

    def test_confirmation_required(self):
        with patch.object(r,"run_yt",side_effect=PermissionError) as runner:
            with self.assertRaises(PermissionError):
                r.prepare(date.fromisoformat(DAY),SRC,True)
            self.assertEqual(runner.call_count,1)
            self.assertIn("--simulate",runner.call_args.args[0])

    def test_unit_guard(self):
        files = [{"name":"00115.wav", "duration":7023.3623,"size":112373838},
                 {"name":"00117.wav","duration":"93","size":112373838}]
        with patch.object(r,"api",return_value={"files":files}):
            self.assertEqual(r.get_files(),{"00115.wav":(7023.362,112373838)})


class Replace(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.patch(r,"WORK",Path(temp.name))
        payload = b"t" * 1000001
        (r.WORK/(ID+".mp3")).write_bytes(payload)
        self.entry={"line":ROW,"source":SRC,"status":"prepared","sha256":hashlib.sha256(payload).hexdigest()}
        self.patch(r,"live_window",return_value=True)
        clock=self.patch(r,"datetime",wraps=datetime)
        clock.now.return_value=datetime(2026,12,26,8,17,tzinfo=r.audit.IL)
        self.snap=self.patch(r,"snapshot",return_value={DAY:ROW})
        self.intro="פרק, באורך שעה ו 33 דקות."
        self.bak=self.patch(r,"backup",return_value=(b"old",self.intro))
        self.upload=self.patch(r,"upload")
        self.verify=self.patch(r,"verify_length",return_value=True)
        self.intro_set=self.patch(r,"set_intro")
        self.patch(r.audit,"read_text",return_value=self.intro)
        self.changed=dict(ROW,seconds=4690.8,size=75000000)
        self.patch(r,"request", side_effect=AssertionError("Network prohibited in unit tests"))

    def patch(self,*a,**k):
        p=patch.object(*a,**k)
        self.addCleanup(p.stop)
        return p.start()

    def test_success(self):
        self.snap.side_effect=[{DAY:ROW},{DAY:ROW},{DAY:self.changed}]
        self.assertEqual(r.publish_one(DAY,self.entry),"replaced")
        self.intro_set.assert_called_once_with(115, "פרק, באורך שעה ו 18 דקות.")
        self.upload.assert_called_once()

    def test_recheck_after_backup(self):
        self.snap.side_effect=[{DAY:ROW},{DAY:self.changed}]
        self.assertEqual(r.publish_one(DAY,self.entry),"changed")
        self.upload.assert_not_called()

    def test_corrupt_input(self):
        self.entry["sha256"]="bad"
        self.assertEqual(r.publish_one(DAY,self.entry),"not_published")
        self.upload.assert_not_called()

    def test_backup_failure(self):
        self.bak.side_effect=ValueError
        with self.assertRaises(ValueError):
            r.publish_one(DAY,self.entry)
        self.upload.assert_not_called()

    def test_failed_verification_rolls_back(self):
        self.snap.side_effect=[{DAY:ROW},{DAY:ROW},{DAY:dict(ROW,seconds=12)}]
        self.verify.side_effect=[False,True]
        self.assertEqual(r.publish_one(DAY,self.entry),"preserved")
        self.upload.assert_called_with(115,b"old",original=True)
        self.intro_set.assert_not_called()

    def test_intro_failure_rolls_back(self):
        self.snap.side_effect=[{DAY:ROW},{DAY:ROW},{DAY:self.changed},{DAY:self.changed}]
        self.intro_set.side_effect=ValueError
        self.assertEqual(r.publish_one(DAY,self.entry),"preserved")
        self.upload.assert_called_with(115,b"old",original=True)

    def test_rotation_prevents_rollback(self):
        self.snap.side_effect=[{DAY:ROW},{DAY:ROW},{}]
        self.verify.return_value=False
        self.assertEqual(r.publish_one(DAY,self.entry),"review")
        self.upload.assert_called_once()

    def test_no_writes_on_simulation(self):
        r.live_window.return_value=False
        self.assertEqual(r.publish_one(DAY,self.entry),"not_published")
        self.upload.assert_not_called()
