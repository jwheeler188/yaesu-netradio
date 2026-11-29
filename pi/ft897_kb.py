"""Keyboard modes for the FT-897D bridge: PSK31 (BPSK, 31.25 baud) and RTTY (45.45 baud, 170 Hz shift, Baudot).

Pure Python, no numpy (the Pi has none): the modulators make 48 kHz S16LE frames for the sound card, the demodulators take
8 kHz samples (rx_loop's 48 kHz averaged in sixes, as for CW). The radio sits in DIG (USB): the audio frequency f is where the
signal is, dial + f on the air. RTTY in USB: mark is the higher tone (f + 85 Hz), space the lower, as fldigi does unless reversed.

    tx = PskTx(48000); tx.start(f=1000); tx.feed("CQ CQ de N0CALL"); pcm = tx.frame(960, amp)   # ... tx.finish(); tx.done
    rx = PskRx(1000); rx.feed(samples_8k); rx.text
"""
import cmath, math, threading

RX_RATE = 8000

# ---------------------------------------------------------------- PSK31 Varicode (G3PLX), ASCII 0-127; first bit sent first.
# Checked against fldigi's src/psk/pskvaricode.cxx.
VARICODE = (
    "1010101011 1011011011 1011101101 1101110111 1011101011 1101011111 1011101111 1011111101 1011111111 11101111 "
    "11101 1101101111 1011011101 11111 1101110101 1110101011 1011110111 1011110101 1110101101 1110101111 "
    "1101011011 1101101011 1101101101 1101010111 1101111011 1101111101 1110110111 1101010101 1101011101 1110111011 "
    "1011111011 1101111111 1 111111111 101011111 111110101 111011011 1011010101 1010111011 101111111 "
    "11111011 11110111 101101111 111011111 1110101 110101 1010111 110101111 10110111 10111101 "
    "11101101 11111111 101110111 101011011 101101011 110101101 110101011 110110111 11110101 110111101 "
    "111101101 1010101 111010111 1010101111 1010111101 1111101 11101011 10101101 10110101 1110111 "
    "11011011 11111101 101010101 1111111 111111101 101111101 11010111 10111011 11011101 10101011 "
    "11010101 111011101 10101111 1101111 1101101 101010111 110110101 101011101 101110101 101111011 "
    "1010101101 111110111 111101111 111111011 1010111111 101101101 1011011111 1011 1011111 101111 "
    "101101 11 111101 1011011 101011 1101 111101011 10111111 11011 111011 "
    "1111 111 111111 110111111 10101 10111 101 110111 1111011 1101011 "
    "11011111 1011101 111010101 1010110111 110111011 1010110101 1011010111 1110110101").split()
assert len(VARICODE) == 128
VARIDEC = {c: i for i, c in enumerate(VARICODE)}

# ---------------------------------------------------------------- RTTY: ITA2 with the US-TTY figures most amateurs use.
# Code value: bit 0 is sent first. 0x1B = FIGS, 0x1F = LTRS.
LTRS = "\0E\nA SIU\rDRJNFCKTZLWHYPQOBG\x0eMXV\x0f"     # \x0e / \x0f stand for FIGS / LTRS at 27 / 31
FIGS = "\x003\n- \x0787\r$4',!:(5\")2#6019?&\x0e./;\x0f"
assert len(LTRS) == 32 and len(FIGS) == 32
B_FIGS, B_LTRS = 0x1B, 0x1F
ENC_L = {c: i for i, c in enumerate(LTRS) if c not in "\0\x0e\x0f"}
ENC_F = {c: i for i, c in enumerate(FIGS) if c not in "\0\x0e\x0f" and c not in " \n\r"}

def clean_text(s, limit=1000):
    """Printable ASCII and newlines only (what both modes can carry, PSK31 in full, RTTY in capitals)."""
    out = []
    for ch in str(s or "")[:limit]:
        if ch == "\r": continue
        if ch == "\n" or " " <= ch <= "~": out.append(ch)
    return "".join(out)


