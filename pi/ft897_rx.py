"""Receive-only modes for the FT-897D bridge: weather fax (HF radiofax, 120 lines a minute, IOC 576) and NAVTEX (SITOR-B FEC).

Pure Python, no numpy. Both take 12 kHz samples (rx_loop's 48 kHz averaged in fours). Small encoders are here too, for the
tests (and nothing else: these modes are never transmitted).

  WEFAX: USB with the dial 1.9 kHz below the assigned frequency; black 1500 Hz, white 2300 Hz; a 300 Hz start tone (APT),
         phasing lines that mark where a line starts, the chart, a 450 Hz stop tone.
  NAVTEX: 100 baud, 170 Hz shift (mark the higher tone in USB), CCIR 476 seven-bit codes with four 1 bits, every character
         sent twice, the copy 35 bits later. Code table as in fldigi's navtex.cxx.
"""
import math, threading, time, zlib, struct

RX_RATE = 12000

def _lp(cut, rate, taps):
    m = (taps - 1) / 2; h = []
    for i in range(taps):
        x = i - m; s = 2 * cut / rate * (1 if x == 0 else math.sin(2 * math.pi * cut / rate * x) / (2 * math.pi * cut / rate * x))
        h.append(s * (0.54 - 0.46 * math.cos(2 * math.pi * i / (taps - 1))))
    g = sum(h); return [v / g for v in h]

def png_grey(rows, w):
    """rows of bytes (0-255), each w long -> PNG."""
    raw = b"".join(b"\0" + bytes(r[:w]).ljust(w, b"\x80") for r in rows)
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, len(rows), 8, 0, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw, 6)) + ch(b"IEND", b"")

def fax_rough(r):
    """How rough a fax line is: the mean step between neighbouring pixels. Noise reads about 42; chart lines, even
    a weak, streaky chart or a satellite picture, stay under about 32 (measured on Boston charts, Dec 2026)."""
    n = len(r) // 2
    return sum(abs(r[i] - r[i + 1]) for i in range(0, 2 * n - 1, 2)) / max(1, n)

def fax_clean(rows, rough=30):
    """-> % of a chart's lines that aren't noise (every 4th line looked at): about 80 for a good chart, under 10 for
    one lost in the noise."""
    s = rows[::4]
    return round(100 * sum(fax_rough(r) < rough for r in s) / len(s)) if s else 0

def fax_trim(rows, rough=36, least=40, keep=100):
    """-> how many of a chart's lines to keep: the noise at the bottom cut off (a chart whose stop tone was lost runs on
    until the next chart, or 20 minutes). Only a run of at least `least` noise lines is cut, with the stop tone's black
    band above it, and only if `keep` lines are left (a chart that's noise all the way down is kept as it is)."""
    n = len(rows); i = n; miss = 0
    while i > 0:                                         # up from the bottom while it's noise (a few smoother lines allowed)
        if fax_rough(rows[i - 1]) >= rough: miss = 0
        else:
            miss += 1
            if miss > 3: break
        i -= 1
    i += miss
    if n - i < least or i < keep: return n
    for _ in range(40):                                  # the stop tone above the noise: dark, or rough
        r = rows[i - 1]
        if sum(r) / max(1, len(r)) < 64 or fax_rough(r) >= 30: i -= 1
        else: break
    return i if i >= keep else n


# ---------------------------------------------------------------- weather fax
FAX_LPM, FAX_W = 120, 1809                 # IOC 576: 576 x pi pixels a line
FAX_STATIONS = [                           # HF radiofax, assigned frequencies, kHz (the dial goes 1.9 kHz lower)
    ("Boston NMF", [4235.0, 6340.5, 9110.0, 12750.0]),           # NOAA / US Coast Guard
    ("New Orleans NMG", [4317.9, 8503.9, 12789.9, 17146.4]),
    ("Point Reyes NMC", [4346.0, 8682.0, 12786.0, 17151.2, 22527.0]),
    ("Kodiak NOJ", [2054.0, 4298.0, 8459.0, 12412.5]),
    ("Honolulu KVM70", [9982.5, 11090.0, 16135.0]),
    # international, from NOAA's "Worldwide Marine Radiofacsimile Broadcast Schedules" (7 March 2025). Not here: Canada
    # (ended 2019), New Zealand ZKLF (ended July 2023), and stations listed without full frequencies or on LF
    ("Northwood GYA", [2618.5, 4610.0, 8040.0, 11086.5]),
    ("Hamburg DDK", [3855.0, 7880.0, 13882.5]),
    ("Tokyo JMH", [3622.5, 7795.0, 13988.5]),
    ("Valparaiso CBV", [4228.0, 8677.0, 17146.4]),
    ("Punta Arenas CBM", [4322.0, 8696.0]),
    ("Seoul HLL2", [3585.0, 5857.5, 7433.5, 9165.0, 13570.0]),
    ("Charleville VMC", [2628.0, 5100.0, 11030.0, 13920.0, 20469.0]),
    ("Wiluna VMW", [5755.0, 7535.0, 10555.0, 15615.0, 18060.0]),
]
NOAA = ("Boston NMF", "New Orleans NMG", "Point Reyes NMC", "Kodiak NOJ", "Honolulu KVM70")
FAX_TURN = {n: 270 for n in NOAA}          # NOAA sends its charts sideways: a quarter turn left (270 clockwise) reads the right way up;
                                           # the others as received until turned (Rotate keeps it per station)

