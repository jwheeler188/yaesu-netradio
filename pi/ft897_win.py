#!/usr/bin/env python3
"""W5PL network radio - what is different when the bridge runs on Windows (used by ft897-netbridge.py; does nothing elsewhere).

Sound: Windows' own wave functions (winmm), no extra library. Un-keying: Linux takes the helper programs down with the bridge and
closing the serial port lets go of RTS; on Windows rigctld would live on and keep the radio transmitting. So:
  - rigctld is put in a job that Windows ends together with the bridge, however the bridge ends,
  - a guard (this file, run as a program of its own, no window) hears from the bridge twice a second. When the bridge is gone, or
    says nothing for 10 s, the guard ends rigctld (and a frozen bridge), opens the CAT port with RTS and DTR off, and closes it,
  - closing the window, logging off, shutting down and going to sleep un-key first. While the bridge runs, Windows doesn't go to
    sleep by itself.
"""
import os, re, sys, threading, time, queue, collections
WIN = sys.platform == "win32"
FROZEN = 10.0                               # the guard acts when the bridge has said nothing for this long (s)
USB_SOUND = re.compile(r"digirig|usb pnp sound|usb audio|usb sound|c-media", re.I)
HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "yaesu-netradio", "state")
NOT_YET = "this doesn't run on Windows yet: it needs a Raspberry Pi or a Linux computer"

# ---------------------------------------------------------------- serial port: RTS and DTR off
def is_net(dev): return bool(re.fullmatch(r"[\w.-]+:\d+", dev or ""))      # a pretend radio in the tests
def com_path(dev):
    """COM10 and up only open as \\\\.\\COM10."""
    m = re.fullmatch(r"COM(\d+)", dev or "", re.I)
    return "\\\\.\\" + dev if m and int(m[1]) > 9 else dev
def let_go(dev, ptt="RTS", baud=38400, unkey=b"", tries=20):
    """Opens the port with RTS and DTR off (and sends the radio's own un-key command if it is keyed by CAT). -> "" or what went wrong"""
    import serial
    err = "no port"
    for _ in range(tries):                  # (Windows needs a moment before a port that was just closed can be opened)
        try:
            if is_net(dev): s = serial.serial_for_url("socket://" + dev, timeout=0.3)
            else:
                s = serial.Serial(); s.port = dev; s.baudrate = baud or 38400; s.stopbits = 2; s.timeout = 0.3; s.write_timeout = 1
                s.rts = False; s.dtr = False; s.open()
            try:
                if ptt == "RIG" and unkey:
                    for _ in range(2):      # (rigctld may have died halfway through a command: the radio forgets that half after a pause)
                        time.sleep(0.35); s.write(unkey); s.flush(); s.read(1)
                else: time.sleep(0.05)
            finally: s.close()
            return ""
        except (OSError, ValueError) as e: err = str(e)
        time.sleep(0.15)
    return err

# ---------------------------------------------------------------- the guard (its own process)
def guard_main():
    """stdin, from the bridge: "rig PID PTT BAUD UNKEYHEX DEV...", "beat", "bye"."""
    last = [0]; rig = {"h": None, "a": None}; gone = threading.Event(); k = kernel()
    parent = k.OpenProcess(0x0001, False, int(sys.argv[2])) if len(sys.argv) > 2 else None
    def note(t):
        try:
            os.makedirs(STATE, exist_ok=True)
            with open(os.path.join(STATE, "guard.log"), "a", encoding="utf-8") as f: f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {t}\n")
        except OSError: pass
    def hear():
        for line in sys.stdin:
            last[0] = 0; t = line.rstrip("\n").split(" ", 5)
            if t[0] == "rig" and len(t) == 6:
                if rig["h"]: k.CloseHandle(rig["h"])
                rig["h"] = k.OpenProcess(0x0001, False, int(t[1])); rig["a"] = (t[5], t[2], int(t[3]), bytes.fromhex(t[4].strip("-")))
        gone.set()
    threading.Thread(target=hear, daemon=True).start()
    while not gone.wait(0.25):
        last[0] += 0.25                     # (counted, not read off a clock: a computer that slept has not frozen)
        if last[0] >= FROZEN: break
    frozen = not gone.is_set()
    if frozen and parent: k.TerminateProcess(parent, 3)
    if rig["h"]: k.TerminateProcess(rig["h"], 1)
    if rig["a"]:
        e = let_go(*rig["a"])
        note(("the bridge froze" if frozen else "the bridge ended") + ": radio un-keyed" + (f" FAILED: {e}" if e else ""))

