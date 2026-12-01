#!/usr/bin/env python3
"""A stand-in for fldigi in the bridge tests (no Xvfb, no sound card): fl_fake.py XMLRPC_PORT CAT_PORT [AUDIO_PORT]
Answers the XML-RPC calls the bridge makes, keys the radio through the bridge's CAT port the way fldigi's Hamlib does (it asks
for "PTT on mic", T 2, and tries to set the frequency and VFO first, which the bridge must answer itself), and when given the
audio port it is also the audio link (as ft897-winlink-audio.py is for the real one), playing a 1500 Hz tone while it sends.
What it "sends" comes back as received text, so the decode path is exercised too. fake.calls lists every call made."""
import json, math, os, socket, struct, sys, threading, time
from xmlrpc.server import SimpleXMLRPCServer, SimpleXMLRPCRequestHandler

XML, CATP = int(sys.argv[1]), int(sys.argv[2]); AUD = int(sys.argv[3]) if len(sys.argv) > 3 else 0
S = {"mode": "BPSK31", "carrier": 1500, "afc": True, "sql": False, "rsid": False, "rev": False, "trx": "RX", "tx": "", "rx": "", "sent": "", "calls": [], "cat": [], "ptt": False}
L = threading.Lock(); cps = 40.0                          # characters a second while "sending"


class Q(SimpleXMLRPCRequestHandler):
    def log_message(self, *a): pass


def cat(line):
    """One rigctl command on fldigi's own CAT link (kept open, as Hamlib does) -> the answer."""
    global C
    try:
        if C is None: C = socket.create_connection(("127.0.0.1", CATP), timeout=3)
        C.sendall(line.encode() + b"\n"); b = b""
        while b"RPRT" not in b: b += C.recv(4096) or b"x"
        a = b.decode(errors="replace").strip(); S["cat"].append([line, a]); return a
    except OSError as e:
        C = None; S["cat"].append([line, f"error {e}"]); return "error"
C = None


def sender():
    while True:
        time.sleep(1 / cps)
        with L:
            if S["trx"] != "TX": continue
            if not S["tx"]:
                continue
            ch, S["tx"] = S["tx"][0], S["tx"][1:]
            if ch == "^" and S["tx"][:1] == "r":
                S["tx"] = S["tx"][1:]; S["trx"] = "RX"; done = True
            else:
                S["rx"] += ch; S["sent"] += ch; done = False
        if done: cat("T 0"); S["ptt"] = False


def audio():
    """The audio link: hello, then 20 ms frames, a tone while sending."""
    if not AUD: return
    while True:
        try:
            s = socket.create_connection(("127.0.0.1", AUD), timeout=10)
            d = json.dumps({"name": "fldigi on the Pi (fake)", "tx_buffer_ms": 160}).encode(); s.sendall(b"H" + struct.pack(">H", len(d)) + d)
            h = s.recv(3)
            if h[:1] == b"B": time.sleep(2); continue
            n = 0; ph = 0.0; s.settimeout(None)
            def drain(s=s):                               # the bridge's receive audio: read and dropped
                try:
                    while s.recv(65536): pass
                except OSError: pass
            threading.Thread(target=drain, daemon=True).start()
            while True:
                t0 = time.time()
                if S["trx"] == "TX":
                    fr = bytearray()
                    for i in range(960):
                        fr += struct.pack("<h", int(8000 * math.sin(ph))); ph += 2 * math.pi * S["carrier"] / 48000
                else: fr = bytes(1920)
                s.sendall(b"A" + struct.pack(">H", len(fr)) + bytes(fr)); n += 1
                if n % 25 == 0:
                    d = json.dumps({"voice": False, "client": "fldigi", "name": "fldigi on the Pi (fake)"}).encode(); s.sendall(b"S" + struct.pack(">H", len(d)) + d)
                time.sleep(max(0, 0.02 - (time.time() - t0)))
        except OSError: time.sleep(1)


def call(name, fn):
    def f(*a):
        with L: S["calls"].append([name] + list(a))
        return fn(*a)
    srv.register_function(f, name)


def tx():
    with L:
        if S["trx"] == "TX": return 0
    cat("F 7000000"); cat("V VFOB")                       # (Hamlib's habits: the bridge must answer these itself)
    a = cat("T 2")
    with L:
        S["trx"] = "TX"; S["ptt"] = a.endswith("RPRT 0")    # fldigi "transmits" even when PTT was refused, as the real one does
    return 0


def abort():
    with L: S["trx"] = "RX"; S["tx"] = ""
    cat("T 0"); return 0


srv = SimpleXMLRPCServer(("0.0.0.0" if os.path.exists(os.path.join(os.path.dirname(os.path.abspath(__file__)), "flany")) else "127.0.0.1", XML),   # flany: as fldigi 4.2 does (the check must stop it)
                          requestHandler=Q, logRequests=False, allow_none=True)
for n, fn in {"fldigi.version": lambda: "4.2.03 (fake)", "modem.get_name": lambda: S["mode"], "modem.get_carrier": lambda: S["carrier"],
              "modem.get_quality": lambda: 42.0, "main.get_trx_state": lambda: S["trx"], "text.get_rx_length": lambda: len(S["rx"]),
              "text.get_rx": lambda a, n: S["rx"][a:a + n].encode(), "text.clear_rx": lambda: S.update(rx="") or 0,
              "text.clear_tx": lambda: S.update(tx="") or 0, "main.set_afc": lambda v: S.update(afc=v) or v,
              "main.set_squelch": lambda v: S.update(sql=v) or v,
              "main.set_rsid": lambda v: S.update(rsid=bool(v)) or not bool(v),
              "main.get_rsid": lambda: int(S["rsid"]), "main.set_reverse": lambda v: S.update(rev=bool(v)) or not bool(v),
              "main.get_reverse": lambda: int(S["rev"]),
              "fake.rsid_found": lambda m, c: S.update(mode=m, carrier=int(c)) or 0,
              "main.tx": tx, "main.rx": lambda: S.update(trx="RX") or 0,
              "main.abort": abort, "tx.get_data": lambda: (S["sent"].encode(), S.update(sent=""))[0], "fake.calls": lambda: S["calls"], "fake.cat": lambda: S["cat"], "fake.state": lambda: {k: S[k] for k in ("mode", "carrier", "afc", "sql", "rsid", "rev", "trx", "tx", "ptt")},
              "fake.hold": lambda on: globals().__setitem__("cps", 1.0 if on else 40.0) or 0}.items():
    call(n, fn)
def set_mode(m):
    with L: S["mode"] = m
    return m
def set_carrier(c):
    with L: S["carrier"] = int(c)
    return int(c)
def add_tx(t):
    with L: S["tx"] += t
    return 0
call("modem.set_by_name", set_mode); call("modem.set_carrier", set_carrier); call("text.add_tx", add_tx)
threading.Thread(target=sender, daemon=True).start(); threading.Thread(target=audio, daemon=True).start()
srv.serve_forever()