class _Tx:
    """Common: a text queue fed while transmitting, a hang of idle before the end, and the S16LE frame maker."""
    def __init__(self, rate=48000):
        self.rate = rate; self.l = threading.Lock(); self.q = []; self.sent = ""; self.state = "off"; self.f = 1000.0
        self.ph = 0.0; self.done = True
    def feed(self, text):
        with self.l: self.q.extend(text)
    def queued(self):
        with self.l: return "".join(self.q)
    def clear(self):
        with self.l: self.q.clear()
    def _next_char(self):
        with self.l:
            if not self.q: return None
            c = self.q.pop(0); self.sent = (self.sent + c)[-200:]; return c
    def finish(self):
        """End after what is queued: the tail (PSK31 carrier, RTTY mark), then done."""
        if self.state in ("pre", "data"): self.state = "end"
    def abort(self):
        self.clear(); self.state = "off"; self.done = True


class PskTx(_Tx):
    """BPSK31: a 0 is a phase reversal (cosine-shaped amplitude through zero), a 1 no change; characters end with 00."""
    BAUD = 31.25
    def start(self, f=1000.0):
        self.f = float(f); self.state = "pre"; self.done = False; self.bits = "0" * 32; self.sign = 1.0; self.pos = 0
        self.sps = self.rate / self.BAUD; self.k = 0.0; self.cur = None; self.tail = 0
    def _bit(self):
        """The next bit to send, or None when the transmission is over."""
        while self.pos >= len(self.bits):
            self.pos = 0
            if self.state == "pre": self.state = "data"; self.bits = ""
            if self.state == "data":
                c = self._next_char()
                self.bits = self._code(c)                                                         # nothing to send: reversals
            elif self.state == "end":
                c = self._next_char()
                if c is not None: self.bits = self._code(c); continue
                self.state = "post"; self.bits = "1" * 32                                  # ~1 s of steady carrier
            elif self.state == "post": self.state = "fade"; self.bits = "F"
            else: self.done = True; self.state = "off"; return None
        b = self.bits[self.pos]; self.pos += 1; return b
    @staticmethod
    def _code(c):
        if c is None: return "00"
        if c == "\n": return VARICODE[13] + "00" + VARICODE[10] + "00"
        return VARICODE[ord(c)] + "00" if ord(c) < 128 else ""
    def frame(self, n, amp):
        out = bytearray(2 * n)
        if self.done: return bytes(out)
        full = amp * 32767; w = 2 * math.pi * self.f / self.rate; sps = self.sps
        for i in range(n):
            if self.cur is None or self.k >= sps:
                self.k -= sps if self.cur is not None else self.k
                self.cur = self._bit()
                if self.cur is None: break
                self.prev = self.sign
                if self.cur == "0": self.sign = -self.sign
            x = self.k / sps
            if self.cur == "F": e = self.prev * (0.5 + 0.5 * math.cos(math.pi * x))   # fade out at the end
            elif self.cur == "0": e = self.prev * math.cos(math.pi * x)                # through zero to the new sign
            else: e = self.sign
            v = int(full * e * math.sin(self.ph))
            out[2 * i] = v & 0xFF; out[2 * i + 1] = (v >> 8) & 0xFF
            self.ph += w
            if self.ph > 2 * math.pi: self.ph -= 2 * math.pi
            self.k += 1
        return bytes(out)


