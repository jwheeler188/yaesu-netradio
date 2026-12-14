# FreeDV Reporter (qso.freedv.org), as the FreeDV app uses it: the list of FreeDV stations on the air (who, where, which
# frequency and mode, who is transmitting, who heard whom) and, with reporting on, this station on that list: our call
# sign, grid square and frequency, "Transmitting" while keyed, and what we decode (call sign, mode, SNR).
# Python's standard library only: socket.io (Engine.IO 4) over HTTPS long polling. The messages are FreeDV's own
# (freedv-backend src/reporting/FreeDVReporter.cpp, protocol version 2): role "report" (on the list, and we get
# everyone's updates) or "view" (the list only, nothing sent about us).
import datetime, json, queue, threading, time, urllib.request, urllib.error

HOST = "qso.freedv.org"
PROTOCOL = 2
UA = "yaesu-netradio"
KEEP = 30 * 60                                  # a station silent this long drops off our list (the website's longest filter is 60 min)

class Reporter:
    """want(on, report, call, grid, version, freq, mode, tx, msg): on = keep a connection (FreeDV mode is on); report = be on
    the list (needs call and grid; else we only view). rx(call, mode, snr): something we decoded. state(), stations()."""
    def __init__(self, base=None, log=print):
        self.base = base or f"https://{HOST}"
        self.log = log
        self.lock = threading.Lock(); self.cv = threading.Condition(self.lock)
        self.w = {"on": False}                   # wanted
        self.sent = {}                           # last sent to the server (this connection)
        self.rxq = queue.Queue(maxsize=50)
        self.status = "off"; self.err = ""; self.since = 0.0; self.role = ""
        self.sid = None; self.post_lock = threading.Lock(); self.last_ping = 0.0; self.ping_ms = 10000
        self.st = {}                             # sid -> station
        threading.Thread(target=self._run, daemon=True, name="freedv-reporter").start()

    # ---- what the bridge calls
    def want(self, **kw):
        with self.cv:
            n = dict(self.w, **kw)
            if n != self.w: self.w = n; self.cv.notify_all()
    def rx(self, call, mode, snr):
        try: self.rxq.put_nowait({"callsign": call or "", "mode": mode, "snr": int(round(snr or 0))})
        except queue.Full: pass
    def state(self):
        return {"status": self.status, "err": self.err, "since": self.since, "role": self.role}
    def stations(self):
        now = time.time()
        with self.lock:
            return sorted((dict(s, sid=k, ago=round(now - s["at"])) for k, s in self.st.items()
                           if now - s["at"] < KEEP and k != self.sid_ns and s.get("call")), key=lambda s: s["ago"])

    # ---- the station list
    def _on(self, ev, d):
        if not isinstance(d, dict) or not isinstance(d.get("sid"), str): return
        sid = d["sid"]; now = time.time()
        try: now = min(now, datetime.datetime.fromisoformat(str(d["last_update"]).replace("Z", "+00:00")).timestamp())
        except (KeyError, ValueError, TypeError): pass                 # (the server's time of it, when it says)
        with self.lock:
            if ev == "remove_connection": self.st.pop(sid, None); return
            s = self.st.get(sid)
            if s is None:
                if ev != "new_connection" and not d.get("callsign"): return
                s = self.st[sid] = {"call": "", "grid": "", "version": "", "rx_only": False, "freq": 0, "mode": "", "tx": False,
                                    "last_tx": "", "msg": "", "rx_call": "", "rx_mode": "", "snr": None, "at": now}
            if isinstance(d.get("callsign"), str) and ev != "rx_report": s["call"] = d["callsign"]
            if isinstance(d.get("grid_square"), str) and ev != "rx_report": s["grid"] = d["grid_square"]
            if ev == "new_connection":
                s.update(version=str(d.get("version") or ""), rx_only=bool(d.get("rx_only")))
            elif ev == "freq_change" and isinstance(d.get("freq"), (int, float)): s["freq"] = int(d["freq"])
            elif ev == "tx_report":
                s["mode"] = str(d.get("mode") or ""); s["tx"] = bool(d.get("transmitting"))
                if d.get("last_tx"): s["last_tx"] = str(d["last_tx"])
            elif ev == "rx_report":
                s.update(rx_call=str(d.get("callsign") or ""), rx_mode=str(d.get("mode") or ""),
                         snr=d["snr"] if isinstance(d.get("snr"), (int, float)) else None)
            elif ev == "message_update": s["msg"] = str(d.get("message") or "")[:200]
            s["at"] = max(s["at"], now) if ev != "new_connection" else now
    def _event(self, p):
        try: j = json.loads(p[2:])
        except ValueError: return
        if not isinstance(j, list) or not j: return
        if j[0] == "bulk_update" and len(j) > 1 and isinstance(j[1], list):
            for e in j[1]:
                if isinstance(e, list) and len(e) == 2: self._on(e[0], e[1])
        elif j[0] == "connection_successful": self.ok = True
        elif len(j) > 1: self._on(j[0], j[1])

    # ---- Engine.IO over HTTP polling
    def _url(self): return f"{self.base}/socket.io/?EIO=4&transport=polling" + (f"&sid={self.sid}" if self.sid else "") + f"&t={int(time.time() * 1000)}"
    def _get(self, timeout):
        rq = urllib.request.Request(self._url(), headers={"User-Agent": UA})
        with urllib.request.urlopen(rq, timeout=timeout) as r: return r.read().decode("utf-8", "replace")
    def _post(self, body):
        with self.post_lock:
            rq = urllib.request.Request(self._url(), data=body.encode(), headers={"User-Agent": UA, "Content-Type": "text/plain;charset=UTF-8"})
            with urllib.request.urlopen(rq, timeout=10) as r: r.read()
    def _emit(self, ev, data=None):
        self._post("42" + json.dumps([ev] if data is None else [ev, data], separators=(",", ":")))

    sid_ns = None                                # our own sid on the list (not shown to ourselves)
    def _reporting(self, w): return bool(w.get("report") and w.get("call") and w.get("grid"))
    def _who(self, w):
        return (self._reporting(w), w.get("call") if self._reporting(w) else "", w.get("grid") if self._reporting(w) else "", w.get("version"))

    def _run(self):
        backoff = 5
        while True:
            with self.cv:
                while not self.w.get("on"): self.status = "off"; self.role = ""; self.cv.wait()
            try:
                self._session(); backoff = 5
            except (OSError, ValueError, urllib.error.URLError) as e:
                self.err = str(getattr(e, "reason", e)) or type(e).__name__
                self.log(f"FreeDV Reporter: {'connection lost' if self.status == 'connected' else 'could not connect'} ({self.err})")
                self.status = "retrying"
            self.sid = None; self.sent = {}
            with self.lock: self.st.clear()
            if self.status == "retrying":
                with self.cv:                                     # (wait, unless turned off meanwhile)
                    end = time.time() + backoff
                    while self.w.get("on") and time.time() < end: self.cv.wait(end - time.time())
                backoff = min(backoff * 2, 300)

    def _session(self):
        self.status = "connecting"; self.sid = None; self.ok = False; self.sid_ns = None
        while not self.rxq.empty(): self.rxq.get_nowait()          # (old decodes are not news)
        o = self._get(15)
        if not o.startswith("0"): raise ValueError(f"unexpected answer: {o[:60]!r}")
        h = json.loads(o[1:]); self.sid = h["sid"]; self.ping_ms = h.get("pingInterval", 25000) + h.get("pingTimeout", 20000)
        with self.lock: w = dict(self.w)
        who = self._who(w)
        if who[0]: auth = {"role": "report", "callsign": who[1], "grid_square": who[2], "version": w.get("version") or UA,
                           "rx_only": False, "os": "Linux", "protocol_version": PROTOCOL}
        else: auth = {"role": "view", "protocol_version": PROTOCOL}
        self._post("40" + json.dumps(auth, separators=(",", ":")))
        self.last_ping = time.time(); joined = False
        stop = threading.Event(); inbox = queue.Queue()
        def reader():                                         # the long poll: pings, the connect answer, events
            try:
                while not stop.is_set():
                    for p in self._get(self.ping_ms / 1000 + 10).split("\x1e"): inbox.put(p)
            except Exception as e: inbox.put(e)
        threading.Thread(target=reader, daemon=True).start()
        try:
            while True:
                try: p = inbox.get(timeout=0.3)
                except queue.Empty: p = None
                if isinstance(p, Exception): raise p
                if p:
                    if p == "2": self._post("3"); self.last_ping = time.time()
                    elif p.startswith("40"):
                        joined = True; self.status = "connected"; self.err = ""; self.since = time.time(); self.role = auth["role"]
                        try: self.sid_ns = json.loads(p[2:]).get("sid")
                        except ValueError: pass
                        self.log("FreeDV Reporter: " + (f"on the list as {who[1]} ({who[2]})" if who[0] else "connected (viewing the list)"))
                    elif p.startswith("42"): self._event(p)
                    elif p.startswith("44"): raise ValueError(f"refused: {p[2:200]}")
                    elif p == "1": raise ValueError("closed by the server")
                if time.time() - self.last_ping > self.ping_ms / 1000 + 5: raise ValueError("no ping from the server")
                with self.lock: w = dict(self.w)
                if not w.get("on") or self._who(w) != who:            # turned off, or reporting / call / grid changed: a new login
                    try: self._post("1")
                    except OSError: pass
                    if not w.get("on"): self.log("FreeDV Reporter: disconnected"); self.status = "off"
                    return
                if joined and who[0] and self.ok: self._sync(w)
        finally: stop.set()

    def _sync(self, w):
        """Send what changed: frequency, then mode / transmitting, then the message; then what we decoded."""
        if w.get("freq") and w["freq"] != self.sent.get("freq"):
            self._emit("freq_change", {"freq": int(w["freq"])}); self.sent["freq"] = w["freq"]
        tx = (w.get("mode") or "", bool(w.get("tx")))
        if tx != self.sent.get("tx"):
            self._emit("tx_report", {"mode": tx[0], "transmitting": tx[1]}); self.sent["tx"] = tx
        if (w.get("msg") or "") != self.sent.get("msg"):
            self._emit("message_update", {"message": w.get("msg") or ""}); self.sent["msg"] = w.get("msg") or ""
        while True:
            try: r = self.rxq.get_nowait()
            except queue.Empty: break
            self._emit("rx_report", r)
