"""SSTV for the FT-897D bridge: picture -> audio (Robot 36, Martin M1, Scottie S1, PD120), with the VIS header.

Pure Python, no numpy. A picture is rows of (r, g, b) tuples at the mode's size (the page scales and crops it and puts the
call sign on it). The audio is a continuous-phase tone whose frequency follows the timing table of each mode:
1200 Hz sync, 1500 Hz black ... 2300 Hz white.

    s = Sstv("scottie1"); pcm = s.audio(rows, rate=48000)        # S16LE bytes, the whole transmission
"""
import math

MODES = {
    # name: (VIS code, width, height, label)
    "robot36": (8, 320, 240, "Robot 36"),
    "martin1": (44, 320, 256, "Martin M1"),
    "scottie1": (60, 320, 256, "Scottie S1"),
    "pd120": (95, 640, 496, "PD120"),
}

def lum(v): return 1500.0 + 800.0 * max(0, min(255, v)) / 255.0
def ycc(r, g, b):
    """ITU-R BT.601 as SSTV uses it: Y 16-235, R-Y and B-Y 16-240 around 128."""
    y = 16 + (65.738 * r + 129.057 * g + 25.064 * b) / 256
    ry = 128 + (112.439 * r - 94.154 * g - 18.285 * b) / 256
    by = 128 + (-37.945 * r - 74.494 * g + 112.439 * b) / 256
    return y, ry, by


class Sstv:
    def __init__(self, mode):
        if mode not in MODES: raise ValueError("unknown SSTV mode")
        self.mode = mode; self.vis, self.w, self.h, self.label = MODES[mode]

    def seconds(self):
        """How long the transmission lasts (with the VIS header), for the page to show before sending."""
        return sum(ms for _, ms in self._plan(None)) / 1000

    def _vis(self):
        out = [(1900, 300), (1200, 10), (1900, 300), (1200, 30)]
        bits = [(self.vis >> i) & 1 for i in range(7)]
        out += [(1100 if b else 1300, 30) for b in bits]
        out += [(1100 if sum(bits) % 2 else 1300, 30), (1200, 30)]     # even parity, stop bit
        return out

    def _scan(self, vals, ms):
        """A run of pixels (0-255 each) spread evenly over ms."""
        d = ms / len(vals); return [(lum(v), d) for v in vals]

    def _plan(self, rows):
        """(Hz, ms) segments for the whole picture. rows None: only the timing (for seconds())."""
        w, h = self.w, self.h
        px = lambda y: rows[y] if rows else [(0, 0, 0)] * w
        out = self._vis(); m = self.mode
        if m == "martin1":
            for y in range(h):
                r = px(y); out += [(1200, 4.862), (1500, 0.572)]
                for c in (1, 2, 0):                                  # green, blue, red
                    out += self._scan([p[c] for p in r], 146.432) + [(1500, 0.572)]
        elif m == "scottie1":
            out.append((1200, 9.0))                                  # the first line's sync
            for y in range(h):
                r = px(y)
                out += [(1500, 1.5)] + self._scan([p[1] for p in r], 138.24) + [(1500, 1.5)] + self._scan([p[2] for p in r], 138.24)
                out += [(1200, 9.0), (1500, 1.5)] + self._scan([p[0] for p in r], 138.24)
        elif m == "robot36":
            for y in range(h):
                c = [ycc(*p) for p in px(y)]
                out += [(1200, 9.0), (1500, 3.0)] + self._scan([v[0] for v in c], 88.0)
                if y % 2 == 0:   # R-Y, averaged with the next line (the receiver shares it between the two)
                    nxt = [ycc(*p) for p in px(min(y + 1, h - 1))]
                    out += [(1500, 4.5), (1900, 1.5)] + self._scan([(a[1] + b[1]) / 2 for a, b in zip(c[::2], nxt[::2])], 44.0)
                else:
                    prv = [ycc(*p) for p in px(y - 1)]
                    out += [(2300, 4.5), (1900, 1.5)] + self._scan([(a[2] + b[2]) / 2 for a, b in zip(c[::2], prv[::2])], 44.0)
        elif m == "pd120":
            for y in range(0, h, 2):
                a = [ycc(*p) for p in px(y)]; b = [ycc(*p) for p in px(y + 1)]
                out += [(1200, 20.0), (1500, 2.08)] + self._scan([v[0] for v in a], 121.6)
                out += self._scan([(p[1] + q[1]) / 2 for p, q in zip(a, b)], 121.6) + self._scan([(p[2] + q[2]) / 2 for p, q in zip(a, b)], 121.6)
                out += self._scan([v[0] for v in b], 121.6)
        return out

    def audio(self, rows, rate=48000, amp=0.5):
        """The whole transmission as S16LE bytes. Timing is kept exact over the picture (no drift from rounding)."""
        if len(rows) != self.h or any(len(r) != self.w for r in rows): raise ValueError(f"the picture must be {self.w} x {self.h}")
        out = bytearray(); ph = 0.0; t = 0.0; n = 0; full = amp * 32767; two = 2 * math.pi / rate
        for hz, ms in self._plan(rows):
            t += ms * rate / 1000; k = int(round(t)) - n; n += k; w = two * hz
            for _ in range(k):
                ph += w
                v = int(full * math.sin(ph)); out += bytes((v & 0xFF, (v >> 8) & 0xFF))
            ph %= 2 * math.pi
        return bytes(out)


