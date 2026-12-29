"""W5PL FT-897D network radio - OpenQTC packets by name (used by ft897_vmon.py for the VARA page).

decode()    one KISS data frame -> {"proto": "OpenQTC", "sum": in the words of OpenQTC's own log, "text"?: what a message says},
            or None if it isn't OpenQTC. Reads only; the format is core/src/wire.rs of github.com/jwheeler188/openqtc (version 2).
unpack()    OpenQTC's short text (core/src/text.rs): ft897_openqtc.model is its published table, byte for byte. Without the file
            packets are still named, only packed text is not shown.
Brief frames name the addressee by three check bytes: the call signs seen in other frames since the start tell whose they are.
"""
import os, threading

ALPHABET = " ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
GRIDS = 32401
M32 = 0xFFFFFFFF


class Bad(Exception): pass


class Rd:
    def __init__(self, b): self.b = b
    def take(self, n):
        if len(self.b) < n: raise Bad
        r, self.b = self.b[:n], self.b[n:]; return r
    def num(self, n): return int.from_bytes(self.take(n), "big")
    def call(self):
        b = self.take(6); s = call_str(int.from_bytes(b, "big"))
        if call_bytes(s) != b: raise Bad
        return s


# ---------------------------------------------------------------- call signs, grid squares
def call_str(v):
    s = "".join(ALPHABET[k] if k < 37 else "?" for k in ((v >> (4 + 6 * i)) & 63 for i in range(6, -1, -1))).rstrip()
    return s + (f"-{v & 15}" if v & 15 else "")


def call_bytes(s):
    """The 6 bytes of a call sign, or None if it isn't one OpenQTC would write."""
    base, _, ssid = s.partition("-"); ssid = ssid or "0"
    if not ssid.isdigit() or int(ssid) > 15 or not 1 <= len(base) <= 7: return None
    v = 0
    for c in base.ljust(7):
        k = ALPHABET.find(c)
        if k < 0: return None
        v = v << 6 | k
    if " " in base: return None
    return (v << 4 | int(ssid)).to_bytes(6, "big")


def mark(call):
    """The three check bytes that stand for a call sign."""
    h, c = 0x811C9DC5, 0xFFFF
    for b in call_bytes(call):
        h = ((h ^ b) * 0x01000193) & M32; c ^= b << 8
        for _ in range(8): c = ((c << 1) ^ 0x1021 if c & 0x8000 else c << 1) & 0xFFFF
    return bytes([c >> 8, c & 255, (h ^ h >> 8 ^ h >> 16 ^ h >> 24) & 255])


def grid(code):
    n = code - 1
    return f"{chr(65 + n // 1800)}{chr(65 + n // 100 % 18)}{n // 10 % 10}{n % 10}" if 0 <= n < 32400 else ""


def in_grid(code): return f" in {grid(code)}" if grid(code) else ""


KNOWN = {}                                 # check bytes -> call sign
KL = threading.Lock()


def know(call):
    with KL:
        if len(KNOWN) > 5000: KNOWN.clear()
        KNOWN[mark(call)] = call


# ---------------------------------------------------------------- packed text
END, NEWLINE, CTX, SETS, CONF = 10, 11, 8, 72, 8
SQ = (22, 36, 60, 98, 162, 267, 439, 720, 1179, 1921, 3108, 4971, 7812, 11955, 17625, 24743, 32768, 40793, 47911, 53581, 57724, 60565,
      62428, 63615, 64357, 64816, 65097, 65269, 65374, 65438, 65476, 65500, 65514)
_model = None


def model():
    global _model
    if _model is None:
        try:
            with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ft897_openqtc.model"), "rb") as f: _model = f.read()
        except OSError: _model = b""
    return _model


def _mix(h, x):
    h = ((h ^ x) * 0x9E3779B1) & M32
    return h ^ h >> 15