class Guard:
    def __init__(self, log): self.log = log; self.pr = None; self.rig = None; self.at = 0.0; self.l = threading.Lock(); self.started = 0.0
    def _start(self):
        import subprocess
        self.started = time.time()
        self.pr = subprocess.Popen([sys.executable, "-X", "utf8", os.path.abspath(__file__), "guard", str(os.getpid())], stdin=subprocess.PIPE,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, text=True, creationflags=0x08000000 | 0x00000200)     # no window, own group
        if self.rig: self._say(self.rig)
    def _say(self, t): self.pr.stdin.write(t + "\n"); self.pr.stdin.flush()
    def set_rig(self, pid, ptt, baud, unkey, dev):
        with self.l:
            self.rig = f"rig {pid} {ptt} {baud} {unkey.hex() or '-'} {dev}"
            try:
                if self.pr is None or self.pr.poll() is not None: self._start()
                else: self._say(self.rig)
            except OSError as e: self.log(f"SAFETY: the un-key guard does not run: {e}")
    def beat(self):
        """From the bridge's own watchdog: when that stops, the guard steps in."""
        now = time.time()
        if 0 <= now - self.at < 0.5: return
        self.at = now
        with self.l:
            try:
                if self.pr is None or self.pr.poll() is not None:
                    if now - self.started < 5: return
                    if self.pr is not None: self.log("SAFETY: the un-key guard had stopped: starting it again")
                    self._start()
                self._say("beat")
            except OSError: pass
    def ok(self): return self.pr is not None and self.pr.poll() is None

# ---------------------------------------------------------------- Windows itself
_k = None
def kernel():
    global _k
    if _k is None:
        import ctypes as C
        from ctypes import wintypes as W
        k = C.WinDLL("kernel32", use_last_error=True); vp = C.c_void_p
        k.OpenProcess.restype = vp; k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
        k.TerminateProcess.argtypes = [vp, W.UINT]; k.CloseHandle.argtypes = [vp]
        k.CreateJobObjectW.restype = vp; k.CreateJobObjectW.argtypes = [vp, vp]
        k.SetInformationJobObject.argtypes = [vp, C.c_int, vp, W.DWORD]; k.AssignProcessToJobObject.argtypes = [vp, vp]
        k.CreateEventW.restype = vp; k.CreateEventW.argtypes = [vp, W.BOOL, W.BOOL, vp]; k.WaitForSingleObject.argtypes = [vp, W.DWORD]
        k.GetStdHandle.restype = vp; k.GetStdHandle.argtypes = [W.DWORD]; k.GetConsoleMode.argtypes = [vp, vp]; k.SetConsoleMode.argtypes = [vp, W.DWORD]
        k.GetTickCount64.restype = C.c_ulonglong; k.SetThreadExecutionState.argtypes = [W.DWORD]
        _k = k
    return _k
_job = [None]
def tie(pr):
    """The program ends when the bridge ends, however that happens. -> done?"""
    import ctypes as C
    k = kernel()
    if _job[0] is None:
        class Basic(C.Structure): _fields_ = [("a", C.c_longlong * 2), ("flags", C.c_uint32), ("b", C.c_size_t * 2), ("n", C.c_uint32), ("aff", C.c_size_t), ("p", C.c_uint32 * 2)]
        class Ext(C.Structure): _fields_ = [("basic", Basic), ("io", C.c_ulonglong * 6), ("m", C.c_size_t * 4)]
        j = k.CreateJobObjectW(None, None); e = Ext(); e.basic.flags = 0x2000           # KILL_ON_JOB_CLOSE
        if not j or not k.SetInformationJobObject(j, 9, C.byref(e), C.sizeof(e)): return False
        _job[0] = j
    return bool(k.AssignProcessToJobObject(_job[0], int(pr._handle)))