class RttyTx(_Tx):
    """45.45 baud, 170 Hz shift, 1 start bit, 5 data bits (first bit first), 1.5 stop bits. Continuous-phase FSK."""
    BAUD = 45.45; SHIFT = 170.0
    def start(self, f=1000.0, reverse=False):
        self.f = float(f); self.rev = reverse; self.state = "pre"; self.done = False; self.figs = False
        self.bit_n = self.rate / (1000 / 22)          # 45.4545... baud
        self.seq = [(1, 0.5 * self.rate)]              # half a second of mark first
        for _ in range(6): self._char(B_LTRS)          # LTRS idles: the receiver locks on before the text
        self.si = 0; self.left = 0.0; self.tone = 1
    def _char(self, code):
        self.seq.append((0, self.bit_n))
        for b in range(5): self.seq.append(((code >> b) & 1, self.bit_n))
        self.seq.append((1, 1.5 * self.bit_n))
    def _text(self, c):
        """Baudot for one character, with FIGS / LTRS as needed. A space unshifts the receiver (USOS), so figures after
        a space get FIGS again."""
        c = c.upper()
        if c == "\n": self._char(ENC_L["\r"]); self._char(ENC_L["\n"]); return
        if c == " ": self._char(ENC_L[" "]); self.figs = False; return
        if c in ENC_L:
            if self.figs: self._char(B_LTRS); self.figs = False
            self._char(ENC_L[c])
        elif c in ENC_F:
            if not self.figs: self._char(B_FIGS); self.figs = True
            self._char(ENC_F[c])
    def _refill(self):
        self.seq = []; self.si = 0
        if self.state in ("pre", "data"):
            self.state = "data"; c = self._next_char()
            if c is None: self._char(B_LTRS); self.figs = False       # idle: LTRS
            else: self._text(c)
        elif self.state == "end":
            c = self._next_char()
            if c is not None: self._text(c)
            else: self.state = "post"; self.seq = [(1, 0.3 * self.rate)]
        else: self.state = "off"; self.done = True
    def frame(self, n, amp):
        out = bytearray(2 * n)
        if self.done: return bytes(out)
        full = amp * 32767; two = 2 * math.pi / self.rate; s = self.SHIFT / 2
        fm, fs = (self.f - s, self.f + s) if self.rev else (self.f + s, self.f - s)
        for i in range(n):
            while self.left <= 0:
                if self.si >= len(self.seq):
                    self._refill()
                    if self.done: return bytes(out)
                    continue
                self.tone, d = self.seq[self.si]; self.si += 1; self.left += d
            self.ph += two * (fm if self.tone else fs)
            if self.ph > 2 * math.pi: self.ph -= 2 * math.pi
            v = int(full * math.sin(self.ph)); out[2 * i] = v & 0xFF; out[2 * i + 1] = (v >> 8) & 0xFF
            self.left -= 1
        return bytes(out)


def _lowpass(cut, rate, taps):
    """Windowed-sinc FIR, unity gain at 0 Hz."""
    h = []
    m = (taps - 1) / 2
    for i in range(taps):
        x = i - m; s = 2 * cut / rate * (1 if x == 0 else math.sin(2 * math.pi * cut / rate * x) / (2 * math.pi * cut / rate * x))
        h.append(s * (0.54 - 0.46 * math.cos(2 * math.pi * i / (taps - 1))))
    g = sum(h); return [v / g for v in h]


def search(buf, f, span, step=2.0, pair=0.0, rate=RX_RATE):
    """The frequency within f +/- span where buf (the last ~0.5 s of 8 kHz audio) has the most energy: for PSK31 the centre
    between its two idle sidebands (pair=0: summed over +/- 15.6 Hz), for RTTY between mark and space (pair = 85)."""
    n = len(buf)
    if n < 512: return f
    w = [0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1)) for i in range(n)]; x = [buf[i] * w[i] for i in range(n)]
    def p(fr):
        c = 2 * math.cos(2 * math.pi * fr / rate); s1 = s2 = 0.0
        for v in x: s0 = v + c * s1 - s2; s2 = s1; s1 = s0
        return s1 * s1 + s2 * s2 - c * s1 * s2
    best, bf = -1.0, f
    k = -span
    while k <= span:
        fr = f + k
        e = p(fr - pair) + p(fr + pair) if pair else p(fr - 15.625) + p(fr + 15.625) + p(fr)
        if e > best: best, bf = e, fr
        k += step
    return bf


