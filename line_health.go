package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"net"
	"net/url"
	"os"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

// Only enumerated values go into the public report. No URLs, payloads or job IDs.
var healthLabels = map[string]string{
	"header": "אומת לפי כותרת הקובץ", "absent": "השירות אישר שהקובץ חסר",
	"timing": "תזמון שמע", "pts": "חסרה חותמת זמן", "recovered": "שוחזר לפי זמנים סמוכים",
	"clock": "רצף זמנים חריג", "transport": "קטע שמע פגום",
	"access": "הרשאות", "download": "הורדה", "convert": "המרת שמע",
	"local": "בדיקת קובץ מקומי", "upload": "העלאה", "remote": "בדיקת הקובץ בקו",
	"denied": "גישה נדחתה", "auth": "אימות נכשל", "limit": "מגבלת בקשות",
	"timeout": "תום זמן ההמתנה", "network": "תקלה ברשת", "server": "שגיאת שירות",
	"missing": "קובץ לא נמצא", "invalid": "נתוני הקובץ אינם תקינים",
	"length": "משך שונה מהצפוי", "other": "סיבה לא מזוהה", "ok": "תקין",
	"retry": "ניסיון חוזר מתוכנן", "final": "כשל לאחר מיצוי ניסיונות",
	"skip": "דילוג ללא ניסיון נוסף", "queued": "ממתין לסבב נוסף",
	"verified": "אומת", "unknown": "לא ניתן לאמת", "accepted": "העלאה אושרה",
}

func healthReason(err error) string {
	if err == nil {
		return "ok"
	}
	var ne net.Error
	if errors.As(err, &ne) && ne.Timeout() {
		return "timeout"
	}
	s := strings.ToLower(err.Error())
	for _, item := range []struct {
		key   string
		words []string
	}{
		{"pts", []string{"חסרה חותמת זמן", "לא זוהה תזמון קול"}},
		{"clock", []string{"שינוי חריג בשעון"}},
		{"transport", []string{"קטע שידור קטוע", "חבילת שידור פגומה"}},
		{"auth", []string{"unauthorized", "http 401", "סטטוס 401", "invalid token"}},
		{"denied", []string{"acl", "forbidden", "http 403", "סטטוס 403"}},
		{"limit", []string{"http 429", "סטטוס 429", "too many requests"}},
		{"missing", []string{"http 404", "סטטוס 404", "not found"}},
		{"timeout", []string{"timeout", "deadline exceeded", "לא הסתיימה בזמן"}},
		{"network", []string{"connection reset", "connection refused", "no such host"}},
		{"server", []string{"http 5", "סטטוס 5"}},
		{"invalid", []string{"אין קול", "יצא ריק", "לא תקין", "חריג", "קטוע", "invalid data"}},
	} {
		for _, word := range item.words {
			if strings.Contains(s, word) {
				return item.key
			}
		}
	}
	if errors.As(err, &ne) {
		return "network"
	}
	return "other"
}

// One reporting window ends at 08:00 local time, even across DST transitions.
func healthDay(t time.Time) string {
	if t.Hour() >= 8 {
		t = t.AddDate(0, 0, 1)
	}
	return t.Format("2006-01-02")
}

