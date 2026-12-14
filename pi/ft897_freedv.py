"""W5PL FT-897D network radio - FreeDV digital voice (used by ft897-netbridge.py).

The modem is Codec 2's own (libcodec2, Ubuntu package libcodec2-1.2), called through ctypes: no extra program runs. The radio stays
in DIG (USB) on its dial; the FreeDV signal is the usual 1.1 kHz or so wide block centred near 1.5 kHz in the audio.

  receive:  radio audio 48 kHz -> 8 kHz -> freedv_rx -> speech 8 kHz -> 48 kHz -> the voice client
  transmit: voice client's mic 48 kHz -> 8 kHz -> freedv_tx -> modem 8 kHz -> 48 kHz -> the radio

Receive and transmit each have their own freedv object (they run in different threads, and one object shares its Codec 2
state between the two). The 48 <-> 8 kHz filters are Codec 2's too (fdmdv_48_to_8_short / fdmdv_8_to_48_short). The call
sign goes out and comes in on the modem's text channel: "reliable text" in 700D / 700E (what FreeDV and FreeDV Reporter
use), plain varicode text in 1600.

RADE V1 and V2 (FreeDV's Radio Autoencoder, what most FreeDV stations use now) come from FreeDV's rade_c library, built on
the Pi by rade/build-rade.sh into rade/lib/, through our small wrapper rade/ft897_rade.cpp (libft897rade.so): 48 kHz in and
out, its own resampling, Opus's FARGAN vocoder, and the V1 call sign in FreeDV's own end-of-over format.
"""
import array, ctypes, ctypes.util, os, threading, time

MODES = {"RADEV1": "v1", "RADEV2": "v2", "700D": 7, "700E": 13, "1600": 0}          # codec2's FREEDV_MODE_*, or RADE
OFDM = ("700D", "700E")
RADE = ("RADEV1", "RADEV2")
# What the panel calls "in sync": the modem locked for LOCK_SEC on end, with an SNR at least this (codec2's own squelch
# levels). Noise and other digital signals (RADE above all) make 700D/1600 lock for a moment at about -2.5 dB.
SHOW_SNR = {"700D": -2.0, "700E": 1.0, "1600": 2.0, "RADEV1": -2.0, "RADEV2": -2.0}
LOCK_SEC = 1.0
TAPS48, TAPS8 = 48, 8                                # FDMDV_OS_TAPS_48K, FDMDV_OS_TAPS_8K
RX_TXT = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_char)
TX_TXT = ctypes.CFUNCTYPE(ctypes.c_char, ctypes.c_void_p)
RT_RX = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p)

_lib = [None, ""]
def lib():
    """libcodec2, or None (then why() says why)."""
    if _lib[0] is None and not _lib[1]:
        for name in (ctypes.util.find_library("codec2"), "libcodec2.so.1.2", "libcodec2.so.1.1", "libcodec2.so", "libcodec2.dylib"):
            if not name: continue
            try: L = ctypes.CDLL(name)
            except OSError: continue
            try:
                vp, sp = ctypes.c_void_p, ctypes.POINTER(ctypes.c_short)
                L.freedv_open.restype = vp; L.freedv_open.argtypes = [ctypes.c_int]
                L.freedv_close.argtypes = [vp]
                for f in ("freedv_nin", "freedv_get_n_speech_samples", "freedv_get_n_max_speech_samples", "freedv_get_n_nom_modem_samples",
                          "freedv_get_n_max_modem_samples", "freedv_get_n_tx_modem_samples", "freedv_get_sync",
                          "freedv_get_modem_sample_rate", "freedv_get_speech_sample_rate"):
                    getattr(L, f).argtypes = [vp]; getattr(L, f).restype = ctypes.c_int
                L.freedv_rx.argtypes = [vp, sp, sp]; L.freedv_rx.restype = ctypes.c_int
                L.freedv_tx.argtypes = [vp, sp, sp]; L.freedv_tx.restype = None
                L.freedv_set_squelch_en.argtypes = [vp, ctypes.c_bool]
                L.freedv_set_clip.argtypes = [vp, ctypes.c_bool]
                L.freedv_set_tx_bpf.argtypes = [vp, ctypes.c_int]
                L.freedv_get_modem_stats.argtypes = [vp, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_float)]
                L.freedv_set_callback_txt.argtypes = [vp, RX_TXT, TX_TXT, vp]
                L.reliable_text_create.restype = vp
                L.reliable_text_set_string.argtypes = [vp, ctypes.c_char_p, ctypes.c_int]
                L.reliable_text_use_with_freedv.argtypes = [vp, vp, RT_RX, vp]
                L.reliable_text_reset.argtypes = [vp]
                L.reliable_text_unlink_from_freedv.argtypes = [vp]
                L.reliable_text_destroy.argtypes = [vp]
                L.fdmdv_48_to_8_short.argtypes = [sp, sp, ctypes.c_int]
                L.fdmdv_8_to_48_short.argtypes = [sp, sp, ctypes.c_int]
            except AttributeError as e:
                _lib[1] = f"{name} is too old for FreeDV ({e})"; continue
            _lib[0] = L; _lib[1] = ""; break
        else:
            if not _lib[1]: _lib[1] = "Codec 2 is not installed on the Pi: sudo apt install codec2 (it brings libcodec2)"
    return _lib[0]
