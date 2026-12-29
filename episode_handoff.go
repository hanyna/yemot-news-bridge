package main

import (
	"encoding/json"
	"fmt"
	"strings"
	"time"
)

// The bridge remains the sole writer of podcast.txt. A VM can fill an
// abandoned slot without declaring an unverified or incomplete upload done.
type episodeHandoff struct {
	ID      string
	Base    int
	Start   int64
	Seconds int
	Intro   string
	Created int64
}

func handoffFile(base int) string { return fmt.Sprintf("patriots-ready-%05d.txt", base) }

func canFillEpisode(ep *podEpisode, start, now time.Time, playlist, ext string) bool {
	return ext == "3/3" && playlist == patriotsDefaultPlaylist && ep != nil &&
		ep.state == podQueued && ep.ts == start.Unix() && ep.id == c14EpisodeID(playlist, start.Format("2006-01-02")) &&
		ep.base >= archiveFirst && ep.base <= archiveLast && now.Sub(start) >= 2*time.Hour && now.Sub(start) < 42*time.Hour
}

func sameSlot(y *yemot, ext string, ep *podEpisode) bool {
	txt, exists, err := y.read(ext, podcastIndex)
	if err != nil || !exists {
		return false
	}
	feed, _, _, eps := parsePodcastIndex(txt)
	e := eps[ep.id]
	if !isC14(feed) || e == nil || e.base != ep.base || e.ts != ep.ts || e.state != ep.state {
		return false
	}
	for id, v := range eps {
		if id != ep.id && v.base >= ep.base-1 && v.base <= ep.base+1 {
			return false
		}
	}
	return true
}

func checkEmptyEpisode(y *yemot, ext string, ep *podEpisode) bool {
	if !sameSlot(y, ext, ep) {
		return false
	}
	d, err := y.dir(ext)
	if err != nil || !d.Exists || len(d.Files) == 0 {
		return false
	}
	for _, name := range d.Files {
		if strings.EqualFold(name, audioFile(ep.base)) || strings.EqualFold(name, introFile(ep.base)) {
			return false
		}
	}
	reason, _ := y.probeEpisodeWAV(lineProbe{target: audioTarget{ext: ext, base: ep.base}}, true)
	return reason == "absent"
}

func episodeAudioOK(y *yemot, ext string, base, seconds int) bool {
	_, status := y.probeWAV(lineProbe{target: audioTarget{ext: ext, base: base}, seconds: seconds})
	return status == "verified"
}

func (h episodeHandoff) matches(id string, base int, ts int64) bool {
	return h.ID == id && h.Base == base && h.Start == ts && h.Seconds >= 2700 && h.Seconds <= 9000 &&
		len(h.Intro) > 0 && len(h.Intro) < 1500 && h.Created >= ts+7200
}

// Return (ready, transferring). Never promote on a marker alone.
func adoptEpisode(y *yemot, ext, id string, base int, ts int64) (bool, bool) {
	if ext != "3/3" || time.Now().Unix() < ts+7200 {
		return false, false
	}
	body, exists, err := y.read(ext, handoffFile(base))
	if err != nil || !exists {
		return false, false
	}
	var h episodeHandoff
	if json.Unmarshal([]byte(body), &h) != nil || !h.matches(id, base, ts) {
		return false, false
	}
	pending := time.Now().Unix() >= h.Created && time.Now().Unix()-h.Created < 600
	if !episodeAudioOK(y, ext, base, h.Seconds) {
		return false, pending
	}
	intro, ok, err := y.read(ext, introFile(base))
	if err == nil && ok && strings.TrimSpace(intro) == h.Intro {
		return true, false
	}
	return false, pending
}
