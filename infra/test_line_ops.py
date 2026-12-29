import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
import line_ops as ops
from line_receipt import parse

rev="a"*40
now=1798570000
record={"id":101,"status":"in_progress","conclusion":None,"event":"push","run_attempt":1,
        "actor":{"id":213501294},"triggering_actor":{"id":213501294},
        "repository":{"id":1375467849},"head_repository":{"id":1375467849},
        "head_branch":"ops/line-control","path":".github/workflows/line-control.yml",
        "head_commit":{"message":"line-v1 deploy "+rev},
        "created_at":dt.datetime.fromtimestamp(now-10,dt.timezone.utc).isoformat()}

class Test(unittest.TestCase):
    def test_transport(self):
        src=Path(ops.__file__)
        sh=src.with_name("install-line-control.sh").read_text()
        self.assertEqual(sh.split("<<'PYCODE'\n")[1].split("\nPYCODE\n")[0]+"\n",src.read_text())
    def test_binding(self):
        def verify(**kw):
            return ops.request(dict(record,**kw),0,now-120,now)
        self.assertEqual(verify(),(101,"deploy",rev))
        for k,v in dict(actor={"id":1},triggering_actor={"id":8},repository={"id":1},
               head_repository={"id":0},head_branch="main",event="pull_request",run_attempt=2,
               path="a",status="queued",head_commit={"message":"line-v1 start; whoami"}).items():
            with self.subTest(k=k):
                self.assertIsNone(verify(**{k:v}))
        for cmd in ("status","rollback","start"):
            self.assertEqual(verify(head_commit={"message":"line-v1 "+cmd}),(101,cmd,None))
        for args in ((101,0,now),(0,now,now),(0,0,now+1000),(0,0,now-11)):
            self.assertIsNone(ops.request(record,*args))
    def test_receipts(self):
        with patch.object(ops,"state",return_value="inactive"),patch.object(ops,"current",return_value="original"),patch.object(ops,"run",return_value="401 api-key=EXAMPLE\nTimeout 429"):
            result=ops.report(101,"ok")
        s=json.dumps(result)
        self.assertNotIn("EXAMPLE",s)
        self.assertEqual(parse(s,101)["counts"]["limited"],1)
        self.assertIsNone(parse(s,102))
        result["counts"]["auth"]="EXAMPLE"
        with self.assertRaises(AssertionError):
            parse(json.dumps(result),101)
    def test_once(self):
        with tempfile.TemporaryDirectory() as td,patch.object(ops,"ROOT",Path(td)),patch.object(ops,"perform",return_value="ok") as perform,patch.object(ops,"config",return_value="key"),patch.object(ops,"report",return_value={}),patch.object(ops,"line") as api,patch.object(ops.time,"time",return_value=now):
            (ops.ROOT/"since").write_text(str(now-90))
            (ops.ROOT/"last").write_text("0")
            runs=json.dumps({"workflow_runs":[record]})
            jobs=json.dumps({"jobs":[{"name":"owner-check","conclusion":"success"}]})
            with patch.object(ops,"fetch",side_effect=[runs,'{"jobs":[]}',runs,jobs,runs,jobs,runs]):
                ops.poll()
                perform.assert_not_called()
                api.side_effect=ValueError
                with self.assertRaises(ValueError):
                    ops.poll()
                perform.assert_not_called()
                api.side_effect=None
                ops.poll()
                ops.poll()
                perform.assert_called_once_with("deploy",rev)
    def test_busy(self):
        with patch.object(ops,"check_app"),patch.object(ops,"state",return_value="activating"),patch.object(ops,"run") as run:
            for op in ("deploy","rollback","start"):
                with self.assertRaisesRegex(RuntimeError,"busy"):
                    ops.perform(op,rev)
            run.assert_not_called()
    def test_switch(self):
        with tempfile.TemporaryDirectory() as td,patch.object(ops,"ROOT",Path(td)),patch.object(ops,"DROP",Path(td)/"unit.d"/"override"),patch.object(ops,"ORIGINAL",Path(td)/"original"),patch.object(ops,"VERSIONS",Path(td)),patch.object(ops,"check_app"),patch.object(ops,"trusted"),patch.object(ops,"idle"),patch.object(ops,"build"),patch.object(ops,"prepare_worker"):
            ops.ORIGINAL.write_bytes(b"old")
            (ops.ROOT/"original.sha256").write_text(hashlib.sha256(b"old").hexdigest())
            (ops.VERSIONS/rev).write_bytes(b"app")
            def system(*cmd):
                if cmd[0]=="systemd-run":
                    return "ok"
                if "LoadState" in cmd:
                    return "loaded"
                if "ExecStart" in cmd:
                    target=ops.ORIGINAL if not ops.DROP.exists() else ops.VERSIONS/rev
                    return "argv[]="+str(target)+" patriots ;"
                if "User" in cmd:
                    return ops.USER
                self.assertEqual(cmd,("systemctl","daemon-reload"))
            with patch.object(ops,"run",side_effect=system):
                self.assertEqual(ops.perform("deploy",rev),"selected")
                self.assertEqual(ops.current(),rev)
                self.assertIn("NoNewPrivileges=yes",ops.DROP.read_text())
                self.assertEqual(ops.perform("rollback",None),"selected")
                self.assertEqual(ops.current(),"original")
                self.assertEqual(ops.ORIGINAL.read_bytes(),b"old")
            with patch.object(ops,"run",side_effect=["ok",RuntimeError("failure"),None,"loaded","argv[]="+str(ops.ORIGINAL)+" patriots ;"]):
                with self.assertRaisesRegex(RuntimeError,"restored"):
                    ops.perform("deploy",rev)
                self.assertFalse(ops.DROP.exists())

    def test_install_once(self):
        with tempfile.TemporaryDirectory() as td:
            d=Path(td)
            (d/"etc/systemd/system").mkdir(parents=True)
            (d/"libexec").mkdir()
            (d/"app").write_bytes(b"original")
            service=ops.SERVICE
            def fakepath(x):
                return d/x[1:] if x.startswith("/etc/") else Path(x)
            with patch.multiple(ops,ROOT=d/"private",SCRIPT=d/"libexec/ops.py",VERSIONS=d/"versions",ORIGINAL=d/"app",DATA=d/"data",DROP=d/"drop"), patch.object(ops,"Path",side_effect=fakepath),patch.object(ops,"check_app"),patch.object(ops,"trusted"),patch.object(ops,"report",return_value={"service":"inactive","counts":{}}),patch.object(ops,"run",return_value="active") as calls,patch.object(ops,"fetch",side_effect=['{"id":1375467849}',json.dumps({"workflow_runs":[record]})]*2):
                ops.install()
                ops.install()
                self.assertTrue((ops.ROOT/"since").exists())
                self.assertEqual((d/"etc/systemd/system/line-control.service").read_text(),service)
                self.assertEqual((d/"app").read_bytes(),b"original")
                self.assertFalse(ops.DROP.exists())
                for call in calls.call_args_list:
                    self.assertNotIn(ops.UNIT,call.args)
