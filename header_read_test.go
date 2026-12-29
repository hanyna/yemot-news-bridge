package main

import (
	"net/http"
	"os"
	"testing"
	"time"
)

func TestRealHeaderOnly(t *testing.T) {
	key := cleanKey(os.Getenv("LINE"))
	if key == "" {
		t.Skip("no live reads")
	}
	y := &yemot{client: &http.Client{Timeout: 25 * time.Second}, apiKey: key}
	for _, target := range []audioTarget{{ext: "1", base: 48042}, {ext: "2/3", base: 19298}} {
		reason, state := y.probeWAV(lineProbe{target: target})
		t.Log("METRIC", reason, state)
		if state != "verified" {
			t.Fail()
		}
	}
}
