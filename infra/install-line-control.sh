#!/bin/bash
# Run once in the project owner's Google Cloud Shell. No Google credentials go to GitHub.
set -euo pipefail
umask 077
trap 'echo "SETUP_STOPPED step=$step" >&2' ERR
step=project
project=${1:?Missing project}
[[ "$(gcloud config get-value project 2>/dev/null)" == "$project" ]] || { echo WRONG_PROJECT; exit 1; }
echo '1/3 Checking the selected VM...'
target=(patriots --zone=us-central1-a --project="$project" --quiet)
step=vm
status=$(gcloud compute instances describe "${target[@]}" --format='value(status)')
[[ "$status" == RUNNING ]] || { echo VM_NOT_RUNNING; exit 1; }
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
cat >"$tmp/agent.py" <<'PYCODE'
"""Fixed operations for ONE existing systemd oneshot. Never run downloaded code as root."""
import datetime as dt
import hashlib
import io
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import stat
import subprocess as sp
import sys
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request

REPO = "hanyna/yemot-news-bridge"
API = "https://api.github.com/repos/" + REPO
BRANCH = "ops/line-control"
UNIT = "yemot-patriots.service"
APP = Path("/opt/yemot-patriots")
ORIGINAL = APP / "yemot-patriots"
CFG = APP / "patriots.env"
ROOT = Path("/var/lib/line-control")
DROP = Path("/etc/systemd/system") / (UNIT + ".d") / "90-line-version.conf"
SCRIPT = Path("/usr/local/libexec/line-control.py")
USER = "line-worker-v1"
DATA = Path("/var/lib/line-worker-v1")
VERSIONS = Path("/opt/line-versions")
RUNS = API+"/actions/runs?branch=ops%2Fline-control&event=push&per_page=8"
CHANNEL = "ivr2:/line-ops-1375467849-v1.txt"
SHA = r"[a-f0-9]{40}"
ERRORS = {"auth":r"401|403|sign in|cookies? (?:have |are )?(?:expired|invalid)|unauthorized|forbidden",
          "limited":r"429|too many requests|rate limit","timeout":r"timed? ?out|deadline exceeded",
          "disk":r"no space left|disk quota","network":r"connection (?:refused|reset)|could not resolve|tls handshake|no such host",
          "access":r"permission denied|read-only file system","missing":r"no such file|executable file not found",
          "failed":r"failed|error|שגיאה|נכשל","fallback":r"fallback|גיבוי"}

def require(ok, code):
    if not ok:
        raise RuntimeError(code)

def run(*cmd, timeout=30):
    return sp.run(cmd, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.DEVNULL,
                  timeout=timeout, check=True, text=True, errors="replace").stdout.strip()

def atomic(p, data, mode=0o600):
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(f.name, mode)
    os.replace(f.name, p)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None

def fetch(url, data=None, headers=None, limit=2000000):
    req = urllib.request.Request(url, data=data, headers=headers or {})
    with urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect()).open(req, timeout=25) as r:
        b = r.read(limit+1)
    require(len(b)<=limit, "oversize")
    return b

def config(key):
    for line in reversed(CFG.read_text().splitlines()):
        if line.startswith(key+"="):
            return line.split("=",1)[1].strip().strip('"').strip("'")
    return ""

def line(key, contents=None):
    require(bool(key), "key_missing")
    fields = {"what": CHANNEL}
    if contents is not None:
        fields["contents"] = json.dumps(contents, separators=(",",":"))
    method = "GetTextFile" if contents is None else "UploadTextFile"
    result = json.loads(fetch("https://www.call2all.co.il/ym/api/"+method,
                        urllib.parse.urlencode(fields).encode(), {"Authorization":key}))
    require(result.get("responseStatus")=="OK","report_api")
    return result.get("contents","")

def state():
    s = run("systemctl","show",UNIT,"-p","ActiveState","--value")
    require(s in {"active","inactive","failed","activating","deactivating","reloading"},"unit_state")
    return s

