"""W5PL FT-897D network radio - waterfall ID (used by ft897-netbridge.py).

Text that shows up on the other station's waterfall. The text is drawn in a 5 x 7 font; every column of the bitmap is a tone
(two tones side by side, for bolder letters) between F_LO and F_HI, every row a moment in time, so a waterfall draws the
letters. Waterfalls scroll down (the newest at the top), so the bottom row goes out first and the text reads upright.

It always ends with the station's call sign in Morse (CW, 20 WPM, at CW_HZ): the waterfall picture is not an
identification in itself, the CW is. Stop skips the rest of the picture but never the CW ID.

Made at 12 kHz in pure Python (the Pi has no numpy), then up to 48 kHz; the radio's SSB filter removes the rest.
"""
import array, math, random

F_LO, F_HI = 900.0, 2100.0          # the picture's audio band (inside an SSB passband, centred like most data modes)
CW_HZ, CW_WPM = 1500.0, 20          # the CW ID: in the middle of the picture's band, at the speed the FCC allows for an ID
COL_HZ, BAND = 24.0, (300.0, 2700.0)   # around a signal (CW, PSK31 / RTTY, fldigi): as wide as the text needs, no wider, inside the filter
RATE0 = 12000
HEIGHTS = {"short": 0.07, "normal": 0.10, "tall": 0.15}       # seconds per font row: taller letters for a fast waterfall
MAX_LINES, MAX_CHARS = 3, 12

FONT = {   # 5 x 7, rows top to bottom
    "A": ["01110", "10001", "10001", "11111", "10001", "10001", "10001"], "B": ["11110", "10001", "10001", "11110", "10001", "10001", "11110"],
    "C": ["01110", "10001", "10000", "10000", "10000", "10001", "01110"], "D": ["11110", "10001", "10001", "10001", "10001", "10001", "11110"],
    "E": ["11111", "10000", "10000", "11110", "10000", "10000", "11111"], "F": ["11111", "10000", "10000", "11110", "10000", "10000", "10000"],
    "G": ["01110", "10001", "10000", "10111", "10001", "10001", "01111"], "H": ["10001", "10001", "10001", "11111", "10001", "10001", "10001"],
    "I": ["01110", "00100", "00100", "00100", "00100", "00100", "01110"], "J": ["00111", "00010", "00010", "00010", "00010", "10010", "01100"],
    "K": ["10001", "10010", "10100", "11000", "10100", "10010", "10001"], "L": ["10000", "10000", "10000", "10000", "10000", "10000", "11111"],
    "M": ["10001", "11011", "10101", "10101", "10001", "10001", "10001"], "N": ["10001", "10001", "11001", "10101", "10011", "10001", "10001"],
    "O": ["01110", "10001", "10001", "10001", "10001", "10001", "01110"], "P": ["11110", "10001", "10001", "11110", "10000", "10000", "10000"],
    "Q": ["01110", "10001", "10001", "10001", "10101", "10010", "01101"], "R": ["11110", "10001", "10001", "11110", "10100", "10010", "10001"],
    "S": ["01111", "10000", "10000", "01110", "00001", "00001", "11110"], "T": ["11111", "00100", "00100", "00100", "00100", "00100", "00100"],
    "U": ["10001", "10001", "10001", "10001", "10001", "10001", "01110"], "V": ["10001", "10001", "10001", "10001", "10001", "01010", "00100"],
    "W": ["10001", "10001", "10001", "10101", "10101", "10101", "01010"], "X": ["10001", "10001", "01010", "00100", "01010", "10001", "10001"],
    "Y": ["10001", "10001", "01010", "00100", "00100", "00100", "00100"], "Z": ["11111", "00001", "00010", "00100", "01000", "10000", "11111"],
    "0": ["01110", "10001", "10011", "10101", "11001", "10001", "01110"], "1": ["00100", "01100", "00100", "00100", "00100", "00100", "01110"],
    "2": ["01110", "10001", "00001", "00010", "00100", "01000", "11111"], "3": ["11111", "00010", "00100", "00010", "00001", "10001", "01110"],
    "4": ["00010", "00110", "01010", "10010", "11111", "00010", "00010"], "5": ["11111", "10000", "11110", "00001", "00001", "10001", "01110"],
    "6": ["00110", "01000", "10000", "11110", "10001", "10001", "01110"], "7": ["11111", "00001", "00010", "00100", "01000", "01000", "01000"],
    "8": ["01110", "10001", "10001", "01110", "10001", "10001", "01110"], "9": ["01110", "10001", "10001", "01111", "00001", "00010", "01100"],
    " ": ["00000"] * 7, "/": ["00001", "00010", "00010", "00100", "01000", "01000", "10000"],
    "-": ["00000", "00000", "00000", "11111", "00000", "00000", "00000"], ".": ["00000", "00000", "00000", "00000", "00000", "01100", "01100"],
    "?": ["01110", "10001", "00001", "00010", "00100", "00000", "00100"], "!": ["00100", "00100", "00100", "00100", "00100", "00000", "00100"],
    "+": ["00000", "00100", "00100", "11111", "00100", "00100", "00000"], "=": ["00000", "00000", "11111", "00000", "11111", "00000", "00000"],
    ":": ["00000", "01100", "01100", "00000", "01100", "01100", "00000"], "#": ["01010", "01010", "11111", "01010", "11111", "01010", "01010"],
}
MORSE = {"A": ".-", "B": "-...", "C": "-.-.", "D": "-..", "E": ".", "F": "..-.", "G": "--.", "H": "....", "I": "..", "J": ".---",
         "K": "-.-", "L": ".-..", "M": "--", "N": "-.", "O": "---", "P": ".--.", "Q": "--.-", "R": ".-.", "S": "...", "T": "-",
         "U": "..-", "V": "...-", "W": ".--", "X": "-..-", "Y": "-.--", "Z": "--..", "0": "-----", "1": ".----", "2": "..---",
         "3": "...--", "4": "....-", "5": ".....", "6": "-....", "7": "--...", "8": "---..", "9": "----.", "/": "-..-."}

