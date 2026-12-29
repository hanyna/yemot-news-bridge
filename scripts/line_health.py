"""Aggregate only typed counters from the line monitor. Never copy raw log text."""
import json
import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

IL = ZoneInfo("Asia/Jerusalem")
STAGES = dict(timing="תזמון שמע", access="הרשאות", download="הורדה", convert="המרת שמע",
              local="בדיקה מקומית", upload="העלאה", remote="אימות בקו")
REASONS = dict(header="אומת לפי כותרת הקובץ", absent="השירות אישר שהקובץ חסר",
               unlisted="לא הופיע ברשימה הישנה", pts="חסרה חותמת זמן", clock="רצף זמנים חריג", transport="קטע שמע פגום",
               denied="גישה נדחתה", auth="אימות נכשל", limit="מגבלת בקשות",
               timeout="תום זמן ההמתנה", network="חיבור לרשת", server="שגיאת שירות",
               missing="קובץ לא נמצא", invalid="נתונים לא תקינים",
               length="משך שונה מהצפוי", other="סיבה לא מזוהה", ok="תקין")
OUTCOMES = dict(recovered="שוחזר לפי זמנים סמוכים", retry="ניסיון חוזר מתוכנן", final="כשל לאחר מיצוי הניסיונות",
                skip="דילוג", queued="ממתין לסבב נוסף", verified="אומת",
                unknown="לא ניתן לאמת", accepted="העלאה אושרה")
META = re.compile(r"^<!-- line-status (\{.*?\}) -->")


def parse_report(row):
    if not isinstance(row, dict) or (row.get("user") or {}).get("login") != "github-actions[bot]":
        return None
    match = META.match(row.get("body") or "")
    if not match:
        return None
    try:
        record = json.loads(match.group(1))
        run = record["run"]
        if not isinstance(run, str) or not re.fullmatch(r"[0-9]{1,20}", run):
            return None
        updated = datetime.fromisoformat(record["updated"].replace("Z", "+00:00"))
        if not updated.tzinfo:
            return None
        return run, updated, record
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def collect(rows, now):
    local = now.astimezone(IL)
    end = local.replace(hour=8, minute=0, second=0, microsecond=0)
    if end > local:
        end -= timedelta(days=1)
    start = end - timedelta(days=1)
    unique = {}
    for row in rows:
        parsed = parse_report(row)
        if parsed is None:
            continue
        run, updated, record = parsed
        if updated < start or updated > now + timedelta(minutes=2):
            continue
        if run not in unique or updated > unique[run][0]:
            unique[run] = (updated, record)
    counts = Counter()
    key = end.date().isoformat()
    for updated, record in unique.values():
        health = record.get("health")
        daily = health.get(key) if isinstance(health, dict) else None
        if not isinstance(daily, dict):
            continue
        for code, n in daily.items():
            parts = code.split("/")
            if len(parts) != 3 or type(n) != int or not 1 <= n <= 1000000:
                continue
            stage, reason, outcome = parts
            # Old monitors inferred absence solely from a partial directory.
            if (stage, reason, outcome) == ("remote", "missing", "final"):
                reason, outcome = "unlisted", "unknown"
            if stage in STAGES and reason in REASONS and outcome in OUTCOMES:
                counts[stage, reason, outcome] += n
    return start, end, counts


