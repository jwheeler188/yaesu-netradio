#!/usr/bin/env python3
"""W5PL FT-897D network radio - bridge (runs on the Raspberry Pi the Digirig is plugged into). Also for the FT-891 (--radio ft891).

Shares a Yaesu FT-897D + Digirig on the network so a laptop anywhere in the house can run WSJT-X, VARA, Pat etc.:
  CAT + PTT  TCP 4533  Hamlib rigctld protocol: apps use "Hamlib NET rigctl", server PI-ADDRESS:4533
  audio      TCP 4534  ft897-audio.py on the laptop plays receive audio into BlackHole / VB-CABLE and sends the
                       app's transmit audio back (48 kHz, 16-bit, mono, uncompressed: ~0.8 Mbit/s each way)

The Digirig is two USB devices: a CP2102 serial port (CAT, PTT on RTS) and a CM108 sound card. rigctld (Hamlib)
runs here as a child process on 127.0.0.1; the CAT port is a proxy in front of it that watches PTT commands.

Safety: the bridge un-keys the radio itself if, while it transmits,
  - the laptop's audio link drops or its transmit audio stops for --stall seconds (Wi-Fi drop, laptop asleep),
  - the app that keyed it disconnects (crash, Wi-Fi drop), or
  - it has been keyed for --tx-timeout seconds.
Transmit audio is only ever passed to the radio while it is keyed by CAT; the laptop sends none otherwise.
One laptop at a time owns the audio link: a second one is refused while the first is alive.

Web panel on TCP 8080 (panel.html): frequency, mode, VFO, split, RIT, FM repeater settings, PTT and meters (S, power,
ALC, SWR) from any browser. "Take control" gives one computer the radio: every other CAT and audio connection is closed
and new ones from other computers are refused until that computer releases it (or has not been heard from for a while).
Whoever is using the radio is asked first. The administration page (/admin) sets the passwords, the bands and ranges
where transmitting is locked, and the high-SWR shutdown (ft897_access.py).
"""
import argparse, array, collections, datetime, shutil, fcntl, json, math, os, queue, re, signal, socket, statistics, struct, subprocess, sys, threading, time, glob, urllib.parse
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from http.cookies import SimpleCookie, CookieError
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ft897_access as acc
from ft897_lsb import Invert, PIVOT
import ft897_cw as cwm
import ft897_bcast as bcm
import ft897_kb as kbm
import ft897_sstv as svm
import ft897_rx as rxm
import ft897_faxtimes as fxt
import ft897_faxlabel as fxl
import ft897_faxlog as fxlog
import ft897_sched as sch
import ft897_prop
import ft897_fldigi as flm
import ft897_freedv as fdv
import ft897_reporter as repm
import ft897_wfid as wfm
import ft897_agw as agw
import ft897_pkdir as pkd
import ft897_mail as mailm
import ft897_vmon as vmon
import xmlrpc.client
import ft897_aprs as aprs
import ft897_varac
import ft897_maps as maps
from ft897_tap import TickClean
import ft897_radio as radios
from ft897_radio import parse_raw
cfg = acc.cfg

VERSION = "2026.11.28"                     # bridge build (logs, client checks)
RELEASE = "1.0.0-beta.7"                    # yaesu-netradio release, shown on the panel
p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.ArgumentDefaultsHelpFormatter)
p.add_argument("--cat-port", type=int, default=4533, help="TCP port for CAT (Hamlib NET rigctl)")
p.add_argument("--audio-port", type=int, default=4534, help="TCP port for ft897-audio.py")
p.add_argument("--web-port", type=int, default=8080, help="TCP port for the web control panel (0 = off)")
p.add_argument("--tls-port", type=int, default=8443, help="TCP port for the same panel over HTTPS (needed for the webcam in SSTV; 0 = off)")
p.add_argument("--bind", default="0.0.0.0", help="address to listen on (0.0.0.0 = all networks)")
p.add_argument("--radio", default="", choices=["", *radios.RADIOS], help="which radio (default: ft897d, or the one --model belongs to)")
p.add_argument("--serial", default="", help="CAT serial device (default: FT-897D the Digirig's CP2102, 10c4:ea60; FT-891 the radio's own "
               "USB, CP2105 10c4:ea70, first port)")
p.add_argument("--baud", type=int, default=0, help="CAT baud rate: must match the radio's CAT RATE menu (0 = FT-897D 38400; FT-891: found by asking)")
p.add_argument("--ptt", default="", choices=["", "RTS", "DTR", "CAT"], help="how to key the radio (default: FT-897D with Digirig RTS, FT-891 CAT)")
p.add_argument("--ptt-serial", default="", help="serial device for RTS / DTR keying, if it is not the CAT device")
p.add_argument("--model", type=int, default=0, help="Hamlib rig model, only if it is not the usual one (the FT-897, 897D and 857 all run as 1023)")
p.add_argument("--rigctld", default="rigctld", help="rigctld program")
p.add_argument("--rigctld-port", type=int, default=14533, help="internal rigctld port (127.0.0.1 only)")
p.add_argument("--card", default="", help="ALSA device for the Digirig's sound card (default: first USB sound card, "
               "as plughw:CARD=...,DEV=0); 'null' for a test without a radio")
p.add_argument("--rate", type=int, default=48000, help="audio sample rate")
p.add_argument("--stall", type=float, default=1.5, help="un-key if TX audio from the laptop stops for this long (s)")
p.add_argument("--no-audio-check", action="store_true", help="allow keying with no laptop audio link (e.g. CW keyer "
               "apps); the disconnect and --tx-timeout checks still apply")
p.add_argument("--xara", default="~/.local/bin/xara", help="xara, the VARA-compatible modem for Winlink on the Pi")
p.add_argument("--xara-monitor", default="~/.local/bin/xara-monitor", help="xara-monitor, Xara's passive VARA HF monitor (the VARA page)")
p.add_argument("--ardop", default="~/.local/bin/ardopcf", help="ardopcf, the ARDOP modem for Winlink on the Pi")
p.add_argument("--fldigi", default="fldigi", help="fldigi, the modem engine for Olivia, MT63, Thor, MFSK, Hell (run headless under Xvfb)")
p.add_argument("--pat", default="", help="Pat, the Winlink mail program (default: pat, or pat-winlink as Ubuntu's own package names it)")
p.add_argument("--varac-db", default="~/VarAC/VarAC.db", help="VarAC's database, shown read-only on the /varac page")
p.add_argument("--pat-port", type=int, default=8092, help="TCP port for Pat's mailbox web page while Winlink runs")
p.add_argument("--dummy", action="store_true", help="test mode: Hamlib dummy rig, ALSA null audio, no radio needed")
p.add_argument("-v", "--verbose", action="store_true", help="log PTT, frequency changes and connections")
a = p.parse_args()
TX_RAW = os.environ.get("FT897_TX_RAW", "") if a.dummy else ""        # test mode only: a file that gets the transmit audio
FAKE = os.environ.get("FT897_FAKE_METERS", "") if a.dummy else ""      # test mode only: a file with {"freq", "split", "swr", "hi_swr"}
RADIO = radios.pick(a.radio, a.model)
VARAC = ft897_varac.Reader(a.varac_db)
if not a.model or RADIO.key == "ft897d": a.model = RADIO.model      # (1043 and 1022 swap the VFOs by themselves: ft897_radio.py)
if not a.ptt: a.ptt = RADIO.ptt
if a.dummy: a.model = 1; a.card = a.card or "null"
if RADIO.swr_level: acc.DEFAULT["swr"]["level"] = cfg["swr"]["level"] = RADIO.swr_level
acc.DEFAULT["bands"][:] = [b for b in acc.DEFAULT["bands"] if b["lo"] < RADIO.max_hz]
cfg["bands"] = [b for b in cfg["bands"] if b["lo"] < RADIO.max_hz]
if a.ptt == "CAT": a.ptt = "RIG"                # rigctld's word for it

FRAME_MS = 20
FRAME = a.rate * 2 * FRAME_MS // 1000          # bytes of S16LE mono per 20 ms
PREBUF = FRAME * 8      # TX jitter buffer: start playing at 160 ms queued (Wi-Fi jitter); the client may ask for more
TXMAX_EXTRA = a.rate * 2 * 250 // 1000          # drop TX audio queued beyond the buffer + 250 ms (latency cap)

_log_lock = threading.Lock()
def log(msg):
    with _log_lock: print(f"{datetime.datetime.now(datetime.timezone.utc):%Y-%m-%d %H:%M:%S} {msg}", flush=True)

lock = threading.RLock()
st = {"keyed": False, "keyed_by": None, "key_ts": 0.0, "audio": None, "audio_addr": None, "last_frame": 0.0,
      "last_audio": 0.0, "txq": bytearray(), "playing": False, "rig_ok": False, "freq": None, "tuned": None,
      "tx_played": 0, "tx_sound": 0, "underruns": 0,
      "draining": False, "last_sound": 0.0, "tx_sq": 0, "tx_n": 0, "tx_peak": 0, "tx_meter": [], "prebuf": PREBUF,
      "smeter_live": not RADIO.ticks, "owner": None, "owner_name": None, "owner_seen": 0.0, "cat_clients": {}, "audio_ip": None, "audio_since": 0.0,
      "req": None, "answers": {}, "swr_n": 0, "tx_hz": 0, "vfo_freq": {}, "meter_ok": True, "web_ptt_seen": 0.0, "panel_seen": 0.0, "panels": {}, "rig": {}, "rit": 0,
      "lsb": False, "lsb_at": 0.0, "cw": 0, "cw_at": 0.0, "kb": False, "kb_at": 0.0, "sv": False, "sv_at": 0.0, "rx": False, "rx_at": 0.0, "fl": False, "fl_at": 0.0, "dv": False, "dv_at": 0.0, "user_at": 0.0, "rx_sched": None, "cat_fail": 0, "cat_dead": False, "alive_at": 0.0, "stuck": None, "unkeys": 0,
      "rpt": {"shift": None, "offset": None, "tone": None, "mode": None, "dcs": None, "hz": 0}, "last_tx": 0, "unkey_at": 0.0}      # last set over CAT: the radio can't report it                     # software LSB on: the radio is in DIG, its dial PIVOT Hz below the LSB carrier

def db_num(v):
    """Level in dBFS as a number (-120 for silence)."""
    return 20 * math.log10(v / 32768) if v >= 1 else -120.0
def dbfs(v):
    import math
    return f"{20 * math.log10(v / 32768):.0f} dBFS" if v >= 1 else "silent"

def ip_of(addr):
    ip = addr[0]
    return ip[7:] if ip.startswith("::ffff:") else ip

def allowed(ip):
    """While someone has taken control, only their computer (and the Pi itself) may use the radio."""
    with lock: o = st["owner"]
    return ip == "127.0.0.1" or (ip == o if o is not None else not cfg["need_control"])

def why_not(): return f"radio controlled by {st['owner_name']}" if st["owner"] else "take control first"

def seen(ip):
    with lock:
        if st["owner"] == ip: st["owner_seen"] = time.time()

_names = {}
def host_name(ip):
    """Reverse-DNS name for the panel's connection list (looked up once, in the background)."""
    if ip not in _names:
        _names[ip] = ip
        def look():
            try: _names[ip] = socket.gethostbyaddr(ip)[0].split(".")[0]
            except OSError: pass
        threading.Thread(target=look, daemon=True).start()
    return _names[ip]

# ---------------------------------------------------------------- frames (audio link)
# type (1 byte) + length (2 bytes, big endian) + payload
#   bridge -> laptop: H hello (JSON)  A RX audio  K keyed state b"1"/b"0"  B busy (text, then close)
#   laptop -> bridge: H hello (JSON)  A TX audio (only while keyed)  P heartbeat  k "K received, RX flushed"
def send_frame(sock, t, payload=b""):
    sock.sendall(t + struct.pack(">H", len(payload)) + payload)

def recv_exact(sock, n):
    b = bytearray()
    while len(b) < n:
        d = sock.recv(n - len(b))
        if not d: raise ConnectionError("closed")
        b += d
    return bytes(b)

def recv_frame(sock):
    h = recv_exact(sock, 3)
    n = struct.unpack(">H", h[1:])[0]
    return h[:1], recv_exact(sock, n) if n else b""

audio_send_lock = threading.Lock()
def audio_send(t, payload=b""):
    with lock: c = st["audio"]
    if c is None: return
    try:
        with audio_send_lock: send_frame(c, t, payload)
    except OSError as e:
        drop_audio(c, f"send failed: {e}")

# ---------------------------------------------------------------- devices
def find_serial():
    if a.serial: return a.serial
    if a.dummy: return None
    if RADIO.key == "ft891":                       # the radio's own USB has two ports: the first (Enhanced) is CAT
        for d in sorted(glob.glob("/dev/serial/by-id/*CP2105*")):
            if "-if00" in d: return os.path.realpath(d)
        try:
            import serial.tools.list_ports
            for port in serial.tools.list_ports.comports():
                if port.vid == 0x10C4 and port.pid == 0xEA70 and "Enhanced" in (port.interface or "Enhanced"): return port.device
        except ImportError: pass
        return None
    for d in sorted(glob.glob("/dev/serial/by-id/*")):
        if "CP2105" not in d and ("CP210" in d or "Digirig" in d or "digirig" in d): return os.path.realpath(d)
    try:
        import serial.tools.list_ports
        for port in serial.tools.list_ports.comports():
            if port.vid == 0x10C4 and port.pid == 0xEA60: return port.device
    except ImportError: pass
    return None

def find_card():
    if a.card: return a.card
    for d in sorted(glob.glob("/proc/asound/card[0-9]*")):
        if os.path.exists(d + "/usbid"):
            with open(d + "/id") as f: return f"plughw:CARD={f.read().strip()},DEV=0"
    return None

def card_index(dev):
    """plughw:CARD=Device,DEV=0 -> ALSA card id for amixer"""
    return dev.split("CARD=")[1].split(",")[0] if "CARD=" in dev else None

# ---------------------------------------------------------------- rigctld (child process)
rig_proc = None
def rig_loop():
    global rig_proc
    warned = False
    while True:
        dev = find_serial()
        if dev is None and not a.dummy:
            if not warned: log(f"waiting for {RADIO.serial_hint} to appear..."); warned = True
            time.sleep(2); continue
        warned = False
        cmd = [a.rigctld, "-m", str(a.model), "-T", "127.0.0.1", "-t", str(a.rigctld_port)]
        if a.dummy: cmd += ["-P", "RIG"]
        else:
            baud = a.baud or RADIO.baud
            if not baud:                                        # FT-891: ask it at each speed
                baud = radios.find_baud(dev)
                if baud: log(f"{RADIO.name} found on {dev} at {baud} baud")
                else:
                    log(f"no {RADIO.name} answers on {dev}: is it on? (tried every CAT RATE)"); time.sleep(5); continue
            cmd += ["-r", dev, "-s", str(baud), "-P", a.ptt] + RADIO.rigctld_args
            if a.ptt != "RIG": cmd += ["-p", a.ptt_serial or dev]
        log("starting " + " ".join(cmd))
        try:
            rig_proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        except FileNotFoundError:
            log(f"{a.rigctld} not found: sudo apt install libhamlib-utils"); time.sleep(10); continue
        threading.Thread(target=rig_ready, daemon=True).start()
        for line in rig_proc.stdout:
            line = line.rstrip()
            if line: log("rigctld: " + line)
        rc = rig_proc.wait()
        with lock: st["rig_ok"] = False
        log(f"rigctld stopped (exit {rc}): restarting in 3 s")
        time.sleep(3)

def rig_cmd(line, timeout=3.0):
    """Send one command to rigctld on a connection of our own; returns the reply text."""
    s = socket.create_connection(("127.0.0.1", a.rigctld_port), timeout=timeout)
    try:
        s.sendall(line.encode() + b"\n")
        out = b""
        while not out.endswith(b"\n"):
            d = s.recv(4096)
            if not d: break
            out += d
        return out.decode(errors="replace").strip()
    finally: s.close()

def rig_ready():
    for _ in range(50):
        time.sleep(0.2)
        try:
            f = rig_cmd("f")
            with lock: st["rig_ok"] = True
            log(f"radio answering: {int(f) / 1e6:.4f} MHz" if f.isdigit() else f"rigctld up (f -> {f!r})")
            try:
                if not a.dummy and not st["keyed"] and a.ptt == "RIG":       # left transmitting by a crash? CAT keying stays on by itself
                    if radio.tx_status() == "tx":
                        log("SAFETY: the radio was transmitting when the bridge started: un-keying it"); rig_cmd("T 0"); radio.release()
                if not a.dummy and not radio.alive(): log("the radio does not answer a status request")
                if radio.check(): log("NOT the right radio: " + radio.check())
            except Exception as e: log(f"start check: {e!r}")
            try: lsb_resume(); cw_resume(); svl_resume()
            except Exception as e: log(f"software LSB / CW not resumed: {e!r}")
            return
        except (OSError, ValueError): pass
    log(f"rigctld does not answer: check the CAT cable, the radio's menu {RADIO.baud_menu}, and that the radio is on")

# ---------------------------------------------------------------- PTT state + safety
def set_keyed(on, who, why=""):
    with lock:
        if on == st["keyed"]:
            if on: st["keyed_by"] = who
            return
        wf = not on and wf_mine()                      # (a waterfall ID has its own Level: it says nothing about the mode's)
        st["keyed"] = on; st["keyed_by"] = who if on else None
        stats = ""; rec = None
        if on:
            st["key_ts"] = time.time(); st["txq"].clear(); st["playing"] = False
            st["tx_played"] = st["tx_sound"] = st["underruns"] = 0
            st["tx_sq"] = st["tx_n"] = st["tx_peak"] = 0
            st["tx_meter"] = []; st["swr_n"] = 0; st["meter_ok"] = None; st["safety"] = None
        else:
            r2 = a.rate * 2
            stats = (f": {time.time() - st['key_ts']:.1f} s keyed, {st['tx_played'] / r2:.2f} s of audio sent to the "
                     f"radio ({st['tx_sound'] / r2:.2f} s not silent), {st['underruns']} underruns, "
                     f"{len(st['txq']) / r2:.2f} s left unplayed, audio level "
                     f"{dbfs((st['tx_sq'] / max(st['tx_n'], 1)) ** 0.5)} average, {dbfs(st['tx_peak'])} peak")
            m = st["tx_meter"]
            rec = {"dur": round(time.time() - st["key_ts"], 1), "sound": round(st["tx_sound"] / r2, 2),
                   "avg": round(db_num((st["tx_sq"] / max(st["tx_n"], 1)) ** 0.5), 1), "peak": round(db_num(st["tx_peak"]), 1),
                   "po": round(max(x[0] for x in m), 3) if m else None, "alc": round(max(x[1] for x in m), 3) if m else None}
            if m:
                n15 = lambda k: f"{max(x[k] for x in m) * 15:.0f}/15 max, {sum(x[k] for x in m) / len(m) * 15:.1f} average"
                stats += f"; radio meters ({len(m)} reads): power {n15(0)}; ALC {n15(1)}; SWR {n15(2)}"
            st["txq"].clear(); st["playing"] = False
    if rec and not wf: threading.Thread(target=adv_add, args=(rec,), daemon=True).start()     # (its own thread: it takes the Winlink and APRS locks)
    if not on:
        with lock: st["unkeys"] += 1; n = st["unkeys"]; st["last_tx"] = st["tx_hz"]; st["unkey_at"] = st["cmd_at"] = time.time()       # (cmd_at: the poller reads the dial again at once)
        threading.Thread(target=verify_rx, args=(n,), daemon=True).start()
    if a.verbose or why: log(("radio KEYED" if on else "radio un-keyed") + (f" ({why})" if why else "") + stats)
    audio_send(b"K", b"1" if on else b"0")

def safety_unkey(why):
    log(f"SAFETY: un-keying the radio: {why}")
    try:
        r = rig_cmd("T 0")
        if r != "RPRT 0": log(f"SAFETY: rigctld answered {r!r} to T 0")
    except OSError as e:
        log(f"SAFETY: rigctld unreachable ({e}): restarting it (releases PTT)")
        if rig_proc and rig_proc.poll() is None: rig_proc.terminate()
    set_keyed(False, None, "safety")

# ---------------------------------------------------------------- software LSB (mode "DLSB" to the panel; ft897_lsb.py)
LSB_FILE = "/dev/shm/ft897-lsb.json" if RADIO.caps["lsb"] and os.path.isdir("/dev/shm") and not a.dummy else ""      # survives a restart of the bridge, not of the Pi
inv_rx, inv_tx = Invert(), Invert()
RPT_FILE = "/dev/shm/ft897-rpt.json" if not RADIO.caps["reports"] and os.path.isdir("/dev/shm") and not a.dummy else ""
def rpt_save():
    if not RPT_FILE: return
    try:
        with open(RPT_FILE, "w") as f: json.dump(st["rpt"], f)
    except OSError: pass
def rpt_load():
    if not RPT_FILE: return
    try:
        with open(RPT_FILE) as f: j = json.load(f)
        if isinstance(j, dict): st["rpt"].update({k: j.get(k) for k in st["rpt"] if k in j})
    except (OSError, ValueError): pass
def rpt_track(line):
    """Remembers repeater shift, offset and tones set by a CAT line (panel, favorite or an app): the FT-897 has no way to report them."""
    t = line.strip().lstrip("+;|,").split()
    if len(t) < 2: return
    c, v = t[0], t[-1]; r = st["rpt"]; old = dict(r)
    try:
        if c in ("R", "\\set_rptr_shift") and v in ("+", "-", "0"): r["shift"] = v
        elif c in ("O", "\\set_rptr_offs"): r["offset"] = int(float(v))
        elif c in ("C", "\\set_ctcss_tone"): r["tone"] = int(float(v)) / 10
        elif c in ("U", "\\set_func") and len(t) >= 3 and t[-2] in ("TONE", "TSQL"): r["mode"] = t[-2].lower() if v == "1" else "none"
        elif c in ("D", "\\set_dcs_code"): r["dcs"] = int(v); r["mode"] = "dcs" if int(v) else "none"
        elif c == "\\set_dcs_sql": r["dcs"] = int(v); r["mode"] = "dsql" if int(v) else "none"
        else: return
    except ValueError: return
    if c in ("R", "\\set_rptr_shift") and v == "0" and r["mode"] in (None,) : pass
    r["hz"] = st["rig"].get("freq") or 0
    if r != old: rpt_save()
def rpt_read():
    """FT-891: the radio reports its repeater shift and tones itself."""
    r = radio.rpt()
    if r: st["rpt"].update(r)
def tx_freq(hz, mode):
    """Where the radio will transmit: with a repeater shift in FM that is not where it listens."""
    r = st["rpt"]
    # while it transmits (and for a moment after) the FT-897 reports the transmit frequency itself
    if st["keyed"] or (st["last_tx"] and abs(hz - st["last_tx"]) < 5 and (time.time() - st["unkey_at"] < 3 or st["rig"].get("freq_at", 0) < st["unkey_at"] + 1)): return hz
    return hz + (r["offset"] if r["shift"] == "+" else -r["offset"]) if mode in ("FM", "FMN") and r["shift"] in ("+", "-") and r["offset"] else hz
def soft_lsb(): return bool(st["lsb"] or st.get("svl"))             # the dial is PIVOT below the carrier and the audio turned over: LSB voice, or SSTV in LSB
def soft_off(): return PIVOT if soft_lsb() else st["cw"]              # software LSB / CW: how far the dial is below the carrier
def vhz(hz): return hz + soft_off() if hz else hz                     # the frequency to show and to check: the carrier
def raw_hz(hz): return hz - soft_off()                                # what the dial has to be
def tx_reason(v):
    """Locks for a carrier frequency as shown; with software LSB the signal is the 2.8 kHz below it."""
    return acc.reason(v) or (acc.reason(v - 2800) if soft_lsb() and v else "")
def lsb_set(on, why=""):
    with lock:
        if st["lsb"] == on: return
        st["lsb"] = on; st["lsb_at"] = time.time(); inv_rx.reset(); inv_tx.reset(); st["tx_hz"] = 0
    log(f"software LSB {'on' if on else 'off'}" + (f" ({why})" if why else ""))
    try:
        if LSB_FILE and on:
            with open(LSB_FILE, "w") as f: json.dump({"on": True}, f)
        elif LSB_FILE: os.remove(LSB_FILE)
    except OSError: pass
dig_side = [None]
def dig_upper():
    """The radio's DIG menu (038), from its memory, read only, once: 5 = USER-U, 4 = USER-L. None = could not be read."""
    if dig_side[0] is None and KNOWN: dig_side[0] = radio.dig_upper()
    return dig_side[0]
def radio_mode_busy():
    """APRS or a Winlink radio link owns the radio and its audio link: a panel mode must not start under it (it would leave
    Dire Wolf / the modem attached, retuned, its transmissions refused). -> "" or why not."""
    if ap_running(): return f"stop {ap_name()} first: it has the radio"
    if wl_radio(): return "stop Winlink first: it has the radio"
    if pk_running(): return "stop the packet terminal first: it has the radio"
    return ""

def lsb_on(hz=None):
    """Into software LSB on carrier hz (None = the frequency shown now). -> (code, message)"""
    if not RADIO.caps["lsb"]: return 1, "this radio has no LSB voice: use LSB"
    if a.rate != 48000: return 1, "LSB voice needs the 48 kHz audio rate"
    if st["keyed"]: return 1, "transmitting"
    why = radio_mode_busy()
    if why: return 1, why
    if st["fl"]: fl_set(False, "another mode chosen")
    c = st.get("client") if st["audio"] is not None else None
    if c and c.get("voice") is False: return 1, "LSB voice needs the voice client: an FT8 / data audio client is connected"
    d = dig_upper()
    if d == 4: return 1, "the radio's DIG is USER-L (menu 038), so DIG is LSB already. For LSB voice set it to USER-U"
    if d is None and KNOWN: return 1, "the radio's DIG menu could not be read: is the radio on?"
    if d is not None and d != 5: return 1, "set the radio's menu 038 DIG MODE to USER-U first"
    if rig.cmd("s")[1].get("Split") == "1": return 1, "switch split off first"
    if st["cw"]:
        if hz is None: hz = vhz(st["rig"].get("freq") or 0) or None
        cw_set(0, "LSB voice chosen")
    if st["kb"]: kb_set(False, "LSB voice chosen")
    if st["dv"]: dv_set(False, "LSB voice chosen")
    if st["sv"]: sv_set(False, "LSB voice chosen")
    if st["rx"]: rx_set(False, "LSB voice chosen")
    if hz is None:
        if st["lsb"]:
            if rig.cmd("m")[1].get("Mode") == "PKTUSB": return 0, ""
            lsb_set(False, "the mode was changed at the radio")
        r, v = rig.cmd("f")
        try: hz = int(float(v.get("Frequency", 0)))
        except ValueError: hz = 0
        if r or not hz: return r or 1, "the frequency is not known"
    if not 1_000_000 <= hz <= RADIO.max_hz: return 1, "frequency out of range"
    for cmd in ("M PKTUSB 0", f"F {hz - PIVOT}"):
        r = rig.cmd(cmd)[0]
        if r != 0: return r, f"the radio refused \"{cmd}\" (RPRT {r})"
    simplex("LSB voice")                                 # (a repeater favorite's shift and tone off for every data mode)
    with lock: st["rig"].update(freq=hz - PIVOT, mode="PKTUSB")
    lsb_set(True); return 0, ""
def lsb_leave(restore=True, why=""):
    """Out of software LSB; restore: put the dial on the carrier frequency."""
    if not st["lsb"]: return
    if restore:
        try: hz = int(float(rig.cmd("f")[1].get("Frequency", 0)))
        except ValueError: hz = 0
        if hz and rig.cmd(f"F {hz + PIVOT}")[0] == 0:
            with lock: st["rig"]["freq"] = hz + PIVOT
    lsb_set(False, why)
def lsb_resume():
    """After a restart of the bridge: the radio is still 3 kHz low in DIG."""
    if not LSB_FILE or not os.path.exists(LSB_FILE): return
    if rig.cmd("m")[1].get("Mode") == "PKTUSB": lsb_set(True, "as before the restart")
    else:
        try: os.remove(LSB_FILE)
        except OSError: pass

# ---------------------------------------------------------------- CW through DIG (mode "DCW" to the panel; ft897_cw.py)
CW_SHM = "/dev/shm/ft897-cw.json" if RADIO.caps["lsb"] and os.path.isdir("/dev/shm") and not a.dummy else ""
CW_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cw.json")
CWDEF = {"wpm": 20, "pitch": 700, "hang": 0.8, "level": -6.0, "farns": 0, "auto": True}
CWR = {"wpm": (5, 50), "pitch": (300, 2700), "hang": (0.2, 3.0), "level": (-30.0, 0.0), "farns": (0, 50)}
cwset = dict(CWDEF)
def cw_load():
    try:
        with open(CW_FILE) as f: cw_clean(json.load(f))
    except (OSError, ValueError, TypeError): pass
def cw_clean(j):
    """Copies valid settings from j into cwset. -> list of what changed"""
    ch = []
    if not isinstance(j, dict): return ch
    for k, (lo, hi) in CWR.items():
        v = j.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            v = type(CWDEF[k])(max(lo, min(hi, v)))
            if v != cwset[k]: cwset[k] = v; ch.append(k)
    if isinstance(j.get("auto"), bool) and j["auto"] != cwset["auto"]: cwset["auto"] = j["auto"]; ch.append("auto")
    return ch
def cw_save():
    try:
        with open(CW_FILE + ".tmp", "w") as f: json.dump(cwset, f)
        os.replace(CW_FILE + ".tmp", CW_FILE)
    except OSError as e: log(f"cw.json not saved: {e}")
cwtl = cwm.Timeline()
cwq = {"text": [], "next": 0.0, "played": [], "sent": "", "err": "", "err_at": 0.0, "stop": False, "who": "", "ip": "", "seen_down": 0.0}
cw_lock = threading.Lock()
cw_dec = cwm.Decoder(CWDEF["pitch"], 20)          # listens from 20 WPM and follows the station, whatever speed you send at
cw_rxq = queue.Queue(maxsize=50)
cw_buf = collections.deque(maxlen=4096)              # the last ~0.5 s at 8 kHz, to find a station clicked on the waterfall
def cw_set(pitch, why=""):
    """CW mode on (pitch Hz: the dial is that far below the carrier) or off (0). Only flags: cw_on / cw_leave tune."""
    with lock:
        if st["cw"] == pitch: return
        was = st["cw"]; st["cw"] = pitch; st["cw_at"] = time.time(); st["tx_hz"] = 0
    with cw_lock: cwq["text"].clear(); cwq["played"].clear()
    cwtl.clear(time.time()); cw_dec.set_f(pitch or cwset["pitch"])        # (the decoder keeps the speed it last heard)
    if bool(was) != bool(pitch): log(f"CW keyer mode {'on' if pitch else 'off'}" + (f" ({why})" if why else ""))
    try:
        if CW_SHM and pitch:
            with open(CW_SHM, "w") as f: json.dump({"pitch": pitch}, f)
        elif CW_SHM and os.path.exists(CW_SHM): os.remove(CW_SHM)
    except OSError: pass
def cw_on(hz=None):
    """Into CW keyer mode on carrier hz (None = the frequency shown now). -> (code, message)"""
    if not RADIO.caps["lsb"]: return 1, "this radio has no CW keyer mode yet"
    if a.rate != 48000: return 1, "the CW keyer needs the 48 kHz audio rate"
    if st["keyed"]: return 1, "transmitting"
    why = radio_mode_busy()
    if why: return 1, why
    if st["fl"]: fl_set(False, "another mode chosen")
    d = dig_upper()
    if d == 4: return 1, "the radio's DIG is USER-L (menu 038): set it to USER-U for the CW keyer"
    if d is None and KNOWN: return 1, "the radio's DIG menu could not be read: is the radio on?"
    if d is not None and d != 5: return 1, "set the radio's menu 038 DIG MODE to USER-U first"
    if rig.cmd("s")[1].get("Split") == "1": return 1, "switch split off first"
    if hz is None:
        if st["cw"] and rig.cmd("m")[1].get("Mode") == "PKTUSB": return 0, ""
        if st["lsb"] or st["cw"]: hz = vhz(st["rig"].get("freq") or 0)
        else:
            r, v = rig.cmd("f")
            try: hz = int(float(v.get("Frequency", 0)))
            except ValueError: hz = 0
            if r or not hz: return r or 1, "the frequency is not known"
    if not 1_000_000 <= hz <= RADIO.max_hz: return 1, "frequency out of range"
    if st["lsb"]: lsb_set(False, "CW keyer chosen")
    if st["kb"]: kb_set(False, "CW keyer chosen")
    if st["dv"]: dv_set(False, "CW keyer chosen")
    if st["sv"]: sv_set(False, "CW keyer chosen")
    if st["rx"]: rx_set(False, "CW keyer chosen")
    p = cwset["pitch"]
    for cmd in ("M PKTUSB 0", f"F {hz - p}"):
        r = rig.cmd(cmd)[0]
        if r != 0: return r, f"the radio refused \"{cmd}\" (RPRT {r})"
    simplex("CW keyer")
    with lock: st["rig"].update(freq=hz - p, mode="PKTUSB")
    cw_set(p); return 0, ""
def cw_leave(restore=True, why=""):
    """Out of CW keyer mode; restore: put the dial on the carrier frequency."""
    if not st["cw"]: return
    if restore:
        try: hz = int(float(rig.cmd("f")[1].get("Frequency", 0)))
        except ValueError: hz = 0
        if hz and rig.cmd(f"F {hz + st['cw']}")[0] == 0:
            with lock: st["rig"]["freq"] = hz + st["cw"]
    cw_set(0, why)
def cw_resume():
    if not CW_SHM or not os.path.exists(CW_SHM): return
    try:
        with open(CW_SHM) as f: p = int(json.load(f).get("pitch") or 0)
    except (OSError, ValueError, TypeError, AttributeError): p = 0
    if p and rig.cmd("m")[1].get("Mode") == "PKTUSB": cw_set(p, "as before the restart")
    else: cw_set(0)
def cw_err(why):
    with cw_lock: cwq["err"] = why; cwq["err_at"] = time.time(); cwq["text"].clear()
    cwtl.clear(time.time())
def cw_later(t, going):
    """The keyer's sound goes on at t: what was planned before that comes later instead of being cut off."""
    with cw_lock:
        was = cwtl.played; by = cwtl.not_before(t, going)
        if by: cwq["next"] += by; cwq["played"] = [(x + by if x > was else x, k) for x, k in cwq["played"]]
def cw_amp(): return 10 ** (min(cwset["level"], cfg["max_drive"]) / 20)
def cw_mine(): return (st["keyed_by"] or "").startswith("cw:")
def cw_loop():
    """Keys the radio for the CW keyer, feeds typed text into the timeline, lets go after the hang time, and lets go of a key that
    is held down while the panel has gone quiet (browser closed, Wi-Fi drop)."""
    while True:
        time.sleep(0.005); now = time.time()
        if not st["cw"]:
            if cw_mine(): rig.cmd("T 0"); set_keyed(False, None, "CW mode left")
            continue
        with cw_lock:                              # typed text: keep about a second scheduled ahead
            while cwq["text"] and not cwq["stop"]:
                start = max(cwq["next"], cwtl.end, now + 0.15, min(cwtl.played + 0.02, now + 0.5))
                if start > now + 1.0: break
                tok = cwq["text"].pop(0)
                ev, nxt = cwm.char_events(tok, start, cwset["wpm"], cwset["farns"])
                cwtl.add(ev); cwq["next"] = nxt; cwq["played"].append((start, tok))
            while cwq["played"] and cwq["played"][0][0] <= now - cwm.DELAY * 0:
                cwq["sent"] = (cwq["sent"] + cwq["played"].pop(0)[1])[-80:]
            stop = cwq["stop"]; cwq["stop"] = False
        busy = cwtl.busy(now)
        if stop:
            cwtl.clear(now)
            if cw_mine(): rig.cmd("T 0"); set_keyed(False, None, "CW stopped")
            continue
        if busy and not cw_mine():
            if st["keyed"]: cw_err(f"already keyed by {st['keyed_by']}"); continue
            why = tx_block()
            if why: log(f"CW refused: {why}"); cw_err(why); continue
            with lock:
                if st["keyed"]: cw_err(f"already keyed by {st['keyed_by']}"); continue
                set_keyed(True, "cw:" + (cwq["ip"] or "?"))
            c, _ = rig.cmd("T 1")
            if c != 0: set_keyed(False, None); cw_err(f"radio refused PTT (RPRT {c})"); continue
            log(f"radio KEYED by the CW keyer ({cwq['who']})")
        if cw_mine():
            with cwtl.l: down = bool(cwtl.ev) and cwtl.ev[-1][1]; ds = cwtl.down_since; seen = cwtl.seen
            if down and now - seen > 1.0: cwtl.force_up(now); cw_err("the key was let go: the panel stopped answering")
            elif down and ds and now - ds > 15: cwtl.force_up(now); cw_err("the key was held down for 15 s")
            if not cwtl.busy(now) and now > cwtl.end + cwset["hang"] and not cwq["text"]:
                rig.cmd("T 0"); set_keyed(False, None)
        cwtl.prune(min(now - 0.5, cwtl.played) if cw_mine() else now - 0.5)        # (never what is still to be sent)
def cw_rx_loop():
    """Decoder: 48 kHz frames from rx_loop -> 8 kHz -> ft897_cw.Decoder."""
    last = 0.0
    while True:
        d = cw_rxq.get()
        s = array.array("h", d); x = [sum(s[i:i + 6]) / 6 for i in range(0, len(s) - 5, 6)]
        cw_buf.extend(x); cw_dec.feed(x)
        if cwset["auto"] and time.time() - last > 0.5: last = time.time(); cw_dec.track(st["cw"] or cwset["pitch"])
def cw_peak(buf, f, span):
    """The strongest single tone within f +/- span Hz in buf (8 kHz): a CW station, to 2 Hz."""
    n = len(buf); w = [0.5 - 0.5 * math.cos(2 * math.pi * i / (n - 1)) for i in range(n)]; x = [buf[i] * w[i] for i in range(n)]
    def pw(fr):
        c = 2 * math.cos(2 * math.pi * fr / 8000); s1 = s2 = 0.0
        for v in x: s0 = v + c * s1 - s2; s2 = s1; s1 = s0
        return s1 * s1 + s2 * s2 - c * s1 * s2
    P = {k: pw(k) for k in range(int(f - span), int(f + span) + 1, 4)}      # coarse, then fine
    best = max(P, key=P.get); mid = sorted(P.values())[len(P) // 2]
    if P[best] <= 10 * mid or P[best] <= 0: return f   # nothing clearly there (silence, noise, a gap between characters): stay on the click
    return float(max(range(best - 4, best + 5), key=pw))
def cw_rx_feed(d):
    if st["cw"] and not st["keyed"]:
        try: cw_rxq.put_nowait(d)
        except queue.Full: pass
def cw_op(ip, j, admin=False):
    op = j.get("op")
    if op == "set":
        if cfg["locks"].get("txaudio") and not admin and "level" in j: return 1, "the transmit audio settings are locked by the administrator"
        old = cwset["pitch"]; ch = cw_clean(j)
        if "pitch" in ch and st["cw"]:
            if st["keyed"]: cwset["pitch"] = old; return 1, "not while transmitting"
            hz = vhz(st["rig"].get("freq") or 0); p = cwset["pitch"]
            if hz and rig.cmd(f"F {hz - p}")[0] == 0:
                with lock: st["rig"]["freq"] = hz - p
            cw_set(p)
        if "pitch" in ch or "auto" in ch: cw_dec.set_f(st["cw"] or cwset["pitch"])
        if ch: cw_save()
        return 0, ""
    if op == "clear": cw_dec.text = ""; return 0, ""
    if op == "stop":
        with cw_lock: cwq["text"].clear(); cwq["played"].clear(); cwq["stop"] = True
        return 0, ""
    if not st["cw"]: return 1, "choose the CW keyer mode first"
    if op == "zero":                                   # a click on the waterfall: the pitch moves to that station, the dial stays (as in FT8)
        if st["keyed"]: return 1, "not while transmitting"
        try: f = float(j.get("f"))
        except (TypeError, ValueError): return 1, "bad frequency"
        lo, hi = CWR["pitch"]
        if not lo <= f <= hi: return 1, f"click between {lo} and {hi} Hz"
        if len(cw_buf) >= 2048: f = cw_peak(list(cw_buf), f, 40)
        p = int(round(max(lo, min(hi, f)))); d = p - st["cw"]
        cwset["pitch"] = p; cw_save(); cw_set(p); cw_dec.set_f(p); cw_buf.clear()
        return 0, {"pitch": p, "moved": d, "hz": vhz(st["rig"].get("freq") or 0)}
    if op == "key":
        ev = j.get("ev") or []
        if not isinstance(ev, list) or len(ev) > 200: return 1, "bad events"
        with cw_lock: cwq["who"] = host_name(ip); cwq["ip"] = ip
        if ev and st["keyed"] and not cw_mine(): return 1, f"already keyed by {st['keyed_by']}"
        cwtl.add_panel(ev, time.time()); return 0, ""
    if op == "text":
        t = cwm.clean_text(j.get("text"), 1000)
        if not t.strip(): return 1, "nothing to send"
        with cw_lock:
            if len(cwq["text"]) + len(t) > 2000: return 1, "too much text queued"
            cwq["who"] = host_name(ip); cwq["ip"] = ip; cwq["text"].extend(cwm.tokens(t))
        return 0, ""
    return 1, "unknown CW command"
def cw_state():
    now = time.time()
    with cw_lock:
        q = "".join(t for _, t in cwq["played"]) + "".join(cwq["text"])
        return {**cwset, "on": bool(st["cw"]), "rx": cw_dec.text[-400:], "rx_f": round(cw_dec.f), "rx_wpm": cw_dec.wpm(),
                "rx_snr": round(10 * __import__("math").log10(max(cw_dec.snr, 1e-9)), 1), "rx_on": cw_dec.on, "queue": q[:300], "sent": cwq["sent"],
                "err": cwq["err"] if now - cwq["err_at"] < 8 else "", "keyed": cw_mine(), "delay": cwm.DELAY}

# ---------------------------------------------------------------- PSK31 / RTTY through DIG (mode "DKB" to the panel; ft897_kb.py)
# The radio stays in DIG on its dial; the signal is f Hz up the audio (dial + f on the air). Typed text goes into the modulator,
# which tx_loop plays while the keyboard mode holds the key; rx_loop's audio goes to the decoder when not transmitting.
KB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kb.json")
KBDEF = {"mode": "psk31", "f": 1000, "level": -6.0, "afc": True, "rev": False, "sq_psk": 40, "sq_rtty": 30, "browse": True}
KBR = {"f": (200, 2800), "level": (-30.0, 0.0), "sq_psk": (0, 100), "sq_rtty": (0, 100)}
kbset = dict(KBDEF)
kb_lock = threading.Lock()
kbq = {"tx": None, "want": False, "end": False, "stop": False, "keyed": False, "who": "", "ip": "", "err": "", "err_at": 0.0, "idle_at": 0.0, "done_at": 0.0}
kb_rx = {"psk31": kbm.PskRx(KBDEF["f"]), "rtty": kbm.RttyRx(KBDEF["f"])}
kb_buf = collections.deque(maxlen=4096)               # the last ~0.5 s at 8 kHz, for click-to-tune
kb_all = kbm.Browser(KBDEF["mode"])                   # "All signals": every signal in the passband decoded at once (receive only)
kb_dial = [0]                                         # the dial the browser's signals were found on
kb_rxq = queue.Queue(maxsize=50)
def kb_load():
    try:
        with open(KB_FILE) as f: kb_clean(json.load(f))
    except (OSError, ValueError, TypeError): pass
    kb_apply()
def kb_clean(j):
    ch = []
    if not isinstance(j, dict): return ch
    for k, (lo, hi) in KBR.items():
        v = j.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            v = type(KBDEF[k])(max(lo, min(hi, v)))
            if v != kbset[k]: kbset[k] = v; ch.append(k)
    for k in ("afc", "rev", "browse"):
        if isinstance(j.get(k), bool) and j[k] != kbset[k]: kbset[k] = j[k]; ch.append(k)
    if j.get("mode") in ("psk31", "rtty") and j["mode"] != kbset["mode"]: kbset["mode"] = j["mode"]; ch.append("mode")
    return ch
def kb_apply():
    """The decoders follow the settings."""
    p, r = kb_rx["psk31"], kb_rx["rtty"]
    if abs(p.f - kbset["f"]) > 0.5: p.set_f(kbset["f"])
    if abs(r.f - kbset["f"]) > 0.5 or r.rev != kbset["rev"]: r.set_f(kbset["f"], kbset["rev"])
    p.afc = kbset["afc"]; p.squelch = kbset["sq_psk"]; r.squelch = kbset["sq_rtty"]
    q = kbset["sq_psk"] if kbset["mode"] == "psk31" else kbset["sq_rtty"]
    if kb_all.mode != kbset["mode"]: kb_all.reset(kbset["mode"], q)
    elif kb_all.squelch != q: kb_all.set_squelch(q)
def kb_save():
    try:
        with open(KB_FILE + ".tmp", "w") as f: json.dump(kbset, f)
        os.replace(KB_FILE + ".tmp", KB_FILE)
    except OSError as e: log(f"kb.json not saved: {e}")
def kb_set(on, why=""):
    with lock:
        if st["kb"] == on: return
        st["kb"] = on; st["kb_at"] = time.time()
    kb_all.reset()
    with kb_lock:
        if kbq["tx"]: kbq["tx"].abort()
        kbq.update(tx=None, want=False, end=False)
    log(f"PSK31 / RTTY mode {'on' if on else 'off'}" + (f" ({why})" if why else ""))
def kb_on():
    """Into the keyboard mode on the dial frequency shown now. -> (code, message)"""
    if not RADIO.caps["lsb"]: return 1, "this radio has no PSK31 / RTTY mode yet"
    if a.rate != 48000: return 1, "PSK31 / RTTY need the 48 kHz audio rate"
    if st["keyed"]: return 1, "transmitting"
    why = radio_mode_busy()
    if why: return 1, why
    if st["fl"]: fl_set(False, "another mode chosen")
    if st["kb"] and rig.cmd("m")[1].get("Mode") == "PKTUSB": return 0, ""
    d = dig_upper()
    if d == 4: return 1, "the radio's DIG is USER-L (menu 038): set it to USER-U for PSK31 / RTTY"
    if d is None and KNOWN: return 1, "the radio's DIG menu could not be read: is the radio on?"
    if d is not None and d != 5: return 1, "set the radio's menu 038 DIG MODE to USER-U first"
    if rig.cmd("s")[1].get("Split") == "1": return 1, "switch split off first"
    if st["lsb"]: lsb_leave(True, "PSK31 / RTTY chosen")
    if st["cw"]: cw_leave(True, "PSK31 / RTTY chosen")
    if st["dv"]: dv_set(False, "PSK31 / RTTY chosen")
    if st["sv"]: sv_set(False, "PSK31 / RTTY chosen")
    if st["rx"]: rx_set(False, "PSK31 / RTTY chosen")
    r = rig.cmd("M PKTUSB 0")[0]
    if r != 0: return r, f"the radio refused \"M PKTUSB 0\" (RPRT {r})"
    simplex("PSK31 / RTTY")
    with lock: st["rig"]["mode"] = "PKTUSB"
    kb_set(True); return 0, ""
def kb_err(why):
    with kb_lock:
        kbq["err"] = why; kbq["err_at"] = time.time()
        if kbq["tx"]: kbq["tx"].abort()
        kbq.update(tx=None, want=False, end=False)
def kb_amp(): return 10 ** (min(kbset["level"], cfg["max_drive"]) / 20)
def kb_mine(): return (st["keyed_by"] or "").startswith("kb:")
def kb_loop():
    """Keys the radio when there is something to send (or Transmit was pressed), ends after the queue when asked, and lets
    go after 60 s of nothing typed (a panel that went away)."""
    while True:
        time.sleep(0.02); now = time.time()
        if not st["kb"]:
            if kb_mine(): rig.cmd("T 0"); set_keyed(False, None, "PSK31 / RTTY mode left")
            continue
        with kb_lock:
            tx = kbq["tx"]; want = kbq["want"]; stop = kbq["stop"]; kbq["stop"] = False
            if tx and tx.queued(): kbq["idle_at"] = now
        if stop:
            kb_err("")
            if kb_mine(): rig.cmd("T 0"); set_keyed(False, None, "PSK31 / RTTY stopped")
            with kb_lock: kbq["keyed"] = False
            continue
        if kbq["keyed"] and not kb_mine():          # let go by something else (a safety, another computer taking control)
            with kb_lock: kbq["keyed"] = False
            kb_err("the radio was let go (a safety lock, or another computer took control): see the log"); continue
        if want and not kb_mine() and tx is not None:
            if st["keyed"]: kb_err(f"already keyed by {st['keyed_by']}"); continue
            why = tx_block()
            if why: log(f"PSK31 / RTTY refused: {why}"); kb_err(why); continue
            with lock:
                if st["keyed"]: kb_err(f"already keyed by {st['keyed_by']}"); continue
                set_keyed(True, "kb:" + (kbq["ip"] or "?"))
            c, _ = rig.cmd("T 1")
            if c != 0: set_keyed(False, None); kb_err(f"radio refused PTT (RPRT {c})"); continue
            with kb_lock:
                T = kbm.RttyTx if kbset["mode"] == "rtty" else kbm.PskTx
                if not isinstance(kbq["tx"], T):                          # (the mode was changed since the text was queued)
                    old = kbq["tx"]; kbq["tx"] = T(a.rate)
                    if old: kbq["tx"].feed(old.queued())
                tx = kbq["tx"]; kbq["keyed"] = True; kbq["idle_at"] = now; kbq["done_at"] = 0.0
                tx.start(f=kbset["f"], **({"reverse": kbset["rev"]} if T is kbm.RttyTx else {}))
            log(f"radio KEYED for {kbset['mode'].upper()} ({kbq['who']})")
            continue
        if kb_mine():
            with kb_lock:
                tx = kbq["tx"]
                if tx and (kbq["end"] or now - kbq["idle_at"] > 60): tx.finish(); kbq["end"] = False
                done = tx is None or tx.done
                if done and not kbq["done_at"]: kbq["done_at"] = now
                late = done and now - kbq["done_at"] > 0.25          # the last audio still in the sound card's buffer
            if late:
                with kb_lock: kbq.update(tx=None, want=False, keyed=False)
                rig.cmd("T 0"); set_keyed(False, None)
def kb_rx_loop():
    """Decoder: 48 kHz frames from rx_loop -> 8 kHz -> the decoder of the mode chosen."""
    while True:
        d = kb_rxq.get()
        s = array.array("h", d); x = [sum(s[i:i + 6]) / 6 for i in range(0, len(s) - 5, 6)]
        kb_buf.extend(x); kb_rx[kbset["mode"]].feed(x)
        if kbset["browse"]:
            dial = st["rig"].get("freq") or 0
            if dial != kb_dial[0]: kb_dial[0] = dial; kb_all.reset()      # a new dial: the signals found are somewhere else now
            kb_all.feed(x)
        if kbset["mode"] == "psk31" and kbset["afc"]:
            f = round(kb_rx["psk31"].f)
            if abs(f - kbset["f"]) >= 1: kbset["f"] = f                    # (the display follows the AFC; saved with the next change)
def kb_rx_feed(d):
    if st["kb"] and not st["keyed"]:
        try: kb_rxq.put_nowait(d)
        except queue.Full: pass
def kb_op(ip, j, admin=False):
    op = j.get("op")
    if op == "set":
        if cfg["locks"].get("txaudio") and not admin and "level" in j: return 1, "the transmit audio settings are locked by the administrator"
        if st["keyed"] and kb_mine() and any(k in j for k in ("mode", "f", "rev")): return 1, "not while transmitting"
        ch = kb_clean(j); kb_apply()
        if "mode" in ch:
            with kb_lock:
                if kbq["tx"] and not kb_mine(): kbq.update(tx=None, want=False, end=False)
        if ch: kb_save()
        return 0, ""
    if op == "tune":                                   # a click on the waterfall: f, then the signal nearest it
        if st["keyed"] and kb_mine(): return 1, "not while transmitting"
        try: f = float(j.get("f"))
        except (TypeError, ValueError): return 1, "bad frequency"
        if not 200 <= f <= 2800: return 1, "out of the passband (200-2800 Hz)"
        if j.get("search", True) and len(kb_buf) >= 2048:
            f = kbm.search(list(kb_buf), f, 20 if kbset["mode"] == "psk31" else 30, 1.0, 85.0 if kbset["mode"] == "rtty" else 0.0)
        kbset["f"] = int(round(f)); kb_apply(); kb_save(); return 0, {"f": kbset["f"]}
    if op == "pick":                                   # a signal in "All signals": the main receiver (and what you send) goes onto it
        if st["keyed"] and kb_mine(): return 1, "not while transmitting"
        c = kb_all.find(j.get("id"))
        if not c: return 1, "that signal has gone"
        f = int(round(c["rx"].f)); t = c["rx"].text.strip()
        if not 200 <= f <= 2800: return 1, "out of the passband (200-2800 Hz)"
        kbset["f"] = f; kb_apply(); kb_save(); r = kb_rx[kbset["mode"]]
        if t: r.text = (r.text + ("\n" if r.text and not r.text.endswith("\n") else "") + f"--- {f} Hz ---\n" + t[-600:] + "\n")[-4000:]
        return 0, {"f": f}
    if op == "clear":
        for r in kb_rx.values(): r.text = ""
        kb_all.clear()
        return 0, ""
    if op == "stop":
        with kb_lock: kbq["stop"] = True
        return 0, ""
    if not st["kb"]: return 1, "choose the PSK/RTTY mode first"
    if op in ("text", "tx"):                           # text: queue it (and transmit); tx: transmit idle, for typing live
        t = kbm.clean_text(j.get("text"), 1000) if op == "text" else ""
        if op == "text" and not t: return 1, "nothing to send"
        if st["keyed"] and not kb_mine(): return 1, f"already keyed by {st['keyed_by']}"
        with kb_lock:
            if kbq["tx"] is None: kbq["tx"] = kbm.PskTx(a.rate) if kbset["mode"] == "psk31" else kbm.RttyTx(a.rate)
            if len(kbq["tx"].queued()) + len(t) > 2000: return 1, "too much text queued"
            kbq["tx"].feed(t); kbq["want"] = True; kbq["who"] = host_name(ip); kbq["ip"] = ip; kbq["idle_at"] = time.time()
            if j.get("end"): kbq["end"] = True
            kbq["err"] = ""
        return 0, ""
    if op == "rx":                                     # back to receive after what is queued
        with kb_lock:
            if kbq["tx"]: kbq["end"] = True
            else: kbq["want"] = False
        return 0, ""
    return 1, "unknown PSK31 / RTTY command"
def kb_state():
    now = time.time(); r = kb_rx[kbset["mode"]]
    with kb_lock:
        tx = kbq["tx"]
        return {**kbset, "on": bool(st["kb"]), "rx": r.text[-1500:], "q": r.quality(), "keyed": kb_mine(),
                "queue": tx.queued()[:500] if tx else "", "sent": tx.sent[-120:] if tx else "", "ending": bool(tx and tx.state in ("end", "post", "fade")),
                "sigs": kb_all.state() if kbset["browse"] and st["kb"] else [],
                "err": kbq["err"] if now - kbq["err_at"] < 8 else ""}

# ---------------------------------------------------------------- FreeDV digital voice through DIG (mode "DDV" to the panel; ft897_freedv.py)
# The radio stays in DIG (USB) on its dial. rx_loop's audio goes through the FreeDV receiver, and the decoded speech to the voice
# client (the waterfall and recordings still get the radio's own audio); while keyed, the client's voice goes through the FreeDV
# transmitter in tx_loop. PTT, the transmit locks and the safeties are the voice ones: nothing else changes.
DV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dv.json")
DVDEF = {"mode": "RADEV1", "level": -6.0, "analog": False, "report": False, "grid": "", "msg": ""}   # report: on FreeDV Reporter (qso.freedv.org)
dvset = dict(DVDEF)
dv_lock = threading.Lock()
dvq = {"rx": None, "tx": None, "err": "", "heard": collections.deque(maxlen=20), "last": None}
def dv_load():
    try:
        with open(DV_FILE) as f: dv_clean(json.load(f))
    except (OSError, ValueError, TypeError): pass
def dv_clean(j):
    ch = []
    if not isinstance(j, dict): return ch
    if j.get("mode") in fdv.MODES and j["mode"] != dvset["mode"]: dvset["mode"] = j["mode"]; ch.append("mode")
    v = j.get("level")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        v = float(max(-30.0, min(0.0, v)))
        if v != dvset["level"]: dvset["level"] = v; ch.append("level")
    if isinstance(j.get("analog"), bool) and j["analog"] != dvset["analog"]: dvset["analog"] = j["analog"]; ch.append("analog")
    if isinstance(j.get("report"), bool) and j["report"] != dvset["report"]: dvset["report"] = j["report"]; ch.append("report")
    g = j.get("grid")
    if isinstance(g, str) and (g.strip() == "" or bcm.grid_ok(g.strip())):
        g = g.strip(); g = g[:2].upper() + g[2:4] + g[4:6].lower()
        if g != dvset["grid"]: dvset["grid"] = g; ch.append("grid")
    m = j.get("msg")
    if isinstance(m, str):
        m = " ".join(m.split())[:80]
        if m != dvset["msg"]: dvset["msg"] = m; ch.append("msg")
    return ch
def dv_save():
    try:
        with open(DV_FILE + ".tmp", "w") as f: json.dump(dvset, f)
        os.replace(DV_FILE + ".tmp", DV_FILE)
    except OSError as e: log(f"dv.json not saved: {e}")
# ---- FreeDV Reporter (qso.freedv.org): the list of FreeDV stations while FreeDV mode is on; with "report" on, we are on it too
REP = repm.Reporter(base=os.environ.get("FT897_REPORTER_URL") or None, log=lambda m: log(m))
def rep_grid():
    """The grid square we report: the one set in FreeDV, else this station's position (APRS, else Winlink's locator)."""
    if dvset["grid"]: return dvset["grid"]
    try:
        ll = my_ll()
        return aprs.latlon_to_grid(*ll) if ll and ll[0] is not None else ""
    except (TypeError, ValueError, IndexError): return ""
def rep_loop():
    """Keeps the reporter up to date: on while FreeDV mode is on; our frequency, mode and transmitting; while in sync, a
    receive report every 15 s (with the call sign once it has come in this time), as the FreeDV app sends them."""
    lk_since = None; last_rx = 0.0
    while True:
        time.sleep(0.5)
        try:
            on = bool(st["dv"])
            REP.want(on=on, report=bool(dvset["report"]), call=my_call(), grid=rep_grid(), version=f"yaesu-netradio {RELEASE}",
                     freq=int(st["rig"].get("freq") or 0), mode=dvset["mode"], tx=bool(on and st["keyed"]), msg=dvset["msg"])
            with dv_lock: r = dvq["rx"]; lk = bool(on and r and r.locked); snr = r.snr if lk else None; h = r.heard if r else None
            if not lk: lk_since = None; continue
            if lk_since is None: lk_since = time.time(); last_rx = 0.0
            if time.time() - last_rx >= 15:
                last_rx = time.time(); REP.rx(h[0] if h and h[1] >= lk_since else "", dvset["mode"], snr)
        except Exception as e: log(f"FreeDV Reporter: {e}")
def dv_amp(): return 10 ** (min(dvset["level"], cfg["max_drive"]) / 20)
def dv_close():
    with dv_lock:
        for k in ("rx", "tx"):
            if dvq[k]: dvq[k].close(); dvq[k] = None
def dv_open(rx_only=False):
    """A fresh receiver and transmitter (rx_only: receiver) for the settings now. -> "" or why not"""
    try: r, t = fdv.make_rx(dvset["mode"], dvset["analog"]), None if rx_only else fdv.make_tx(dvset["mode"], my_call())
    except (RuntimeError, OSError, KeyError) as e:
        with dv_lock: dvq["err"] = str(e)
        return str(e)
    with dv_lock:
        old = [dvq["rx"]] + ([] if rx_only else [dvq["tx"]])
        dvq.update(rx=r, err="", **({} if rx_only else {"tx": t}))
        for o in old:
            if o: o.close()
    return ""
def dv_set(on, why=""):
    with lock:
        if st["dv"] == on: return
        st["dv"] = on; st["dv_at"] = time.time()
    if not on: dv_close()
    log(f"FreeDV mode {'on' if on else 'off'}" + (f" ({why})" if why else ""))
def dv_on():
    """Into FreeDV on the dial frequency shown now. -> (code, message)"""
    if not RADIO.caps["lsb"]: return 1, "this radio has no FreeDV mode yet"
    if a.rate != 48000: return 1, "FreeDV needs the 48 kHz audio rate"
    if fdv.why(dvset["mode"]): return 1, fdv.why(dvset["mode"])
    if st["keyed"]: return 1, "transmitting"
    why = radio_mode_busy()
    if why: return 1, why
    c = st.get("client") if st["audio"] is not None else None
    if c and c.get("voice") is False: return 1, "FreeDV needs the voice client: an FT8 / data audio client is connected"
    if st["fl"]: fl_set(False, "another mode chosen")
    if st["dv"] and rig.cmd("m")[1].get("Mode") == "PKTUSB": return 0, ""
    d = dig_upper()
    if d == 4: return 1, "the radio's DIG is USER-L (menu 038): set it to USER-U for FreeDV"
    if d is None and KNOWN: return 1, "the radio's DIG menu could not be read: is the radio on?"
    if d is not None and d != 5: return 1, "set the radio's menu 038 DIG MODE to USER-U first"
    if rig.cmd("s")[1].get("Split") == "1": return 1, "switch split off first"
    if st["lsb"]: lsb_leave(True, "FreeDV chosen")
    if st["cw"]: cw_leave(True, "FreeDV chosen")
    if st["kb"]: kb_set(False, "FreeDV chosen")
    if st["sv"]: sv_set(False, "FreeDV chosen")
    if st["rx"]: rx_set(False, "FreeDV chosen")
    r = rig.cmd("M PKTUSB 0")[0]
    if r != 0: return r, f"the radio refused \"M PKTUSB 0\" (RPRT {r})"
    simplex("FreeDV")
    with lock: st["rig"]["mode"] = "PKTUSB"
    e = dv_open()
    if e: return 1, e
    dv_set(True); return 0, ""
def dv_rx(d):
    """The radio's audio -> decoded speech (silence while not in sync, unless "hear the signal" is on)."""
    with dv_lock:
        r = dvq["rx"]
        if r is None: return bytes(len(d))
        out = r.process(d); h = r.heard
        if h is not None and h is not dvq["last"]:
            dvq["last"] = h; call, at, snr = h; hl = dvq["heard"]
            if hl and hl[-1]["call"] == call and at - hl[-1]["at"] < 120: hl[-1].update(at=at, snr=snr)
            else: hl.append({"call": call, "at": at, "snr": snr}); log(f"FreeDV: heard {call}" + (f", SNR {snr:.0f} dB" if snr is not None else ""))
            REP.rx(call, dvset["mode"], snr)                 # (FreeDV Reporter: who we heard)
        return out
def dv_tx(d, new):
    """The client's voice -> the FreeDV signal. new: the first frame of an over."""
    with dv_lock:
        t = dvq["tx"]
        if t is None: return bytes(len(d))
        if new: t.reset(); t.set_call(my_call())
        return t.process(d, dv_amp())
def dv_end(limit=1.0):
    """On PTT off in RADE: send the end-of-over frame (V1: our call sign) before the radio un-keys. Waits until it has
    gone into the sound card (tx_loop sends it), then for the card's buffer."""
    with dv_lock: t = dvq["tx"]
    if not (st["dv"] and st["keyed"] and t is not None and hasattr(t, "end")): return
    with dv_lock: t.end()
    t0 = time.time()
    while time.time() - t0 < limit and t.pending() > 0: time.sleep(0.01)
    time.sleep(0.15)
def dv_state():
    with dv_lock:
        r = dvq["rx"]
        return {**dvset, "on": bool(st["dv"]), "sync": bool(r and r.locked), "snr": r.snr if r and r.locked else None, "heard": list(dvq["heard"])[::-1],
                "call": my_call(), "err": dvq["err"], "max_drive": cfg["max_drive"],
                "foff": getattr(r, "foff", None) if r and r.locked else None, "rade": fdv.why("RADEV1"),
                "grid_used": rep_grid(), "rep": REP.state()}
def dv_op(ip, j):
    op = j.get("op")
    if op == "set":
        if st["keyed"] and j.get("mode") in fdv.MODES and j["mode"] != dvset["mode"]: return 1, "not while transmitting"
        ch = dv_clean(j)
        if ch:
            dv_save(); log(f"FreeDV settings by {label_of(ip)}: " + ", ".join(f"{k} {dvset[k]}" for k in ch))
            if st["dv"] and ("mode" in ch or "analog" in ch):
                e = dv_open(rx_only="mode" not in ch)      # (the analog setting is the receiver's: a transmission goes on)
                if e: dv_set(False, e); return 1, e
        return 0, {"dv": dv_state()}
    if op == "clear":
        with dv_lock: dvq["heard"].clear()
        return 0, {"dv": dv_state()}
    return 1, "unknown FreeDV request"

# ---------------------------------------------------------------- SSTV through DIG (mode "DSV" to the panel; ft897_sstv.py)
# The radio stays in DIG on its dial. Pictures heard are decoded and kept (SV_DIR, newest SV_KEEP); a picture from the page
# (its webcam or a file, with the call sign on it, already at the mode's size) is sent at the chosen level.
SV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sstv.json")
SV_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sstv")
SV_CARDS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sstv-cards")       # your saved pictures to send (PNG), by name
CARD_NAME = r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,39}"
sv_cards = {"list": None}
def card_list(fresh=False):
    if fresh or sv_cards["list"] is None:
        try: sv_cards["list"] = sorted((n[:-4] for n in os.listdir(SV_CARDS) if n.endswith(".png") and re.fullmatch(CARD_NAME, n[:-4])), key=str.lower)
        except OSError: sv_cards["list"] = []
    return sv_cards["list"]
SVDEF = {"mode": "scottie1", "level": -6.0, "keep": 50, "side": "auto", "card": ""}     # card: the saved picture shown when SSTV opens     # side: auto (LSB below 10 MHz, the custom on 160 / 80 / 40 m), USB, LSB
svset = dict(SVDEF)
sv_lock = threading.Lock()
SV_MODES = {k: [v[1], v[2], v[3], round(svm.Sstv(k).seconds())] for k, v in svm.MODES.items()}     # worked out once: size, name, seconds
sv_gal = {"at": 0.0, "list": []}
svq = {"tx": None, "want": False, "stop": False, "keyed": False, "who": "", "ip": "", "err": "", "err_at": 0.0, "done_at": 0.0, "sent": ""}
sv_rxq = queue.Queue(maxsize=500)                     # 10 s: a picture must not lose a frame while the decoder catches up
def sv_load():
    try:
        with open(SV_FILE) as f: sv_clean(json.load(f))
    except (OSError, ValueError, TypeError): pass
def sv_clean(j):
    ch = []
    if not isinstance(j, dict): return ch
    if j.get("mode") in svm.MODES and j["mode"] != svset["mode"]: svset["mode"] = j["mode"]; ch.append("mode")
    v = j.get("level")
    if isinstance(v, (int, float)) and not isinstance(v, bool): v = float(max(-30, min(0, v))); ch += ["level"] if v != svset["level"] else []; svset["level"] = v
    v = j.get("keep")
    if v in (10, 25, 50, 100, 200): ch += ["keep"] if v != svset["keep"] else []; svset["keep"] = v
    v = j.get("side")
    if v in ("auto", "USB", "LSB"): ch += ["side"] if v != svset["side"] else []; svset["side"] = v
    v = j.get("card")
    if isinstance(v, str) and (v == "" or re.fullmatch(CARD_NAME, v)): ch += ["card"] if v != svset["card"] else []; svset["card"] = v
    return ch
def sv_save():
    try:
        with open(SV_FILE + ".tmp", "w") as f: json.dump(svset, f)
        os.replace(SV_FILE + ".tmp", SV_FILE)
    except OSError as e: log(f"sstv.json not saved: {e}")
def sv_store(rows, mode, sent=False):
    """Saves a picture as PNG in the gallery; the oldest go beyond the setting."""
    try:
        os.makedirs(SV_DIR, exist_ok=True)
        name = time.strftime("%Y%m%d-%H%M%S", time.gmtime()) + f"-{mode}" + ("-sent" if sent else "") + ".png"
        with open(os.path.join(SV_DIR, name + ".tmp"), "wb") as f: f.write(svm.png(rows))
        os.replace(os.path.join(SV_DIR, name + ".tmp"), os.path.join(SV_DIR, name))
        for old in sv_list(True)[svset["keep"]:]: os.remove(os.path.join(SV_DIR, old["name"]))
        sv_list(True); return name
    except OSError as e: log(f"SSTV picture not saved: {e}"); return ""
def sv_list(fresh=False):
    """The gallery, newest first (read again at most every 2 s, or at once after a change)."""
    if not fresh and time.time() - sv_gal["at"] < 2: return sv_gal["list"]
    sv_gal["list"] = sv_list_read(); sv_gal["at"] = time.time(); return sv_gal["list"]
def sv_list_read():
    try: L = sorted((n for n in os.listdir(SV_DIR) if re.fullmatch(r"\d{8}-\d{6}-[a-z0-9]+(-sent)?\.png", n)), reverse=True)
    except OSError: return []
    return [{"name": n, "mode": svm.MODES.get(n.split("-")[2].split(".")[0], (0, 0, 0, "?"))[3], "sent": "-sent" in n,
             "t": int(datetime.datetime.strptime(n[:15], "%Y%m%d-%H%M%S").replace(tzinfo=datetime.timezone.utc).timestamp())} for n in L]
def sv_heard(rx):
    lines = len(rx.rows)
    if lines >= 16:
        n = sv_store(rx.rows, rx.mode); log(f"SSTV: {svm.MODES[rx.mode][3]} picture received ({lines} of {rx.hgt} lines{', header missed' if rx.joined else ''})" + (f": {n}" if n else ""))
sv_rx = svm.SstvRx(on_done=sv_heard)
SVL_FILE = "/dev/shm/ft897-svl.json" if RADIO.caps["lsb"] and os.path.isdir("/dev/shm") and not a.dummy else ""   # SSTV in LSB: the dial is 3 kHz low
def svl_mark(on):
    with lock: st["svl"] = on; inv_rx.reset(); inv_tx.reset()
    try:
        if SVL_FILE and on:
            with open(SVL_FILE, "w") as f: json.dump({"on": True}, f)
        elif SVL_FILE and os.path.exists(SVL_FILE): os.remove(SVL_FILE)
    except OSError: pass
def sv_lsb_wanted(carrier): return svset["side"] == "LSB" or svset["side"] == "auto" and 0 < carrier < 10_000_000
sv_side_lock = threading.Lock()
def sv_side():
    """SSTV: the radio on the sideband wanted for the frequency shown (LSB: the dial PIVOT below it, the audio turned over both
    ways). Not while transmitting. Called when SSTV starts, when the setting changes, and from sv_loop (a new frequency): one at
    a time, or two could each move the dial 3 kHz."""
    with sv_side_lock: _sv_side()
def _sv_side():
    if not st["sv"] or st["keyed"] or st["lsb"] or st["cw"]: return
    car = vhz(st["rig"].get("freq") or 0)
    if not car: return
    want = sv_lsb_wanted(car)
    if want == bool(st.get("svl")): return
    dial = car - PIVOT if want else car
    if rig.cmd(f"F {dial}")[0] != 0: return
    with lock: st["rig"]["freq"] = dial; st["cmd_at"] = time.time()      # (the poller reads again at once: a read from before is not shown for 10 s)
    svl_mark(want); sv_rx.abandon()
    log(f"SSTV: {'LSB' if want else 'USB'} on {car / 1e6:.4f} MHz" + (" (the dial 3 kHz below)" if want else ""))
def svl_leave():
    """Out of SSTV's LSB: the dial back on the frequency shown."""
    if not st.get("svl"): return
    try: hz = int(float(rig.cmd("f")[1].get("Frequency", 0)))
    except ValueError: hz = 0
    if hz and rig.cmd(f"F {hz + PIVOT}")[0] == 0:
        with lock: st["rig"]["freq"] = hz + PIVOT; st["cmd_at"] = time.time()
    svl_mark(False)
def svl_resume():
    """After a restart of the bridge SSTV is off: if it was in LSB, the dial goes back up 3 kHz."""
    if not SVL_FILE or not os.path.exists(SVL_FILE): return
    with lock: st["svl"] = True
    svl_leave(); log("SSTV was in LSB before the restart: the dial is back on the frequency shown")
def sv_set(on, why=""):
    with lock:
        if st["sv"] == on: return
        st["sv"] = on; st["sv_at"] = time.time()
    with sv_lock: svq.update(tx=None, want=False)
    if not on: svl_leave(); sv_rx.abandon()
    log(f"SSTV mode {'on' if on else 'off'}" + (f" ({why})" if why else ""))
def sv_on():
    if not RADIO.caps["lsb"]: return 1, "this radio has no SSTV mode yet"
    if a.rate != 48000: return 1, "SSTV needs the 48 kHz audio rate"
    if st["keyed"]: return 1, "transmitting"
    why = radio_mode_busy()
    if why: return 1, why
    if st["fl"]: fl_set(False, "another mode chosen")
    if st["sv"] and rig.cmd("m")[1].get("Mode") == "PKTUSB": return 0, ""
    d = dig_upper()
    if d == 4: return 1, "the radio's DIG is USER-L (menu 038): set it to USER-U for SSTV"
    if d is None and KNOWN: return 1, "the radio's DIG menu could not be read: is the radio on?"
    if d is not None and d != 5: return 1, "set the radio's menu 038 DIG MODE to USER-U first"
    if rig.cmd("s")[1].get("Split") == "1": return 1, "switch split off first"
    if st["lsb"]: lsb_leave(True, "SSTV chosen")
    if st["cw"]: cw_leave(True, "SSTV chosen")
    if st["kb"]: kb_set(False, "SSTV chosen")
    if st["dv"]: dv_set(False, "SSTV chosen")
    if st["rx"]: rx_set(False, "SSTV chosen")
    r = rig.cmd("M PKTUSB 0")[0]
    if r != 0: return r, f"the radio refused \"M PKTUSB 0\" (RPRT {r})"
    simplex("SSTV")
    with lock: st["rig"]["mode"] = "PKTUSB"
    sv_set(True); sv_side(); return 0, ""
def sv_err(why):
    with sv_lock: svq.update(err=why, err_at=time.time(), tx=None, want=False)
def sv_amp(): return 10 ** (min(svset["level"], cfg["max_drive"]) / 20)
def sv_mine(): return (st["keyed_by"] or "").startswith("sv:")
def sv_loop():
    side_at = 0.0
    while True:
        time.sleep(0.02); now = time.time()
        if st["sv"] and not st["keyed"] and now - side_at > 0.5:                # a new frequency: the sideband for it
            side_at = now
            try: sv_side()
            except Exception as e: log(f"SSTV sideband: {e}")
        if not st["sv"]:
            if sv_mine(): rig.cmd("T 0"); set_keyed(False, None, "SSTV mode left")
            continue
        with sv_lock: tx = svq["tx"]; want = svq["want"]; stop = svq["stop"]; svq["stop"] = False
        if stop:
            if sv_mine(): rig.cmd("T 0"); set_keyed(False, None, "SSTV stopped")
            with sv_lock: svq.update(tx=None, want=False, keyed=False)
            continue
        if svq["keyed"] and not sv_mine():
            with sv_lock: svq["keyed"] = False
            sv_err("the radio was let go (a safety lock, or another computer took control): see the log"); continue
        if want and tx and not sv_mine():
            if st["keyed"]: sv_err(f"already keyed by {st['keyed_by']}"); continue
            why = tx_block()
            if why: log(f"SSTV refused: {why}"); sv_err(why); continue
            with lock:
                if st["keyed"]: sv_err(f"already keyed by {st['keyed_by']}"); continue
                set_keyed(True, "sv:" + (svq["ip"] or "?"))
            c, _ = rig.cmd("T 1")
            if c != 0: set_keyed(False, None); sv_err(f"radio refused PTT (RPRT {c})"); continue
            sv_rx.abandon()
            with sv_lock: svq.update(keyed=True, done_at=0.0)
            log(f"radio KEYED for SSTV, {tx.label}, {tx.total:.0f} s ({svq['who']})"); continue
        if sv_mine():
            with sv_lock:
                done = tx is None or tx.done
                if done and not svq["done_at"]: svq["done_at"] = now
                late = done and now - svq["done_at"] > 0.25
                if late: svq.update(tx=None, want=False, keyed=False)
            if late: rig.cmd("T 0"); set_keyed(False, None)
def sv_rx_loop():
    """48 kHz frames from rx_loop -> 12 kHz -> the decoder."""
    while True:
        d = sv_rxq.get(); s = array.array("h", d)
        sv_rx.feed([(s[i] + s[i + 1] + s[i + 2] + s[i + 3]) / 4 for i in range(0, len(s) - 3, 4)])
def sv_rx_feed(d):
    if st["sv"] and not st["keyed"]:
        try: sv_rxq.put_nowait(d)
        except queue.Full: st["sv_drop"] = st.get("sv_drop", 0) + 1
# ---- waterfall ID: text drawn on the other station's waterfall, then always the call sign in CW (ft897_wfid)
WF_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wfid.json")
WFDEF = {"text": "{CALL}", "height": "normal", "level": -10.0,
         "presets": ["{CALL}", "CQ\n{CALL}", "{CALL}\nRADE", "73\n{CALL}"]}           # {CALL}: your call sign
wfset = {**WFDEF, "presets": list(WFDEF["presets"])}
wf_lock = threading.Lock()
wfq = {"tx": None, "ip": "", "err": "", "err_at": 0.0, "done_at": 0.0, "stop": False}
def wf_load():
    try:
        with open(WF_FILE) as f: wf_clean(json.load(f))
    except (OSError, ValueError, TypeError): pass
def wf_clean(j):
    ch = []
    if not isinstance(j, dict): return ch
    if isinstance(j.get("text"), str) and len(j["text"]) <= 200 and j["text"] != wfset["text"]: wfset["text"] = j["text"]; ch.append("text")
    if j.get("height") in wfm.HEIGHTS and j["height"] != wfset["height"]: wfset["height"] = j["height"]; ch.append("height")
    v = j.get("level")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        v = float(max(-30, min(0, v)))
        if v != wfset["level"]: wfset["level"] = v; ch.append("level")
    p = j.get("presets")
    if isinstance(p, list) and all(isinstance(x, str) and len(x) <= 200 for x in p) and len(p) <= 30 and p != wfset["presets"]:
        wfset["presets"] = list(p); ch.append("presets")
    return ch
def wf_save():
    try:
        with open(WF_FILE + ".tmp", "w") as f: json.dump(wfset, f)
        os.replace(WF_FILE + ".tmp", WF_FILE)
    except OSError as e: log(f"wfid.json not saved: {e}")
def wf_mine(): return (st["keyed_by"] or "").startswith("wf:")
def wf_amp(): return 10 ** (min(wfset["level"], cfg["max_drive"]) / 20)
def wf_why_not():
    """Why a waterfall ID can't go out in the mode now ("" = it can): it needs the radio in DIG or FM, where the Pi's audio goes
    to the air (voice, FreeDV, SSTV, the CW keyer, PSK31 / RTTY, fldigi)."""
    if not RADIO.caps["lsb"]: return "this radio has no waterfall ID yet"
    if a.rate != 48000: return "the waterfall ID needs the 48 kHz audio rate"
    if st["rx"]: return "not in the receive-only mode"
    if ap_running() or wl_radio() or pk_running(): return "not while VARA, APRS, Winlink or the packet terminal has the radio"
    if st["rig"].get("mode") not in ("PKTUSB", "FM"): return "the radio must be in DIG (voice, CW keyer, PSK/RTTY, fldigi, FreeDV or SSTV) or FM"
    if not my_call(): return "set your call sign first (APRS, Winlink or Packet): the waterfall ID always ends with it in CW"
    return ""
def wf_centre():
    """Where the picture goes in the modes with one narrow signal: around it, and no wider than the text needs (None = the usual band)."""
    return float(st["cw"] or (kbset["f"] if st["kb"] else flset["f"] if st["fl"] else 0)) or None
def wf_queued():
    """The mode's own text waiting to go out: it goes first."""
    if st["cw"]:
        with cw_lock: n = len(cwq["text"])
        return bool(n) or cwtl.busy(time.time())
    if st["kb"]:
        with kb_lock: return bool(kbq["want"] or kbq["tx"])
    return bool(st["fl"] and fl["trx"] == "TX")
def wf_send(ip, text):
    if st["keyed"]: return 1, f"already keyed by {st['keyed_by']}"
    why = wf_why_not() or ("text is still waiting to be sent: let it finish first" if wf_queued() else "")
    if why: return 1, why
    lines, why = wfm.lines_of(text, my_call())
    if why: return 1, why
    try: tx = wfm.WfidTx(lines, my_call(), wfset["height"], a.rate, wf_centre())
    except ValueError as e: return 1, str(e)
    why = tx_block()
    if why: log(f"waterfall ID refused: {why}"); return 1, why
    with lock:
        if st["keyed"]: return 1, f"already keyed by {st['keyed_by']}"
        set_keyed(True, "wf:" + ip)
    with wf_lock: wfq.update(tx=tx, ip=ip, err="", done_at=0.0, stop=False)
    c, _ = rig.cmd("T 1")
    if c != 0:
        set_keyed(False, None)
        with wf_lock: wfq["tx"] = None
        return 1, f"radio refused PTT (RPRT {c})"
    if sv_rx: sv_rx.abandon()
    log(f"radio KEYED for a waterfall ID: {' / '.join(lines)}, then CW ID DE {my_call()} ({tx.seconds():.1f} s, {label_of(ip)})")
    return 0, {"seconds": round(tx.seconds(), 1)}
def wf_loop():
    """Lets go once the waterfall ID and its CW ID have gone out (and the sound card has played them)."""
    while True:
        time.sleep(0.02)
        with wf_lock: tx = wfq["tx"]
        if tx is None: continue
        if not wf_mine():                                  # let go elsewhere (a safety lock, Stop all, another computer)
            with wf_lock: wfq["tx"] = None
            continue
        if tx.done:
            with wf_lock:
                if not wfq["done_at"]: wfq["done_at"] = time.time()
                late = time.time() - wfq["done_at"] > 0.25
            if late:
                rig.cmd("T 0"); set_keyed(False, None)
                with wf_lock: wfq["tx"] = None
                log(f"waterfall ID sent, CW ID DE {tx.call} included")
def wf_state():
    with wf_lock: tx = wfq["tx"]; e = wfq["err"] if time.time() - wfq["err_at"] < 10 else ""
    f = wf_centre(); L = wfm.lines_of(wfset["text"], my_call() or "N0CALL")[0] if f else None
    return {**wfset, "band": [round(x) for x in wfm.band(L, f)] if L else None, "call": my_call(), "why": wf_why_not(), "sending": bool(tx and wf_mine()), "progress": round(tx.progress(), 3) if tx else 0,
            "part": tx.part if tx else "", "err": e, "heights": list(wfm.HEIGHTS), "max_drive": cfg["max_drive"]}
def wf_op(ip, j, admin=False):
    op = j.get("op")
    if op == "set":
        if cfg["locks"].get("txaudio") and not admin and "level" in j: return 1, "the transmit audio settings are locked by the administrator"
        if wf_clean({k: v for k, v in j.items() if k in ("text", "height", "level")}): wf_save()
        return 0, {"wf": wf_state()}
    if op == "preset_save":
        t = str(j.get("text") or "").strip("\n")
        L, why = wfm.lines_of(t, my_call() or "N0CALL")
        if why: return 1, why
        if t in wfset["presets"]: return 0, {"wf": wf_state()}
        if len(wfset["presets"]) >= 30: return 1, "30 presets at most: delete one first"
        wfset["presets"].append(t); wf_save(); return 0, {"wf": wf_state()}
    if op == "preset_delete":
        t = str(j.get("text") or "")
        if t not in wfset["presets"]: return 1, "no such preset"
        wfset["presets"].remove(t); wf_save(); return 0, {"wf": wf_state()}
    if op == "send": return wf_send(ip, str(j.get("text") if j.get("text") is not None else wfset["text"]))
    if op == "stop":                                       # the rest of the picture skipped; the CW ID still goes out
        with wf_lock: tx = wfq["tx"]
        if tx and wf_mine(): tx.skip(); log("waterfall ID: picture stopped, sending the CW ID")
        return 0, ""
    return 1, "unknown op"
def sv_op(ip, j, admin=False):
    op = j.get("op")
    if op == "set":
        if cfg["locks"].get("txaudio") and not admin and "level" in j: return 1, "the transmit audio settings are locked by the administrator"
        ch = sv_clean(j)
        if ch: sv_save()
        if "side" in ch: sv_side()                     # (not while transmitting: sv_loop does it after)
        return 0, ""
    if op == "stop":
        with sv_lock: svq["stop"] = True
        return 0, ""
    if op == "abandon": sv_rx.abandon(); return 0, ""
    if op == "card_save":                              # a picture kept to send again: PNG, base64, up to 3 MB
        n = str(j.get("name") or "").strip()
        if not re.fullmatch(CARD_NAME, n): return 1, "the name: letters, digits, space, - _ . (up to 40)"
        import base64, binascii
        try: png = base64.b64decode(str(j.get("png") or ""), validate=True)
        except (binascii.Error, ValueError): return 1, "bad picture data"
        if not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png) > 3_000_000: return 1, "not a PNG picture (or over 3 MB)"
        try:
            os.makedirs(SV_CARDS, exist_ok=True); fn = os.path.join(SV_CARDS, n + ".png")
            with open(fn + ".tmp", "wb") as f: f.write(png)
            os.replace(fn + ".tmp", fn)
        except OSError as e: return 1, str(e)
        card_list(True); log(f"SSTV: card \"{n}\" saved by {label_of(ip)}"); return 0, ""
    if op == "card_delete":
        n = str(j.get("name") or "")
        if n not in card_list(): return 1, "no such card"
        try: os.remove(os.path.join(SV_CARDS, n + ".png"))
        except OSError as e: return 1, str(e)
        card_list(True)
        if svset["card"] == n: svset["card"] = ""; sv_save()
        log(f"SSTV: card \"{n}\" deleted by {label_of(ip)}"); return 0, ""
    if op == "delete":
        n = str(j.get("name") or "")
        if not any(x["name"] == n for x in sv_list()): return 1, "no such picture"
        try: os.remove(os.path.join(SV_DIR, n))
        except OSError as e: return 1, str(e)
        sv_list(True); return 0, ""
    if not st["sv"]: return 1, "choose the SSTV mode first"
    if op == "send":                                   # the picture: base64 RGB, exactly the mode's size
        mode = j.get("mode")
        if mode not in svm.MODES: return 1, "unknown SSTV mode"
        if st["keyed"]: return 1, f"already keyed by {st['keyed_by']}"
        _, w, h, _ = svm.MODES[mode]
        import base64, binascii
        try: px = base64.b64decode(str(j.get("rgb") or ""), validate=True)
        except (binascii.Error, ValueError): return 1, "bad picture data"
        if len(px) != w * h * 3: return 1, f"the picture must be {w} x {h}"
        rows = [[tuple(px[(y * w + x) * 3:(y * w + x) * 3 + 3]) for x in range(w)] for y in range(h)]
        tx = svm.SstvTx(mode, rows, a.rate)
        if tx.total + 2 > cfg["tx_timeout"]: return 1, f"{tx.label} takes {tx.total:.0f} s, and the longest transmission allowed is {cfg['tx_timeout']} s (administration page)"
        with sv_lock:
            if svq["tx"]: return 1, "a picture is being sent"
            svq.update(tx=tx, want=True, who=host_name(ip), ip=ip, err="", sent=sv_store(rows, mode, sent=True))
        return 0, {"seconds": round(tx.total)}
    return 1, "unknown SSTV command"
def sv_state():
    """For /api/state (called under the main lock, many times a second): only quick reads here."""
    now = time.time(); r = sv_rx
    with sv_lock: tx = svq["tx"]; e = svq["err"] if now - svq["err_at"] < 10 else ""
    img = r.state == "img"
    return {**svset, "on": bool(st["sv"]), "lsb": bool(st.get("svl")), "keyed": sv_mine(), "sending": bool(tx), "progress": round(tx.progress(), 3) if tx else 0,
            "tx_mode": tx.label if tx else "", "err": e,
            "rx": {"mode": svm.MODES[r.mode][3] if r.mode and img else "", "lines": len(r.rows) if img else 0, "of": r.hgt if img else 0, "drops": st.get("sv_drop", 0), "backlog": sv_rxq.qsize()},
            "pictures": sv_list()[:svset["keep"]], "tls_port": a.tls_port if a.web_port else 0, "modes": SV_MODES, "cards": card_list()}
def sv_live_png():
    r = sv_rx
    with r.l:
        if r.state != "img" or not r.rows: return None
        rows = [list(x) for x in r.rows]; w, h = r.w, r.hgt
    rows += [[(40, 44, 52)] * w for _ in range(h - len(rows))]
    return svm.png(rows)

# ---------------------------------------------------------------- receive only: weather fax, NAVTEX, WWV clock (mode "DRX"; ft897_rx.py)
# The radio in DIG on the dial each needs (fax 1.9 kHz below the assigned frequency, NAVTEX and WWV 1 kHz below). Nothing is
# transmitted in this mode. Weather fax can also be scheduled: it takes the radio only when nobody is using it, and gives it back.
RX_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "receive.json")
FAX_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wefax")
NAV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "navtex.json")
RXDEF = {"kind": "fax", "fax_station": "New Orleans NMG", "fax_khz": 8503.9, "fax_ppm": 0.0, "nav_khz": 518.0, "wwv_khz": 10000.0, "wspr_khz": 14095.6, "keep": 50, "sched": [],
         "bc_band": "FM", "bc_khz": 0.0, "bc_call": "", "bc_grid": "", "bc_lang": "E", "bc_americas": True, "fax_turn": {}}
BC_RANGE = {"FM": (76000, 108000), "AM": (530, 1710), "SW": (2300, 26100)}     # kHz
WSPR_BANDS = [("160 m", 1836.6), ("80 m", 3568.6), ("60 m", 5287.2), ("40 m", 7038.6), ("30 m", 10138.7), ("20 m", 14095.6), ("17 m", 18104.6),
              ("15 m", 21094.6), ("12 m", 24924.6), ("10 m", 28124.6), ("6 m", 50293.0)]      # dial frequencies (USB); WSPR is 1400-1600 Hz up
WSPR_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wspr-run") if a.dummy else os.path.expanduser("~/.local/state/ft897-wspr")
WSPR_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wspr.json")
wspr = {"rec": None, "start": 0.0, "dial": 0, "busy": False, "spots": [], "last": None, "force": False, "err": ""}
rxset = json.loads(json.dumps(RXDEF))
rx_lock = threading.Lock()
rx_q = queue.Queue(maxsize=500)
rx_nav = {"msgs": []}
fax_gal = {"at": 0.0, "list": []}
def rx_load():
    try:
        with open(RX_FILE) as f: rx_clean(json.load(f))
    except (OSError, ValueError, TypeError): pass
    try:
        with open(NAV_FILE) as f: rx_nav["msgs"] = [m for m in json.load(f).get("msgs", []) if isinstance(m, dict)][:200]
    except (OSError, ValueError, TypeError, AttributeError): pass
    try:
        with open(WSPR_FILE) as f: wspr["spots"] = [m for m in json.load(f).get("spots", []) if isinstance(m, dict)][:1000]
    except (OSError, ValueError, TypeError, AttributeError): pass
    fax_rx.ppm = rxset["fax_ppm"]
def rx_clean(j):
    ch = []
    if not isinstance(j, dict): return ch
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    if j.get("kind") in RX_ALL and j["kind"] != rxset["kind"]: rxset["kind"] = j["kind"]; ch.append("kind")
    if j.get("bc_band") in BC_RANGE and j["bc_band"] != rxset["bc_band"]: rxset["bc_band"] = j["bc_band"]; ch.append("bc_band")
    if num(j.get("bc_khz")):
        lo, hi = BC_RANGE[rxset["bc_band"]]
        if lo <= j["bc_khz"] <= hi and float(j["bc_khz"]) != rxset["bc_khz"]: rxset["bc_khz"] = float(j["bc_khz"]); ch.append("bc_khz")
    if isinstance(j.get("bc_call"), str):
        c = j["bc_call"].strip().upper()
        if c == "" or re.fullmatch(r"[A-Z0-9]{3,7}", c): rxset["bc_call"] = c; ch.append("bc_call")
    if isinstance(j.get("bc_grid"), str) and (j["bc_grid"].strip() == "" or bcm.grid_ok(j["bc_grid"].strip())):
        rxset["bc_grid"] = j["bc_grid"].strip(); ch.append("bc_grid")
    if isinstance(j.get("bc_lang"), str) and len(j["bc_lang"]) <= 4: rxset["bc_lang"] = j["bc_lang"]; ch.append("bc_lang")
    if isinstance(j.get("bc_americas"), bool): rxset["bc_americas"] = j["bc_americas"]; ch.append("bc_americas")
    st_ = {n: f for n, f in rxm.FAX_STATIONS}
    if j.get("fax_station") in st_: rxset["fax_station"] = j["fax_station"]; ch.append("fax_station")
    if isinstance(j.get("fax_turn"), dict):             # a station's charts turned (clockwise) other than the default
        rxset["fax_turn"] = {k: v for k, v in j["fax_turn"].items() if k in st_ and v in (0, 90, 180, 270)}; ch.append("fax_turn")
    if num(j.get("fax_khz")) and 1600 <= j["fax_khz"] <= 30000: rxset["fax_khz"] = float(j["fax_khz"]); ch.append("fax_khz")
    if num(j.get("fax_ppm")) and -2000 <= j["fax_ppm"] <= 2000: rxset["fax_ppm"] = round(float(j["fax_ppm"]), 1); fax_rx.ppm = rxset["fax_ppm"]; ch.append("fax_ppm")
    if num(j.get("nav_khz")) and 100 <= j["nav_khz"] <= 30000: rxset["nav_khz"] = float(j["nav_khz"]); ch.append("nav_khz")
    if num(j.get("wwv_khz")) and j["wwv_khz"] in rxm.WWV_FREQS: rxset["wwv_khz"] = float(j["wwv_khz"]); ch.append("wwv_khz")
    if j.get("keep") in (10, 25, 50, 100, 200): rxset["keep"] = j["keep"]; ch.append("keep")
    if num(j.get("wspr_khz")) and any(abs(j["wspr_khz"] - f) < 0.05 for _, f in WSPR_BANDS): rxset["wspr_khz"] = float(j["wspr_khz"]); ch.append("wspr_khz")
    if isinstance(j.get("sched"), list):
        L = []
        for x in j["sched"][:50]:
            if not isinstance(x, dict): continue
            t = str(x.get("utc") or "")
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) or not num(x.get("khz")) or not 1600 <= x["khz"] <= 30000: continue
            L.append({"id": str(x.get("id") or os.urandom(4).hex())[:12], "station": str(x.get("station") or "")[:40], "khz": float(x["khz"]),
                      "utc": t, "minutes": int(max(5, min(60, x.get("minutes") or 20))), "on": x.get("on") is not False, "last": str(x.get("last") or "")[:10]})
        rxset["sched"] = L; ch.append("sched")          # (old weather fax schedule: sched_load moves it into the scheduler)
    return ch
def rx_save():
    try:
        with open(RX_FILE + ".tmp", "w") as f: json.dump(rxset, f)
        os.replace(RX_FILE + ".tmp", RX_FILE)
    except OSError as e: log(f"receive.json not saved: {e}")
FAX_NAME = r"(\d{8}-\d{6}-[A-Za-z0-9-]{1,30}(?:--[A-Za-z0-9-]{1,80})?\.png)"     # date-time (UTC, when the chart started)-station[--chart name].png
FAX_ORIG = os.path.join(FAX_DIR, "original")            # the same charts as received: no label
FAXLOG = fxlog.FaxLog(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fax-log.jsonl"))    # what came in, where, when, how clean
fax_n = [0]                                             # charts saved since the bridge started (a run's count is the difference)
sm_hist = collections.deque(maxlen=4000)                # (time, S-meter) while receiving: a chart's median S
FAXT = fxt.FaxTimes(os.path.join(os.path.dirname(os.path.abspath(__file__)), "fax-times.json") if a.dummy else os.path.expanduser("~/.local/state/ft897-fax-times.json"))
def fax_slug(s, n): return re.sub(r"-+", "-", re.sub(r"[^A-Za-z0-9]+", "-", s)).strip("-")[:n].strip("-")
def fax_label(rx, end, n=None):
    """-> (file name, label lines) for a chart that just ended: its time, station, frequency and (from the station's
    timetable) which chart it is. n: the lines kept (the noise at the bottom cut off)."""
    t0 = getattr(rx, "t0", end - len(rx.rows) * 60 / rxm.FAX_LPM); how = getattr(rx, "how", "hand"); n = len(rx.rows) if n is None else n
    station = rxset["fax_station"]; chart = FAXT.chart(station, t0, how != "hand")
    def utc(t, f="%Y-%m-%d %H:%M"): return time.strftime(f, time.gmtime(t))
    loc = time.localtime(t0); local = time.strftime("%b %d, %I:%M %p ", loc).replace(" 0", " ") + (loc.tm_zone or "local")
    how_w = {"tone": "started on its start tone", "phasing": "lined up on its phasing (start tone not heard)",
             "hand": "started by hand partway through"}.get(how, "")
    lines = [f"{station} - {chart.title() if chart else 'chart name not known'}",
             f"{utc(t0)} UTC ({local}) - {rxset['fax_khz']:g} kHz",
             f"received to {utc(end, '%H:%M')} UTC, {n} lines, {how_w}, ended by {rx.why}"
             + (f" ({len(rx.rows) - n} lines of noise cut off)" if n < len(rx.rows) else "")]
    tag = fax_slug(station, 30) or "fax"
    name = time.strftime("%Y%m%d-%H%M%S", time.gmtime(t0)) + f"-{tag}" + (f"--{fax_slug(chart.title(), 80)}" if chart else "") + ".png"
    return name, lines
def fax_turn_of(station): return rxset["fax_turn"].get(station, rxm.FAX_TURN.get(station, 0))
def fax_list(fresh=False):
    if not fresh and time.time() - fax_gal["at"] < 2: return fax_gal["list"]
    try: L = sorted((n for n in os.listdir(FAX_DIR) if re.fullmatch(FAX_NAME, n)), reverse=True)
    except OSError: L = []
    fax_gal["list"] = [{"name": n, "station": n[16:-4].split("--")[0].replace("-", " "), "chart": "--".join(n[16:-4].split("--")[1:]).replace("-", " "),
                        "t": int(datetime.datetime.strptime(n[:15], "%Y%m%d-%H%M%S").replace(tzinfo=datetime.timezone.utc).timestamp())} for n in L]
    fax_gal["at"] = time.time(); return fax_gal["list"]
def fax_done(rx):
    """A chart ended: keep it, and the clock correction its phasing measured."""
    try:
        os.makedirs(FAX_DIR, exist_ok=True)
        os.makedirs(FAX_ORIG, exist_ok=True)
        keep = rxm.fax_trim(rx.rows); chart = rx.rows[:keep]        # the noise at the bottom cut off (its stop tone lost)
        name, lines = fax_label(rx, time.time(), keep)
        body, w = rxm.fax_turn(chart, rxm.FAX_W, fax_turn_of(rxset["fax_station"]))      # turned the right way up (NOAA's come sideways)
        for d, rows, ww in ((FAX_ORIG, chart, rxm.FAX_W), (FAX_DIR, fxl.label(body, lines, w), w)):   # as received, then turned and labelled
            with open(os.path.join(d, name + ".tmp"), "wb") as f: f.write(rxm.png_grey(rows, ww))
            os.replace(os.path.join(d, name + ".tmp"), os.path.join(d, name))
        for old in fax_list(True)[rxset["keep"]:]: os.remove(os.path.join(FAX_DIR, old["name"]))
        kept = {x["name"] for x in fax_list(True)}
        for n in os.listdir(FAX_ORIG):
            if n.endswith(".png") and n not in kept: os.remove(os.path.join(FAX_ORIG, n))
        log(f"weather fax: chart received, {keep} lines ({rx.why})" + (f", {len(rx.rows) - keep} lines of noise cut off" if keep < len(rx.rows) else "") + f": {name}")
        fax_n[0] += 1; fax_logged(rx, chart, len(rx.rows) - keep)
    except OSError as e: log(f"weather fax chart not saved: {e}")
    if getattr(rx, "phased", False) and abs(rx.ppm - rxset["fax_ppm"]) > 0.5:
        rxset["fax_ppm"] = round(rx.ppm, 1); rx_save(); log(f"weather fax: clock correction now {rxset['fax_ppm']} ppm (from the phasing)")
def fax_logged(rx, chart, cut):
    """The chart in the reception log: station, frequency, time, how clean, the S-meter while it came in."""
    end = time.time(); t0 = getattr(rx, "t0", end - len(rx.rows) * 60 / rxm.FAX_LPM); how = getattr(rx, "how", "hand")
    S = [v for t, v in list(sm_hist) if t0 <= t <= end and isinstance(v, int)]
    run = sched["run"] or {}
    e = {"k": "chart", "t": round(t0), "station": rxset["fax_station"], "khz": rxset["fax_khz"],
         "chart": FAXT.chart(rxset["fax_station"], t0, how != "hand").title(), "lines": len(chart), "cut": cut, "how": how, "why": rx.why,
         "clean": rxm.fax_clean(chart), "s": statistics.median(S) if S else None, "run": run.get("name", "") if run.get("what") == "fax" else ""}
    err = FAXLOG.add(e)
    if err: log(f"weather fax: reception log not written: {err}")
def fax_poor(run):
    """At the end of a scheduled fax run: say so if its frequency keeps giving little at that hour."""
    stn, khz = rxset["fax_station"], rxset["fax_khz"]; h = time.gmtime(run["started"]).tm_hour
    v = FAXLOG.record(stn, h).get(khz)
    if not v or v[1] < sch.LEARN_TRIES or v[0] >= sch.LEARN_GOOD: return
    loc = time.strftime("%I %p", time.localtime(run["started"])).lstrip("0").lower()
    slog(f"{run['name']}: {stn} on {khz:g} kHz has given little round {loc} lately ({v[0]} % clean over {v[1]} tries, last 30 days): "
         + ("auto will try another frequency next time" if run.get("auto") else "set this run's frequency to auto, or choose another"))
def nav_msg(m):
    m = dict(m, t=int(time.time()), khz=rxset["nav_khz"])
    with rx_lock: rx_nav["msgs"] = ([m] + [x for x in rx_nav["msgs"] if x.get("id") != m["id"]])[:200]
    try:
        with open(NAV_FILE + ".tmp", "w") as f: json.dump({"msgs": rx_nav["msgs"]}, f)
        os.replace(NAV_FILE + ".tmp", NAV_FILE)
    except OSError as e: log(f"navtex.json not saved: {e}")
    log(f"NAVTEX: message {m['id']} ({len(m['text'])} characters)")
fax_rx = rxm.FaxRx(on_done=fax_done)
nav_rx = rxm.NavRx(1000.0, on_msg=nav_msg)
wwv_rx = rxm.WwvRx()
RX_ALL = ("fax", "navtex", "clock", "wspr", "bcast")
def rx_mode(kind=None):
    """The radio's mode for a receive kind: broadcast FM in WFM, AM and shortwave broadcast in AM, the decoders in DIG."""
    k = kind or rxset["kind"]
    return ("WFM" if rxset["bc_band"] == "FM" else "AM") if k == "bcast" and rxset["bc_khz"] else "PKTUSB"     # (no station yet: as it was)
def rx_dial(kind=None):
    k = kind or rxset["kind"]
    if k == "bcast": return int(round(rxset["bc_khz"] * 1000))
    return int(round((rxset["fax_khz"] - 1.9) * 1000 if k == "fax" else (rxset["nav_khz"] - 1.0) * 1000 if k == "navtex"
                     else rxset["wspr_khz"] * 1000 if k == "wspr" else (rxset["wwv_khz"] - 1.0) * 1000))
def rx_set(on, why=""):
    with lock:
        if st["rx"] == on: return
        st["rx"] = on; st["rx_at"] = time.time()
    if not on:
        fax_rx.stop("mode left"); st["rx_sched"] = None
    log(f"receive mode ({rxset['kind']}) {'on' if on else 'off'}" + (f" ({why})" if why else ""))
def rx_on(kind=None, tune=True):
    if not RADIO.caps["lsb"]: return 1, "this radio has no receive-only mode yet"
    if bc["scanning"]:                                  # a broadcast band scan: stopped first (it would tune on over this)
        bc["scan_stop"] = True; t0 = time.time()
        while bc["scanning"] and time.time() - t0 < 5: time.sleep(0.1)
    if a.rate != 48000: return 1, "receiving needs the 48 kHz audio rate"
    if st["keyed"]: return 1, "transmitting"
    why = radio_mode_busy()
    if why: return 1, why
    if st["fl"]: fl_set(False, "another mode chosen")
    if kind: rxset["kind"] = kind
    if st["lsb"]: lsb_leave(False, "receive mode chosen")
    if st["cw"]: cw_leave(False, "receive mode chosen")
    if st["kb"]: kb_set(False, "receive mode chosen")
    if st["dv"]: dv_set(False, "receive mode chosen")
    if st["sv"]: sv_set(False, "receive mode chosen")
    try: f = int(float(rig.cmd("f")[1].get("Frequency", 0))) / 1000          # the dial now (kHz)
    except (ValueError, TypeError, AttributeError): f = 0
    wfm_only = 76000 <= f <= 108000                                   # (the 897 does only WFM there: the dial must move first)
    if rxset["kind"] == "bcast" and not rxset["bc_khz"]:       # Broadcast, no station picked: the dial's, if it is on a broadcast band
        b = "FM" if bcm.FM_KHZ[0] <= f <= bcm.FM_KHZ[1] else "AM" if bcm.AM_KHZ[0] <= f <= bcm.AM_KHZ[1] else None
        if b: rxset["bc_band"], rxset["bc_khz"] = b, float(round(f)); rx_save()
    md = rx_mode(); bcs = rxset["kind"] == "bcast"
    if bcs and not rxset["bc_khz"]: cmds = (f"M {md} 0",)              # (Broadcast, no station picked yet: DIG, the dial as it is)
    elif bcs: cmds = ((f"F {rx_dial()}",) if tune else ()) + (f"M {md} -1",)      # (the dial first: the 897 takes WFM only on 76-108 MHz;
                                                                                  #  Hamlib refuses "M WFM 0" on the 897: -1 keeps the filter)
    elif wfm_only: cmds = (f"F {rx_dial()}", f"M {md} 0")             # (from the FM broadcast band: the dial first, whatever tune says)
    else: cmds = (f"M {md} 0",) + ((f"F {rx_dial()}",) if tune else ())
    tune = (tune or (wfm_only and not bcs)) and (not bcs or bool(rxset["bc_khz"]))
    for c in cmds:
        r = rig.cmd(c)[0]
        if r != 0: return r, f"the radio refused \"{c}\" (RPRT {r})"
    simplex("receive mode")
    with lock: st["rig"]["mode"] = md; st["rx_at"] = time.time()
    if tune:
        with lock: st["rig"]["freq"] = rx_dial()
    if rxset["kind"] == "clock": wwv_rx.reset()
    rx_set(True); return 0, ""
def rx_dec_loop():
    while True:
        d = rx_q.get(); s = array.array("h", d); x = [(s[i] + s[i + 1] + s[i + 2] + s[i + 3]) / 4 for i in range(0, len(s) - 3, 4)]
        k = rxset["kind"]
        if k == "fax":
            if fax_scan["on"]: fax_meter.feed(x)                   # (scanning the frequencies: no decoding until it settles)
            else: fax_rx.feed(x)
        elif k == "navtex": nav_rx.feed(x)
        elif k == "wspr": wspr_feed(x, time.time())
        elif k == "clock": wwv_rx.feed(x, time.time())
# ---- WSPR: each two-minute slot (from an even UTC minute) recorded at 12 kHz and handed to wsprd (from WSJT-X)
def wspr_feed(x, now):
    """Records from second 0 of an even UTC minute for 115 s (WSPR starts at second 1 and lasts 110.6 s), then decodes."""
    if wspr["rec"] is None:
        t = time.gmtime(now); start = t.tm_min % 2 == 0 and t.tm_sec < 2
        if start or wspr["force"]:
            wspr["force"] = False; wspr["rec"] = array.array("h"); wspr["start"] = now - len(x) / rxm.RX_RATE; wspr["dial"] = rx_dial("wspr")
        else: return
    if wspr["dial"] != rx_dial("wspr"): wspr["rec"] = None; return              # the band changed: this slot is lost
    wspr["rec"].extend(max(-32768, min(32767, int(v))) for v in x)
    if len(wspr["rec"]) >= rxm.RX_RATE * 115:
        rec, start, dial = wspr["rec"], wspr["start"], wspr["dial"]; wspr["rec"] = None
        threading.Thread(target=wspr_decode, args=(rec, start, dial), daemon=True).start()
def grid_ll(g):
    """Maidenhead locator -> (lat, lon) of its centre, or None."""
    g = (g or "").strip().upper()
    if not re.fullmatch(r"[A-R]{2}\d{2}([A-X]{2})?", g): return None
    lon = (ord(g[0]) - 65) * 20 - 180 + int(g[2]) * 2; lat = (ord(g[1]) - 65) * 10 - 90 + int(g[3])
    if len(g) == 6: lon += (ord(g[4]) - 65) / 12 + 1 / 24; lat += (ord(g[5]) - 65) / 24 + 1 / 48
    else: lon += 1; lat += 0.5
    return lat, lon
def my_ll():
    if apset.get("lat") is not None: return apset["lat"], apset["lon"]
    return grid_ll(wlset.get("locator"))
def wspr_decode(rec, start, dial):
    """wsprd on the slot; each line: HHMM SNR DT MHz DRIFT CALL [GRID] DBM."""
    import wave
    if wspr["busy"]: log("WSPR: the last slot is still being decoded: this one is skipped"); return
    wspr["busy"] = True
    try:
        os.makedirs(WSPR_DIR, exist_ok=True)
        name = time.strftime("%y%m%d_%H%M", time.gmtime(start + 1)); wav = os.path.join(WSPR_DIR, name + ".wav")
        with wave.open(wav, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(rxm.RX_RATE); w.writeframes(rec.tobytes())
        r = subprocess.run([shutil.which("wsprd") or "wsprd", "-f", f"{dial / 1e6:.6f}", wav], cwd=WSPR_DIR, capture_output=True, text=True, timeout=100)
        try: os.remove(wav)
        except OSError: pass
        me = my_ll(); got = []
        for line in r.stdout.splitlines():
            m = re.match(r"^\s*(\d{4})\s+(-?\d+)\s+(-?\d+\.\d+)\s+(\d+\.\d+)\s+(-?\d+)\s+(.+?)\s*$", line)
            if not m: continue
            w = m[6].split()
            if len(w) < 2 or not re.fullmatch(r"-?\d+", w[-1]): continue
            call = w[0].strip("<>"); grid = w[1] if len(w) >= 3 and grid_ll(w[1]) else ""
            sp = {"t": int(start + 1), "utc": m[1], "snr": int(m[2]), "dt": float(m[3]), "mhz": float(m[4]), "drift": int(m[5]),
                  "call": call, "grid": grid, "dbm": int(w[-1]), "band": next((b for b, f in WSPR_BANDS if abs(f * 1000 - dial) < 100), "")}
            ll = grid_ll(grid)
            if me and ll: sp["km"] = round(aprs.dist_bearing(me[0], me[1], ll[0], ll[1])[0])
            got.append(sp)
        with rx_lock:
            wspr["spots"] = (got + wspr["spots"])[:1000]; wspr["last"] = {"t": int(start), "n": len(got), "dial": dial}
            j = json.dumps({"spots": wspr["spots"]})
        with open(WSPR_FILE + ".tmp", "w") as f: f.write(j)
        os.replace(WSPR_FILE + ".tmp", WSPR_FILE)
        wspr["err"] = "" if r.returncode == 0 else (r.stderr.strip().splitlines() or ["wsprd failed"])[-1][:200]
        if got: log(f"WSPR: {len(got)} heard on {dial / 1e6:.4f} MHz: " + ", ".join(x["call"] for x in got[:8]) + (" ..." if len(got) > 8 else ""))
    except (OSError, subprocess.SubprocessError) as e: wspr["err"] = f"wsprd: {e}"; log(f"WSPR: {e}")
    finally: wspr["busy"] = False
def rx_feed(d):
    if st["rx"] and not st["keyed"] and rxset["kind"] != "bcast":          # (broadcast radio: nothing to decode)
        try: rx_q.put_nowait(d)
        except queue.Full: pass
def rx_idle():
    """Nobody is using the radio: nothing running, no voice client, no one touched the controls for 10 minutes."""
    return not (st["keyed"] or st["lsb"] or st["cw"] or st["kb"] or st["sv"] or st["rx"] or wl_running() or ap_running()
                or st["audio"] is not None or time.time() - st["user_at"] < 600)
def rx_op(ip, j, admin=False):
    op = j.get("op")
    if op == "set":
        ch = rx_clean(j)
        if ch: rx_save()
        if st["rx"] and any(k in ch for k in ("kind", "fax_khz", "nav_khz", "wwv_khz", "bc_khz")) and j.get("tune", True) and \
                (rxset["kind"] != "bcast" or rxset["bc_khz"]):
            return rx_on()
        return 0, ""
    if op == "on": return rx_on(j.get("kind") if j.get("kind") in RX_ALL else None)
    if op == "bc_tune":                                 # a broadcast station picked: its band and frequency, and on
        if bc["scanning"]:                              # (a scan going: stopped first, then the station)
            bc["scan_stop"] = True; t0 = time.time()
            while bc["scanning"] and time.time() - t0 < 5: time.sleep(0.1)
        ch = rx_clean({"bc_band": j.get("band"), "bc_khz": j.get("khz")})
        if "bc_khz" not in ch and rxset["bc_khz"] != j.get("khz"): return 1, "that frequency is outside the band"
        rx_save(); return rx_on("bcast")
    if op == "bc_scan":                                 # the band scan (Broadcast must be on: the radio is ours)
        b = j.get("band")
        if b not in bcm.SCAN: return 1, "choose FM or AM"
        if not st["rx"] or rxset["kind"] != "bcast": return 1, "choose Broadcast first"
        if bc["scanning"]: return 0, "already scanning"
        threading.Thread(target=bc_scan_run, args=(b,), daemon=True).start(); return 0, ""
    if op == "bc_scan_stop": bc["scan_stop"] = True; return 0, ""
    if op == "bc_lookup":
        if bc["busy"]: return 0, "already looking"
        threading.Thread(target=bc_lookup, daemon=True).start(); return 0, ""
    if op == "fax_turn":                                # how a station's charts are turned: from the next chart on
        stn, d = j.get("station"), j.get("deg")
        if stn not in dict(rxm.FAX_STATIONS) or d not in (0, 90, 180, 270): return 1, "a station and 0, 90, 180 or 270"
        t = dict(rxset["fax_turn"]); t[stn] = d
        if d == rxm.FAX_TURN.get(stn, 0): del t[stn]
        rxset["fax_turn"] = t; rx_save(); log(f"weather fax: {stn} charts turned {d} degrees from the next one on"); return 0, ""
    if op == "fax_start":
        if not st["rx"] or rxset["kind"] != "fax": return 1, "choose Weather fax first"
        if fax_rx.state == "wait": log(f"weather fax: started by hand; {fax_rx.tone_words()}")
        fax_rx.start_now(); return 0, ""
    if op == "fax_stop": fax_rx.stop("stopped"); return 0, ""
    if op == "fax_delete":
        n = str(j.get("name") or "")
        if not any(x["name"] == n for x in fax_list(True)): return 1, "no such chart"
        try: os.remove(os.path.join(FAX_DIR, n))
        except OSError as e: return 1, str(e)
        try: os.remove(os.path.join(FAX_ORIG, n))
        except OSError: pass
        fax_list(True); return 0, ""
    if op == "wspr_now" and a.dummy:                   # test mode only: start a slot now, not at the next even minute
        wspr["force"] = True; wspr["rec"] = None; return 0, ""
    if op == "wspr_clear":
        with rx_lock: wspr["spots"] = []
        try: os.remove(WSPR_FILE)
        except OSError: pass
        return 0, ""
    if op == "nav_clear":
        with rx_lock: rx_nav["msgs"] = []
        nav_rx.text = ""
        try: os.remove(NAV_FILE)
        except OSError: pass
        return 0, ""
    return 1, "unknown receive command"
def rx_state():
    k = rxset["kind"]; fs = fax_rx.state
    out = {**rxset, "on": bool(st["rx"]), "dial": rx_dial(), "stations": rxm.FAX_STATIONS, "noaa": rxm.NOAA, "fax_turns": {n: fax_turn_of(n) for n, _ in rxm.FAX_STATIONS}, "navtex_freqs": rxm.NAVTEX_FREQS, "wwv_freqs": rxm.WWV_FREQS,
           "sched_now": (sched["run"] or {}).get("id") if (sched["run"] or {}).get("what") in RX_KINDS else None, "prop": prop_state(), "charts": fax_list()[:rxset["keep"]],
           "fax": {"state": fs, "lines": len(fax_rx.rows) if fs == "image" else 0, "ppm": round(fax_rx.ppm, 1)}}
    if k == "navtex" or not st["rx"]:
        with rx_lock: out["nav"] = {"q": nav_rx.quality(), "text": nav_rx.text[-1500:], "msgs": rx_nav["msgs"][:50]}
    if k == "clock": out["clock"] = wwv_rx.state()
    if k == "bcast": out["bc"] = {**{x: bc[x] for x in ("loc", "at", "err", "busy", "season")}, "n": {b: len(bc[b.lower()]) for b in ("FM", "AM", "SW")},
                                  "scan": {"band": bc["scanning"], "pos": bc["scan_pos"], "of": bc["scan_of"], "at": bc["scan_at"]},
                                  "call": rxset["bc_call"] or my_call()}
    if k == "wspr":
        now = time.time(); nxt = (int(now) // 120 + 1) * 120
        with rx_lock: sp = wspr["spots"][:150]
        out["wspr"] = {"bands": WSPR_BANDS, "spots": sp, "last": wspr["last"], "recording": wspr["rec"] is not None,
                       "secs": round(len(wspr["rec"]) / rxm.RX_RATE) if wspr["rec"] is not None else 0, "decoding": wspr["busy"], "next": int(nxt - now),
                       "err": wspr["err"], "ready": bool(shutil.which("wsprd")), "me": bool(my_ll())}
    return out
# ---- broadcast radio: FM / AM stations near you (Wikidata + Wikipedia), what the radio hears (a band scan), and shortwave on
# the air now (EiBi); see ft897_bcast.py
BC_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bcast.json")
BC_BASE = os.environ.get("FT897_BC_BASE", "")                 # (tests: one local server stands in for all four)
BC_KM = {"FM": 100, "AM": 160}
bc = {"loc": None, "at": 0, "err": "", "busy": False, "season": "", "fm": [], "am": [], "sw": [], "sw_at": 0,
      "scan": {"FM": {}, "AM": {}}, "scan_at": {"FM": 0, "AM": 0}, "scanning": None, "scan_pos": 0, "scan_of": 0, "scan_stop": False}
BC_KEEP = ("loc", "at", "season", "fm", "am", "sw", "sw_at", "scan", "scan_at")
def my_call():
    """The operator's call sign as this Pi knows it: APRS, else Winlink, else the packet terminal."""
    return next((c.split("-")[0] for c in (apset["call"], wlset["call"], pkset["call"]) if c), "")
def bc_get(url):
    import urllib.request
    rq = urllib.request.Request(url, headers={"User-Agent": bcm.UA})
    with urllib.request.urlopen(rq, timeout=30) as r: return r.read()
def bc_load():
    try:
        with open(BC_FILE) as f: j = json.load(f)
        for k in BC_KEEP:
            if k in j: bc[k] = j[k]
        bc["scan"] = {b: {int(k): int(v) for k, v in (bc["scan"].get(b) or {}).items()} for b in ("FM", "AM")}
    except (OSError, ValueError, TypeError): pass
def bc_save():
    try:
        with open(BC_FILE + ".tmp", "w") as f: json.dump({k: bc[k] for k in BC_KEEP}, f)
        os.replace(BC_FILE + ".tmp", BC_FILE)
    except OSError as e: log(f"bcast.json not saved: {e}")
def bc_lookup():
    """Where you are (the grid square typed in, else the call sign's licence), then the FM and AM stations near there, and the
    shortwave schedule for this season (again at most once a week)."""
    bc.update(busy=True, err="")
    try:
        g = rxset["bc_grid"]; call = rxset["bc_call"] or my_call()
        if g:
            la, lo = bcm.grid_latlon(g); loc = {"lat": la, "lon": lo, "grid": g, "where": "", "from": "grid"}
        else:
            loc = dict(bcm.lookup_call(call, bc_get, BC_BASE or bcm.CALLOOK), **{"from": call})
        la, lo = round(loc["lat"], 2), round(loc["lon"], 2)          # (about 1 km: all Wikidata needs)
        wd = bcm.wd_parse(json.loads(bc_get(bcm.wd_url(la, lo, max(BC_KM.values()), BC_BASE or bcm.WIKIDATA))))
        titles = sorted({r["title"] for r in wd.values() if r["title"]}); wp = {}
        for i in range(0, len(titles), 50):                            # (each station's article: frequency, city, power)
            wp.update(bcm.wp_parse(json.loads(bc_get(bcm.wp_url(titles[i:i + 50], BC_BASE or bcm.WIKIPEDIA)))))
        bc["fm"], bc["am"] = bcm.merge(wd, wp, BC_KM["FM"], BC_KM["AM"])
        sea = bcm.season(datetime.datetime.now(datetime.timezone.utc))
        if sea != bc["season"] or time.time() - bc["sw_at"] > 7 * 86400 or not bc["sw"]:
            bc["sw"] = bcm.eibi_parse(bc_get(f"{BC_BASE or bcm.EIBI}/dx/sked-{sea}.csv").decode("latin-1")); bc["season"] = sea; bc["sw_at"] = time.time()
        bc.update(loc=loc, at=time.time()); bc_save()
        log(f"broadcast stations: {len(bc['fm'])} FM and {len(bc['am'])} AM within {BC_KM['FM']} / {BC_KM['AM']} km of {loc['grid']}, "
            f"{len(bc['sw'])} shortwave schedule lines ({bc['season']})")
    except ValueError as e: bc["err"] = str(e)
    except OSError as e: bc["err"] = f"the lookup failed: {e}"
    finally: bc["busy"] = False
def bc_scan_run(band):
    """The band scan: each channel tuned in turn and the S-meter read; the readings mark the station list (what is heard
    here), and strong channels not in the list are added. The station picked before is tuned again afterwards."""
    old = (rxset["bc_band"], rxset["bc_khz"]); steps = bcm.scan_steps(band); lv = {}; md = "WFM" if band == "FM" else "AM"; done = False
    bc.update(scanning=band, scan_pos=0, scan_of=len(steps), scan_stop=False, scan_why="")
    log(f"broadcast: scanning the {band} band ({len(steps)} channels)")
    try:
        for i, k in enumerate(steps):
            if not st["rx"] or rxset["kind"] != "bcast" or st["keyed"] or bc["scan_stop"]: break
            rxset["bc_band"], rxset["bc_khz"] = band, float(k)        # (so the mode check sees the mode it expects)
            r1 = rig.cmd(f"F {k * 1000}")[0]; r2 = rig.cmd(f"M {md} -1")[0] if i == 0 and r1 == 0 else 0
            if r1 or r2: bc["scan_why"] = f"the radio refused {'the frequency' if r1 else md} (RPRT {r1 or r2})"; break
            with lock: st["rig"]["freq"] = k * 1000; st["rig"]["mode"] = md; st["rx_at"] = time.time()
            time.sleep(0.3 if i else 0.8)
            c, v = rig.cmd("l RAWSTR")
            if c == 0:
                try: lv[k] = int(float(v.get("value", 0)))
                except ValueError: pass
            bc["scan_pos"] = i + 1
        else: done = True
        if done and lv:
            bc["scan"][band] = lv; bc["scan_at"][band] = time.time(); bc_save()
            L = bcm.scan_mark(bc[band.lower()], lv, band)
            log(f"broadcast: {band} scan done: {sum(1 for r in L if r.get('heard') is not None)} channels above the noise "
                f"({sum(1 for r in L if r.get('heard') is not None and r['call'])} of them in the station list)")
        else: log(f"broadcast: {band} scan stopped at channel {bc['scan_pos']} of {len(steps)}" + (f" ({bc['scan_why']})" if bc.get("scan_why") else ""))
    finally:
        if old[1]: rxset["bc_band"], rxset["bc_khz"] = old          # the station picked before
        elif rxset["bc_band"] == band and rxset["bc_khz"]:              # none picked: the strongest channel heard (the radio
            rxset["bc_khz"] = float(max(lv, key=lv.get)) if lv else rxset["bc_khz"]; rx_save()   # can't go back to DIG at 88 MHz)
        bc["scanning"] = None
        if st["rx"] and rxset["kind"] == "bcast" and not st["keyed"]: rx_on("bcast")
AMERICAS = ("NAm", "Am", "ENA", "WNA", "CNA", "USA", "LAm", "CAm", "Car", "SAm", "NAO", "Cub", "MEX")
def bc_list(band):
    if band == "SW":
        L = bcm.on_air(bc["sw"], datetime.datetime.now(datetime.timezone.utc), rxset["bc_lang"])
        if rxset["bc_americas"]: L = [r for r in L if any(r["target"].startswith(a) or r["target"] == a for a in AMERICAS)]
        return L
    return bcm.scan_mark(bc[band.lower()], bc["scan"].get(band) or {}, band)
def fax_live_png():
    with fax_rx.l:
        if fax_rx.state != "image" or not fax_rx.rows: return None
        rows = list(fax_rx.rows)
    return rxm.png_grey(rows, rxm.FAX_W)

# ---------------------------------------------------------------- propagation (ft897_prop.py): VOACAP for the fax stations
# Needs voacapl (optional, pi/winlink-install.sh), a place (APRS position or the Winlink grid) and this month's sunspot number
# (Pat keeps SIDC's prediction). Recomputed when the month, sunspot number or place changes (all stations take ~0.2 s).
PROP = ft897_prop.Prop(os.path.join(os.path.dirname(os.path.abspath(__file__)), "voacap-run") if a.dummy else os.path.expanduser("~/.local/state/ft897-voacap"))
def prop_loop():
    while True:
        now = datetime.datetime.now(datetime.timezone.utc)
        if not PROP.ready(): PROP.err = "VOACAP (voacapl) is not installed: pi/winlink-install.sh offers it"
        else:
            ll = my_ll(); ssn = ft897_prop.pat_ssn(now)
            if not ll: PROP.err = "no position: set the APRS position or the Winlink grid"
            elif ssn is None: PROP.err = "no sunspot number yet (Pat downloads SIDC's prediction when it starts)"
            else:
                try: PROP.refresh(rxm.FAX_STATIONS, ll, now, ssn); PROP.err = ""
                except (OSError, subprocess.SubprocessError, ValueError) as e: PROP.err = f"VOACAP did not run: {e}"
        if not a.dummy and FAXT.due():                  # the fax stations' timetables (chart names), about once a week
            n = FAXT.refresh(); log(f"weather fax: {n} of {len(fxt.FILES)} station timetables downloaded from NOAA" + (f" ({FAXT.err})" if FAXT.err else ""))
        time.sleep(3 if a.dummy else 120)
def fax_rel(name, now):
    """{kHz: reliability 0..1} predicted for a fax station at this hour ({} = no prediction)."""
    return {k: v[0] for k, v in PROP.at(name, now.hour).items()}
def prop_state():
    now = datetime.datetime.now(datetime.timezone.utc)
    if not PROP.tab: return {"ok": False, "err": PROP.err}
    return {"ok": True, "err": PROP.err, "ssn": PROP.ssn, "hour": now.hour,
            "st": {n: {f"{k:g}": [round(r * 100), round(snr), sch.on_air(n, k, now)] for k, (r, snr) in PROP.at(n, now.hour).items()} for n in PROP.tab}}

# ---------------------------------------------------------------- mode scheduler (ft897_sched.py: the timetable)
# Runs presets on a daily UTC timetable. Receive mode that is only listening (no chart coming in) is taken over at any
# time. The panels warn 10 and 5 minutes before a start (Skip there keeps the radio as it is); if nobody skips, the run
# also takes over what the operator is doing that can be put back afterwards: receive mode, PSK31 / RTTY, CW, SSTV,
# fldigi, LSB voice, APRS, someone in control or using the controls. Transmitting, Winlink, the packet terminal and outside
# apps or clients are never taken over: the slot waits (sch.GRACE_S) and is then skipped. Touching the controls during a
# scheduled run takes it over (the scheduler steps back until Resume or the next free slot). When the last run ends, the
# radio goes back to how it was before: frequency, mode and whatever mode the panel was in.
SCHED_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schedule.json")
RX_KINDS = ("fax", "navtex", "clock", "wspr")
RX_WORDS = {"fax": "weather fax receive", "navtex": "NAVTEX receive", "clock": "the radio clock", "wspr": "WSPR receive"}
SCHED_LEAD = 0 if a.dummy else 240                  # a takeover needs the warning up at least this long before the start
TP_WAIT = 300                                       # the test pattern check waits this long after the hour
# the test pattern scan: each frequency gets SETTLE s for the radio's AGC, then LISTEN s scored; passes until FOR s after
# the hour or a clear winner (a pass of 4 frequencies takes 48 s, so it is settled by about :03:50, before the :05 chart) (OK_DB, or 3 dB above the noise and 3 dB above the worst frequency)
SCAN = {"settle": 0.4, "listen": 1.5, "for": 30} if a.dummy else {"settle": 2.0, "listen": 10.0, "for": 180}
SCAN_OK_DB = 6.0
fax_meter = rxm.FaxMeter(); fax_scan = {"on": False}
sched = {"entries": [], "paused": False, "status": {}, "log": collections.deque(maxlen=200), "run": None, "prev": None,
         "resume_at": 0.0, "adopt": False, "waiting": "", "warn": None, "warned": {}}
sched_lock = threading.Lock()                       # (a leaf: nothing else is taken while it is held)
def sched_freqs():
    return {**{n: f for n, f in rxm.FAX_STATIONS}, "navtex": [f for _, f in rxm.NAVTEX_FREQS], "clock": [float(f) for f in rxm.WWV_FREQS],
            "wspr": [f for _, f in WSPR_BANDS]}
def slog(msg):
    with sched_lock: sched["log"].append(f"{time.strftime('%Y-%m-%d %H:%M', time.gmtime())}Z {msg}")
    log("schedule: " + msg)
def sched_save():
    with sched_lock:
        cut = time.strftime("%Y-%m-%dT%H:%M", time.gmtime(time.time() - 3 * 86400))
        sched["status"] = {k: v for k, v in sched["status"].items() if k.split("@")[1] >= cut}
        d = {"entries": sched["entries"], "paused": sched["paused"], "status": sched["status"], "log": list(sched["log"]), "prev": sched["prev"]}
    try:
        with open(SCHED_FILE + ".tmp", "w") as f: json.dump(d, f)
        os.replace(SCHED_FILE + ".tmp", SCHED_FILE)
    except OSError as e: log(f"schedule.json not saved: {e}")
def sched_load():
    try:
        with open(SCHED_FILE) as f: d = json.load(f)
    except (OSError, ValueError): d = None
    stations = [n for n, _ in rxm.FAX_STATIONS]; fr = sched_freqs()
    if isinstance(d, dict):
        for x in d.get("entries") or []:
            try: sched["entries"].append(sch.clean(x, stations, fr))
            except ValueError: pass
        sched["paused"] = d.get("paused") is True
        sched["status"] = {k: v for k, v in (d.get("status") or {}).items() if isinstance(v, dict) and "@" in k}
        sched["log"].extend(str(x) for x in (d.get("log") or [])[-200:])
        if isinstance(d.get("prev"), dict): sched["prev"] = d["prev"]
    elif not a.dummy: sched["entries"] = sch.defaults()             # first time: the weather fax defaults (tests add them themselves)
    if rxset["sched"]:                                               # the old weather fax schedule moves in here
        for x in rxset["sched"]:
            sched["entries"].append({"id": x["id"] or sch.new_id(), "on": x["on"], "what": "fax", "name": f"{x['station'] or 'Weather fax'}",
                                     "station": x["station"] if x["station"] in stations else rxset["fax_station"], "khz": x["khz"],
                                     "utc": x["utc"], "minutes": x["minutes"], "days": list(range(7)), "only_idle": True})
        rxset["sched"] = []; rx_save(); log("schedule: the weather fax schedule was moved into the scheduler")
    sched_save()
def rx_idle():
    """Receive mode is on but only listening: no fax chart is coming in (NAVTEX, the clock and WSPR are always idle)."""
    return st["rx"] and not (rxset["kind"] == "fax" and fax_rx.state != "wait")
def sched_hard():
    """What the scheduler never takes over, warned or not ("" = none)."""
    if st["keyed"]: return "transmitting"
    if wl_radio(): return "Winlink is running"
    if pk_running(): return "the packet terminal is running"
    if st["audio"] is not None and st.get("audio_ip") != "127.0.0.1": return "a voice or data client is connected"
    if any(v["ip"] != "127.0.0.1" for v in st["cat_clients"].values()): return "an app is on the CAT port"
    return ""
def sched_busy(warned=False):
    """Why the radio is not free for the scheduler ("" = free). Its own run doesn't count. warned: the panels warned
    ahead and nobody skipped, so what can be put back afterwards is taken over (only sched_hard() still counts)."""
    run = sched["run"]; ours = (run or {}).get("what")
    h = sched_hard()
    if h or warned: return h
    if st["owner"] and not (run and run.get("owner") == st["owner"]): return f"{label_of(st['owner'])} has control"
    if st["lsb"] or st["cw"] or st["kb"] or st["sv"] or st["fl"] or st["dv"]: return "a data mode is on"
    if st["rx"] and ours not in RX_KINDS and not rx_idle(): return "a weather fax chart is coming in"
    if ap_running() and ours != "aprs": return f"{ap_name()} is running"
    u = st["user_at"]
    if u > sched["resume_at"] and time.time() - u < 600 and not (run and u <= run["started"]): return "someone used the controls in the last 10 minutes"
    return ""
def sched_in_use():
    """What a scheduled run would stop now and put back afterwards, in words (for the warning and the log)."""
    L = []
    if st["rx"]: L.append(RX_WORDS.get(rxset["kind"], "receive mode") + (" (a chart is coming in)" if not rx_idle() else ""))
    if ap_running(): L.append(ap_name())
    for k, w in (("fl", "fldigi"), ("dv", "FreeDV"), ("kb", "PSK31 / RTTY"), ("cw", "the CW keyer"), ("sv", "SSTV"), ("lsb", "LSB voice")):
        if st[k]: L.append(w)
    return L
def sched_modes():
    """The panel's mode now, to put back after the scheduled runs."""
    carrier = vhz(st["rig"].get("freq") or 0) if st["lsb"] or st["cw"] else 0
    return {"rx": rxset["kind"] if st["rx"] else None, "aprs": aprs_on(), "fl": bool(st["fl"]), "kb": bool(st["kb"]),
            "sv": bool(st["sv"]), "cw": bool(st["cw"]), "lsb": bool(st["lsb"]), "dv": bool(st["dv"]), "carrier": carrier,
            "rxset": {k: rxset[k] for k in ("fax_station", "fax_khz", "nav_khz", "wwv_khz", "wspr_khz")}}
def sched_clear(what):
    """Stop what the operator had on, for a scheduled run of `what` (only after sched_busy said yes)."""
    if what != "aprs" and ap_running(): ap_stop("schedule")
    if st["fl"]: fl_set(False, "schedule")
    if st["lsb"]: lsb_leave(False, "schedule")
    if st["cw"]: cw_leave(False, "schedule")
    if st["kb"]: kb_set(False, "schedule")
    if st["dv"]: dv_set(False, "schedule")
    if st["sv"]: sv_set(False, "schedule")
    if st["rx"]:
        fax_rx.stop("schedule")
        if what == "aprs": rx_set(False, "schedule")
def sched_taken(run):
    """Why the scheduler's own run is no longer its own ("" = still its own)."""
    if st["user_at"] > run["started"] + 1 and st["user_at"] > sched["resume_at"]: return "the controls were used"
    if run["what"] in RX_KINDS and not (st["rx"] and rxset["kind"] == run["what"]): return "the receive mode was left"
    if run["what"] == "aprs" and not aprs_on(): return "APRS was stopped"
    b = sched_busy()
    return "" if not b or b == "transmitting" else b
def sched_hz(e): return apset["hf_freq" if apset["link"] == "vara-hf" else "freq"] if e["what"] == "aprs" else int((e.get("khz") if e.get("khz") != "auto" else 0) or 0) * 1000
def ctl_call(): return (apset["call"] or "").split("-")[0]       # the control operator's call sign (the station's, without SSID)
def sched_run_ok(e):
    """-> (why the entry may not run or "", how it runs: "" / "remote control" / "operator override")."""
    why, how = sch.control_check(e, sched_hz(e))
    if why or not sch.needs_ack(e, sched_hz(e)): return why, how
    a = e.get("ack") or {}
    if not a.get("call"): return "the control operator has not confirmed this entry: edit and save it again", how
    if a["call"] != ctl_call(): return f"confirmed by {a['call']}, but the station's call sign is now {ctl_call() or 'not set'}: edit and save it again", how
    return "", how
def sched_start(e, s, now, back=False):
    k = sch.key(e, s); why, how = sched_run_ok(e)
    if why:
        with sched_lock: sched["status"][k] = {"state": "refused", "note": why}
        slog(f"{e['name']}: not started: {why}"); return False
    took = sched_in_use() if not back else []
    sched_clear(e["what"])
    if e["what"] in RX_KINDS:
        if e["what"] == "fax":
            rxset["fax_station"] = e["station"]; known = FAXLOG.record(e["station"], now.hour)
            rxset["fax_khz"], picked = sch.fax_pick(e, now, fax_rel(e["station"], now), known)
            kn = known.get(rxset["fax_khz"])
            picked = (f"auto: it has done best at this hour, {kn[0]} % clean over {kn[1]} tries" if picked == "learned" and kn
                      else "auto: predicted best" + (" (the others tried here have given little)" if any(v[1] >= sch.LEARN_TRIES for v in known.values()) else "")
                      if picked == "predicted" else f"auto: {picked}" if picked else "")
        elif e["what"] == "navtex": rxset["nav_khz"] = e["khz"]
        elif e["what"] == "clock": rxset["wwv_khz"] = e["khz"]
        elif e["what"] == "wspr": rxset["wspr_khz"] = e["khz"]
        c, err = rx_on(e["what"])
    else: c, err = ap_start("127.0.0.1")
    if c:
        with sched_lock: sched["status"][k] = {"state": "skipped", "note": err}
        slog(f"{e['name']}: could not start: {err}"); return False
    late = int((now - s).total_seconds() // 60)
    where = f" on {rxset['fax_khz'] if e['what'] == 'fax' else e.get('khz') or apset['freq'] / 1000:g} kHz" + (f" ({picked})" if e["what"] == "fax" and picked else "")
    note = "back" if back else f"started {late} min late" if late >= 1 else ""
    with sched_lock:
        tp = sch.tp_due(s) if e["what"] == "fax" and not back else None
        if e["what"] == "fax" and sched.pop("tp_test", False): tp = datetime.datetime.now(datetime.timezone.utc)    # (test mode only)
        if e["what"] == "fax": fax_rx.tone_best(True)          # (the run's own start-tone readings, logged at its end)
        sched["run"] = {"key": k, "id": e["id"], "what": e["what"], "name": e["name"], "started": time.time(), "fax_n0": fax_n[0], "auto": e.get("khz") == "auto", "end": sch.end_of(e, s).timestamp(),
                        "owner": st["owner"], "tp_at": tp.timestamp() if tp else None, "scan": e["what"] == "fax" and e.get("scan") is not False}
        sched["status"][k] = {"state": "running", "note": note}; sched["waiting"] = ""
    if how: how = how + (f" by {e['ack']['call']}" if how == "operator override" else f", control operator {e['ack']['call']}")
    slog(f"{e['name']}: {'back' if back else 'started'}{where}" + (f" ({note})" if note and not back else "") + (f" [{how}]" if how else "")
         + (f"; took over {', '.join(took)} (put back afterwards)" if took else ""))
    return True
def fax_tune(khz):
    """Weather fax receive onto another of the station's frequencies (the dial 1.9 kHz lower)."""
    rxset["fax_khz"] = khz; d = rx_dial(); rig.cmd(f"F {d}")
    with lock: st["rig"]["freq"] = d
def sched_scan(key, name, station, home):
    """At the test pattern: listen on each of the station's frequencies on the air now (it sends the same on all of them),
    score the fax signal on each from the audio, and stay on the best for the chart. Logged once. Stops if the run is no
    longer the scheduler's own (taken over, paused, over)."""
    def ours(): return (sched["run"] or {}).get("key") == key and st["rx"] and rxset["kind"] == "fax" and not st["keyed"]
    now = datetime.datetime.now(datetime.timezone.utc)
    fr = [k for k in dict(rxm.FAX_STATIONS).get(station, []) if sch.on_air(station, k, now)] or [home]
    fr = [home] + [k for k in fr if k != home] if home in fr else fr
    res = {}; end = time.time() + SCAN["for"]; pick = None
    fax_rx.stop("scan"); fax_scan["on"] = True
    try:
        while True:
            for k in fr:
                if not ours(): return
                fax_tune(k); time.sleep(SCAN["settle"]); fax_meter.reset(); time.sleep(SCAN["listen"])
                v = fax_meter.score()
                if v is not None and (res.get(k) is None or v > res[k]): res[k] = v
                elif k not in res: res[k] = v
            pick = sch.scan_pick(res, SCAN_OK_DB)
            if pick or time.time() >= end: break
        if not ours(): return
        fax_tune(pick or home)
    finally:
        fax_rx.stop("scan"); fax_scan["on"] = False
    hdr = ", ".join(f"{k:g} kHz {'-' if v is None else f'{v:.0f} dB'}" for k, v in res.items())
    if pick: slog(f"{name}: test pattern scan: {hdr}: staying on {pick:g} kHz, {station} is reaching you there")
    else: slog(f"{name}: test pattern scan: {hdr}: nothing above the noise, back on {home:g} kHz ({station} may not be on the air, or isn't reaching you)")
def sched_tp(run):
    """A fax run that starts just before the hour listens for the test pattern there: logged once, a start tone heard or
    not, with the frequency and S-meter, so the log shows whether the station is reaching you on that frequency."""
    at = run.get("tp_at")
    if run["what"] != "fax" or not at or run.get("tp_said"): return
    if run.get("scan"):                                 # scan the frequencies instead (it logs what it found)
        if time.time() >= at:
            with sched_lock: run["tp_said"] = True
            threading.Thread(target=sched_scan, args=(run["key"], run["name"], rxset["fax_station"], rxset["fax_khz"]), daemon=True).start()
        return
    heard = fax_rx.state != "wait"; now = time.time()
    if not heard and now < at + (5 if a.dummy else TP_WAIT): return
    with sched_lock: run["tp_said"] = True
    s = st["rig"].get("smeter"); sl = "" if not isinstance(s, int) or not 0 <= s <= 15 else f", S{s}" if s <= 9 else f", S9+{(s - 9) * 10}"
    k = rxset["fax_khz"]; t0 = time.strftime("%H:%M", time.gmtime(at)); t1 = time.strftime("%H:%M:%S", time.gmtime(now))
    if heard: slog(f"{run['name']}: test pattern check: a start tone heard at {t1}Z on {k:g} kHz{sl}: {rxset['fax_station']} is reaching you")
    else: slog(f"{run['name']}: test pattern check: no start tone from {t0}Z to {t1}Z on {k:g} kHz{sl}: {rxset['fax_station']} "
               f"may not be reaching you on this frequency (or sent no test pattern); {fax_rx.tone_words()}")
def sched_stop(run):
    if run["what"] in RX_KINDS: fax_rx.stop("schedule"); rx_set(False, "schedule")
    elif run["what"] == "aprs": ap_stop("schedule")
def sched_restore():
    """After the last run: the radio back as it was (frequency, mode) and the panel's mode on again. -> what came back."""
    p = sched["prev"]; sched["prev"] = None
    if not p: return ""
    m = p.get("modes") or {}
    for k, v in (m.get("rxset") or {}).items():
        if k in rxset: rxset[k] = v
    rx_save()                                  # (the run's station may have been saved meanwhile, with a clock correction)
    if p.get("freq") and p.get("mode"):
        for c in (f"M {p['mode']} 0", f"F {p['freq']}"): rig.cmd(c)
    if m.get("aprs"): c, err = ap_start("127.0.0.1"); w = "APRS"
    elif m.get("rx"): c, err = rx_on(m["rx"]); rx_save(); w = RX_WORDS.get(m["rx"], "receive mode")
    elif m.get("fl"): c, err = fl_on(); w = "fldigi"
    elif m.get("kb"): c, err = kb_on(); w = "PSK31 / RTTY"
    elif m.get("dv"): c, err = dv_on(); w = "FreeDV"
    elif m.get("sv"): c, err = sv_on(); w = "SSTV"
    elif m.get("cw"): c, err = cw_on(m.get("carrier") or None); w = "the CW keyer"
    elif m.get("lsb"): c, err = lsb_on(m.get("carrier") or None); w = "LSB voice"
    else: return ""
    if c: slog(f"{w} could not be put back: {err}"); return ""
    return w
def sched_adopt(e, s):
    """After Resume: what is running already is what this slot wants -> the scheduler's own again, without a restart."""
    if e["what"] == "aprs" and ap_running() or e["what"] in RX_KINDS and st["rx"] and rxset["kind"] == e["what"]:
        with sched_lock:
            sched["run"] = {"key": sch.key(e, s), "id": e["id"], "what": e["what"], "name": e["name"], "started": time.time(), "end": sch.end_of(e, s).timestamp()}
            sched["status"][sch.key(e, s)] = {"state": "running", "note": "resumed"}
        slog(f"{e['name']}: resumed (already running)"); return True
    return False
FAX_OVERRUN = 20 * 60                 # a fax run whose time is up mid-chart goes on until the chart ends: at most this (a chart's 20 min)
def sched_tick():
    now = datetime.datetime.now(datetime.timezone.utc)
    with sched_lock:
        if sched["paused"]: sched["warn"] = None; return
        entries = list(sched["entries"]); status = dict(sched["status"]); run = sched["run"]; adopt = sched["adopt"]; sched["adopt"] = False
    W = sch.upcoming(entries, now, status)                  # the warning the panels show 10 and 5 minutes ahead
    with sched_lock:
        if W:
            wk = sch.key(*W); sched["warned"].setdefault(wk, time.time())
            sched["warn"] = {"key": wk, "name": W[0]["name"], "what": W[0]["what"], "start": W[1].strftime("%Y-%m-%dT%H:%MZ"),
                             "at": W[1].timestamp(), "takes": sched_in_use(), "blocked": sched_hard()}
        else: sched["warn"] = None
        cut = time.time() - 86400; sched["warned"] = {k: v for k, v in sched["warned"].items() if v > cut}
    T = sch.target(entries, now, status)
    if run:
        why = sched_taken(run)
        if why:
            with sched_lock: sched["status"][run["key"]] = {"state": "taken", "note": why}; sched["run"] = None; sched["prev"] = None
            slog(f"{run['name']}: taken over ({why}): the radio is left as it is"); sched_save(); return
        sched_tp(run)
        if T and sch.key(*T) == run["key"]: return
        if T and T[0]["id"] == run["id"] and T[1].timestamp() <= run["end"] + 60:     # the same entry goes on (an all-day one at
            k = sch.key(*T)                                                          # midnight): carried over, not restarted
            with sched_lock:
                sched["status"][run["key"]] = {"state": "done", "note": ""}; sched["status"][k] = {"state": "running", "note": "carried on"}
                sched["run"] = dict(run, key=k, end=sch.end_of(*T).timestamp())
            sched_save(); return
        if st["keyed"]: return                                       # never in the middle of a transmission
        over = time.time() >= run["end"] - 1
        if (over and T is None and run["what"] == "fax" and fax_rx.state in ("phasing", "image")
                and time.time() < run["end"] + FAX_OVERRUN):                 # time's up with a chart coming in: let it finish
            if not run.get("overrun"):
                run["overrun"] = True; slog(f"{run['name']}: time's up, but a chart is coming in: kept on until it ends (up to {FAX_OVERRUN // 60} min)")
            return
        with sched_lock:
            sched["status"][run["key"]] = {"state": "done", "note": ""} if over else {"state": "interrupted", "note": f"for {T[0]['name']}" if T else ""}
            sched["run"] = None
        if run["what"] == "fax":
            pk = fax_rx.tone_best()[0]; slog(f"{run['name']}: {fax_rx.tone_words()}")
            err = FAXLOG.add({"k": "run", "t": round(run["started"]), "end": round(time.time()), "station": rxset["fax_station"],
                              "khz": rxset["fax_khz"], "name": run["name"], "charts": fax_n[0] - run.get("fax_n0", fax_n[0]), "tone": round(pk, 2)})
            if err: log(f"weather fax: reception log not written: {err}")
            fax_poor(run)
        sched_stop(run)
        if T is None:
            w = sched_restore(); slog(f"{run['name']}: over, the radio is back as it was" + (f" ({w} on again)" if w else "")); sched_save(); return
        slog(f"{run['name']}: {'over' if over else 'paused'}, next: {T[0]['name']}")
    if not T: return
    e, s = T; k = sch.key(e, s); stt = status.get(k, {})
    if adopt and sched_adopt(e, s): sched_save(); return
    wt = sched["warned"].get(k)                             # warned ahead and not skipped: what can be put back is taken over
    why = sched_busy(warned=wt is not None and wt <= s.timestamp() - SCHED_LEAD)
    if why:
        if stt.get("state") not in ("interrupted", "running") and (now - s).total_seconds() > min(sch.GRACE_S, e["minutes"] * 30):
            with sched_lock: sched["status"][k] = {"state": "skipped", "note": f"radio in use: {why}"}; sched["waiting"] = ""
            slog(f"{e['name']} {s:%H:%M}Z skipped: radio in use ({why})"); sched_save()
        else:
            with sched_lock: sched["waiting"] = f"{e['name']} is waiting: {why}"
        return
    fresh = sched["prev"] is None and not run           # the radio as it was before the first run (to go back to afterwards)
    if fresh:
        f = rig.cmd("f")[1]; m = rig.cmd("m")[1]
        try: hz = int(float(f.get("Frequency", 0)))
        except ValueError: hz = 0
        sched["prev"] = {"freq": hz, "mode": m.get("Mode"), "modes": sched_modes()} if hz else None
    if not sched_start(e, s, now, back=stt.get("state") == "interrupted") and fresh: sched["prev"] = None    # (nothing started: no snapshot)
    sched_save()
def sched_loop():
    while True:
        time.sleep(1 if a.dummy else 5)
        sched_tick()
def sched_op(ip, j):
    op = j.get("op"); stations = [n for n, _ in rxm.FAX_STATIONS]
    if op in ("add", "update"):
        try: e = sch.clean(j.get("entry"), stations, sched_freqs())
        except ValueError as x: return 1, str(x)
        e.pop("ack", None)                              # only set here, below
        why, how = sch.control_check(e, sched_hz(e))
        if why: return 1, why
        with sched_lock:
            L = sched["entries"]; i = next((n for n, y in enumerate(L) if y["id"] == e["id"]), None)
            if op == "update" and i is None: return 1, "no such entry"
            old = L[i] if op == "update" else {}
        if sch.needs_ack(e, sched_hz(e)):
            if not ctl_call(): return 1, "enter the station's call sign on the APRS page first: the control operator's confirmation is kept with it"
            oa = old.get("ack") or {}
            if j.get("ack") is True: e["ack"] = {"call": ctl_call(), "date": time.strftime("%Y-%m-%d", time.gmtime()), "by": label_of(ip)}
            elif oa.get("call") == ctl_call() and old.get("control") == e["control"] and old.get("override") == e["override"]: e["ack"] = oa
            else: return 1, "confirm: " + how
        with sched_lock:
            L = sched["entries"]; i = next((n for n, y in enumerate(L) if y["id"] == e["id"]), None)
            if op == "update" and i is None: return 1, "no such entry"
            if op == "add": e["id"] = sch.new_id(); L.append(e)
            else: L[i] = e
        ctl = f" [{how}, confirmed by control operator {e['ack']['call']}]" if e.get("ack") and how else ""
        slog(f"{'added' if op == 'add' else 'changed'} by {label_of(ip)}: {e['name']} {e['utc']}Z {e['minutes']} min{ctl}"); sched_save(); return 0, ""
    if op == "on":
        with sched_lock:
            for y in sched["entries"]:
                if y["id"] == j.get("id"): y["on"] = j.get("on") is True
        sched_save(); return 0, ""
    if op == "delete":
        with sched_lock: sched["entries"] = [y for y in sched["entries"] if y["id"] != j.get("id")]
        sched_save(); return 0, ""
    if op == "defaults":
        have = {sch.default_key(y) for y in sched["entries"]}
        add = [d for d in sch.defaults() if sch.default_key(d) not in have]
        with sched_lock: sched["entries"].extend(add)
        slog(f"{len(add)} default weather fax entries added by {label_of(ip)}"); sched_save(); return 0, ""
    if op == "pause":
        with sched_lock:
            sched["paused"] = True; run = sched["run"]; sched["run"] = None; sched["prev"] = None
            if run: sched["status"][run["key"]] = {"state": "taken", "note": "paused"}
        slog(f"paused by {label_of(ip)}" + (": the radio is left as it is" if run else "")); sched_save(); return 0, ""
    if op == "tp_soon" and a.dummy:                   # test mode only: the next fax run checks for a test pattern from its start
        sched["tp_test"] = True; return 0, ""
    if op == "skip":                                    # from the warning: this one run doesn't happen, the radio stays as it is
        k = str(j.get("key") or "")
        with sched_lock:
            w = sched["warn"]
            if not w or w["key"] != k: return 1, "that run has started already or is not coming up: use Pause to stop a run"
            sched["status"][k] = {"state": "skipped", "note": f"skipped by {label_of(ip)}"}; sched["warn"] = None
        slog(f"{w['name']} {w['start'][11:16]}Z skipped by {label_of(ip)} (from the warning)"); sched_save(); return 0, ""
    if op == "resume":
        now = datetime.datetime.now(datetime.timezone.utc)
        with sched_lock:
            sched["paused"] = False; sched["resume_at"] = time.time(); sched["adopt"] = True
            for k, v in list(sched["status"].items()):         # windows still open that were taken over or skipped: try them again
                y = next((e for e in sched["entries"] if e["id"] == k.split("@")[0]), None)
                if y and v.get("state") in ("taken", "skipped"):
                    s0 = datetime.datetime.strptime(k.split("@")[1], "%Y-%m-%dT%H:%M").replace(tzinfo=datetime.timezone.utc)
                    if s0 <= now < sch.end_of(y, s0): del sched["status"][k]
        slog(f"resumed by {label_of(ip)}"); sched_save(); return 0, ""
    return 1, "unknown schedule command"
def sched_state():
    now = datetime.datetime.now(datetime.timezone.utc)
    with sched_lock:
        E = list(sched["entries"]); S = dict(sched["status"]); run = dict(sched["run"]) if sched["run"] else None
        w = dict(sched["warn"]) if sched["warn"] else None
        out = {"paused": sched["paused"], "waiting": sched["waiting"], "log": list(sched["log"])[-40:],
               "warn": dict(w, secs=max(0, int(w["at"] - time.time()))) if w else None}
    tl = sch.timeline(E, now, S)
    return {**out, "entries": E, "run": run, "timeline": tl, "next": next((r for r in tl if r["state"] == "later"), None),
            "kinds": sch.KINDS, "transmits": sorted(sch.TRANSMITS), "call": ctl_call(), "freqs": {"navtex": rxm.NAVTEX_FREQS, "clock": rxm.WWV_FREQS, "wspr": WSPR_BANDS, "fax": rxm.FAX_STATIONS}}

# ---------------------------------------------------------------- HTTPS (the same panel; browsers allow the webcam only on secure pages)
TLS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tls")
def tls_context():
    """A certificate made on this Pi the first time (10 years, its own names and addresses). Browsers warn once about it."""
    import ssl
    crt, key = os.path.join(TLS_DIR, "panel.crt"), os.path.join(TLS_DIR, "panel.key")
    if not (os.path.exists(crt) and os.path.exists(key)):
        os.makedirs(TLS_DIR, mode=0o700, exist_ok=True)
        h = socket.gethostname(); ips = set()
        try: ips |= {x for x in subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=5).stdout.split() if ":" not in x}
        except (OSError, subprocess.SubprocessError): pass
        san = ",".join([f"DNS:{h}", f"DNS:{h}.local", "DNS:localhost", "IP:127.0.0.1"] + [f"IP:{x}" for x in sorted(ips)])
        r = subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3650", "-keyout", key, "-out", crt,
                            "-subj", f"/CN={h} yaesu-netradio", "-addext", f"subjectAltName={san}"], capture_output=True, text=True, timeout=120)
        if r.returncode: raise OSError("openssl: " + (r.stderr.strip().splitlines() or ["failed"])[-1])
        os.chmod(key, 0o600); log(f"HTTPS: made a certificate for {san}")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.minimum_version = ssl.TLSVersion.TLSv1_2; ctx.load_cert_chain(crt, key)
    return ctx
def tls_server():
    if not a.tls_port or not a.web_port: return time.sleep(1e9)
    try: ctx = tls_context()
    except Exception as e: log(f"HTTPS off: {e}"); return time.sleep(1e9)
    class TLSServer(ThreadingHTTPServer):
        def get_request(self):
            s, addr = self.socket.accept(); s.settimeout(10)
            return ctx.wrap_socket(s, server_side=True), addr
    try: srv = TLSServer((a.bind, a.tls_port), Web); srv.daemon_threads = True
    except OSError as e: log(f"HTTPS off: port {a.tls_port}: {e}"); return time.sleep(1e9)
    log(f"web panel also on https://{socket.gethostname()}.local:{a.tls_port}/ (for the webcam)")
    srv.serve_forever()

def tx_block():
    """Asked before the radio is keyed, on every path: why transmitting is not allowed now ("" = go ahead). Reads the
    frequency from the radio, as its dial may have been turned. With split on, the other VFO is the one that transmits."""
    with lock: st["tx_hz"] = 0
    if st["rx"]: return "the radio is in the receive-only mode (weather fax, NAVTEX, clock, WSPR, broadcast radio): choose another mode to transmit"
    if not cfg["tx"]: return acc.reason(1)
    if st["stuck"]: return "the radio did not go back to receive after the last transmission"
    if st["cat_dead"] or not alive(): return "the radio is not answering"
    if radio.check(): return radio.check()
    try: hz = int(float(rig.cmd("f")[1].get("Frequency", 0)))
    except ValueError: hz = 0
    m = rig.cmd("m")[1].get("Mode")
    if st["lsb"]:
        if m != "PKTUSB":
            lsb_set(False, f"the radio is in {m}"); return "the radio's mode was changed: LSB voice is off now, press its button again"
        hz = vhz(hz); m = "DLSB"
    elif st["cw"]:
        if m != "PKTUSB":
            cw_set(0, f"the radio is in {m}"); return "the radio's mode was changed: the CW keyer is off now, press its button again"
        hz = vhz(hz); m = "DCW"
    elif st["kb"]:
        if m != "PKTUSB":
            kb_set(False, f"the radio is in {m}"); return "the radio's mode was changed: PSK31 / RTTY is off now, press its button again"
        m = "DKB"
    elif st["sv"]:
        if m != "PKTUSB":
            sv_set(False, f"the radio is in {m}"); return "the radio's mode was changed: SSTV is off now, press its button again"
        m = "DSV"
    elif st["fl"]:
        if m != "PKTUSB":
            fl_set(False, f"the radio is in {m}"); return "the radio's mode was changed: fldigi is off now, press its button again"
        m = "DFL"
    elif st["dv"]:
        if m != "PKTUSB":
            dv_set(False, f"the radio is in {m}"); return "the radio's mode was changed: FreeDV is off now, press its button again"
        m = "DDV"
    if acc.mode_reason(m): return acc.mode_reason(m)
    with lock: st["tx_mode_why"] = ""
    c, v = rig.cmd("s")
    if c == 0 and v.get("Split") == "1":
        if st["lsb"] or st["cw"] or st["kb"] or st["sv"] or st["fl"] or st["dv"]: return "switch split off: LSB voice, the CW keyer, PSK31 / RTTY, SSTV, fldigi and FreeDV can't use it"
        tx = v.get("TX VFO"); cur = rig.cmd("v")[1].get("VFO")
        if hz and cur: st["vfo_freq"][cur] = hz
        if cur == tx: pass
        else:
            if KNOWN and RADIO.key == "ft891": st["vfo_freq"][tx] = radio.tx_vfo_hz()
            hz = st["vfo_freq"].get(tx, 0)
            if not hz and acc.reason(0): return f"split is on and the frequency of {tx} is not known yet: select it once"
    tx = hz
    if RADIO.caps["reports"] and not a.dummy: rpt_read()
    if st["rpt"]["shift"] in ("+", "-") and not st["lsb"] and not st["cw"]:
        tx = tx_freq(hz, m)
    why = tx_reason(tx)
    if why and tx != hz: why = f"the repeater shift would transmit on {acc.mhz(tx)}: {why}"
    if not why:
        with lock: st["tx_hz"] = tx
    return why

def watchdog():
    while True:
        time.sleep(0.1)
        why = None
        with lock:
            if st["keyed"]:
                now = time.time(); keyed_for = now - st["key_ts"]
                if keyed_for > cfg["tx_timeout"]:
                    why = f"keyed for more than {cfg['tx_timeout']} s"
                elif st["tx_hz"] and tx_reason(st["tx_hz"]): why = tx_reason(st["tx_hz"])      # locked meanwhile
                elif st.get("tx_mode_why"): why = st["tx_mode_why"]                              # mode changed on the radio itself
                elif not a.no_audio_check and not cw_mine() and not kb_mine() and not sv_mine() and not wf_mine():   # (the CW keyer, PSK31 / RTTY, SSTV and the waterfall ID make their own audio)
                    if st["audio"] is None and keyed_for > a.stall:
                        why = "no laptop audio link (start ft897-audio.py on the laptop)"
                    elif st["audio"] is not None and now - max(st["last_audio"], st["key_ts"]) > a.stall:
                        why = f"no transmit audio from the laptop for {a.stall:.1f} s"
                if not why and (st["keyed_by"] or "").startswith("web:") and now - st["web_ptt_seen"] > 1.0:
                    why = "the web panel's PTT button stopped (browser closed or Wi-Fi drop)"
            if st["owner"] and time.time() - st["owner_seen"] > cfg["owner_timeout"]:
                log(f"control released: {st['owner_name']} not heard from for {cfg['owner_timeout']} s")
                st["owner"] = st["owner_name"] = None
        if why: st["safety"] = {"why": why, "at": time.time()}; safety_unkey(why)
        request_step()

# ---------------------------------------------------------------- CAT watch: missed answers and a dial that moves by itself
# rigctld closes and reopens the serial port after a missed answer (RPRT -5, -6). Both are only logged: they are what one
# needs to find out why a radio was somewhere else in the morning.
MISS = {-5: "no answer from the radio", -6: "serial port error", -8: "garbled answer"}
watch = {"l": threading.Lock(), "miss_at": 0.0, "missed": 0, "dial": 0, "dial_log": 0.0, "moved_at": 0.0, "moving": False}
def cat_miss(code, cmd, who, waited=0.0):
    if code not in MISS and not waited: return
    now = time.time()
    with watch["l"]:
        watch["missed"] += 1
        if now - watch["miss_at"] < 10: return             # an outage: one line every 10 s, with the count
        n = watch["missed"]; watch["missed"] = 0; watch["miss_at"] = now
    tx = "transmitting now" if st["keyed"] else f"last transmission ended {now - st['unkey_at']:.0f} s ago" if st["unkey_at"] else "no transmission yet"
    what = f"gave up after {waited:.1f} s without an answer" if waited else MISS[code]
    log(f"CAT: {what} to {cmd[:40]!r} for {who} ({n} since the last such line; {tx})")
def dial_moving():
    """Called before a command that changes the dial: what the radio shows next is no surprise."""
    watch["moved_at"] = time.time(); watch["moving"] = True
def dial_seen(hz):
    """Every frequency read from the radio, by the panel or an app."""
    now = time.time()
    if st["keyed"] or now - st["unkey_at"] < 1: return     # (with split or a repeater shift it shows the transmit frequency then)
    with watch["l"]:
        was = watch["dial"]; ours = watch["moving"] or now - watch["moved_at"] < 3; watch["moving"] = False
        if hz < 30_000 or hz == was: return
        if not was or ours: watch["dial"] = hz; return
        if now - watch["dial_log"] < 10: return            # someone turns the dial: one line every 10 s
        watch["dial"] = hz; watch["dial_log"] = now
    log(f"the dial changed from {was / 1e6:.5f} to {hz / 1e6:.5f} MHz, not by a command through the bridge (turned or pressed at the radio, or a fault)")

# Work that needs the radio on its other VFO for a moment holds this; everything else waits at pass_gate(), except un-keying.
vfo_gate = threading.RLock()
def pass_gate():
    with vfo_gate: pass
def split_tx(hz=None, md=None):
    """Frequency and / or mode of the VFO that transmits in split, which the radio can only set by going there and back."""
    with vfo_gate:
        time.sleep(0.25)                                   # let a command that is under way finish
        if st["keyed"]: return -9
        c, v = rig.cmd("s")
        if c: return c
        if v["Split"] != "1": return -9
        tx = v["TX VFO"]; home = radio.other(tx); dial_moving(); c = radio.set_vfo(tx)
        if not c:
            if md: c = rig.cmd(f"M {md} 0")[0]
            if hz and not c:
                c = rig.cmd(f"F {hz}")[0]
                if not c: st["vfo_freq"][tx] = hz
        for _ in range(5):                                 # back, whatever happened
            dial_moving(); b = radio.set_vfo(home)
            if not b: break
            time.sleep(0.5)
        if b: log(f"CAT: could not return to {home} after setting the split frequency: check the radio's display")
        return c or b
VFO_CMDS = {"V": "V", "\\set_vfo": "V", "v": "v", "\\get_vfo": "v", "S": "S", "\\set_split_vfo": "S", "s": "s", "\\get_split_vfo": "s", "I": "I", "\\set_split_freq": "I",
            "i": "i", "\\get_split_freq": "i", "X": "X", "\\set_split_mode": "X", "x": "x", "\\get_split_mode": "x", "K": "K", "\\set_split_freq_mode": "K", "k": "k", "\\get_split_freq_mode": "k"}
VFO_NAMES = {"V": "set_vfo", "v": "get_vfo", "S": "set_split_vfo", "s": "get_split_vfo", "I": "set_split_freq", "i": "get_split_freq", "X": "set_split_mode", "x": "get_split_mode",
             "K": "set_split_freq_mode", "k": "get_split_freq_mode"}
def vfo_answer(text):
    """An app's VFO or split command on the FT-897, answered by the bridge instead of Hamlib. None = not one of those."""
    s = text.strip(); ext = s[:1] if s[:1] in "+;|," else ""; t = s.lstrip("+;|,").split(); k = VFO_CMDS.get(t[0]) if t else None
    if not k or not KNOWN or RADIO.key != "ft897d": return None
    arg = t[1:]; vals = []; c = 0
    try:
        if st["keyed"] and k in "VSIXK": c = -9
        elif k == "V" and arg[:1] == ["currVFO"]: pass
        elif k in "VS": c = rig.cmd(" ".join([k, *arg]))[0]
        elif k in "vs": c, v = rig.cmd(k); vals = list(v.items())
        elif k == "I": c = split_tx(hz=int(float(arg[-1])))
        elif k == "X": c = split_tx(md=re.fullmatch(r"[A-Z]+", arg[0])[0])
        elif k == "K": c = split_tx(hz=int(float(arg[0])), md=re.fullmatch(r"[A-Z]+", arg[1])[0])
        else:
            c, v = rig.cmd("s"); hz = st["vfo_freq"].get(v.get("TX VFO"), 0)
            if not c and v["Split"] != "1": c, w = rig.cmd("f"); hz = int(float(w.get("Frequency", 0)))
            if not c and k in "ik": c = 0 if hz else -9; vals.append(("TX Frequency", str(hz)))       # (known once the bridge or the panel has seen that VFO)
            if not c and k in "xk": c, w = rig.cmd("m"); vals += [("TX Mode", w.get("Mode", "")), ("TX Passband", w.get("Passband", "0"))]
    except (ValueError, IndexError, TypeError, KeyError): c = -1
    if c: vals = []
    if not ext: return "".join(v + "\n" for _, v in vals) if vals else f"RPRT {c}\n"
    sep = "\n" if ext == "+" else ext
    return sep.join([f"{VFO_NAMES[k]}: {' '.join(arg)}".rstrip() if arg else VFO_NAMES[k] + ":", *(f"{a_}: {b_}" for a_, b_ in vals), f"RPRT {c}"]) + "\n"

# ---------------------------------------------------------------- CAT proxy (Hamlib rigctld protocol)
def ptt_value(line):
    """'T 1', 'T VFOA 1', '\\set_ptt 1', '+\\set_ptt VFOA 0' -> True/False; anything else -> None"""
    s = line.strip()
    if s[:1] in "+;|,": s = s[1:]
    t = s.split()
    if len(t) >= 2 and t[0] in ("T", "\\set_ptt", "set_ptt"):
        try: return int(t[-1]) != 0
        except ValueError: return None
    return None

def cat_refuse(text):
    """Lines from CAT apps that never reach the radio: raw CAT bytes (would get round the transmit locks, and can write the
    radio's EEPROM), and a PTT command hidden behind another one on the same line or cut off before its value."""
    t = text.strip().lstrip("+;|,").split()
    if not t: return False
    if len(t[0]) > 1 and not t[0].startswith("\\"): return True      # rigctld would read it as several one-letter commands
    if t[0] in ("w", "W", "\\send_cmd", "send_cmd", "\\send_cmd_rx", "send_cmd_rx"): return True
    ptt = ("T", "\\set_ptt", "set_ptt")
    if t[0] in ptt: return ptt_value(text) is None or len(t) > 3
    return any(x.lstrip("+;|,") in ptt for x in t[1:])

def tok0(text):
    t = text.strip().lstrip("+;|,").split(); return t[0] if t else ""

HTTP = re.compile(rb"^(GET|POST|PUT|HEAD|OPTIONS|DELETE|PATCH|CONNECT|TRACE|PRI) \S+ HTTP/|^Host:", re.I)

def drain_tx(limit=1.5):
    """On PTT off: wait until the app's last transmit audio has been played to the radio, so the end of a
    transmission is not cut off. The laptop sends silence (zeros) once the app stops, so: wait until no sound has
    arrived for 0.1 s and none is left in the queue, then for the sound card's buffer (0.1 s)."""
    t0 = time.time()
    with lock: st["draining"] = True
    try:
        while time.time() - t0 < limit:
            with lock:
                done = time.time() - st["last_sound"] > 0.1 and not any(st["txq"])
            if done: break
            time.sleep(0.01)
        time.sleep(0.1)
    finally:
        with lock: st["draining"] = False
    if a.verbose: log(f"PTT off held {time.time() - t0:.2f} s for the last transmit audio")

def unkey_wait(name, start=0.5, limit=3.0):
    """Before another program's frequency or mode command: the transmission is held a little for its last audio (drain_tx), and the
    radio refuses both while it transmits. A program that watches the modem (OpenQTC) sees its PTT OFF first and retunes in that
    moment, so wait for the un-key. A transmission that isn't ending within `start` seconds is left alone: the radio answers for itself."""
    with lock:
        if not st["keyed"] or st["keyed_by"] == name: return
        ts = st["key_ts"]
    t0 = time.time(); ending = False
    while time.time() - t0 < (limit if ending else start):
        with lock:
            if not st["keyed"] or st["key_ts"] != ts: break
            ending = ending or st["draining"]
        time.sleep(0.01)
    else: return
    time.sleep(0.1)                                    # (the un-key itself on the CAT line)
    if a.verbose: log(f"{name}: waited {time.time() - t0:.2f} s for the radio to un-key")

def cat_client(c, addr):
    name = f"{addr[0]}:{addr[1]}"; ip = ip_of(addr)
    if not allowed(ip):
        if a.verbose: log(f"CAT client {name} refused: {why_not()}")
        c.close(); return
    try: up = socket.create_connection(("127.0.0.1", a.rigctld_port), timeout=5)
    except OSError as e:
        log(f"CAT client {name} refused: rigctld not running ({e})"); c.close(); return
    up.settimeout(None); c.settimeout(None)
    for s in (c, up): s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    if a.verbose: log(f"CAT client {name} connected")
    with lock: st["cat_clients"][name] = {"sock": c, "up": up, "ip": ip, "since": time.time()}
    done = threading.Event()
    pending = []                                       # PTT-on commands waiting for rigctld's answer
    asked = {"cmd": "", "at": 0.0}                     # the last command passed on, until something comes back

    def downstream():                                  # rigctld -> app
        tail = b""
        try:
            while True:
                d = up.recv(65536)
                if not d: break
                q = asked["cmd"]; asked["cmd"] = ""
                if q:
                    m_ = re.search(rb"RPRT (-\d+)", d)
                    if m_: cat_miss(int(m_[1]), q, name)
                    elif tok0(q) in ("f", "\\get_freq"):
                        m_ = re.search(rb"(?:^|Frequency: )(\d+)", d)
                        if m_: dial_seen(int(m_[1]))
                if pending:
                    tail = (tail + d)[-256:]
                    i = tail.find(b"RPRT ")
                    if i >= 0 and b"\n" in tail[i:]:
                        code = tail[i + 5:].split(b"\n")[0].strip(); tail = b""; pending.clear()
                        if code != b"0":
                            log(f"rigctld refused PTT on for {name} (RPRT {code.decode()}): radio not keyed")
                            set_keyed(False, None)
                c.sendall(d)
        except OSError: pass
        done.set()
        for s in (c, up):
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass
    threading.Thread(target=downstream, daemon=True).start()

    buf = b""
    try:
        while not done.is_set():
            d = c.recv(65536)
            if not d: break
            seen(ip)
            buf += d
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                if HTTP.match(line):                           # a web page trying to reach the CAT port
                    log(f"CAT client {name} closed: that was a web browser"); raise OSError("http")
                text = line.decode(errors="replace").replace("\r", "")
                v = ptt_value(text)
                if text.strip() == "f" and ip == "127.0.0.1" and (st["tuned"] or st["rig"].get("freq")) and (wl_running() or ap_vara() and ap["link"] == "vara-fm"):
                    # xara (for Winlink, or VARA FM) asks about once a second, to relearn the hiss after a retune: answered from the
                    # frequency the bridge last set or read, so the radio's CAT line stays quiet (CAT data ticks into the audio)
                    c.sendall(f"{st['tuned'] or st['rig']['freq']}\n".encode()); continue
                if cat_refuse(text):
                    log(f"CAT client {name}: refused {text.strip()[:60]!r}"); c.sendall(b"RPRT -11\n"); continue
                if ip == "127.0.0.1" and (ap_running() or wl_dw_running() or pk_running()) and tok0(text) in ("V", "\\set_vfo"):
                    # Dire Wolf's Hamlib flips VFO A/B at start to read both frequencies; on the FT-897 that is a swap, which can leave the
                    # radio on the other VFO. Dire Wolf only needs PTT: say yes and leave the radio alone.
                    v2 = text.strip().split()[-1] if len(text.split()) > 1 else ""
                    c.sendall((f"set_vfo: {v2}\n".encode() if text.strip()[:1] in "+;|," else b"") + b"RPRT 0\n"); continue
                if RADIO.key == "ft891" and not a.dummy and re.fullmatch(r"[+;|,]?(S|\\set_split_vfo)( currVFO| VFO[AB])? 0( \w+)?", text.strip()):      # Hamlib 4.5.5 can't: RPRT -12
                    ok = radio.line("S 0 VFOA")[0] == 0
                    c.sendall((b"set_split_vfo: 0 VFOA\n" if text.strip()[:1] in "+;|," else b"") + (b"RPRT 0\n" if ok else b"RPRT -9\n")); continue
                if st["fl"] and ip == "127.0.0.1":            # fldigi's Hamlib: it follows the panel's dial and mode, never retunes the radio
                    if tok0(text) in ("F", "M", "V", "S", "I", "X", "G", "\\set_freq", "\\set_mode", "\\set_vfo", "\\set_split_vfo", "\\set_split_freq", "\\set_split_mode", "\\vfo_op"):
                        ext = text.strip()[:1] in "+;|,"
                        c.sendall((text.strip()[1:].split()[0].lstrip("\\").encode() + b":\n" if ext else b"") + b"RPRT 0\n"); continue
                    if v is False and not (st["keyed"] and st["keyed_by"] == name):     # its PTT off at start-up / abort must not
                        c.sendall((b"set_ptt: 0\n" if text.strip()[:1] in "+;|," else b"") + b"RPRT 0\n"); continue   # un-key another app
                    m_ = re.fullmatch(r"([+;|,]?)(T|\\set_ptt)((?: \w+)?) ([23])", text.strip())
                    if m_: text = f"{m_.group(1)}{m_.group(2)}{m_.group(3)} 1"; line = text.encode()      # PTT on mic / data -> plain PTT
                if tok0(text) in ("F", "M", "\\set_freq", "\\set_mode") and len(text.split()) > 1: unkey_wait(name)
                if st.get("svl") and tok0(text) in ("F", "\\set_freq"):
                    if st["keyed"]: c.sendall(b"RPRT -9\n"); continue
                    sv_set(False, f"{name} tunes the radio")
                if (st["lsb"] or st["cw"]) and tok0(text) in ("F", "M", "V", "S", "I", "X", "G", "\\set_freq", "\\set_mode", "\\set_vfo", "\\set_split_vfo", "\\set_split_freq", "\\set_split_mode", "\\vfo_op"):
                    if st["keyed"]: c.sendall(b"RPRT -9\n"); continue
                    lsb_set(False, f"{name} sets the radio"); cw_set(0, f"{name} sets the radio")
                if st["kb"] and tok0(text) in ("M", "\\set_mode"): kb_set(False, f"{name} sets the mode")
                if st["dv"] and tok0(text) in ("M", "\\set_mode"): dv_set(False, f"{name} sets the mode")
                if st["sv"] and tok0(text) in ("M", "\\set_mode"): sv_set(False, f"{name} sets the mode")
                if st["rx"] and tok0(text) in ("M", "\\set_mode"): rx_set(False, f"{name} sets the mode")
                elif st["rx"] and ip != "127.0.0.1" and tok0(text) in ("F", "\\set_freq"):      # a program on another computer (WSJT-X)
                    rx_set(False, f"{name} tunes the radio")    # has taken over: in receive the mode reads DIG already, so it never sets one
                if st["fl"] and ip != "127.0.0.1" and tok0(text) in ("M", "\\set_mode"): fl_set(False, f"{name} sets the mode")          # an app such as WSJT-X has taken over
                if v is True and not (st["keyed"] and st["keyed_by"] == name):
                    why = f"already keyed by {st['keyed_by']}" if st["keyed"] else tx_block()
                    if why:
                        log(f"PTT on refused for {name}: {why}"); st["safety"] = {"why": why, "at": time.time()}
                        c.sendall((b"set_ptt: 1\n" if text.strip()[:1] in "+;|," else b"") + b"RPRT -9\n"); continue
                if v is True:
                    if not st["rig_ok"]: log("PTT on while the radio is not answering CAT")
                    set_keyed(True, name)                       # before forwarding: TX audio is accepted at once
                    pending.append(1)
                elif v is False and st["keyed"]:
                    drain_tx()                                  # let the last TX audio reach the radio first
                    dv_end()                                    # RADE: its end-of-over frame
                tok = text.strip().lstrip("+;|,").split()
                if tok and tok[0] in ("F", "\\set_freq") and tok[-1].split(".")[0].isdigit(): st["tuned"] = int(tok[-1].split(".")[0])
                if a.verbose and tok and tok[0] in ("F", "\\set_freq") and tok[-1].split(".")[0].isdigit():
                    f = tok[-1].split(".")[0]
                    if f != st["freq"]: st["freq"] = f; log(f"{name} set frequency {int(f) / 1e6:.4f} MHz")
                if len(tok) > 1 and tok[-1] in ("VFOA", "VFOB") and tok[0] in ("S", "\\set_split_vfo"): st["tx_vfo"] = tok[-1]
                if len(tok) > 1 and tok[0] in ("I", "\\set_split_freq") and tok[-1].split(".")[0].isdigit():
                    st["vfo_freq"][st.get("tx_vfo", "VFOB")] = int(tok[-1].split(".")[0])
                if st["keyed"] and len(tok) > 1 and tok[0] in ("M", "\\set_mode") and acc.mode_reason(tok[1]):
                    log(f"{name}: mode refused while transmitting: {acc.mode_reason(tok[1])}"); c.sendall(b"RPRT -9\n"); continue
                if st["keyed"] and len(tok) > 1 and tok[0] in ("F", "\\set_freq") and tok[-1].split(".")[0].isdigit():
                    why = acc.reason(int(tok[-1].split(".")[0]))      # moving while transmitting: not into a locked band
                    if why: log(f"{name}: frequency refused while transmitting: {why}"); c.sendall(b"RPRT -9\n"); continue
                    if not st["rig"].get("split"): st["tx_hz"] = int(tok[-1].split(".")[0])
                if v is not False: pass_gate()
                ans = vfo_answer(text)
                if ans is not None: c.sendall(ans.encode()); continue
                rpt_track(text)                                 # (an app that sets shift or tones itself)
                if tok0(text) in ("F", "\\set_freq", "G", "\\vfo_op", "E", "\\set_mem"): dial_moving()
                asked["cmd"] = text.strip(); asked["at"] = time.time()
                up.sendall(line + b"\n")
                if v is False: set_keyed(False, name)
    except OSError: pass
    if asked["cmd"] and not done.is_set() and time.time() - asked["at"] > 0.5: cat_miss(0, asked["cmd"], name, time.time() - asked["at"])
    done.set()
    for s in (c, up):
        try: s.shutdown(socket.SHUT_RDWR)                   # (close() alone leaves it open while downstream() waits in recv: one thread, here and in rigctld, for good)
        except OSError: pass
        try: s.close()
        except OSError: pass
    if a.verbose: log(f"CAT client {name} disconnected")
    with lock: st["cat_clients"].pop(name, None)
    with lock: mine = st["keyed"] and st["keyed_by"] == name
    if mine: safety_unkey(f"the app that keyed the radio ({name}) disconnected")

def cat_server():
    srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((a.bind, a.cat_port)); srv.listen(8)
    log(f"CAT (Hamlib NET rigctl) on TCP {a.cat_port}")
    while True:
        c, addr = srv.accept()
        threading.Thread(target=cat_client, args=(c, addr), daemon=True).start()

# ---------------------------------------------------------------- audio
def alsa(cmd_name, dev, buffer_us):
    return [cmd_name, "-q", "-D", dev, "-f", "S16_LE", "-c", "1", "-r", str(a.rate), "-t", "raw",
            f"--buffer-time={buffer_us}", f"--period-time={FRAME_MS * 1000}"]

def wait_card():
    warned = False
    while True:
        dev = find_card()
        if dev: return dev
        if not warned: log("waiting for the Digirig sound card to appear..."); warned = True
        time.sleep(2)

tap_clean = TickClean()
taps = {}                                      # queue -> True = full 48 kHz, False = 8 kHz; viewers of the panel's waterfall
TAP_MAX = 6

def tap_feed(kind, frame):
    """Copies a 20 ms audio frame to the waterfall viewers (GET /api/audio). Never blocks: a slow viewer loses frames."""
    low = None
    for q, full in list(taps.items()):
        if full: d = frame
        else:
            if low is None:
                if RADIO.ticks and kind == b"R" and len(frame) == FRAME: frame = tap_clean.process(frame)         # (the full-rate feed stays raw)
                s = array.array("h", frame); k = max(1, a.rate // 8000)
                low = array.array("h", [sum(s[i:i + k]) // k for i in range(0, len(s) - k + 1, k)]).tobytes()
            d = low
        try: q.put_nowait(kind + struct.pack(">H", len(d)) + d)
        except queue.Full: pass

def set_levels(cid):
    """The card's levels as set on the administration page: a card that was unplugged comes back with its defaults, which can be
    20 dB too hot. Off (None) = left to alsamixer."""
    subprocess.run(["amixer", "-q", "-c", cid, "sset", "Auto Gain Control", "off"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for name, v in (("Mic", cfg["mic"]), ("Speaker", cfg["spk"])):
        if v is None: continue
        r = subprocess.run(["amixer", "-q", "-c", cid, "sset", name, str(v)] + (["capture"] if name == "Mic" else []), capture_output=True, text=True)
        log(f"sound card {name} level {v}" + (f" NOT set: {r.stderr.strip()}" if r.returncode else ""))

def rx_loop():
    """Digirig sound card -> laptop"""
    if a.card == "null":                       # test mode: a paced 1 kHz tone at -20 dBFS stands in for the radio
        import math
        tone = b"".join(struct.pack("<h", int(3276 * math.sin(2 * math.pi * 1000 * i / a.rate))) for i in range(FRAME // 2))
        t = time.time(); RXF = os.environ.get("FT897_RX_FILE", ""); rxd, rxm, rxp = b"", 0, 0
        while True:
            t += FRAME_MS / 1000; time.sleep(max(0, t - time.time()))
            d = tone
            if RXF and os.path.exists(RXF):            # test mode: what the "radio" hears comes from a file (once each time it changes, then silence)
                try:
                    m = os.stat(RXF).st_mtime_ns
                    if m != rxm: rxm = m; rxd = open(RXF, "rb").read(); rxp = 0
                except OSError: rxd = b""
                d = rxd[rxp:rxp + FRAME].ljust(FRAME, b"\0"); rxp += FRAME
            d = inv_rx.process(d) if soft_lsb() else d
            sp = dv_rx(d) if st["dv"] else None
            if st["audio"] is not None: audio_send(b"A", d if sp is None else sp)
            if taps and not st["keyed"]: tap_feed(b"R", d)
            cw_rx_feed(d); kb_rx_feed(d); sv_rx_feed(d); rx_feed(d)
    while True:
        dev = wait_card()
        cid = card_index(dev)
        if cid: set_levels(cid)                    # (and the CM108's capture AGC off: it pumps the noise floor)
        log(f"RX audio from {dev}")
        pr = subprocess.Popen(alsa("arecord", dev, 100000), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        while True:
            d = pr.stdout.read(FRAME)
            if not d: break
            with lock: c = st["audio"]
            if st["lsb"] and (c is not None or taps) or st.get("svl"): d = inv_rx.process(d)     # (SSTV in LSB: always, the decoder needs it)
            sp = dv_rx(d) if st["dv"] else None             # FreeDV: decoded speech to the client, the signal itself to the waterfall
            if c is not None: audio_send(b"A", d if sp is None else sp)
            if taps and not st["keyed"]: tap_feed(b"R", d)     # (during transmit: the transmit audio, from tx_loop)
            cw_rx_feed(d); kb_rx_feed(d); sv_rx_feed(d); rx_feed(d)
        err = pr.stderr.read().decode(errors="replace").strip()
        log(f"RX audio stopped ({err or 'exit ' + str(pr.wait())}): retrying in 2 s"); time.sleep(2)

def tx_loop():
    """laptop -> Digirig sound card. Writes one 20 ms frame at a time into a 4 kB pipe, so audio reaches the radio
    within ~0.15 s (a full 64 kB pipe would add 0.7 s and cut off the end of every transmission)."""
    silence = bytes(FRAME); tone = cwm.Tone(a.rate); pace = cwm.Pace(); dv_was = False
    while True:
        dev = wait_card()
        log(f"TX audio to {dev}")
        if dev == "null":                      # test mode: play into nothing at the real pace
            class Paced:
                t = time.time()
                def write(self, b):
                    Paced.t = max(Paced.t, time.time() - 0.12) + len(b) / (a.rate * 2); time.sleep(max(0, Paced.t - time.time()))      # (after a stall a card has only its buffer to fill)
                    if TX_RAW:                 # test mode only: what would go to the radio
                        with open(TX_RAW, "ab") as f: f.write(b if st["keyed"] else bytes(len(b)))
                def flush(self): pass
                def fileno(self): return -1
            class Fake:
                stdin = Paced(); stderr = None
                def poll(self): return None
            pr = Fake()
        else:
            pr = subprocess.Popen(alsa("aplay", dev, 100000), stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try: fcntl.fcntl(pr.stdin.fileno(), getattr(fcntl, "F_SETPIPE_SZ", 1031), 4096)
        except (OSError, ValueError): pass
        try:
            while pr.poll() is None:
                if st["keyed"] and cw_mine() and st["cw"]:     # the CW keyer: a keyed tone, made here
                    now = time.time()
                    gen_t = pace.step(now, FRAME_MS / 1000, tone, cwtl, cw_later)
                    chunk = bytes(FRAME) if gen_t is None else tone.frame(gen_t, FRAME // 2, cwtl, st["cw"], cw_amp())
                    smp = array.array("h", chunk); pk = max(max(smp), -min(smp))
                    with lock:
                        st["tx_played"] += FRAME; st["tx_sound"] += FRAME if pk else 0; st["tx_peak"] = max(st["tx_peak"], pk)
                        if pk: st["tx_sq"] += (pk * pk) // 2 * len(smp); st["tx_n"] += len(smp)        # (a sine: rms = peak / sqrt 2)
                    if taps: tap_feed(b"T", chunk)
                    pr.stdin.write(chunk); pr.stdin.flush(); continue
                pace.reset()
                if st["keyed"] and (kb_mine() and st["kb"] or sv_mine() and st["sv"] or wf_mine()):   # PSK31 / RTTY / SSTV / waterfall ID: the modulator, made here
                    if wf_mine():
                        with wf_lock: tx = wfq["tx"]
                        amp = wf_amp()
                    elif sv_mine():
                        with sv_lock: tx = svq["tx"]
                        amp = sv_amp()
                    else:
                        with kb_lock: tx = kbq["tx"]
                        amp = kb_amp()
                    chunk = tx.frame(FRAME // 2, amp) if tx else silence
                    smp = array.array("h", chunk); pk = max(max(smp), -min(smp))
                    with lock:
                        st["tx_played"] += FRAME; st["tx_sound"] += FRAME if pk else 0; st["tx_peak"] = max(st["tx_peak"], pk)
                        st["tx_sq"] += sum(x * x for x in smp); st["tx_n"] += len(smp)
                    if taps: tap_feed(b"T", chunk)
                    if st.get("svl") and sv_mine() or soft_lsb() and wf_mine(): chunk = inv_tx.process(chunk)      # SSTV in LSB / LSB voice (the waterfall shows the tones the right way up)
                    pr.stdin.write(chunk); pr.stdin.flush(); continue
                with lock:
                    q = st["txq"]
                    if st["keyed"] and not st["playing"] and (len(q) >= st["prebuf"] or (st["draining"] and q)):
                        st["playing"] = True
                    if st["playing"] and (len(q) >= FRAME or (st["draining"] and q)):
                        chunk = bytes(q[:FRAME]).ljust(FRAME, b"\0"); del q[:FRAME]
                        st["tx_played"] += FRAME
                        if any(chunk): st["tx_sound"] += FRAME
                        smp = struct.unpack(f"<{FRAME // 2}h", chunk)
                        st["tx_sq"] += sum(x * x for x in smp); st["tx_n"] += len(smp)
                        st["tx_peak"] = max(st["tx_peak"], max(map(abs, smp)))
                    else:
                        if st["playing"] and st["keyed"]:   # underrun (network hiccup): re-buffer
                            st["playing"] = False; st["underruns"] += 1
                            if (st.get("client") or {}).get("voice"):      # voice: 100 ms more buffer from now on, up to 600 ms
                                st["prebuf"] = max(st["prebuf"], min(FRAME * 30, st["prebuf"] + FRAME * 5))
                            if a.verbose: log(f"TX audio underrun {time.time() - st['key_ts']:.2f} s after PTT on")
                        chunk = silence
                if taps and st["keyed"]: tap_feed(b"T", chunk)
                if st["lsb"] and st["keyed"]: chunk = inv_tx.process(chunk)
                dvk = bool(st["dv"] and st["keyed"])
                if dvk: chunk = dv_tx(chunk, not dv_was)     # FreeDV: the voice becomes the FreeDV signal (silence goes in too, so it runs on)
                dv_was = dvk
                pr.stdin.write(chunk); pr.stdin.flush()     # blocks at the sound card's pace
        except (BrokenPipeError, OSError): pass
        err = pr.stderr.read().decode(errors="replace").strip()
        log(f"TX audio stopped ({err or 'exit ' + str(pr.wait())}): retrying in 2 s"); time.sleep(2)

def drop_audio(c, why):
    with lock:
        if st["audio"] is not c: return
        st["audio"] = None; addr = st["audio_addr"]
    try: c.close()
    except OSError: pass
    log(f"laptop audio {addr} disconnected ({why})")

def audio_client(c, addr):
    name = f"{addr[0]}:{addr[1]}"
    c.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    c.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
    c.settimeout(10)
    try:
        t, hello = recv_frame(c)
        info = json.loads(hello or b"{}")
        if t != b"H" or not isinstance(info, dict): raise ValueError("not our client")
    except (OSError, ValueError, ConnectionError):
        c.close(); return
    who = f"{info.get('name', '?')} ({name})"; ip = ip_of(addr)
    if not allowed(ip):
        try: send_frame(c, b"B", why_not().encode())
        except OSError: pass
        c.close(); log(f"refused laptop audio {who}: {why_not()}"); return
    with lock:
        cur = st["audio"]
        if cur is not None and time.time() - st["last_frame"] < 5 and st["audio_ip"] != ip and st["owner"] != ip:
            busy = st["audio_addr"]
        else: busy = None
    if busy:
        try: send_frame(c, b"B", f"radio in use by {busy}".encode())
        except OSError: pass
        c.close(); log(f"refused laptop audio {who}: in use by {busy}"); return
    if cur is not None: drop_audio(cur, f"replaced by {who}")
    send_frame(c, b"H", json.dumps({"bridge": VERSION, "rate": a.rate, "frame_ms": FRAME_MS}).encode())
    with lock:
        st["audio"] = c; st["audio_addr"] = who; st["last_frame"] = time.time(); keyed = st["keyed"]
        st["audio_ip"] = ip; st["audio_since"] = time.time(); st["client"] = None
        try: ms = max(60, min(600, int(info.get("tx_buffer_ms") or 160)))
        except (TypeError, ValueError): ms = 160
        st["prebuf"] = FRAME * round(ms / FRAME_MS)
    log(f"laptop audio {who} connected (TX buffer {st['prebuf'] * 1000 // (a.rate * 2)} ms)")
    if keyed: audio_send(b"K", b"1")
    try:
        while True:
            t, d = recv_frame(c)
            now = time.time(); limit_drive = False
            with lock:
                if st["audio"] is not c: return
                st["last_frame"] = now
                if st["owner"] == ip: st["owner_seen"] = now
                if t == b"S":                               # the client's settings and state, for the panel
                    try: st["client"] = json.loads(d); st["client_ts"] = now
                    except ValueError: pass
                    else: limit_drive = True
                elif t == b"A":
                    st["last_audio"] = now
                    if st["keyed"]:                         # never pass audio to an un-keyed radio
                        q = st["txq"]; q += d
                        if any(d): st["last_sound"] = now
                        pb = st["prebuf"]
                        if len(q) > pb + TXMAX_EXTRA: del q[:len(q) - pb]      # catch up after a burst
            if limit_drive and st["lsb"] and not st["keyed"] and isinstance(st["client"], dict) and st["client"].get("voice") is False:
                lsb_leave(True, "a data audio client connected")
            if limit_drive and st["dv"] and not st["keyed"] and isinstance(st["client"], dict) and st["client"].get("voice") is False:
                dv_set(False, "a data audio client connected")
            if limit_drive and isinstance(st["client"], dict) and st["client"].get("voice"):
                dr = (st["client"].get("set") or {}).get("drive")
                if isinstance(dr, (int, float)) and dr > cfg["max_drive"]:
                    audio_send(b"C", json.dumps({"set": {"drive": float(cfg["max_drive"])}}).encode())
    except socket.timeout: why = "no data for 10 s"
    except (OSError, ConnectionError) as e: why = str(e) or "closed"
    drop_audio(c, why)

def audio_server():
    srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((a.bind, a.audio_port)); srv.listen(4)
    log(f"audio (ft897-audio.py) on TCP {a.audio_port}, {a.rate} Hz 16-bit mono")
    while True:
        c, addr = srv.accept()
        threading.Thread(target=audio_client, args=(c, addr), daemon=True).start()

# ---------------------------------------------------------------- Winlink on the Pi: xara (VARA-compatible modem) + Pat (mail)
WL_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "winlink.json")
# Transports in Pat's Connect window that can be shown (Pat's names), and which are shown out of the box. PACTOR can be shown,
# but a Connect over it is refused (it needs an SCS modem, not supported here). AX.25+linux and AX.25+serial-tnc can't work
# here, so the bridge always takes them out of Pat's page.
PAT_TRANSPORTS = {"varahf": "VARA HF", "varafm": "VARA FM", "ax25": "AX.25", "ardop": "ARDOP", "telnet": "Telnet", "ax25+agwpe": "AX.25+agwpe", "pactor": "PACTOR"}
PAT_SHOW = ["varahf", "varafm", "ax25", "ardop", "telnet"]
WLDEF = {"call": "", "locator": "", "bw": 2300, "drive": -12.0, "link": "hf", "fm": "wide", "drives": {}, "pat_show": PAT_SHOW}   # drive: as for WSJT-X, no ALC; drives: per link
# link: "hf" VARA HF (xara, radio in DIG), "fm" VARA FM (xara, radio in FM), "packet" 1200 baud AX.25 (Dire Wolf, radio in FM),
# "telnet" Pat alone over the internet (no radio: the voice client and APRS are left alone)
WL_LINKS = {"hf": "VARA HF", "fm": "VARA FM", "packet": "packet (1200 baud)", "ardop": "ARDOP (HF)", "telnet": "Telnet (internet)"}
# "ardop": ardopcf (radio in DIG); it asks Pat to key the radio, and Pat does that through the bridge's CAT port
WL_ARDOP = 18515 if a.dummy else 8515             # ardopcf's host port (its data port is the next one), 127.0.0.1 only: localonly.c
WL_AGW = 18010 if a.dummy else 8000                 # Dire Wolf's AGW port for Pat (127.0.0.1 only: see localonly.c)
wlset = dict(WLDEF, drives={}, pat_show=list(PAT_SHOW))
def wl_drive(L=None):
    """The Drive for a link: its own once set, else the one shared setting (from before links had their own)."""
    return float(wlset["drives"].get(L or wlset["link"], wlset["drive"]))
wl = {"procs": {}, "calls": 0, "by": None, "since": 0.0, "log": collections.deque(maxlen=60), "err": "", "stopping": False}
wl_lock = threading.Lock()
LOOP_IN, LOOP_OUT = "plughw:CARD=Loopback,DEV=1,SUBDEV=0", "plughw:CARD=Loopback,DEV=0,SUBDEV=1"     # xara's capture / playback
def wl_load():
    try:
        with open(WL_FILE) as f: wl_clean(json.load(f))
    except (OSError, ValueError, TypeError): pass
def wl_clean(j):
    if not isinstance(j, dict): return
    c = str(j.get("call", wlset["call"]) or "").strip().upper()
    if re.fullmatch(r"[A-Z0-9]{1,3}[0-9][A-Z]{1,3}(-[0-9]{1,2})?", c) or c == "": wlset["call"] = c      # (as xara checks it)
    g = str(j.get("locator", wlset["locator"]) or "").strip()
    if re.fullmatch(r"[A-Ra-r]{2}[0-9]{2}([A-Xa-x]{2})?", g) or g == "": wlset["locator"] = g[:2].upper() + g[2:4] + g[4:].lower()
    if j.get("bw") in (500, 2300, 2750): wlset["bw"] = j["bw"]
    if j.get("link") in WL_LINKS: wlset["link"] = j["link"]
    if j.get("fm") in ("narrow", "wide"): wlset["fm"] = j["fm"]
    if isinstance(j.get("pat_show"), list): wlset["pat_show"] = [k for k in PAT_TRANSPORTS if k in j["pat_show"]]
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    if isinstance(j.get("drives"), dict):
        wlset["drives"] = {k: float(max(-30, min(0, v))) for k, v in j["drives"].items() if k in WL_LINKS and k != "telnet" and num(v)}
    if num(j.get("drive")):
        v = float(max(-30, min(0, j["drive"]))); L = j.get("drive_link")
        if L in WL_LINKS and L != "telnet": wlset["drives"] = {**wlset["drives"], L: v}     # from the panel: this link's own
        else: wlset["drive"] = v                                                       # the shared one (old settings, scripts)
def wl_save():
    try:
        with open(WL_FILE + ".tmp", "w") as f: json.dump(wlset, f)
        os.replace(WL_FILE + ".tmp", WL_FILE)
    except OSError as e: log(f"winlink.json not saved: {e}")
def pat_bin(): return a.pat or shutil.which("pat") or shutil.which("pat-winlink") or "pat"      # (looked up each time: Pat may be upgraded meanwhile)
def wl_xara(): return os.path.expanduser(a.xara)
XARA_STATE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "xara-state") if a.dummy else os.path.expanduser("~/.local/state/xara")
XARA_UI = 8090                                      # xara's read-only web page while Winlink runs over xara: http://<pi>:8090/
WL_LOG = os.path.join(XARA_STATE, "winlink.log"); WL_LOG_MAX = 2_000_000; wl_log_lock = threading.Lock()
VM = vmon.Hub()                                     # the VARA page: packets through xara, decoded, and the log lines of the modes using it
VM_FILTER = os.path.join(XARA_STATE, "modem-filter.json")   # the receive filter for the modem (ft897-winlink-audio.py reads it)
AP_XARA_LOG = os.path.join(XARA_STATE, "aprs-xara.log")    # xara's own lines while APRS runs over VARA HF: what it heard, SN, busy
def log_file(path, line):
    """Append a dated line to a log on the Pi; at 2 MB the old one is kept as <name>.1."""
    with wl_log_lock:
        try:
            os.makedirs(XARA_STATE, exist_ok=True)
            if os.path.exists(path) and os.path.getsize(path) > WL_LOG_MAX: os.replace(path, path + ".1")
            with open(path, "a", encoding="utf-8") as f: f.write(time.strftime("%Y-%m-%d ") + line + "\n")
        except OSError: pass
def wl_note(line):
    """A Winlink log line: kept for the panel (last 60) and in WL_LOG on the Pi (the whole run: xara's busy reports,
    Pat, the modem; 2 MB, then the old one is kept as winlink.log.1)."""
    wl["log"].append(line)
    log_file(WL_LOG, line); VM.log("winlink", line)
def wl_missing():
    """What is not installed for Winlink on the Pi ("" = all there)."""
    L = wlset["link"]
    if not shutil.which(pat_bin()): return "Pat is not installed (sudo apt install pat)"
    if L == "telnet": return ""
    if L in ("hf", "fm") and (not os.path.isfile(wl_xara()) or not os.access(wl_xara(), os.X_OK)): return f"xara is not installed ({a.xara}): see the manual, Winlink on the Pi"
    ad = os.path.expanduser(a.ardop)
    if L == "ardop" and not (os.path.isfile(ad) and os.access(ad, os.X_OK)): return f"ardopcf is not installed ({a.ardop}): run pi/winlink-install.sh again"
    if L == "ardop" and not os.path.exists(SHIM) and not shutil.which("cc"): return "a C compiler is needed once for ARDOP (sudo apt install build-essential)"
    if wlset["link"] == "packet":
        if not shutil.which("direwolf"): return "Dire Wolf is not installed (sudo apt install direwolf)"
        if not os.path.exists(SHIM) and not shutil.which("cc"): return "a C compiler is needed once for packet (sudo apt install build-essential)"
    if not a.dummy and not os.path.exists("/proc/asound/Loopback"): return "the loopback sound card is not there (sudo modprobe snd-aloop; see the manual)"
    return ""
def wl_running():
    with wl_lock: return bool(wl["procs"])
def wl_radio():
    """Winlink runs and has the radio (every link but Telnet)."""
    return wl_running() and wlset["link"] != "telnet"
def wl_ardop_running():
    with wl_lock: return "ardop" in wl["procs"]
def wl_dw_running():
    """Dire Wolf runs for Winlink over packet (it asks for VFO changes like APRS's: see the guard in cat_client)."""
    with wl_lock: return "direwolf" in wl["procs"]
HERE = os.path.dirname(os.path.abspath(__file__))
SHIM = os.path.join(HERE, "localonly.so") if a.dummy else os.path.expanduser("~/.local/lib/yaesu-netradio/localonly.so")
def wl_shim():
    """Builds localonly.so (keeps Dire Wolf's AGW port on this Pi) when missing or older than its source. -> "" or the error"""
    src = os.path.join(HERE, "localonly.c")
    try:
        if os.path.exists(SHIM) and os.path.getmtime(SHIM) >= os.path.getmtime(src): return ""
        os.makedirs(os.path.dirname(SHIM), exist_ok=True)
        r = subprocess.run(["cc", "-shared", "-fPIC", "-O2", "-o", SHIM + ".tmp", src, "-ldl"], capture_output=True, text=True, timeout=60)
        if r.returncode: return "could not build localonly.so: " + (r.stderr.strip().splitlines() or ["?"])[-1][:150]
        os.replace(SHIM + ".tmp", SHIM); log("built " + SHIM); return ""
    except (OSError, subprocess.SubprocessError) as e: return f"could not build localonly.so: {e}"
def tcp_listeners(port, states=("0A",)):
    """Addresses listening on this TCP port, from /proc/net/tcp and tcp6 (e.g. ["127.0.0.1"], or ["0.0.0.0"] = every network).
    states: the socket states to count (0A listening, 01 connected)."""
    out = []
    for fn, v6 in (("/proc/net/tcp", False), ("/proc/net/tcp6", True)):
        try:
            for line in open(fn).read().splitlines()[1:]:
                f = line.split(); ad, pt = f[1].split(":")
                if int(pt, 16) != port or f[3] not in states: continue
                b = bytes.fromhex(ad)
                if v6: b = b"".join(b[i:i + 4][::-1] for i in range(0, 16, 4)); out.append(socket.inet_ntop(socket.AF_INET6, b))
                else: out.append(socket.inet_ntop(socket.AF_INET, b[::-1]))
        except (OSError, ValueError, IndexError): pass
    return out
def wl_agw_check(running=None, port=None, what=None):
    """A few seconds after Dire Wolf (or ardopcf) starts: its port for Pat must be open to this Pi only, or Winlink stops."""
    running = running or wl_dw_running; port = port or WL_AGW; what = what or "Dire Wolf's AGW port"
    for _ in range(8):
        time.sleep(1)
        if not running(): return
        L = tcp_listeners(port)
        if L:
            bad = [x for x in L if x not in ("127.0.0.1", "::1")]
            if bad: wl["err"] = f"{what} {port} was open to the network ({', '.join(bad)}): stopped"; log("Winlink: " + wl["err"]); wl_stop(wl["err"])
            return
def wl_dw_conf():
    """Dire Wolf for Winlink over packet: a plain 1200 baud modem for Pat, no digipeater, no beacons, AGW for Pat on 127.0.0.1."""
    return "\n".join(["ADEVICE plughw:Loopback,1,0 plughw:Loopback,0,1", "ARATE 48000", "ACHANNELS 1", "CHANNEL 0", f"MYCALL {wlset['call']}",
                      "MODEM 1200", f"PTT RIG 2 localhost:{a.cat_port}", "TXDELAY 30", "TXTAIL 10", f"AGWPORT {WL_AGW}", "KISSPORT 0"]) + "\n"
DW_PTT_TAIL = re.compile(r"Transmit timing error: PTT is on \d+ mSec too long")
DW_PTT_NOTE = ("Dire Wolf's \"PTT is on ~150 mSec too long\" notices are hidden: the bridge keeps the radio keyed until the end of the "
               "frame has left the sound buffer (about 0.15 s after Dire Wolf thinks it has), so the frame isn't cut off")
def dw_line(t, seen):
    """Dire Wolf's notice about the bridge's deliberate PTT tail: once, explained, instead of after every frame."""
    if not DW_PTT_TAIL.search(t): return t
    if seen[0]: return None
    seen[0] = True; return DW_PTT_NOTE
def wl_reader(name, pr):
    seen = [False]
    for line in iter(pr.stdout.readline, b""):
        t = line.decode(errors="replace").rstrip()
        if "got a vara command I wasn't expecting" in t: continue       # Pat 0.15 doesn't know VARA's SN / BITRATE reports: harmless
        if name == "direwolf": t = dw_line(t, seen) or ""
        if t: wl_note(f"{time.strftime('%H:%M:%S')} {name}: {t[:200]}")
    rc = pr.wait()
    with wl_lock: mine = wl["procs"].get(name) is pr; stopping = wl["stopping"]
    if mine and not stopping:
        wl["err"] = f"{name} stopped (exit {rc}): see its log"; log(f"Winlink: {name} stopped (exit {rc}); stopping the rest")
        threading.Thread(target=wl_stop, args=(f"{name} stopped",), daemon=True).start()
PAT_INNER = a.pat_port + 1                          # Pat's own web server, 127.0.0.1 only; the bridge serves --pat-port in front of it
def wl_pat_config():
    """Pat's settings for this Pi: every link through the bridge's modems, the radio through the bridge's CAT port, its web page on
    127.0.0.1 (the bridge passes it on at --pat-port and watches which link you pick).
    The Winlink password is never written here by the bridge: Pat asks for it, or you enter it in Pat."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pat-config.json") if a.dummy else os.path.expanduser("~/.config/pat/config.json")
    try:
        with open(path) as f: c = json.load(f)
    except (OSError, ValueError): c = {}
    if not isinstance(c, dict): c = {}
    c["mycall"] = wlset["call"]; c["locator"] = wlset["locator"] or c.get("locator", "")
    c["http_addr"] = f"127.0.0.1:{PAT_INNER}"
    c.setdefault("service_codes", ["PUBLIC"])
    rigs = c.get("hamlib_rigs") if isinstance(c.get("hamlib_rigs"), dict) else {}
    rigs["ft897"] = {"address": f"127.0.0.1:{a.cat_port}", "network": "tcp"}; c["hamlib_rigs"] = rigs
    v = c.get("varahf") if isinstance(c.get("varahf"), dict) else {}
    v.update({"addr": "127.0.0.1:8300", "bandwidth": wlset["bw"], "rig": "ft897", "ptt_ctrl": False}); c["varahf"] = v
    v = c.get("varafm") if isinstance(c.get("varafm"), dict) else {}
    v.update({"addr": "127.0.0.1:8300", "rig": "ft897", "ptt_ctrl": False}); c["varafm"] = v
    x = c.get("ax25") if isinstance(c.get("ax25"), dict) else {}
    x.update({"engine": "agwpe", "rig": "ft897"}); c["ax25"] = x
    c["agwpe"] = {"addr": f"127.0.0.1:{WL_AGW}", "radio_port": 0}
    x = c.get("ardop") if isinstance(c.get("ardop"), dict) else {}
    x.setdefault("arq_bandwidth", {"Forced": False, "Max": 2000}); x.setdefault("beacon_interval", 0); x.setdefault("cwid_enabled", True)
    x.update({"addr": f"127.0.0.1:{WL_ARDOP}", "rig": "ft897", "ptt_ctrl": True}); c["ardop"] = x     # ardopcf has no PTT here: Pat keys, through the bridge
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as f: json.dump(c, f, indent=2)
    os.chmod(path + ".tmp", 0o600); os.replace(path + ".tmp", path)
    return path
def wl_spawn(name, cmd, env=None):
    """(wl_lock held) one Winlink process, logged into the tab. -> "" or the error"""
    try: pr = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True, env=env, cwd=XARA_STATE)
    except OSError as e: return f"{name} could not start: {e}"
    wl["procs"][name] = pr; threading.Thread(target=wl_reader, args=(name, pr), daemon=True).start(); return ""
def wl_retire(names):
    """Stops these Winlink processes on purpose (a link change): the rest keep running."""
    with wl_lock: procs = [(n, wl["procs"].pop(n)) for n in names if n in wl["procs"]]
    for n, pr in procs:
        try: pr.terminate()
        except OSError: pass
    for n, pr in procs:
        try: pr.wait(timeout=4)
        except subprocess.TimeoutExpired:
            try: pr.kill()
            except OSError: pass
def wl_take_radio(stop_voice):
    """The radio for a Winlink link: no APRS, the voice client off (if allowed), LSB voice / CW keyer left. -> "" or why not"""
    if ap_running(): return f"stop {ap_name()} first: both need the audio link"
    if pk_running(): return "stop the packet terminal first: both need the audio link"
    if st["keyed"]: return "transmitting"
    if st["fl"]: fl_set(False, "Winlink started")
    with lock: aud = st["audio"]; aip = st.get("audio_ip"); voice = bool(aud is not None and (st.get("client") or {}).get("voice") is not False)
    if aud is not None and aip != "127.0.0.1":
        if not stop_voice: return "the voice client is connected: Winlink needs the audio link (stop the voice client first)"
        if voice: audio_send(b"C", json.dumps({"act": "quit"}).encode())
        else: drop_audio(aud, "Winlink on the Pi started")
        for _ in range(30):
            if st["audio"] is None: break
            time.sleep(0.1)
        if st["audio"] is not None: drop_audio(st["audio"], "Winlink on the Pi started")
    if st["lsb"]: lsb_leave(True, "Winlink started")
    if st["cw"]: cw_leave(True, "Winlink started")
    if st["kb"]: kb_set(False, "Winlink started")
    if st["dv"]: dv_set(False, "Winlink started")
    if st["sv"]: sv_set(False, "Winlink started")
    if st["rx"]: rx_set(False, "Winlink started")
    return ""
def wl_modem_start(L):
    """The audio link and the modem for link L (not Telnet), the radio in the right mode. -> "" or the error"""
    if L in ("packet", "ardop"):
        e = wl_shim()
        if e: return e
    m = "M PKTUSB 0" if L in ("hf", "ardop") else "M FM 0"; r = rig.cmd(m)[0]
    if r: log(f"Winlink: the radio refused \"{m}\" (RPRT {r})")
    if L in ("hf", "ardop"): simplex("Winlink")
    else:                                               # FM (packet, VARA FM): must not transmit on a repeater shift
        r, e = simplex()
        if r: return "Winlink: " + e
    fk = [sys.executable, "-u", os.environ["FT897_WL_FAKE"]] if a.dummy and os.environ.get("FT897_WL_FAKE") else None
    os.makedirs(XARA_STATE, exist_ok=True); env = None
    audio = [sys.executable, "-u", os.path.join(HERE, "ft897-winlink-audio.py"), "--port", str(a.audio_port)]
    if L in ("hf", "ardop"): audio += ["--filter-file", VM_FILTER]          # the receive filter for the modem (VARA page)
    if L == "packet":                               # Dire Wolf plays at full scale: Drive turns it down here (xara has its own)
        audio += ["--name", "Winlink on the Pi (Dire Wolf)", "--gain-db", f"{wl_drive(L):g}"]
        conf = os.path.join(XARA_STATE, "direwolf-winlink.conf")
        with open(conf, "w") as f: f.write(wl_dw_conf())
        name, cmd = "direwolf", ["direwolf", "-c", conf, "-t", "0", "-q", "d"]
        if not (a.dummy and os.path.exists(os.path.join(HERE, "noshim"))): env = dict(os.environ, LD_PRELOAD=SHIM)   # (the test checks the check)
        if fk: name, cmd = "direwolf", fk + ["direwolf", str(WL_AGW)]
    elif L == "ardop":                              # ardopcf's own drive (DRIVELEVEL, 0-100 % of full scale) from Drive in dB
        lvl = max(1, min(100, round(100 * 10 ** (wl_drive(L) / 20))))
        audio += ["--name", "Winlink on the Pi (ARDOP)"]
        name, cmd = "ardop", [os.path.expanduser(a.ardop), "--nologfile", "--hostcommands", f"MYCALL {wlset['call']};DRIVELEVEL {lvl}",
                              str(WL_ARDOP), LOOP_IN, LOOP_OUT]
        if not (a.dummy and os.path.exists(os.path.join(HERE, "noshim"))): env = dict(os.environ, LD_PRELOAD=SHIM)
        if fk: cmd = fk + ["direwolf", str(WL_ARDOP)]
    else:
        name, cmd = "xara", [wl_xara(), "--call", wlset["call"].split("-")[0], *(["--hf", str(wlset["bw"])] if L == "hf" else ["--fm", wlset["fm"]]), "--audio", "alsa",
                             "--capture", LOOP_IN, "--playback", LOOP_OUT, "--radio", "--ptt", f"rigctld:127.0.0.1:{a.cat_port}", "--drive-db", f"{wl_drive(L):g}",
                             "--addr", "127.0.0.1", "--kiss-port", "off", "--tx-buffer-ms", "120", "--state-dir", XARA_STATE,
                             "--ui-port", str(XARA_UI), "--ui-addr", "0.0.0.0"]     # xara's own page, read-only (never --ui-control: that could key the radio)
        if fk: cmd = fk + ["xara"]
    with wl_lock:
        e = "" if "audio" in wl["procs"] else wl_spawn("audio", audio)
        e = e or wl_spawn(name, cmd, env)
    if not e and L == "packet": threading.Thread(target=wl_agw_check, daemon=True).start()
    if not e and L == "ardop": threading.Thread(target=wl_agw_check, args=(wl_ardop_running, WL_ARDOP, "ardopcf's host port"), daemon=True).start()
    return e
def wl_start(ip, stop_voice=False):
    if wl_running(): return 0, ""
    why = wl_missing()
    if why: return 1, why
    if not wlset["call"]: return 1, "enter your call sign first"
    L = wlset["link"]
    if L != "telnet":
        e = wl_take_radio(stop_voice)
        if e: return 1, e
    try: pc = wl_pat_config()
    except OSError as e: return 1, f"Pat's settings could not be written: {e}"
    pat = [pat_bin(), "--config", pc, "http", "--addr", f"127.0.0.1:{PAT_INNER}"]
    if a.dummy and os.environ.get("FT897_WL_FAKE"): pat = [sys.executable, "-u", os.environ["FT897_WL_FAKE"], "pat", str(PAT_INNER)]
    os.makedirs(XARA_STATE, exist_ok=True)
    mail_stop("Winlink starts: the Mail tab uses Winlink's Pat")
    with wl_lock:
        wl["err"] = ""; wl["stopping"] = False; wl["by"] = ip; wl["since"] = time.time(); wl["log"].clear()
        e = wl_spawn("pat", pat)
    e = e or pat_proxy_start()
    if not e and L != "telnet": e = wl_modem_start(L)
    if e: wl["err"] = e; wl_stop(e); return 1, e
    log(f"Winlink on the Pi started by {label_of(ip)} ({wlset['call']}, {wl_link_name()})")
    return 0, ""
wl_switch_lock = threading.Lock()
def wl_switch(L, bw=None, why=""):
    """Pat asked for another link (its transport list, or Connect): the matching modem and radio mode, Pat keeps running. -> "" or why not"""
    with wl_switch_lock:
        if not wl_running(): return "Winlink is not running"
        hf_bw = bw if L == "hf" and bw in (500, 2300, 2750) and bw != wlset["bw"] else None
        modem = "direwolf" if L == "packet" else "ardop" if L == "ardop" else "xara" if L in ("hf", "fm") else None
        with wl_lock: have = set(wl["procs"])
        if L == wlset["link"] and not hf_bw and (modem is None or modem in have): return ""
        old = wlset["link"]; wlset["link"] = L
        why_not = wl_missing()
        if not why_not and L != "telnet" and old == "telnet": why_not = wl_take_radio(False)
        for _ in range(50):                         # let a transmission end (up to 5 s) rather than cut it
            if not st["keyed"]: break
            time.sleep(0.1)
        if not why_not and st["keyed"]: why_not = "transmitting"
        if why_not: wlset["link"] = old; wl_note(f"{time.strftime('%H:%M:%S')} bridge: can't change to {WL_LINKS[L]}: {why_not}"); return why_not
        if hf_bw: wlset["bw"] = hf_bw
        wl_save()
        wl_retire(["xara", "direwolf", "ardop", "audio"])      # (the audio link too: packet's has Drive applied, xara's doesn't need it)
        e = "" if L == "telnet" else wl_modem_start(L)
        msg = f"changed to {wl_link_name()}" + (f" ({why})" if why else "") + (f": {e}" if e else "")
        wl_note(f"{time.strftime('%H:%M:%S')} bridge: {msg}"); log("Winlink " + msg)
        if e: wl["err"] = e
        return e
def wl_modem_ready(L, sec=8):
    """Waits until the modem listens for Pat (xara's VARA port, Dire Wolf's AGW port), or Pat is already connected to it
    (xara takes one client and stops listening: Pat keeps that connection for every call)."""
    if L == "telnet" or a.dummy: return True
    port = WL_AGW if L == "packet" else WL_ARDOP if L == "ardop" else 8300
    t0 = time.time()
    while time.time() - t0 < sec:
        if tcp_listeners(port, ("0A", "01")): return True
        time.sleep(0.2)
    return False
# ---- Pat's web page, passed on by the bridge: picking a transport in Pat (its RMS list asks for that mode) or connecting switches the link
PAT_SCHEME = {"varahf": "hf", "varafm": "fm", "ax25": "packet", "ax25+agwpe": "packet", "ardop": "ardop", "telnet": "telnet"}
PAT_LIST = {"varahf": "hf", "varafm": "fm", "packet": "packet", "ardop": "ardop"}
def pat_hook(path):
    """-> (http status, error) to answer at once instead of passing on, or None"""
    import urllib.parse
    u = urllib.parse.urlsplit(path); q = urllib.parse.parse_qs(u.query)
    if u.path == "/api/rmslist":
        L = PAT_LIST.get((q.get("mode") or [""])[0])
        if L and wl.get("calls"):                   # a call is under way: Pat's page also asks for a list when its Connect window
            if L != wlset["link"]:                  # opens or its Transport box changes, and switching would stop the modem mid-call
                wl_note(f"{time.strftime('%H:%M:%S')} bridge: not changing to {WL_LINKS[L]} during a call (the gateway list still shows)")
        elif L: threading.Thread(target=wl_switch, args=(L, None, "picked in Pat"), daemon=True).start()
    elif u.path == "/api/connect":
        url = (q.get("url") or [""])[0]; sch = url.split(":", 1)[0].lower(); L = PAT_SCHEME.get(sch)
        if L is None and sch: return 400, f"{sch} is not available on this Pi: use VARA HF, VARA FM, AX.25, ARDOP or Telnet"
        if sch and sch not in wlset["pat_show"]:
            return 409, f"{PAT_TRANSPORTS.get(sch, sch)} is turned off in the panel's Winlink settings (Transports shown in Pat)"
        if L:
            bw = None
            try: bw = int(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("bw", ["0"])[0])
            except ValueError: pass
            e = wl_switch(L, bw, "Connect in Pat")
            if e: wl_note(f"{time.strftime('%H:%M:%S')} bridge: Connect refused: {e}"); return 409, e
            if not wl_modem_ready(L): wl_note(f"{time.strftime('%H:%M:%S')} bridge: Connect not passed on: the modem is not ready"); return 503, "the modem did not start in time: try Connect again"
            wl_note(f"{time.strftime('%H:%M:%S')} bridge: Connect {url[:80]}")
    return None
PAT_PAGES = ("/", "/ui", "/ui/")
PAT_MODE = {"varahf": ("varahf",), "varafm": ("varafm",), "ardop": ("ardop",), "packet": ("ax25", "ax25+agwpe"), "pactor": ("pactor",)}   # gateway list -> transports
def pat_filter(html):
    """Pat's page with the transports turned off (and those that can't work here) taken out of its Connect window and its
    gateway list's mode menu. Pat has no setting for this: the options are fixed in its page."""
    show = set(wlset["pat_show"])
    def cut(sel, keep):
        i = html.find(f'id="{sel}"')
        if i < 0: return html
        j = html.find("</select>", i)
        if j < 0: return html
        part = re.sub(r'\s*<option value="([^"]*)"[^>]*>[^<]*</option>', lambda m: m.group(0) if keep(m.group(1)) else "", html[i:j])
        part = re.sub(r'\s*<optgroup label="advanced">\s*</optgroup>', "", part)
        return html[:i] + part + html[j:]
    html = cut("transportSelect", lambda v: v in show)
    return cut("modeSearchSelect", lambda v: v == "" or any(t in show for t in PAT_MODE.get(v, ())))
def pat_page(c, lines, rest):
    """GET of Pat's main page: fetched whole (HTTP/1.0, not compressed), filtered, sent on with its new length."""
    lines = [lines[0].rsplit(" ", 1)[0] + " HTTP/1.0"] + [l for l in lines[1:] if not l.lower().startswith(("accept-encoding:", "connection:", "keep-alive:"))]
    up = socket.create_connection(("127.0.0.1", PAT_INNER), timeout=10)
    try:
        up.sendall("\r\n".join(lines).encode("latin-1") + b"\r\n\r\n" + rest); buf = b""
        while len(buf) < 8_000_000:
            d = up.recv(65536)
            if not d: break
            buf += d
    finally: up.close()
    head, _, body = buf.partition(b"\r\n\r\n"); hl = head.decode("latin-1").split("\r\n")
    if any(l.lower().startswith("content-type:") and "text/html" in l.lower() for l in hl) and b'id="transportSelect"' in body:
        body = pat_filter(body.decode("utf-8", "replace")).encode()
    hl = [hl[0]] + [l for l in hl[1:] if not l.lower().startswith(("content-length:", "connection:", "transfer-encoding:"))] + [f"Content-Length: {len(body)}", "Connection: close"]
    c.sendall("\r\n".join(hl).encode("latin-1") + b"\r\n\r\n" + body)
def pat_pipe(src, dst):
    try:
        while True:
            d = src.recv(65536)
            if not d: break
            dst.sendall(d)
    except OSError: pass
    for s in (dst, src):
        try: s.shutdown(socket.SHUT_RDWR)
        except OSError: pass
def pat_client(c):
    up = None; call = False
    try:
        c.settimeout(30); buf = b""
        while b"\r\n\r\n" not in buf:
            d = c.recv(65536)
            if not d or len(buf) > 65536: return
            buf += d
        head, rest = buf.split(b"\r\n\r\n", 1); lines = head.decode("latin-1").split("\r\n")
        try: method, path, ver = lines[0].split(" ", 2)
        except ValueError: return
        ws = any(l.lower().startswith("upgrade:") and "websocket" in l.lower() for l in lines[1:])
        if method == "GET" and path.split("?")[0] == "/api/connect":   # Pat answers a Connect only when the call is over
            with wl_lock: wl["calls"] = wl.get("calls", 0) + 1
            call = True
        r = pat_hook(path) if method == "GET" else None
        if r:
            body = json.dumps({"error": r[1]}).encode()
            c.sendall(f"HTTP/1.1 {r[0]} Error\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body); return
        if method == "GET" and not ws and path.split("?")[0] in PAT_PAGES: pat_page(c, lines, rest); return
        if not ws: lines = [lines[0]] + [l for l in lines[1:] if not l.lower().startswith(("connection:", "keep-alive:"))] + ["Connection: close"]
        up = socket.create_connection(("127.0.0.1", PAT_INNER), timeout=10); up.settimeout(None); c.settimeout(None)
        up.sendall("\r\n".join(lines).encode("latin-1") + b"\r\n\r\n" + rest)
        t = threading.Thread(target=pat_pipe, args=(c, up), daemon=True); t.start(); pat_pipe(up, c)
    except OSError: pass
    finally:
        if call:
            with wl_lock: wl["calls"] = max(0, wl.get("calls", 0) - 1)
        for s in (c, up):
            try: s and s.close()
            except OSError: pass
def pat_proxy_start():
    """Listens on --pat-port while Winlink runs. -> "" or the error"""
    try:
        ls = socket.socket(socket.AF_INET); ls.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); ls.bind((a.bind, a.pat_port)); ls.listen(16)
    except OSError as e: return f"the mailbox page's port {a.pat_port}: {e}"
    wl["proxy"] = ls
    def serve():
        while True:
            try: c, _ = ls.accept()
            except OSError: return
            threading.Thread(target=pat_client, args=(c,), daemon=True).start()
    threading.Thread(target=serve, daemon=True).start(); return ""
def wl_link_name():
    L = wlset["link"]; return f"VARA HF {wlset['bw']}" if L == "hf" else f"VARA FM {wlset['fm']}" if L == "fm" else "packet 1200" if L == "packet" else "ARDOP" if L == "ardop" else "Telnet (internet)"
def wl_stop(why=""):
    with wl_lock:
        ls = wl.pop("proxy", None)
        if not wl["procs"] and not ls: return
        wl["stopping"] = True; procs = dict(wl["procs"])
    if ls:                                          # (shutdown first: on Linux close() alone doesn't wake the accept())
        for fn in (lambda: ls.shutdown(socket.SHUT_RDWR), ls.close):
            try: fn()
            except OSError: pass
    for name in ("pat", "xara", "direwolf", "ardop", "audio"):  # the modem first lets go of PTT; the bridge also un-keys when its CAT link closes
        pr = procs.get(name)
        if pr and pr.poll() is None:
            try: pr.terminate()
            except OSError: pass
    for pr in procs.values():
        try: pr.wait(timeout=4)
        except subprocess.TimeoutExpired:
            try: pr.kill()
            except OSError: pass
    with wl_lock: wl["procs"].clear(); wl["by"] = None
    adv_save(); log("Winlink on the Pi stopped" + (f" ({why})" if why else ""))
def wl_state():
    advice = {k: adv_for(k) for k in WL_LINKS if k != "telnet"}         # (before wl_lock: it takes its own)
    with wl_lock:
        on = bool(wl["procs"]); alive = {k: v.poll() is None for k, v in wl["procs"].items()}
        return {**wlset, "drive": wl_drive(), "shared_drive": wlset["drive"], "advice": advice, "on": on, "alive": alive, "by": label_of(wl["by"]) if wl["by"] else None, "since": int(time.time() - wl["since"]) if on else 0,
                "err": wl["err"], "log": list(wl["log"])[-12:], "pat_port": a.pat_port, "xara_port": XARA_UI, "missing": wl_missing(), "link_name": wl_link_name()}
# ---------------------------------------------------------------- the Mail tab (ft897_mail.py): Pat's mailbox through Pat's own API
# Pat keeps the mailbox and does the Winlink side. While Winlink runs, the Mail tab uses that Pat. Otherwise the bridge starts
# a "mail Pat" when the tab opens: Pat with no radio, no modems and no listeners (it can't transmit, and the bridge never asks
# it to connect), stopped after MAIL_IDLE without use and whenever Winlink starts.
MAIL_IDLE = float(os.environ.get("FT897_MAIL_IDLE", 900)) if a.dummy else 900
mail = {"proc": None, "used": 0.0, "err": "", "log": collections.deque(maxlen=20)}
mail_lock = threading.Lock()
PAT = mailm.Pat(PAT_INNER)
def mail_pat():
    """-> "winlink" (Winlink's Pat), "mail" (the mail Pat) or """""
    with wl_lock: p = wl["procs"].get("pat")
    if p and p.poll() is None: return "winlink"
    pr = mail["proc"]
    return "mail" if pr and pr.poll() is None else ""
def mail_config():
    """Pat's settings without the radio, the listeners or the Winlink password. -> path"""
    src = wl_pat_config()
    with open(src) as f: c = json.load(f)
    for k in ("hamlib_rigs", "secure_login_password"): c.pop(k, None)
    c["listen"] = []
    for k in ("varahf", "varafm", "ardop", "ax25"):
        if isinstance(c.get(k), dict): c[k]["rig"] = ""
    path = os.path.join(os.path.dirname(src), "pat-mail-config.json" if a.dummy else "config-mail.json")
    with open(path + ".tmp", "w") as f: json.dump(c, f, indent=2)
    os.chmod(path + ".tmp", 0o600); os.replace(path + ".tmp", path)
    return path
def mail_start():
    """-> "" (Pat answers, or is starting) or why not"""
    with mail_lock:
        mail["used"] = time.time()
        if mail_pat(): return ""
        if not wlset["call"]: return "enter your call sign in the Winlink tab first"
        try: cmd = [pat_bin(), "--config", mail_config(), "http", "--addr", f"127.0.0.1:{PAT_INNER}"]
        except (OSError, ValueError) as e: return f"Pat's settings could not be written: {e}"
        if a.dummy and os.environ.get("FT897_WL_FAKE"): cmd = [sys.executable, "-u", os.environ["FT897_WL_FAKE"], "pat", str(PAT_INNER)]
        os.makedirs(XARA_STATE, exist_ok=True)
        try: pr = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True, cwd=XARA_STATE)
        except OSError as e: mail["err"] = f"Pat could not start: {e}"; return mail["err"]
        mail.update(proc=pr, err=""); mail["log"].clear()
        threading.Thread(target=mail_watch, args=(pr,), daemon=True).start()
        threading.Thread(target=mail_idle, args=(pr,), daemon=True).start()
    log("Mail: Pat started for the Mail tab (no radio)")
    for _ in range(60):
        if PAT.status() is not None: return ""
        if pr.poll() is not None:
            mail["err"] = "Pat stopped: " + (mail["log"][-1] if mail["log"] else f"exit {pr.returncode}"); return mail["err"]
        time.sleep(.1)
    return ""
def mail_watch(pr):
    for line in iter(pr.stdout.readline, b""):
        t = line.decode(errors="replace").rstrip()
        if t: mail["log"].append(t[:200])
    pr.wait()
def mail_idle(pr):
    while pr.poll() is None:
        time.sleep(5)
        if time.time() - mail["used"] > MAIL_IDLE and mail["proc"] is pr: mail_stop(f"not used for {MAIL_IDLE / 60:g} min")
def mail_stop(why=""):
    with mail_lock: pr = mail["proc"]; mail["proc"] = None
    if not pr or pr.poll() is not None: return
    try: pr.terminate(); pr.wait(timeout=4)
    except subprocess.TimeoutExpired: pr.kill(); pr.wait(timeout=4)
    except OSError: pass
    log("Mail: Pat for the Mail tab stopped" + (f" ({why})" if why else ""))
def mail_state():
    return {"pat": mail_pat(), "err": mail["err"], "call": wlset["call"]}
def mail_need_pw(role): return (acc.has("admin") or acc.has("oper")) and not role
def mail_get(path):
    """GET /api/mail/<box>[/<mid>[/<file>]] -> (status, JSON or (bytes, content type, file name))"""
    u = urllib.parse.urlsplit(path); parts = [urllib.parse.unquote(x) for x in u.path.split("/")[3:]]
    if not 1 <= len(parts) <= 3 or not mailm.ok_box(parts[0]): return 404, {"error": "not found"}
    if len(parts) >= 2 and not mailm.ok_mid(parts[1]): return 404, {"error": "no such message"}
    if len(parts) == 3 and not mailm.ok_file(parts[2]): return 404, {"error": "no such attachment"}
    mail["used"] = time.time()
    if not mail_pat(): return 503, {"error": "Pat is not running: open the Mail tab again"}
    if len(parts) == 1:
        c, r = PAT.list(parts[0]); return (200, {"box": parts[0], "list": r}) if c == 200 else (c, {"error": r})
    if len(parts) == 2:
        c, r = PAT.get(parts[0], parts[1])
        if c != 200: return c, {"error": r}
        if r["unread"] and PAT.read(parts[0], parts[1], True)[0] == 200: r["unread"] = False
        return 200, r
    html = "html=1" in u.query
    c, d, ct = PAT.file(parts[0], parts[1], parts[2], html)
    if c != 200: return c, {"error": d.decode("utf-8", "replace")}
    return (200, {"html": d.decode("utf-8", "replace")}) if html else (200, (d, "application/octet-stream", parts[2]))
def mail_op(ip, j):
    """POST /api/mail -> (0, result dict) or (status, error)"""
    op = j.get("op")
    if op == "open":
        e = mail_start(); return (0, mail_state()) if not e else (409, e)
    mail["used"] = time.time()
    if not mail_pat(): return 503, "Pat is not running: open the Mail tab again"
    box, mid = j.get("box"), str(j.get("mid") or "")
    if op in ("read", "move", "delete") and not (mailm.ok_box(box) and mailm.ok_mid(mid)): return 400, "bad request"
    if op == "read": c, e = PAT.read(box, mid, j.get("read") is not False)
    elif op == "move":
        if j.get("to") not in ("in", "archive") or j["to"] == box: return 400, "messages can be moved to the Inbox or the Archive"
        c, e = PAT.move(box, mid, j["to"])
    elif op == "delete":
        c, e = PAT.delete(box, mid)
        if c == 200: log(f"Mail: {label_of(ip)} deleted a message from the {mailm.BOX_NAME[box]}")
    elif op == "send":
        m, e = mailm.compose(j)
        if e: return 400, e
        f = j.get("attach_from")                     # a forward: the original's attachments, fetched here
        if isinstance(f, dict) and mailm.ok_box(f.get("box")) and mailm.ok_mid(str(f.get("mid") or "")):
            c, o = PAT.get(f["box"], f["mid"])
            if c != 200: return c, o
            for x in o["files"]:
                c, d, _ = PAT.file(f["box"], f["mid"], x["name"])
                if c != 200: return c, f"{x['name']}: {d.decode('utf-8', 'replace')}"
                m[5].append((x["name"], d))
            if sum(len(d) for _, d in m[5]) > mailm.MAX_BYTES: return 400, f"attachments over {mailm.MAX_BYTES // 1_000_000} MB"
        c, e = PAT.send(*m)
        if c == 200: log(f"Mail: {label_of(ip)} put a message for {', '.join((m[0] + m[1])[:3])}{' …' if len(m[0] + m[1]) > 3 else ''} in the Outbox")
    else: return 400, "bad request"
    return (0, {}) if c == 200 else (c, e)
# ---------------------------------------------------------------- fldigi (mode "DFL" to the panel; ft897_fldigi.py)
# fldigi runs headless (Xvfb) with its own config folder: receive audio from the loopback card (the audio link, as Winlink's
# modems), PTT through this bridge's CAT port (so the transmit locks apply), driven over XML-RPC. It only transmits text the
# operator sends from the panel; it never retunes the radio (the CAT guard answers its frequency / mode / VFO commands itself).
FL_FILE = os.path.join(HERE, "fldigi.json")
FLDEF = {"mode": "OLIVIA-8/500", "f": 1500, "level": -6.0, "afc": True, "sql": True, "rsid": False, "rev": False}
flset = dict(FLDEF)
fl = {"procs": {}, "by": None, "who": "", "since": 0.0, "log": collections.deque(maxlen=60), "err": "", "err_at": 0.0, "stopping": False,
      "up": False, "rx": "", "n": 0, "trx": "RX", "tx_since": 0.0, "q": 0.0, "name": "", "tx_q": "", "gen": 0}
FL_LABEL = {m[0]: m[1] for m in flm.MODES}
FL_MAX_LEVEL = 12.0                  # fldigi plays Olivia, Contestia and the like at about -12 dBFS at most, so Level may boost them
fl_lock = threading.Lock()                     # fl, the processes
fl_rpc_lock = threading.Lock()                 # one XML-RPC call at a time (leaf: nothing else is taken while it's held)
FL_XML, FL_ARQ = a.cat_port + 3000, a.cat_port + 3001          # fldigi's XML-RPC and ARQ ports, 127.0.0.1 only (7533 / 7534)
FL_DIR = os.path.join(HERE, "fldigi-state") if a.dummy else os.path.expanduser("~/.local/state/ft897-fldigi")
FL_FAKE = os.environ.get("FT897_FL_FAKE", "") if a.dummy else ""          # test mode only: a fake fldigi
FL_NULL = a.dummy and os.environ.get("FT897_FL_ALSA") == "null"           # test mode only: real fldigi, no sound (no loopback, no audio link)
def fl_load():
    try:
        with open(FL_FILE) as f: fl_clean(json.load(f))
    except (OSError, ValueError, TypeError): pass
def fl_clean(j):
    ch = []
    if not isinstance(j, dict): return ch
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    if j.get("mode") in flm.NAMES and j["mode"] != flset["mode"]: flset["mode"] = j["mode"]; ch.append("mode")
    if num(j.get("f")) and 200 <= j["f"] <= 2800 and int(j["f"]) != flset["f"]: flset["f"] = int(j["f"]); ch.append("f")
    if num(j.get("level")):
        v = float(max(-30.0, min(FL_MAX_LEVEL, j["level"])))
        if v != flset["level"]: flset["level"] = v; ch.append("level")
    for k in ("afc", "sql", "rsid", "rev"):
        if isinstance(j.get(k), bool) and j[k] != flset[k]: flset[k] = j[k]; ch.append(k)
    return ch
def fl_save():
    try:
        with open(FL_FILE + ".tmp", "w") as f: json.dump(flset, f)
        os.replace(FL_FILE + ".tmp", FL_FILE)
    except OSError as e: log(f"fldigi.json not saved: {e}")
def fl_missing():
    if FL_FAKE: return ""
    if not shutil.which(a.fldigi): return "fldigi is not installed (sudo apt install --no-install-recommends fldigi xvfb)"
    if not shutil.which("xvfb-run"): return "Xvfb is not installed (sudo apt install --no-install-recommends xvfb)"
    if not FL_NULL and not os.path.exists("/proc/asound/Loopback"): return "the loopback sound card is not there (pi/winlink-install.sh adds it)"
    if not os.path.exists(SHIM) and not shutil.which("cc"): return "a C compiler is needed once (sudo apt install build-essential)"
    return ""
def fl_port_check():
    """A few seconds after fldigi starts: its XML-RPC port (which can make it transmit) must be open to this Pi only.
    fldigi 4.2 listens on every network whatever --xmlrpc-server-address says; localonly.so keeps it here, and this checks."""
    for _ in range(15):
        time.sleep(1)
        if not fl_running(): return
        L = tcp_listeners(FL_XML)
        if L:
            bad = [x for x in L if x not in ("127.0.0.1", "::1")]
            if bad:
                why = f"fldigi's control port {FL_XML} was open to the network ({', '.join(bad)}): stopped"
                log("fldigi: " + why); fl_set(False, why); fl_err(why)
            return
def fl_running():
    with fl_lock: return bool(fl["procs"])
def fl_mine():
    """The radio is keyed by fldigi (its Hamlib, a CAT client on this Pi: the only one while fldigi runs)."""
    return bool(st["keyed"] and st["fl"] and (st["keyed_by"] or "").startswith("127.0.0.1"))
def fl_rpc(fn, *args, timeout=2.0):
    """One XML-RPC call to fldigi: fn as "modem.get_name". -> the answer; raises OSError / xmlrpc Fault."""
    with fl_rpc_lock:
        f = flm.proxy(FL_XML, timeout)
        for part in fn.split("."): f = getattr(f, part)
        return f(*args)
def fl_try(fn, *args):
    try: return fl_rpc(fn, *args)
    except (OSError, xmlrpc.client.Error) as e: return e
def fl_err(why):
    fl["err"] = why; fl["err_at"] = time.time()
def fl_reader(name, pr, gen):
    for line in iter(pr.stdout.readline, b""):
        t = line.decode(errors="replace").rstrip()
        if not t or re.search(r"jack|Jack|JackShm|ALSA lib|xkbcomp|XKEYBOARD|Errors from xkbcomp|Could not resolve keysym", t): continue
        fl["log"].append(f"{time.strftime('%H:%M:%S')} {name}: {t[:200]}")
    rc = pr.wait()
    with fl_lock: mine = fl["procs"].get(name) is pr and fl["gen"] == gen; stopping = fl["stopping"]
    if mine and not stopping:
        fl_err(f"{name} stopped (exit {rc}): see its log"); log(f"fldigi: {name} stopped (exit {rc})")
        threading.Thread(target=fl_set, args=(False, f"{name} stopped"), daemon=True).start()
def fl_spawn(name, cmd, env=None):
    """(fl_lock held) -> "" or the error"""
    try: pr = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True, env=env, cwd=FL_DIR)
    except OSError as e: return f"{name} could not start: {e}"
    fl["procs"][name] = pr; threading.Thread(target=fl_reader, args=(name, pr, fl["gen"]), daemon=True).start(); return ""
def fl_kill(procs):
    for pr in procs:
        if pr.poll() is None:
            try: os.killpg(pr.pid, signal.SIGTERM)                   # (xvfb-run: fldigi and Xvfb with it)
            except OSError: pass
    for pr in procs:
        try: pr.wait(timeout=4)
        except subprocess.TimeoutExpired:
            try: os.killpg(pr.pid, signal.SIGKILL)
            except OSError: pass
def fl_audio_cmd():
    return [sys.executable, "-u", os.path.join(HERE, "ft897-winlink-audio.py"), "--port", str(a.audio_port), "--name", "fldigi on the Pi",
            "--gain-db", f"{flset['level']:g}"]
def fl_take_audio(stop_voice, why):
    """The audio link for fldigi's loopback: a voice client there is stopped (if allowed). -> "" or why not"""
    with lock: aud = st["audio"]; voice = bool(aud is not None and (st.get("client") or {}).get("voice") is not False)
    if aud is None: return ""
    if not stop_voice: return "the voice client is connected: fldigi needs the audio link (stop the voice client first)"
    if voice: audio_send(b"C", json.dumps({"act": "quit"}).encode())
    else: drop_audio(aud, why)
    for _ in range(30):
        if st["audio"] is None: break
        time.sleep(0.1)
    if st["audio"] is not None: drop_audio(st["audio"], why)
    return ""
def fl_on(ip=None, stop_voice=False):
    """Into the fldigi mode on the dial frequency shown now. -> (code, message)"""
    if not RADIO.caps["lsb"]: return 1, "this radio has no fldigi mode yet"
    if st["fl"] and fl_running(): return 0, ""
    if st["keyed"]: return 1, "transmitting"
    why = radio_mode_busy() or fl_missing()
    if why: return 1, why
    d = dig_upper()
    if d == 4: return 1, "the radio's DIG is USER-L (menu 038): set it to USER-U for fldigi"
    if d is None and KNOWN: return 1, "the radio's DIG menu could not be read: is the radio on?"
    if d is not None and d != 5: return 1, "set the radio's menu 038 DIG MODE to USER-U first"
    if rig.cmd("s")[1].get("Split") == "1": return 1, "switch split off first"
    if not FL_NULL:
        why = fl_take_audio(stop_voice, "fldigi started")
        if why: return 1, why
    if st["lsb"]: lsb_leave(True, "fldigi chosen")
    if st["cw"]: cw_leave(True, "fldigi chosen")
    if st["kb"]: kb_set(False, "fldigi chosen")
    if st["dv"]: dv_set(False, "fldigi chosen")
    if st["sv"]: sv_set(False, "fldigi chosen")
    if st["rx"]: rx_set(False, "fldigi chosen")
    r = rig.cmd("M PKTUSB 0")[0]
    if r != 0: return r, f"the radio refused \"M PKTUSB 0\" (RPRT {r})"
    simplex("fldigi")
    with lock: st["rig"]["mode"] = "PKTUSB"
    cfgd, home = os.path.join(FL_DIR, "config"), os.path.join(FL_DIR, "home")
    try:
        for p_ in (cfgd, home): os.makedirs(p_, exist_ok=True)
        rc = 'pcm.!default {\n type asym\n capture.pcm "null"\n playback.pcm "null"\n}\n' if FL_NULL else flm.asoundrc(LOOP_IN.replace("plughw:", "hw:"), LOOP_OUT.replace("plughw:", "hw:"))
        call = (wlset.get("call") or apset.get("call") or "").split("-")[0]
        for fn, txt in ((os.path.join(home, ".asoundrc"), rc), (os.path.join(cfgd, "fldigi_def.xml"), flm.def_xml(a.cat_port, call, flset["rsid"])),
                        (os.path.join(cfgd, "fldigi.prefs"), flm.prefs(flset["mode"], flset["f"], flset["afc"], flset["sql"]))):
            with open(fn, "w") as f: f.write(txt)
    except OSError as e: return 1, f"fldigi's settings could not be written: {e}"
    env = dict(os.environ, HOME=home)
    if not FL_FAKE:                                 # fldigi's XML-RPC port on this Pi only (see fl_port_check)
        e = wl_shim()
        if e: return 1, e
        env["LD_PRELOAD"] = SHIM
    cmd = ([sys.executable, "-u", FL_FAKE, str(FL_XML), str(a.cat_port), str(a.audio_port)] if FL_FAKE else
           ["xvfb-run", "-a", a.fldigi, "--config-dir", cfgd, "--xmlrpc-server-address", "127.0.0.1", "--xmlrpc-server-port", str(FL_XML),
            "--arq-server-address", "127.0.0.1", "--arq-server-port", str(FL_ARQ)])
    with fl_lock:
        fl["gen"] += 1; fl.update(err="", stopping=False, by=ip, since=time.time(), up=False, rx="", n=0, trx="RX", tx_since=0.0, q=0.0, name="", who="")
        fl["log"].clear()
        e = "" if FL_NULL or FL_FAKE and not os.environ.get("FT897_FL_AUDIO") else fl_spawn("audio", fl_audio_cmd())
        e = e or fl_spawn("fldigi", cmd, env)
    if e: fl_set(False, e); fl_err(e); return 1, e
    with lock: st["fl"] = True; st["fl_at"] = time.time()
    threading.Thread(target=fl_port_check, daemon=True).start()
    log(f"fldigi mode on ({FL_LABEL.get(flset['mode'], flset['mode'])}, {flset['f']} Hz)" + (f" by {label_of(ip)}" if ip else ""))
    return 0, ""
def fl_set(on, why=""):
    """Only off: fldigi stopped, the radio let go if it was keyed by it."""
    if on: return fl_on()
    with lock: was = st["fl"]; st["fl"] = False; st["fl_at"] = time.time()
    with fl_lock:
        procs = list(fl["procs"].values()); fl["stopping"] = True
    if not was and not procs: return
    mine = st["keyed"] and (st["keyed_by"] or "").startswith("127.0.0.1")
    if procs:
        try: fl_rpc("main.abort", timeout=0.5)
        except (OSError, xmlrpc.client.Error): pass
    fl_kill(procs)
    with fl_lock: fl["procs"].clear(); fl["up"] = False; fl["trx"] = "RX"
    if mine and st["keyed"]: rig.cmd("T 0"); set_keyed(False, None, "fldigi stopped")
    log("fldigi mode off" + (f" ({why})" if why else ""))
def fl_restart_audio():
    """A new transmit level: the audio link again with the new gain (not while transmitting)."""
    if FL_NULL or FL_FAKE and not os.environ.get("FT897_FL_AUDIO"): return
    with fl_lock: old = fl["procs"].pop("audio", None)
    if old: fl_kill([old])
    with fl_lock:
        if st["fl"]: e = fl_spawn("audio", fl_audio_cmd())
        else: e = ""
    if e: fl_err(e)
def fl_apply():
    """The running fldigi follows the settings."""
    for fn, v in (("modem.set_by_name", flset["mode"]), ("modem.set_carrier", flset["f"]), ("main.set_afc", flset["afc"]), ("main.set_squelch", flset["sql"]),
                  ("main.set_rsid", flset["rsid"]), ("main.set_reverse", flset["rev"])):
        r = fl_try(fn, v)
        if isinstance(r, Exception): fl["log"].append(f"{time.strftime('%H:%M:%S')} bridge: {fn} failed: {r}"); return False
    return True
def fl_loop():
    """While the mode is on: fldigi's state and the text it decodes, twice a second. A transmission the bridge refused (a safety
    lock) is stopped in fldigi too, so it doesn't sit there 'transmitting' into nothing."""
    while True:
        time.sleep(0.5)
        if not st["fl"]:
            continue
        if not fl["up"]:
            if time.time() - fl["since"] > 40: fl_err("fldigi did not answer within 40 s: see its log"); fl_set(False, "fldigi did not start"); continue
            if isinstance(fl_try("fldigi.version"), Exception): continue
            fl["up"] = fl_apply(); continue
        try:
            trx = fl_rpc("main.get_trx_state"); n = fl_rpc("text.get_rx_length")
            if n < fl["n"]: fl["n"] = 0
            if n > fl["n"]:
                t = flm.text_of(fl_rpc("text.get_rx", fl["n"], min(n - fl["n"], 4000))); fl["n"] = n
                t = re.sub(r"\n?=+\nRead macros from: [^\n]*\n=+\n", "\n", t)        # (fldigi's own start-up banner)
                fl["rx"] = (fl["rx"] + t)[-6000:]
            fl["q"] = round(float(fl_rpc("modem.get_quality")), 1); fl["name"] = fl_rpc("modem.get_name")
            c = int(fl_rpc("modem.get_carrier"))
            if flset["rsid"] and fl["name"] != flset["mode"] and fl["name"] in flm.NAMES and not fl_mine():   # RxID found a station:
                flset["mode"] = fl["name"]                                             # fldigi switched to it; follow, don't undo
                if 200 <= c <= 2800: flset["f"] = c
                fl_save(); log(f"fldigi: RxID found {FL_LABEL.get(fl['name'], fl['name'])} at {c} Hz")
            elif flset["afc"] and 200 <= c <= 2800: flset["f"] = c                  # (the display follows AFC; saved with the next change)
        except (OSError, xmlrpc.client.Error, ValueError, TypeError) as e:
            fl["log"].append(f"{time.strftime('%H:%M:%S')} bridge: fldigi not answering: {str(e)[:120]}"); continue
        now = time.time()
        if trx == "TX" and fl["trx"] != "TX": fl["tx_since"] = now; fl["sent_at"] = now
        fl["trx"] = trx
        if trx == "TX":                                # idle with nothing typed for 30 s (a page that went away): back to receive
            d = fl_try("tx.get_data")
            if not isinstance(d, Exception) and flm.text_of(d).strip(): fl["sent_at"] = now
            if now - fl.get("sent_at", now) > 30 and fl_mine():
                fl_try("text.add_tx", "^r"); fl["sent_at"] = now; log("fldigi: nothing to send for 30 s, back to receive")
        if trx == "TX" and not fl_mine() and now - fl["tx_since"] > 3:
            why = (st.get("safety") or {}).get("why", "") if now - (st.get("safety") or {}).get("at", 0) < 10 else ""
            fl_try("main.abort"); fl_try("main.rx")
            fl_err("the radio was not keyed" + (f": {why}" if why else ": a safety lock, or another computer has it (see the log)"))
            log("fldigi: transmission stopped, the radio was not keyed")
def fl_op(ip, j, admin=False):
    op = j.get("op")
    if op == "set":
        if cfg["locks"].get("txaudio") and not admin and "level" in j: return 1, "the transmit audio settings are locked by the administrator"
        if fl_mine() and any(k in j for k in ("mode", "f", "level")): return 1, "not while transmitting"
        ch = fl_clean(j)
        if ch: fl_save()
        if st["fl"] and fl["up"] and any(k in ch for k in ("mode", "f", "afc", "sql", "rsid", "rev")): fl_apply()
        if "level" in ch and st["fl"]: fl_restart_audio()
        return 0, ""
    if op == "tune":                                   # a click on the waterfall
        if fl_mine(): return 1, "not while transmitting"
        try: f = int(round(float(j.get("f"))))
        except (TypeError, ValueError): return 1, "bad frequency"
        if not 200 <= f <= 2800: return 1, "out of the passband (200-2800 Hz)"
        flset["f"] = f; fl_save()
        if st["fl"] and fl["up"]: fl_try("modem.set_carrier", f)
        return 0, {"f": f}
    if op == "clear":
        fl["rx"] = ""
        if st["fl"] and fl["up"]: fl_try("text.clear_rx"); fl["n"] = 0
        return 0, ""
    if op == "stop":                                   # stop sending now (what is queued is dropped)
        if st["fl"] and fl["up"]: fl_try("main.abort"); fl_try("text.clear_tx"); fl_try("main.rx")
        return 0, ""
    if not st["fl"]: return 1, "choose the fldigi mode first"
    if not fl["up"]: return 1, "fldigi is still starting"
    if op == "text":                                   # queue text, transmit it, back to receive after it (unless "more": true)
        t = flm.clean_text(j.get("text"))
        if not t.strip(): return 1, "nothing to send"
        if st["keyed"] and not fl_mine(): return 1, f"already keyed by {st['keyed_by']}"
        why = acc.mode_reason("DFL") or (tx_block() if not st["keyed"] else "")
        if why: return 1, why
        r = fl_try("text.add_tx", t + ("" if j.get("more") else " ^r"))
        if isinstance(r, Exception): return 1, f"fldigi: {r}"
        if fl["trx"] != "TX":
            r = fl_try("main.tx")
            if isinstance(r, Exception): return 1, f"fldigi: {r}"
            fl["tx_since"] = time.time()
        fl["who"] = host_name(ip); fl["err"] = ""
        log(f"fldigi: {len(t)} characters to send ({fl['who']})")
        return 0, ""
    if op == "rx":                                     # back to receive after what is queued
        fl_try("text.add_tx", "^r"); return 0, ""
    return 1, "unknown fldigi command"
def fl_state():
    now = time.time()
    with fl_lock: procs = {k: v.poll() is None for k, v in fl["procs"].items()}
    return {**flset, "on": bool(st["fl"]), "up": fl["up"], "alive": procs, "trx": fl["trx"], "keyed": fl_mine(), "rx": fl["rx"][-3000:], "q": fl["q"],
            "name": fl["name"], "width": flm.WIDTH.get(flset["mode"], 500), "modes": [[m[0], m[1], m[2]] for m in flm.MODES],
            "err": fl["err"] if now - fl["err_at"] < 15 else "", "log": list(fl["log"])[-12:], "missing": fl_missing(), "who": fl["who"]}
# ---------------------------------------------------------------- packet terminal: connected-mode AX.25 to a BBS or node (ft897_agw.py)
# Dire Wolf on the loopback card (like APRS and Winlink over packet), the bridge as its AGW client. The radio is on one FM simplex
# frequency (2 m / 70 cm, 1200 baud). Nothing is sent except what the operator does: connect, a line typed, disconnect (and the
# acknowledgements AX.25 needs while connected). Our call isn't registered with Dire Wolf, so it never answers a connect itself.
PK_FILE = os.path.join(HERE, "packet.json")
PKDEF = {"call": "", "freq": 145010000, "drive": -12.0, "target": "", "via": "", "monitor": True, "v20": False, "retry": False}
PK_FRACK, PK_RETRY = 4, 8                       # Dire Wolf waits FRACK x (2 x digipeaters + 1) s for an answer, RETRY times
def pk_patience():
    """Seconds one connect attempt can take: each digipeater adds two hops of airtime each way (Dire Wolf's own sum), plus slack."""
    n = len([x for x in pkset["via"].split(",") if x])
    return PK_FRACK * (2 * n + 1) * (PK_RETRY + 1) + 30
PK_TRIES = 4                                    # Keep trying: a connect that gets no answer is sent again, up to 4 attempts in all
pkset = dict(PKDEF)
pk = {"procs": {}, "by": None, "since": 0.0, "log": collections.deque(maxlen=60), "err": "", "stopping": False, "agw": None,
      "conn": None, "want": None, "term": "", "mon": collections.deque(maxlen=200), "active": 0.0, "queued": 0, "gen": 0}
pk_lock = threading.Lock()
PK_AGW = 18011 if a.dummy else 8001                 # Dire Wolf's AGW port for the terminal, 127.0.0.1 only (localonly.so)
PK_FAKE = os.environ.get("FT897_PK_FAKE", "") if a.dummy else ""          # test mode only: a fake Dire Wolf (AGW only)
PK_NULL = a.dummy and os.environ.get("FT897_PK_ALSA") == "null"           # test mode only: real Dire Wolf, no sound (no loopback, no audio link)
PK_IDLE = 1800                                      # connected with nothing typed for this long: disconnect
# Nearby Winlink packet gateways (Pat's copy of Winlink's list) and the packet stations heard (Dire Wolf's monitor, kept in packet-heard.json)
PK_RMS = os.environ.get("FT897_RMSLIST", "") if a.dummy else os.path.expanduser("~/.local/share/pat/rmslist.json")
PK_HEARD_FILE = os.path.join(HERE, "packet-heard.json")
def _pk_heard_load():
    try:
        with open(PK_HEARD_FILE) as f: return pkd.Heard(json.load(f))
    except (OSError, ValueError, TypeError): return pkd.Heard()
pk_heard = _pk_heard_load(); pk_gw = {"key": None, "list": [], "err": "", "refreshing": False, "refreshed": 0.0, "note": "", "dirty": False}
def pk_heard_save():
    try:
        with open(PK_HEARD_FILE + ".tmp", "w") as f: json.dump(pk_heard.dump(), f)
        os.replace(PK_HEARD_FILE + ".tmp", PK_HEARD_FILE)
    except OSError as e: log(f"packet-heard.json not saved: {e}")
def pk_gateways():
    """The nearby gateways: Pat's list read again only when Pat has downloaded a new one, worked out again when it, the
    position or the stations heard change."""
    here = my_ll(); calls = frozenset(pk_heard.calls())
    try: mt = os.path.getmtime(PK_RMS) if PK_RMS else 0
    except OSError: mt = 0
    if pk_gw.get("mt") != mt: pk_gw["mt"] = mt; pk_gw["data"], pk_gw["load_err"] = pkd.load(PK_RMS) if PK_RMS else (None, "Pat's gateway list is not found")
    key = (mt, here, calls)
    if key != pk_gw["key"]:
        if pk_gw["data"] is None: pk_gw["list"], e = [], pk_gw["load_err"]
        else: pk_gw["list"], e = pkd.gateways(pk_gw["data"], here, calls)
        pk_gw["err"] = e or ""; pk_gw["key"] = key
    return pk_gw["list"]
def pk_gw_refresh():
    """Pat downloads Winlink's current gateway list (winlink.org)."""
    pk_gw["refreshing"] = True; pk_gw["note"] = ""
    try:
        if a.dummy: time.sleep(0.5); pk_gw["note"] = "test mode: not downloaded"
        else:
            r = subprocess.run([pat_bin(), "rmslist", "-d", "-m", "packet"], capture_output=True, timeout=90, text=True)
            pk_gw["note"] = "" if r.returncode == 0 else ("Pat: " + ((r.stderr or r.stdout).strip().splitlines() or ["the download failed"])[-1])[:160]
    except (OSError, subprocess.SubprocessError) as e: pk_gw["note"] = f"Pat could not be run: {e}"
    pk_gw["refreshing"] = False; pk_gw["refreshed"] = time.time(); pk_gw["key"] = None
    log("packet: gateway list refreshed" + (f" ({pk_gw['note']})" if pk_gw["note"] else ""))
def pk_load():
    try:
        with open(PK_FILE) as f: pk_clean(json.load(f))
    except (OSError, ValueError, TypeError): pass
def pk_clean(j):
    """-> "" or why a value was refused (the others are kept)."""
    if not isinstance(j, dict): return ""
    why = ""
    if "call" in j:
        c = str(j.get("call") or "").strip().upper()
        if c == "" or agw.good_call(c): pkset["call"] = c
        else: why = f"{c}: not a call sign (e.g. W5PL or W5PL-1)"
    if "freq" in j:
        try: hz = int(round(float(j["freq"])))
        except (TypeError, ValueError): hz = 0
        if 144000000 <= hz <= 148000000 or 222000000 <= hz <= 225000000 or 420000000 <= hz <= 450000000: pkset["freq"] = hz
        else: why = "1200 baud packet is for 2 m, 1.25 m or 70 cm (FM): give the frequency in MHz, e.g. 145.010"
    if isinstance(j.get("drive"), (int, float)) and not isinstance(j.get("drive"), bool): pkset["drive"] = float(max(-30, min(0, j["drive"])))
    if "target" in j:
        c = str(j.get("target") or "").strip().upper()
        if c == "" or agw.good_call(c): pkset["target"] = c
        else: why = why or f"{c}: not a call sign"
    if "via" in j:
        v = [x for x in re.split(r"[\s,]+", str(j.get("via") or "").strip().upper()) if x]
        if len(v) <= 7 and all(agw.good_call(x) for x in v): pkset["via"] = ",".join(v)
        else: why = why or "via: up to 7 call signs (digipeaters or nodes), separated by commas"
    for k in ("monitor", "v20", "retry"):
        if isinstance(j.get(k), bool): pkset[k] = j[k]
    return why
def pk_save():
    try:
        with open(PK_FILE + ".tmp", "w") as f: json.dump(pkset, f)
        os.replace(PK_FILE + ".tmp", PK_FILE)
    except OSError as e: log(f"packet.json not saved: {e}")
def pk_missing():
    if PK_FAKE: return ""
    if not shutil.which("direwolf"): return "Dire Wolf is not installed (sudo apt install direwolf)"
    if not a.dummy and not os.path.exists("/proc/asound/Loopback"): return "the loopback sound card is not there (pi/winlink-install.sh adds it)"
    if not os.path.exists(SHIM) and not shutil.which("cc"): return "a C compiler is needed once (sudo apt install build-essential)"
    return ""
def pk_running():
    with pk_lock: return bool(pk["procs"])
def pk_conf():
    L = ["ADEVICE null null" if PK_NULL else "ADEVICE plughw:Loopback,1,0 plughw:Loopback,0,1", "ARATE 48000", "ACHANNELS 1", "CHANNEL 0", f"MYCALL {pkset['call']}", "MODEM 1200",
         f"PTT RIG 2 localhost:{a.cat_port}", "TXDELAY 30", "TXTAIL 10", f"AGWPORT {PK_AGW}", "KISSPORT 0", "PACLEN 128", "MAXFRAME 4",
         f"FRACK {PK_FRACK}", f"RETRY {PK_RETRY}"]
    if pkset["v20"] and pkset["target"]: L.append(f"V20 {pkset['target']}")                # an old BBS that only knows AX.25 2.0
    return "\n".join(L) + "\n"
def pk_term(t):
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    t = "".join(ch for ch in t if ch in "\n\t" or " " <= ch <= "~" or ch >= "\xa0")
    with pk_lock: pk["term"] = (pk["term"] + t)[-20000:]
pk_raw = collections.deque(maxlen=16)                 # [time, "Via A,B <", "Via A*,B <"] from raw frames not yet matched to a monitor line

def pk_mark(line):
    """(pk_lock held) A received monitor line with a * after each digipeater that had already repeated the frame (from the raw frame Dire Wolf
    sends next to it), e.g. "Via DIGI1*,DIGI2": the last starred one is the station actually heard."""
    now = time.time()
    for r in list(pk_raw):                              # (oldest first)
        if now - r[0] < 2 and r[1] in line:
            pk_raw.remove(r); return line.replace(r[1], r[2], 1)
    return line

def pk_raw_frame(data):
    a = agw.addrs(data[1:])
    if not a or not any(h for _, h in a[2]): return
    frm, to, digis = a
    plain = f"Fm {frm} To {to} Via {','.join(c for c, _ in digis)} <"
    marked = f"Fm {frm} To {to} Via {','.join(c + '*' if h else c for c, h in digis)} <"
    with pk_lock: pk_raw.append([time.time(), plain, marked])       # (Dire Wolf sends it just before the monitor line)

def pk_frame(kind, frm, to, data):
    """From Dire Wolf's AGW port (its reader thread)."""
    if kind == "K": return pk_raw_frame(data)
    txt = data.decode("latin-1", "replace")
    if kind == "C":
        with pk_lock: pk["conn"] = {"call": frm, "since": time.time()}; pk["want"] = None; pk["active"] = time.time()
        pk_term("\n" + txt.strip("\0 \r\n") + "\n"); log(f"packet: connected to {frm}")
    elif kind == "D":
        with pk_lock: pk["active"] = time.time()
        pk_term(txt)
    elif kind == "d":
        with pk_lock:
            was = pk["conn"]; want = pk["want"]; pk["conn"] = None
            again = not was and want and pkset["retry"] and want.get("tries", 1) < PK_TRIES and want["call"] == frm
            pk["want"] = dict(want, tries=want.get("tries", 1) + 1, at=time.time()) if again else None
        pk_term("\n" + txt.strip("\0 \r\n") + "\n"); log(f"packet: disconnected from {frm}" + ("" if was else " (no connection)"))
        if again:                 # Keep trying: a slow path (a digipeater) often answers late; a fresh connect picks it up
            pk_term(f"*** no answer yet: trying again ({want.get('tries', 1) + 1} of {PK_TRIES}) ...\n")
            threading.Timer(3, pk_again, args=(frm,)).start()
    elif kind in "UIST":
        if kind != "T" and pk_heard.frame(frm, to, txt, pkset["freq"], time.time(), {pkset["call"]}): pk_gw["dirty"] = True
        if pkset["monitor"] or kind == "T":
            line = f"{time.strftime('%H:%M:%S')} " + txt.strip("\0 \r\n").replace("\r", " ")[:300]
            with pk_lock: pk["mon"].append(pk_mark(line) if kind != "T" else line)          # (T: our own, not repeated yet)
    elif kind == "y":
        try: pk["queued"] = struct.unpack("<I", data[:4])[0]
        except struct.error: pass
def pk_again(call):
    """Keep trying: the next connect attempt (unless Disconnect was pressed, or it connected, meanwhile)."""
    with pk_lock: c = pk["agw"]; want = pk["want"]; conn = pk["conn"]
    if not c or conn or not want or want["call"] != call: return
    why = acc.mode_reason("FM") or tx_block()
    if why:
        with pk_lock: pk["want"] = None
        pk_term(f"*** not trying again: {why}\n"); return
    v = [x for x in pkset["via"].split(",") if x]
    try:
        if v: c.send("v", pkset["call"], call, agw.via(v))
        else: c.send("C", pkset["call"], call)
    except OSError as e:
        with pk_lock: pk["want"] = None
        pk_term(f"*** not trying again: Dire Wolf: {e}\n"); return
    log(f"packet: connecting to {call}" + (f" via {','.join(v)}" if v else "") + f" again (try {want.get('tries')} of {PK_TRIES})")
def pk_closed(why):
    with pk_lock: mine = not pk["stopping"]; pk["agw"] = None; pk["conn"] = None
    if mine and pk_running():
        pk["err"] = f"Dire Wolf's AGW link ended ({why}): stopped"; log("packet: " + pk["err"])
        threading.Thread(target=pk_stop, args=("Dire Wolf ended",), daemon=True).start()
def pk_reader(name, pr, gen):
    seen = [False]
    for line in iter(pr.stdout.readline, b""):
        t = line.decode(errors="replace").rstrip()
        if name == "direwolf": t = dw_line(t, seen) or ""
        if t: pk["log"].append(f"{time.strftime('%H:%M:%S')} {name}: {t[:200]}")
    rc = pr.wait()
    with pk_lock: mine = pk["procs"].get(name) is pr and pk["gen"] == gen; stopping = pk["stopping"]
    if mine and not stopping:
        pk["err"] = f"{name} stopped (exit {rc}): see its log"; log(f"packet: {name} stopped (exit {rc})")
        threading.Thread(target=pk_stop, args=(f"{name} stopped",), daemon=True).start()
def pk_spawn(name, cmd, env=None):
    """(pk_lock held) -> "" or the error"""
    try: pr = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True, env=env, cwd=XARA_STATE)
    except OSError as e: return f"{name} could not start: {e}"
    pk["procs"][name] = pr; threading.Thread(target=pk_reader, args=(name, pr, pk["gen"]), daemon=True).start(); return ""
def pk_start(ip, stop_voice=False):
    if pk_running(): return 0, ""
    why = radio_mode_busy() or pk_missing()
    if why: return 1, why
    if not pkset["call"]: return 1, "enter your call sign first"
    if st["keyed"]: return 1, "transmitting"
    why = fl_take_audio(stop_voice, "the packet terminal started")
    if why: return 1, why.replace("fldigi", "the packet terminal")
    if st["lsb"]: lsb_leave(False, "packet terminal started")
    if st["cw"]: cw_leave(False, "packet terminal started")
    for k, f in (("kb", kb_set), ("sv", sv_set), ("rx", rx_set), ("fl", fl_set), ("dv", dv_set)):
        if st[k]: f(False, "packet terminal started")
    for c in (f"F {pkset['freq']}", "M FM 0"):
        r = rig.cmd(c)[0]
        if r != 0: return r, f"the radio refused \"{c}\" (RPRT {r})"
    r, e = simplex()                                    # FM packet on a repeater shift would go elsewhere
    if r != 0: return r, e
    if not PK_FAKE:
        e = wl_shim()
        if e: return 1, e
    os.makedirs(XARA_STATE, exist_ok=True); conf = os.path.join(XARA_STATE, "direwolf-packet.conf")
    with open(conf, "w") as f: f.write(pk_conf())
    env = None if PK_FAKE or (a.dummy and os.path.exists(os.path.join(HERE, "noshim"))) else dict(os.environ, LD_PRELOAD=SHIM)
    dw = [sys.executable, "-u", PK_FAKE, str(PK_AGW)] if PK_FAKE else ["direwolf", "-c", conf, "-t", "0", "-q", "d"]
    with pk_lock:
        pk["gen"] += 1; pk.update(err="", stopping=False, by=ip, since=time.time(), conn=None, want=None, active=time.time(), queued=0, paths={})
        pk["log"].clear()
        e = "" if PK_FAKE or PK_NULL else pk_spawn("audio", [sys.executable, "-u", os.path.join(HERE, "ft897-winlink-audio.py"), "--port", str(a.audio_port),
                                                  "--name", "Packet terminal on the Pi (Dire Wolf)", "--gain-db", f"{pkset['drive']:g}"])
        e = e or pk_spawn("direwolf", dw, env)
    if e: pk["err"] = e; pk_stop(e); return 1, e
    for _ in range(40):                                  # Dire Wolf's AGW port: only on this Pi, then our link to it
        time.sleep(0.25)
        L = tcp_listeners(PK_AGW)
        if L:
            bad = [x for x in L if x not in ("127.0.0.1", "::1")]
            if bad: e = f"Dire Wolf's AGW port {PK_AGW} was open to the network ({', '.join(bad)}): stopped"; break
            try: c = agw.Client(PK_AGW, pk_frame, pk_closed)
            except OSError as x: e = f"Dire Wolf's AGW port: {x}"; continue
            with pk_lock: pk["agw"] = c
            c.send("m"); c.send("k"); e = ""; break       # monitor text, and raw frames (for which digipeater repeated each one)
        if not pk_running(): e = pk["err"] or "Dire Wolf stopped"; break
    else: e = "Dire Wolf's AGW port did not open"
    if e: pk["err"] = e; pk_stop(e); return 1, e
    log(f"packet terminal started by {label_of(ip)} ({pkset['call']}, {pkset['freq'] / 1e6:.4f} MHz)")
    return 0, ""
def pk_stop(why=""):
    with pk_lock:
        if not pk["procs"]: return
        pk["stopping"] = True; procs = dict(pk["procs"]); c = pk["agw"]; conn = pk["conn"]
    if c and conn:                                       # say goodbye properly (a DISC frame), briefly
        try: c.send("d", pkset["call"], conn["call"])
        except OSError: pass
        for _ in range(20):
            if pk["conn"] is None: break
            time.sleep(0.1)
    if c: c.close()
    for name in ("direwolf", "audio"):
        pr = procs.get(name)
        if pr and pr.poll() is None:
            try: pr.terminate()
            except OSError: pass
    for pr in procs.values():
        try: pr.wait(timeout=4)
        except subprocess.TimeoutExpired:
            try: pr.kill()
            except OSError: pass
    with pk_lock: pk["procs"].clear(); pk["by"] = None; pk["agw"] = None; pk["conn"] = None; pk["want"] = None
    if st["keyed"] and (st["keyed_by"] or "").startswith("127.0.0.1"): rig.cmd("T 0"); set_keyed(False, None, "packet terminal stopped")
    log("packet terminal stopped" + (f" ({why})" if why else ""))
def pk_loop():
    """A connection nobody has typed into for 30 minutes is closed; a connect attempt that never answered is given up."""
    while True:
        time.sleep(5)
        if pk_gw["dirty"] and time.time() - pk_gw.get("saved", 0) > 60: pk_gw["dirty"] = False; pk_gw["saved"] = time.time(); pk_heard_save()
        with pk_lock: c = pk["agw"]; conn = pk["conn"]; want = pk["want"]; act = pk["active"]
        if not c: continue
        if conn and time.time() - act > PK_IDLE:
            pk_term("\n*** nothing typed for 30 minutes: disconnecting\n")
            try: c.send("d", pkset["call"], conn["call"])
            except OSError: pass
            with pk_lock: pk["active"] = time.time()
        if want and not conn and time.time() - want["at"] > pk_patience():
            with pk_lock: pk["want"] = None
def pk_op(ip, j):
    op = j.get("op")
    if op == "gw_refresh":                             # Pat downloads Winlink's gateway list again (at most every 10 minutes)
        if pk_gw["refreshing"]: return 0, "already downloading"
        if time.time() - pk_gw["refreshed"] < 600: return 0, "downloaded less than 10 minutes ago"
        threading.Thread(target=pk_gw_refresh, daemon=True).start(); return 0, "downloading Winlink's gateway list"
    if op == "use":                                    # a station from the gateway or heard list: the terminal's target (and frequency)
        if pk["conn"] or pk["want"]: return 1, "disconnect first"
        ch = {"target": j.get("call")}
        if j.get("freq") and int(j["freq"]) != pkset["freq"]: ch["freq"] = j["freq"]
        why = pk_clean(ch); pk_save()
        if why: return 1, why
        if "freq" in ch and pk_running(): return 0, "frequency saved: stop and start the terminal to go there"
        return 0, ""
    if op == "heard_clear":
        pk_heard.s.clear(); pk_heard_save(); pk_gw["key"] = None; return 0, ""
    if op == "set":
        if pk["conn"] and any(k in j and j[k] != pkset[k] for k in ("call", "freq", "drive", "v20")): return 1, "disconnect first"
        why = pk_clean(j); pk_save()
        if why: return 1, why
        if pk_running() and any(k in j for k in ("call", "freq", "drive", "v20")): return 0, "saved: stop and start the terminal to use them"
        return 0, ""
    if op == "start": return pk_start(ip, j.get("stop_voice") is True)
    if op == "stop": threading.Thread(target=pk_stop, args=(f"by {label_of(ip)}",), daemon=True).start(); return 0, ""
    if op == "clear":
        with pk_lock: pk["term"] = ""; pk["mon"].clear()
        return 0, ""
    with pk_lock: c = pk["agw"]; conn = pk["conn"]; want = pk["want"]
    if not c: return 1, "start the packet terminal first"
    if op == "connect":
        if conn: return 1, f"already connected to {conn['call']}"
        why = pk_clean({k: j[k] for k in ("target", "via") if k in j})
        if why: return 1, why
        pk_save()
        if not pkset["target"]: return 1, "whom to connect to? (a BBS or node call sign)"
        why = acc.mode_reason("FM") or tx_block()
        if why: return 1, why
        old = (pk.get("paths") or {}).get(pkset["target"])
        if old is not None and old != pkset["via"]:
            # Dire Wolf keeps a link record for each station it has tried, path included, and uses that path again for a later
            # connect to the same station (seen: "via" emptied, SABMs still went out via the old digipeater). Restarting it is
            # the only way to make it forget: a few seconds, nothing is sent.
            pk_term(f"\n*** Dire Wolf remembers the path it used to {pkset['target']} ({old.replace(',', ', ') or 'direct'}): "
                    f"restarting it so the new one is used ...\n")
            log(f"packet: restarting Dire Wolf for a new path to {pkset['target']} ({old or 'direct'} -> {pkset['via'] or 'direct'})")
            pk_stop(f"new path to {pkset['target']}")
            r, e = pk_start(ip)
            if r: return r, e
            with pk_lock: c = pk["agw"]
            if not c: return 1, "Dire Wolf did not come back"
        pk["paths"][pkset["target"]] = pkset["via"]
        v = [x for x in pkset["via"].split(",") if x]
        try:
            if v: c.send("v", pkset["call"], pkset["target"], agw.via(v))
            else: c.send("C", pkset["call"], pkset["target"])
        except OSError as e: return 1, f"Dire Wolf: {e}"
        with pk_lock: pk["want"] = {"call": pkset["target"], "at": time.time()}; pk["active"] = time.time()
        pk_term(f"\n*** connecting to {pkset['target']}" + (f" via {', '.join(v)}" if v else "") + " ...\n")
        log(f"packet: connecting to {pkset['target']}" + (f" via {','.join(v)}" if v else "") + f" ({label_of(ip)})")
        return 0, ""
    if op == "disconnect":
        if not conn and not want: return 1, "not connected"
        if not conn:
            with pk_lock: pk["want"] = None                  # (no more Keep trying attempts)
        try: c.send("d", pkset["call"], (conn or want)["call"])
        except OSError as e: return 1, f"Dire Wolf: {e}"
        return 0, ""
    if op == "send":                                     # a line typed: sent with CR, as terminals do
        if not conn: return 1, "not connected"
        t = str(j.get("text") or "")
        t = "".join(ch for ch in t.replace("\r\n", "\n").replace("\n", "\r") if ch == "\r" or " " <= ch <= "~")[:1000]
        why = acc.mode_reason("FM") or ("" if st["keyed"] else tx_block())
        if why: return 1, why
        try: c.send("D", pkset["call"], conn["call"], (t + "\r").encode("latin-1"))
        except OSError as e: return 1, f"Dire Wolf: {e}"
        with pk_lock: pk["active"] = time.time()
        pk_term(t.replace("\r", "\n") + "\n")
        return 0, ""
    return 1, "unknown packet command"
def pk_state():
    now = time.time()
    with pk_lock:
        on = bool(pk["procs"]); conn = pk["conn"]
        return {**pkset, "on": on, "by": label_of(pk["by"]) if pk["by"] else None, "since": int(now - pk["since"]) if on else 0,
                "conn": {"call": conn["call"], "for": int(now - conn["since"])} if conn else None, "connecting": (pk["want"] or {}).get("call"), "try": (pk["want"] or {}).get("tries", 1),
                "term": pk["term"][-6000:], "mon": list(pk["mon"])[-40:], "queued": pk["queued"], "err": pk["err"], "log": list(pk["log"])[-10:],
                "missing": pk_missing()}
def pk_state_all():
    x = pk_state(); x["dir"] = pk_dir(time.time()); return x
def pk_dir(now):
    gw = pk_gateways(); age = pkd.list_age(PK_RMS) if PK_RMS else None
    return {"gw": gw, "gw_err": pk_gw["err"], "gw_age": int(age) if age is not None else None, "refreshing": pk_gw["refreshing"],
            "note": pk_gw["note"], "heard": [{**e, "ago": int(now - e["last"])} for e in pk_heard.list()]}
# ---------------------------------------------------------------- drive advisor
# Every transmission by Winlink, APRS or one of the Pi's own modes (fldigi, PSK/RTTY, the CW keyer, SSTV) leaves its audio peak and
# the radio's ALC and power readings. From the last ones at the same Drive / Level it suggests a level: down if the audio hit full
# scale (clipping), if ALC is up, or if a lower level gave the same power with less ALC (the radio's power has levelled off: on the
# author's FT-897D at about -8 dBFS peak, power 6/15 with ALC 2-3, where -4 dBFS gave the same power and ALC 5); up if ALC is idle
# and the peaks low. Only advice: the operator applies it (the panel's Use button). FM links (VARA FM, packet, APRS) have no ALC to
# read, and deviation can't be measured here.
ADV_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "drive-advice.json")
ADV_FM = ("fm", "packet", "aprs", "vara-fm")
adv = {"recs": {}, "dirty": False}
adv_lock = threading.Lock()                         # a leaf lock: nothing else is taken while it is held
ADV_MODES = ("fl", "kb", "cw", "sv")              # the Pi's own modes: fldigi, PSK/RTTY, CW keyer, SSTV (their Level settings)
def adv_link():
    if wl_running() and wlset["link"] != "telnet": return wlset["link"]
    if ap_running(): return ap_adv()
    for k in ADV_MODES:
        if st[k]: return k
    return None
def adv_drive(L):
    return float({"aprs": apset["drive"], "aprs-hf": apset["hf_drive"], "vara-fm": vmset["modem"]["fm_drive"], "fl": flset["level"], "kb": kbset["level"], "cw": cwset["level"], "sv": svset["level"]}[L]) \
        if L in ("aprs", "aprs-hf", "vara-fm") + ADV_MODES else wl_drive(L)
def adv_max(L): return FL_MAX_LEVEL if L == "fl" else 0.0
def adv_add(rec, L=None):
    L = L or adv_link()
    if not L or rec["sound"] < 0.3: return                     # (a PTT tail or a blip says nothing)
    rec = dict(rec, t=int(time.time()), drive=adv_drive(L))
    with adv_lock: r = adv["recs"].setdefault(L, []); r.append(rec); del r[:-60]; adv["dirty"] = True
def adv_load():
    try:
        with open(ADV_FILE) as f: j = json.load(f)
        adv["recs"] = {k: [r for r in v if isinstance(r, dict) and isinstance(r.get("peak"), (int, float)) and isinstance(r.get("drive"), (int, float))][-60:]
                       for k, v in (j.get("recs") or {}).items() if isinstance(v, list)}
    except (OSError, ValueError, TypeError, AttributeError): pass
def adv_save():
    with adv_lock:
        if not adv["dirty"]: return
        j = json.dumps({"v": 1, "recs": adv["recs"]}); adv["dirty"] = False
    try:
        with open(ADV_FILE + ".tmp", "w") as f: f.write(j)
        os.replace(ADV_FILE + ".tmp", ADV_FILE)
    except OSError as e: log(f"drive-advice.json not saved: {e}")
def adv_for(L):
    """-> None, or {"n", "drive", "peak", "clip", "alc", "po", "verdict": "few"|"ok"|"lower"|"raise", "suggest", "why"}"""
    with adv_lock: R = list(adv["recs"].get(L) or [])
    if not R: return None
    ALL = R; d = R[-1]["drive"]; R = [r for r in R if r["drive"] == d][-30:]       # only the ones at the Drive used last
    pk = sorted(r["peak"] for r in R); p90 = pk[min(len(pk) - 1, int(len(pk) * 0.9))]
    clip = sum(1 for r in R if r["peak"] >= -0.5)
    al = sorted(r["alc"] for r in R if r.get("alc") is not None); po = [r["po"] for r in R if r.get("po") is not None]
    a80 = al[min(len(al) - 1, int(len(al) * 0.8))] if al else None; amax = al[-1] if al else None
    o = {"n": len(R), "drive": d, "peak": round(p90), "clip": clip, "alc": round(amax * 15) if al else None, "po": round(max(po) * 15) if po else None,
         "fm": L in ADV_FM, "suggest": None}
    lv = lambda x: max(-30.0, min(adv_max(L), d + x))
    need = 3 if L in ADV_MODES else 5               # (keyboard overs are long; Winlink and APRS bursts short)
    if len(R) < need: return dict(o, verdict="few", why=f"only {len(R)} transmission(s) at {d:g} dB so far")
    if clip and (clip >= 2 or clip / len(R) >= 0.05):
        return dict(o, verdict="lower", suggest=lv(-3), why=f"the audio reached full scale (clipping) in {clip} of {len(R)} transmissions")
    if L in ADV_FM:
        return dict(o, verdict="ok", why=f"peaks at {p90:.0f} dBFS, no clipping (FM: deviation can't be measured here; listen on another radio)")
    if a80 is not None and po and amax >= 2 / 15 - 0.01:            # power levelled off: a lower level gave as much with less ALC
        best = None
        for dd in sorted({r["drive"] for r in ALL if r["drive"] <= d - 2}, reverse=True):
            Q = [r for r in ALL if r["drive"] == dd and r.get("po") is not None and r.get("alc") is not None]
            if len(Q) >= 2 and max(r["po"] for r in Q) >= max(po) - 0.5 / 15 and max(r["alc"] for r in Q) < amax - 0.5 / 15:
                best = (dd, round(max(r["po"] for r in Q) * 15), round(max(r["alc"] for r in Q) * 15)); break
        if best:
            return dict(o, verdict="lower", suggest=best[0], why=f"{best[0]:g} dB gave the same power ({best[1]}/15) with ALC only {best[2]}/15 "
                                                                  f"(here {o['alc']}/15): more drive only adds ALC")
    if a80 is not None and a80 >= 4 / 15 - 0.01:
        return dict(o, verdict="lower", suggest=lv(-2), why=f"ALC up to {o['alc']}/15: the radio is compressing the signal")
    if p90 <= -6 and (amax is None or amax <= 1 / 15 + 0.01):
        up = float(min(3, int(-3 - p90)))
        if up >= 1 and d < adv_max(L): return dict(o, verdict="raise", suggest=lv(up), why=f"peaks at {p90:.0f} dBFS" + (" and ALC idle" if al else "") + ": room for more power")
    return dict(o, verdict="ok", why=f"peaks at {p90:.0f} dBFS" + (f", ALC up to {o['alc']}/15" if al else "") + ": about right")
def wl_op(ip, j):
    op = j.get("op")
    if op == "set":
        if wl_running() and any(k in j for k in ("call", "bw", "drive", "link", "fm")): return 1, "stop Winlink first"
        old = dict(wlset); wl_clean(j)
        if wlset != old: wl_save()
        if j.get("call") and wlset["call"] != str(j["call"]).strip().upper(): return 1, "that call sign does not look right"
        return 0, ""
    if op == "start":
        if j.get("link") in WL_LINKS and not wl_running() and j["link"] != wlset["link"]: wlset["link"] = j["link"]; wl_save()
        return wl_start(ip, j.get("stop_voice") is True)
    if op == "stop": threading.Thread(target=wl_stop, args=(f"by {label_of(ip)}",), daemon=True).start(); return 0, ""
    if op == "adv_inject" and a.dummy:             # test mode only: transmissions as if measured
        for r in (j.get("recs") or [])[:60]: adv_add({"sound": 1.0, "dur": 1.0, "avg": -15.0, "po": None, "alc": None, **r}, j.get("link"))
        return 0, ""
    return 1, "unknown Winlink command"

# ---------------------------------------------------------------- APRS on the Pi: Dire Wolf (modem, digipeater, iGate) + this client
# Dire Wolf sits on the loopback card like xara and keys the radio through the bridge's CAT port, so every lock applies. Its network
# ports are off (they can't be limited to this Pi); the bridge talks KISS to it over a pseudo terminal only it can open.
# The VARA modem (VARA page: HF or FM) is the same engine with xara in Dire Wolf's place: it is started by itself (base "vara") and APRS is
# switched on and off on top of it (ap["aprs"]); other programs reach it through the KISS port. The APRS page can still start it all at once.
# Link "vara-hf" instead: xara on HF (VARA HF's KISS broadcasts, always 500 Hz wide), KISS over TCP on 127.0.0.1 only: KISS has no
# password and whoever reaches it can key the radio. xara runs as --hf 500: with a wider setting it sends these without checking
# for a clear channel. No digipeater and no iGate on HF, and the bridge sends the timed beacon itself.
APRS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aprs.json")
APRS_MSGS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aprs-messages.json")
APRS_STNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aprs-stations.json")   # stations heard on the radio, kept across restarts
APRS_BLN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aprs-bulletins.json")    # our own bulletins/announcements and their schedules
KEEP_H = (0, 1, 3, 6, 12, 24, 72, 168, 720)       # forget stations not heard for this many hours (0 = never)
APRS_RUN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "aprs-run") if a.dummy else os.path.expanduser("~/.local/state/ft897-aprs")
TOCALL = "APZYNR"                                  # experimental software id: yaesu-netradio
APDEF = {"call": "", "sym": "/-", "comment": "yaesu-netradio", "beacon": 30, "lat": None, "lon": None, "freq": 144_390_000,
         "path": "WIDE1-1,WIDE2-1", "mode": "FM", "show_is": True, "is_km": 100, "keep_h": 24, "drive": -12,
         "link": "fm", "hf_freq": 7_083_500, "hf_path": "", "hf_beacon": 0, "hf_drive": -12, "hf_listen": True}     # hf_listen: receive only; hf_freq: the dial (USB); the signal is centred 1500 Hz up
AP_LINKS = {"fm": "FM 1200 baud", "vara-hf": "VARA HF", "vara-fm": "VARA FM"}      # (vara-fm: only from the VARA page)
AP_KISS = 18100 if a.dummy else 8100                # xara's KISS port (127.0.0.1) while APRS runs on VARA HF
AP_KISS_IN = 18109 if a.dummy else 8109           # xara's own KISS port while APRS runs over VARA HF: the bridge listens on AP_KISS and passes clients on
AP_2M = 18110 if a.dummy else 8110                 # what a second radio (the AnyTone on the station server) hears on 2 m comes in here, 127.0.0.1 only
AP_FAKE = os.environ.get("FT897_AP_FAKE", "") if a.dummy else ""          # test mode only: a fake xara (KISS only)
apset = dict(APDEF)
ap = {"procs": {}, "by": None, "since": 0.0, "log": collections.deque(maxlen=80), "err": "", "stopping": False, "fd": None, "pty": None,
      "net": None, "net_at": 0.0, "stations": {}, "pk": collections.deque(maxlen=300), "msgs": [], "seq": 1, "bln": {}, "mybln": [], "bln_tx": 0.0, "is_on": False, "unread": 0,
      "echo": None, "dirty": False, "m2": {"on": 0, "n": 0, "t": 0.0}, "link": "fm", "listen": False, "bcn_at": 0.0,
      "aprs": False, "base": "aprs", "freq": 0}                 # echo: our own packet heard back: {"t", "via", "src"}; dirty: stations to save
def ap_link(): return ap["link"] if ap["procs"] and ap["aprs"] else apset["link"]      # the link APRS runs on now, else the one chosen
def ap_hf(): return ap_link() != "fm"
def ap_vara(): return bool(ap["procs"]) and ap["link"] != "fm"                    # the VARA modem runs, with or without APRS
def ap_name(): return "APRS" if ap["base"] == "aprs" else "VARA"                  # what it was started as
def ap_val(k): return apset[("hf_" if ap_hf() else "") + k]       # freq, path, beacon or drive of that link
def ap_echo(p, src):
    """Our own packet came back: repeated by a digipeater (rf), or gated to APRS-IS (is). Proof it got out; not a station."""
    path = p.get("path") or []
    if src == "rf": via = [x.rstrip("*") for x in path if x.endswith("*") and not re.match(r"^WIDE\d|^TRACE|^RELAY", x)] or ["a digipeater"]
    else: via = [path[path.index(q) + 1] for q in path if q.upper() in ("QAR", "QAO", "QAS", "QAC") and path.index(q) + 1 < len(path)] or ["an iGate"]
    with ap_lock:
        ap["echo"] = {"t": time.time(), "via": ", ".join(via), "src": src}
        ap["pk"].append({"t": time.time(), "src": "echo", "line": aprs.tnc2(p)[:240], "kind": "echo", "via": ", ".join(via)})
ap_lock = threading.Lock()
ap_fd_lock = threading.Lock()                     # held to open, read, write or close Dire Wolf's KISS fd, so a stop can't close it under a read or send
def ap_clean(j):
    """Copies valid station settings from j. -> "" or what was wrong"""
    if not isinstance(j, dict): return "bad settings"
    bad = []
    if "call" in j:
        c = str(j["call"] or "").strip().upper()
        if c == "" or re.fullmatch(r"[A-Z0-9]{1,3}[0-9][A-Z]{1,3}(-([0-9]|1[0-5]))?", c): apset["call"] = c
        else: bad.append("call sign (e.g. W5PL-10)")
    if isinstance(j.get("sym"), str) and len(j["sym"]) == 2 and all(33 <= ord(x) <= 126 for x in j["sym"]) and j["sym"][0] in "/\\0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ": apset["sym"] = j["sym"]
    if "comment" in j: apset["comment"] = re.sub(r"[|~\r\n]", " ", str(j["comment"] or ""))[:40]
    if "link" in j:
        if j["link"] in ("fm", "vara-hf"): apset["link"] = j["link"]
        else: bad.append("link")
    for k in ("beacon", "hf_beacon"):
        if isinstance(j.get(k), (int, float)) and not isinstance(j[k], bool): apset[k] = 0 if j[k] <= 0 else int(max(10, min(120, j[k])))
    if "grid" in j and str(j["grid"] or "").strip():
        try: apset["lat"], apset["lon"] = aprs.grid_to_latlon(str(j["grid"]))
        except ValueError: bad.append("grid square (e.g. DM79mp)")
    for k, lo, hi in (("lat", -90, 90), ("lon", -180, 180)):
        if k in j and j[k] is not None:
            try:
                v = float(j[k])
                if lo <= v <= hi: apset[k] = round(v, 5)
                else: bad.append(k)
            except (TypeError, ValueError): bad.append(k)
    if isinstance(j.get("freq"), (int, float)) and 144_000_000 <= j["freq"] <= 148_000_000 or isinstance(j.get("freq"), (int, float)) and 420_000_000 <= j["freq"] <= 450_000_000: apset["freq"] = int(j["freq"])
    elif "freq" in j: bad.append("frequency (2 m or 70 cm)")
    if "hf_freq" in j:
        f = j["hf_freq"]
        if isinstance(f, (int, float)) and not isinstance(f, bool) and 1_800_000 <= f <= 29_700_000: apset["hf_freq"] = int(f)
        else: bad.append("HF frequency (1.8 to 29.7 MHz)")
    for k in ("path", "hf_path"):
        if k not in j: continue
        p = str(j[k] or "").upper().replace(" ", "")
        if p == "" or re.fullmatch(r"([A-Z0-9]{1,6}(-[0-9]{1,2})?)(,[A-Z0-9]{1,6}(-[0-9]{1,2})?){0,2}", p): apset[k] = p
        else: bad.append("path (e.g. WIDE1-1,WIDE2-1)")
    if j.get("mode") in ("FM", "PKT"): apset["mode"] = j["mode"]
    if isinstance(j.get("hf_listen"), bool): apset["hf_listen"] = j["hf_listen"]
    if isinstance(j.get("show_is"), bool): apset["show_is"] = j["show_is"]
    if isinstance(j.get("is_km"), (int, float)) and not isinstance(j["is_km"], bool): apset["is_km"] = int(max(10, min(500, j["is_km"])))
    if j.get("keep_h") in KEEP_H and not isinstance(j["keep_h"], bool): apset["keep_h"] = int(j["keep_h"])
    for k in ("drive", "hf_drive"):
        if isinstance(j.get(k), (int, float)) and not isinstance(j[k], bool): apset[k] = int(max(-30, min(0, j[k])))   # dB below the modem's full scale
    return ("check the " + ", ".join(bad)) if bad else ""
def ap_prune(now=None):
    """Forgets stations not heard for longer than the setting (Settings, "Forget stations"). -> how many went"""
    h = apset["keep_h"]
    if not h: return 0
    cut = (now or time.time()) - h * 3600
    with ap_lock:
        old = [k for k, s in ap["stations"].items() if s.get("last", 0) < cut]
        for k in old: del ap["stations"][k]
        if old: ap["dirty"] = True
    return len(old)
def ap_save_stns():
    """The stations heard on the radio (internet-only ones come back from APRS-IS by themselves)."""
    with ap_lock:
        if not ap["dirty"]: return
        j = json.dumps({"v": 1, "stations": {k: s for k, s in ap["stations"].items() if s.get("rf_last") or s.get("m2_last")}}); ap["dirty"] = False
    try:                                            # (written outside the lock: log() and the disk may be slow)
        with open(APRS_STNS + f".{threading.get_ident()}.tmp", "w") as f: f.write(j)
        os.replace(APRS_STNS + f".{threading.get_ident()}.tmp", APRS_STNS)
    except OSError as e: log(f"aprs-stations.json not saved: {e}")
def ap_house_loop():
    """Every 30 s: forget stale stations, save the list if it changed."""
    while True:
        time.sleep(30); ap_prune(); ap_save_stns(); adv_save()
def ap_load():
    try:
        with open(APRS_FILE) as f: ap_clean(json.load(f))
    except (OSError, ValueError, TypeError): pass
    try:
        with open(APRS_MSGS) as f: j = json.load(f)
        ap["msgs"] = [m for m in j.get("msgs", []) if isinstance(m, dict)][-500:]; ap["seq"] = int(j.get("seq", 1))
    except (OSError, ValueError, TypeError): pass
    try:
        with open(APRS_BLN) as f: j = json.load(f)
        ap["mybln"] = [b for b in j.get("items", []) if isinstance(b, dict) and aprs.bulletin_kind(b.get("addr")) and b.get("id")][:BLN_MAX]
    except (OSError, ValueError, TypeError): pass
    try:
        with open(APRS_STNS) as f: j = json.load(f)
        ap["stations"] = {k: s for k, s in (j.get("stations") or {}).items()
                          if isinstance(s, dict) and isinstance(s.get("last"), (int, float)) and (s.get("rf_last") or s.get("m2_last")) and s.get("call") == k}
        for s in ap["stations"].values():
            s["src"] = "rf" if s.get("rf_last") else "2m"; s.setdefault("rf_last", 0.0)
            if "track" in s: s["track"] = trk_fix(s["track"] or [])
        n = len(ap["stations"]); gone = ap_prune(); ap["dirty"] = False
        if n: log(f"APRS: remembered {n - gone} station(s) heard on the radio" + (f"; forgot {gone} not heard for {apset['keep_h']} h" if gone else ""))
    except (OSError, ValueError, TypeError, AttributeError): pass
def ap_save():
    try:
        with open(APRS_FILE + ".tmp", "w") as f: json.dump(apset, f)
        os.replace(APRS_FILE + ".tmp", APRS_FILE)
    except OSError as e: log(f"aprs.json not saved: {e}")
def ap_save_msgs():
    try:
        with ap_lock: j = {"msgs": ap["msgs"][-500:], "seq": ap["seq"]}
        with open(APRS_MSGS + ".tmp", "w") as f: json.dump(j, f)
        os.replace(APRS_MSGS + ".tmp", APRS_MSGS)
    except OSError as e: log(f"aprs-messages.json not saved: {e}")
def ap_running():
    with ap_lock: return bool(ap["procs"])
def aprs_on():
    with ap_lock: return bool(ap["procs"]) and ap["aprs"]
def ap_missing(vara=None):
    if ap_hf() if vara is None else vara:
        if AP_FAKE: return ""
        if not os.path.isfile(wl_xara()) or not os.access(wl_xara(), os.X_OK): return f"xara is not installed ({a.xara}): see the manual, Winlink on the Pi"
    elif not shutil.which("direwolf"): return "Dire Wolf is not installed (sudo apt install direwolf)"
    if not a.dummy and not os.path.exists("/proc/asound/Loopback"): return "the loopback sound card is not there (pi/winlink-install.sh adds it)"
    return ""
def ap_conf():
    """Dire Wolf's configuration from the station settings (panel) and the digipeater / iGate settings (administration page)."""
    A = cfg["aprs"]; c = apset["call"]
    # (ADEVICE = LOOP_IN / LOOP_OUT in short form: Dire Wolf cuts device names at 30 characters)
    L = ["ADEVICE plughw:Loopback,1,0 plughw:Loopback,0,1", "ARATE 48000", "ACHANNELS 1", "CHANNEL 0", f"MYCALL {c}", "MODEM 1200",
         f"PTT RIG 2 localhost:{a.cat_port}", "TXDELAY 30", "TXTAIL 10", "AGWPORT 0", "KISSPORT 0", "DEDUPE 30"]
    al = [x for x in re.split(r"[ ,]+", A["aliases"].upper()) if re.fullmatch(r"[A-Z0-9]{1,6}(-[0-9]{1,2})?", x)]
    extra = "".join(f"|^{x}$" for x in al)
    if A["digi"] == "fillin": L.append(f"DIGIPEAT 0 0 ^WIDE1-1${extra} ^WIDE1-1$")
    elif A["digi"] == "wide": L.append(f"DIGIPEAT 0 0 ^WIDE[3-7]-[1-7]$|^TEST${extra} ^WIDE[12]-[12]$ TRACE")
    if A["igate"] != "off" and acc.aprs_pass():
        L += [f"IGSERVER {A['server']}", f"IGLOGIN {c} {acc.aprs_pass()}"]
        if A["igate"] == "rxtx": L += ["IGTXVIA 0 WIDE1-1", "IGTXLIMIT 6 10"]
    if apset["beacon"] and apset["lat"] is not None:
        cm = apset["comment"].replace('"', "'")
        L.append(f'PBEACON delay=1 every={apset["beacon"]} symbol="{apset["sym"]}" lat={apset["lat"]} long={apset["lon"]} comment="{cm}"' + (f" via={apset['path']}" if apset["path"] else ""))
    return "\n".join(L) + "\n"
def ap_reader(name, pr):
    seen = [False]
    for line in iter(pr.stdout.readline, b""):
        t = line.decode(errors="replace").rstrip()
        if name == "direwolf": t = dw_line(t, seen) or ""
        if not t: continue
        m = re.search(r"Virtual KISS TNC is available on (/dev/pts/\d+)", t)
        if m and name == "direwolf": ap["pty"] = m[1]
        ap["log"].append(f"{time.strftime('%H:%M:%S')} {name}: {t[:200]}")
        if name == "xara": log_file(AP_XARA_LOG, f"{time.strftime('%H:%M:%S')} xara: {t[:200]}")
        if ap["link"] != "fm" and name in ("xara", "audio"): VM.log(name, t)
    rc = pr.wait()
    with ap_lock: mine = ap["procs"].get(name) is pr; stopping = ap["stopping"]
    if mine and not stopping:
        ap["err"] = f"{name} stopped (exit {rc}): see its log"; log(f"{ap_name()}: {name} stopped (exit {rc}); stopping the rest")
        threading.Thread(target=ap_stop, args=(f"{name} stopped",), daemon=True).start()
TRK_M, TRK_MAX = 75, 2000         # a new track waypoint when the station has moved this many metres; at most this many kept
def trk_m(a, b, c, d):
    """Metres between two positions (close enough at these distances)."""
    k = math.cos(math.radians((a + c) / 2)); return 111195 * math.hypot(c - a, (d - b) * k)
def trk_fix(tr):
    """Old saved tracks ([lat, lon, t]) -> waypoints [lat, lon, first, last]."""
    return [[t[0], t[1], int(t[2]), int(t[3] if len(t) > 3 else t[2])] for t in tr if isinstance(t, list) and len(t) >= 3]
def trk_add(s, lat, lon, now):
    """Tracks go by distance, not time: while the station stays within TRK_M of its last waypoint, that waypoint's time range grows."""
    tr = s.setdefault("track", []); lat, lon, now = round(lat, 5), round(lon, 5), int(now)
    if tr and trk_m(tr[-1][0], tr[-1][1], lat, lon) < TRK_M: tr[-1][3] = now
    else: tr.append([lat, lon, now, now]); del tr[:-TRK_MAX]
def ap_station(p, src):
    """Remembers a station heard on the radio ("rf") or from the internet ("is")."""
    who = p.get("name") if p.get("kind") in ("object", "item") else p.get("src")
    if not who: return
    now = time.time()
    with ap_lock:
        s = ap["stations"].setdefault(who, {"call": who, "first": now, "n": 0, "rf_last": 0.0})
        s["last"] = now; s["n"] += 1; s["src"] = src
        if src == "rf": s["rf_last"] = now; s["path"] = ",".join(p.get("path") or []); ap["dirty"] = True
        if src == "2m": s["m2_last"] = now; s["path"] = ",".join(p.get("path") or []); ap["dirty"] = True
        if "lat" in p and "lon" in p: trk_add(s, p["lat"], p["lon"], now)
        if p.get("wx"): s["wx"] = p["wx"]; s["wx_t"] = int(now)
        if p.get("wx_unit"): s["wx_unit"] = p["wx_unit"]
        for k in ("lat", "lon", "comment", "speed", "course", "kind", "text", "alt_ft"):
            if k in p and p[k] not in (None, ""): s[k] = p[k]
        if "sym" in p: s["sym"] = (p.get("table") or "/") + p["sym"]; s.pop("sym_bad", None)
        elif "sym_bad" in p: s["sym_bad"] = p["sym_bad"]; s.pop("sym", None)
        if p.get("kind") in ("object", "item"): s["by"] = p.get("src"); s["obj"] = True
        if len(ap["stations"]) > 2000:
            for k in sorted(ap["stations"], key=lambda k: ap["stations"][k]["last"])[:200]: del ap["stations"][k]
def ap_handle(p, src):
    """One packet in (decoded). src: "rf" heard on the radio, "is" from APRS-IS (the internet)."""
    p = aprs.parse(p); me = apset["call"]
    if me and p.get("src", "").upper() == me.upper(): return ap_echo(p, src)
    with ap_lock: ap["pk"].append({"t": time.time(), "src": src, "line": aprs.tnc2(p)[:240], "kind": p["kind"]})
    if p["kind"] in ("position", "object", "item", "weather", "status") or "lat" in p: ap_station(p, src)
    else: ap_station({"src": p["src"]}, src)
    if p["kind"] in ("message", "ack", "rej") and me and p.get("to", "").upper() == me:
        if p["kind"] == "message":
            with ap_lock:
                dup = any(m["dir"] == "in" and m["from"] == p["src"] and m.get("msgno") == p.get("msgno") and p.get("msgno") and time.time() - m["t"] < 1800 for m in ap["msgs"])
                if not dup: ap["msgs"].append({"id": os.urandom(4).hex(), "t": time.time(), "dir": "in", "from": p["src"], "to": me, "text": p.get("text", ""),
                                               "msgno": p.get("msgno"), "src": src, "state": "new"}); ap["unread"] += 1        # (on HF only what was heard on the air is acked)
            if p.get("msgno") and (src == "rf" or not ap_hf()): ap_send(aprs.ack_info(p["src"], p["msgno"]), log_as="ack")       # ack every copy: the first ack may have been lost
            if not dup: ap_save_msgs(); log(f"APRS message from {p['src']} ({src})")
        else:
            with ap_lock:
                for m in ap["msgs"]:
                    if m["dir"] == "out" and m.get("msgno") == p.get("msgno") and m["to"].upper() == p["src"].upper() and m["state"] in ("sent", "sending"):
                        m["state"] = "acked" if p["kind"] == "ack" else "rejected"; m["done"] = time.time()
            ap_save_msgs()
    if p["kind"] == "bulletin":
        with ap_lock: ap["bln"][f"{p['src']}:{p.get('to')}"] = {"t": time.time(), "from": p["src"], "id": p.get("to"), "text": p.get("text", ""), "src": src}
def ap_handle_2m(p):
    """One packet heard on 2 m by the other radio: for the list, map and log only. Nothing here may send: this radio is on another band
    (often HF), so no acks, and an ack heard there does not count for our messages. Kept apart from ap_handle for that reason."""
    p = aprs.parse(p); me = (apset["call"] or "").upper(); now = time.time()
    with ap_lock:
        ap["m2"]["n"] += 1; ap["m2"]["t"] = now
        ap["pk"].append({"t": now, "src": "2m", "line": aprs.tnc2(p)[:240], "kind": p["kind"]})
    if me and p.get("src", "").upper() == me: return
    ap_station(p if p["kind"] in ("position", "object", "item", "weather", "status") or "lat" in p else {"src": p["src"], "path": p.get("path")}, "2m")
    if p["kind"] == "message" and me and p.get("to", "").upper() == me:
        with ap_lock:
            dup = any(m["dir"] == "in" and m["from"] == p["src"] and m["text"] == p.get("text", "") and m.get("msgno") == p.get("msgno") and now - m["t"] < 1800 for m in ap["msgs"])
            if not dup: ap["msgs"].append({"id": os.urandom(4).hex(), "t": now, "dir": "in", "from": p["src"], "to": me, "text": p.get("text", ""),
                                           "msgno": p.get("msgno"), "src": "2m", "state": "new"}); ap["unread"] += 1
        if not dup: ap_save_msgs(); log(f"APRS message from {p['src']} (2 m, not acknowledged)")
    if p["kind"] == "bulletin":
        with ap_lock: ap["bln"][f"{p['src']}:{p.get('to')}"] = {"t": now, "from": p["src"], "id": p.get("to"), "text": p.get("text", ""), "src": "2m"}
def ap_2m_client(c):
    """One TNC2 line per packet (latin-1). Anything that isn't one is skipped. Nothing is ever written back."""
    with ap_lock: ap["m2"]["on"] += 1
    buf = b""
    try:
        c.settimeout(150)                          # (the sender puts an empty line every minute)
        while True:
            d = c.recv(4096)
            if not d: break
            buf += d
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1); t = line.decode("latin-1").rstrip("\r")
                if not re.match(r"^[A-Z0-9]{1,6}(-[A-Z0-9]{1,2})?>[A-Z0-9]", t) or len(t) > 700: continue
                p = aprs.parse_tnc2(t)
                if p:
                    try: ap_handle_2m(p)
                    except Exception as e: log(f"APRS 2 m: packet skipped ({type(e).__name__}: {e})")
            if len(buf) > 4096: buf = b""
    except OSError: pass
    finally:
        with ap_lock: ap["m2"]["on"] -= 1
        c.close()
def ap_2m_loop():
    """The 2 m feed: works whether or not APRS runs on this radio."""
    while True:
        try:
            l = socket.socket(); l.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); l.bind(("127.0.0.1", AP_2M)); l.listen(3)
            while True:
                c, _ = l.accept()
                if ap["m2"]["on"] >= 3: c.close(); continue
                threading.Thread(target=ap_2m_client, args=(c,), daemon=True).start()
        except OSError as e: log(f"APRS 2 m feed: {e}"); time.sleep(10)
def ap_send(info, log_as="send"):
    """One frame out through Dire Wolf or xara (it keys the radio)."""
    c = apset["call"]
    if not ap["aprs"]: return "APRS is not running"
    if ap["listen"]: return "APRS is in Listen only: turn it off in Settings and start APRS again to transmit" if ap["base"] == "aprs" else "VARA is in Listen only: turn it off on the VARA page and start VARA again to transmit"
    with ap_fd_lock:
        fd = ap["fd"]
        if fd is None or not c: return "APRS is not running"
        try:
            path = [x for x in ap_val("path").split(",") if x]
            f = aprs.ax25_encode(c, TOCALL, path, info); os.write(fd, aprs.kiss_wrap(f))
        except (OSError, ValueError) as e: return f"could not send: {e}"
    if ap_hf(): VM.frame("tx", "this Pi (APRS page)", 0, f)
    with ap_lock: ap["pk"].append({"t": time.time(), "src": "tx", "line": f"{c}>{TOCALL}" + "".join("," + x for x in path) + ":" + info, "kind": log_as})
    return ""
def ap_kiss_loop():
    """Frames from Dire Wolf or xara (everything it hears) -> ap_handle; also resends messages that were not acknowledged."""
    rd = aprs.KissReader(); vk = vmon.Kiss(); last = 0.0
    while True:
        if not ap_running(): time.sleep(0.5); continue
        fd = ap["fd"]                                   # (a stop sets ap["fd"] to None and closes it under ap_fd_lock: only this copy is used below)
        if fd is None and ap_vara():
            try:
                c = socket.create_connection(("127.0.0.1", AP_KISS_IN), timeout=2); c.settimeout(None)
            except OSError as e:                        # (xara takes a moment to start)
                if time.time() - ap["since"] > 15: ap["err"] = f"xara's KISS port: {e}"
                time.sleep(0.5); continue
            rd = aprs.KissReader(); vk = vmon.Kiss()
            with ap_fd_lock:
                if ap["stopping"] or not ap_vara(): c.close(); continue
                fd = ap["fd"] = c.detach()              # a plain fd from here on, as with Dire Wolf's pty
            ap["err"] = ""; log(f"{ap_name()}: talking to xara on port {AP_KISS_IN} (others reach it on {AP_KISS} through the bridge)")
        if fd is None:
            pty = ap["pty"]
            if pty and os.path.exists(pty):
                try:
                    import termios, tty
                    with ap_fd_lock:
                        if not ap_running() or ap["stopping"] or ap["pty"] != pty: continue
                        fd = os.open(pty, os.O_RDWR | os.O_NOCTTY); tty.setraw(fd); ap["fd"] = fd
                    log(f"APRS: talking to Dire Wolf on {pty}")
                except OSError as e: ap["err"] = f"Dire Wolf's KISS port: {e}"; time.sleep(2); continue
            else: time.sleep(0.3); continue
        import select
        try: r, _, _ = select.select([fd], [], [], 1.0)
        except (OSError, ValueError): time.sleep(0.2); continue      # closed by a stop while waiting
        if r:
            with ap_fd_lock:
                if ap["fd"] != fd: continue                  # stopped (or restarted) since: not ours to read
                try: data = os.read(fd, 4096)
                except OSError: data = b""
                if not data:
                    try: os.close(fd)
                    except OSError: pass
                    ap["fd"] = None; continue
            if ap_vara():
                for kind, f in vk.feed(data): VM.frame("rx", "heard by Xara", kind, f)
            for f in rd.feed(data):
                p = aprs.ax25_decode(f)
                if p and ap["aprs"]: ap_handle(p, "rf")
        if ap["aprs"] and time.time() - last > 1: last = time.time(); ap_retry(); ap_bln_tick(); ap_beacon_tick()
def ap_beacon(): return ap_send(aprs.position_info(apset["lat"], apset["lon"], apset["sym"][0], apset["sym"][1], apset["comment"]), "position")
def ap_beacon_tick():
    """The timed beacon on VARA HF (on FM Dire Wolf sends it): the first a minute after the start. Off unless chosen."""
    if not ap_hf() or not apset["hf_beacon"] or apset["lat"] is None or time.time() < ap["bcn_at"]: return
    if not ap_beacon(): ap["bcn_at"] = time.time() + apset["hf_beacon"] * 60
RETRY = (30, 60, 120, 240)                         # seconds before each resend of an unacknowledged message
RETRY_HF = (90, 180, 360)                          # on VARA HF: a packet takes several seconds and the channel is shared
def ap_retry():
    now = time.time(); changed = False; RT = RETRY_HF if ap_hf() else RETRY; L = ap_link()      # (a message is only resent on the link it was sent on)
    with ap_lock: out = [m for m in ap["msgs"] if m["dir"] == "out" and m["state"] == "sent" and m.get("msgno") and m.get("link", "fm") == L]
    for m in out:
        if now - m["at"] < RT[min(m["tries"] - 1, len(RT) - 1)]: continue
        if m["tries"] > len(RT): m["state"] = "failed"; changed = True; continue
        if not ap_send(aprs.message_info(m["to"], m["text"], m["msgno"]), "message"): m["tries"] += 1; m["at"] = now; changed = True
    if changed: ap_save_msgs()
BLN_MAX, BLN_GAP = 40, 20                          # bulletins kept; seconds between two of ours on the air
BLN_GAP_HF = 60
BLN_LATE = 120                                     # a send missed by more than this (APRS was off) is skipped, not sent late
def ap_save_bln():
    try:
        with ap_lock: j = {"items": [dict(b) for b in ap["mybln"]]}
        with open(APRS_BLN + ".tmp", "w") as f: json.dump(j, f)
        os.replace(APRS_BLN + ".tmp", APRS_BLN)
    except OSError as e: log(f"aprs-bulletins.json not saved: {e}")
def bln_due(b, now):
    """When this bulletin goes out next (None = its schedule is over). Sends missed while APRS was off are skipped."""
    after = max(b["last"] if b.get("last") else float(b["start"]) - 1, now - BLN_LATE)
    return aprs.bulletin_next(b, after)
def ap_bln_tick():
    """Sends at most one of our bulletins per call, when due, and never two within BLN_GAP seconds."""
    now = time.time(); changed = False; gap = BLN_GAP_HF if ap_hf() else BLN_GAP; L = ap_link()     # (a bulletin goes out only on the link it was scheduled for)
    with ap_lock:
        items = [b for b in ap["mybln"] if b.get("state") == "on" and b.get("link", "fm") == L]
    for b in items:
        due = bln_due(b, now)
        if due is None: b["state"] = "done"; changed = True; continue
        if due > now or now - ap["bln_tx"] < gap: continue
        e = ap_send(aprs.bulletin_info(b["addr"], b["text"]), "bulletin")
        if e: break
        b["sent"] = int(b.get("sent") or 0) + 1; b["last"] = now; ap["bln_tx"] = now; changed = True
        log(f"APRS: sent {b['addr']} ({b['sent']}): {b['text']}")
        if bln_due(b, now) is None: b["state"] = "done"
        break
    if changed: ap_save_bln()
def bln_clean(j, old=None):
    """A bulletin from the panel -> (item, error)."""
    addr = str(j.get("addr") or "").strip().upper(); text = re.sub(r"[|~{\r\n]", " ", str(j.get("text") or "")).strip()
    if not aprs.bulletin_kind(addr): return None, "pick a bulletin line (BLN0-9), an announcement letter (BLNA-Z) or a group (e.g. BLN1WX)"
    if not text: return None, "nothing to send"
    if len(text) > 67: return None, "67 characters at most"
    try:
        start = float(j.get("start") or 0) or time.time(); every = int(j.get("every") or 0); for_h = float(j.get("for_h") or 0)
        end = float(j.get("end") or 0); daily = j.get("daily") is True
    except (TypeError, ValueError): return None, "check the schedule"
    now = time.time()
    same = bool(old) and start == float(old.get("start") or 0)                   # an edit that keeps its start time
    if same: pass
    elif start < now - 60 and daily:                         # daily: keep its clock time; move to the first day whose run isn't over
        lt = time.localtime(start); d = 0
        while start + max(for_h * 3600, 60) < now and d < 400:
            d += 1; start = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday + d, lt.tm_hour, lt.tm_min, lt.tm_sec, 0, 0, -1))
    elif start < now - 60: start = now                     # "now" or a time already past: start right away
    if every and not aprs.BLN_EVERY_MIN <= every <= aprs.BLN_EVERY_MAX: return None, f"repeat every {aprs.BLN_EVERY_MIN} to {aprs.BLN_EVERY_MAX} minutes"
    if not 0 <= for_h <= 168: return None, "repeat for at most 7 days"
    if daily and not (for_h or not every): return None, "daily: say for how many hours each day it repeats"
    if daily and for_h > 24: return None, "daily: at most 24 hours a day"
    if (daily or (every and not for_h)) and not end: return None, "say until when"
    if end and end < start: return None, "the end is before the start"
    if end and end > now + 31 * 86400: return None, "schedules can run up to 31 days"
    b = dict(old or {}); b.update(addr=addr, text=text, start=start, every=every, for_h=for_h, daily=daily, end=end, state="on", link=ap_link())
    if not old: b.update(id=os.urandom(4).hex(), made=now, sent=0, last=0.0)
    if old and any(old.get(k) != b[k] for k in ("start", "every", "for_h", "daily", "end")): b["last"] = 0.0     # new schedule: count from its start
    if aprs.bulletin_next(b, max(start - 1, now - BLN_LATE)) is None: return None, "that schedule never sends: check the times"
    return b, ""
def bln_view(now):
    out = []
    with ap_lock: items = [dict(b) for b in ap["mybln"]]
    for b in items:
        b["kind"] = aprs.bulletin_kind(b["addr"]); b["next"] = bln_due(b, now) if b.get("state") == "on" else None
        out.append(b)
    return out
def ap_net_check():
    try: socket.create_connection(("rotate.aprs2.net", 14580), timeout=4).close(); ok = True
    except OSError: ok = False
    if ok != ap["net"]: log(f"APRS: internet {'available' if ok else 'not available'}: internet features {'on' if ok else 'off'}")
    ap["net"] = ok; ap["net_at"] = time.time()
def ap_is_loop():
    """Stations from APRS-IS (the internet) for the list and map, read only, when allowed and there is internet. Never sends."""
    while True:
        if not (aprs_on() and apset["show_is"] and apset["call"] and apset["lat"] is not None):
            ap["is_on"] = False; time.sleep(2); continue
        if time.time() - ap["net_at"] > 300: ap_net_check()
        if not ap["net"]: ap["is_on"] = False; time.sleep(10); continue
        try:
            s = socket.create_connection(("rotate.aprs2.net", 14580), timeout=10); s.settimeout(90)
            s.sendall(f"user {apset['call']} pass -1 vers yaesu-netradio {RELEASE} filter r/{apset['lat']}/{apset['lon']}/{apset['is_km']}\r\n".encode())
            ap["is_on"] = True; buf = b""; want = (apset["lat"], apset["lon"], apset["is_km"], apset["call"])
            while aprs_on() and apset["show_is"] and want == (apset["lat"], apset["lon"], apset["is_km"], apset["call"]):
                d = s.recv(8192)
                if not d: break
                buf += d
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1); t = line.decode("latin-1").strip()
                    if t and not t.startswith("#"):
                        p = aprs.parse_tnc2(t)
                        if p: ap_handle(p, "is")
            s.close()
        except OSError: ap["net_at"] = 0
        ap["is_on"] = False; time.sleep(5)
def ap_start(ip, stop_voice=False, vara=None):
    """Dire Wolf or xara with the audio link, and APRS on it. vara (from vm_modem): only the VARA modem, without APRS."""
    if ap_running():
        if vara: return (0, "") if ap_vara() else (1, "stop APRS first: it runs on FM through Dire Wolf")
        if aprs_on(): return 0, ""
        if apset["link"] == "fm": return 1, "VARA has the radio: switch APRS on on the VARA page, or stop VARA for APRS on FM"
        return ap_layer(True, ip)
    who = "VARA" if vara else "APRS"
    if pk_running(): return 1, "stop the packet terminal first: both need the audio link"
    if wl_radio(): return 1, "stop Winlink first: both need the audio link"
    why = ap_missing(True if vara else None)
    if why: return 1, why
    call = vara["call"] if vara else apset["call"]
    if not call: return 1, "enter your call sign first" if vara else "enter your call sign (with an SSID, e.g. W5PL-10) first"
    if st["keyed"]: return 1, "transmitting"
    link = vara["link"] if vara else apset["link"]; hf = link == "vara-hf"; xa = link != "fm"; listen = vara["listen"] if vara else hf and apset["hf_listen"]
    freq = vara["freq"] if vara else apset["hf_freq" if hf else "freq"]; stay = not freq
    if stay:                                            # VARA with no frequency set: where the radio is now
        c, v = rig.cmd("f"); freq = int(float(v.get("Frequency") or 0)) if c == 0 else 0
        if not VM_BAND[link][0] <= freq <= VM_BAND[link][1]: return 1, f"set a frequency for {AP_LINKS[link]} first" + (f": the radio is on {freq / 1e6:.4f} MHz" if freq else "")
    if not xa and cfg["aprs"]["igate"] != "off" and not acc.aprs_pass(): return 1, "the iGate is on but no APRS-IS passcode is set (administration page)"
    if st["fl"]: fl_set(False, f"{who} started")        # (fldigi holds the audio link: before the check below)
    with lock: aud = st["audio"]; voice = bool(aud is not None and (st.get("client") or {}).get("voice") is not False)
    if aud is not None:
        if not stop_voice: return 1, f"the voice client is connected: {who} needs the audio link (stop the voice client first)"
        if voice: audio_send(b"C", json.dumps({"act": "quit"}).encode())
        else: drop_audio(aud, f"{who} started")
        for _ in range(30):
            if st["audio"] is None: break
            time.sleep(0.1)
        if st["audio"] is not None: drop_audio(st["audio"], f"{who} started")
    if st["lsb"]: lsb_leave(False, f"{who} started")
    if st["cw"]: cw_leave(False, f"{who} started")
    if st["kb"]: kb_set(False, f"{who} started")
    if st["dv"]: dv_set(False, f"{who} started")
    if st["sv"]: sv_set(False, f"{who} started")
    if st["rx"]: rx_set(False, f"{who} started")
    for c in ([] if stay else [f"F {freq}"]) + (["M PKTUSB 0" if hf else "M FM 0"]):
        r = rig.cmd(c)[0]
        if r != 0: return r, f"the radio refused \"{c}\" (RPRT {r})"
    r, e = simplex(who) if hf else simplex()         # APRS is simplex: a repeater favorite's shift or tone would send it elsewhere
    if r != 0: return r, e
    os.makedirs(APRS_RUN, exist_ok=True); conf = os.path.join(APRS_RUN, "direwolf.conf")
    with os.fdopen(os.open(conf + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f: f.write(ap_conf())
    os.replace(conf + ".tmp", conf)
    here = os.path.dirname(os.path.abspath(__file__))
    cmds = {"audio": [sys.executable, "-u", os.path.join(here, "ft897-winlink-audio.py"), "--port", str(a.audio_port), "--name", "APRS on the Pi (Dire Wolf)", "--gain-db", str(apset["drive"])],
            "direwolf": ["direwolf", "-c", conf, "-p", "-t", "0", "-q", "d"]}
    if xa:                                              # the modem as for Winlink on VARA HF, but with its KISS port open (to this Pi only)
        os.makedirs(XARA_STATE, exist_ok=True)
        cmds = {"audio": [sys.executable, "-u", os.path.join(here, "ft897-winlink-audio.py"), "--port", str(a.audio_port), "--name", f"{who} on the Pi ({AP_LINKS[link]})"] + (["--filter-file", VM_FILTER] if hf else []),
                "xara": [wl_xara(), "--call", call.split("-")[0], *(["--hf", "500"] if hf else ["--fm", vara["bw"]]), "--audio", "alsa", "--capture", LOOP_IN, "--playback", LOOP_OUT,
                         "--radio", "--ptt", f"rigctld:127.0.0.1:{a.cat_port}", "--drive-db", f"{vara['drive'] if vara else apset['hf_drive']:g}", "--addr", "127.0.0.1",
                         "--kiss-port", str(AP_KISS_IN), "--tx-buffer-ms", "120", "--state-dir", XARA_STATE, "--ui-port", str(XARA_UI), "--ui-addr", "0.0.0.0",
                         "--ptt-max-s", "60"]}            # xara's 30 s default cuts the last fragment of a 7-fragment frame (~31.5 s), e.g. a Reticulum announce
        if listen:                          # receive only: no keying, and xara itself refuses any sound card but "null" without --radio
            x = cmds["xara"]; x[x.index("--playback") + 1] = "null"; i = x.index("--radio"); del x[i:i + 3]
        if AP_FAKE: cmds = {"audio": [sys.executable, "-u", AP_FAKE, "audio"], "xara": [sys.executable, "-u", AP_FAKE] + cmds["xara"][1:]}
    if not vara: ap_net_check()
    with ap_lock:
        ap.update(err="", stopping=False, by=ip, since=time.time(), pty=None, fd=None, link=link, listen=listen, bcn_at=time.time() + 60, aprs=not vara, base="vara" if vara else "aprs", freq=freq); ap["log"].clear()
        for name in cmds:
            try: pr = subprocess.Popen(cmds[name], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True, cwd=APRS_RUN)
            except OSError as e: ap["err"] = f"{name} could not start: {e}"; break
            ap["procs"][name] = pr; threading.Thread(target=ap_reader, args=(name, pr), daemon=True).start()
    if xa and not ap["err"]:                            # other programs reach xara through the bridge (VARA page: what they send)
        px = vmon.KissProxy(VM, AP_KISS, AP_KISS_IN, lambda: ap["listen"], log)
        try: px.start(); ap["proxy"] = px
        except OSError as e: ap["err"] = f"port {AP_KISS} is in use: {e}"
    if ap["err"]: ap_stop(ap["err"]); return 1, ap["err"]
    if xa: VM.log("bridge", f"{'VARA HF' if hf else 'VARA FM'}{'' if vara else ' with APRS'} started on {freq / 1e6:.4f} MHz{' (listen only)' if listen else ''}")
    if vara: log(f"VARA on the Pi started by {label_of(ip)} ({call}, {AP_LINKS[link]}, {freq / 1e6:.4f} MHz{', listen only' if listen else ''})"); return 0, ""
    A = {"digi": "off", "igate": "off"} if hf else cfg["aprs"]
    log(f"APRS on the Pi started by {label_of(ip)} ({apset['call']}, {AP_LINKS[link]}, {freq / 1e6:.4f} MHz{', listen only' if listen else ''}, digipeater {A['digi']}, iGate {A['igate']}, internet {'yes' if ap['net'] else 'no'})")
    return 0, ""
def ap_layer(on, ip):
    """APRS on or off on the VARA modem, which keeps running (and stays on its frequency)."""
    if on:
        if not ap_vara(): return 1, "start VARA first"
        if not apset["call"]: return 1, "enter your call sign (with an SSID, e.g. W5PL-10) on the APRS page first"
        ap_net_check()
    with ap_lock:
        if not ap["procs"] or ap["stopping"]: return 1, "VARA is not running"
        if ap["aprs"] == on: return 0, ""
        ap["aprs"] = on; ap["bcn_at"] = time.time() + 60
    if not on: ap_save_stns()
    t = f"APRS switched {'on' if on else 'off'} on the VARA modem by {label_of(ip)}"; log(t); VM.log("bridge", t); return 0, ""
def ap_off(ip):
    """Stop APRS: the modem with it, unless VARA was started by itself or other programs are using it."""
    px = ap.get("proxy"); others = bool(px and px.clients())
    if ap_vara() and (ap["base"] == "vara" or others):
        r, e = ap_layer(False, ip)
        if r == 0 and ap["base"] == "aprs": ap["base"] = "vara"; e = "APRS is off. VARA keeps running for the programs using it: stop it on the VARA page"
        return r, e
    threading.Thread(target=ap_stop, args=(f"by {label_of(ip)}",), daemon=True).start(); return 0, ""
def ap_stop(why=""):
    with ap_lock:
        if not ap["procs"]: return
        ap["stopping"] = True; procs = dict(ap["procs"]); px = ap.pop("proxy", None)
    if px: px.stop(); VM.log("bridge", f"{AP_LINKS[ap['link']]} stopped" + (f" ({why})" if why else ""))
    for name in ("direwolf", "xara", "audio"):
        pr = procs.get(name)
        if pr and pr.poll() is None:
            try: pr.terminate()
            except OSError: pass
    for pr in procs.values():
        try: pr.wait(timeout=4)
        except subprocess.TimeoutExpired:
            try: pr.kill()
            except OSError: pass
    with ap_fd_lock:
        if ap["fd"] is not None:
            try: os.close(ap["fd"])
            except OSError: pass
        ap["fd"] = None
    with ap_lock: ap["procs"].clear(); ap["by"] = None; ap["pty"] = None; ap["listen"] = False; ap["aprs"] = False
    ap_save_stns(); adv_save(); log(f"{ap_name()} on the Pi stopped" + (f" ({why})" if why else ""))
# ---------------------------------------------------------------- the VARA page (ft897_vmon.py): packets, log, receive filter, monitor
VARA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vara.json")
vmset = {"filter": dict(vmon.FDEF), "mon_bw": 500, "mon_blind": True, "mon_calls": "", "mon_on": False,
         "modem": {"band": "hf", "call": "", "hf_freq": 0, "fm_freq": 0, "fm_bw": "narrow", "fm_drive": -12, "fm_listen": True}}      # modem: frequency 0 = stay where the radio is;
                                                        # HF's drive and Listen only are the APRS page's (apset hf_drive, hf_listen). mon_on: started on the page and not stopped there
VM_BAND = {"vara-hf": (1_800_000, 54_000_000), "vara-fm": (28_000_000, 470_000_000)}
MON = vmon.Monitor(VM, os.path.expanduser(a.xara_monitor), log)
MON_CALLS = os.path.join(XARA_STATE, "monitor-calls.txt")
def vm_load():
    try:
        with open(VARA_FILE) as f: j = json.load(f)
        vmset["filter"] = vmon.filter_clean(j.get("filter"))
        if j.get("mon_bw") in (500, 2300, 2750): vmset["mon_bw"] = j["mon_bw"]
        if isinstance(j.get("mon_blind"), bool): vmset["mon_blind"] = j["mon_blind"]
        vmset["mon_calls"] = vm_calls_clean(j.get("mon_calls")); vmset["mon_on"] = j.get("mon_on") is True
        vm_modem_clean(j.get("modem"))
    except (OSError, ValueError, TypeError, AttributeError): pass
    vm_filter_write()
def vm_modem_clean(j):
    """Copies valid modem settings from j. -> "" or what was wrong"""
    if not isinstance(j, dict): return "bad settings"
    m = vmset["modem"]; bad = []; num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
    if j.get("band") in ("hf", "fm"): m["band"] = j["band"]
    if "call" in j:
        c = str(j["call"] or "").strip().upper()
        if c == "" or re.fullmatch(r"[A-Z0-9]{1,3}[0-9][A-Z]{1,3}(-([0-9]|1[0-5]))?", c): m["call"] = c
        else: bad.append("call sign")
    for k, L in (("hf_freq", "vara-hf"), ("fm_freq", "vara-fm")):
        if k not in j: continue
        if num(j[k]) and (j[k] == 0 or VM_BAND[L][0] <= j[k] <= VM_BAND[L][1]): m[k] = int(j[k])
        else: bad.append(f"{AP_LINKS[L]} frequency ({VM_BAND[L][0] / 1e6:g} to {VM_BAND[L][1] / 1e6:g} MHz)")
    if j.get("fm_bw") in ("narrow", "wide"): m["fm_bw"] = j["fm_bw"]
    if num(j.get("fm_drive")): m["fm_drive"] = int(max(-30, min(0, j["fm_drive"])))
    if isinstance(j.get("fm_listen"), bool): m["fm_listen"] = j["fm_listen"]
    return ("check the " + ", ".join(bad)) if bad else ""
def vm_call(): return (vmset["modem"]["call"] or apset["call"] or wlset["call"] or "").split("-")[0]
def vm_modem():
    """What ap_start needs to start the modem as it is set."""
    m = vmset["modem"]; hf = m["band"] == "hf"
    return {"link": "vara-hf" if hf else "vara-fm", "call": vm_call(), "freq": m["hf_freq" if hf else "fm_freq"], "bw": m["fm_bw"],
            "drive": apset["hf_drive"] if hf else m["fm_drive"], "listen": apset["hf_listen"] if hf else m["fm_listen"]}
def vm_summary():
    """The VARA modem for the panel (S.vara)."""
    by = ap["by"]; by = label_of(by) if by else None; on = ap_vara(); m = vmset["modem"]
    return {"on": on, "band": ("hf" if ap["link"] == "vara-hf" else "fm") if on else m["band"], "link_name": AP_LINKS[ap["link"]] if on else "", "aprs": on and ap["aprs"],
            "listen": ap["listen"], "err": ap["err"] if ap["base"] == "vara" else "", "missing": ap_missing(True), "call": vm_call(), "by": by, "ui_port": XARA_UI}
def vm_winlink(ip, stop_voice):
    """From the modem to Winlink on the same band: Winlink runs its own xara, for Pat."""
    if wl_running(): return 1, "Winlink is running already"
    if st["keyed"]: return 1, "transmitting"
    if not wlset["call"]: return 1, "enter your call sign in the panel's Winlink tab first"
    old = wlset["link"]; wlset["link"] = ("hf" if ap["link"] == "vara-hf" else "fm") if ap_vara() else vmset["modem"]["band"]
    why = wl_missing()
    if why: wlset["link"] = old; return 1, why
    wl_save()
    if ap_running(): ap_stop("Winlink chosen")
    return wl_start(ip, stop_voice)
def vm_save():
    try:
        with open(VARA_FILE + ".tmp", "w") as f: json.dump(vmset, f)
        os.replace(VARA_FILE + ".tmp", VARA_FILE)
    except OSError as e: log(f"vara.json not saved: {e}")
def vm_filter_write():
    """The file the modem's audio link reads (it notices the change within a second)."""
    try:
        os.makedirs(XARA_STATE, exist_ok=True)
        with open(VM_FILTER + ".tmp", "w") as f: json.dump(vmset["filter"], f)
        os.replace(VM_FILTER + ".tmp", VM_FILTER)
    except OSError as e: log(f"receive filter for the modem not saved: {e}")
def vm_calls_clean(s):
    return " ".join(sorted({c for c in re.split(r"[\s,;]+", str(s or "").upper()) if re.fullmatch(r"[A-Z0-9]{1,3}[0-9][A-Z0-9]{0,4}(-[0-9]{1,2})?", c)}))[:2000]
def vm_calls_file():
    """Call signs the monitor knows from the start: Winlink gateways (Pat's list) and the ones typed on the page."""
    calls = set(vmset["mon_calls"].split())
    try:
        with open(PK_RMS) as f: j = json.load(f)
        L = j if isinstance(j, list) else (j.get("Gateways") or j.get("gateways") or j.get("List") or [])
        for g in L:
            c = str(g.get("Callsign") or g.get("callsign") or "").split("-")[0].upper()
            if c: calls.add(c)
    except (OSError, ValueError, AttributeError, TypeError): pass
    try:
        os.makedirs(XARA_STATE, exist_ok=True)
        with open(MON_CALLS, "w") as f: f.write("\n".join(sorted(c.split("-")[0] for c in calls)) + "\n")
        return MON_CALLS
    except OSError: return None
def vm_tap():
    """The receive audio (8 kHz) to xara-monitor while it runs; as a waterfall viewer does, so it never slows the radio's audio."""
    q = queue.Queue(maxsize=100); taps[q] = False; pr = MON.pr
    try:
        while MON.pr is pr and MON.running():                  # (started again meanwhile: that one has its own)
            try: d = q.get(timeout=1)
            except queue.Empty: continue
            if d[:1] == b"R": MON.feed(d[3:])
    finally: taps.pop(q, None)
def vm_mon_start(who):
    if len(taps) >= TAP_MAX: return "too many waterfall viewers: close one"
    e = MON.start(vmset["mon_bw"], vmset["mon_blind"], vm_calls_file())
    if not e: threading.Thread(target=vm_tap, daemon=True).start(); log(f"VARA monitor started by {who} ({vmset['mon_bw']} Hz)")
    return e
def vm_mon_again():
    """The monitor was on when the bridge stopped: on again, once the radio's audio runs."""
    time.sleep(8)
    if not vmset["mon_on"] or MON.running(): return
    e = vm_mon_start("the bridge: it was on before the restart") if os.access(MON.exe, os.X_OK) else f"xara-monitor is not installed ({a.xara_monitor})"
    if e: log(f"VARA monitor not started again: {e}")
def vm_op(ip, j):
    op = j.get("op")
    if op == "filter":
        old = vmset["filter"]; vmset["filter"] = vmon.filter_clean(j.get("filter"), old)
        if vmset["filter"] != old:
            vm_save(); vm_filter_write(); fx = vmon.filter_fx(vmset["filter"])
            VM.log("bridge", f"receive filter for the modem set by {label_of(ip)}: " + (" ".join(fx) if fx else "off"))
        return 0, ""
    if op == "mon_start":
        if not os.access(MON.exe, os.X_OK): return 1, f"xara-monitor is not installed ({a.xara_monitor})"
        bw = j.get("bw", vmset["mon_bw"]); blind = j.get("blind", vmset["mon_blind"])
        if bw not in (500, 2300, 2750) or not isinstance(blind, bool): return 1, "bad bandwidth"
        if "calls" in j: vmset["mon_calls"] = vm_calls_clean(j["calls"])
        vmset.update(mon_bw=bw, mon_blind=blind); vm_save()
        e = vm_mon_start(label_of(ip))
        if e: return 1, e
        vmset["mon_on"] = True; vm_save(); return 0, ""
    if op == "mon_stop": vmset["mon_on"] = False; vm_save(); MON.stop(); log(f"VARA monitor stopped by {label_of(ip)}"); return 0, ""
    if op == "clear": VM.clear(); return 0, ""
    if op in ("set", "start"):                          # the modem: its settings, and start it with them
        old = json.loads(json.dumps(vmset["modem"])); oa = {k: apset[k] for k in ("hf_drive", "hf_listen")}; J = {k: v for k, v in j.items() if k != "op"}
        err = vm_modem_clean(J)
        if err: vmset["modem"] = old; return 1, err
        ap_clean({k: J[k] for k in oa if k in J})
        if vmset["modem"] != old: vm_save()
        if any(apset[k] != oa[k] for k in oa): ap_save()
        if op == "start": return ap_start(ip, j.get("stop_voice") is True, vm_modem())
        return 0, "saved: stop and start VARA to use it" if ap_vara() and (vmset["modem"] != old or any(apset[k] != oa[k] for k in oa)) else ""
    if op == "stop":
        if ap_vara(): threading.Thread(target=ap_stop, args=(f"by {label_of(ip)}",), daemon=True).start()
        return 0, ""
    if op == "aprs": return ap_layer(j.get("on") is True, ip)
    if op == "winlink": return vm_winlink(ip, j.get("stop_voice") is True)
    return 1, "unknown command"
VM_BOOT = f"{time.time():.3f}"                                  # changes when the bridge restarts: an open page then fetches everything again
def vm_view(since):
    px = ap.get("proxy")
    with lock: rg = dict(st.get("rig") or {})
    return {**VM.since(since), "boot": VM_BOOT, "filter": vmset["filter"], "fx": vmon.filter_fx(vmset["filter"]), "mon": MON.view(),
            "mon_set": {"bw": vmset["mon_bw"], "blind": vmset["mon_blind"], "calls": vmset["mon_calls"]},
            "mon_ok": os.access(MON.exe, os.X_OK), "clients": px.clients() if px else [],
            "aprs": {"on": aprs_on(), "hf": ap_vara(), "listen": ap["listen"], "freq": ap["freq"] if ap_vara() else None, "call": apset["call"], "beacon": apset["hf_beacon"]},
            "modem": {**vm_summary(), "since": ap["since"], "set": {**vmset["modem"], "hf_drive": apset["hf_drive"], "hf_listen": apset["hf_listen"]}, "kiss": AP_KISS},
            "winlink": {"on": bool(wl["procs"]), "link": wlset["link"]}, "freq": rg.get("freq"), "mode": rg.get("mode"), "keyed": bool(st["keyed"])}
vm_load()
if vmset["mon_on"]: threading.Thread(target=vm_mon_again, daemon=True).start()
# ---------------------------------------------------------------- offline maps (ft897_maps.py): areas around a position, as MBTiles
MAPS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "maps") if a.dummy else os.path.expanduser("~/.local/share/yaesu-netradio/maps")
mapstore = maps.Store(MAPS_DIR, f"yaesu-netradio/{RELEASE} (offline maps for APRS; https://github.com/jwheeler188/yaesu-netradio)",
                      os.environ.get("FT897_TILE_URL", "") if a.dummy else "")
def maps_info():
    return {"sources": {k: {"name": v["name"], "max": v["max"], "credit": v["credit"]} for k, v in maps.SOURCES.items()}, "areas": mapstore.areas(),
            "job": mapstore.status(), "limit_mb": cfg["maps_max_mb"], "free_mb": int(maps.shutil_free(MAPS_DIR) / 1e6)}
def maps_op(ip, j):
    op = j.get("op")
    if op == "cancel": mapstore.cancel = True; return 0, ""
    if op == "delete":
        e = mapstore.delete(str(j.get("id") or "")); return (1, e) if e else (0, "")
    if op in ("estimate", "download") and j.get("world"):              # the whole world at low zoom, under the detailed areas
        try: z = int(j["maxz"])
        except (KeyError, TypeError, ValueError): return 1, "give a zoom"
        if z not in maps.WORLD_Z: return 1, "bad zoom"
        if op == "estimate":
            e = maps.estimate_world(z); e.update(limit_mb=cfg["maps_max_mb"], free_mb=int(maps.shutil_free(MAPS_DIR) / 1e6)); return 0, e
        e, aid = mapstore.start("World map", maps.WORLD_SRC, 0, 0, 20000, z, 0, cfg["maps_max_mb"], world=True)
        if e: return 1, e
        log(f"offline maps: downloading the world map (zoom {z}) for {label_of(ip)}"); return 0, {"id": aid}
    if op in ("estimate", "download"):
        try:
            lat, lon = float(j["lat"]), float(j["lon"]); r = round(float(j["radius_km"]), 1); z = int(j["maxz"]); d = round(float(j.get("detail_km") or 0), 1); src = str(j["source"])
        except (KeyError, TypeError, ValueError): return 1, "give a position, radius and zoom"
        if src not in maps.SOURCES: return 1, "unknown map source"
        if not (-85 <= lat <= 85 and -180 <= lon <= 180): return 1, "position out of range"
        if not (1 <= r <= 800 and 0 <= d <= 200 and 8 <= z <= maps.SOURCES[src]["max"]): return 1, "bad radius, detail or zoom"
        if op == "estimate":
            e = maps.estimate(src, lat, lon, r, z, d); e.update(limit_mb=cfg["maps_max_mb"], free_mb=int(maps.shutil_free(MAPS_DIR) / 1e6)); return 0, e
        name = re.sub(r"[^\w ,.-]", "", str(j.get("name") or ""))[:40].strip() or f"{r} km around {lat:.2f},{lon:.2f}"
        e, aid = mapstore.start(name, src, lat, lon, r, z, d, cfg["maps_max_mb"])
        if e: return 1, e
        log(f"offline maps: downloading \"{name}\" ({src}, {r} km, zoom {z}) for {label_of(ip)}"); return 0, {"id": aid}
    return 1, "unknown maps command"

def ap_adv(): return {"fm": "aprs", "vara-hf": "aprs-hf", "vara-fm": "vara-fm"}[ap["link"] if ap["procs"] else apset["link"]]
def ap_summary():
    by = ap["by"]; by = label_of(by) if by else None              # (not under ap_lock: label_of takes the main lock)
    advice = adv_for(ap_adv())                                        # (nor this: it takes its own)
    with ap_lock:
        on = bool(ap["procs"]) and ap["aprs"]
        return {"on": on, "vara": ap_vara(), "alive": {k: v.poll() is None for k, v in ap["procs"].items()}, "err": ap["err"] if ap["base"] == "aprs" else "", "call": apset["call"],
                "m2": {"on": ap["m2"]["on"] > 0, "n": ap["m2"]["n"], "age": int(time.time() - ap["m2"]["t"]) if ap["m2"]["t"] else None}, "net": ap["net"], "is_on": ap["is_on"], "heard": len(ap["stations"]), "unread": ap["unread"], "missing": ap_missing(),
                "by": by, "ready": bool(apset["call"]) and not ap_missing(), "advice": advice, "link": ap_link(), "link_name": AP_LINKS[ap_link()], "freq": ap["freq"] if on else ap_val("freq"), "listen": ap["listen"]}
def ap_full():
    """Everything the APRS tab shows (GET /api/aprs, polled only while the tab is open)."""
    now = time.time(); me = (apset["lat"], apset["lon"])
    with ap_lock:
        S = []
        for s in sorted(ap["stations"].values(), key=lambda s: -s["last"])[:300]:
            x = dict(s); x["age"] = int(now - s["last"])
            if len(s.get("track") or []) < 2: x.pop("track", None)
            else: x["track"] = [[t[0], t[1], t[3]] for t in s["track"][-200:]]; x["trk_n"] = len(s["track"])
            x["m2"] = s.get("m2_last", 0) > s["rf_last"]; x["rf"] = s["rf_last"] > 0 or x["m2"]                # heard on the radio (kept until "Forget stations" drops it), not only seen on the internet
            if me[0] is not None and "lat" in s: x["km"], x["brg"] = aprs.dist_bearing(me[0], me[1], s["lat"], s["lon"])
            S.append(x)
        j = {"settings": dict(apset), "stations": S, "packets": list(ap["pk"])[-150:], "msgs": ap["msgs"][-300:], "bulletins": sorted(ap["bln"].values(), key=lambda b: -b["t"])[:50], "bln_limits": {"every_min": aprs.BLN_EVERY_MIN, "every_max": aprs.BLN_EVERY_MAX, "gap_s": BLN_GAP_HF if ap_hf() else BLN_GAP},
             "log": list(ap["log"])[-15:], "digi": "off" if ap_hf() else cfg["aprs"]["digi"], "igate": "off" if ap_hf() else cfg["aprs"]["igate"], "now": now,
             "echo": dict(ap["echo"], age=int(now - ap["echo"]["t"])) if ap["echo"] else None}
    j["my_bulletins"] = bln_view(now)
    j.update(ap_summary()); return j
def ap_op(ip, j):
    op = j.get("op")
    if op == "set":
        old = dict(apset); err = ap_clean(j)
        if err: apset.update(old); return 1, err
        if apset != old:
            ap_save()
            if apset["keep_h"] != old["keep_h"]: ap_prune(); ap_save_stns()
            if old["show_is"] and not apset["show_is"]:          # internet stations off: drop the ones never heard on the radio
                with ap_lock:
                    for k in [k for k, s in ap["stations"].items() if not s.get("rf_last") and not s.get("m2_last")]: del ap["stations"][k]
            if aprs_on() and any(apset[k] != old[k] for k in ("call", "sym", "comment", "beacon", "lat", "lon", "path", "freq", "drive", "link", "hf_freq", "hf_drive", "hf_listen")):
                return 0, "saved: stop and start APRS to use them"
        return 0, ""
    if op == "start": return ap_start(ip, j.get("stop_voice") is True)
    if op == "stop": return ap_off(ip)
    if op == "read":
        with ap_lock:
            for m in ap["msgs"]:
                if m["dir"] == "in" and m["state"] == "new": m["state"] = "read"
            ap["unread"] = 0
        ap_save_msgs(); return 0, ""
    if op == "inject" and a.dummy:                 # test mode only: packets as if heard (no Dire Wolf, no sound card)
        for line in (j.get("lines") or [])[:50]:
            p = aprs.parse_tnc2(str(line))
            if p: ap_handle(p, "is" if j.get("src") == "is" else "rf")
        return 0, ""
    if op == "clear":                              # the station list and packet log (messages stay)
        with ap_lock: ap["stations"].clear(); ap["pk"].clear(); ap["bln"].clear(); ap["dirty"] = True
        ap_save_stns(); return 0, ""
    if op == "bln_save":                           # add or change one of our bulletins / announcements (sent while APRS runs)
        with ap_lock: old = next((b for b in ap["mybln"] if b["id"] == j.get("id")), None) if j.get("id") else None
        if j.get("id") and not old: return 1, "that bulletin is gone"
        with ap_lock: n = len([b for b in ap["mybln"] if b.get("state") == "on"])
        if not old and n >= 20: return 1, "20 bulletins are scheduled already: stop some first"
        b, e = bln_clean(j, old)
        if e: return 1, e
        b["by"] = label_of(ip)
        with ap_lock:
            if old: ap["mybln"][ap["mybln"].index(old)] = b
            else: ap["mybln"].insert(0, b); del ap["mybln"][BLN_MAX:]
        ap_save_bln(); log(f"APRS: {b['addr']} {'changed' if old else 'scheduled'} by {b['by']}")
        return 0, "" if aprs_on() else "saved: it goes out once APRS is running"
    if op in ("bln_stop", "bln_resume", "bln_delete"):
        with ap_lock:
            b = next((b for b in ap["mybln"] if b["id"] == j.get("id")), None)
            if not b: return 1, "that bulletin is gone"
            if op == "bln_delete": ap["mybln"].remove(b)
            elif op == "bln_stop": b["state"] = "stopped"
            else: b["state"] = "on" if bln_due(b, time.time()) is not None else "done"
        ap_save_bln()
        return (1, "its schedule is over: change the times to send it again") if b["state"] == "done" else (0, "")
    if op == "send" and aprs.bulletin_kind(str(j.get("to") or "").strip()):
        return 1, f"{str(j['to']).strip().upper()} is a bulletin address: use the Bulletins tab (bulletins have no message number and nobody acknowledges them)"
    if not aprs_on(): return 1, "start APRS first"
    if op == "bln_send":                           # once, now (extra to the schedule)
        with ap_lock: b = next((b for b in ap["mybln"] if b["id"] == j.get("id")), None)
        if not b: return 1, "that bulletin is gone"
        e = ap_send(aprs.bulletin_info(b["addr"], b["text"]), "bulletin")
        if e: return 1, e
        with ap_lock: b["sent"] = int(b.get("sent") or 0) + 1; ap["bln_tx"] = time.time()
        ap_save_bln(); return 0, ""
    if op == "beacon":
        if apset["lat"] is None: return 1, "set your position first"
        e = ap_beacon()
        return (1, e) if e else (0, "")
    if op == "send":
        to = str(j.get("to") or "").strip().upper(); text = str(j.get("text") or "").strip()
        if not re.fullmatch(r"[A-Z0-9]{1,6}(-[0-9]{1,2})?", to): return 1, "check the call sign to send to"
        if not text: return 1, "nothing to send"
        with ap_lock: no = str(ap["seq"]); ap["seq"] = ap["seq"] % 99999 + 1
        m = {"id": os.urandom(4).hex(), "t": time.time(), "dir": "out", "from": apset["call"], "to": to, "text": text[:67], "msgno": no, "state": "sent", "tries": 1, "at": time.time(), "link": ap_link()}
        e = ap_send(aprs.message_info(to, text, no), "message")
        if e: return 1, e
        with ap_lock: ap["msgs"].append(m)
        ap_save_msgs(); return 0, ""
    return 1, "unknown APRS command"

# ---------------------------------------------------------------- rig poller (for the web panel)
def fake_dead():
    try:
        with open(FAKE) as f: return bool(json.load(f).get("dead"))
    except (OSError, ValueError): return False
class Rig:
    """One persistent rigctld connection (extended protocol) for the panel's polls and commands."""
    def __init__(self): self.s = None; self.l = threading.Lock()
    def cmd(self, line, raw=False):
        r = self._cmd(line, raw); t = line.split()
        if raw or r[0] != -9 or t[:1] != ["M"] or len(t) != 3 or t[2] not in ("0", "-1"): return r
        # refused: a locked FT-897D (menu 054 LOCK MODE on ALL) takes no mode, not even the one it is in. In it already: fine
        c, v = self._cmd("m")
        if c == 0 and v.get("Mode") == t[1]: return 0, {}
        log(f"the radio refused the mode {t[1]} (it is in {v.get('Mode') or 'an unknown mode'}): is it locked (LOCK key)?"); return r
    def _cmd(self, line, raw=False):
        if line[:1] in "ROCUD" and line[1:2] == " " or line.startswith("\\set_dcs_sql"): tracked = True
        else: tracked = False
        if FAKE and line == "f" and (st["keyed"] or time.time() - st["unkey_at"] < 0.5):
            try:
                with open(FAKE) as f: q = json.load(f).get("txfreq")
            except (OSError, ValueError): q = None
            if q: return (0, {"Frequency": str(q)})
        if self is rig and KNOWN and RADIO.key == "ft891" and not raw:
            r = radio.line(line)
            if r is not None: return r
        if self is rig and KNOWN and RADIO.key == "ft897d" and not raw:
            if line[:2] in ("V ", "S "): dial_moving()
            pass_gate(); r = radio.line(line)
            if r is not None: return r
        if line[:2] in ("F ", "G "): dial_moving()
        if FAKE and fake_dead(): return b"" if raw else (0, {}) if line[1:2] == " " and line[0].isupper() and line[0] != "W" else (-5, {})
        with self.l:
            for attempt in (1, 2):
                try:
                    if self.s is None:
                        self.s = socket.create_connection(("127.0.0.1", a.rigctld_port), timeout=3)
                    self.s.sendall(b"+" + line.encode() + b"\n")
                    out = b""
                    while b"RPRT " not in out or not out.endswith(b"\n"):
                        d = self.s.recv(4096)
                        if not d: raise OSError("rigctld closed")
                        out += d
                    if raw: return out
                    lines = out.decode(errors="replace").strip().split("\n")
                    code = int(lines[-1].split()[1])
                    vals = {}
                    for ln in lines[1:-1]:
                        k, sep, v = ln.partition(": ")
                        vals[k if sep else "value"] = v if sep else k
                    if tracked and code == 0: rpt_track(line)
                    if code: cat_miss(code, line, "the bridge")
                    elif line == "f" and vals.get("Frequency", "").split(".")[0].isdigit(): dial_seen(int(vals["Frequency"].split(".")[0]))
                    if code == 0 and line[:2] == "F " and line[2:].split(".")[0].isdigit(): st["tuned"] = int(line[2:].split(".")[0])
                    return code, vals
                except (OSError, ValueError, IndexError):
                    try: self.s.close()
                    except Exception: pass
                    self.s = None
                    if attempt == 2: return b"" if raw else (-99, {})
rig = Rig()
rig_meters = Rig()      # its own connection, so a slow meter read never holds up PTT
radio = RADIO(rig_meters); radio.dcs = []       # (the DCS list comes further down)
KNOWN = RADIO.key != "other" and not a.dummy    # a real radio whose status can be read directly

def tx_meters():
    """The radio's meters while it transmits: po, alc, swr 0..1 and the high-SWR flag ({} = it does not transmit, or no answer)."""
    if FAKE:
        try:
            with open(FAKE) as f: j = json.load(f)
        except (OSError, ValueError): return {}
        return {"po": 0.5, "alc": 0.2, "swr": j.get("swr", 0) / 15, "hi_swr": bool(j.get("hi_swr"))}
    r = radio.meters(lambda: st["keyed"])
    if "raw" in r: st["tx_meter"].append((r["po"], r.get("alc", 0), r.get("swr", 0)))
    return r

def swr_guard(r):
    """High-SWR shutdown: un-keys the radio and locks the band until someone resets it. Two signs: the radio's own high-SWR
    flag, and its SWR meter (0-15) at or above the set step, for several readings in a row (about 10 a second)."""
    s = cfg["swr"]
    if not st["keyed"]: return
    if "hi_swr" in r: st["meter_ok"] = True
    elif st["meter_ok"] is None and time.time() - st["key_ts"] > 2:
        st["meter_ok"] = False; log("the radio's meters could not be read while transmitting: no high-SWR protection")
    if not s["on"]: return
    step = round(r.get("swr", 0) * 15); flag = bool(s["flag"] and r.get("hi_swr"))
    st["swr_n"] = st["swr_n"] + 1 if flag or step >= s["level"] else 0
    if st["swr_n"] < s["reads"]: return
    hz = st["tx_hz"] or vhz(st["rig"].get("freq") or 0)
    why = "the radio's high-SWR warning" if flag else f"SWR meter at {step}/15" + (f" (about {r['swr_ratio']}:1)" if "swr_ratio" in r else "") + f", limit {s['level']}"
    st["safety"] = {"why": f"HIGH SWR on {acc.mhz(hz)}: {why}. Transmitting on {acc.band_key(hz)} is locked", "at": time.time()}
    with lock: st["swr_n"] = 0
    acc.trip(hz, why); safety_unkey(st["safety"]["why"])

def tx_status():
    """From the radio itself: "rx", "tx", or None = no answer. None also for radios this is not known for."""
    if FAKE:
        try:
            with open(FAKE) as f: j = json.load(f)
        except (OSError, ValueError): j = {}
        return None if j.get("dead") else "tx" if j.get("stuck") else "rx"
    return radio.tx_status()
def verify_rx(n):
    """After every un-key: did the radio really go back to receive? If not: un-key again, then alarm and lock transmitting.
    (A radio that hangs while keyed shows nothing else: no audio, no carrier on SSB, only heat.)"""
    if not KNOWN and not FAKE: return
    time.sleep(0.35); s = None; t0 = time.time()
    for i in range(6):
        if i > 1 and time.time() - t0 > 5: break                   # (a silent radio makes every question slow)
        if st["keyed"] or st["unkeys"] != n: return            # keyed again, or a newer un-key is being checked
        s = tx_status()
        if s == "rx": return
        if i: 
            try: rig_cmd("T 0")
            except OSError: pass
            if KNOWN: radio.release()
        time.sleep(0.5)
    if st["keyed"] or st["unkeys"] != n: return
    why = ("THE RADIO IS STILL TRANSMITTING after it was un-keyed" if s == "tx" else "THE RADIO STOPPED ANSWERING when it was un-keyed, and may still be transmitting")
    with lock:
        st["stuck"] = {"why": why, "at": time.time()}
        if s is None: st["cat_dead"] = True; st["cat_fail"] = 2
    log("SAFETY: " + why + ": transmitting is locked until it answers and is in receive. Check the radio, or cut its power")
    if s == "tx" and rig_proc and rig_proc.poll() is None and not a.dummy:
        log("SAFETY: closing the serial port to release PTT"); rig_proc.terminate()

def alive():
    """Does the radio itself answer? Read raw: Hamlib 4.5.5 hands out the last frequency and mode it knows even when the radio is off.
    Not while transmitting."""
    if not KNOWN: return not (FAKE and fake_dead())
    return radio.alive()
def alive_check():
    if st["keyed"]: return
    ok = alive(); st["alive_at"] = time.time()
    if ok and st["stuck"] and not st["keyed"]:
        s = tx_status()
        if s == "tx":                                  # it answers again and still transmits: un-key it at once
            log("SAFETY: the radio answers and is still transmitting: un-keying it again")
            try: rig_cmd("T 0")
            except OSError: pass
            if KNOWN: radio.release()
            time.sleep(0.3); s = tx_status()
        if s == "rx" and not st["keyed"]: st["stuck"] = None; log("the radio is in receive again: transmitting is unlocked")
    if st["keyed"]: return
    st["cat_fail"] = 0 if ok else st["cat_fail"] + 1
    if st["cat_fail"] == 2 and not st["cat_dead"]: st["cat_dead"] = True; log("the radio does not answer CAT any more: is it switched off? (power, APO timer, CAT cable)")
    elif ok and st["cat_dead"]: st["cat_dead"] = False; log("the radio answers again")

def bc_quiet():
    """Broadcast radio played in a browser in Wide (the raw 48 kHz stream, CAT ticks and all): the radio is left alone, read
    once a minute, unless Live S-meter is on."""
    return bool(RADIO.ticks and st["rx"] and rxset["kind"] == "bcast" and not st["smeter_live"] and not st["keyed"] and any(list(taps.values())))

def poller():
    """Reads the radio for the web panel, only while a panel is open (WSJT-X etc. poll it as well), and always while
    it transmits, for the high-SWR shutdown and the transmit locks.
    The CAT data leaks faint ticks into the receive audio (shared Digirig cable), so while someone is listening it reads
    only the frequency and mode, every 10 s. The panel's "Live S-meter" box brings back 2 reads a second.
    Broadcast radio in Wide: once a minute (bc_quiet).
    Full speed while transmitting (meters, and no receive audio to disturb) and for 1.5 s after a panel command."""
    n = kn = 0; key_ts = 0
    while True:
        if not st["keyed"] and not st["stuck"] and time.time() - st["panel_seen"] > 5 or not st["rig_ok"]:
            time.sleep(0.05); continue
        t0 = time.time(); r = {}
        if st["keyed"]:
            kn = kn + 1 if st["key_ts"] == key_ts else 0; key_ts = st["key_ts"]
        quiet = (RADIO.ticks or not st["smeter_live"]) and (st["audio"] is not None or taps) and not st["keyed"] and time.time() - st.get("cmd_at", 0) > 1.5
        bcq = quiet and bc_quiet(); silent = bcq or quiet and st["audio"] is not None and not st.get("smeter_live")    # keep the CAT line quiet
        if st["keyed"] and kn % 4 != 1: pass       # transmitting: mostly the meters
        elif not quiet or silent or st["audio"] is None or n % 20 == 0:
            c, v = rig.cmd("f")
            if c == 0:
                r["freq"] = int(float(v.get("Frequency", 0))); r["freq_at"] = t0; st["tuned"] = r["freq"] or st["tuned"]
                if st["keyed"] and not st["rig"].get("split") and tx_reason(tx_freq(vhz(r["freq"]), st["rig"].get("mode"))): st["tx_hz"] = tx_freq(vhz(r["freq"]), st["rig"].get("mode"))     # dial turned: the watchdog un-keys
            c, v = rig.cmd("m")
            if c == 0:
                r["mode"] = v.get("Mode"); r["passband"] = v.get("Passband")
                why = acc.mode_reason("DLSB" if st["lsb"] else "DCW" if st["cw"] else "DKB" if st["kb"] and r["mode"] == "PKTUSB" else "DSV" if st["sv"] and r["mode"] == "PKTUSB" else "DRX" if st["rx"] and r["mode"] == rx_mode() else "DFL" if st["fl"] and r["mode"] == "PKTUSB" else "DDV" if st["dv"] and r["mode"] == "PKTUSB" else r["mode"])          # (the mode just read, not the last one)
                if st["keyed"] and why: st["tx_mode_why"] = why                 # the watchdog un-keys
                if st["lsb"] and r["mode"] != "PKTUSB" and not st["keyed"] and time.time() - st["lsb_at"] > 2: lsb_set(False, f"the radio is in {r['mode']}")
                if st["cw"] and r["mode"] != "PKTUSB" and not st["keyed"] and time.time() - st["cw_at"] > 2: cw_set(0, f"the radio is in {r['mode']}")
                if st["kb"] and r["mode"] != "PKTUSB" and not st["keyed"] and time.time() - st["kb_at"] > 2: kb_set(False, f"the radio is in {r['mode']}")
                if st["dv"] and r["mode"] != "PKTUSB" and not st["keyed"] and time.time() - st["dv_at"] > 2: dv_set(False, f"the radio is in {r['mode']}")
                if st["sv"] and r["mode"] != "PKTUSB" and not st["keyed"] and time.time() - st["sv_at"] > 2: sv_set(False, f"the radio is in {r['mode']}")
                if st["rx"] and r["mode"] != rx_mode() and not st["keyed"] and time.time() - st["rx_at"] > 2: rx_set(False, f"the radio is in {r['mode']}")
                if st["fl"] and r["mode"] != "PKTUSB" and not st["keyed"] and time.time() - st["fl_at"] > 2: fl_set(False, f"the radio is in {r['mode']}")
        if not st["keyed"] and time.time() - st["alive_at"] > (8 if not st["cat_fail"] and not st["stuck"] else 1.5): alive_check()
        if silent or quiet and st["audio"] is not None: r["ptt"] = False      # live S-meter: only the meter itself
        elif st["keyed"]: r["ptt"] = True              # (tx_meters asks the radio itself whether it transmits)
        else:
            c, v = rig.cmd("t")
            if c == 0: r["ptt"] = v.get("PTT") == "1"
        if silent: pass
        elif r.get("ptt"):
            m = tx_meters(); r.update(m); swr_guard(m)
        else:
            c, v = rig.cmd("l RAWSTR")                   # 0..15 on the FT-897 (S0..S9+60)
            if c == 0:
                try:
                    r["smeter"] = radio.smeter(int(float(v.get("value", 0))))
                    if st["rx"]: sm_hist.append((time.time(), r["smeter"]))
                except ValueError: pass
        if n % ((20 if st["audio"] is not None else 10) if quiet else 4) == 0 and not st["keyed"] and not silent:
            c, v = rig.cmd("v")
            if c == 0: r["vfo"] = v.get("VFO")
            c, v = rig.cmd("s")
            if c == 0: r["split"] = v.get("Split") == "1"; r["tx_vfo"] = st["tx_vfo"] = v.get("TX VFO")
            if r.get("vfo") and r.get("freq"): st["vfo_freq"][r["vfo"]] = r["freq"]
            c, v = rig.cmd("\\get_dcd")
            if c == 0: r["busy"] = v.get("DCD") == "1"
            if KNOWN and RADIO.caps["reports"]:             # the FT-891 tells more than the FT-897
                rpt_read(); st["rit"] = radio.info.get("rit", st["rit"])
                w = radio.power()
                if w: r["power_w"] = w
        n += 1
        r["ts"] = time.time()
        with lock: st["rig"].update(r)
        if quiet:                                  # wait 10 s (0.5 s), less if the radio is keyed or a panel command comes in
            while time.time() - t0 < (1.6 if st["stuck"] else 60 if bcq else 10 if silent else 0.5) and not (bcq and not bc_quiet()) and not (silent and st.get("smeter_live")) and not st["keyed"] and time.time() - st.get("cmd_at", 0) > 1.5: time.sleep(0.02)
        else: time.sleep(max(0.03, 0.2 - (time.time() - t0)))

# ---------------------------------------------------------------- takeover
def take_control(ip, label):
    with lock:
        st["owner"] = ip; st["owner_name"] = label; st["owner_seen"] = time.time()
        kb = st["keyed_by"] or ""; keyed = st["keyed"]
        aud = st["audio"] if st["audio_ip"] != ip and not (st["audio_ip"] == "127.0.0.1" and ip in (wl["by"], ap["by"])) else None
        cats = [v for v in st["cat_clients"].values() if v["ip"] not in (ip, "127.0.0.1")]
    log(f"TAKE CONTROL by {label}: closing {len(cats)} CAT connection(s)" + (" and the audio link" if aud else ""))
    if wl_radio() and wl["by"] != ip: wl_stop(f"radio taken over by {label}")
    if ap_running() and ap["by"] != ip: ap_stop(f"radio taken over by {label}")
    if st["fl"] and fl["by"] != ip: fl_set(False, f"radio taken over by {label}")
    if pk_running() and pk["by"] != ip: pk_stop(f"radio taken over by {label}")
    if cwq["ip"] and cwq["ip"] != ip:                  # the CW keyer's queue belonged to someone else
        with cw_lock: cwq["text"].clear(); cwq["played"].clear()
        cwtl.clear(time.time())
    if keyed and not (kb.startswith(ip + ":") or kb in ("web:" + ip, "cw:" + ip)):
        safety_unkey(f"taken over by {label}")
    if aud is not None:
        try:
            with audio_send_lock: send_frame(aud, b"B", f"radio taken over by {label}".encode())
        except OSError: pass
        drop_audio(aud, f"taken over by {label}")
    for v in cats:
        for sk in (v["sock"], v["up"]):
            try: sk.shutdown(socket.SHUT_RDWR)
            except OSError: pass

def label_of(ip):
    with lock: n = (st["panels"].get(ip) or {}).get("name") or host_name(ip)
    return n if n == ip else f"{n} ({ip})"

def in_use_by(ip):
    """The other computer that is using the radio now (None = nobody): the one in control, or else whoever is
    transmitting, has the audio link, or has an app on the CAT port."""
    with lock:
        if st["owner"]: return st["owner"] if st["owner"] != ip else None
        here = lambda k: wl["by"] or ap["by"] or k if k == "127.0.0.1" else k          # Winlink / APRS on the Pi: whoever started it
        kb = st["keyed_by"] or ""
        if st["keyed"]:
            k = here(kb[4:] if kb.startswith("web:") else kb[3:] if kb.startswith("cw:") else kb.rsplit(":", 1)[0])
            if k != ip: return k
        if st["audio"] is not None and here(st["audio_ip"]) != ip and time.time() - st["last_frame"] < 5: return here(st["audio_ip"])
        return next((v["ip"] for v in st["cat_clients"].values() if v["ip"] not in (ip, "127.0.0.1")), None)

def ask_control(ip, name):
    """Take control: at once if nobody else is using the radio, else the user is asked. -> (error, state)"""
    with lock:
        other = in_use_by(ip); q = st["req"]
        if other is not None and q and q["ip"] != ip: return f"{q['name']} has already asked for control", ""
        if other is not None and q: return "", "waiting"
        no = st["answers"].get(ip) if other is not None else None
        if no and not no["yes"] and time.time() - no["at"] < 60: return no["why"] + f". Ask again in {60 - int(time.time() - no['at'])} s", ""
        st["answers"].pop(ip, None)
        if other is not None:
            st["req"] = {"ip": ip, "name": label_of(ip), "to": other, "at": time.time(), "yes": None}
            log(f"{st['req']['name']} asks {label_of(other)} for control")
            return "", "waiting"
    take_control(ip, label_of(ip)); return "", "granted"

def answer(ip, yes):
    with lock:
        q = st["req"]
        if not q or q["to"] != ip: return "there is no request to answer"
        q["yes"] = bool(yes)
        if not yes: end_request(f"{label_of(ip)} is keeping the radio")
    return ""

def end_request(why, yes=False):
    with lock:
        q = st["req"]; st["req"] = None
        if q: st["answers"][q["ip"]] = {"yes": yes, "why": why, "at": time.time()}; log(f"request by {q['name']}: {why}")

def request_step():
    """A pending request: granted when the user agrees or does not answer in time, but never in the middle of a transmission."""
    with lock:
        q = st["req"]
        if not q: return
        now = time.time(); p = st["panels"].get(q["ip"])
        if not p or now - p["seen"] > 10: return end_request("the panel that asked was closed")
        other = in_use_by(q["ip"])
        if other is None: q["yes"] = True
        elif other != q["to"]: q.update(to=other, at=now, yes=None); return       # someone else has it now: ask them
        if q["yes"] is None:
            if now - q["at"] < cfg["answer_s"]: return
            if cfg["no_answer"] == "refuse": return end_request("no answer")
        if st["keyed"]: return
        ip = q["ip"]; end_request("granted" if q["yes"] else "granted: no answer", True)
    take_control(ip, label_of(ip))                                   # (outside the lock: it talks to other computers)

def release_control(ip):
    with lock:
        if st["owner"] is None: return
        log(f"control released by {st['owner_name']}"); st["owner"] = st["owner_name"] = None

# ---------------------------------------------------------------- web panel
MODES = RADIO.modes
if RADIO.key == "ft891": acc.MODE_NAME.update(PKTUSB="DATA-U", PKTLSB="DATA-L", FMN="FM-N")
def cur_mode(): return "DLSB" if st["lsb"] else "DCW" if st["cw"] else "DKB" if st["kb"] else "DSV" if st["sv"] else "DRX" if st["rx"] else "DFL" if st["fl"] else "DDV" if st["dv"] else st["rig"].get("mode")     # the mode as the panel shows it
PANEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "panel.html")

def web_ptt(ip, on, start=False):
    """on: start = the button was just pressed; without it the message only keeps a transmission going, so a button that is
    still held after a safety un-key does not key the radio again."""
    who = "web:" + ip
    if on:
        with lock:
            if st["keyed"]:
                if st["keyed_by"] == who: st["web_ptt_seen"] = time.time(); return 0, ""
                return 1, f"already keyed by {st['keyed_by']}"
        if st["cw"] and start: return 1, "in the CW keyer mode, key with the space bar or the arrow keys"
        if not start:
            s = st.get("safety"); return 1, "stopped: " + s["why"] if s and time.time() - s["at"] < 5 else "transmission ended: press PTT again"
        why = tx_block()
        if why: log(f"PTT refused for the web panel ({host_name(ip)}): {why}"); return 1, why
        with lock:
            if st["keyed"]: return 1, f"already keyed by {st['keyed_by']}"
            st["web_ptt_seen"] = time.time(); set_keyed(True, who)
        c, _ = rig.cmd("T 1")
        if c != 0: set_keyed(False, None); return c, f"radio refused PTT (RPRT {c})"
        log(f"radio KEYED from the web panel ({host_name(ip)})")
        return 0, ""
    with lock:
        mine = st["keyed"] and st["keyed_by"] == who
        # the release below takes up to ~2 s (queued voice 0.8 s + RADE's end-of-over frame, limit 1 s): the watchdog's
        # "PTT button stopped" check must not cut it short (it would drop the call sign); every other check still runs
        if mine: st["web_ptt_seen"] = time.time() + 2.5
    if not mine: return 0, ""
    # voice: the microphone never goes silent, so play only what was already queued when the button was released
    with lock: q = len(st["txq"]) / (a.rate * 2)
    time.sleep(min(q + 0.1, 0.8))
    dv_end()                                                  # RADE: its end-of-over frame first
    c, _ = rig.cmd("T 0")
    set_keyed(False, who)
    if c != 0: safety_unkey("T 0 from the web panel failed")
    return 0, ""

# ---------------------------------------------------------------- repeaters (list kept on the Pi, shared by every panel)
REPEATERS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "repeaters.json")
rep_lock = threading.Lock(); rep = {"list": [], "v": 0}
def rep_load():
    try:
        with open(REPEATERS) as f: rep["list"] = [x for x in (rep_clean(i) for i in json.load(f)) if x]
    except FileNotFoundError: pass
    except (OSError, ValueError, TypeError) as e: log(f"repeaters.json could not be read ({e}): starting with an empty list")
def rep_save():
    tmp = REPEATERS + ".tmp"
    with open(tmp, "w") as f: json.dump(rep["list"], f, indent=0)
    os.replace(tmp, REPEATERS); rep["v"] += 1
DCS = [23,25,26,31,32,36,43,47,51,53,54,65,71,72,73,74,114,115,116,122,125,131,132,134,143,145,152,155,156,162,165,172,174,
       205,212,223,225,226,243,244,245,246,251,252,255,261,263,265,266,271,274,306,311,315,325,331,332,343,346,351,356,364,365,
       371,411,412,413,423,431,432,445,446,452,454,455,462,464,465,466,503,506,516,523,526,532,546,565,606,612,624,627,631,632,
       654,662,664,703,712,723,731,732,734,743,754]
radio.dcs = DCS
def dcs_cmd(code, sql):
    """DCS code as written (23 = D023); sql: receive squelch as well, else transmit only. Code 0: CTCSS / DCS off."""
    return "D 0" if not code else (f"\\set_dcs_sql {code}" if sql else f"D {code}")
AUD_NUM = ("nr", "low", "high", "shift", "notch_f", "notch_w", "notch2_f", "notch2_w", "bass", "treble", "fmsq", "comp", "presence", "txlow", "txhigh")
AUD_BOOL = ("anotch", "notch", "notch2", "squelch", "sharp")
def aud_clean(a):
    """Audio settings saved with a favorite: names to show and the settings themselves. Never volume, mic gain or drive."""
    if not isinstance(a, dict): return None
    s = a.get("set") if isinstance(a.get("set"), dict) else {}; out = {}
    for k, v in s.items():
        if k in AUD_NUM and isinstance(v, (int, float)) and not isinstance(v, bool) and -10000 < v < 10000: out[k] = v
        elif k in AUD_BOOL and isinstance(v, bool): out[k] = v
        elif k == "agc" and v in ("off", "slow", "fast"): out[k] = v
    return {"rx": str(a.get("rx") or "").strip()[:30], "tx": str(a.get("tx") or "").strip()[:30], "set": out} if out else None
def rep_clean(i):
    """A valid list entry, or None. freq = the repeater's output, Hz."""
    try:
        hz = int(i["freq"]); off = int(i.get("offset") or 0); tone = round(float(i.get("tone") or 0), 1); dcs = int(i.get("dcs") or 0)
    except (KeyError, TypeError, ValueError, OverflowError): return None
    if not (RADIO.min_hz <= hz <= RADIO.max_hz and 0 <= off <= 99_990_000 and (tone == 0 or 60 <= tone <= 260)): return None
    if dcs not in DCS: dcs = 0
    tm = i.get("tmode")
    tm = tm if dcs and tm in ("dcs", "dsql") else tm if tone and tm in ("tone", "tsql") else "dcs" if dcs and not tone else "tone" if tone else "none"
    t = lambda k, n=60: str(i.get(k) or "").strip()[:n]
    return {"id": t("id", 24) or os.urandom(6).hex(), "name": t("name"), "call": t("call", 20), "freq": hz,
            "shift": i.get("shift") if i.get("shift") in ("+", "-") else "0", "offset": off, "tone": tone,
            "dcs": dcs, "tmode": tm,
            "loc": t("loc", 80), "county": t("county"), "state": t("state", 40), "notes": t("notes", 200),
            "fav": bool(i.get("fav")), "src": t("src", 20),
            "mode": i.get("mode") if i.get("mode") in MODES else "FM", "aud": aud_clean(i.get("aud"))}
def rep_op(j):
    op = j.get("op")
    with rep_lock:
        L = rep["list"]
        if op == "put":
            x = rep_clean(j.get("item") or {})
            if not x: return 1, "check the frequency, offset and tone"
            k = next((n for n, y in enumerate(L) if y["id"] == x["id"]), None)
            if k is None: L.append(x)
            else: L[k] = x
        elif op == "del": rep["list"] = [y for y in L if y["id"] != j.get("id")]
        elif op == "fav":
            for y in L:
                if y["id"] == j.get("id"): y["fav"] = bool(j.get("on"))
        elif op == "import":                       # adds and updates; favorites and their ids are kept
            items = j.get("items")
            if not isinstance(items, list) or len(items) > 10000: return 1, "bad import"
            key = lambda y: (y["freq"], y["call"].upper(), y["tone"]); have = {key(y): n for n, y in enumerate(L)}
            for i in items:
                x = rep_clean(i) if isinstance(i, dict) else None
                if not x: continue
                k = have.get(key(x))
                if k is None: have[key(x)] = len(L); L.append(x)
                else:                              # yours wins for the text; the file updates how it is tuned
                    y = L[k]; L[k] = {**x, "id": y["id"], "fav": y["fav"], "src": y["src"], "mode": y["mode"], "aud": y["aud"],
                                      **{t: y[t] or x[t] for t in ("name", "loc", "county", "state", "notes")}}
        elif op == "clear": rep["list"] = [y for y in L if y["fav"] or y["src"] != "import"]
        else: return 1, "unknown operation"
        if len(rep["list"]) > 20000: rep["list"] = rep["list"][:20000]
        try: rep_save()
        except OSError as e: return 1, f"could not save the list: {e}"
    return 0, ""
def rep_tune(i):
    """Frequency and mode; in FM also shift, offset, CTCSS or DCS."""
    if st["keyed"]: return 1, "transmitting"
    with rep_lock: x = next((dict(y) for y in rep["list"] if y["id"] == i), None)
    if not x: return 1, "not in the list any more"
    if x["mode"] == "DLSB":
        if st["lsb"]: return rig.cmd(f"F {raw_hz(x['freq'])}")[0], ""
        return lsb_on(x["freq"])
    if x["mode"] == "DCW":
        if st["cw"]: return rig.cmd(f"F {raw_hz(x['freq'])}")[0], ""
        return cw_on(x["freq"])
    if x["mode"] == "DDV":
        c, e = dv_on()
        return (c, e) if c else (rig.cmd(f"F {x['freq']}")[0], "")
    if st["lsb"]: lsb_set(False, "a favorite was chosen")
    if st["cw"]: cw_set(0, "a favorite was chosen")
    if st["kb"]: kb_set(False, "a favorite was chosen")
    if st["dv"]: dv_set(False, "a favorite was chosen")
    if st["sv"]: sv_set(False, "a favorite was chosen")
    if st["rx"]: rx_set(False, "a favorite was chosen")
    if st["fl"]: fl_set(False, "a favorite was chosen")
    if x["mode"] not in ("FM", "WFM", "FMN"):              # shift and tones only exist in FM
        for c in (f"F {x['freq']}", f"M {x['mode']} 0"):
            r = rig.cmd(c)[0]
            if r != 0: return r, f"the radio refused \"{c}\" (RPRT {r})"
        return 0, ""
    cmds = [f"F {x['freq']}", f"M {x['mode']} 0", f"R {x['shift']}"]
    if x["shift"] != "0" and x["offset"]: cmds.append(f"O {x['offset']}")
    if x["tmode"] in ("tone", "tsql"): cmds.append(f"C {int(round(x['tone'] * 10))}")
    cmds.append({"tone": "U TONE 1", "tsql": "U TSQL 1", "dcs": dcs_cmd(x["dcs"], False), "dsql": dcs_cmd(x["dcs"], True)}.get(x["tmode"], "U TONE 0"))
    for c in cmds:
        r = rig.cmd(c)[0]
        if r != 0 and c[:1] == "O" and not RADIO.caps["offset"]: return r, f"this repeater needs an offset of {x['offset'] / 1e6:g} MHz: set it in the radio's menu (RPT SHIFT)"
        if r != 0: return r, f"the radio refused \"{c}\" (RPRT {r})"
    return 0, ""

def simplex(why=""):
    """All repeater settings off: no shift, no CTCSS/DCS. -> (code, error). With why (a DIG mode, where the radio ignores the
    shift anyway): a refusal is only logged, so the mode still starts."""
    for c in ("R 0", "U TONE 0") + (("D 0",) if "dcs" in RADIO.caps["dcs"] else ()):
        r = rig.cmd(c)[0]
        if r != 0 and why: log(f"{why}: the radio refused \"{c}\" (RPRT {r})"); continue
        if r != 0: return r, f"the radio refused \"{c}\" (RPRT {r})"
    return 0, ""

def web_cmd(ip, j, admin=False):
    if j.get("a") not in ("audio", "smeter"): st["user_at"] = time.time()      # (someone is using the radio: scheduled fax waits)
    if st["cat_dead"] and j.get("a") not in ("audio", "smeter"): return 1, "the radio is not answering"
    act = j.get("a"); L = {} if admin else cfg["locks"]
    if act == "audio":
        if L.get("txaudio") and (j.get("act") == "reset" or any(k in acc.TX_AUDIO for k in j.get("set") or {})): return 1, "the transmit audio settings are locked by the administrator"
        if L.get("tone") and j.get("act") == "tone": return 1, "the test tone is locked by the administrator"
        if j.get("act") == "quit":                     # only the computer it runs on (or the administrator) may stop it
            with lock: mine = st["audio_ip"] == ip; keyed = st["keyed"]
            if not (mine or admin): return 1, "only the computer running the voice client can stop it"
            if keyed: return 1, "not while transmitting"
        s = j.get("set")
        if isinstance(s, dict) and isinstance(s.get("drive"), (int, float)): s["drive"] = min(s["drive"], cfg["max_drive"])
    if act == "smeter":
        st["smeter_live"] = bool(j.get("on")); return 0, ""
    if act == "audio":                                 # settings for the laptop's audio processing: passed on to its client
        m = {k: j[k] for k in ("set", "act") if k in j}
        with lock: c = st["audio"]; ok = bool(st.get("client") and st["client"].get("voice"))
        if c is None or not ok: return 1, "no voice client connected"
        audio_send(b"C", json.dumps(m).encode()[:4000]); return 0, ""
    if act == "repeater": return rep_tune(j.get("id"))
    if act == "freq":
        hz = int(j["hz"])
        if not (RADIO.min_hz <= hz <= RADIO.max_hz): return 1, "frequency out of range"
        if st["keyed"]:
            why = tx_reason(hz)
            if why: return 1, why
            if not st["rig"].get("split"): st["tx_hz"] = hz
        return rig.cmd(f"F {raw_hz(hz)}")[0], ""
    if act == "nudge":                                 # a step from where the dial is now (voice tuning)
        if st["keyed"]: return 1, "transmitting"
        d = max(-2000, min(2000, int(j["hz"]))); c, v = rig.cmd("f")
        try: hz = int(float(v.get("Frequency", 0)))
        except ValueError: hz = 0
        if c or not RADIO.min_hz <= hz + d <= RADIO.max_hz: return c or 1, "the frequency is not known"
        return rig.cmd(f"F {hz + d}")[0], ""
    if act == "mode":
        if j["mode"] not in MODES: return 1, "unknown mode"
        if st["keyed"] and acc.mode_reason(j["mode"]): return 1, acc.mode_reason(j["mode"])
        if j["mode"] == "DLSB": return lsb_on()
        if j["mode"] == "DCW": return cw_on()
        if j["mode"] == "DKB": return kb_on()
        if j["mode"] == "DSV": return sv_on()
        if j["mode"] == "DRX": return rx_on()
        if j["mode"] == "DFL": return fl_on(ip, j.get("stop_voice") is True)
        if j["mode"] == "DDV": return dv_on()
        if st["lsb"] or st["cw"] or st["kb"] or st["sv"] or st["rx"] or st["fl"] or st["dv"]:
            if st["keyed"]: return 1, "transmitting"
            lsb_leave(True, f"{j['mode']} chosen"); cw_leave(True, f"{j['mode']} chosen")
            if st["kb"]: kb_set(False, f"{j['mode']} chosen")
            if st["dv"]: dv_set(False, f"{j['mode']} chosen")
            if st["sv"]: sv_set(False, f"{j['mode']} chosen")
            if st["rx"]: rx_set(False, f"{j['mode']} chosen")
            if st["fl"]: fl_set(False, f"{j['mode']} chosen")
        return rig.cmd(f"M {j['mode']} 0")[0], ""
    if act == "vfo":
        if j["vfo"] not in ("VFOA", "VFOB"): return 1, "bad VFO"
        if st["keyed"]: return 1, "transmitting"
        if st["lsb"] or st["cw"]: return 1, "leave LSB voice / CW keyer first (press another mode)"
        return rig.cmd(f"V {j['vfo']}")[0], ""
    if act == "swap":
        if not RADIO.caps["swap"] or not KNOWN: return 1, "not on this radio"
        if st["keyed"]: return 1, "transmitting"
        return radio.swap(), ""
    if act == "power":
        if not RADIO.caps["power"] or not KNOWN: return 1, "this radio's power can't be set from here"
        if st["keyed"]: return 1, "transmitting"
        lo, hi = RADIO.caps["power"]; return radio.power(max(lo, min(hi, int(j["w"])))), ""
    if act == "split":
        if st["keyed"]: return 1, "transmitting"
        if st["lsb"] or st["cw"]: return 1, "leave LSB voice / CW keyer first (press another mode)"
        with lock: cur = st["rig"].get("vfo") or "VFOA"
        tx = "VFOB" if cur == "VFOA" else "VFOA"
        return rig.cmd(f"S {1 if j['on'] else 0} {tx}")[0], ""
    if act == "rit":
        hz = max(-9990, min(9990, int(j["hz"])))
        c = rig.cmd(f"J {hz}")[0]
        if c == 0:
            with lock: st["rit"] = hz
        return c, ""
    if act == "shift":
        if j["dir"] not in ("+", "-", "0"): return 1, "bad shift"
        return rig.cmd(f"R {j['dir']}")[0], ""
    if act == "offset":
        c = rig.cmd(f"O {max(0, min(99_990_000, int(j['hz'])))}")[0]
        return c, "" if RADIO.caps["offset"] or not c else "the offset of this radio is set in its own menu (RPT SHIFT 28MHz / 50MHz)"
    if act == "tone":                                  # CTCSS tone in Hz, e.g. 100.0
        return rig.cmd(f"C {int(round(float(j['hz']) * 10))}")[0], ""
    if act == "dcs":                                   # {"code": 23, "on": "off" | "dcs" | "dsql"}
        code = int(j.get("code") or 0)
        if j.get("on") == "off": return rig.cmd(dcs_cmd(0, False))[0], ""
        if code not in DCS or j.get("on") not in RADIO.caps["dcs"]: return 1, "unknown DCS code, or not possible on this radio"
        return rig.cmd(dcs_cmd(code, j["on"] == "dsql"))[0], ""
    if act == "simplex": return simplex()               # all repeater settings off
    if act in ("TONE", "TSQL", "LOCK"):
        return rig.cmd(f"U {act} {1 if j['on'] else 0}")[0], ""
    return 1, "unknown command"

def state_for(ip, role=""):
    now = time.time()
    with lock:
        q = st["req"]; an = st["answers"].get(ip); sf = st.get("safety"); hz = vhz(st["rig"].get("freq") or 0)
        access = {"role": role, "admin_set": acc.has("admin"), "need_pw": acc.has("oper") and not role, "need_control": cfg["need_control"],
                  "in_use": label_of(in_use_by(ip)) if in_use_by(ip) else None, "max_drive": cfg["max_drive"], "locks": cfg["locks"],
                  "req": {"name": q["name"], "to_me": q["to"] == ip, "mine": q["ip"] == ip, "to": label_of(q["to"]), "yes": q["yes"],
                          "left": max(0, round(cfg["answer_s"] - (now - q["at"]))), "no_answer": cfg["no_answer"]} if q else None,
                  "answer": an if an and now - an["at"] < 8 else None, "bands": acc.locked_bands(), "trips": dict(acc.trips), "modes": dict(cfg["modes"]), "hide_locked": cfg["hide_locked"],
                  "tx_why": (lambda t: ("the repeater shift would transmit on " + acc.mhz(t) + ": " if t != hz else "") + tx_reason(t) if tx_reason(t) else "")(tx_freq(hz, st["rig"].get("mode"))) if hz and not st["rig"].get("split") else "" if cfg["tx"] else acc.reason(1),
                  "mode_why": acc.mode_reason(cur_mode()),
                  "safety": sf if sf and now - sf["at"] < 15 else None, "swr_on": cfg["swr"]["on"], "swr_level": cfg["swr"]["level"],
                  "meter_ok": st["meter_ok"], "reset_admin": cfg["swr"]["reset"] == "admin", "stuck": st["stuck"]}
        access["tx_why"] = access["tx_why"] or access["mode_why"]
        cats = [{"ip": v["ip"], "name": host_name(v["ip"]), "since": int(now - v["since"])}
                for v in st["cat_clients"].values() if v["ip"] != "127.0.0.1"]
        panels = [{"ip": k, "name": v["name"]} for k, v in st["panels"].items() if now - v["seen"] < 5]
        return {"bridge": VERSION, "release": RELEASE, "radio": {"key": RADIO.key, "name": RADIO.name, "min": RADIO.min_hz, "max": RADIO.max_hz, "caps": RADIO.caps, "ticks": RADIO.ticks, "problem": radio.check()}, "you": ip, "rig_ok": st["rig_ok"] and not st["cat_dead"], "rig": {**st["rig"], "freq": hz, "mode": "DLSB" if st["lsb"] else "DCW", "dial": st["rig"].get("freq")} if st["lsb"] or st["cw"] else {**st["rig"], "freq": hz, "mode": "DKB" if st["kb"] else "DSV" if st["sv"] else "DRX" if st["rx"] else "DFL" if st["fl"] else "DDV", "dial": st["rig"].get("freq")} if (st["kb"] or st["sv"] or st["rx"] or st["fl"] or st["dv"]) and st["rig"].get("mode") == "PKTUSB" or st["rx"] and st["rig"].get("mode") == rx_mode() else dict(st["rig"]), "lsb": st["lsb"], "cw": cw_state(), "kb": kb_state(), "sv": sv_state(), "rx": rx_state(), "fl": fl_state(), "dv": dv_state(), "wf": wf_state(), "packet": pk_state_all(), "sched": sched_state(), "winlink": wl_state(), "drive_advice": {k: adv_for(k) for k in ADV_MODES}, "aprs": ap_summary(), "vara": vm_summary(), "rpt": {**st["rpt"], "tx": tx_freq(hz, st["rig"].get("mode")) if hz else 0},
                "rig_age": round(now - st["rig"].get("ts", 0), 1), "rit": st["rit"], "smeter_live": st.get("smeter_live", False), "rig_quiet": bc_quiet(),
                "rep_v": rep["v"], "dcs_codes": DCS, "listening": st["audio"] is not None,
                "client": st.get("client") if st["audio"] is not None and now - st.get("client_ts", 0) < 5 else None,
                "keyed": st["keyed"], "keyed_by": st["keyed_by"], "keyed_for": round(now - st["key_ts"], 1),
                "tx_timeout": cfg["tx_timeout"], "mine": st["keyed_by"] == "web:" + ip,
                "owner": st["owner"], "owner_name": st["owner_name"], "allowed": allowed(ip),
                "audio": ({"name": st["audio_addr"], "ip": st["audio_ip"], "since": int(now - st["audio_since"])}
                          if st["audio"] is not None else None),
                "cat": cats, "panels": panels, "modes": MODES, "access": access}

class Web(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *args): pass
    def reply(self, code, body, ctype="application/json"):
        if not isinstance(body, bytes): body = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY"); self.send_header("X-Content-Type-Options", "nosniff")
        for h in self.extra: self.send_header(*h)
        self.extra = []
        self.end_headers(); self.wfile.write(body)
    extra = []
    def ours(self, post):
        """Only from the panel's own pages: another website can't send its own headers here, and can't use its own name."""
        host = self.headers.get("Host", ""); o = self.headers.get("Origin")
        if not acc.host_ok(host, socket.gethostname()):
            self.close_connection = True
            self.reply(403, {"error": "open the panel by the Pi's address (the administrator can allow other names)"}); return False
        if (o is not None and o not in ("http://" + host, "https://" + host)) or self.headers.get("Sec-Fetch-Site") == "cross-site" and post or \
           post and (self.headers.get("X-Panel") != "1" or not (self.headers.get("Content-Type") or "").startswith("application/json")):
            self.close_connection = True
            self.reply(403, {"error": "request refused: reload this page"}); return False
        return True
    def token(self):
        try: m = SimpleCookie(self.headers.get("Cookie", "")).get("ft897s")
        except CookieError: m = None
        return m.value if m else ""
    def set_token(self, t): self.extra = [("Set-Cookie", f"ft897s={t}; Path=/; HttpOnly; SameSite=Strict" + ("" if t else "; Max-Age=0"))]
    def ident(self):
        ip = ip_of(self.client_address)
        name = self.headers.get("X-Panel-Name", "")[:40] or host_name(ip)
        with lock:
            st["panel_seen"] = time.time(); st["panels"][ip] = {"name": name, "seen": time.time()}
        seen(ip)
        return ip, name
    def do_GET(self):
        if not self.ours(False): return
        if self.path == "/admin":
            try:
                with open(os.path.join(os.path.dirname(PANEL), "admin.html"), "rb") as f: return self.reply(200, f.read(), "text/html; charset=utf-8")
            except OSError: return self.reply(404, b"admin.html missing", "text/plain")
        if self.path == "/api/admin":
            r = acc.role(self.token(), ip_of(self.client_address))
            j = {"role": r, "admin_set": acc.has("admin"), "oper_set": acc.has("oper"), "radio": {"key": RADIO.key, "name": RADIO.name, "max": RADIO.max_hz, "modes": MODES, "labels": acc.MODE_NAME}}
            if r == "admin":
                with acc.lock: j.update(cfg=json.loads(json.dumps(cfg)), trips=dict(acc.trips), problem=acc.problem, version=VERSION, aprs_pass_set=bool(acc.aprs_pass()),
                                  onair_installed=os.path.exists(os.path.expanduser("~/.config/onair-sign.json")))
                with lock: j["rig"] = dict(st["rig"])
            return self.reply(200, j)
        if self.path.split("?")[0] == "/aprs":
            try:
                with open(os.path.join(os.path.dirname(PANEL), "aprs.html"), "rb") as f: return self.reply(200, f.read(), "text/html; charset=utf-8")
            except OSError: return self.reply(404, b"aprs.html missing", "text/plain")
        if self.path.split("?")[0] == "/vara":
            try:
                with open(os.path.join(os.path.dirname(PANEL), "vara.html"), "rb") as f: return self.reply(200, f.read(), "text/html; charset=utf-8")
            except OSError: return self.reply(404, b"vara.html missing", "text/plain")
        if self.path.split("?")[0] == "/api/vara":
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            try: since = int(q.get("since", ["0"])[0])
            except ValueError: since = 0
            return self.reply(200, vm_view(since))
        if self.path.split("?")[0] == "/varac":
            try:
                with open(os.path.join(os.path.dirname(PANEL), "varac.html"), "rb") as f: return self.reply(200, f.read(), "text/html; charset=utf-8")
            except OSError: return self.reply(404, b"varac.html missing", "text/plain")
        if self.path == "/api/mail": return self.reply(200, {**mail_state(), "need_pw": mail_need_pw(acc.role(self.token(), ip_of(self.client_address)))})
        if self.path.startswith("/api/mail/"):
            if mail_need_pw(acc.role(self.token(), ip_of(self.client_address))): return self.reply(401, {"error": "sign in to use Mail"})
            c, r = mail_get(self.path)
            if isinstance(r, tuple):                   # an attachment: always downloaded, never shown as a page of this site
                d, ct, name = r
                self.extra = [("Content-Disposition", "attachment; filename*=UTF-8''" + urllib.parse.quote(name, safe="")), ("Content-Security-Policy", "sandbox")]
                return self.reply(200, d, ct)
            return self.reply(c, r)
        if self.path == "/api/varac": return self.reply(200, VARAC.read())   # read-only: VarAC is operated in its own window
        if self.path.startswith("/static/"):                  # the map library and APRS icons, kept on the Pi (works with no internet)
            base = os.path.realpath(os.path.join(os.path.dirname(PANEL), "static"))
            fp = os.path.realpath(os.path.join(base, self.path.split("?")[0][len("/static/"):]))
            ct = {".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".md": "text/plain; charset=utf-8"}.get(os.path.splitext(fp)[1])
            if not fp.startswith(base + os.sep) or not ct or not os.path.isfile(fp): return self.reply(404, {"error": "not found"})
            with open(fp, "rb") as f: return self.reply(200, f.read(), ct)
        if self.path in ("/", "/index.html"):
            try:
                with open(PANEL, "rb") as f: return self.reply(200, f.read(), "text/html; charset=utf-8")
            except OSError: return self.reply(404, b"panel.html missing", "text/plain")
        if self.path == "/api/state":
            ip, _ = self.ident(); return self.reply(200, state_for(ip, acc.role(self.token(), ip)))
        if self.path == "/api/aprs": return self.reply(200, ap_full())
        if self.path.startswith("/api/wfid/preview.png?"):           # the picture as it will look on a waterfall
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1]); L, why = wfm.lines_of((q.get("text") or [""])[0], my_call() or "N0CALL")
            return self.reply(200, svm.png(wfm.preview_rows(L)), "image/png") if L else self.reply(400, {"error": why})
        if self.path == "/api/freedv/stations": return self.reply(200, {"stations": REP.stations(), "rep": REP.state(), "now": time.time()})
        if self.path.split("?")[0] == "/wefax/live.png":
            d = fax_live_png(); return self.reply(200, d, "image/png") if d else self.reply(404, {"error": "no chart coming in"})
        m = re.fullmatch(r"/wefax/(original/)?" + FAX_NAME, self.path.split("?")[0])
        if m:
            try:
                with open(os.path.join(FAX_ORIG if m[1] else FAX_DIR, m[2]), "rb") as f: return self.reply(200, f.read(), "image/png")
            except OSError: return self.reply(404, {"error": "not found"})
        m = re.fullmatch(r"/sstv/cards/(.+)\.png", urllib.parse.unquote(self.path.split("?")[0]))
        if m:
            if m[1] not in card_list(): return self.reply(404, {"error": "no such card"})
            try:
                with open(os.path.join(SV_CARDS, m[1] + ".png"), "rb") as f: return self.reply(200, f.read(), "image/png")
            except OSError: return self.reply(404, {"error": "not found"})
        if self.path.split("?")[0] == "/sstv/live.png":
            d = sv_live_png(); return self.reply(200, d, "image/png") if d else self.reply(404, {"error": "no picture coming in"})
        m = re.fullmatch(r"/sstv/(\d{8}-\d{6}-[a-z0-9]+(?:-sent)?\.png)", self.path.split("?")[0])
        if m:
            try:
                with open(os.path.join(SV_DIR, m[1]), "rb") as f: return self.reply(200, f.read(), "image/png")
            except OSError: return self.reply(404, {"error": "not found"})
        if self.path.startswith("/api/aprs/track?"):          # one station's whole track, with when it was at each waypoint
            c = (urllib.parse.parse_qs(self.path.split("?", 1)[1]).get("call") or [""])[0]
            with ap_lock: s = ap["stations"].get(c); tr = [list(t) for t in (s.get("track") or [])] if s else None
            return self.reply(200, {"call": c, "track": tr, "now": time.time(), "m": TRK_M}) if s else self.reply(404, {"error": "no such station"})
        if self.path == "/api/maps": return self.reply(200, maps_info())
        m = re.fullmatch(r"/tiles/([a-z0-9-]{1,20})/(\d{1,2})/(\d{1,7})/(\d{1,7})(\.\w{3,4})?", self.path.split("?")[0])
        if m:                                              # offline map tiles, from the downloaded areas
            d = mapstore.tile(m[1], int(m[2]), int(m[3]), int(m[4]))
            return self.reply(200, d, "image/jpeg") if d else self.reply(404, b"", "image/jpeg")
        if self.path.split("?")[0] == "/api/faxlog":          # the reception log, by station, frequency and hour
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            try: days = max(1, min(400, int(q.get("days", ["30"])[0])))
            except ValueError: days = 30
            return self.reply(200, {"days": days, "rows": FAXLOG.summary(days)})
        if self.path.split("?")[0] == "/api/bcast":           # broadcast stations: FM / AM near you, shortwave on the air now
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query); b = q.get("band", ["FM"])[0]
            if b not in BC_RANGE: b = "FM"
            return self.reply(200, {"band": b, "list": bc_list(b)[:400], "loc": bc["loc"], "at": bc["at"]})
        if self.path == "/api/repeaters":
            with rep_lock: return self.reply(200, {"list": rep["list"], "v": rep["v"]})
        if self.path.split("?")[0] == "/api/audio": return self.audio_stream()
        self.reply(404, {"error": "not found"})
    def audio_stream(self):
        """Listen-only audio for the waterfall: frames of type (R receive, T transmit), length (2 bytes), 16-bit mono PCM
        at 8 kHz (48 kHz with ?full=1). Ends when the viewer closes it; does not use up the laptop audio link."""
        if len(taps) >= TAP_MAX: return self.reply(503, {"error": "too many waterfall viewers"})
        q = queue.Queue(maxsize=250)                        # 5 s
        self.close_connection = True; self.connection.settimeout(5)
        full = "full=1" in self.path
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("X-Audio-Rate", str(a.rate if full else a.rate // max(1, a.rate // 8000)))
        self.send_header("Cache-Control", "no-store"); self.send_header("Connection", "close")
        self.end_headers()
        taps[q] = full
        try:
            while True:
                try: d = q.get(timeout=3)
                except queue.Empty: d = b"K\0\0"          # keep-alive, also notices a viewer that has gone
                while not q.empty() and len(d) < 4000: d += q.get_nowait()
                self.wfile.write(d); self.wfile.flush()
        except (OSError, queue.Empty): pass
        finally: taps.pop(q, None)
    def do_POST(self):
        if not self.ours(True): return
        ip, name = self.ident()
        try:
            n = int(self.headers.get("Content-Length", 0))
            if not 0 <= n <= 8_000_000: self.close_connection = True; return self.reply(413, {"error": "too big"})
            j = json.loads(self.rfile.read(n) or b"{}") if n else {}
            if not isinstance(j, dict): raise ValueError
        except (ValueError, OSError): return self.reply(400, {"error": "bad request"})
        role = acc.role(self.token(), ip); admin = role == "admin"
        try:
            if self.path == "/api/login":
                r, t = acc.login(ip, str(j.get("password") or "")[:200])
                if not r: log(f"sign-in refused for {label_of(ip)}: {t}"); return self.reply(403, {"error": t})
                log(f"{label_of(ip)} signed in ({r})"); self.set_token(t); return self.reply(200, {"ok": True, "role": r})
            if self.path == "/api/logout": acc.logout(self.token()); self.set_token(""); return self.reply(200, {"ok": True})
            if self.path == "/api/admin": return self.admin_post(ip, j, admin)
            if self.path == "/api/take":
                if j.get("force") and admin: log(f"{label_of(ip)} takes over as administrator"); end_request("the administrator took over"); take_control(ip, label_of(ip)); return self.reply(200, {"ok": True, "state": "granted"})
                if acc.has("oper") and not role: return self.reply(401, {"error": "password needed to take control"})
                err, state = ask_control(ip, name)
                return self.reply(409, {"error": err}) if err else self.reply(200, {"ok": True, "state": state})
            if self.path == "/api/answer":
                err = answer(ip, j.get("yes") is True); return self.reply(409, {"error": err}) if err else self.reply(200, {"ok": True})
            if self.path == "/api/cancel":
                with lock:
                    if st["req"] and st["req"]["ip"] == ip: log(f"{st['req']['name']} no longer asks for control"); st["req"] = None
                return self.reply(200, {"ok": True})
            if self.path == "/api/release":
                if st["owner"] == ip: release_control(ip)
                return self.reply(200, {"ok": True})
            if self.path == "/api/swr_reset" and (admin or allowed(ip)):
                if cfg["swr"]["reset"] == "admin" and not admin: return self.reply(403, {"error": "only the administrator can reset this"})
                b = str(j.get("band"))[:12]
                if acc.untrip(b): log(f"high-SWR lock on {b} reset by {label_of(ip)}")
                return self.reply(200, {"ok": True})
            if self.path == "/api/mail":                    # Mail needs the panel sign-in (if any password is set), not control of the radio
                if mail_need_pw(role): return self.reply(401, {"error": "sign in to use Mail"})
                c, r = mail_op(ip, j)
                return self.reply(200, {"ok": True, **r}) if c == 0 else self.reply(c, {"error": r})
            if not allowed(ip):
                if self.path == "/api/ptt" and not j.get("on"): return self.reply(200, {"ok": True})
                return self.reply(403, {"error": why_not()})
            if self.path in ("/api/ptt", "/api/aprs", "/api/winlink", "/api/rx", "/api/sstv", "/api/kb", "/api/cw", "/api/fl", "/api/packet", "/api/dv", "/api/wfid") \
                    and not (self.path == "/api/rx" and j.get("op") in ("fax_start", "fax_delete", "fax_turn")):    # (starting a chart by hand helps a scheduled run)
                st["user_at"] = time.time()                  # someone is using the radio: the scheduler steps back
            if self.path == "/api/ptt":
                c, err = web_ptt(ip, j.get("on") is True, j.get("start") is True)
            elif self.path == "/api/maps":
                c, res = maps_op(ip, j)
                if c == 0: return self.reply(200, {"ok": True, **(res if isinstance(res, dict) else {})})
                err = res
            elif self.path == "/api/aprs":
                c, err = ap_op(ip, j)
                if c == 0 and err: return self.reply(200, {"ok": True, "note": err})
            elif self.path == "/api/winlink":
                c, err = wl_op(ip, j)
            elif self.path == "/api/vara":
                if j.get("op") in ("start", "stop", "aprs", "winlink"): st["user_at"] = time.time()
                c, err = vm_op(ip, j)
                if c == 0 and err: return self.reply(200, {"ok": True, "note": err})
            elif self.path == "/api/rx":
                c, err = rx_op(ip, j, admin)
            elif self.path == "/api/sched":
                c, err = sched_op(ip, j)
            elif self.path == "/api/packet":
                c, err = pk_op(ip, j)
                if c == 0 and err: return self.reply(200, {"ok": True, "note": err})
            elif self.path == "/api/fl":
                c, err = fl_op(ip, j, admin)
                if c == 0 and isinstance(err, dict): return self.reply(200, {"ok": True, **err})
            elif self.path == "/api/sstv":
                c, err = sv_op(ip, j, admin)
                if c == 0 and isinstance(err, dict): return self.reply(200, {"ok": True, **err})
            elif self.path == "/api/wfid":
                c, err = wf_op(ip, j, admin)
                if c == 0 and isinstance(err, dict): return self.reply(200, {"ok": True, **err})
            elif self.path == "/api/dv":
                c, err = dv_op(ip, j)
                if c == 0 and isinstance(err, dict): return self.reply(200, {"ok": True, **err})
            elif self.path == "/api/kb":
                c, err = kb_op(ip, j, admin)
                if c == 0 and isinstance(err, dict): return self.reply(200, {"ok": True, **err})
            elif self.path == "/api/cw":
                c, err = cw_op(ip, j, admin)
                if c == 0 and isinstance(err, dict): return self.reply(200, {"ok": True, **err})
            elif self.path == "/api/repeaters":
                if cfg["locks"]["repeaters"] and not admin: return self.reply(403, {"error": "the repeater list is locked by the administrator"})
                c, err = rep_op(j)
            elif self.path == "/api/cmd":
                c, err = web_cmd(ip, j, admin)
                if j.get("a") not in ("audio", "smeter"): st["cmd_at"] = time.time()
                if c == 0 and a.verbose and j.get("a") != "audio": log(f"web panel {name}: {j}")
            else: return self.reply(404, {"error": "not found"})
        except (KeyError, ValueError, TypeError) as e:
            return self.reply(400, {"error": f"bad request ({e})"})
        if c != 0: return self.reply(409, {"error": err or f"radio answered RPRT {c}"})
        self.reply(200, {"ok": True})
    def admin_post(self, ip, j, admin):
        op = j.get("op"); pw = str(j.get("password") or "")
        if op == "setup":                                      # the first administrator password
            with acc.lock:
                if acc.has("admin"): return self.reply(409, {"error": "the administrator password is already set: sign in"})
                if not 8 <= len(pw) <= 200: return self.reply(400, {"error": "use at least 8 characters"})
                acc.set_password("admin", pw)
            log(f"administrator password set by {label_of(ip)}")
        elif not admin: return self.reply(403, {"error": "sign in as administrator"})
        elif op == "save":
            try:
                acc.update(j.get("cfg") or {})
                if "aprs_pass" in j: acc.set_aprs_pass(j["aprs_pass"]); log(f"APRS-IS passcode {'set' if j['aprs_pass'] else 'removed'} by {label_of(ip)}")
            except ValueError as e: return self.reply(400, {"error": str(e)})
            except OSError as e: return self.reply(500, {"error": f"could not save: {e}"})
            if cfg["mic"] is not None or cfg["spk"] is not None:
                d = find_card(); cid = card_index(d) if d and d != "null" else None
                if cid: set_levels(cid)
            log(f"settings changed by {label_of(ip)}"); return self.reply(200, {"ok": True, "cfg": cfg})
        elif op == "password":
            which = j.get("which")
            if which not in ("admin", "oper"): return self.reply(400, {"error": "bad request"})
            if not acc.check("admin", str(j.get("current") or "")): return self.reply(403, {"error": "the current administrator password is wrong"})
            if pw or which == "admin":
                if not 8 <= len(pw) <= 200: return self.reply(400, {"error": "use at least 8 characters"})
                if acc.check("oper" if which == "admin" else "admin", pw): return self.reply(400, {"error": "the two passwords must be different"})
            elif which == "oper": pw = ""
            acc.set_password(which, pw); log(f"{which} password {'changed' if pw else 'removed'} by {label_of(ip)}")
            if which == "oper":                                # stay signed in as administrator
                pw = str(j.get("current") or "")
        else: return self.reply(400, {"error": "bad request"})
        r, t = acc.login(ip, pw); self.set_token(t if r else "")
        return self.reply(200, {"ok": True, "role": r})

def web_server():
    rep_load()
    if not a.web_port: return time.sleep(1e9)
    srv = ThreadingHTTPServer((a.bind, a.web_port), Web); srv.daemon_threads = True
    log(f"web panel on http://{socket.gethostname()}.local:{a.web_port}/")
    srv.serve_forever()

def on_stop(signum, frame):
    for f in (wl_stop, mail_stop, ap_stop, pk_stop, lambda why: fl_set(False, why)):
        try: f("the bridge stops")
        except Exception: pass
    try: ap_save_stns(); adv_save()
    except Exception: pass
    if st["keyed"]:
        try: rig_cmd("T 0", timeout=1)
        except OSError: pass
        if KNOWN:
            try: radio.release()
            except Exception: pass
    if rig_proc and rig_proc.poll() is None: rig_proc.terminate()
    log("bridge stopped"); os._exit(0)

if __name__ == "__main__":
    acc.load(); rpt_load(); cw_load(); wl_load(); ap_load(); adv_load(); kb_load(); sv_load(); wf_load(); rx_load(); bc_load(); sched_load(); fl_load(); dv_load(); pk_load(); cw_dec.set_f(cwset["pitch"])
    if acc.problem: log(acc.problem + ": no transmitting until the administration page is saved")
    signal.signal(signal.SIGTERM, on_stop); signal.signal(signal.SIGINT, on_stop)
    log(f"W5PL FT-897D network bridge {VERSION} (yaesu-netradio {RELEASE})" + (f", radio {RADIO.name}" if RADIO.key != "ft897d" else "") + (" (DUMMY test mode)" if a.dummy else ""))
    def supervised(fn):
        while True:                            # a bug in one part must not silently stop it (or the watchdog)
            try: fn()
            except Exception as e:
                import traceback; log(f"{fn.__name__} failed: {e!r}\n{traceback.format_exc()}"); time.sleep(2)
    for fn in (rig_loop, watchdog, cat_server, audio_server, rx_loop, tx_loop, poller, web_server, cw_loop, cw_rx_loop, kb_loop, kb_rx_loop, sv_loop, sv_rx_loop, tls_server, rx_dec_loop, sched_loop, prop_loop, fl_loop, pk_loop, ap_kiss_loop, ap_2m_loop, ap_is_loop, ap_house_loop, rep_loop, wf_loop):
        threading.Thread(target=supervised, args=(fn,), daemon=True).start()
    while True: time.sleep(3600)