def wrap(line):
    """A line too long for the waterfall, broken between words (a word longer than a line is left as it is)."""
    out = [""]
    for w in line.split():
        if out[-1] and len(out[-1]) + 1 + len(w) > MAX_CHARS: out.append(w)
        else: out[-1] += (" " if out[-1] else "") + w
    return out

def lines_of(text, call=""):
    """The text as it will be sent: {CALL} filled in, upper case, long lines broken between words, at most 3 lines of 12
    characters, nothing the font lacks.
    -> (lines, "" or why not)"""
    t = (text or "").replace("{CALL}", call or "").replace("\r", "").upper()
    L = [l.strip() for l in t.split("\n")]
    while L and not L[-1]: L.pop()
    while L and not L[0]: L.pop(0)
    if not L: return [], "no text"
    L = [x for l in L for x in (wrap(l) if len(l) > MAX_CHARS else [l])]
    long = next((l for l in L if len(l) > MAX_CHARS), None)
    if long: return [], f"{long} is too long: at most {MAX_CHARS} characters a word"
    if len(L) > MAX_LINES: return [], f"too long: it takes {len(L)} lines, at most {MAX_LINES} lines of {MAX_CHARS} characters fit"
    bad = sorted({c for l in L for c in l if c not in FONT})
    if bad: return [], "these can't be drawn: " + " ".join(bad)
    return L, ""

def bitmap(lines):
    """Rows (top to bottom) of 0/1 columns: the lines centred, 2 blank rows between them."""
    w = max(len(l) for l in lines) * 6 - 1; rows = []
    for k, l in enumerate(lines):
        if k: rows += [[0] * w] * 2
        lw = len(l) * 6 - 1; pad = (w - lw) // 2
        for r in range(7):
            row = [0] * pad
            for i, c in enumerate(l):
                row += [int(b) for b in FONT[c][r]] + ([0] if i < len(l) - 1 else [])
            rows.append(row + [0] * (w - len(row)))
    return rows

def cw_events(text, wpm=CW_WPM):
    """[(on, seconds)] for text in Morse (PARIS timing)."""
    dit = 1.2 / wpm; ev = []
    for wi, word in enumerate(text.split()):
        if wi: ev.append((False, dit * 7))
        for ci, c in enumerate(word):
            if ci: ev.append((False, dit * 3))
            for ei, e in enumerate(MORSE.get(c, "")):
                if ei: ev.append((False, dit))
                ev.append((True, dit if e == "." else dit * 3))
    return ev

def band(lines, centre=None):
    """(low, high) audio Hz of the picture: the whole of F_LO-F_HI, or only what the text needs, centred on a signal."""
    if centre is None: return F_LO, F_HI
    w = min(F_HI - F_LO, COL_HZ * (max(len(l) for l in lines) * 6 - 1))
    lo = max(BAND[0], min(BAND[1] - w, centre - w / 2))
    return lo, lo + w