func (r *statusReport) healthEvent(stage, reason, result string) {
	if r == nil || healthLabels[stage] == "" || healthLabels[reason] == "" || healthLabels[result] == "" {
		return
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	day := healthDay(time.Now().In(r.loc))
	if r.health == nil {
		r.health = map[string]map[string]int{}
	}
	if r.health[day] == nil {
		r.health[day] = map[string]int{}
	}
	r.health[day][stage+"/"+reason+"/"+result]++
}

// Caller holds r.mu.
func (r *statusReport) renderHealth(out *strings.Builder) {
	if len(r.health) == 0 && r.verifying == 0 {
		return
	}
	fmt.Fprintf(out, "### בדיקות שמע בהפעלה הנוכחית\n\nממתינים לאימות בקו — %d\n\n", r.verifying)
	totals := map[string]int{}
	for _, counts := range r.health {
		for k, count := range counts {
			totals[k] += count
		}
	}
	var keys []string
	for k := range totals {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	out.WriteString("| שלב | אבחנה | תוצאה | מספר אירועים |\n|---|---|---|---|\n")
	for _, k := range keys {
		a := strings.Split(k, "/")
		fmt.Fprintf(out, "| %s | %s | %s | %d |\n", healthLabels[a[0]], healthLabels[a[1]], healthLabels[a[2]], totals[k])
	}
	out.WriteString("\n")
}

type lineProbe struct {
	target  audioTarget
	seconds int
	tries   int
}

func (r *statusReport) trackUpload(y *yemot, target audioTarget, seconds int) {
	if r == nil {
		return
	}
	r.healthEvent("upload", "ok", "accepted")
	r.mu.Lock()
	if r.probes == nil {
		r.probes = make(chan lineProbe, 256)
		go r.verifyLoop(y, r.probes)
	}
	select {
	case r.probes <- lineProbe{target: target, seconds: seconds}:
		r.verifying++
		r.mu.Unlock()
	default:
		r.mu.Unlock()
		r.healthEvent("remote", "limit", "unknown")
	}
}

type lineFile struct {
	Name     string      `json:"name"`
	Duration json.Number `json:"duration"`
	Size     json.Number `json:"size"`
}

func (y *yemot) lineFiles(ext string) (map[string]lineFile, error) {
	body, _, err := y.post("GetIVR2Dir", url.Values{"path": {"ivr2:/" + ext}})
	if err != nil {
		return nil, err
	}
	var list struct {
		Files []json.RawMessage `json:"files"`
	}
	if err := json.Unmarshal(body, &list); err != nil || list.Files == nil {
		return nil, errors.New("invalid data")
	}
	files := map[string]lineFile{}
	for _, raw := range list.Files {
		var f lineFile
		if err := json.Unmarshal(raw, &f); err != nil {
			if f.Name == "" {
				continue
			}
			f.Size = ""
		}
		files[strings.ToLower(f.Name)] = f
	}
	return files, nil
}

func checkLineFile(files map[string]lineFile, item lineProbe) string {
	f, found := files[strings.ToLower(audioFile(item.target.base))]
	if !found {
		return "missing"
	}
	secs, err := f.Duration.Float64()
	size, sizeErr := strconv.ParseInt(f.Size.String(), 10, 64)
	if err != nil || sizeErr != nil {
		return "other"
	}
	if secs <= 0 || size <= 44 || math.Abs(float64(size)-secs*16000) > 4096 {
		return "invalid"
	}
	if item.seconds > 0 && math.Abs(secs-float64(item.seconds)) > 3 {
		return "length"
	}
	return "ok"
}

// Batch metadata reads in the background. Never retry an upload on a read failure.
func (r *statusReport) verifyBatch(y *yemot, items []lineProbe) []lineProbe {
	groups := map[string][]lineProbe{}
	for _, item := range items {
		groups[item.target.ext] = append(groups[item.target.ext], item)
	}
	var pending []lineProbe
	for ext, batch := range groups {
		files, err := y.lineFiles(ext)
		for _, item := range batch {
			reason, state := healthReason(err), "verified"
			if err == nil {
				reason = checkLineFile(files, item)
			}
			if reason != "ok" {
				item.tries++
				if item.tries < 3 {
					pending = append(pending, item)
					continue
				}
				state = "unknown"
				if err == nil && reason == "missing" {
					reason, state = y.probeWAV(item)
				} else if err == nil && reason != "other" {
					state = "final"
				}
			}
			r.healthEvent("remote", reason, state)
			r.mu.Lock()
			r.verifying--
			r.mu.Unlock()
		}
	}
	return pending
}

func (r *statusReport) verifyLoop(y *yemot, queue <-chan lineProbe) {
	tick := time.NewTicker(45 * time.Second)
	defer tick.Stop()
	var items []lineProbe
	for {
		select {
		case item := <-queue:
			items = append(items, item)
		case <-tick.C:
			items = r.verifyBatch(y, items)
		}
	}
}

var privateLineData = regexp.MustCompile(`(?i)https?://\S+|(?:authorization|token|password|api[_-]?key)["' ]*[:=]\s*(?:bearer\s+)?[^\s,;]+|\b\d{9,}\b`)

func scrubLine(line, token string) string {
	for _, secret := range []string{token, os.Getenv("YEMOT_API_KEY"), os.Getenv("YEMOT_SMS_TOKEN"), os.Getenv("SMS_TO"), os.Getenv("GEMINI_API_KEY")} {
		if secret != "" {
			line = strings.ReplaceAll(line, secret, "***")
		}
	}
	return privateLineData.ReplaceAllString(line, "[מוסתר]")
}
