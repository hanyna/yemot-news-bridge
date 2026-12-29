package main

import (
	"strings"
	"testing"
	"time"
)

func TestFullSourceSeconds(t *testing.T) {
	d := time.Date(2026, 12, 28, 21, 0, 0, 0, time.UTC)
	id := "gz4Z7JAAEdk"
	s := id + "|UCKEImtWikw9usC1pl_9m1nQ|4857|הפטריוטים עם ינון מגל | 28.12.2026 | התוכנית המלאה"
	if sourceSeconds(s, id, d) != 4857 {
		t.Fatal("expected program")
	}
	for _, bad := range []string{"", s[1:], strings.Replace(s, "UCK", "XYZ", 1), strings.Replace(s, "4857", "67", 1), strings.Replace(s, "28.12", "29.12", 1), strings.Replace(s, "התוכנית המלאה", "קטע", 1)} {
		if sourceSeconds(bad, id, d) != 0 {
			t.Fatal("incorrect program")
		}
	}
}
