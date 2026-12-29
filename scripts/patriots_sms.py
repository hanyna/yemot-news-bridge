#!/usr/bin/env python3
"""התראת SMS יומית — "הפטריוטים לא עלו". רצה ב-GitHub Actions (patriots-sms.yml).

קוראת את ה-Issue "מצב הקו — דוח אוטומטי" (status.go מעדכן אותו), מוציאה את
meta.patriots, ושולחת SMS דרך ימות המשיח (SendSms) — רק אם משהו לא תקין:
  - failed > 0             — ההחלפה בגרסה המוכנה נכשלה בפרק אחד או יותר.
  - last_run ישן מ-26 שעות  — כלי הפטריוטים (ה-VM) לא רץ.
  - אין דוח מצב / אין נתוני פטריוטים — אי אפשר לאמת שהפטריוטים עלו.
הבדיקה העצמאית מוסיפה פערי אורך לאותה הודעה ומסירה כשלים שתוקנו בפועל.

השדות done / last_replaced מתאפסים בכל ריצה של הכלי, ולכן במצב תקין הם 0/ריק —
אסור להסתמך עליהם כדי לקבוע "עלה/לא עלה". לכן הבדיקה נשענת על failed ועל last_run.

בדיקה מתוזמנת ב־08:17 בישראל אחרי ניסיון הבוקר. התאריכים נלקחים רק ממפת השגיאות.
היעדר דוח עדכני אינו ראיה לכישלון ההחלפה.

סודות (Secrets, ב-Settings ← Secrets and variables ← Actions):
  YEMOT_API_KEY   — מפתח ה-API של ימות (אותו אחד של הגשר/המבזק).
  SMS_TO          — מספר/מספרי היעד (מופרדים בפסיק). חובה — בלי זה לא נשלח SMS.
  SMS_FROM        — אופציונלי: שם/מספר השולח, אם מוגדר ומאושר בחשבון ימות.
  YEMOT_SMS_TOKEN — אופציונלי: "מספר-מערכת:סיסמה", אם למפתח ה-API אין הרשאת SMS.

הרצה ידנית (workflow_dispatch) עם test=1 — שולחת SMS בדיקה מיד, בלי קשר למצב.
"""
import json
import line_health
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

API = os.environ.get("GITHUB_API_URL", "https://api.github.com")
REPO = os.environ.get("GITHUB_REPOSITORY", "hanyna/yemot-news-bridge")
GH_TOKEN = os.environ.get("GITHUB_TOKEN", "")
STATUS_TITLE = "מצב הקו — דוח אוטומטי"

YM_BASE = "https://www.call2all.co.il/ym/api/"
YM_KEY = os.environ.get("YEMOT_API_KEY", "").strip()
YM_SMS_TOKEN = os.environ.get("YEMOT_SMS_TOKEN", "").strip()
SMS_TO = os.environ.get("SMS_TO", "").strip()
SMS_FROM = os.environ.get("SMS_FROM", "").strip()

STALE_PATRIOTS = timedelta(hours=26)  # כלי הפטריוטים רץ פעמיים ביום — 26ש' = פספוס ודאי

try:
    from zoneinfo import ZoneInfo
    IL = ZoneInfo("Asia/Jerusalem")
except Exception:  # noqa: BLE001
    IL = timezone(timedelta(hours=2))

META = re.compile(r"<!-- line-status (\{.*?\}) -->")


def gh(path):
    req = urllib.request.Request(API + path, method="GET")
    req.add_header("Authorization", "Bearer " + GH_TOKEN)
    req.add_header("Accept", "application/vnd.github+json")
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310
        return json.loads(r.read())


def parse_time(s):
    try:
        parsed = datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
        return parsed if parsed and parsed.tzinfo else None
    except (ValueError, AttributeError, TypeError):
        return None


def il(dt):
    return dt.astimezone(IL).strftime("%d.%m %H:%M") if dt else "—"


def mask(s):
    for sec in (SMS_TO, YM_KEY, YM_SMS_TOKEN):
        if sec:
            s = s.replace(sec, "***")
    return s


def status_issue():
    """ה-Issue של מצב הקו — קודם מנסים #1 (שם הוא נמצא), אחרת מחפשים לפי הכותרת."""
    try:
        one = gh(f"/repos/{REPO}/issues/1")
        if one.get("title") == STATUS_TITLE and "pull_request" not in one:
            return one
    except urllib.error.HTTPError:
        pass
    for i in gh(f"/repos/{REPO}/issues?state=open&per_page=100"):
        if i.get("title") == STATUS_TITLE and "pull_request" not in i:
            return i
    return None


def meta_of(issue):
    m = META.search((issue or {}).get("body") or "")
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except ValueError:
        return None


def send_sms(message):
    if not SMS_TO:
        print("אין SMS_TO (מספר יעד) — לא נשלח SMS. הוסיפו Secret בשם SMS_TO.")
        return False, "no SMS_TO"
    if not (YM_KEY or YM_SMS_TOKEN):
        print("אין YEMOT_API_KEY / YEMOT_SMS_TOKEN — לא נשלח SMS.")
        return False, "no key"
    form = {"phones": SMS_TO, "message": message}
    if SMS_FROM:
        form["from"] = SMS_FROM
    if YM_SMS_TOKEN:
        form["token"] = YM_SMS_TOKEN
    data = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(YM_BASE + "SendSms", data=data, method="POST")  # noqa: S310
    req.add_header("Content-Type", "application/x-www-form-urlencoded; charset=utf-8")
    if not YM_SMS_TOKEN:
        req.add_header("Authorization", YM_KEY)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:  # noqa: S310
            body = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace") or f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001
        print("שגיאת רשת בשליחת SMS", type(e).__name__)
        return False, str(e)

    try:
        resp = json.loads(body)
        ok = str(resp.get("responseStatus", "")).upper() == "OK"
    except ValueError:
        ok = False
    return ok, body