def report(rid, result):
    logs = run("journalctl","-u",UNIT,"--since=36 hours ago","-n","1500","-o","cat","--no-pager")
    counts = {k:sum(bool(re.search(pattern,s,re.I)) for s in logs.splitlines()) for k,pattern in ERRORS.items()}
    return dict(id=rid, result=result, service=state(), version=current(), counts=counts)

def request(r, last, installed, now):
    if not ((r.get("status")=="in_progress" or (r.get("status")=="completed" and r.get("conclusion")=="success")) and
            r.get("event")=="push" and r.get("head_branch")==BRANCH and
            r.get("path")==".github/workflows/line-control.yml" and r.get("run_attempt")==1 and
            all(r.get(k,{}).get("id")==213501294 for k in ("actor","triggering_actor")) and
            all((r.get(k) or {}).get("id")==1375467849 for k in ("repository","head_repository")) and
            type(r.get("id")) is int and r["id"]>last):
        return
    when = dt.datetime.fromisoformat(r["created_at"].replace("Z","+00:00")).timestamp()
    if when<=installed or not 0<=now-when<=900:
        return
    m = re.fullmatch(r"line-v1 (status|start|rollback|deploy ("+SHA+r"))",r["head_commit"]["message"].strip())
    if m:
        return r["id"],m[1].split()[0],m[2]

def current():
    if not DROP.exists():
        return "original"
    m = re.search(r"^ExecStart="+str(VERSIONS)+"/("+SHA+r") patriots$", DROP.read_text(),re.M)
    require(m and DROP.read_text()==unit(m[1]), "unknown_override")
    return m[1]

def unit(rev):
    return f"""[Service]
User={USER}
Group={USER}
WorkingDirectory={DATA}/work
EnvironmentFile={ROOT}/paths.env
Environment=HOME={DATA}/work
ExecStart=
ExecStart={VERSIONS}/{rev} patriots
NoNewPrivileges=yes
CapabilityBoundingSet=
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictSUIDSGID=yes
RestrictNamespaces=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
IPAddressDeny=169.254.169.254/32 fd20:ce::254/128
InaccessiblePaths=-/run/docker.sock -/run/containerd -/run/dbus -/run/systemd/private
BindReadOnlyPaths=-/run/systemd/resolve/stub-resolv.conf:/etc/resolv.conf
ReadWritePaths={DATA}
"""

def idle():
    require(state() in ("inactive","failed"),"busy")

def trusted(p):
    st=p.lstat()
    require(st.st_uid==0 and not st.st_mode & 0o022 and not p.is_symlink(),"unsafe_path")

def check_app():
    for p in (APP, ORIGINAL, CFG):
        trusted(p)
    require(ORIGINAL.is_file() and CFG.is_file() and config("YEMOT_API_KEY"),"service_layout")
    require(run("systemctl","show",UNIT,"-p","Type","--value")=="oneshot","missing_oneshot")
    require(run("systemctl","show",UNIT,"-p","FragmentPath","--value")=="/etc/systemd/system/"+UNIT,"unit_path")
    expected=str(DROP) if DROP.exists() else ""
    require(run("systemctl","show",UNIT,"-p","DropInPaths","--value")==expected,"other_overrides")
    if not expected:
        require("argv[]="+str(ORIGINAL)+" patriots ;" in run("systemctl","show",UNIT,"-p","ExecStart","--value"),"unit_command")
    current()

