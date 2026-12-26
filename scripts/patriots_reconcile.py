"""Compare the most recent seven dated episodes with C14's public uploads.

The read, public-media and conditional publish phases run separately. No line
credentials in the media phase. Nothing is written on push or manual checks.
"""
import hashlib
import json
import math
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path

import patriots_audit as audit

BASE = "https://www.call2all.co.il/ym/api/"
EXT = "ivr2:/3/3"
CHANNEL = "https://www.youtube.com/@c14news/videos"
PLAYLIST = audit.FEED.split("/")[-1]
DATE = re.compile(r"([0-9]{1,2})\.([0-9]{1,2})(?:\.([0-9]{4}))?")
VIDEO = re.compile(r"[A-Za-z0-9_-]{11}")
WORK = Path(os.environ.get("RUNNER_TEMP", ".")) / "episode-reconcile"
RECORDING = 93
MAX_BYTES = 190 * 1024 * 1024


def episode_id(day):
    # Same identifier as c14EpisodeID in c14.go.
    value = 14695981039346656037
    for byte in f"c14:{PLAYLIST}:{day}".encode():
        value = ((value ^ byte) * 1099511628211) & ((1 << 64) - 1)
    return f"{value:016x}"


def request(method, data, content_type="application/x-www-form-urlencoded", timeout=25):
    key = os.environ["YEMOT_API_KEY"].strip()
    if not key or method not in {"GetIVR2Dir", "DownloadFile", "UploadFile", "UploadTextFile"}:
        raise ValueError("Unexpected API call")
    if isinstance(data, dict):
        data = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(BASE + method, data=data,
                                 headers={"Authorization": key, "Content-Type": content_type})
    return urllib.request.build_opener(audit.NoRedirect()).open(req, timeout=timeout)


def api(method, data, **kwargs):
    with request(method, data, **kwargs) as response:
        result = json.loads(response.read(1024 * 1024))
    if result.get("responseStatus") != "OK":
        raise RuntimeError("Yemot operation unsuccessful")
    return result


def get_files():
    rows = api("GetIVR2Dir", {"path": EXT})["files"]
    out = {}
    for f in rows:
        name = f.get("name", "").lower()
        if not re.fullmatch(r"[0-9]{5}\.wav", name):
            continue
        if name in out:
            raise ValueError("Repeated line file")
        try:
            secs = float(f["duration"])
            size = int(f["size"])
        except (TypeError, ValueError, KeyError):
            continue
        # This extension stores 8 kHz, mono, signed PCM16. Check units against size.
        if math.isfinite(secs) and 0 < secs < 14400 and abs(size - 16000 * secs) < 4096:
            out[name] = (round(secs, 3), size)
    return out


def index_rows(index):
    feeds = [line.strip()[5:] for line in index.splitlines() if line.startswith("feed=")]
    if len(feeds) != 1 or feeds[0].split("?")[0] != audit.FEED:
        raise ValueError("Unexpected feed")
    params = urllib.parse.parse_qs(urllib.parse.urlsplit(feeds[0]).query)
    if params.get("len") != [str(RECORDING)] or params.get("start") != ["21:00"]:
        raise ValueError("Recording configuration changed")
    rows, occupied = {}, set()
    for line in index.splitlines():
        if not line.strip().startswith(("p ", "p\t")):
            continue
        _, identity, number, ts, state = line.split()
        base = int(number)
        start = datetime.fromtimestamp(int(ts), audit.IL)
        day = start.date().isoformat()
        if not (0 <= base < 99999) or occupied.intersection((base, base+1)):
            raise ValueError("Ambiguous line slot")
        occupied.update((base, base+1))
        if day in rows or identity != episode_id(day) or start.strftime("%H:%M") != "21:00":
            raise ValueError("Unexpected episode mapping")
        rows[day] = {"base": base, "ready": state == "3"}
    return {d: rows[d] for d in sorted(rows, reverse=True)[:7]}


def snapshot(only=None):
    rows = index_rows(audit.read_text("podcast.txt"))
    files = get_files()
    for day, row in rows.items():
        if only and day != only:
            continue
        b = row["base"]
        row["seconds"], row["size"] = files.get(f"{b:05d}.wav", (0, 0))
        try:
            intro = audit.read_text(f"{b+1:05d}.tts") if row["ready"] else ""
        except (KeyError, ValueError, OSError):
            intro = ""
        row["minutes"] = audit.minutes(intro)
        row["intro_hash"] = hashlib.sha256(intro.encode()).hexdigest()
    if not rows:
        raise ValueError("Empty index")
    return rows


def parse_listing(item):
    title = item.get("title") or ""
    if "הפטריוטים" not in title or not re.search(r"התוכ?נית המלאה", title):
        return None
    fields = [DATE.fullmatch(f.strip()) for f in title.split("|")]
    matches = [m for m in fields if m]
    if len(matches) != 1 or not VIDEO.fullmatch(item.get("id") or ""):
        return None
    if item.get("live_status") in ("is_live", "is_upcoming", "post_live"):
        return None
    dur = int(item.get("duration") or 0)
    if not 2700 <= dur <= 9000:
        return None
    d, m, year = matches[0].groups()
    try:
        exact = date(int(year), int(m), int(d)) if year else None
    except ValueError:
        return None
    return (int(d), int(m), exact, item["id"], dur)


