"""W5PL FT-897D network radio - the VARA page (used by ft897-netbridge.py): what goes through Xara, decoded.

Hub         one list of packets and log lines, numbered, so the page asks only for what is new.
Kiss        splits a KISS byte stream into (type, data) frames of every type (Xara: 0 = AX.25, 2 = raw data, e.g. Reticulum).
decode()    one frame -> what it is: APRS / AX.25 (call signs, the text), OpenQTC (ft897_openqtc.py), Reticulum (packet type,
            destination, an announce's name), else readable text and hex.
KissProxy   while APRS runs over VARA HF, other programs (APRStac, Reticulum's Xarticulium interface, through the station's
            tunnel) connect to port 8100 as before, but it is the bridge that listens there and passes every byte on to Xara on an
            internal port: so what they send shows on the page too. Nothing is changed or held back.
Monitor     xara-monitor (Xara's passive monitor) on the receive audio: VARA HF sessions between other stations (Winlink,
            VarAC chats) and CQ calls. It only listens. Shows who calls whom, the readable text, and for Winlink the B2F lines
            and each message's subject. VarAC: only what is readable as it arrives (no decoding of VarAC's own formats); text
            compressed by VARA is unpacked, also when the monitor joined after the start.
filter_fx() the receive filter for the modem as sox effects (ft897-winlink-audio.py runs them): a passband and up to two notches.
"""
import collections, json, os, re, socket, subprocess, threading, time

import ft897_aprs as aprs, ft897_openqtc as openqtc, ft897_vtext as vtext

FEND, FESC, TFEND, TFESC = 0xC0, 0xDB, 0xDC, 0xDD


class Hub:
    """Packets and log lines for the VARA page, numbered; the page polls with the last number it has."""
    def __init__(self, keep=600, keep_log=600):
        self.l = threading.Lock(); self.n = 0
        self.items = collections.deque(maxlen=keep); self.logs = collections.deque(maxlen=keep_log)

    def add(self, d):
        with self.l:
            self.n += 1; d["n"] = self.n; d.setdefault("t", time.time()); self.items.append(d)
        return d

    def log(self, src, text):
        with self.l:
            self.n += 1; self.logs.append({"n": self.n, "t": time.time(), "src": src, "text": str(text)[:300]})

    def frame(self, way, who, kind, data, note=""):
        """way: "rx" heard by Xara, "tx" handed to Xara to send. who: which program."""
        d = decode(kind, data); d.update(way=way, who=who)
        if note: d["note"] = note
        return self.add(d)

    def since(self, n, limit=300):
        with self.l:
            it = [x for x in self.items if x["n"] > n][-limit:]; lg = [x for x in self.logs if x["n"] > n][-limit:]
            return {"last": self.n, "items": it, "logs": lg}

    def clear(self):
        with self.l: self.items.clear(); self.logs.clear()


class Kiss:
    """KISS byte stream -> [(type, data)]; every frame type (the low 4 bits of the command byte), unescaped."""
    def __init__(self): self.buf = bytearray()

    def feed(self, b):
        out = []
        for c in b:
            if c == FEND:
                if self.buf:
                    cmd = self.buf[0]; d = bytes(self.buf[1:]).replace(bytes([FESC, TFEND]), bytes([FEND])).replace(bytes([FESC, TFESC]), bytes([FESC]))
                    out.append((cmd & 0x0F, d))
                self.buf = bytearray(); continue
            self.buf.append(c)
            if len(self.buf) > 70000: self.buf = bytearray()          # (no frame end for far too long: not KISS)
        return out


def text_of(b, n=600):
    """Readable text: printable characters as they are, line ends kept, the rest as a middle dot."""
    s = b[:n].decode("latin-1")
    return "".join(c if c in "\n\t" or " " <= c <= "~" or "\xa0" <= c <= "\xff" else "\n" if c == "\r" else "·" for c in s) + ("…" if len(b) > n else "")


