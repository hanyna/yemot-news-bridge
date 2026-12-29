package main

import (
	"encoding/binary"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestLineHealthDirect(t *testing.T) {
	for _, sample := range []struct {
		status int
		data   string
		secs   int
		reason string
		state  string
	}{
		{200, "wav", 10, "header", "verified"},
		{206, "wav", 10, "header", "verified"},
		{200, "wav", 30, "length", "final"},
		{206, "invalid", 10, "invalid", "final"},
		{206, "short", 10, "other", "unknown"},
		{403, "error", 10, "denied", "unknown"},
		{429, "error", 10, "limit", "unknown"},
		{500, "error", 10, "server", "unknown"},
		{404, "<html>", 10, "other", "unknown"},
		{200, `{"responseStatus":"ERROR","message":"File does not exist"}`, 10, "absent", "final"},
		{200, `{"responseStatus":"ERROR","message":"ACL does not have permission"}`, 10, "denied", "unknown"},
	} {
		t.Run(fmt.Sprint(sample.status, sample.reason, sample.secs), func(t *testing.T) {
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path != "/DownloadFile" || r.FormValue("path") != "ivr2:/1/00110.wav" ||
					r.Header.Get("Authorization") != "test" || r.Header.Get("Range") != "bytes=0-43" {
					t.Error("unexpected request")
				}
				if sample.data != "wav" && sample.data != "invalid" {
					w.WriteHeader(sample.status)
					fmt.Fprint(w, sample.data)
					return
				}
				h := make([]byte, 44)
				copy(h, "RIFF")
				copy(h[8:], "WAVEfmt ")
				copy(h[36:], "LIST")
				le := binary.LittleEndian
				le.PutUint32(h[4:], 160070)
				le.PutUint32(h[16:], 16)
				le.PutUint16(h[20:], 1)
				le.PutUint16(h[22:], 1)
				le.PutUint32(h[24:], 8000)
				le.PutUint32(h[28:], 16000)
				le.PutUint16(h[32:], 2)
				le.PutUint16(h[34:], 16)
				if sample.data == "invalid" {
					h[22] = 2
				}
				if sample.status == 206 {
					w.Header().Set("Content-Range", "bytes 0-43/160078")
				} else {
					w.Header().Set("Content-Length", "160078")
				}
				w.WriteHeader(sample.status)
				w.Write(h)
				if sample.status == 200 {
					fmt.Fprint(w, strings.Repeat("x", 160034))
				}
			}))
			defer server.Close()
			old := yemotBase
			yemotBase = server.URL + "/"
			defer func() { yemotBase = old }()
			y := &yemot{client: server.Client(), apiKey: "test"}
			reason, state := y.probeWAV(lineProbe{target: audioTarget{ext: "1", base: 110}, seconds: sample.secs})
			if reason != sample.reason || state != sample.state {
				t.Fatal(reason, state)
			}
		})
	}
}