def failure_message(failed, errors):
    # "found" includes successful episodes. Never report these as failures.
    dates = []
    if isinstance(errors, dict) and len(errors) == failed:
        try:
            dates = [datetime.strptime(day, "%Y-%m-%d").strftime("%d.%m")
                     for day in sorted(errors, reverse=True)]
        except (ValueError, TypeError):
            dates = []
    tail = ""
    if dates:
        tail = " (" + ", ".join(dates[:3]) + (" ועוד" if len(dates) > 3 else "") + ")"
    count = "פרק אחד" if failed == 1 else f"{failed} פרקים"
    return f"החלפת {count} בגרסה המלאה נכשלה בניסיון האחרון{tail}."


def reconciliation_dates(name):
    days = set()
    for value in os.getenv(name, "").split(","):
        try:
            days.add(datetime.strptime(value, "%Y-%m-%d").date().isoformat())
        except ValueError:
            pass
    return days


def display_dates(days):
    return ", ".join(datetime.strptime(d, "%Y-%m-%d").strftime("%d.%m")
                     for d in sorted(days, reverse=True)[:7])


def main():
    test = os.environ.get("SMS_TEST", "").strip().lower() in ("1", "true", "yes", "on")
    if test:
        ok, _ = send_sms("בדיקת התראת הפטריוטים — ההתראה מוגדרת ועובדת. (הודעת בדיקה)")
        print("בדיקה:", "נשלח" if ok else "נכשל")
        sys.exit(0 if ok else 1)

    now = datetime.now(timezone.utc)
    local = now.astimezone(IL)
    scheduled = os.getenv("GITHUB_EVENT_NAME") == "schedule"
    if scheduled and not 8 <= local.hour < 23:
        print("מחוץ לחלון הבדיקה היומי — לא נשלח SMS.")
        return
    pending = reconciliation_dates("PATRIOTS_PENDING") if scheduled else set()
    restored = reconciliation_dates("PATRIOTS_RESTORED") if scheduled else set()
    review = reconciliation_dates("PATRIOTS_REVIEW") if scheduled else set()
    try:
        issue = status_issue()
    except (OSError, ValueError):
        issue = None
    meta = meta_of(issue)
    health_alert = ""
    if scheduled and os.getenv("LINE_HEALTH") == "1":
        health_alert = line_health.daily_report(issue, now, gh, REPO)
    reasons = []
    p = (meta or {}).get("patriots")
    if review:
        reasons.append("לא ניתן לאמת שהפרק המלא זמין בקו בתאריכים " + display_dates(review) + ".")
    if pending:
        reasons.append("כנראה נשארה הקלטה במקום הגרסה המלאה: " + display_dates(pending) + ".")
    if issue is None:
        reasons.append("אין דוח מצב של הקו — אי אפשר לאמת את ההעלאה.")
    elif not isinstance(p, dict) or not p:
        reasons.append("אין נתוני פטריוטים בדוח — אי אפשר לאמת את ההעלאה.")
    else:
        last_run = parse_time(p.get("last_run"))
        morning = local.replace(hour=6, minute=30, second=0, microsecond=0)
        if last_run is None or last_run > now + timedelta(minutes=5):
            reasons.append("בדוח חסר זמן ריצה תקין.")
        elif now - last_run > STALE_PATRIOTS:
            reasons.append(f"אין דוח ריצה עדכני מאז {il(last_run)}.")
        elif scheduled and last_run < morning:
            reasons.append("טרם התקבל דוח מניסיון הבוקר. מצב ההחלפה אינו ידוע.")
        elif not p.get("version"):
            print("דוח ישן ללא גרסת שרת — לא ניתן לאמת החלפה, אין התראת כשל על סמך דוח זה.")
        else:
            failed = p.get("failed")
            if type(failed) is not int or failed < 0:
                reasons.append("דוח ההחלפה אינו תקין.")
            elif failed:
                errors = p.get("errors")
                if isinstance(errors, dict) and len(errors) == failed:
                    remaining = set(errors) - restored - pending - review
                    if remaining:
                        reasons.append(failure_message(len(remaining), {k: "" for k in remaining}))
                elif not pending and not review:
                    reasons.append(failure_message(failed, errors))
            else:
                print("בדוח הריצה לא נרשם כשל בהחלפה.")
    if not reasons and not health_alert:
        print("אין התראה לשליחה.")
        return

    msg = "הקו — עדכון הפטריוטים: " + " ".join(reasons) + " בדקו את דוח מצב הקו."
    if health_alert:
        msg = (msg + " " if reasons else "") + health_alert
    if os.getenv("LINE_HEALTH") == "1":
        if not scheduled or not line_health.first_schedule_today(gh, REPO, now):
            print("הבדיקה הסתיימה ללא שליחה נוספת.")
            return
    print("סיבות להתראה:", msg)
    ok, _ = send_sms(msg)
    if not ok:
        print("לא התקבל אישור שליחה. לא יישלח מסרון נוסף אוטומטית היום.", file=sys.stderr)
        sys.exit(1)
    print("נשלח SMS.")


if __name__ == "__main__":
    main()