def why(mode=None):
    """Why FreeDV (or this mode of it) can't run here, or ""."""
    if mode in RADE: rlib(); return _rl[1]
    lib(); return _lib[1]

RADE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rade", "lib")
_rl = [None, ""]
def rlib():
    """libft897rade (RADE), or None (then why("RADEV1") says why)."""
    if _rl[0] is None and not _rl[1]:
        p = os.path.join(RADE_DIR, "libft897rade.so")
        if not os.path.exists(p): _rl[1] = "RADE is not built on the Pi: run rade/build-rade.sh (see the manual)"; return None
        try: L = ctypes.CDLL(p)
        except OSError as e: _rl[1] = f"RADE library won't load: {e}"; return None
        vp, sp = ctypes.c_void_p, ctypes.POINTER(ctypes.c_short)
        L.fr48_open.restype = vp; L.fr48_open.argtypes = [ctypes.c_int, ctypes.c_int]
        L.fr48_close.argtypes = [vp]; L.fr48_core.restype = vp; L.fr48_core.argtypes = [vp]
        L.fr48_rx.argtypes = [vp, ctypes.c_char_p, ctypes.c_int, sp]
        L.fr48_tx.argtypes = [vp, ctypes.c_char_p, ctypes.c_int, sp, ctypes.c_float]
        L.fr48_end.argtypes = [vp]; L.fr48_reset.argtypes = [vp]
        L.fr48_pending.argtypes = [vp]; L.fr48_pending.restype = ctypes.c_int
        L.fr_rx_stats.argtypes = [vp, ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_float), ctypes.POINTER(ctypes.c_float)]
        L.fr_rx_call.argtypes = [vp, ctypes.c_char_p]; L.fr_rx_call.restype = ctypes.c_int
        L.fr_tx_set_call.argtypes = [vp, ctypes.c_char_p]
        _rl[0] = L; _rl[1] = ""
    return _rl[0]

def _at(buf, n):
    """A pointer n shorts into a ctypes short array."""
    return ctypes.cast(ctypes.byref(buf, 2 * n), ctypes.POINTER(ctypes.c_short))

class Down:
    """48 kHz -> 8 kHz, 16-bit mono bytes in, a list of ints out (any multiple of 6 samples in)."""
    def __init__(self): self.mem = [0] * TAPS48
    def process(self, data):
        L = lib(); xs = array.array("h"); xs.frombytes(data); n = len(xs) // 6
        if not n: return []
        buf = (ctypes.c_short * (TAPS48 + 6 * n))(*self.mem, *xs[:6 * n]); out = (ctypes.c_short * n)()
        L.fdmdv_48_to_8_short(out, _at(buf, TAPS48), n)
        self.mem = list(buf[:TAPS48]); return list(out)

class Up:
    """8 kHz -> 48 kHz, a list of ints in, 16-bit mono bytes out."""
    def __init__(self): self.mem = [0] * TAPS8
    def process(self, xs):
        L = lib(); n = len(xs)
        if not n: return b""
        buf = (ctypes.c_short * (TAPS8 + n))(*self.mem, *xs); out = (ctypes.c_short * (6 * n))()
        L.fdmdv_8_to_48_short(out, _at(buf, TAPS8), n)
        self.mem = list(buf[:TAPS8]); return bytes(out)