def fax_turn(rows, w, deg):
    """rows (bytes, w long) turned deg clockwise (0, 90, 180 or 270) -> (rows, width)."""
    rows = [bytes(r[:w]).ljust(w, b"\x80") for r in rows]
    if deg == 90: return [bytes(c[::-1]) for c in zip(*rows)], len(rows)
    if deg == 180: return [r[::-1] for r in rows[::-1]], w
    if deg == 270: return [bytes(c) for c in zip(*rows)][::-1], len(rows)
    return rows, w

class Fm:
    """FM discriminator for audio tones: mixed down around f0, low-passed, the phase step per sample is the frequency."""
    def __init__(self, f0, cut=900.0):
        self.f0 = f0; self.h = _lp(cut, RX_RATE, 31); self.hist = [0j] * 31; self.ph = 0.0; self.prev = 0j
    def run(self, smp):
        w = 2 * math.pi * self.f0 / RX_RATE; ph = self.ph; hh = self.h; hist = self.hist; out = []; cos, sin, at = math.cos, math.sin, math.atan2
        k = RX_RATE / (2 * math.pi)
        for v in smp:
            hist.pop(0); hist.append(v * complex(cos(ph), -sin(ph))); ph += w
            z = sum(a * b for a, b in zip(hh, hist)); d = z * self.prev.conjugate(); self.prev = z
            out.append(self.f0 + (at(d.imag, d.real) * k if d.real or d.imag else 0.0))
        self.ph = ph % (2 * math.pi); return out

def _tone(x, f):
    """Power of frequency f in the list x (Goertzel)."""
    c = 2 * math.cos(2 * math.pi * f / RX_RATE); s1 = s2 = 0.0
    for v in x: s0 = v + c * s1 - s2; s2 = s1; s1 = s0
    return s1 * s1 + s2 * s2 - c * s1 * s2

class FaxMeter:
    """How much the audio looks like a fax signal, for comparing frequencies: the power per Hz in the fax band
    (1500-2300 Hz, where the signal sits on the 1.9 kHz-low dial) against a part of the passband a fax doesn't use
    (500-1100 Hz), in dB. Band noise reads about 0 dB; a fax signal (or test pattern) reads well above."""
    BANDS = ((1900.0, 800.0), (800.0, 600.0))                       # (centre, width) Hz: the fax band, the reference
    def __init__(self):
        self.l = threading.Lock(); self.co = []
        for f0, bw in self.BANDS:                                     # two identical biquad band-passes in a row per band
            w0 = 2 * math.pi * f0 / RX_RATE; al = math.sin(w0) / (2 * f0 / bw); a0 = 1 + al
            self.co.append((al / a0, -al / a0, -2 * math.cos(w0) / a0, (1 - al) / a0))
        self.reset()
    def reset(self):
        with self.l: self.z = [[0.0] * 8 for _ in self.BANDS]; self.p = [0.0] * len(self.BANDS); self.n = 0
    def feed(self, x):
        with self.l:
            for i, (b0, b2, a1, a2) in enumerate(self.co):
                x1, x2, y1, y2, u1, u2, v1, v2 = self.z[i]; acc = 0.0
                for v in x:
                    y = b0 * v + b2 * x2 - a1 * y1 - a2 * y2; x2, x1, y2, y1 = x1, v, y1, y
                    w = b0 * y + b2 * u2 - a1 * v1 - a2 * v2; u2, u1, v2, v1 = u1, y, v1, w
                    acc += w * w
                self.z[i] = [x1, x2, y1, y2, u1, u2, v1, v2]; self.p[i] += acc
            self.n += len(x)
    def score(self):
        """dB of the fax band over the reference, per Hz; None if under 1 s heard or no audio at all."""
        with self.l:
            if self.n < RX_RATE or self.p[1] <= 1e-6 * self.n: return None
            return 10 * math.log10((self.p[0] / self.BANDS[0][1]) / (self.p[1] / self.BANDS[1][1]))