_keep = []
def at_the_end(fn, unkey, log):
    """fn before the window closes, a log-off or a shutdown; unkey before sleep. And no sleep by itself while the bridge runs (call this from
    the main thread)."""
    import ctypes as C
    k = kernel()
    H = C.WINFUNCTYPE(C.c_int, C.c_uint32)
    def handler(ev):
        if ev in (2, 5, 6): log("Windows closes the bridge"); fn(None, None); return 1
        return 0
    h = H(handler); _keep.append(h); k.SetConsoleCtrlHandler(h, 1)
    CB = C.WINFUNCTYPE(C.c_ulong, C.c_void_p, C.c_ulong, C.c_void_p)
    def power(ctx, ev, x):
        if ev == 4:                         # about to sleep
            try: unkey("Windows goes to sleep")
            except Exception: pass
        elif ev in (7, 18): log("Windows is awake again")
        return 0
    class P(C.Structure): _fields_ = [("cb", CB), ("ctx", C.c_void_p)]
    c = CB(power); p = P(c, None); reg = C.c_void_p(); _keep.extend((c, p, reg))
    try:
        if C.WinDLL("powrprof").PowerRegisterSuspendResumeNotification(2, C.byref(p), C.byref(reg)): log("no warning before sleep from this Windows")
    except (OSError, AttributeError): log("no warning before sleep from this Windows")
    k.SetThreadExecutionState(0x80000001)
    m = C.c_uint32(); i = k.GetStdHandle(0xFFFFFFF6)     # a click into the window must not stop the program (QuickEdit does)
    if k.GetConsoleMode(i, C.byref(m)): k.SetConsoleMode(i, (m.value & ~0x0040) | 0x0080)
def volatile(name):
    """A file that outlives the bridge but not a restart of the computer (/dev/shm on Linux)."""
    os.makedirs(STATE, exist_ok=True); p = os.path.join(STATE, name)
    try:
        if os.path.getmtime(p) < time.time() - kernel().GetTickCount64() / 1000: os.remove(p)
    except OSError: pass
    return p
def patient_replace():
    """os.replace fails on Windows while another thread reads the file: try again for a moment."""
    real = os.replace
    def rep(src, dst, **kw):
        for i in range(20):
            try: return real(src, dst, **kw)
            except PermissionError:
                if i == 19: raise
                time.sleep(0.02)
    os.replace = rep

class Log:
    """Lines to the window and to a file, from a thread of their own: a window that hangs must not hold up the bridge."""
    def __init__(self, path, most=5_000_000):
        self.q = queue.Queue(20000); self.path = path; self.most = most
        os.makedirs(os.path.dirname(path), exist_ok=True); self.f = open(path, "a", encoding="utf-8")
        self.out = queue.Queue(2000)
        threading.Thread(target=self._file, daemon=True).start(); threading.Thread(target=self._window, daemon=True).start()
    def put(self, line):
        for q in (self.q, self.out):
            try: q.put_nowait(line)
            except queue.Full: pass
    def _window(self):
        while True:
            t = self.out.get()
            try: print(t, flush=True)
            except (OSError, ValueError): pass
    def _file(self):
        while True:
            t = self.q.get()
            try:
                self.f.write(t + "\n"); self.f.flush()
                if self.f.tell() > self.most:
                    self.f.close(); os.replace(self.path, self.path + ".1"); self.f = open(self.path, "a", encoding="utf-8")
            except (OSError, ValueError): pass
            self.q.task_done()
    def finish(self):
        t = time.time()
        while self.q.unfinished_tasks and time.time() - t < 1: time.sleep(0.02)