class WfidTx:
    """The whole transmission made at once (a few seconds of audio): the picture, half a second's gap, then the CW ID.
    frame(n, amp) -> n 16-bit samples at 48 kHz, like SstvTx. skip(): jump to the CW ID (it is never skipped)."""
    def __init__(self, lines, call, height="normal", rate=48000, centre=None):
        if not call: raise ValueError("no call sign: the waterfall ID always ends with it in CW")
        rs = HEIGHTS.get(height, HEIGHTS["normal"])
        rows = bitmap(lines); cols = 2 * len(rows[0])
        lo, hi = band(lines, centre)                                   # centre: the signal it goes around (None: the usual band)
        freqs = [lo + (hi - lo) * i / max(cols - 1, 1) for i in range(cols)]
        rng = random.Random(7); ph = [rng.uniform(0, 2 * math.pi) for _ in range(cols)]       # (random starting phases: a lower peak)
        n = int(RATE0 * rs); r = max(1, int(n * 0.12)); win = [1.0] * n
        for i in range(r): win[i] = win[n - 1 - i] = math.sin(math.pi / 2 * i / r) ** 2
        steps = [2 * math.pi * f / RATE0 for f in freqs]
        pic = [0.0] * int(RATE0 * 0.3)
        for row in reversed(rows):                                     # the bottom row first
            seg = [0.0] * n
            for c, on in enumerate(row):
                if not on: continue
                for k in (2 * c, 2 * c + 1):
                    p0 = ph[k]; st = steps[k]; s_ = math.sin
                    for i in range(n): seg[i] += s_(p0 + st * i)
            for k in range(cols): ph[k] = (ph[k] + steps[k] * n) % (2 * math.pi)
            pic += [v * w for v, w in zip(seg, win)]
        pk = max(1e-9, max(map(abs, pic))); pic = [v / pk for v in pic]
        self.lines = lines; self.call = call; self.pic_s = len(pic) / RATE0
        cw = [0.0] * int(RATE0 * 0.5); st = 2 * math.pi * (CW_HZ if centre is None else centre) / RATE0; ph0 = 0.0; edge = int(RATE0 * 0.008)        # (8 ms raised-cosine edges: no key clicks)
        for on, sec in cw_events("DE " + call.upper()) + [(False, 0.3)]:
            m = int(round(sec * RATE0))
            for i in range(m):
                if on:
                    g = 1.0
                    if i < edge: g = 0.5 - 0.5 * math.cos(math.pi * i / edge)
                    elif i >= m - edge: g = 0.5 - 0.5 * math.cos(math.pi * (m - i) / edge)
                    cw.append(0.6 * g * math.sin(ph0))
                else: cw.append(0.0)
                ph0 += st
        self.cw_s = len(cw) / RATE0
        up = rate // RATE0                                             # up to 48 kHz (linear: the radio's filter does the rest)
        def ups(x):
            out = array.array("f")
            for i in range(len(x)):
                a, b = x[i], x[i + 1] if i + 1 < len(x) else 0.0
                for j in range(up): out.append(a + (b - a) * j / up)
            return out
        self.pic = ups(pic); self.cw = ups(cw); self.rate = rate
        self.i = 0; self.part = "pic"; self.done = False; self.total = self.pic_s + self.cw_s; self.n = 0
    def seconds(self): return self.total
    def skip(self):
        """Stop the picture: straight to the CW ID."""
        if self.part == "pic": self.part = "cw"; self.i = 0
    def progress(self): return min(1.0, self.n / self.rate / self.total)
    def frame(self, n, amp):
        out = array.array("h", bytes(2 * n))
        if self.done: return out.tobytes()
        full = amp * 32767
        for k in range(n):
            src = self.pic if self.part == "pic" else self.cw
            if self.i >= len(src):
                if self.part == "pic": self.part = "cw"; self.i = 0; src = self.cw
                else: self.done = True; break
            out[k] = int(src[self.i] * full); self.i += 1; self.n += 1
        return out.tobytes()

def preview_rows(lines, scale=4):
    """The picture as the waterfall shows it (white on dark blue), for the panel: rows of (r, g, b)."""
    rows = bitmap(lines); out = []
    for row in rows:
        line = [((235, 255, 235) if b else (10, 20, 70)) for b in row for _ in range(scale)]
        out += [line] * scale
    return out