def build(rev):
    require(re.fullmatch(SHA,rev),"revision")
    head=json.loads(fetch(API+"/branches/main"))
    require(head["commit"]["sha"]==rev,"main_changed")
    go=next((x for x in (Path("/usr/local/go/bin/go"),Path("/usr/bin/go")) if x.exists()),None)
    require(go is not None,"go_missing")
    trusted(go.resolve())
    src=fetch("https://codeload.github.com/"+REPO+"/tar.gz/"+rev,limit=32*1024*1024)
    with tempfile.TemporaryDirectory(prefix="line-build-",dir=VERSIONS) as d:
        root=Path(d)
        with tarfile.open(fileobj=io.BytesIO(src),mode="r:gz") as archive:
            total=0
            for entry in archive:
                parts=entry.name.split("/")
                if len(parts)!=2 or not entry.isfile() or not re.fullmatch(r"(?:[a-zA-Z0-9_]+\.go|go\.mod|menu-music\.mp3)",parts[1]):
                    continue
                total+=entry.size
                require(total<=64000000,"source_size")
                with (root/parts[1]).open("xb") as out:
                    shutil.copyfileobj(archive.extractfile(entry),out)
                    os.fchmod(out.fileno(),0o644)
        require((root/"go.mod").read_text().strip()=="module yemot-news-bridge\n\ngo 1.22","module")
        root.chmod(0o755)
        # A distinct transient build identity cannot access the live service credentials.
        cmd=["systemd-run","--quiet","--wait","--pipe","--collect","-p","DynamicUser=yes",
            "-p","PrivateNetwork=yes","-p","ProtectHome=yes","-p","ProtectSystem=strict",
            "-p","PrivateTmp=yes","-p","RuntimeMaxSec=480","-p","NoNewPrivileges=yes",
            "-p","WorkingDirectory="+str(root),"--setenv=GOCACHE=/tmp/cache",
            "--setenv=GOTOOLCHAIN=local","--setenv=CGO_ENABLED=0","--setenv=GOPROXY=off",
            "/bin/sh","-ec",'"$1" build -p=1 -buildvcs=false -trimpath -o /tmp/app . && cat /tmp/app',
            "build",str(go)]
        b=sp.run(cmd,stdin=sp.DEVNULL,stdout=sp.PIPE,stderr=sp.DEVNULL,check=True,timeout=510).stdout
        require(10000<len(b)<100000000,"build_output")
        require(b[:4]==b"\x7fELF","elf")
        atomic(VERSIONS/rev,b,0o755)

def prepare_worker():
    if not (ROOT/"user").exists():
        try:
            pwd.getpwnam(USER)
        except KeyError:
            run("useradd","--system","--user-group","--no-create-home","--home-dir",str(DATA),
                "--shell","/usr/sbin/nologin",USER)
            atomic(ROOT/"user",str(pwd.getpwnam(USER).pw_uid).encode())
        else:
            raise RuntimeError("account_exists")
    u=pwd.getpwnam(USER)
    require(u.pw_uid>0 and str(u.pw_uid)==(ROOT/"user").read_text() and u.pw_shell=="/usr/sbin/nologin","account")
    if current()!="original":
        return
    idle()
    require(config("PATRIOTS_STATE_DIR") in ("",str(APP/"state")),"state_path")
    cookie=config("YT_COOKIES")
    require(cookie in ("",str(APP/"cookies.txt")),"credential_path")
    if DATA.exists():
        trusted(DATA)
        os.rename(DATA,DATA.with_name(DATA.name+"-"+str(time.time_ns())))
    DATA.mkdir(mode=0o755)
    DATA.chmod(0o755)
    for name in ("work","state"):
        p=DATA/name
        p.mkdir(mode=0o700)
        os.chown(p,u.pw_uid,u.pw_gid)
    trusted(APP/"state")
    for p in (APP/"state").iterdir():
        require(stat.S_ISREG(p.lstat().st_mode) and p.stat().st_size<=10000000,"state_layout")
        dst=DATA/"state"/p.name
        atomic(dst,p.read_bytes())
        os.chown(dst,u.pw_uid,u.pw_gid)
    paths="PATRIOTS_STATE_DIR="+str(DATA/"state")+"\n"
    if cookie and Path(cookie).exists():
        trusted(Path(cookie))
        dst=DATA/"work"/"cookies.txt"
        atomic(dst,Path(cookie).read_bytes())
        os.chown(dst,u.pw_uid,u.pw_gid)
        paths+="YT_COOKIES="+str(dst)+"\n"
    atomic(ROOT/"paths.env",paths.encode())

