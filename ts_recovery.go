package main

// Audio PES headers can omit PTS. Only infer a single presentation time
// bracketed by valid timestamps with a matching adjacent frame period.
// The caller passes the previous two timestamps before in-place compaction.
func inferAudioTime(buf []byte, pid int, previous, step int64) (int64, bool) {
	if previous < 0 || step < 900 || step > 4500 || len(buf) < dvrPacket {
		return 0, false
	}
	p := buf[:dvrPacket]
	if p[3]&0x10 == 0 || p[3]&0xc0 != 0 {
		return 0, false
	}
	j := 4
	if p[3]&0x20 != 0 {
		j += 1 + int(p[4])
	}
	if j+9 > len(p) || p[j] != 0 || p[j+1] != 0 || p[j+2] != 1 ||
		p[j+3]&0xe0 != 0xc0 || p[j+6]&0xc0 != 0x80 || j+9+int(p[j+8]) > len(p) {
		return 0, false
	}
	flags := p[j+7] & 0xc0
	if flags != 0 && (flags != 0x80 || p[j+8] < 5) {
		return 0, false
	}
	for k := dvrPacket; k+dvrPacket <= len(buf); k += dvrPacket {
		q := buf[k : k+dvrPacket]
		if int(q[1]&31)<<8|int(q[2]) != pid || q[1]&0x40 == 0 {
			continue
		}
		next, ok := dvrAudioPTS(q)
		if !ok || (next-previous)&(dvrWrap-1) != 2*step {
			return 0, false
		}
		ts := (previous + step) & (dvrWrap - 1)
		if flags == 0x80 {
			// Repair only the five bytes reserved for PTS. For PES without
			// that field use the inferred value for ordering only.
			t := p[j+9 : j+14]
			t[0] = 0x21 | byte(ts>>29)&14
			t[1] = byte(ts >> 22)
			t[2] = byte(ts>>14)&254 | 1
			t[3] = byte(ts >> 7)
			t[4] = byte(ts<<1) | 1
		}
		return ts, true
	}
	return 0, false
}