def test_card(w, h, call="N0CALL"):
    """Colour bars with a grey ramp below: a picture to send when there is no camera, and for tests."""
    bars = [(255, 255, 255), (255, 255, 0), (0, 255, 255), (0, 255, 0), (255, 0, 255), (255, 0, 0), (0, 0, 255), (0, 0, 0)]
    rows = []
    for y in range(h):
        if y < h * 3 // 4: rows.append([bars[x * 8 // w] for x in range(w)])
        else: rows.append([(x * 255 // (w - 1),) * 3 for x in range(w)])
    return rows


class SstvTx:
    """The transmission made a frame at a time (for tx_loop), from the same timing plan as Sstv.audio."""
    def __init__(self, mode, rows, rate=48000):
        s = Sstv(mode)
        if len(rows) != s.h or any(len(r) != s.w for r in rows): raise ValueError(f"the picture must be {s.w} x {s.h}")
        self.plan = s._plan(rows); self.rate = rate; self.i = 0; self.left = 0; self.hz = 0.0; self.t = 0.0; self.n = 0
        self.ph = 0.0; self.done = False; self.total = sum(ms for _, ms in self.plan) / 1000; self.label = s.label
    def progress(self): return min(1.0, self.n / self.rate / self.total)
    def frame(self, n, amp):
        out = bytearray(2 * n)
        if self.done: return bytes(out)
        full = amp * 32767; two = 2 * math.pi / self.rate
        for k in range(n):
            while self.left <= 0:
                if self.i >= len(self.plan): self.done = True; return bytes(out)
                self.hz, ms = self.plan[self.i]; self.i += 1
                self.t += ms * self.rate / 1000; self.left = int(round(self.t)) - self.n
            self.ph += two * self.hz
            if self.ph > 2 * math.pi: self.ph -= 2 * math.pi
            v = int(full * math.sin(self.ph)); out[2 * k] = v & 0xFF; out[2 * k + 1] = (v >> 8) & 0xFF
            self.left -= 1; self.n += 1
        return bytes(out)


# ---------------------------------------------------------------- receiving
RX_RATE = 12000                     # rx_loop's 48 kHz averaged in fours
VIS_MODE = {v[0]: k for k, v in MODES.items()}
# per mode: line length (ms), sync length (ms), and where each channel starts and how long it lasts, from the sync's start
LINES = {
    "martin1": (446.446, 4.862, [("g", 5.434, 146.432), ("b", 152.438, 146.432), ("r", 299.442, 146.432)]),
    "scottie1": (428.22, 9.0, [("g", -279.48 + 1.5, 138.24), ("b", -279.48 + 141.24, 138.24), ("r", 10.5, 138.24)]),
    "robot36": (150.0, 9.0, [("y", 12.0, 88.0), ("c", 106.0, 44.0)]),
    "pd120": (508.48, 20.0, [("y0", 22.08, 121.6), ("cr", 143.68, 121.6), ("cb", 265.28, 121.6), ("y1", 386.88, 121.6)]),
}

def _clip(v): return 0 if v < 0 else 255 if v > 255 else int(v)
def rgb(y, cr, cb):
    y -= 16; cr -= 128; cb -= 128
    return (_clip(1.164 * y + 1.596 * cr), _clip(1.164 * y - 0.813 * cr - 0.392 * cb), _clip(1.164 * y + 2.017 * cb))

def png(rows):
    """rows of (r, g, b) -> PNG bytes (no libraries needed)."""
    import struct, zlib
    h, w = len(rows), len(rows[0])
    raw = b"".join(b"\0" + bytes(c for p in r for c in p) for r in rows)
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ch(b"IDAT", zlib.compress(raw, 6)) + ch(b"IEND", b"")


class SstvRx:
    """Feed 12 kHz samples; when a VIS header is heard, the picture builds in self.rows (self.mode, self.done). on_done(rx) is
    called with the finished (or abandoned) picture. FM demodulation: mixed down around 1700 Hz, low-passed, the phase step
    per sample is the frequency."""
    def __init__(self, on_done=None):
        import array, threading
        self.l = threading.Lock(); self.on_done = on_done
        self.h = _lp(900.0, RX_RATE, 31); self.hist = [0j] * len(self.h); self.ph = 0.0; self.prev = 0j
        self.f = array.array("f"); self.base = 0                     # frequency stream, samples since start = base + index
        self.ms = []; self.acc = 0.0; self.na = 0                    # 1 ms averages, for the VIS header
        self.reset()
    def reset(self):
        self.mode = None; self.rows = []; self.done = False; self.state = "vis"; self.edge = None; self.sync = None
        self.started = None; self.vis_code = None
    def _px(self, t0, dur, w):
        """w pixel values (0-255) from the frequency stream between sample positions t0 and t0 + dur."""
        f = self.f; b = self.base; out = []
        for i in range(w):
            a = int(t0 + dur * i / w) - b; e = max(a + 1, int(t0 + dur * (i + 1) / w) - b)
            seg = f[a:e] if 0 <= a and e <= len(f) else None
            v = sum(seg) / len(seg) if seg else 1500.0
            out.append((v - 1500.0) * 255 / 800)
        return out
    def feed(self, smp):
        with self.l:
            w = 2 * math.pi * 1700 / RX_RATE; ph = self.ph; hh = self.h; hist = self.hist; cos, sin = math.cos, math.sin
            for v in smp:
                hist.pop(0); hist.append(v * complex(cos(ph), -sin(ph))); ph += w
                z = sum(a * b for a, b in zip(hh, hist))
                d = z * self.prev.conjugate(); self.prev = z
                fr = 1700 + (math.atan2(d.imag, d.real) * RX_RATE / (2 * math.pi) if abs(d) > 1e-9 else 0.0)
                fr = 1000.0 if fr < 1000 else 2500.0 if fr > 2500 else fr
                self.f.append(fr); self.acc += fr; self.na += 1
                if self.na == RX_RATE // 1000:
                    self.ms.append(self.acc / self.na); self.acc = 0.0; self.na = 0
                    if len(self.ms) > 2000:
                        del self.ms[:1000]
                        if self.edge is not None: self.edge -= 1000             # (a header being read keeps its place)
                    if self.state == "vis": self._vis()
            self.ph = ph % (2 * math.pi)
            if self.state == "img": self._lines()
            keep = int(RX_RATE * 1.2) if self.state == "vis" else None    # while waiting: only the last ~1 s
            if keep and len(self.f) > 4 * keep: d = len(self.f) - keep; del self.f[:d]; self.base += d
    def _vis(self):
        m = self.ms; n = len(m)
        if self.edge is None:
            if n > 260 and 1100 < sum(m[-5:]) / 5 < 1300 and sum(1 for x in m[-210:-15] if 1750 < x < 2050) >= 0.8 * 195: self.edge = n - 5
            return
        k = n - self.edge
        if k == 25 and not 1100 < sum(m[-12:]) / 12 < 1300: self.edge = None; return  # the 10 ms break, not the 30 ms start bit
        if k < 300: return
        e = self.edge
        bit = lambda i: sum(m[e + 30 + 30 * i + 8:e + 30 + 30 * i + 22]) / 14
        bits = [bit(i) for i in range(8)]; stop = sum(m[e + 278:e + 292]) / 14
        self.edge = None
        if not all(1050 < b < 1350 for b in bits) or not 1100 < stop < 1300: return
        v = [1 if b < 1200 else 0 for b in bits]
        if sum(v) % 2: return                                                         # parity
        code = sum(v[i] << i for i in range(7)); mode = VIS_MODE.get(code)
        if not mode: return
        self.mode = mode; self.vis_code = code; s = Sstv(mode); self.w, self.hgt = s.w, s.h; self.state = "img"; self.rows = []
        self.done = False                                                             # (a new picture: the last one finished, this one has not)
        start = self.base + len(self.f) - int(RX_RATE * (k - 300) / 1000)              # the picture starts after the stop bit
        L, sl, _ = LINES[mode]; self.period = L * RX_RATE / 1000; self.nominal = self.period; self.line = 0
        self.sync = start + (9.0 + 279.48 if mode == "scottie1" else 0) * RX_RATE / 1000  # (Scottie: the first sync comes mid-line)
        import time as _t; self.started = _t.time(); self.pend = None
    def _find_sync(self, t):
        """The sync's start near t: where the mean over the sync length is lowest (closest to 1200 Hz)."""
        L, sl, _ = LINES[self.mode]; n = int(sl * RX_RATE / 1000); best, bt = 9e9, t; f = self.f; b = self.base
        for dt in range(-int(RX_RATE * 0.004), int(RX_RATE * 0.004) + 1):
            a = int(t + dt) - b
            if a < 0 or a + n > len(f): continue
            v = sum(f[a:a + n]) / n
            if v < best: best, bt = v, t + dt
        return bt if best < 1450 else t
    def _lines(self):
        L, sl, ch = LINES[self.mode]; per = RX_RATE / 1000
        while not self.done:
            t = self.sync; end = t + max(o + d for _, o, d in ch) * per + 0.006 * RX_RATE
            if self.base + len(self.f) < end: return
            if self.line: t = self._find_sync(t)
            if self.line > 1:
                got = t - self.prev_sync; self.period += 0.15 * (max(self.nominal * 0.995, min(self.nominal * 1.005, got)) - self.period)
            self.prev_sync = t
            c = {k: self._px(t + o * per, d * per, self.w) for k, o, d in ch}
            if self.mode in ("martin1", "scottie1"): self.rows.append([(_clip(r), _clip(g), _clip(b)) for r, g, b in zip(c["r"], c["g"], c["b"])])
            elif self.mode == "pd120":
                for yk in ("y0", "y1"):
                    self.rows.append([rgb(y, r, b) for y, r, b in zip(c[yk], c["cr"], c["cb"])])
            else:   # robot36: chroma at half width, R-Y on even lines, B-Y on odd ones; a pair of lines at a time
                y = c["y"]; cc = c["c"]
                if self.line % 2 == 0: self.pend = (y, cc)
                else:
                    y0, cr = self.pend; self.rows += [[rgb(a, r, b) for a, r, b in zip(yy, cr, cc)] for yy in (y0, y)]
            self.line += 1; self.sync = t + self.period
            if len(self.rows) >= self.hgt: self.rows = self.rows[:self.hgt]; self._finish()
    def _finish(self):
        self.done = True; self.state = "vis"
        if self.on_done: self.on_done(self)
        keep = int(RX_RATE * 1.2); d = len(self.f) - keep
        if d > 0: del self.f[:d]; self.base += d
    def abandon(self):
        """Stop the picture being received (keeping what came in) and listen for the next header."""
        with self.l:
            if self.state == "img" and self.rows: self._finish()
            self.state = "vis"


def _lp(cut, rate, taps):
    m = (taps - 1) / 2; h = []
    for i in range(taps):
        x = i - m; s = 2 * cut / rate * (1 if x == 0 else math.sin(2 * math.pi * cut / rate * x) / (2 * math.pi * cut / rate * x))
        h.append(s * (0.54 - 0.46 * math.cos(2 * math.pi * i / (taps - 1))))
    g = sum(h); return [v / g for v in h]