def activate(rev):
    if rev=="original":
        DROP.unlink(missing_ok=True)
    else:
        require(re.fullmatch(SHA,rev) and (VERSIONS/rev).is_file(),"version_missing")
        trusted(VERSIONS/rev)
        DROP.parent.mkdir(exist_ok=True,mode=0o755)
        trusted(DROP.parent)
        atomic(DROP,unit(rev).encode(),0o644)
    run("systemctl","daemon-reload")
    require(run("systemctl","show",UNIT,"-p","LoadState","--value")=="loaded","reload")
    target=ORIGINAL if rev=="original" else VERSIONS/rev
    require("argv[]="+str(target)+" patriots ;" in run("systemctl","show",UNIT,"-p","ExecStart","--value"),"reload")
    if rev!="original":
        require(run("systemctl","show",UNIT,"-p","User","--value")==USER,"worker")

def perform(op,rev):
    if op=="status":
        return "ok"
    check_app()
    idle()
    if op=="start":
        run("systemctl","start","--no-block",UNIT)
        return "queued"
    old=current()
    prev=ROOT/"previous"
    if old=="original":
        require(hashlib.sha256(ORIGINAL.read_bytes()).hexdigest()==(ROOT/"original.sha256").read_text(),"original_changed")
    if op=="deploy":
        if rev==old:
            return "unchanged"
        build(rev)
    else:
        require(op=="rollback" and prev.exists(),"no_backup")
        rev=prev.read_text()
        if rev=="original":
            require(hashlib.sha256(ORIGINAL.read_bytes()).hexdigest()==(ROOT/"original.sha256").read_text(),"original_changed")
    idle()
    if rev!="original":
        prepare_worker()
        # A direct metadata-server DNS resolver may be blocked by the sandbox.
        # Prove resolution works before selecting a version. Keep the old version otherwise.
        try:
            args=[x for x in unit(rev).splitlines() if x.startswith(("User=","Group=","IPAddressDeny=","BindReadOnlyPaths=","RestrictAddressFamilies=","WorkingDirectory="))]
            run("systemd-run","--wait","--pipe","--quiet","--collect",
                *["--property="+a for a in args],"/usr/bin/getent","ahostsv4","www.call2all.co.il")
        except Exception:
            raise RuntimeError("worker_dns") from None
    idle()
    try:
        activate(rev)
    except Exception:
        activate(old)
        raise RuntimeError("restored")
    atomic(prev,old.encode())
    return "selected"

def poll():
    pending=ROOT/"pending"
    if pending.exists():
        line(config("YEMOT_API_KEY"),json.loads(pending.read_text()))
        pending.unlink()
        return
    runs=json.loads(fetch(RUNS))["workflow_runs"]
    last=int((ROOT/"last").read_text())
    installed=int((ROOT/"since").read_text())
    item=max((v for r in runs if (v:=request(r,last,installed,time.time()))),default=None)
    if not item:
        return
    rid,op,rev=item
    jobs=json.loads(fetch(API+"/actions/runs/"+str(rid)+"/jobs"))["jobs"]
    if not any(j["name"]=="owner-check" and j["conclusion"]=="success" for j in jobs):
        return
    # Refuse to execute changes if we cannot return a receipt.
    key=config("YEMOT_API_KEY")
    line(key,report(rid,"received"))
    atomic(ROOT/"last",str(rid).encode())
    try:
        result=perform(op,rev)
    except RuntimeError as e:
        result=str(e) if re.fullmatch("[a-z_]{1,32}",str(e)) else "failed"
    except Exception:
        result="failed"
    receipt=report(rid,result)
    atomic(pending,json.dumps(receipt).encode())
    line(key,receipt)
    pending.unlink()