def unpack(b, most=4096):
    """Packed text -> bytes, or None: not packed text, longer than `most`, or the table is missing."""
    m = model()
    if not m: return None
    W = SETS * CTX * CONF * 2; bits = ((len(m) - W) // 8).bit_length() - 1
    it = iter(b); nxt = lambda: next(it, 0)
    lo, hi, x = 0, M32, 0
    for _ in range(4): x = x << 8 | nxt()
    last, word, before, case, out = [END] * 6, 0, 0, 0, bytearray()
    while True:
        hs, h = [], 0
        for i in range(6): h = _mix((h + i + 1) & M32, last[i]); hs.append(h)
        hs += [_mix(word ^ 0x5555, last[0]), _mix(_mix(word ^ 0xAAAA, before), last[0])]
        done = 1
        for n in range(8):
            if n == 2 and done == 5: node = 0x100 | case
            elif n >= 3 and done >> (n - 2) == 5: node = 0b1010 << (n - 3) | done & ((1 << (n - 3)) - 1)
            else: node = done
            got, best = [], 0
            for i in range(CTX):
                a = _mix(_mix(hs[i], node), 0x1000 + i); g = a >> (32 - bits); c = ((a * 0xD6E8FEB9) & M32) >> 26
                for k in range(W + g * 8, W + g * 8 + 8, 2):
                    e = m[k] | m[k + 1] << 8
                    if e & 127 and e >> 10 == c: got.append((i, e >> 7 & 7, ((e & 127) - 64) * 32)); best = i + 1; break
            s = 0
            for i, c, st in got:
                k = (((best * 8 + n) * CTX + i) * CONF + c) * 2
                s += int.from_bytes(m[k:k + 2], "little", signed=True) * st
            v = max(-2047, min(2047, s >> 12)) + 2048; i, f = v >> 7, v & 127
            one = (SQ[i] * (128 - f) + SQ[i + 1] * f + 64) >> 7
            mid = lo + ((hi - lo) * one >> 16); bit = x <= mid
            if bit: hi = mid
            else: lo = mid + 1
            while (lo ^ hi) >> 24 == 0: lo, hi, x = lo << 8 & M32, (hi << 8 | 255) & M32, (x << 8 | nxt()) & M32
            done = done << 1 | bit
        c = done & 255
        if c == END: return bytes(out)
        if len(out) >= most: return None
        up, low = 65 <= c <= 90, 97 <= c <= 122; f = c + 32 if up else c
        last = [f] + last[:5]
        if up or low or 48 <= c <= 57 or c == 39 or c >= 128: word = _mix((word + 1) & M32, f)
        elif word: before, word = word, 0
        case = (case << 2 | (1 if up else 2 if low else 0)) & 63
        out.append(END if c == NEWLINE else c)


# ---------------------------------------------------------------- messages
def clean(b): return "".join(c for c in b.decode("utf-8", "replace") if c == "\n" or not (ord(c) < 32 or 127 <= ord(c) < 160))


def _body(b, packed):
    if not packed: return clean(b)
    u = unpack(b)
    if u is None:
        if model(): raise Bad
        return "(packed text)"
    return clean(u)


def _said(kind, origin, dst, body): return (f"receipt from {origin} for {dst}", "") if kind == 1 else (f"message from {origin} for {dst}", body)


def _msg(r):
    h = r.num(1); kind = h & 7
    if kind > 2: raise Bad
    origin = r.call(); r.take(5); dst = r.call() if kind != 2 else ""
    r.take(2 * r.num(1)); b = r.take(r.num(2))
    know(origin)
    if dst: know(dst)
    return _said(kind, origin, dst, _body(b, h & 8))


def _brief(b, origin, dst):
    r = Rd(b); h = r.num(1); r.take(2 + (3 if h & 4 else 1)); k = h & 11
    if k == 1: r.take(2); return _said(1, origin, dst, "")
    if k not in (0, 2): raise Bad
    return _said(0, origin, dst, _body(r.b if k else r.b.rstrip(b"\0"), k == 2))


# ---------------------------------------------------------------- frames
def _frame(d):
    r = Rd(d); t = r.num(1)
    if t >> 4 != 2: raise Bad
    n = next((i for i, x in enumerate(d[1:9]) if x & 0x80), -1)
    if n < 1: raise Bad
    base, s = r.take(n).decode("ascii"), r.num(1) & 127
    me = base + (f"-{s}" if s else "")
    if s > 15 or call_bytes(me) is None: raise Bad
    t &= 15
    if t == 0:
        g = r.num(2); f = r.num(1); r.take(2); heard = f >> 6; r.take(3 * heard); new = ""
        if f & 32:
            v = r.num(7); g2 = v % GRIDS; v //= GRIDS; s = v % 16; v //= 16; o = s
            for i in range(7): o |= v % 37 << (4 + 6 * i); v //= 37
            c = call_str(o)
            if v or call_bytes(c) != o.to_bytes(6, "big"): raise Bad
            know(c); new = f", introduces {c}{in_grid(g2)}"
        return me, f"{me} is on the air{in_grid(g)}" + (f" and lists {heard} it hears" if heard else "") + new, ""
    if t == 6:
        c = r.call(); r.take(6); know(c); return me, f"{me} asks: who can reach {c}?", ""
    if t == 8:
        ch, secs = r.num(1), r.num(2); r.take(1)
        return me, f"{me} calls everyone to channel {ch} for new bulletins, {secs} seconds", ""
    if t == 9:
        r.take(3); p = r.num(1); r.take(r.num(1))
        return me, f"{me} sends a bulletin, part {(p >> 4) + 1} of {p & 15}" if p & 15 else f"{me} has sent all its new bulletins", ""
    if t in (13, 14):
        with KL: to = KNOWN.get(r.take(3))
        if t == 13:
            try: what, text = _brief(r.b, me, to or "")
            except Bad: to, text = None, ""                          # (damaged, or a newer way to pack text)
            return me, f"{me} to {to}: {what}" if to else f"{me} to a station not known here: a message", text
        r.take(3); x = r.num(1)
        return me, f"{me} to {to or 'a station not known here'}: part {(x >> 3 & 7) + 1} of {(x & 7) + 1} of a message", ""
    if t == 15: raise Bad
    to = r.call()
    if t == 1:
        r.take(1); a, b, c = r.take(3); size = r.num(2)
        L = f"{a}" if a == b else f"{a} or {b}" if c in (a, b) else f"{a}, {b} or {c}"
        s = f"{me} asks {to} to change to channel {L}" + (" to compare bulletins" if size >= 0xFF00 else f" for {size} bytes")
    elif t == 2:
        r.take(1); c = r.num(1); s = f"{me} agrees with {to}" + ("" if c == 255 else f" on channel {c}")
    elif t == 3: s = f"{me} tells {to}: " + ("not now" if r.num(1) else "same bulletins, nothing to do")
    elif t == 4:
        what, text = _msg(r); know(to); return me, f"{me} to {to}: {what}", text
    elif t == 5: r.take(3); s = f"{me} to {to}: " + ("got it" if r.num(1) else "had that one already")
    elif t == 7:
        target, origin, i, cost = r.take(2), r.num(2), r.num(1), r.num(2)
        s = f"{me} asks {to} for its location" if (origin, i, cost) == (0, 0, 0xFFFF) and target == mark(to)[:2] else f"{me} tells {to}: I can reach it"
    elif t == 10:
        r.take(1); f = r.num(3); w = r.num(1); s = f"{me} asks {to} for a direct connection on {f // 10}.{f % 10}0 kHz" + (", 2300 Hz" if w & 4 else "")
    elif t == 11: r.take(3); x = r.num(1); s = f"{me} to {to}: part {(x >> 3 & 7) + 1} of {(x & 7) + 1} of a message"
    else:                                                              # 12
        tag, have = r.take(3), r.num(1); L = [str(i + 1) for i in range(8) if have >> i & 1]
        s = f"{me} tells {to}: I can't change my frequency" if tag == b"\0\0\0" else f"{me} to {to}: no part of that message is here yet" if not L else \
            f"{me} to {to}: got part{'' if len(L) == 1 else 's'} {', '.join(L)}, send the rest"
    know(to)
    return me, s, ""


def decode(data):
    """A KISS data frame -> dict for the page, or None. All of it must read as OpenQTC: Reticulum and others use the same frames."""
    try: me, s, text = _frame(bytes(data))
    except (Bad, UnicodeDecodeError): return None
    know(me)
    d = {"proto": "OpenQTC", "src": me, "sum": s}
    if text: d["text"] = text
    return d
