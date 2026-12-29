package main

import (
	"fmt"
	"io"
)

// השרת מקבל בקשה כל ארבע שניות, אך מחזיר גם את תחילת הקטע הבא.
// בשידור ב-26.12 קיבלנו 236 יחידות קול לבקשה, בהפרש 187 או 188 יחידות.
// שומרים יחידה שלמה פעם אחת, כולל כאשר החפיפה חוצה קבוצת הורדות.
const (
	dvrPacket = 188
	dvrClock  = 90000
	dvrWrap   = int64(1) << 33
)

type dvrJoin struct {
	started bool
	origin  int64
	last    int64
	pid     int
	cc      byte
	skipped int
}

func dvrAudioPTS(p []byte) (int64, bool) {
	if len(p) != dvrPacket || p[0] != 0x47 || p[1]&0x40 == 0 || p[3]&0x10 == 0 {
		return 0, false
	}
	i := 4
	if p[3]&0x20 != 0 {
		i += 1 + int(p[4])
	}
	if i+14 > len(p) || p[i] != 0 || p[i+1] != 0 || p[i+2] != 1 ||
		p[i+3]&0xe0 != 0xc0 || p[i+7]&0x80 == 0 || p[i+8] < 5 {
		return 0, false
	}
	t := p[i+9 : i+14]
	if t[0]&t[2]&t[4]&1 == 0 || t[0]&0x20 == 0 {
		return 0, false
	}
	return int64(t[0]>>1&7)<<30 | int64(t[1])<<22 | int64(t[2]>>1)<<15 |
		int64(t[3])<<7 | int64(t[4]>>1), true
}

// offset ו-end בשעון 90kHz ביחס לתחילת ההקלטה, כולל קטעים חסרים.
// הקלטה קצרה משמעותית ממחזור השעון. חיסור מודולרי מטפל בגלישה באמצע התוכנית.
func (s *dvrJoin) appendTo(w io.Writer, buf []byte, offset, end int64) error {
	if len(buf) == 0 || len(buf)%dvrPacket != 0 {
		return fmt.Errorf("קטע שידור קטוע")
	}
	found, keep := false, false
	previous, step := int64(-1), int64(0)
	recovered := 0
	n := 0
	for i := 0; i < len(buf); i += dvrPacket {
		p := buf[i : i+dvrPacket]
		if p[0] != 0x47 || p[1]&0x80 != 0 {
			return fmt.Errorf("חבילת שידור פגומה")
		}
		pid := int(p[1]&31)<<8 | int(p[2])
		pts, audio := dvrAudioPTS(p)
		if !audio && p[1]&0x40 != 0 {
			pts, audio = splitAudioPTS(buf[i:])
		}
		if !audio && s.started && pid == s.pid && p[1]&0x40 != 0 && recovered == 0 {
			pts, audio = inferAudioTime(buf[i:], pid, previous, step)
			if audio {
				recovered++
			}
		}
		if audio {
			if previous >= 0 {
				step = (pts - previous) & (dvrWrap - 1)
			}
			previous = pts
			if !s.started {
				s.started, s.origin, s.last, s.pid = true, pts-offset, -1, pid
			}
			ts := ((pts - s.origin + dvrWrap/2) & (dvrWrap - 1)) - dvrWrap/2
			if pid != s.pid || (!found && (ts < offset-dvrClock || ts > offset+dvrClock)) {
				return fmt.Errorf("שינוי חריג בשעון השידור")
			}
			found = true
			keep = ts > s.last && ts < end
			if keep {
				s.last = ts
			} else {
				s.skipped++
			}
		}
		if s.started && pid == s.pid {
			if p[1]&0x40 != 0 && !audio {
				return fmt.Errorf("חסרה חותמת זמן בקול")
			}
			if !keep {
				continue
			}
			// מונה הרצף של ערוץ הקול חייב להישאר רציף גם אחרי הסרת החפיפה.
			if p[3]&0x10 != 0 {
				s.cc++
			}
			p[3] = p[3]&0xf0 | s.cc&15
		}
		n += copy(buf[n:], p)
	}
	if !found {
		return fmt.Errorf("לא זוהה תזמון קול בקטע השידור")
	}
	if recovered > 0 {
		lineStatus.healthEvent("timing", "pts", "recovered")
	}
	_, err := w.Write(buf[:n])
	return err
}

func checkDVRLength(src string, seconds int) error {
	var start, end int64
	_, err := fmt.Sscanf(src, "c14dvr:%d:%d", &start, &end)
	expected := int(end - start)
	// מרווח לקידוד ולשגיאת עיגול. בליקוי גדול משאירים את הקובץ הקיים.
	if err != nil || seconds <= 0 || seconds < expected-6 || seconds > expected+2 {
		return &retryLaterError{fmt.Errorf("אורך הקלטה חריג: נמדדו %d שניות, ציפינו ל-%d", seconds, expected)}
	}
	return nil
}