def _clip(v): return 32767 if v > 32767 else -32768 if v < -32768 else int(v)

class Rx:
    """The receiver: radio audio in, decoded speech out (the same length, so the link keeps its pace). Speech comes from the
    modem in bursts of a frame (40-160 ms), so it is held back by a little more than one frame to play smoothly."""
    def __init__(self, mode="700E", analog=False):
        L = lib()
        if not L: raise RuntimeError(why())
        self.mode = mode; self.f = L.freedv_open(MODES[mode])
        if not self.f: raise RuntimeError(f"freedv_open({mode}) failed")
        L.freedv_set_squelch_en(self.f, not analog)
        self.n_max_speech = L.freedv_get_n_max_speech_samples(self.f); self.n_speech = L.freedv_get_n_speech_samples(self.f)
        self.n_max_modem = L.freedv_get_n_max_modem_samples(self.f)
        self.sp = (ctypes.c_short * self.n_max_speech)(); self.dm = (ctypes.c_short * self.n_max_modem)()
        self.down, self.up = Down(), Up()
        self.modem = []; self.speech = []; self.playing = False
        self.lock = threading.Lock()
        self.sync = False; self.locked = False; self._since = None; self._t = 0.0; self.snr = None; self.text = ""; self.heard = None      # heard: (call, time, snr) when a call sign came in
        self._txt = []; self.rt = None
        if mode in OFDM:
            self._rt_cb = RT_RX(self._on_rt)
            self.rt = L.reliable_text_create(); L.reliable_text_use_with_freedv(self.rt, self.f, self._rt_cb, None)
        else:
            self._rx_cb = RX_TXT(self._on_ch); self._tx_cb = TX_TXT(lambda s: b"\0")
            L.freedv_set_callback_txt(self.f, self._rx_cb, self._tx_cb, None)
    def _on_rt(self, rt, txt, n, state):
        call = (txt or b"")[:n].decode("ascii", "replace").strip()
        if call:
            self.heard = (call, time.time(), self.snr)
            lib().reliable_text_reset(self.rt)       # (so the same call sign is reported again after a new over)
    def _on_ch(self, state, ch):
        c = ch.decode("ascii", "replace") if isinstance(ch, bytes) else chr(ch)
        if c in ("\r", "\n"):
            w = "".join(self._txt).strip(); self._txt = []
            if w: self.heard = (w.split()[0][:12], time.time(), self.snr)
        elif c.isprintable(): self._txt = (self._txt + [c])[-40:]
    def process(self, data):
        L = lib()
        with self.lock:
            self.modem += self.down.process(data)
            while True:
                nin = L.freedv_nin(self.f)
                if len(self.modem) < nin: break
                for i in range(nin): self.dm[i] = self.modem[i]
                del self.modem[:nin]
                n = L.freedv_rx(self.f, self.sp, self.dm)
                self.speech += self.sp[:n]
            s, snr = ctypes.c_int(0), ctypes.c_float(0)
            L.freedv_get_modem_stats(self.f, ctypes.byref(s), ctypes.byref(snr))
            self.sync = bool(s.value); self.snr = round(snr.value, 1) if self.sync else None
            self._t += len(data) / 96000; now = self._t           # (audio time: the same live or from a file)
            if not self.sync or self.snr < SHOW_SNR[self.mode]: self._since = None
            elif self._since is None: self._since = now
            self.locked = self._since is not None and now - self._since >= LOCK_SEC     # (what the panel shows)
            want = len(data) // 12                   # 8 kHz samples for this much 48 kHz audio
            if not self.playing and len(self.speech) >= self.n_max_speech + want: self.playing = True
            if self.playing and len(self.speech) >= want:
                out = self.speech[:want]; del self.speech[:want]
            else:
                self.playing = False; out = [0] * want
            if len(self.speech) > 4 * self.n_max_speech: del self.speech[:len(self.speech) - 2 * self.n_max_speech]
            return self.up.process(out)
    def close(self):
        L = lib()
        with self.lock:
            if self.rt: L.reliable_text_unlink_from_freedv(self.rt); L.reliable_text_destroy(self.rt); self.rt = None
            if self.f: L.freedv_close(self.f); self.f = None

