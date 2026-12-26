package main

import (
	"regexp"
	"strings"
	"time"
)

// Only a separate date field qualifies. Never truncate a full (possibly old) year.
var shortEpisodeField = regexp.MustCompile(`^\d{1,2}\.\d{1,2}$`)

func shortEpisodeTitle(title, show string, day time.Time) (string, bool) {
	if !strings.Contains(title, show) || !c14IsFull(title) || reC14Date.MatchString(title) {
		return "", false
	}
	parts := strings.Split(title, "|")
	if len(parts) != 3 {
		return "", false
	}
	field := strings.TrimSpace(parts[1])
	if !shortEpisodeField.MatchString(field) {
		return "", false
	}
	v := strings.Split(field, ".")
	if strings.TrimPrefix(v[0], "0") != day.Format("2") || strings.TrimPrefix(v[1], "0") != day.Format("1") {
		return "", false
	}
	parts[1] = " " + day.Format("2.1.2006") + " "
	return strings.Join(parts, "|"), true
}

// Search alone never determines the year. It just triggers a channel lookup.
func hasShortDateHit(out, show, channel string, day time.Time) bool {
	for _, raw := range strings.Split(out, "\n") {
		f := strings.SplitN(strings.TrimSpace(raw), "|", 3)
		if len(f) != 3 || len(f[0]) != 11 {
			continue
		}
		ch, _ := decodeTitle(f[1])
		if channel != "" && !strings.Contains(strings.ToUpper(ch), strings.ToUpper(channel)) {
			continue
		}
		title, _ := decodeTitle(f[2])
		if _, ok := shortEpisodeTitle(title, show, day); ok {
			return true
		}
	}
	return false
}

// The official uploads tab is newest first. Require two nearby dated episodes
// of this show on opposite sides of the candidate. Reject ties, stale years,
// out-of-order dates and incomplete evidence. A later run can try again.
func verifiedShortDate(list []c14Video, show string, day time.Time) (c14Video, bool) {
	day = time.Date(day.Year(), day.Month(), day.Day(), 0, 0, 0, 0, day.Location())
	var newer, older time.Time
	var candidate c14Video
	for _, v := range list {
		if !strings.Contains(v.title, show) || !c14IsFull(v.title) {
			continue
		}
		if title, ok := shortEpisodeTitle(v.title, show, day); ok {
			if candidate.id != "" || len(v.id) != 11 {
				return c14Video{}, false
			}
			candidate = c14Video{id: v.id, title: title}
			continue
		}
		m := reC14Date.FindStringSubmatch(v.title)
		if m == nil {
			continue
		}
		date, err := time.ParseInLocation("2.1.2006", normDate(m), day.Location())
		if err != nil || date.Equal(day) {
			return c14Video{}, false
		}
		if candidate.id == "" {
			newer = date
		} else if older.IsZero() {
			older = date
		}
	}
	if candidate.id == "" || !newer.After(day) || !older.Before(day) ||
		newer.After(day.AddDate(0, 0, 3)) || older.Before(day.AddDate(0, 0, -3)) {
		return c14Video{}, false
	}
	return candidate, true
}
