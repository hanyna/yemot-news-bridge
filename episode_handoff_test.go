package main

import (
	"testing"
	"time"
)

func TestStalledSlot(t *testing.T) {
	start := time.Date(2026, 12, 28, 21, 0, 0, 0, time.FixedZone("IL", 7200))
	e := &podEpisode{id: c14EpisodeID(patriotsDefaultPlaylist, "2026-12-28"), ts: start.Unix(), base: 10136, state: podQueued}
	can := func(h time.Duration) bool {
		return canFillEpisode(e, start, start.Add(h*time.Hour), patriotsDefaultPlaylist, "3/3")
	}
	if can(1) || can(42) || !can(24) {
		t.Fatal("time window")
	}
	e.state = podDone
	if can(24) {
		t.Fatal("complete")
	}
	e.state = podQueued
	e.ts++
	if can(24) {
		t.Fatal("slot moved")
	}
	h := episodeHandoff{e.id, e.base, e.ts, 4857, "intro", e.ts + 9000}
	if !h.matches(e.id, e.base, e.ts) || h.matches("other", e.base, e.ts) || h.matches(e.id, e.base+2, e.ts) || h.matches(e.id, e.base, e.ts-1) {
		t.Fatal("wrong handoff")
	}
}