def readable(b):
    """How much of it is text (0..1)."""
    if not b: return 0.0
    return sum(1 for c in b if 32 <= c < 127 or c in (9, 10, 13)) / len(b)


def hexs(b, n=96): return b[:n].hex(" ") + (" …" if len(b) > n else "")


# ---------------------------------------------------------------- Reticulum
RNS_PT = ("data", "announce", "link request", "proof")
RNS_DT = ("single", "group", "plain", "link")
RNS_CTX = {0: "", 1: "resource", 2: "resource advertisement", 3: "resource request", 4: "resource hash map", 5: "resource proof",
           6: "resource cancel (initiator)", 7: "resource cancel (receiver)", 8: "cache request", 9: "request", 10: "response",
           11: "path response", 12: "command", 13: "command status", 14: "channel", 250: "keepalive", 251: "link identify",
           252: "link close", 253: "link proof", 254: "link RTT", 255: "link request proof"}


def app_name(b):
    """An announce's app data -> the name in it (LXMF and Nomad Network: msgpack [name, ...] or [name]; others: plain text), or ""."""
    if len(b) >= 18 and b[-18] == 0xC1: b = b[:-18]         # (RNS 1.6 adds its announce stamp after the name)
    if not b: return ""
    def mp_str(x, i):                                     # one msgpack str / bin at x[i] -> (bytes, next) or None
        t = x[i]
        if 0xA0 <= t <= 0xBF: n = t - 0xA0; return x[i + 1:i + 1 + n], i + 1 + n
        if t in (0xC4, 0xD9) and i + 1 < len(x): n = x[i + 1]; return x[i + 2:i + 2 + n], i + 2 + n
        if t in (0xC5, 0xDA) and i + 2 < len(x): n = x[i + 1] << 8 | x[i + 2]; return x[i + 3:i + 3 + n], i + 3 + n
        return None
    try:
        if 0x91 <= b[0] <= 0x9F or b[0] in (0xDC,):
            r = mp_str(b, 3 if b[0] == 0xDC else 1)
            if r and r[0]: return r[0].decode("utf-8", "replace")[:60]
            return ""
        r = mp_str(b, 0)
        if r and r[0] and r[1] == len(b): return r[0].decode("utf-8", "replace")[:60]
        if readable(b) > 0.9: return b.decode("utf-8", "replace")[:60]
    except IndexError: pass
    return ""


def rns_decode(d):
    """A Reticulum packet -> dict, or None if it can't be one."""
    if len(d) < 19: return None
    f = d[0]; ifac, htype, ctxf = f >> 7, (f >> 6) & 1, (f >> 5) & 1; ttype, dtype, ptype = (f >> 4) & 1, (f >> 2) & 3, f & 3
    out = {"proto": "Reticulum"}
    if ifac: out.update(what="packet with interface access codes (not readable here)", len=len(d)); return out     # (the hop count is scrambled too)
    out["hops"] = d[1]; i = 2
    if htype:
        if len(d) < 35: return None
        out["via"] = d[2:18].hex(); i = 18
    dest = d[i:i + 16]; i += 16; ctx = d[i]; i += 1; data = d[i:]
    what = RNS_PT[ptype] + (f" to a {RNS_DT[dtype]} destination" if ptype != 1 else "")
    if RNS_CTX.get(ctx): what += f", {RNS_CTX[ctx]}"
    if ptype == 1 and len(data) < 64 + 10 + 10 + 64: return None           # too short to be an announce: not Reticulum
    out.update(type=RNS_PT[ptype], dest=dest.hex(), what=what, len=len(d), transport="transport" if ttype else "broadcast")
    if ptype == 1:
        j = 64 + 10 + 10 + (32 if ctxf else 0) + 64
        if len(data) >= j:
            name = app_name(data[j:])
            if name: out["name"] = name
        out["what"] = "announce" + (" (path response)" if ctx == 11 else "")
    elif dtype == 2 and readable(data) > 0.85: out["text"] = text_of(data, 300)     # plain destinations aren't encrypted
    return out