# ---------------------------------------------------------------- sound (winmm)
_w = None
def winmm():
    global _w
    if _w is None:
        import ctypes as C
        w = C.WinDLL("winmm"); vp, u, sz = C.c_void_p, C.c_uint, C.c_size_t
        class Fmt(C.Structure): _pack_ = 1; _fields_ = [("tag", C.c_ushort), ("ch", C.c_ushort), ("rate", C.c_uint32), ("bps", C.c_uint32), ("align", C.c_ushort), ("bits", C.c_ushort), ("cb", C.c_ushort)]
        class Hdr(C.Structure): _fields_ = [("data", vp), ("len", C.c_uint32), ("rec", C.c_uint32), ("user", sz), ("flags", C.c_uint32), ("loops", C.c_uint32), ("next", vp), ("res", sz)]
        class CapsOut(C.Structure): _pack_ = 1; _fields_ = [("mid", C.c_ushort), ("pid", C.c_ushort), ("ver", u), ("name", C.c_wchar * 32), ("fm", C.c_uint32), ("ch", C.c_ushort), ("r", C.c_ushort), ("sup", C.c_uint32)]
        class CapsIn(C.Structure): _pack_ = 1; _fields_ = [("mid", C.c_ushort), ("pid", C.c_ushort), ("ver", u), ("name", C.c_wchar * 32), ("fm", C.c_uint32), ("ch", C.c_ushort), ("r", C.c_ushort)]
        w.Fmt, w.Hdr, w.CapsOut, w.CapsIn = Fmt, Hdr, CapsOut, CapsIn
        for d in ("waveIn", "waveOut"):
            getattr(w, d + "Open").argtypes = [vp, u, vp, sz, sz, C.c_uint32]
            getattr(w, d + "GetDevCapsW").argtypes = [sz, vp, u]
            for f in ("PrepareHeader", "UnprepareHeader"): getattr(w, d + f).argtypes = [vp, vp, u]
            for f in ("Reset", "Close"): getattr(w, d + f).argtypes = [vp]
        w.waveInAddBuffer.argtypes = [vp, vp, u]; w.waveOutWrite.argtypes = [vp, vp, u]; w.waveInStart.argtypes = [vp]
        w.waveOutMessage.argtypes = w.waveInMessage.argtypes = [sz, u, vp, vp]
        _w = w
    return _w
def devices(rec):
    """Names of the recording or playback devices, by number (Windows cuts them at 31 characters)."""
    import ctypes as C
    w = winmm(); d = "waveIn" if rec else "waveOut"; out = []
    for i in range(getattr(w, d + "GetNumDevs")()):
        c = (w.CapsIn if rec else w.CapsOut)()
        out.append(c.name if not getattr(w, d + "GetDevCapsW")(i, C.byref(c), C.sizeof(c)) else "")
    return out
def core(name):
    """"Speakers (2- USB PnP Sound Device)" -> "USB PnP Sound Device": what the two halves of one card have in common."""
    m = re.search(r"\((.*?)\)?$", name); return re.sub(r"^\d+- ?", "", m[1] if m else name).strip()
def cards():
    """USB sound cards that can both record and play."""
    p, r = ({n for n in devices(x) if USB_SOUND.search(n)} for x in (False, True)); out = []
    for n in sorted(p):
        c = core(n)
        if any(same(c, core(x)) for x in r) and c not in out: out.append(c)
    return out, sum(1 for n in devices(False) if USB_SOUND.search(n))
def same(a, b): a, b = a.lower(), b.lower(); n = min(len(a), len(b)); return n >= 8 and a[:n] == b[:n]
_said = [""]
def find_card(log):
    """The Digirig's sound card. With two USB sound cards the choice is the user's: a wrong guess would send a headset on the air."""
    c, n = cards(); msg = ""
    if n > 1: msg = "more than one USB sound card (" + ", ".join(x for x in devices(False) if USB_SOUND.search(x)) + '): name the Digirig\'s in the settings file, card = part of its name'
    if msg != _said[0]:
        _said[0] = msg
        if msg: log("SOUND: " + msg)
    return c[0] if c and n == 1 else None
def number(name, rec):
    """Device number for (part of) a name. Raises OSError if there is none, or more than one.
    "PLAYBACK|RECORDING" names the two halves apart."""
    if "|" in name: name = name.split("|")[1 if rec else 0].strip()
    ds = devices(rec); hit = [i for i, d in enumerate(ds) if name.lower() in d.lower()] or [i for i, d in enumerate(ds) if same(core(name), core(d))]
    if len(hit) != 1: raise OSError(f"{'more than one' if hit else 'no'} {'recording' if rec else 'playback'} device named {name!r} (there are: {', '.join(ds) or 'none'})")
    return hit[0]
