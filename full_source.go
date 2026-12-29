package main

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"strconv"
	"strings"
	"time"
)

// Verify source and duration against the official channel before conversion.
// Keep the original audio stream for the one existing normalization pass.
func sourceSeconds(meta, videoID string, day time.Time) int {
	f := strings.SplitN(strings.TrimSpace(meta), "|", 4)
	if len(f) != 4 || f[0] != videoID || f[1] != "UCKEImtWikw9usC1pl_9m1nQ" || !c14IsFull(f[3]) || !strings.Contains(f[3], "הפטריוטים") {
		return 0
	}
	m := reC14Date.FindStringSubmatch(f[3])
	if m == nil || normDate(m) != fmt.Sprintf("%d.%d.%d", day.Day(), day.Month(), day.Year()) {
		return 0
	}
	sec, err := strconv.Atoi(f[2])
	if err != nil || sec < 2700 || sec > 9000 {
		return 0
	}
	return sec
}

func publicAudioOnce(tool, videoID, out string, day time.Time) (int, error) {
	ctx, cancel := context.WithTimeout(context.Background(), 8*time.Minute)
	defer cancel()
	args := []string{"--ignore-config", "--no-simulate", "--no-playlist", "--no-progress", "--socket-timeout", "15", "--retries", "2", "--fragment-retries", "2", "--abort-on-unavailable-fragments", "--max-filesize", "180M", "-f", "bestaudio", "-o", out, "--print", "after_move:%(id)s|%(channel_id)s|%(duration)s|%(title)s"}
	args = append(args, ytCookieArgs()...)
	args = append(args, "https://www.youtube.com/watch?v="+videoID)
	cmd := exec.CommandContext(ctx, tool, args...)
	cmd.Env = []string{"PATH=" + os.Getenv("PATH"), "HOME=" + os.Getenv("HOME"), "LANG=C.UTF-8", "PYTHONUTF8=1"}
	b, err := cmd.Output()
	if err != nil {
		return 0, err
	}
	n := sourceSeconds(string(b), videoID, day)
	if n == 0 {
		return 0, fmt.Errorf("metadata")
	}
	st, err := os.Stat(out)
	if err != nil || st.Size() < 1000000 || st.Size() > 190000000 {
		return 0, fmt.Errorf("size")
	}
	if actual := ffprobeSeconds(out); actual < n-5 || actual > n+5 {
		return 0, fmt.Errorf("length")
	}
	return n, nil
}

// If a backup has just arrived, permit upgrading that same slot only
// after validating the new index and the expected length of the backup.
func acceptCompletedBackup(y *yemot, ext string, ep *podEpisode) *podEpisode {
	if ep.state != podQueued || ext != "3/3" {
		return ep
	}
	copy := *ep
	copy.state = podDone
	if sameSlot(y, ext, &copy) && episodeAudioOK(y, ext, ep.base, 5580) {
		return &copy
	}
	return ep
}
