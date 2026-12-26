package main

import (
	"strings"
	"testing"
	"time"
)

func TestShortDateChannelEvidence(t *testing.T) {
	when := time.Date(2026, 12, 22, 21, 0, 0, 0, time.UTC)
	show := "הפטריוטים"
	episode := func(id, date string) c14Video {
		return c14Video{id: id, title: show + " עם ינון מגל | " + date + " | התוכנית המלאה"}
	}
	old := episode("EXz_HAjJtTk", "21.12.2026")
	target := episode("BVnV6NnbgFY", "22.12")
	next := episode("lgeYBYtqzn0", "23.12.2026")
	line := target.id + "|C14|" + target.title
	if !hasShortDateHit(line, show, "C14", when) || hasShortDateHit(line, show, "other", when) {
		t.Fatal("short date search must respect the channel")
	}
	got, ok := verifiedShortDate([]c14Video{next, target, old}, show, when)
	if !ok || got.id != target.id || !strings.Contains(got.title, "22.12.2026") {
		t.Fatalf("unexpected match: %+v, %v", got, ok)
	}
	if c14ShowName(got.title) != "הפטריוטים עם ינון מגל" {
		t.Fatal("unexpected announcement title")
	}
	for _, list := range [][]c14Video{
		{old, target, next}, {next, target}, {target, old},
		{next, target, target, old}, {next, episode(target.id, "22.12.2020"), old},
		{next, target, episode(old.id, "21.12.2025")},
		{next, target, episode(old.id, "15.12.2026")},
		{next, episode(target.id, "22.12.26"), old},
		{next, episode(target.id, "22.11"), old},
		{next, target, episode(old.id, "22.12.2026")},
	} {
		if _, ok := verifiedShortDate(list, show, when); ok {
			t.Fatalf("unsafe match: %+v", list)
		}
	}
}

func TestShortDateLeadingZeros(t *testing.T) {
	d := time.Date(2026, 1, 5, 0, 0, 0, 0, time.UTC)
	got, ok := shortEpisodeTitle("הפטריוטים | 05.01 | התכנית המלאה", "הפטריוטים", d)
	if !ok || !strings.Contains(got, "5.1.2026") {
		t.Fatal(got)
	}
}