class Tx:
    """The transmitter: speech in, modem audio out (the same length). The first modem frame needs a frame of speech, so the
    signal starts that much (40-160 ms) after the key; silence goes out meanwhile. level: the modem's peak, 0-1."""
    def __init__(self, mode="700E", call=""):
        L = lib()
        if not L: raise RuntimeError(why())
        self.mode = mode; self.f = L.freedv_open(MODES[mode])
        if not self.f: raise RuntimeError(f"freedv_open({mode}) failed")
        if mode in OFDM: L.freedv_set_clip(self.f, True); L.freedv_set_tx_bpf(self.f, 1)     # (as FreeDV itself: lower peaks, a clean edge)
        self.n_speech = L.freedv_get_n_speech_samples(self.f)
        self.n_modem = L.freedv_get_n_tx_modem_samples(self.f) if mode in OFDM else L.freedv_get_n_nom_modem_samples(self.f)
        self.sp = (ctypes.c_short * self.n_speech)(); self.mo = (ctypes.c_short * max(self.n_modem, L.freedv_get_n_max_modem_samples(self.f)))()
        self.rt = None; self.call = ""; self._cs = []; self._tx_cb = self._rx_cb = None
        if mode in OFDM:
            self._rt_cb = RT_RX(lambda *a: None)
            self.rt = L.reliable_text_create(); L.reliable_text_use_with_freedv(self.rt, self.f, self._rt_cb, None)
        else:
            self._rx_cb = RX_TXT(lambda s, c: None); self._tx_cb = TX_TXT(self._next_ch)
            L.freedv_set_callback_txt(self.f, self._rx_cb, self._tx_cb, None)
        self.set_call(call)
        self.norm = 1.0; self.norm = self._measure()
        self.reset()
    def set_call(self, call):
        call = "".join(c for c in (call or "").upper() if c.isalnum() or c in "/-")[:8]
        if call == self.call: return
        self.call = call
        if self.rt: lib().reliable_text_set_string(self.rt, call.encode(), len(call))
    def _next_ch(self, state):
        if not self.call: return b"\0"
        if not self._cs: self._cs = list(self.call + "\r")
        return self._cs.pop(0).encode()
    def _measure(self):
        """1 / the modem's typical peak (over 1 s of a test voice), so that level 1.0 peaks at full scale."""
        import math
        L = lib(); pk = 1
        for k in range(max(1, 8000 // self.n_speech)):
            for i in range(self.n_speech):
                t = (k * self.n_speech + i) / 8000; self.sp[i] = int(8000 * math.sin(2 * math.pi * 300 * t) * (1 + math.sin(2 * math.pi * 3 * t)))
            L.freedv_tx(self.f, self.mo, self.sp)
            pk = max(pk, max(abs(v) for v in self.mo[:self.n_modem]))
        return 1 / pk
    def reset(self):
        """A new over: nothing left from the last one."""
        self.down = Down(); self.up = Up(); self.speech = []; self.modem = []
    def process(self, data, level):
        L = lib(); want = len(data) // 12
        self.speech += self.down.process(data)
        while len(self.speech) >= self.n_speech:
            for i in range(self.n_speech): self.sp[i] = self.speech[i]
            del self.speech[:self.n_speech]
            L.freedv_tx(self.f, self.mo, self.sp)
            g = self.norm * level * 32767
            self.modem += [_clip(v * g) for v in self.mo[:self.n_modem]]
        if len(self.modem) >= want: out = self.modem[:want]; del self.modem[:want]
        else: out = [0] * want                       # (only before the first frame)
        return self.up.process(out)
    def close(self):
        L = lib()
        if self.rt: L.reliable_text_unlink_from_freedv(self.rt); L.reliable_text_destroy(self.rt); self.rt = None
        if self.f: L.freedv_close(self.f); self.f = None

class RadeRx:
    """RADE receiver: as Rx. analog: when not in sync, the radio itself is heard (RADE has no squelch of its own to open)."""
    def __init__(self, mode="RADEV1", analog=False):
        L = rlib()
        if not L: raise RuntimeError(why(mode))
        self.mode = mode; self.analog = analog
        self.h = L.fr48_open(1 if mode == "RADEV2" else 0, 0)
        if not self.h: raise RuntimeError(f"RADE {mode} won't open")
        self.core = L.fr48_core(self.h)
        self.lock = threading.Lock(); self.out = None
        self.sync = False; self.locked = False; self._since = None; self._t = 0.0; self.snr = None; self.foff = None; self.heard = None
    def process(self, data):
        L = rlib(); n = len(data) // 2 // 6 * 6
        with self.lock:
            if self.out is None or len(self.out) < n: self.out = (ctypes.c_short * max(n, 1))()
            L.fr48_rx(self.h, bytes(data[:2 * n]), n, self.out)
            s, snr, fo = ctypes.c_int(0), ctypes.c_float(0), ctypes.c_float(0)
            L.fr_rx_stats(self.core, ctypes.byref(s), ctypes.byref(snr), ctypes.byref(fo))
            self.sync = bool(s.value); self.snr = round(snr.value, 1) if self.sync else None; self.foff = round(fo.value, 1) if self.sync else None
            self._t += len(data) / 96000; now = self._t           # (audio time: the same live or from a file)
            if not self.sync or self.snr < SHOW_SNR[self.mode]: self._since = None
            elif self._since is None: self._since = now
            self.locked = self._since is not None and now - self._since >= LOCK_SEC
            b = ctypes.create_string_buffer(16)
            if L.fr_rx_call(self.core, b):
                call = b.value.decode("ascii", "replace").strip()
                if call: self.heard = (call, time.time(), self.snr)
            if self.analog and not self.sync: return data
            return bytes(memoryview(self.out).cast("B")[:2 * n]) + bytes(len(data) - 2 * n)
    def close(self):
        with self.lock:
            if self.h: rlib().fr48_close(self.h); self.h = None

class RadeTx:
    """RADE transmitter: as Tx, plus end(): the end-of-over frame (V1: with the call sign), which goes out when the PTT is
    let go, and pending(): how much of it (48 kHz samples) is still to go."""
    def __init__(self, mode="RADEV1", call=""):
        L = rlib()
        if not L: raise RuntimeError(why(mode))
        self.mode = mode; self.h = L.fr48_open(1 if mode == "RADEV2" else 0, 1)
        if not self.h: raise RuntimeError(f"RADE {mode} won't open")
        self.core = L.fr48_core(self.h); self.out = None; self.call = None
        self.norm = 1.0; self.norm = self._measure() * 32767        # (then level 1.0 peaks at 32767)
        self.set_call(call); self.reset()
    def set_call(self, call):
        call = "".join(c for c in (call or "").upper() if c.isalnum() or c in "/-")[:8]
        if call == self.call: return
        self.call = call; rlib().fr_tx_set_call(self.core, call.encode())
    def _measure(self):
        """1 / the signal's typical peak (over 2 s of a test voice), so that level 1.0 peaks at full scale."""
        import math
        pk = 1
        for k in range(100):
            v = array.array("h", [int(8000 * math.sin(2 * math.pi * 150 * h * (k * 960 + i) / 48000) / h * (1 + math.sin(2 * math.pi * 3 * (k * 960 + i) / 48000)))
                                  for i in range(960) for h in (1,)]).tobytes()
            o = self.process(v, 1.0)
            if k > 10: pk = max(pk, max(map(abs, array.array("h", o))))
        return 1 / pk
    def reset(self):
        """A new over: nothing left from the last one."""
        rlib().fr48_reset(self.h)
    def process(self, data, level):
        L = rlib(); n = len(data) // 2 // 6 * 6
        if self.out is None or len(self.out) < n: self.out = (ctypes.c_short * max(n, 1))()
        L.fr48_tx(self.h, bytes(data[:2 * n]), n, self.out, self.norm * level)
        return bytes(memoryview(self.out).cast("B")[:2 * n]) + bytes(len(data) - 2 * n)
    def end(self): rlib().fr48_end(self.h)
    def pending(self): return rlib().fr48_pending(self.h)
    def close(self):
        if self.h: rlib().fr48_close(self.h); self.h = None

def make_rx(mode, analog=False): return RadeRx(mode, analog) if mode in RADE else Rx(mode, analog)
def make_tx(mode, call=""): return RadeTx(mode, call) if mode in RADE else Tx(mode, call)
