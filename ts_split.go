package main

// A short TS payload can split the PES header itself. Read the original
// timestamp across consecutive packets without changing their payloads.
func splitAudioPTS(buf []byte) (int64, bool) {
	if len(buf) < 2*dvrPacket {
		return 0, false
	}
	p := buf[:dvrPacket]
	if p[0] != 0x47 || p[1]&0xc0 != 0x40 || p[3]&0xf0 != 0x30 {
		return 0, false
	}
	pos := 5 + int(p[4])
	if pos >= dvrPacket || pos+14 <= dvrPacket {
		return 0, false
	}
	var head [dvrPacket]byte
	copy(head[:4], p[:4])
	head[3] &= 0xdf
	n := copy(head[4:18], p[pos:])
	cc := p[3] & 15
	for i := dvrPacket; i+dvrPacket <= len(buf) && i <= 8*dvrPacket; i += dvrPacket {
		q := buf[i : i+dvrPacket]
		if q[1]&31 != p[1]&31 || q[2] != p[2] {
			continue
		}
		if q[0] != 0x47 || q[1]&0xc0 != 0 || q[3]&0xc0 != 0 || q[3]&16 == 0 || q[3]&15 != (cc+1)&15 {
			return 0, false
		}
		cc = q[3] & 15
		j := 4
		if q[3]&32 != 0 {
			j += 1 + int(q[4])
			if j >= dvrPacket || (q[4] > 0 && q[5]&128 != 0) {
				return 0, false
			}
		}
		n += copy(head[4+n:18], q[j:])
		if n == 14 {
			return dvrAudioPTS(head[:])
		}
	}
	return 0, false
}