def is_default(name):
    """Is this card also where Windows plays its own sounds, or its microphone? -> [what]"""
    import ctypes as C
    w = winmm(); out = []
    for rec, what in ((False, "output"), (True, "input")):
        n, f = C.c_uint32(0xFFFFFFFF), C.c_uint32(0)
        try:
            if not (w.waveInMessage if rec else w.waveOutMessage)(0xFFFFFFFFFFFFFFFF, 0x2015, C.addressof(n), C.addressof(f)) and n.value == number(name, rec): out.append(what)
        except OSError: pass
    return out

class Err:
    def __init__(self, o): self.o = o
    def read(self): return self.o.err.encode()
class Wave:
    """One direction of a sound card, mono 16 bit, shaped like the arecord / aplay process the bridge uses on Linux."""
    def __init__(self, name, rec, rate, frame, n):
        import ctypes as C
        self.C, self.w, self.rec, self.frame, self.err, self.dead = C, winmm(), rec, frame, "", False
        self.d = "waveIn" if rec else "waveOut"; self.h = C.c_void_p(); self.ev = kernel().CreateEventW(None, 0, 0, None)
        self.lock = threading.Lock(); self.b = collections.deque(); self.stderr = Err(self); self.stdin = self.stdout = self
        try:
            f = self.w.Fmt(1, 1, rate, rate * 2, 2, 16, 0)
            self._ck("Open", getattr(self.w, self.d + "Open")(C.byref(self.h), number(name, rec), C.byref(f), self.ev, 0, 0x00050000))
            for _ in range(n):
                buf = C.create_string_buffer(frame); h = self.w.Hdr(C.addressof(buf), frame); self._do("PrepareHeader", h); self.b.append((h, buf))
                if rec: self._do("AddBuffer", h)
                else: h.flags |= 1
            if rec: self._ck("Start", self.w.waveInStart(self.h))
        except OSError as e: self._fail(str(e))
    def _ck(self, what, r):
        if r: raise OSError(f"{self.d}{what} error {r}" + {2: " (no such device)", 4: " (used by another program)", 6: " (unplugged)", 1: " (blocked: Windows Settings, Privacy, Microphone)" if self.rec else ""}.get(r, ""))
    def _do(self, what, h):
        f = self.w.waveOutWrite if what == "Write" else getattr(self.w, self.d + what)
        self._ck(what, f(self.h, self.C.byref(h), self.C.sizeof(h)))
    def _fail(self, why):
        self.err = self.err or why
        with self.lock:
            if self.dead: return
            self.dead = True
        if self.h:
            getattr(self.w, self.d + "Reset")(self.h)
            for h, _ in self.b: getattr(self.w, self.d + "UnprepareHeader")(self.h, self.C.byref(h), self.C.sizeof(h))
            getattr(self.w, self.d + "Close")(self.h)
        kernel().CloseHandle(self.ev)
    def _next(self):
        """Waits for the oldest buffer to come back from the card."""
        h = self.b[0][0]; t = time.monotonic()
        while not h.flags & 1:
            if time.monotonic() - t > 2: raise OSError("the sound card stopped (unplugged?)")
            kernel().WaitForSingleObject(self.ev, 100)
        return self.b[0]
    def read(self, n):
        if self.dead: return b""
        try:
            h, buf = self._next(); d = buf.raw[:h.rec].ljust(self.frame, b"\0"); self._do("AddBuffer", h); self.b.rotate(-1); return d
        except OSError as e: self._fail(str(e)); return b""
    def write(self, d):
        if self.dead: raise OSError(self.err)
        try:
            h, buf = self._next(); d = d[:self.frame]; self.C.memmove(buf, d, len(d)); h.len = len(d); h.flags &= ~1; self._do("Write", h); self.b.rotate(-1)
        except OSError as e: self._fail(str(e)); raise
    def flush(self): pass
    def fileno(self): raise OSError("none")
    def poll(self): return 1 if self.dead else None
    def wait(self): return 1

if __name__ == "__main__":
    if sys.argv[1:2] == ["guard"]: guard_main()
    elif WIN:
        print("Playback: " + ", ".join(devices(False))); print("Recording: " + ", ".join(devices(True)))
        import serial.tools.list_ports
        for x in serial.tools.list_ports.comports(): print(f"Port: {x.device}  {x.description}")