def decode(kind, data):
    """One KISS frame -> {"proto", "sum" (one line), "text"?, "hex", "len", ...}."""
    d = {"kind": kind, "len": len(data), "hex": hexs(data)}
    if kind == 0:
        p = aprs.ax25_decode(data)
        if p:
            try: q = aprs.parse(dict(p))
            except Exception: q = {"kind": "?"}
            d.update(proto="APRS" if q.get("kind") not in (None, "?", "other") else "AX.25", src=p["src"], dst=p["dst"],
                     sum=aprs.tnc2(p)[:300], what=q.get("kind") or "")
            if q.get("kind") == "message": d["text"] = f"to {q.get('to')}: {q.get('text', '')}"
            elif q.get("comment") or q.get("text"): d["text"] = q.get("comment") or q.get("text")
            return d
        d.update(proto="AX.25", sum="AX.25 frame that is not a UI frame")
        return d
    if kind == 2:
        q = openqtc.decode(data)                              # (first: almost any 19 bytes read as a Reticulum packet, these must fit exactly)
        if q: d.update(q); return d
        r = rns_decode(data)
        if r:
            d.update(r); d["sum"] = r["what"] + (f": {r['name']}" if r.get("name") else "") + (f" · to {r['dest'][:12]}…" if r.get("dest") else "") + \
                (f" · {r['hops']} hop{'s' if r['hops'] != 1 else ''}" if "hops" in r else "")
            return d
    d.update(proto="data", sum=f"{len(data)} bytes of data")
    if readable(data) > 0.85: d["text"] = text_of(data)
    return d