class FaxRx:
    """Weather fax. state: "wait" (for the start tone), "phasing", "image". rows: the chart so far, one bytes per line.
    on_done(rx) when a chart ends (stop tone, Stop, or the length limit)."""
    MAX_LINES = 2400                                     # 20 minutes
    CUT = 600.0         # the discriminator's low-pass: +/- 600 Hz round 1900 (900 let in 1.5x the noise; 450 Hz blurs the 450 Hz stop tone)
    TONE_ON, TONE_OF = 0.15, (8, 12)                     # a start / stop tone: this strong in 8 of the last 12 quarter-seconds
    TONE_STRONG = (0.5, 5)        # a start tone that fades in and out (17 MHz, 2026-12-03: 84 % at its best, 5 of 12): 5 do when one reads 50 %
    PH_RUN = 10                                          # phasing lines in a row that end a chart (the next one is starting)
    PPM_STEP = 100e-6                                    # the most one phasing may move the clock correction (100 ppm)
    def __init__(self, on_done=None, ppm=0.0):
        self.l = threading.Lock(); self.on_done = on_done; self.fm = Fm(1900.0, self.CUT); self.ppm = ppm; self.reset()
    def nominal(self):
        """Samples a line, with the sound card's clock correction (ppm): measured at each phasing, kept by the bridge."""
        return RX_RATE * 60 / FAX_LPM * (1 + self.ppm / 1e6)
    def reset(self):
        self.state = "wait"; self.rows = []; self.buf = []; self.blk = []; self.apt = 0; self.stop_n = 0; self.h300 = []; self.h450 = []
        self.tpk = 0.0; self.thits = 0                 # the strongest start tone read while waiting (see tone_best)
        self.ph_at = []; self.drop_ph = False; self.pend = []; self.miss = 0; self.aligned = False; self.since = 0
        self.ph_lines = []; self.period = self.nominal(); self.start = None; self.why = ""; self.phased = False
        self.t0 = time.time(); self.how = "hand"         # when this chart started, and how: "tone", "phasing" or "hand"
    def start_now(self):
        """Start a chart at once (no start tone heard: tuned in the middle of one). Lines start where they happen to."""
        with self.l:
            self.state = "image"; self.rows = []; self.buf = []; self.period = self.nominal(); self.why = ""; self.frac = 0.0; self.skip = 0
            self.t0 = time.time(); self.how = "hand"
            self.ph_at = []; self.drop_ph = False; self.pend = []; self.miss = 0; self.aligned = False; self.since = 0; self.h300 = []; self.h450 = []
    def stop(self, why="stopped"):
        with self.l: self._end(why)
    def _end(self, why):
        if self.state == "image" and len(self.rows) >= 20:
            self.why = why
            if self.on_done: self.on_done(self)
        self.state = "wait"; self.buf = []; self.blk = []; self.apt = 0; self.stop_n = 0; self.h300 = []; self.h450 = []
    def tone_best(self, clear=False):
        """How close the start tone came while waiting: (strongest reading, most quarter-seconds of the last 12 above TONE_ON).
        A start tone counts at TONE_ON in TONE_OF[0] of TONE_OF[1]. clear: start counting again."""
        with self.l:
            r = (getattr(self, "tpk", 0.0), getattr(self, "thits", 0))
            if clear: self.tpk = 0.0; self.thits = 0
            return r
    def tone_words(self, clear=False):
        pk, n = self.tone_best(clear)
        return (f"the start tone read at most {pk * 100:.0f} %, above {self.TONE_ON * 100:.0f} % in {n} of {self.TONE_OF[1]} "
                f"quarter-seconds (a start needs {self.TONE_OF[0]}, or {self.TONE_STRONG[1]} when it reads {self.TONE_STRONG[0] * 100:.0f} %)")
    def _tone_seen(self, hist, p, strong=False):
        """A tone heard most of the time lately (noise breaks it up now and then: it needn't be there every quarter-second).
        hist: the last 12 readings. strong (the start tone): a tone that fades in and out still counts when it is strong at its
        best (noise alone reads a few %)."""
        hist.append(float(p)); del hist[:-self.TONE_OF[1]]
        n = sum(v > self.TONE_ON for v in hist)
        return n >= self.TONE_OF[0] or (strong and n >= self.TONE_STRONG[1] and max(hist) >= self.TONE_STRONG[0])
    def _ph_row(self, row):
        """-> where a phasing line's pulse is (pixel), or None. NOAA sends black lines with a short white pulse where the line
        starts: mostly black, and a narrow window (4 %) of white."""
        n = len(row); dark = sum(1 for v in row if v < 90) / n
        if dark < 0.5: return None                       # (only NOAA's kind mid-chart: white lines with a black mark at one place are
        x = row; w = n // 25                             #  just as often a chart's border or a grid line)
        acc = sum(x[:w]); best, bi = acc, 0
        for i in range(1, n):
            acc += x[(i + w - 1) % n] - x[i - 1]
            if acc > best: best, bi = acc, i
        return bi if best / w > 150 and best / w - sum(x) / n > 90 else None
    def feed(self, smp):
        with self.l:
            f = self.fm.run(smp)
            self.blk += f
            while len(self.blk) >= 3000:                   # 0.25 s blocks: listen for the start and stop tones
                b = self.blk[:3000]; del self.blk[:3000]; m = sum(b) / len(b); x = [v - m for v in b]; tot = sum(v * v for v in x) * 1500 + 1e-9
                p300 = _tone(x, 300) / tot; p450 = _tone(x, 450) / tot
                start = self._tone_seen(self.h300, p300, strong=self.state == "wait")   # (mid-chart: 8 of 12, as before)
                if self.state == "wait": self.tpk = max(getattr(self, "tpk", 0.0), p300); self.thits = max(getattr(self, "thits", 0), sum(v > self.TONE_ON for v in self.h300))
                if self.state != "image":
                    if start and self.state == "wait": self.state = "phasing"; self.ph = []; self.ph_on = False; self.t0 = time.time() - 2; self.how = "tone"
                    self.apt = self.apt + 1 if p300 < 0.1 else 0                 # (here: quarter-seconds since the start tone ended)
                    if self.state == "phasing" and self.apt >= 2 and not self.ph_started(): self.ph_go()
                else:
                    if self._tone_seen(self.h450, p450): self._end("stop tone"); return
                    if start:                                                    # the next chart's start tone, its stop tone lost in the noise
                        self._end("next chart"); self.state = "phasing"; self.ph = []; self.ph_on = False; self.apt = 0; self.h300 = [1.0] * 8
                        self.t0 = time.time() - 2; self.how = "tone"
                        continue
            if self.state == "phasing" and getattr(self, "ph_on", False):
                self.ph += f
                if len(self.ph) >= self.period * 30: self._phased()
            elif self.state == "image":
                if getattr(self, "skip", 0):                     # (still on the way to the first line's start)
                    k = min(self.skip, len(f)); f = f[k:]; self.skip -= k
                self.buf += f
                while len(self.buf) >= self.period:
                    n = int(self.period); seg = self.buf[:n]; del self.buf[:n]
                    if self.period - n: self.frac = getattr(self, "frac", 0.0) + self.period - n
                    if getattr(self, "frac", 0.0) >= 1 and self.buf: del self.buf[0]; self.frac -= 1
                    cl = [1500.0 if v < 1500 else 2300.0 if v > 2300 else v for v in seg]   # (a noise spike can't make a pixel black or white by itself)
                    row = bytes(max(0, min(255, int((sum(cl[int(i * n / FAX_W):max(int(i * n / FAX_W) + 1, int((i + 1) * n / FAX_W))]) /
                                                     max(1, int((i + 1) * n / FAX_W) - int(i * n / FAX_W)) - 1500) * 255 / 800))) for i in range(FAX_W))
                    if self._row(row): return
                    if len(self.rows) >= self.MAX_LINES: self._end("20 minutes"); return
    PH_WIN, PH_NEED, PH_NEAR = 12, 8, FAX_W // 50
    def _near(self, a, b): return min(abs(a - b), FAX_W - abs(a - b)) <= self.PH_NEAR
    def _row(self, row):
        """A chart line. Phasing lines in the middle of a chart (the next chart, its tones lost in the noise, or a chart joined
        part way through) end the chart, and their pulse lines the next one up: 8 of 12 lines in a row with the pulse in one
        place. Two phasings apart also give the sound card's clock error, so the slant is taken out. -> True if the chart ended."""
        at = self._ph_row(row); self.since = getattr(self, "since", 0) + 1
        if self.drop_ph:                                 # the rest of the phasing after a split: kept apart until the chart starts
            if at is not None and self._near(at, 0): self.pend = []; self.miss = 0; return False
            self.pend.append(row); self.miss += 1
            if self.miss < 5: return False
            self.drop_ph = False; self.rows.extend(self.pend); self.pend = []; return False
        self.rows.append(row)
        h = self.ph_at; h.append(at); del h[:-self.PH_WIN]
        hits = [a for a in h if a is not None]
        if len(hits) < self.PH_NEED: return False
        m = sorted(hits)[len(hits) // 2]; near = [a for a in hits if self._near(a, m)]
        if len(near) < self.PH_NEED: return False
        del self.rows[-len(h):]                          # (these lines are the next chart's phasing)
        if self.aligned and len(self.rows) < 40 and self._near(m, 0):   # the same phasing still going (a few noisy lines broke it up)
            self.ph_at = []; self.drop_ph = True; self.pend = []; self.miss = 0; self.rows.clear(); return False
        if len(self.rows) >= 20: self._end("next chart")
        d = m if m < FAX_W / 2 else m - FAX_W            # how far the line start has moved since the last phasing
        if getattr(self, "aligned", False) and self.since > 200:
            corr = d / FAX_W * self.period / self.since
            if abs(corr) < self.period * 0.002:
                corr = max(-self.period * self.PPM_STEP, min(self.period * self.PPM_STEP, corr))
                self.period += corr; self.ppm = (self.period / (RX_RATE * 60 / FAX_LPM) - 1) * 1e6
        if self.how != "tone" or time.time() - self.t0 > 90:            # (lined up on the phasing lines alone: its start tone was lost)
            self.t0 = time.time() - len(h) * 60 / FAX_LPM - 5; self.how = "phasing"
        self.state = "image"; self.rows = []; self.ph_at = []; self.drop_ph = True; self.pend = []; self.miss = 0
        self.phased = self.aligned = True; self.since = 0
        self.skip = int(round(m * self.period / FAX_W))  # the pulse marks where a line starts: lines from there on
        k = min(self.skip, len(self.buf)); del self.buf[:k]; self.skip -= k
        return True
    def ph_started(self): return getattr(self, "ph_on", False)
    def ph_go(self): self.ph_on = True; self.ph = []
    def _phased(self):
        """Phasing: every line has a short black pulse where the line starts. The pulse is found in each of the 30 phasing lines;
        a straight line through them gives the slant (the two sound cards' clocks) and where the chart's lines start."""
        n = int(self.period); data = self.ph; self.ph_on = False; w = n // 20
        prof = [0.0] * n
        for k in range(30):
            for i, v in enumerate(data[k * n:(k + 1) * n]): prof[i] += v
        def darkest(seg, lo, hi):                        # start of the w-wide window with the lowest sum, lo <= start < hi
            best, bi = 9e18, lo; acc = sum(seg[(lo + i) % len(seg)] for i in range(w))
            for i in range(lo, hi):
                if acc < best: best, bi = acc, i
                acc += seg[(i + w) % len(seg)] - seg[i % len(seg)]
            return bi
        orig = data
        if sum(prof) / (30 * n) < 1900:                 # NOAA's phasing is black with a white pulse: look for the brightest window instead
            data = [3800 - v for v in data]; prof = [30 * 3800 - v for v in prof]
        p = darkest(prof, 0, n)                          # roughly where the pulse is
        es = []
        for k in range(30):
            seg = data[k * n:(k + 1) * n] + data[(k + 1) * n:(k + 1) * n + n // 4]
            if len(seg) < n: break
            e = darkest(seg + seg[:w], max(0, p - n // 8), p + n // 8) if p >= n // 8 else darkest(seg + seg[:w], 0, p + n // 8)
            es.append((k, e))
        K = len(es); mk = sum(k for k, _ in es) / K; me = sum(e for _, e in es) / K
        S = sorted((e2 - e1) / (k2 - k1) for i, (k1, e1) in enumerate(es) for k2, e2 in es[i + 1:])
        sl = S[len(S) // 2]                              # the slant: the median of the slopes between every two lines (noise
                                                         # moves a few pulses a long way; a straight-line fit followed them)
        was = self.period - n; d = n * self.PPM_STEP     # a sound card's clock doesn't change: at most PPM_STEP from the last
        sl = max(was - d, min(was + d, sl))
        e0 = me - sl * mk; self.period = n + sl; self.phased = True
        self.ppm = (self.period / (RX_RATE * 60 / FAX_LPM) - 1) * 1e6        # (kept for the next chart, and for manual starts)
        first = e0 + 30 * sl                               # the first chart line's start, from the start of what follows phasing
        while first < 0: first += self.period
        rest = orig[30 * n:]; self.state = "image"; self.rows = []; self.frac = (first % 1)
        self.ph_at = []; self.drop_ph = True; self.pend = []; self.miss = 0; self.aligned = True; self.since = 0
        skip = int(first)
        if skip <= len(rest): self.buf = rest[skip:]; self.skip = 0
        else: self.buf = []; self.skip = skip - len(rest)

def fax_encode(rows, rate=12000, lpm=FAX_LPM, phasing=40, noaa=False, start=True, stop=True):
    """Test signal: start tone 5 s, phasing lines (white, a black pulse at the line start; noaa: black, a white pulse, as NOAA
    sends them), the rows (bytes, any width), stop tone. start / stop False leave the tones out."""
    out = []; ph = 0.0; two = 2 * math.pi / rate; spl = rate * 60 / lpm; t = 0.0; n = 0
    def tone(fr_of_i, count):
        nonlocal ph, n
        for i in range(count):
            ph += two * fr_of_i(i); out.append(math.sin(ph))
    if start: tone(lambda i: 1500 + 800 * ((i * 600 // rate) % 2), 5 * rate)          # 300 Hz black/white
    pulse, rest = (2300, 1500) if noaa else (1500, 2300)
    for k in range(phasing):
        t += spl; m = int(round(t)) - n; n += m
        tone(lambda i: pulse if i < m * 0.05 else rest, m)
    for r in rows:
        t += spl; m = int(round(t)) - n; n += m; w = len(r)
        tone(lambda i: 1500 + 800 * r[min(w - 1, i * w // m)] / 255, m)
    if stop: tone(lambda i: 1500 + 800 * ((i * 900 // rate) % 2), 5 * rate)            # 450 Hz
    tone(lambda i: 1500, 3 * rate)
    return out


# ---------------------------------------------------------------- NAVTEX
NAV_LTRS = {0x17: "J", 0x1B: "F", 0x1D: "C", 0x1E: "K", 0x27: "W", 0x2B: "Y", 0x2D: "P", 0x2E: "Q", 0x35: "G", 0x39: "M", 0x3A: "X",
            0x3C: "V", 0x47: "A", 0x4B: "S", 0x4D: "I", 0x4E: "U", 0x53: "D", 0x55: "R", 0x56: "E", 0x59: "N", 0x5C: " ", 0x63: "Z",
            0x65: "L", 0x69: "H", 0x6C: "\n", 0x71: "O", 0x72: "B", 0x74: "T", 0x78: "\r"}
NAV_FIGS = {0x17: "'", 0x1B: "!", 0x1D: ":", 0x1E: "(", 0x27: "2", 0x2B: "6", 0x2D: "0", 0x2E: "1", 0x35: "&", 0x39: ".", 0x3A: "/",
            0x3C: ";", 0x47: "-", 0x4B: "\a", 0x4D: "8", 0x4E: "7", 0x53: "$", 0x55: "4", 0x56: "3", 0x59: ",", 0x5C: " ", 0x63: '"',
            0x65: ")", 0x69: "#", 0x6C: "\n", 0x71: "9", 0x72: "?", 0x74: "5", 0x78: "\r"}
NAV_LTRS_SH, NAV_FIGS_SH, NAV_ALPHA, NAV_BETA, NAV_C32, NAV_REP = 0x5A, 0x36, 0x0F, 0x33, 0x6A, 0x66
NAV_VALID = {c for c in range(128) if bin(c).count("1") == 4}
NAV_SPECIAL = {NAV_LTRS_SH, NAV_FIGS_SH, NAV_ALPHA, NAV_BETA, NAV_C32, NAV_REP}
NAVTEX_FREQS = [("518 kHz (international, English)", 518.0), ("490 kHz (national languages)", 490.0), ("4209.5 kHz (HF)", 4209.5)]

class NavRx:
    """NAVTEX: FSK at f +/- 85 Hz, bit clock recovered from the transitions, character framing found by the codes that are
    valid (exactly four 1 bits), each character taken from its first copy or, if that is damaged, its repeat 35 bits later.
    text: everything decoded; msgs: the messages (ZCZC ... NNNN) by id, newest first."""
    def __init__(self, f=1000.0, on_msg=None):
        self.l = threading.Lock(); self.on_msg = on_msg; self.text = ""; self.msgs = []; self.set_f(f)
    def set_f(self, f):
        self.f = float(f); self.pm = self.ps = 0.0; self.am = []; self.as_ = []; self.sm = self.ss = 0.0
        self.spb = RX_RATE / 100.0; self.t = 0.0; self.last = 0.0; self.bits = []; self.phase = None; self.par = None; self.figs = False
        self.q = 0.0; self.cur = ""; self.pos = 0
    def feed(self, smp):
        with self.l:
            wm = 2 * math.pi * (self.f + 85) / RX_RATE; ws = 2 * math.pi * (self.f - 85) / RX_RATE; L = 60
            for v in smp:
                self.am.append(v * complex(math.cos(self.pm), -math.sin(self.pm))); self.as_.append(v * complex(math.cos(self.ps), -math.sin(self.ps)))
                self.pm += wm; self.ps += ws
                if len(self.am) > L: self.sm -= self.am.pop(0); self.ss -= self.as_.pop(0)
                self.sm += self.am[-1]; self.ss += self.as_[-1]
                d = abs(self.sm) - abs(self.ss)               # > 0: mark (1)
                self.t += 1
                if (d > 0) != (self.last > 0):                 # a transition: it belongs halfway between two bit samples
                    self.t -= 0.08 * (self.t - self.spb / 2)
                self.last = d
                if self.t >= self.spb: self.t -= self.spb; self.bits.append(1 if d > 0 else 0); self._bit()
            self.pm %= 2 * math.pi; self.ps %= 2 * math.pi
    def _bit(self):
        b = self.bits
        if len(b) > 7 * 40: del b[:7]; self.pos = max(0, self.pos - 7)
        if self.phase is None or len(b) % 7 == 0 and self.q < 0.6:   # framing: the bit offset with the most valid codes
            if len(b) >= 7 * 24:
                sc = [sum(1 for k in range(p, len(b) - 6, 7) if self._code(k) in NAV_VALID) for p in range(7)]
                p = max(range(7), key=lambda i: sc[i]); n = (len(b) - p) // 7
                if sc[p] >= 0.8 * n:
                    if self.phase != p: self.phase = p; self.par = None; self.pos = p
        if self.phase is None: return
        while self.pos + 7 * 6 <= len(b):                    # a group and its repeat five groups on
            g = self.pos // 7
            if self.par is None:                             # which groups are first copies: those whose repeat follows 5 later
                gs = [self._code(self.pos + 7 * i) for i in range(6)]
                if gs[0] in NAV_VALID and gs[0] == gs[5] and gs[0] not in (NAV_ALPHA, NAV_REP): self.par = 0
                elif self.pos + 7 * 7 <= len(b) and self._code(self.pos + 7) == self._code(self.pos + 42) and self._code(self.pos + 7) in NAV_VALID - {NAV_ALPHA, NAV_REP}:
                    self.pos += 7; self.par = 0
                else: self.pos += 7; continue
            a = self._code(self.pos); r = self._code(self.pos + 35)
            c = a if a in NAV_VALID else r if r in NAV_VALID else None
            self.q = 0.95 * self.q + 0.05 * (1.0 if a in NAV_VALID else 0.0)
            self._char(c); self.pos += 14
    def _code(self, k): return sum(self.bits[k + i] << i for i in range(7))
    def _char(self, c):
        if c is None: self._out("_"); return
        if c == NAV_LTRS_SH: self.figs = False; return
        if c == NAV_FIGS_SH: self.figs = True; return
        if c in NAV_SPECIAL: return
        ch = (NAV_FIGS if self.figs else NAV_LTRS).get(c)
        if ch is None or ch == "\r" or ch == "\a": return
        self._out(ch)
    def _out(self, ch):
        self.text = (self.text + ch)[-20000:]; self.cur += ch
        i = self.cur.find("ZCZC")
        if i > 0: self.cur = self.cur[i:]
        elif i < 0 and len(self.cur) > 4000: self.cur = self.cur[-4:]
        if self.cur.startswith("ZCZC") and "NNNN" in self.cur:
            m = self.cur[:self.cur.index("NNNN") + 4]; self.cur = self.cur[self.cur.index("NNNN") + 4:]
            hdr = m[5:9] if len(m) > 9 else ""
            known = any(x["id"] == hdr for x in self.msgs)
            if not known and hdr:
                self.msgs.insert(0, {"id": hdr, "station": hdr[:1], "type": hdr[1:2], "text": m.strip()}); del self.msgs[200:]
                if self.on_msg: self.on_msg(self.msgs[0])
    def quality(self): return round(100 * self.q)

def nav_encode(text, f=1000.0, rate=12000):
    """Test signal: phasing, then text in FEC (each character, then the repeat of the one two pairs back), shifts as needed."""
    inv = {v: k for k, v in NAV_LTRS.items()}; invf = {v: k for k, v in NAV_FIGS.items()}
    codes = [NAV_LTRS_SH]; figs = False
    for ch in text.upper():
        if ch in inv and ch not in invf or ch in " \n\r":
            if figs and ch not in " \n\r": codes.append(NAV_LTRS_SH); figs = False
            codes.append(inv[ch])
        elif ch in invf:
            if not figs: codes.append(NAV_FIGS_SH); figs = True
            codes.append(invf[ch])
    seq = [NAV_REP, NAV_ALPHA] * 30
    for i, c in enumerate(codes): seq += [c, codes[i - 2] if i >= 2 else NAV_ALPHA]
    for i in range(2): seq += [NAV_C32, codes[len(codes) - 2 + i]]
    seq += [NAV_ALPHA] * 20
    out = []; ph = 0.0; spb = rate / 100; t = 0.0; n = 0
    for c in seq:
        for i in range(7):
            t += spb; m = int(round(t)) - n; n += m; fr = f + 85 if (c >> i) & 1 else f - 85
            for _ in range(m): ph += 2 * math.pi * fr / rate; out.append(math.sin(ph))
    return out


# ---------------------------------------------------------------- WWV / WWVH time code (100 Hz subcarrier, one bit a second)
# Tuned 1 kHz below the carrier (USB), the carrier is a 1000 Hz tone and the 100 Hz subcarrier shows as 900 and 1100 Hz. Each
# second the subcarrier is high from 30 ms after the tick until 200 ms (0), 500 ms (1) or 800 ms (a position marker); second 0
# has none. Markers at seconds 9, 19, 29, 39, 49 and 59. Layout as NIST publishes it (WWV / WWVH digital time code).
WWV_FREQS = [2500, 5000, 10000, 15000, 20000, 25000]     # kHz (WWVH: 2.5, 5, 10, 15)

class WwvRx:
    """The subcarrier is a steady 100 Hz tone, so its 10 ms pieces are added keeping their phase: that lifts it out of noise
    that hides it in any one piece. Folding the seconds finds where they start and the subcarrier's phase; each second is then
    read in four stretches: always on (30-200 ms), on for a 1 (200-500), on for a marker (500-800), always off (820-980)."""
    def __init__(self, on_time=None):
        self.l = threading.Lock(); self.on_time = on_time; self.reset()
    def reset(self):
        self.ph = 0.0; self.z1 = self.z2 = 0j; self.dc = 0.0; self.p100 = 0.0; self.acc = 0j; self.na = 0
        self.cv = []; self.base = 0; self.fold = [0.0] * 100; self.off = None; self.ref = 1 + 0j; self.hi = self.lo = None
        self.sym = []; self.soft = []; self.frame = None; self.last = None; self.good = 0; self.level = 0.0; self.now = None; self.done_to = 0
    def feed(self, smp, now=None):
        """now: the wall-clock time of the last sample."""
        with self.l:
            w = 2 * math.pi * 1000 / RX_RATE; k = 1 - math.exp(-2 * math.pi * 250 / RX_RATE); w1 = 2 * math.pi * 100 / RX_RATE
            ph, z1, z2, dc, p1, acc, na = self.ph, self.z1, self.z2, self.dc, self.p100, self.acc, self.na; cos, sin = math.cos, math.sin
            for v in smp:
                z1 += k * (v * complex(cos(ph), -sin(ph)) - z1); z2 += k * (z1 - z2); ph += w
                e = abs(z2); dc += 0.002 * (e - dc)
                acc += (e - dc) * complex(cos(p1), -sin(p1)); p1 += w1; na += 1
                if na == 120:
                    self.cv.append(acc); acc = 0j; na = 0
                    n = self.base + len(self.cv) - 1; self.fold[n % 100] = 0.98 * self.fold[n % 100] + abs(self.cv[-1]) ** 2   # power, about 50 s
                    if n % 100 == 99: self.now = now; self._second()
            self.ph, self.z1, self.z2, self.dc, self.p100, self.acc, self.na = ph % (2 * math.pi), z1, z2, dc, p1 % (2 * math.pi), acc, na
            if len(self.cv) > 6000: d = len(self.cv) - 3000; del self.cv[:d]; self.base += d
    def _sum(self, a, b): return sum(self.fold[(a + j) % 100] for j in range(b - a))
    def _second(self):
        f = self.fold
        best, r = -1.0, 0
        for i in range(100):                              # the start: strong steady part, quiet end (power, folded over the seconds)
            v = self._sum(i + 3, i + 20) / 17 - self._sum(i + 75, i + 98) / 23
            if v > best: best, r = v, i
        on = self._sum(r + 3, r + 20) / 17; quiet = self._sum(r + 75, r + 98) / 23 + 1e-9
        self.level = 10 * math.log10(max(on, 1e-9) / quiet)
        if self.level < 1.5: self.off = None; return
        self.off = r
        # read each whole second not read yet: exactly 100 bins on from the last, nudged at most 2 bins towards the fold
        end = self.base + len(self.cv)
        if not self.done_to:
            s = end - 200; s -= (s - r) % 100; self.done_to = s
        while self.done_to + 100 <= end:
            s = self.done_to
            if s >= self.base: self._read(s)
            nxt = s + 100; d = ((r - nxt) % 100 + 50) % 100 - 50
            if abs(d) > 6:                                # the seconds start somewhere else now (another signal, or WWV after
                self.soft.clear(); self.frame = None      # something else): what was read before doesn't belong to its minutes
                self.done_to = nxt + d
            else: self.done_to = nxt + max(-2, min(2, d))
    def _read(self, s):
        a = s - self.base; c = self.cv
        on = sum(c[a + j] for j in range(3, 20)); ref = (on / abs(on)).conjugate() if abs(on) else 1    # this second's own phase
        part = lambda x, y: (sum(c[a + j] for j in range(x, y)) * ref).real / (y - x)
        A, B, C, D = abs(on) / 17, part(22, 48), part(52, 78), part(82, 98)
        self.hi = A if self.hi is None else 0.9 * self.hi + 0.1 * A
        self.lo = abs(D) if self.lo is None else 0.9 * self.lo + 0.1 * abs(D)
        mid = (A + D) / 2                                    # this second's own on and off: fading doesn't move it
        sym = "-" if A < 0.35 * self.hi else "P" if C > mid else "1" if B > mid else "0"
        self.sym.append(sym); del self.sym[:-130]
        span = A - D                                         # soft values in -1..1: > 0 leans to 1 / to a marker; 0 if nothing heard
        ok = self.hi > 0 and A >= 0.35 * self.hi and span > 0.2 * self.hi
        cl = lambda v: max(-1.0, min(1.0, v))
        self.soft.append((cl((B - D) / span - 0.5) if ok else 0.0, cl((C - D) / span - 0.5) if ok else 0.0, 1.0 if ok else -1.0, self.now))
        del self.soft[:-600]
        self._frame()
    def _frame(self):
        """Soft decoding over the last few minutes: the minute's frame from where the markers line up best (every ten seconds,
        and a second 0 with no subcarrier after the last), then each field from its bits added up over the minutes (hour, day,
        year stay the same; the minute goes up by one)."""
        S = self.soft; n = len(S)
        if n < 130: return
        best, k0 = -9e9, 0
        for k in range(60):                                  # second 0 of the minute at positions k, k+60, ...
            sc = 0.0
            for i in range(k, n, 60):                         # markers at 9, 19 ... 59 of the minute before; second 0 silent
                for m in (9, 19, 29, 39, 49, 59): sc += S[i - 60 + m][1] if i - 60 + m >= 0 else 0
                if i < n: sc += 2.0 if S[i][2] < 0 else -1.0 - max(0.0, S[i][1])
            if sc > best: best, k0 = sc, k
        starts = [i for i in range(k0, n - 59, 60)           # whole minutes heard that look like WWV: second 0 silent, markers there
                  if S[i][2] < 0 and sum(S[i + m][1] for m in (9, 19, 29, 39, 49, 59)) > 1.2]
        if len(starts) < 2: return
        M = starts[-4:]                                       # up to four minutes
        bit = lambda j: sum(S[i + j][0] for i in M)
        val = lambda pairs: sum(w for j, w in pairs if bit(j) > 0)
        HR = [(20, 1), (21, 2), (22, 4), (23, 8), (25, 10), (26, 20)]
        DOY = [(30, 1), (31, 2), (32, 4), (33, 8), (35, 10), (36, 20), (37, 40), (38, 80), (40, 100), (41, 200)]
        YR = [(4, 1), (5, 2), (6, 4), (7, 8), (51, 10), (52, 20), (53, 40), (54, 80)]
        # every bit clearly one way (a clean bit is about +-0.5 a minute): no time shown from a bit that is only a guess
        if min(abs(bit(j)) for j, _ in HR + DOY + YR) < 0.2 * len(M): return
        hr, doy, yr = val(HR), val(DOY), val(YR)
        dut = (1 if bit(50) > 0 else -1) * (0.1 * (bit(56) > 0) + 0.2 * (bit(57) > 0) + 0.4 * (bit(58) > 0))
        MW = [(10, 1), (11, 2), (12, 4), (13, 8), (15, 10), (16, 20), (17, 40)]
        def mscore(m):                                        # the last minute is m; the one before m-1, ...
            sc = 0.0
            for back, i in enumerate(reversed(M)):
                v = (m - back) % 60; d = [v % 10 & 1, v % 10 >> 1 & 1, v % 10 >> 2 & 1, v % 10 >> 3 & 1, v // 10 & 1, v // 10 >> 1 & 1, v // 10 >> 2 & 1]
                sc += sum(S[i + j][0] * (1 if x else -1) for (j, _), x in zip(MW, d))
            return sc
        mi = max(range(60), key=mscore)
        if not (hr < 24 and 1 <= doy <= 366): return
        last = M[-1]
        t = {"minute": mi, "hour": hr, "doy": doy, "year": 2000 + yr, "dut1": round(dut, 1), "minutes_used": len(M),
             "heard_at": S[last][3], "markers": round(best / max(1, len(range(k0, n, 60))), 2)}
        if t != self.frame:
            self.frame = t; self.last = t; self.good = len(M)
            if self.on_time: self.on_time(t)
    def state(self):
        with self.l:
            return {"level": round(self.level, 1), "locked": self.off is not None, "symbols": "".join(self.sym[-60:]), "time": self.last,
                    "confirmed": self.good}

def acc_last(cv): return cv[-1]