def match(rows, wanted):
    # Only chronological uploads of the official channel are used here.
    catalog = [v for row in rows if (v := parse_listing(row))]
    hits = {}
    for i, (day, month, exact, video, length) in enumerate(catalog):
        if (day, month) != (wanted.day, wanted.month):
            continue
        if exact is None:
            newer = next((r[2] for r in reversed(catalog[:i]) if r[2]), None)
            older = next((r[2] for r in catalog[i+1:] if r[2]), None)
            if not (older and newer and wanted-timedelta(days=3) <= older < wanted
                    < newer <= wanted+timedelta(days=3)):
                continue
        elif exact != wanted:
            continue
        hits[video] = length
    if len(hits) != 1:
        return None
    video, seconds = next(iter(hits.items()))
    return {"id": video, "seconds": seconds}


def classify(row, source):
    if not row["ready"] or not row["seconds"]:
        return "unverified"
    if not source:
        return "possible_recording" if row["minutes"] == RECORDING else "no_listing"
    delta = row["seconds"] - source["seconds"]
    if abs(delta) <= 5:
        return "matches"
    if row["minutes"] == RECORDING and delta >= 90 and 5100 <= row["seconds"] <= 8100:
        return "recording"
    return "mismatch"


def run_yt(args, timeout):
    cmd = [sys.executable, str(WORK/"yt-dlp"), "--ignore-config", "--no-cache-dir",
           "--no-progress", "--socket-timeout", "12", "--retries", "1",
           "--extractor-retries", "0", "--js-runtimes", "node"] + args
    p = subprocess.run(cmd, cwd=WORK, capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        msg = p.stderr.lower()
        if any(t in msg for t in ("sign in", "http error 429", "login required")):
            raise PermissionError("Authentication or rate limit")
        raise RuntimeError("Source unavailable")
    return p.stdout


def collect():
    data = run_yt(["--flat-playlist", "--simulate", "--skip-download",
                   "--playlist-end", "440", "--dump-json", CHANNEL], 150)
    return [json.loads(row) for row in data.splitlines() if row.strip()]


def probe_duration(path):
    p = subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
                        "-of","default=nw=1:nk=1",str(path)], capture_output=True,
                       timeout=30, check=True)
    seconds = float(p.stdout)
    if not math.isfinite(seconds):
        raise ValueError("Invalid duration")
    return seconds


def prepare(day, source, live):
    video = source["id"]
    target = "https://www.youtube.com/watch?v=" + video
    detail = json.loads(run_yt(["--simulate", "--skip-download", "--no-playlist",
                                "-f", "bestaudio", "--dump-single-json", target], 70))
    if (detail.get("id") != video or detail.get("availability") != "public"
            or str(detail.get("uploader_id","")).lower() != "@c14news"
            or detail.get("live_status") in ("is_live", "is_upcoming", "post_live")
            or not parse_listing(detail)
            or abs(int(detail["duration"]) - source["seconds"]) > 4):
        return "unverified_source"
    published = datetime.strptime(detail["upload_date"], "%Y%m%d").date()
    if not day <= published <= day + timedelta(days=2):
        return "unverified_source"
    if not live:
        return "ready_dry"
    # No cookies, proxy, client spoofing, remote components or credential fallback.
    raw = WORK / (video+".media")
    out = WORK / (video+".mp3")
    run_yt(["--no-playlist", "--abort-on-unavailable-fragments", "--max-filesize", "180M",
            "-f", "bestaudio", "-o", str(raw), target], 300)
    if raw.stat().st_size > MAX_BYTES or abs(probe_duration(raw)-source["seconds"]) > 4:
        return "unverified_source"
    subprocess.run(["ffmpeg","-nostdin","-v","error","-xerror","-protocol_whitelist","file",
                    "-i",str(raw),"-map","0:a:0","-vn","-ac","1","-ar","16000",
                    "-codec:a","libmp3lame","-b:a","64k","-map_metadata","-1",str(out)],
                   capture_output=True, check=True, timeout=270)
    if abs(probe_duration(out)-source["seconds"]) > 4 or not 1000000 < out.stat().st_size < 80000000:
        return "unverified_source"
    return "prepared"


def live_window():
    now = datetime.now(audit.IL)
    return (os.getenv("GITHUB_EVENT_NAME") == "schedule" and
            os.getenv("GITHUB_REF") == "refs/heads/main" and
            os.getenv("GITHUB_REPOSITORY") == "hanyna/yemot-news-bridge" and
            os.getenv("GITHUB_RUN_ATTEMPT") == "1" and 8 <= now.hour < 21)


def compare(rows):
    if os.getenv("YEMOT_API_KEY"):
        raise RuntimeError("Media step must not have line access")
    listing = collect()
    if not listing:
        raise RuntimeError("No public catalog")
    blocked = False
    plan = {}
    attempts = 0
    for stamp, row in rows.items():
        day = date.fromisoformat(stamp)
        source = match(listing, day)
        status = classify(row, source)
        if status == "recording" and 0 <= (datetime.now(audit.IL).date()-day).days <= 12:
            if blocked:
                status = "auth"
            elif attempts < 2:
                attempts += 1
                try:
                    status = prepare(day, source, live_window())
                except PermissionError:
                    blocked = True
                    status = "auth"
                except (RuntimeError, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
                    status = "unavailable"
        plan[stamp] = {"line": row, "source": source, "status": status}
    return plan