# ---------------------------------------------------------------- KISS pass-through
class KissProxy:
    """Listens on 127.0.0.1:<listen> and connects each client to Xara's KISS port (127.0.0.1:<xara>). Bytes pass unchanged both
    ways; frames the clients send are shown on the page (what Xara hears comes from the bridge's own connection, once)."""
    def __init__(self, hub, listen, xara, listen_only=lambda: False, log=print):
        self.hub, self.port, self.xara, self.listen_only, self.log = hub, listen, xara, listen_only, log
        self.srv = None; self.conns = {}; self.l = threading.Lock(); self.k = 0; self.on = False

    def start(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", self.port)); s.listen(8); self.srv = s; self.on = True
        threading.Thread(target=self._accept, args=(s,), daemon=True).start()

    def stop(self):
        self.on = False
        if self.srv:
            try: self.srv.shutdown(socket.SHUT_RDWR)       # (on Linux close() alone leaves the port open while accept() waits in its thread)
            except OSError: pass
            try: self.srv.close()
            except OSError: pass
            self.srv = None
        with self.l: L = list(self.conns.values()); self.conns.clear()
        for a, b, _ in L:
            for x in (a, b):
                try: x.shutdown(socket.SHUT_RDWR)
                except OSError: pass
                try: x.close()
                except OSError: pass

    def clients(self):
        with self.l: return [{"name": n, "since": t} for _, _, (n, t) in self.conns.values()]

    def _accept(self, srv):
        while self.on:
            try: c, addr = srv.accept()
            except OSError: return
            threading.Thread(target=self._client, args=(c, addr), daemon=True).start()

    def _client(self, c, addr):
        with self.l: self.k += 1; k = self.k
        name = f"KISS client {k} (port {addr[1]})"
        up = None
        for _ in range(10):                                           # (Xara may still be starting)
            try: up = socket.create_connection(("127.0.0.1", self.xara), timeout=2); up.settimeout(None); break
            except OSError: time.sleep(0.5)
        if up is None or not self.on:
            self.hub.log("bridge", f"{name}: Xara's KISS port did not answer: closed"); c.close(); return
        for s in (c, up): s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        with self.l: self.conns[k] = (c, up, (name, time.time()))
        self.hub.log("bridge", f"{name} connected")

        def back():                                                    # Xara -> client, unchanged
            try:
                while True:
                    b = up.recv(8192)
                    if not b: break
                    c.sendall(b)
            except OSError: pass
            for x in (c, up):
                try: x.shutdown(socket.SHUT_RDWR)
                except OSError: pass
        threading.Thread(target=back, daemon=True).start()
        rd = Kiss()
        try:
            while True:
                b = c.recv(8192)
                if not b: break
                up.sendall(b)
                for kind, d in rd.feed(b):
                    self.hub.frame("tx", name, kind, d, "not sent: the modem is in Listen only" if self.listen_only() else "")
        except OSError: pass
        for x in (c, up):
            try: x.shutdown(socket.SHUT_RDWR)                      # (on Linux close() alone leaves it open while back() waits in recv: Xara takes 10 at most)
            except OSError: pass
            try: x.close()
            except OSError: pass
        with self.l: self.conns.pop(k, None)
        self.hub.log("bridge", f"{name} closed")


# ---------------------------------------------------------------- the passive monitor
B2F_SUBJ = re.compile(rb"\x01.([^\x00]{1,80})\x00([0-9]{1,7})\x00", re.S)
B2F_LINE = re.compile(r"^(\[[A-Za-z0-9._-]+(?:-[0-9.A-Za-z]+)*\$?\]|F[CSF>](?: .*)?|FQ|;[A-Z]{2,4}:? .*)$")


def b2f(text_bytes):
    """Winlink (B2F) seen in a session's bytes: the protocol lines and each compressed message's subject."""
    out = []
    for ln in re.split(rb"[\r\n]+", text_bytes):
        s = ln.decode("latin-1").strip()
        if s and len(s) < 200 and B2F_LINE.match(s): out.append(s)
    subj = [m.group(1).decode("latin-1") for m in B2F_SUBJ.finditer(text_bytes)]
    return out, subj


class Monitor:
    """xara-monitor fed with the receive audio (8 kHz). Sessions, CQ calls and its counters for the page."""
    def __init__(self, hub, exe, log=print):
        self.hub, self.exe, self.log = hub, exe, log
        self.pr = None; self.l = threading.Lock(); self.q = collections.deque(maxlen=150); self.ev = threading.Event()
        self.sessions = collections.OrderedDict(); self.stats = {}; self.started = 0.0; self.opts = {}; self.err = ""; self.lag = 0
        self.bcast = False

    def running(self): return self.pr is not None and self.pr.poll() is None

    def start(self, bw=500, blind=True, calls_file=None):
        self.stop()
        cmd = [self.exe, "--stdin", "8000", "--hf", str(bw), "--json"] + ([] if blind else ["--no-blind"])
        if calls_file and os.path.exists(calls_file): cmd += ["--calls", calls_file]
        try: self.pr = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        except OSError as e: self.err = f"xara-monitor could not start: {e}"; self.pr = None; return self.err
        self.err = ""; self.started = time.time(); self.opts = {"bw": bw, "blind": blind}; self.stats = {}; self.q.clear(); self.lag = 0; self.bcast = False
        pr = self.pr
        threading.Thread(target=self._read, args=(pr,), daemon=True).start()
        threading.Thread(target=self._write, args=(pr,), daemon=True).start()
        threading.Thread(target=self._errs, args=(pr,), daemon=True).start()
        self.hub.log("monitor", f"started: {bw} Hz, {'finds unknown stations' if blind else 'known call signs only'}")
        return ""

    def stop(self):
        pr = self.pr; self.pr = None; self.ev.set()
        if pr and pr.poll() is None:
            try: pr.terminate(); pr.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                try: pr.kill()
                except OSError: pass
            self.hub.log("monitor", "stopped")

    def feed(self, pcm8k):
        """20 ms of receive audio, 16-bit 8 kHz. Never blocks: if the monitor falls behind, the oldest audio is dropped."""
        if self.pr is None: return
        if len(self.q) == self.q.maxlen: self.lag += 1
        self.q.append(pcm8k); self.ev.set()

    def _write(self, pr):
        while self.pr is pr:
            self.ev.wait(1.0); self.ev.clear()
            while self.q and self.pr is pr:
                try: pr.stdin.write(self.q.popleft())
                except (OSError, ValueError): return
            try: pr.stdin.flush()
            except (OSError, ValueError): return

    def _errs(self, pr):
        for ln in iter(pr.stderr.readline, b""):
            t = ln.decode(errors="replace").strip()
            if t: self.hub.log("monitor", t)

    def _read(self, pr):
        for ln in iter(pr.stdout.readline, b""):
            try: r = json.loads(ln)
            except ValueError: continue
            try: self.handle(r)
            except Exception as e: self.hub.log("monitor", f"(not understood: {e})")
        rc = pr.wait()
        if self.pr is pr: self.err = f"xara-monitor stopped (exit {rc})"; self.pr = None; self.hub.log("monitor", self.err)

    def _sess(self, a, b, t):
        key = f"{a}>{b}"
        with self.l:
            s = self.sessions.get(key)
            if s is None or s.get("ended"):
                if s: self.sessions[s["id"]] = self.sessions.pop(key)       # the same two again: what was heard before stays in the list
                s = {"id": f"{key}@{int(t)}", "caller": a, "answerer": b, "start": t, "last": t, "msgs": [], "bytes": [0, 0], "b2f": [], "subjects": [],
                     "raw": [bytearray(), bytearray()], "carry": [b"", b""], "kind": "", "ended": None, "more": [None, None], "hdr": False}
                self.sessions[key] = s
                while len(self.sessions) > 40: self.sessions.popitem(last=False)
            self.sessions.move_to_end(key)
        return s

    def _current(self):
        with self.l:
            for s in reversed(self.sessions.values()):
                if not s["ended"]: return s
        return None

    def handle(self, r):
        t = r.get("unix") or time.time(); k = r.get("t")
        # a KISS broadcast's pieces (APRS, Reticulum) also come as payloads, of an unknown sender: not a session. The whole
        # packet comes as its own "kiss" record
        if k == "unproto": self.bcast = True
        elif k in ("ctrl", "header", "cq", "link_end"): self.bcast = False
        if k == "payload" and self.bcast and r.get("sender") not in ("caller", "answerer"): return
        if k == "summary":
            self.stats = {x: r.get(x) for x in ("tx", "frames_ok", "frames", "ctrl", "ctrl_blind", "searches", "kiss", "cq")}; return
        if k == "start": return
        if k in ("ctrl", "data", "blind", "learned", "dropped", "unproto"):
            self.hub.log("monitor", r.get("text", "")); return
        if k == "header":
            s = self._sess(r.get("call", "?"), r.get("answerer", "?"), t); s["hdr"] = True      # (heard from the start: xara-monitor unpacks the text)
            self.hub.log("monitor", r.get("text", "")); s["last"] = t
            self.hub.add({"proto": "VARA", "way": "heard", "who": "monitor", "sum": f"session {s['caller']} → {s['answerer']}" +
                          ("" if r.get("encryption", 0) == 0 else " (encrypted)"), "sess": s["id"]})
            return
        if k == "cq":
            self.hub.add({"proto": "VARA", "way": "heard", "who": "monitor", "sum": f"CQ {r.get('call') or '(call not decoded)'}" +
                          (f" · {r['bw']} Hz" if r.get("bw") else ""), "text": r.get("text", "").strip()}); return
        if k == "kiss":
            data = r.get("data", "").encode("latin-1")
            d = decode(r.get("cmd", 0) & 0x0F, data); d.update(way="heard", who="monitor"); self.hub.add(d); return
        if k == "link_end":
            c = self._current(); self.hub.log("monitor", r.get("text", "")) if r.get("caller", "?") == "?" else None
            if r.get("caller", "?") == "?":                                 # joined halfway, nobody named: a weak link connects again and again. One
                if c and c["hdr"]: c["ended"] = c["last"] = t; c["why"] = r.get("why", "")      # session for all of it, no empty ones
                return
            s = self._sess(r.get("caller", "?"), r.get("answerer", "?"), t); s["ended"] = t; s["last"] = t; s["why"] = r.get("why", "")
            self.hub.log("monitor", r.get("text", "")); return
        if k == "payload":
            if r.get("status") != "data": self.hub.log("monitor", r.get("text", "")); return
            s = self._current()
            if s and not s["hdr"] and t - s["last"] > 600: s["ended"] = s["last"]; s = None       # (quiet for 10 minutes: another chat)
            if s is None: s = self._sess("?", "?", t)
            data = r.get("data", "").encode("latin-1"); who = r.get("sender")
            if r.get("compressed") and not s["hdr"]:
                u = vtext.unpack(data)
                if u and readable(u) > 0.8: data = u
            i = 0 if who == "caller" else 1 if who == "answerer" else 0
            s["bytes"][i] += len(data); s["last"] = t; raw = s["raw"][i]; raw += data
            if len(raw) > 200_000: del raw[:len(raw) - 200_000]
            name = s["caller"] if i == 0 else s["answerer"]
            parts = re.split(rb"[\r\n]+", s["carry"][i] + data); s["carry"][i] = parts.pop()[-300:]     # (the last one may go on in the next payload)
            lines, _ = b2f(b"\r".join(parts))
            if lines: s["b2f"] = (s["b2f"] + [f"{name}: {x}" for x in lines])[-40:]; s["kind"] = "Winlink"
            subj = b2f(bytes(raw))[1]
            if subj: s["subjects"] = sorted(set(s["subjects"]) | set(subj), key=lambda x: (s["subjects"] + subj).index(x))[-20:]
            m = {"t": t, "who": name, "len": len(data)}
            txt = readable(data) > 0.8
            if txt: m["text"] = text_of(data, 2000)
            else: m["text"] = f"({len(data)} bytes{', compressed message' if B2F_SUBJ.search(data) else ''})"
            p = s["more"][i]                                                 # a message can take several frames; "last" marks the end
            if p and txt and t - p["at"] < 30 and s["msgs"] and s["msgs"][-1] is p["m"]:
                m = p["m"]; m["text"] = (m["text"] + text_of(data, 2000))[:2000]; m["len"] += len(data)
            else: s["msgs"].append(m); del s["msgs"][:-200]
            s["more"][i] = {"m": m, "at": t} if txt and "compressed" in r and r.get("last") is None else None
            return

    def view(self):
        with self.l:
            S = [{k: v for k, v in s.items() if k not in ("raw", "carry", "more", "hdr")} for s in reversed(self.sessions.values())]
        return {"on": self.running(), "since": self.started, "opts": self.opts, "stats": self.stats, "err": self.err, "lag": self.lag,
                "sessions": S}


# ---------------------------------------------------------------- receive filter for the modem
FDEF = {"on": False, "low": 1200, "high": 1800, "n1": False, "n1_f": 1500, "n1_w": 60, "n2": False, "n2_f": 1000, "n2_w": 60}


def filter_clean(j, old=None):
    o = dict(FDEF, **(old or {}))
    if not isinstance(j, dict): return o
    for k in ("on", "n1", "n2"):
        if isinstance(j.get(k), bool): o[k] = j[k]
    for k, lo, hi in (("low", 100, 3000), ("high", 300, 3400), ("n1_f", 100, 3300), ("n2_f", 100, 3300), ("n1_w", 10, 400), ("n2_w", 10, 400)):
        v = j.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v: o[k] = int(max(lo, min(hi, v)))
    if o["high"] - o["low"] < 200: o["high"] = min(3400, o["low"] + 200); o["low"] = o["high"] - 200
    return o


def filter_fx(f):
    """sox effects for the filter, or [] (off: the audio goes to the modem untouched)."""
    if not f or not f.get("on"): return []
    fx = ["sinc", "-t", "100", f"{int(f['low'])}-{int(f['high'])}"]
    for n in ("n1", "n2"):
        if f.get(n): fx += ["bandreject", str(int(f[n + "_f"])), f"{int(f[n + '_w'])}h"]
    return fx