class PskRx:
    """BPSK31 receiver: mix to baseband at f, average 16 samples (-> 500 Hz), low-pass, pick the symbol centre (where the
    reversals peak), differential detection, AFC on the phase error, Varicode out. text grows; quality 0-100."""
    DEC = 16
    def __init__(self, f=1000.0, afc=True, squelch=40):
        self.l = threading.Lock(); self.text = ""; self.afc = afc; self.squelch = squelch
        self.h = _lowpass(28.0, RX_RATE / self.DEC, 31); self.set_f(f)
    def set_f(self, f):
        with self.l:
            self.f = float(f); self.ph = 0.0; self.acc = 0j; self.na = 0; self.hist = [0j] * len(self.h)
            self.amp = [0.0] * 16; self.k = 0; self.prev = 0j; self.reg = ""; self.q = 0j; self.qs = 0j; self.sig = 0.0; self.noise = 1e-9
            self.pick = 0; self.since = 0; self.lastcr = False
    def _emit(self, ch):
        self.text = (self.text + ch)[-4000:]
    def feed(self, smp):
        with self.l:
            w = 2 * math.pi * self.f / RX_RATE; ph = self.ph; acc = self.acc; na = self.na
            for v in smp:
                acc += v * complex(math.cos(ph), -math.sin(ph)); ph += w
                na += 1
                if na == self.DEC:
                    self._dec(acc / self.DEC); acc = 0j; na = 0
                    w = 2 * math.pi * self.f / RX_RATE
            self.ph = ph % (2 * math.pi); self.acc = acc; self.na = na
    def _dec(self, z):
        h = self.hist; h.pop(0); h.append(z)
        y = sum(a * b for a, b in zip(self.h, h))
        i = self.k % 16; self.k += 1
        a = abs(y); self.amp[i] = 0.98 * self.amp[i] + 0.02 * a
        if i == self.pick:                             # once a symbol: may the timing move to a clearly stronger slot?
            b = max(range(16), key=lambda j: self.amp[j])
            if self.amp[b] > 1.05 * self.amp[self.pick]: self.pick = b
        self.since += 1
        if i != self.pick or self.since < 12: return   # decisions one symbol (16 slots) apart, never two in a row
        self.since = 0
        # a symbol centre
        d = y * self.prev.conjugate(); self.prev = y
        m = abs(d)
        if m < 1e-9: return
        c2 = (d * d) / (m * m)                         # BPSK: phase difference doubled sits at 0 when clean
        self.q = 0.9 * self.q + 0.1 * c2              # vector average: a steady offset turns it, noise shrinks it
        self.qs = 0.97 * self.qs + 0.03 * c2           # slower, for the squelch (the AFC keeps it pointing at 0)
        e = abs(y) ** 2; lo = min(self.amp) ** 2
        self.sig = 0.9 * self.sig + 0.1 * e; self.noise = 0.995 * self.noise + 0.005 * max(lo, 1e-9) if lo < self.sig else self.noise
        if self.afc and abs(self.q) > 0.3:             # frequency error from the phase drift over one symbol (32 ms)
            err = cmath.phase(self.q) / 2
            self.f += max(-1.0, min(1.0, err / (2 * math.pi * 0.032) * 0.2))
        bit = "1" if d.real > 0 else "0"
        self.reg += bit
        if self.reg.endswith("00"):
            code = self.reg[:-2].lstrip("0")
            self.reg = ""
            if code and self.quality() >= self.squelch:
                n = VARIDEC.get(code)
                if n is None or not (n >= 32 or n in (10, 13)) or n == 127: return
                if n in (10, 13):                      # CR, LF or both: one new line
                    if not (n == 10 and self.text.endswith("\n") and self.lastcr): self._emit("\n")
                    self.lastcr = n == 13
                else: self._emit(chr(n)); self.lastcr = False
        elif len(self.reg) > 16: self.reg = self.reg[-2:]
    def quality(self):
        return max(0, min(100, round(100 * abs(self.qs))))