TIMER="""[Unit]
Description=Check owner-approved line service operations
[Timer]
OnBootSec=45s
OnUnitInactiveSec=180s
AccuracySec=15s
[Install]
WantedBy=timers.target
"""
SERVICE="""[Unit]
Description=Restricted line service management
After=network-online.target
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I /usr/local/libexec/line-control.py poll
UMask=0077
TimeoutStartSec=12min
"""

def install():
    check_app()
    src=Path(__file__).read_bytes()
    if SCRIPT.exists():
        trusted(SCRIPT)
        require(SCRIPT.read_bytes()==src and (ROOT/"since").exists(),"other_install")
    else:
        require(not any(p.exists() for p in (ROOT,DATA,VERSIONS,DROP)),"path_in_use")
        for ext in ("timer","service"):
            require(not Path("/etc/systemd/system/line-control."+ext).exists(),"unit_exists")
    require(json.loads(fetch(API))["id"]==1375467849,"repo")
    require(any(r.get("path")==".github/workflows/line-control.yml" for r in json.loads(fetch(RUNS))["workflow_runs"]),"workflow_unavailable")
    print("CHECK_SERVER=OK",flush=True)
    snap=report(0,"installed")
    print("SERVICE="+snap["service"],"ERROR_COUNTS="+json.dumps(snap["counts"],separators=(",",":")),flush=True)
    require(shutil.which("useradd") is not None,"missing_useradd")
    if not SCRIPT.exists():
        SCRIPT.parent.mkdir(exist_ok=True,mode=0o755)
        trusted(SCRIPT.parent)
        ROOT.mkdir(mode=0o700)
        VERSIONS.mkdir(mode=0o755)
        VERSIONS.chmod(0o755)
        atomic(ROOT/"last",b"0")
        atomic(ROOT/"since",str(int(time.time())).encode())
        atomic(ROOT/"original.sha256",hashlib.sha256(ORIGINAL.read_bytes()).hexdigest().encode())
        atomic(SCRIPT,src,0o700)
    for ext,content in (("timer",TIMER),("service",SERVICE)):
        atomic(Path("/etc/systemd/system/line-control."+ext),content.encode(),0o644)
    run("systemctl","daemon-reload")
    run("systemctl","enable","--now","line-control.timer")
    require(run("systemctl","is-active","line-control.timer")=="active","timer")
    print("LINE_CONTROL_READY")
    print("DISABLE: sudo systemctl disable --now line-control.timer")

if __name__=="__main__":
    try:
        if sys.argv[1:]==["install"]:
            install()
        elif sys.argv[1:]==["poll"]:
            poll()
        else:
            raise RuntimeError("usage")
    except Exception as e:
        code=str(e) if type(e) is RuntimeError else type(e).__name__
        print("LINE_CONTROL_ERROR="+code if re.fullmatch("[a-zA-Z_]+",code) else "LINE_CONTROL_ERROR=failed",flush=True)
        sys.exit(1)
PYCODE
step=ssh
echo '2/3 Connecting to the VM. Please wait for LINE_CONTROL_READY...'
ssh-keygen -q -t rsa -b 3072 -N '' -f "$tmp/key" -C "$(whoami)"
digest=$(sha256sum "$tmp/agent.py" | cut -d ' ' -f1)
remote='set -eu; f=$(mktemp); trap "rm -f -- $f" EXIT; cat >"$f"; test "$(sha256sum "$f" | cut -c1-64)" = '"$digest"'; echo "3/3 Checking service and installing controls..."; sudo -n /usr/bin/python3 -I "$f" install'
gcloud compute ssh "${target[@]}" --ssh-key-file="$tmp/key" --ssh-key-expire-after=5m --ssh-flag="-T" --ssh-flag="-oConnectTimeout=25" --command="$remote" <"$tmp/agent.py"
