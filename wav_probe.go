package main

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"fmt"
	"io"
	"math"
	"net/http"
	"net/url"
	"strings"
)

// A directory snapshot can omit existing WAV files. Read the format header
// only, even if the service ignores Range. A failed read is not an absence.
func (y *yemot) probeWAV(item lineProbe) (string, string) {
	return y.probeEpisodeWAV(item, false)
}

// A bare 404 only corroborates an empty scheduled slot after the index and directory agree.
func (y *yemot) probeEpisodeWAV(item lineProbe, confirmedEmpty bool) (string, string) {
	path := ivrPath(item.target.ext, audioFile(item.target.base))
	form := url.Values{"path": {path}}
	req, err := http.NewRequest(http.MethodPost, yemotBase+"DownloadFile", strings.NewReader(form.Encode()))
	if err != nil {
		return "other", "unknown"
	}
	req.Header.Set("Authorization", y.apiKey)
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	req.Header.Set("Range", "bytes=0-43")
	client := *y.client
	client.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
	res, err := client.Do(req)
	if err != nil {
		return healthReason(err), "unknown"
	}
	defer res.Body.Close()
	if confirmedEmpty && res.StatusCode == http.StatusNotFound {
		return "absent", "final"
	}
	if res.StatusCode == 401 || res.StatusCode == 403 || res.StatusCode == 429 || res.StatusCode >= 500 {
		return healthReason(fmt.Errorf("HTTP %d", res.StatusCode)), "unknown"
	}
	var h [44]byte
	n, readErr := io.ReadFull(res.Body, h[:])
	if n > 0 && bytes.HasPrefix(bytes.TrimSpace(h[:n]), []byte("{")) {
		var reply yemotResp
		reader := io.MultiReader(bytes.NewReader(h[:n]), io.LimitReader(res.Body, 2048))
		if json.NewDecoder(reader).Decode(&reply) == nil && reply.ResponseStatus != "OK" {
			msg := strings.ToLower(reply.Message)
			if strings.Contains(msg, "file not found") || strings.Contains(msg, "file does not exist") ||
				strings.Contains(msg, "no such file") || strings.Contains(msg, "קובץ לא נמצא") {
				return "absent", "final"
			}
			return healthReason(fmt.Errorf("%s %s", reply.ResponseStatus, reply.Message)), "unknown"
		}
	}
	if readErr != nil || (res.StatusCode != 200 && res.StatusCode != 206) ||
		string(h[:4]) != "RIFF" || string(h[8:16]) != "WAVEfmt " {
		return "other", "unknown"
	}
	le := binary.LittleEndian
	size := int64(le.Uint32(h[4:8])) + 8
	if res.StatusCode == 206 {
		if res.Header.Get("Content-Range") != fmt.Sprintf("bytes 0-43/%d", size) {
			return "other", "unknown"
		}
	} else if res.ContentLength != size {
		return "other", "unknown"
	}
	if size <= 44 || le.Uint32(h[16:20]) < 16 || le.Uint16(h[20:22]) != 1 ||
		le.Uint16(h[22:24]) != 1 || le.Uint32(h[24:28]) != 8000 || le.Uint32(h[28:32]) != 16000 ||
		le.Uint16(h[32:34]) != 2 || le.Uint16(h[34:36]) != 16 {
		return "invalid", "final"
	}
	if item.seconds > 0 && math.Abs(float64(size-44)/16000-float64(item.seconds)) > 3 {
		return "length", "final"
	}
	return "header", "verified"
}
