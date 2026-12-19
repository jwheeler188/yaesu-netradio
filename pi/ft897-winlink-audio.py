#!/usr/bin/env python3
"""W5PL FT-897D network radio - the audio link for Winlink on the Pi itself (started by ft897-netbridge.py).

xara (the VARA-compatible modem) runs on the Pi and talks to a loopback sound card (snd-aloop, card "Loopback"). This program
connects to the bridge's audio port like the laptop's data client does, so every safety check of the bridge applies:
  bridge receive audio  -> Loopback DEV 0 SUB 0  ->  xara captures   Loopback DEV 1 SUB 0
  xara plays            -> Loopback DEV 0 SUB 1  ->  we capture      Loopback DEV 1 SUB 1  -> bridge transmit audio
xara keys the radio through the bridge's CAT port (rigctld protocol), as WSJT-X does.
With --filter-file, the receive audio for the modem goes through sox first (a passband and notches, set on the VARA page);
the file is read again when it changes, and with the filter off the audio goes to the modem untouched.
"""
import argparse, array, json, os, socket, struct, subprocess, sys, threading, time

p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
p.add_argument("--port", type=int, default=4534, help="the bridge's audio port")
p.add_argument("--to-modem", default="plughw:CARD=Loopback,DEV=0,SUBDEV=0", help="where receive audio goes (xara captures the other end)")
p.add_argument("--from-modem", default="plughw:CARD=Loopback,DEV=1,SUBDEV=1", help="where xara's transmit audio comes from")
p.add_argument("--name", default="Winlink on the Pi (xara)")
p.add_argument("--gain-db", type=float, default=0.0, help="turn the modem's transmit audio down by this much (Dire Wolf always plays at full scale), or up by at most 12 dB (fldigi plays some modes quietly); a boost is clipped at full scale")
p.add_argument("--filter-file", default="", help="JSON settings of the receive filter for the modem (see ft897_vmon.filter_fx)")
a = p.parse_args()
RATE, FRAME = 48000, 48000 * 2 * 20 // 1000
GAIN = 10 ** (min(12.0, max(-40.0, a.gain_db)) / 20)


def scale(d):
    if 0.999 <= GAIN <= 1.001 or len(d) % 2: return d
    x = array.array("h", d)
    for i in range(len(x)): x[i] = max(-32767, min(32767, int(x[i] * GAIN)))
    return x.tobytes()


def log(m): print(time.strftime("%H:%M:%S ") + m, flush=True)


def alsa(cmd, dev):
    return [cmd, "-q", "-D", dev, "-f", "S16_LE", "-c", "1", "-r", str(RATE), "-t", "raw", "--buffer-time=100000", "--period-time=20000"]


def filter_fx():
    """sox effects from --filter-file, or [] (off, or no file)."""
    if not a.filter_file: return []
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import ft897_vmon
        with open(a.filter_file) as f: return ft897_vmon.filter_fx(json.load(f))
    except (OSError, ValueError, ImportError): return []


class ToModem:
    """Receive audio -> the modem's sound card: straight to aplay, or through sox when the filter is on."""
    RAW = ["-t", "raw", "-r", str(RATE), "-e", "signed", "-b", "16", "-c", "1", "-"]
    def __init__(self, out):
        self.out = out; self.sox = None; self.fx = []; self.mtime = None; self.checked = 0.0; self.check()
    def check(self):
        if not a.filter_file or time.time() - self.checked < 1: return
        self.checked = time.time()
        try: m = os.path.getmtime(a.filter_file)
        except OSError: m = None
        if m == self.mtime: return
        self.mtime = m; fx = filter_fx()
        if fx == self.fx: return
        old = self.sox; self.sox = None; self.fx = fx
        if old:
            try: old.stdin.close()
            except OSError: pass
        if fx:
            try:
                sx = subprocess.Popen(["sox", "-q", "--buffer", "960"] + self.RAW + self.RAW + fx, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
                threading.Thread(target=self.pump, args=(sx,), daemon=True).start(); self.sox = sx
                log("receive filter for the modem: " + " ".join(fx))
            except OSError as e: log(f"receive filter not started (is sox installed?): {e}"); self.fx = []
        else: log("receive filter for the modem: off")
    def pump(self, sx):
        try:
            while True:
                d = sx.stdout.read1(1920) if hasattr(sx.stdout, "read1") else sx.stdout.read(1920)
                if not d: break
                if self.sox is sx: self.out.stdin.write(d); self.out.stdin.flush()
        except (OSError, ValueError): pass
    def write(self, d):
        self.check(); sx = self.sox
        if sx:
            try: sx.stdin.write(d); sx.stdin.flush(); return
            except (OSError, ValueError): self.sox = None; self.fx = []; self.mtime = None
        self.out.stdin.write(d); self.out.stdin.flush()
    def close(self):
        if self.sox:
            try: self.sox.terminate()
            except OSError: pass


def frame(s, t, d=b""): s.sendall(t + struct.pack(">H", len(d)) + d)


def recv_exact(s, n):
    b = b""
    while len(b) < n:
        d = s.recv(n - len(b))
        if not d: raise ConnectionError("closed")
        b += d
    return b


def run():
    s = socket.create_connection(("127.0.0.1", a.port), timeout=10)
    s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    frame(s, b"H", json.dumps({"name": a.name, "tx_buffer_ms": 160}).encode())
    h = recv_exact(s, 3); d = recv_exact(s, h[1] << 8 | h[2])
    if h[:1] == b"B": log("the bridge said no: " + d.decode(errors="replace")); time.sleep(5); return
    log("connected to the bridge " + d.decode(errors="replace"))
    out = subprocess.Popen(alsa("aplay", a.to_modem), stdin=subprocess.PIPE)
    rec = subprocess.Popen(alsa("arecord", a.from_modem), stdout=subprocess.PIPE)
    tm = ToModem(out)
    wl = threading.Lock(); alive = [True]

    def up():                                   # xara's transmit audio -> bridge (the bridge passes it on only while keyed)
        n = 0
        try:
            while alive[0]:
                d = rec.stdout.read(FRAME)
                if not d: break
                d = scale(d)
                with wl:
                    frame(s, b"A", d); n += 1
                    if n % 25 == 0: frame(s, b"S", json.dumps({"voice": False, "client": "winlink", "name": a.name}).encode())
        except OSError: pass
        alive[0] = False
    threading.Thread(target=up, daemon=True).start()
    s.settimeout(15)
    try:
        while alive[0]:
            h = recv_exact(s, 3); d = recv_exact(s, h[1] << 8 | h[2])
            if h[:1] == b"A": tm.write(d)
            elif h[:1] == b"B": log("the bridge closed the link: " + d.decode(errors="replace")); break
    except (OSError, ConnectionError) as e: log(f"link ended: {e}")
    alive[0] = False; tm.close()
    for pr in (out, rec):
        try: pr.terminate()
        except OSError: pass
    s.close()


if __name__ == "__main__":
    while True:
        try: run()
        except (OSError, ConnectionError) as e: log(f"no bridge yet: {e}")
        time.sleep(2)
