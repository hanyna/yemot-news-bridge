"""Read only the index and announcements of extension 3/3, never audio.
A 93 minute intro matches the configured recording, but is not proof of its source.
Never log the API key, raw response, text, phone numbers or arbitrary filenames.
"""
import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

IL = ZoneInfo("Asia/Jerusalem")
FEED = "c14://playlist/PL8E54R76rowCcCOn_HQf36o1RF3_oD3z4"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def read_text(name):
    if name != "podcast.txt" and not re.fullmatch(r"[0-9]{5}\.tts", name):
        raise ValueError("Unexpected file")
    key = os.environ["YEMOT_API_KEY"].strip()
    if not key:
        raise ValueError("Missing API key")
    req = urllib.request.Request(
        "https://www.call2all.co.il/ym/api/GetTextFile",
        data=urllib.parse.urlencode({"what": "ivr2:/3/3/" + name}).encode(),
        headers={"Authorization": key},
    )
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=12) as resp:
        data = json.loads(resp.read(256 * 1024))
    if data.get("responseStatus") != "OK" or not isinstance(data.get("contents"), str):
        raise ValueError("Read failed")
    return data["contents"]


def minutes(text):
    match = re.search(r", באורך (שעה|שעתיים)(?: ו (דקה|[0-9]{1,2} דקות))?\.?\s*$", text)
    if match:
        part = match[2]
        extra = 0 if not part else (1 if part == "דקה" else int(part.split()[0]))
        if extra < 60:
            return (60 if match[1] == "שעה" else 120) + extra
    match = re.search(r", באורך ([0-9]{1,2}) דקות\.?\s*$", text)
    if match and 0 < int(match[1]) < 60:
        return int(match[1])
    return None


def inspect_line():
    index = read_text("podcast.txt")
    if not any(row.partition("?")[0] == "feed=" + FEED for row in index.splitlines()):
        raise ValueError("Unexpected feed")
    episodes = []
    for row in index.splitlines():
        m = re.fullmatch(r"p\s+[a-f0-9]{16}\s+([0-9]{1,5})\s+([0-9]{10})\s+([0-9]+)", row.strip())
        if m:
            episodes.append((int(m[2]), int(m[1]), int(m[3])))
    rows = []
    for ts, base, state in sorted(episodes, reverse=True)[:7]:
        day = datetime.fromtimestamp(ts, IL).date().isoformat()
        if state != 3:
            rows.append(f"{day}: pending")
            continue
        try:
            length = minutes(read_text(f"{base + 1:05d}.tts"))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            length = None
        rows.append(f"{day}: intro_minutes={length if length else 'unknown'}")
    return rows


if __name__ == "__main__":
    try:
        result = inspect_line()
    except Exception:
        raise SystemExit("Unable to read the expected episode index; no changes made.") from None
    if not result:
        raise SystemExit("No dated episodes available for comparison.")
    print("Announcement metadata only; no audio checked.")
    print("\n".join(result))
