package main

import (
	"bytes"
	"errors"
	"testing"
)

func timingUnits(start int64, count int) []byte {
	var data []byte
	for i := 0; i < count; i++ {
		data = append(data, dvrTestFrame(start+int64(i)*1920)...)
	}
	return data
}

func TestTimingSingleGap(t *testing.T) {
	for _, origin := range []int64{0, dvrWrap - 4300} {
		clean := timingUnits(origin, 236)
		var want bytes.Buffer
		if err := new(dvrJoin).appendTo(&want, clean, 0, 6*dvrClock); err != nil {
			t.Fatal(err)
		}
		for _, index := range []int{2, 87, 187, 234} {
			b := timingUnits(origin, 236)
			b[index*dvrPacket+13] = 0
			var got bytes.Buffer
			if err := new(dvrJoin).appendTo(&got, b, 0, 6*dvrClock); err != nil || !bytes.Equal(got.Bytes(), want.Bytes()) {
				t.Fatalf("origin=%d index=%d err=%v", origin, index, err)
			}
		}
	}
}

func TestTimingNoPTSField(t *testing.T) {
	data := timingUnits(300, 5)
	p := data[2*dvrPacket : 3*dvrPacket]
	p[11], p[12] = 0, 0
	copy(p[13:], "payload")
	var out bytes.Buffer
	if err := new(dvrJoin).appendTo(&out, data, 0, dvrClock); err != nil ||
		out.Len() != 5*dvrPacket || !bytes.Contains(out.Bytes(), []byte("payload")) {
		t.Fatal(err, out.Len())
	}
}

func TestTimingRejectUnsafeGaps(t *testing.T) {
	for _, mode := range []string{"missing-next", "bad-next", "two", "invalid-pes", "truncated", "encrypted"} {
		b := timingUnits(0, 6)
		p := b[2*dvrPacket:]
		p[13] = 0
		switch mode {
		case "missing-next":
			b = b[:3*dvrPacket]
		case "bad-next":
			copy(p[dvrPacket:], dvrTestFrame(3*1920+1))
		case "two":
			p[dvrPacket+13] = 0
		case "invalid-pes":
			p[6] = 3
		case "truncated":
			p[3], p[4] = 0x30, 185
		case "encrypted":
			p[3] |= 0x80
		}
		var out bytes.Buffer
		err := new(dvrJoin).appendTo(&out, b, 0, dvrClock)
		if err == nil || healthReason(err) != "pts" || out.Len() != 0 {
			t.Fatal(mode, err, out.Len())
		}
	}
	if healthReason(errors.New("קטע 275: חסרה חותמת זמן בקול")) != "pts" {
		t.Fatal("lost timing diagnosis")
	}
}

func TestTimingLongSequence(t *testing.T) {
	var join dvrJoin
	var total int
	for i := int64(0); i < 1395; i++ {
		b := timingUnits((i*375+1)/2*1920, 236)
		if i == 275 {
			b[76*dvrPacket+17] &^= 1
		}
		var out bytes.Buffer
		if err := join.appendTo(&out, b, i*4*dvrClock, 5580*dvrClock); err != nil {
			t.Fatal(i, err)
		}
		for out.Len() > 0 {
			ts, ok := dvrAudioPTS(out.Next(dvrPacket))
			if !ok || ts != int64(total)*1920 {
				t.Fatal(i, total, ts)
			}
			total++
		}
	}
	if total != 261563 {
		t.Fatal(total)
	}
	t.Logf("signal sequence complete, %d unique units", total)
}
