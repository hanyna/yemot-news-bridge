package main

import (
	"bytes"
	"fmt"
	"io"
	"os"
	"os/exec"
	"strconv"
	"testing"
)

func dvrTestFrame(ts int64) []byte {
	p := make([]byte, dvrPacket)
	copy(p, []byte{0x47, 0x41, 0x00, 0x10, 0, 0, 1, 0xc0, 0, 178, 0x80, 0x80, 5})
	copy(p[13:], []byte{0x21 | byte(ts>>29)&14, byte(ts >> 22), byte(ts>>14)&254 | 1, byte(ts >> 7), byte(ts<<1) | 1})
	return p
}

func mockDVRPacket(ms string) []byte {
	n, _ := strconv.ParseInt(ms, 10, 64)
	p := dvrTestFrame(n * 90)
	copy(p[20:], "TS"+ms)
	return p
}

func TestDVRFullWindow(t *testing.T) {
	const start = dvrWrap - 400000
	const end = 5580 * dvrClock
	var join dvrJoin
	var n int64
	for i := int64(0); i < 1395; i++ {
		var frag, out bytes.Buffer
		for k := int64(0); k < 236; k++ {
			frag.Write(dvrTestFrame(start + ((i*375+1)/2+k)*1920))
		}
		if err := join.appendTo(&out, frag.Bytes(), i*4*dvrClock, end); err != nil {
			t.Fatal(err)
		}
		for out.Len() != 0 {
			p := out.Next(dvrPacket)
			ts, ok := dvrAudioPTS(p)
			if !ok || ts != (start+n*1920)%dvrWrap || p[3]&15 != byte(n+1)&15 {
				t.Fatalf("bad frame %d at %d", n, ts)
			}
			n++
		}
	}
	if n != 261563 || join.skipped != 67657 {
		t.Fatal(n, join.skipped)
	}
	t.Logf("DVR: 329220 frames -> %d, %.3fs -> %.3fs", n, 329220*1920.0/dvrClock, float64(n)*1920/dvrClock)
}

func TestDVRRejectInvalid(t *testing.T) {
	for _, p := range [][]byte{nil, {0x47}, make([]byte, 188), dvrTestFrame(1)[:187]} {
		if new(dvrJoin).appendTo(io.Discard, p, 0, 360000) == nil {
			t.Fatal("invalid data accepted")
		}
	}
	for _, secs := range []int{0, 5520, 7023, 5583} {
		if checkDVRLength("c14dvr:0:5580", secs) == nil {
			t.Fatal(secs)
		}
	}
	if err := checkDVRLength("c14dvr:0:5580", 5580); err != nil {
		t.Fatal(err)
	}
}

func TestDVRRealTranscode(t *testing.T) {
	for _, cmd := range []string{"ffmpeg", "ffprobe"} {
		if _, err := exec.LookPath(cmd); err != nil {
			t.Skip(err)
		}
	}
	dir := t.TempDir()
	in, out := dir+"/in", dir+"/out.mp3"
	var join dvrJoin
	var joined, old bytes.Buffer
	for i := 0; i < 6; i++ {
		cmd := exec.Command("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-c:a", "aac", "-frames:a", "236", "-pes_payload_size", "0", "-output_ts_offset", fmt.Sprintf("%.9f", float64((i*375+1)/2)*1024/48000), "-f", "mpegts", "-")
		b, err := cmd.Output()
		if err != nil {
			t.Fatal(err)
		}
		old.Write(b)
		if err := join.appendTo(&joined, b, int64(i)*4*dvrClock, 24*dvrClock); err != nil {
			t.Fatal(err)
		}
	}
	for i, b := range [][]byte{old.Bytes(), joined.Bytes()} {
		if err := os.WriteFile(in, b, 0600); err != nil {
			t.Fatal(err)
		}
		if err := transcode(in, out, 0, true); err != nil {
			t.Fatal(err)
		}
		secs := ffprobeSeconds(out)
		t.Logf("transcode %d: %d seconds", i, secs)
		if i == 0 && secs != 30 || i == 1 && secs != 24 {
			t.Fatal(secs)
		}
	}
}
