package main

import (
	"bytes"
	"testing"
)

func TestSplitHeader(t *testing.T) {
	p := dvrTestFrame(1920)
	for n := 1; n <= 13; n++ {
		b := make([]byte, 376)
		copy(b, p[:4])
		b[3] = 0x3f
		b[4] = byte(183 - n)
		copy(b[188-n:], p[4:4+n])
		copy(b[188:], p[:4])
		b[189] &= 0xbf
		b[191] = 0x30
		b[192] = 170
		copy(b[363:], p[4+n:18])
		original := bytes.Clone(b)
		if ts, ok := splitAudioPTS(b); !ok || ts != 1920 || !bytes.Equal(original, b) {
			t.Fatal("split", n, ts)
		}
		for _, change := range []int{189, 190, 191, 192} {
			bad := bytes.Clone(b)
			if change == 192 {
				bad[change] = 190
			} else {
				bad[change] ^= 1
			}
			if _, ok := splitAudioPTS(bad); ok {
				t.Fatal("unsafe", n, change)
			}
		}
	}
}
