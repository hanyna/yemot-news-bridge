package main

import (
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestLineHealthWindow(t *testing.T) {
	loc, err := time.LoadLocation("Asia/Jerusalem")
	if err != nil {
		t.Fatal(err)
	}
	for _, day := range []string{"2026-03-27", "2026-10-25", "2026-12-31"} {
		x, _ := time.ParseInLocation("2006-01-02", day, loc)
		if healthDay(time.Date(x.Year(), x.Month(), x.Day(), 7, 59, 59, 0, loc)) != day ||
			healthDay(time.Date(x.Year(), x.Month(), x.Day(), 8, 0, 0, 0, loc)) != x.AddDate(0, 0, 1).Format("2006-01-02") {
			t.Fatal(day)
		}
	}
}

func TestLineHealthPrivacy(t *testing.T) {
	t.Setenv("YEMOT_API_KEY", "sensitive")
	for msg, want := range map[string]string{
		"HTTP 401": "auth", "ACL": "denied", "HTTP 429": "limit",
		"HTTP 503": "server", "no such host": "network", "deadline exceeded": "timeout", "other": "other",
	} {
		if got := healthReason(errors.New(msg)); got != want {
			t.Fatal(got, want)
		}
	}
	input := "שגיאה https://host/path?token=1234 Authorization: Bearer abcdef token=secret sensitive 0123456789"
	if got := scrubLine(input, ""); strings.ContainsAny(got, "0123456789abcdefghijklmnopqrstuvwxyz") {
		t.Fatal(got)
	}
}

func TestLineHealthBatch(t *testing.T) {
	var hits atomic.Int32
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		if req.URL.Path == "/DownloadFile" && req.FormValue("path") == "ivr2:/1/00004.wav" {
			fmt.Fprint(w, `{"responseStatus":"ERROR","message":"File not found"}`)
			return
		}
		if req.URL.Path != "/GetIVR2Dir" || req.FormValue("path") != "ivr2:/1" {
			t.Error("unexpected request")
		}
		n := hits.Add(1)
		if n == 1 {
			fmt.Fprint(w, `{"responseStatus":"OK","files":[]}`)
			return
		}
		fmt.Fprintf(w, `{"responseStatus":"OK","files":[{"name":%q,"size":"160044","duration":"10.0"},{"name":%q,"size":44,"duration":0},{"name":%q,"size":320044,"duration":20}]}`, audioFile(1), audioFile(2), audioFile(3))
	}))
	defer server.Close()
	prev := yemotBase
	yemotBase = server.URL + "/"
	defer func() { yemotBase = prev }()
	y := &yemot{client: server.Client()}
	r := &statusReport{loc: time.UTC, verifying: 4}
	var pending []lineProbe
	for i := 1; i <= 4; i++ {
		pending = append(pending, lineProbe{target: audioTarget{ext: "1", base: i}, seconds: 10})
	}
	for step, want := range []int{4, 3, 0} {
		pending = r.verifyBatch(y, pending)
		if len(pending) != want || r.verifying != want || hits.Load() != int32(step+1) {
			t.Fatal(step, pending, r.verifying, hits.Load())
		}
	}
	var out strings.Builder
	r.renderHealth(&out)
	for _, k := range []string{"remote/ok/verified", "remote/absent/final", "remote/length/final", "remote/invalid/final"} {
		if r.health[healthDay(time.Now().UTC())][k] != 1 || !strings.Contains(out.String(), healthLabels[strings.Split(k, "/")[1]]) {
			t.Fatal(k, r.health, out.String())
		}
	}
}

func TestLineHealthReadFailure(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		fmt.Fprint(w, `{"responseStatus":"ERROR","message":"ACL denied"}`)
	}))
	defer server.Close()
	prev := yemotBase
	yemotBase = server.URL + "/"
	defer func() { yemotBase = prev }()
	r := &statusReport{loc: time.UTC, verifying: 1}
	r.verifyBatch(&yemot{client: server.Client()}, []lineProbe{{tries: 2}})
	if r.health[healthDay(time.Now().UTC())]["remote/denied/unknown"] != 1 {
		t.Fatal(r.health)
	}
}

func TestLineHealthHTTP(t *testing.T) {
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		http.Error(w, "sensitive response", http.StatusForbidden)
	}))
	defer server.Close()
	prev := yemotBase
	yemotBase = server.URL + "/"
	defer func() { yemotBase = prev }()
	y := &yemot{client: server.Client()}
	_, err := y.lineFiles("1")
	for _, failure := range []error{err, y.uploadProbe(), y.uploadFile("1", "file.wav", "file.wav", []byte("test"), false)} {
		if failure == nil || healthReason(failure) != "denied" || strings.Contains(failure.Error(), "sensitive") {
			t.Fatal(failure)
		}
	}
}