class RttyRx:
    """RTTY receiver: mark and space mixed to baseband, averaged over 8 samples (-> 1 kHz, 22 per bit), low-passed, envelopes
    compared with automatic threshold (each tone against its own recent peak), start bit found on the mark-to-space edge,
    bits read at their middles. Baudot with LTRS / FIGS and unshift on space."""
    DEC = 8
    def __init__(self, f=1000.0, reverse=False, squelch=30):
        self.l = threading.Lock(); self.text = ""; self.squelch = squelch; self.rev = reverse
        self.h = _lowpass(40.0, RX_RATE / self.DEC, 23); self.set_f(f)
    def set_f(self, f, reverse=None):
        with self.l:
            if reverse is not None: self.rev = reverse
            self.f = float(f); self.pm = self.ps = 0.0; self.am = self.as_ = 0j; self.na = 0
            self.hm = [0j] * len(self.h); self.hs = [0j] * len(self.h); self.pkm = self.pks = 1e-9; self.flm = self.fls = 0.0
            self.hist = []; self.st = "idle"; self.t = 0.0; self.figs = False; self.q = 0.0; self.good = 0.0; self.c = 0.0; self.ms = (0.0, 0.0)
    def feed(self, smp):
        with self.l:
            s = 85.0; fm, fs = (self.f - s, self.f + s) if self.rev else (self.f + s, self.f - s)
            wm = 2 * math.pi * fm / RX_RATE; ws = 2 * math.pi * fs / RX_RATE
            pm, ps, am, as_, na = self.pm, self.ps, self.am, self.as_, self.na
            for v in smp:
                am += v * complex(math.cos(pm), -math.sin(pm)); as_ += v * complex(math.cos(ps), -math.sin(ps))
                pm += wm; ps += ws; na += 1
                if na == self.DEC: self._dec(am, as_); am = as_ = 0j; na = 0
            self.pm = pm % (2 * math.pi); self.ps = ps % (2 * math.pi); self.am = am; self.as_ = as_; self.na = na
    def _dec(self, zm, zs):
        hm, hs = self.hm, self.hs; hm.pop(0); hm.append(zm); hs.pop(0); hs.append(zs)
        m = abs(sum(a * b for a, b in zip(self.h, hm))); s = abs(sum(a * b for a, b in zip(self.h, hs))); self.ms = (m, s)
        # automatic threshold: each envelope against its own recent peak and floor
        self.pkm = max(m, self.pkm * 0.995); self.pks = max(s, self.pks * 0.995)
        self.flm = min(m, self.flm * 1.0 + (m - self.flm) * 0.01) if self.flm else m
        self.fls = min(s, self.fls * 1.0 + (s - self.fls) * 0.01) if self.fls else s
        dm = (m - self.flm) / max(self.pkm - self.flm, 1e-9); ds = (s - self.fls) / max(self.pks - self.fls, 1e-9)
        d = dm - ds                                     # > 0: mark
        self.q = 0.995 * self.q + 0.005 * min(1.0, abs(d))
        bit_n = 1000 / 45.4545
        if self.st == "idle":
            self.hist.append(d)
            if len(self.hist) > 3: self.hist.pop(0)
            if len(self.hist) == 3 and self.hist[0] > 0 and d < 0: self.st = "start"; self.t = 0.0; self.bits = []
            return
        self.t += 1
        need = (0.5 + len(self.bits)) * bit_n
        if self.t >= need:
            if not self.bits and d > 0: self.st = "idle"; self.hist = []; return   # a glitch, not a start bit
            self.bits.append(d)
            m, s = self.ms; self.c = 0.97 * self.c + 0.03 * abs(m - s) / max(m + s, 1e-9)    # one tone clearly over the other
            if len(self.bits) == 7:                    # start, 5 data, stop
                self.st = "idle"; self.hist = [d, d]
                ok = self.bits[6] > 0
                code = sum((1 << i) for i in range(5) if self.bits[1 + i] > 0)
                self.good = 0.9 * self.good + 0.1 * (1.0 if ok else 0.0)
                if ok: self._char(code)
    def _char(self, code):
        if code == B_LTRS: self.figs = False; return
        if code == B_FIGS: self.figs = True; return
        c = (FIGS if self.figs else LTRS)[code]
        if c == " ": self.figs = False                  # unshift on space
        if c in "\0\x07": return
        if self.quality() < self.squelch: return
        if c == "\r": c = "\n"
        elif c == "\n":
            if self.text.endswith("\n"): return
        self.text = (self.text + c)[-4000:]
    def quality(self):
        return max(0, min(100, round(100 * (self.c - 0.35) / 0.45)))