def summarize(rows, now, incomplete=False):
    start, end, counts = collect(rows, now)
    current = parse_report(rows[0]) if rows else None
    report = ["## דוח יומי של מערכת הקו", "",
              f"{start:%d.%m.%Y %H:%M} עד {end:%d.%m.%Y %H:%M} לפי שעון ישראל", ""]
    if incomplete:
        report.append("⚠️ חלק מסיכומי הריצות לא התקבלו. הנתונים חלקיים.")
    if current is None or now - current[1] > timedelta(minutes=30):
        report.append("⚠️ אין דוח מצב עדכני בחצי השעה האחרונה.")
    else:
        report.append(f"עדכון אחרון בשעה {current[1].astimezone(IL):%H:%M}.")
        cycles = current[2].get("cycles")
        failed = current[2].get("failed_cycles")
        if type(cycles) == int and type(failed) == int and 0 <= failed <= cycles:
            report.append(f"בבדיקת המצב האחרונה נרשמו {cycles} סבבים בריצה הנוכחית, מהם {failed} נכשלו.")
        waiting = current[2].get("verifying")
        if type(waiting) == int and waiting > 0:
            report.append(f"כרגע ממתינים לאימות {waiting} קבצים.")
    if not counts:
        report.extend(["", "אין נתוני בדיקה לחלון הזה. אין להסיק מכך שכל ההעלאות הצליחו."])
    else:
        report.extend(["", "| שלב | אבחנה | תוצאה | אירועים |", "|---|---|---|---|"])
        for (stage, reason, outcome), n in sorted(counts.items()):
            report.append(f"| {STAGES[stage]} | {REASONS[reason]} | {OUTCOMES[outcome]} | {n} |")
        report.extend(["", "הספירה היא לפי אירועים. קובץ אחד עשוי להירשם בכמה שלבים.",
                       "אישור העלאה ואימות בקו נספרים בנפרד. אימות בודק גודל ומשך."])
    failures = Counter()
    for (stage, reason, outcome), n in counts.items():
        if outcome == "final":
            failures[stage, reason] += n
    alert = ""
    if failures:
        stage, reason = failures.most_common(1)[0][0]
        alert = f"כשלי שמע סופיים בקו — {sum(failures.values())}. השכיח ביותר — {STAGES[stage]}, {REASONS[reason]}."
    return "\n".join(report) + "\n", alert


def daily_report(issue, now, gh, repo):
    rows = [issue]
    partial = False
    if issue and type(issue.get("number")) == int:
        since = (now.astimezone(timezone.utc) - timedelta(hours=50)).strftime("%Y-%m-%dT%H:%M:%SZ")
        prefix = f"/repos/{repo}/issues/{issue['number']}/comments"
        try:
            for page in range(1, 6):
                history = gh(f"{prefix}?since={since}&per_page=100&page={page}")
                if not isinstance(history, list):
                    raise ValueError("Invalid history")
                rows.extend(history)
                if len(history) < 100:
                    break
            else:
                partial = True
        except (OSError, ValueError):
            partial = True
    summary, alert = summarize(rows, now, partial)
    path = os.getenv("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as stream:
            stream.write(summary)
    print(summary)
    return alert


def first_schedule_today(gh, repo, now):
    """The scheduled job is serialized. Only the first run may call the SMS API."""
    if os.getenv("GITHUB_RUN_ATTEMPT") != "1":
        return False
    run = os.getenv("GITHUB_RUN_ID", "")
    if not run.isdecimal():
        return False
    try:
        current = gh(f"/repos/{repo}/actions/runs/{run}")
        workflow = int(current["workflow_id"])
        day = now.astimezone(IL).date()
        if datetime.fromisoformat(current["created_at"].replace("Z", "+00:00")).astimezone(IL).date() != day:
            return False
        prior = gh(f"/repos/{repo}/actions/workflows/{workflow}/runs?event=schedule&per_page=100")
        for row in prior["workflow_runs"]:
            date = datetime.fromisoformat(row["created_at"].replace("Z", "+00:00")).astimezone(IL).date()
            if date == day and int(row["id"]) < int(run):
                return False
        return True
    except (ValueError, OSError, KeyError, TypeError, AttributeError):
        print("לא ניתן לאמת אם הופעלה היום בדיקת בוקר קודמת. השליחה נעצרה למניעת כפילות.")
        return False


if __name__ == "__main__":
    # Manual/read-only preview. This entry point never calls the SMS gateway.
    from daily_check import api, REPO, STATUS_TITLE

    def read_only(path):
        return api("GET", path)

    issue = read_only(f"/repos/{REPO}/issues/1")
    if issue.get("title") != STATUS_TITLE or not parse_report(issue):
        raise RuntimeError("לא נמצא דוח מצב תקין")
    daily_report(issue, datetime.now(timezone.utc), read_only, REPO)
    print("HEALTH read-only preview complete")
