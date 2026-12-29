"""Read only the fixed operations receipt. Never print untrusted log text."""
import os
import time
import json
import re
import sys
from line_ops import ERRORS, SHA, line

def parse(raw, rid):
    data=json.loads(raw)
    if data["id"]!=rid or data["result"]=="received":
        return
    assert re.fullmatch(r"[a-z_]{1,32}",data["result"])
    assert re.fullmatch(r"original|"+SHA,data["version"])
    assert data["service"] in ("active","inactive","deactivating","activating","failed","reloading")
    counts={k:data["counts"][k] for k in ERRORS}
    assert all(type(v) is int and 0<=v<=1500 for v in counts.values())
    return {"result":data["result"],"service":data["service"],"version":data["version"],"counts":counts}

if __name__=="__main__":
    end=time.monotonic()+780
    key=os.environ["LINE_KEY"].strip()
    if not key:
        sys.exit("MISSING_LINE_KEY")
    while time.monotonic()<end:
        try:
            report=parse(line(key),int(os.environ["GITHUB_RUN_ID"]))
        except Exception:
            report=None
        if report:
            print("LINE_RECEIPT "+json.dumps(report,sort_keys=True))
            sys.exit(0 if report["result"] in ("ok","queued","selected","unchanged") else 1)
        time.sleep(25)
    sys.exit("NO_MATCHING_RECEIPT")
