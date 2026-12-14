#!/usr/bin/env python3
"""A stand-in for Dire Wolf's AGW port in the packet terminal tests: pk_fake.py AGW_PORT
Connected mode as Dire Wolf reports it, to a pretend BBS TSTBBS (a banner, then each line answered, B or BYE ends it); TSTNON
never answers (a retry-out after a second). Monitored frames ('T' for ours, 'U' for a beacon heard) as Dire Wolf formats them."""
import os, socket, struct, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import ft897_agw as agw

PORT = int(sys.argv[1]); state = {"mon": False, "conn": None, "raw": False}


def ax25(frm, to, digis):
    """A raw UI frame's addresses: digis = [(call, repeated)]; with the port byte AGW puts first."""
    def one(c, last, h=False):
        call, _, ssid = c.partition("-")
        return bytes(ord(x) << 1 for x in call.ljust(6)) + bytes([0x60 | (int(ssid or 0) << 1) | (0x80 if h else 0) | (1 if last else 0)])
    a = one(to, False) + one(frm, not digis) + b"".join(one(c, i == len(digis) - 1, h) for i, (c, h) in enumerate(digis))
    return b"\0" + a + b"\x03\xf0test"


def serve(c):
    lk = threading.Lock()
    def out(kind, frm, to, data):
        with lk: c.sendall(agw.frame(kind, frm, to, data))
    def rx(n):
        b = b""
        while len(b) < n:
            d = c.recv(n - len(b))
            if not d: raise OSError("closed")
            b += d
        return b
    try:
        while True:
            port, kind, pid, frm, to, n = agw.HDR.unpack(rx(agw.HDR.size)); data = rx(n) if n else b""
            kind = kind.decode(); frm = frm.split(b"\0")[0].decode(); to = to.split(b"\0")[0].decode()
            if kind == "m": state["mon"] = not state["mon"]
            elif kind == "k": state["raw"] = not state["raw"]
            elif kind in "Cv":
                vias = [data[1 + 10 * i:11 + 10 * i].split(b"\0")[0].decode() for i in range(data[0])] if kind == "v" and data else []
                vias = state.setdefault("paths", {}).setdefault(to, vias)   # as Dire Wolf does: the first path to a station sticks
                def go(frm=frm, to=to, vias=vias):
                    if state["mon"]: out("T", frm, to, f"1:Fm {frm} To {to}" + (f" Via {','.join(vias)}" if vias else "") + " <SABME P=1 >[00:00:00]\r\0")
                    time.sleep(0.5)
                    state[to] = state.get(to, 0) + 1
                    if to == "TSTBBS" or to == "TSTLAT" and state[to] >= 2:      # TSTLAT: answers the second attempt
                        state["conn"] = to
                        out("C", to, frm, f"*** CONNECTED With Station {to}\r")
                        out("D", to, frm, f"[BPQ-6.0.24]\rWelcome to the test BBS" + (f" (via {','.join(vias)})" if vias else "") + "\rde TSTBBS>\r")
                        if state["mon"]: out("U", "TSTBCN", "BEACON", "1:Fm TSTBCN To BEACON <UI pid=F0 Len=12 >[00:00:01]\rtest beacon\r\0")
                        if state["mon"]:                         # a beacon heard from the first of two digipeaters (raw frame first, as Dire Wolf does)
                            if state["raw"]: out("K", "TSTFAR", "BEACON", ax25("TSTFAR", "BEACON", [("TSTDG1-7", True), ("TSTDG2", False)]))
                            out("U", "TSTFAR", "BEACON", "1:Fm TSTFAR To BEACON Via TSTDG1-7,TSTDG2 <UI pid=F0 Len=4 >[00:00:01]\rtest\r\0")
                    else:
                        time.sleep(0.5); out("d", to, frm, f"*** DISCONNECTED RETRYOUT With {to}\r")
                threading.Thread(target=go, daemon=True).start()
            elif kind == "D":
                line = data.decode("latin-1").rstrip("\r")
                if state["conn"] != to: continue
                if line.upper() in ("B", "BYE"):
                    out("D", to, frm, "73, bye\r"); time.sleep(0.2); state["conn"] = None; out("d", to, frm, f"*** DISCONNECTED From Station {to}\r")
                else: out("D", to, frm, f"you said: {line}\rde TSTBBS>\r")
            elif kind == "d":
                if state["conn"]: state["conn"] = None; out("d", to, frm, f"*** DISCONNECTED From Station {to}\r")
            elif kind == "R": out("R", "", "", struct.pack("<II", 2005, 127))
    except OSError: pass


ls = socket.socket(); ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); ls.bind(("127.0.0.1", PORT)); ls.listen(4)
print(f"fake Dire Wolf, AGW on 127.0.0.1 port {PORT}", flush=True)
while True:
    c, _ = ls.accept(); threading.Thread(target=serve, args=(c,), daemon=True).start()
