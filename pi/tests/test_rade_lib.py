# RADE through ft897_freedv (no bridge): our transmitter into our receiver (V1 and V2), FreeDV's own off-air recording,
# the V1 call sign, the level, and that RADE does not light the older modes' sync dot. Needs rade/lib built
# (rade/build-rade.sh). Usage: python3 tests/test_rade_lib.py [path to rade_c's FDV_offair.wav]
import array, math, os, sys, time, wave
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [HERE, os.path.join(HERE, "..")]      # (run_all.sh copies it next to the bridge)
import ft897_freedv as fdv
ok = bad = 0
def t(name, cond, info=""):
    global ok, bad
    if cond: ok += 1; print("ok  ", name)
    else: bad += 1; print("FAIL", name, info)
def rms(b):
    s = array.array("h", b[:len(b) // 2 * 2]); return math.sqrt(sum(v * v for v in s) / len(s)) if s else 0
def voice(k):
    """20 ms of a voice-like sound at 48 kHz: a 140 Hz buzz with harmonics, rising and falling."""
    return array.array("h", [int(7000 * (0.6 + 0.4 * math.sin(2 * math.pi * 3 * (k * 960 + i) / 48000)) *
                             sum(math.sin(2 * math.pi * 140 * h * (k * 960 + i) / 48000) / h for h in (1, 2, 3, 5)) / 2) for i in range(960)]).tobytes()
VOICE = [voice(k) for k in range(50)]
CH = 1920                                         # 20 ms at 48 kHz, bytes

t("RADE library built and loads", fdv.why("RADEV1") == "", fdv.why("RADEV1"))
if bad: print(f"{ok} passed, {bad} failed"); sys.exit(1)

def send(mode, call, sec, level=0.5):
    """sec seconds of our RADE signal (48 kHz), then the end of the over, with silence each side."""
    tx = fdv.make_tx(mode, call); out = bytearray(48000 * 2 // 2)
    for k in range(int(sec * 50)): out += tx.process(VOICE[k % 50], level)
    tx.end()
    while tx.pending() > 0: out += tx.process(bytes(CH), level)
    out += bytes(48000)
    tx.close(); return bytes(out)
def receive(mode, sig, analog=False):
    rx = fdv.make_rx(mode, analog); locked = 0; snrs = []; spk = []; heard = None; t0 = time.time()
    for i in range(0, len(sig) - CH + 1, CH):
        o = rx.process(sig[i:i + CH]); spk.append(rms(o))
        if rx.locked: locked += 1; snrs.append(rx.snr)
        if rx.heard: heard = rx.heard[0]
    cpu = (time.time() - t0) / (len(sig) / 96000)
    rx.close(); return locked * 0.02, snrs, spk, heard, cpu

for mode in ("RADEV1", "RADEV2"):
    sig = send(mode, "N0CALL", 12)
    s = array.array("h", sig); pk = max(map(abs, s))
    t(f"{mode}: our signal at level 0.5 peaks near half scale", 13000 < pk < 20000, pk)
    lk, snrs, spk, heard, cpu = receive(mode, sig)
    t(f"{mode}: our receiver locks onto it (sync shown for most of 12 s)", lk > 8, lk)
    t(f"... SNR high (a clean signal)", snrs and max(snrs) > 10, snrs[-3:] if snrs else None)
    t(f"... speech comes out", max(spk) > 500, max(spk))
    if mode == "RADEV1": t("... the call sign sent at the end of the over comes in", heard == "N0CALL", heard)
    t(f"... receiver uses under 40% of a core", cpu < 0.4, f"{cpu:.2f}")
    # quiet: no sync, no sound
    lk2, _, spk2, _, _ = receive(mode, bytes(48000 * 2 * 4))
    t(f"{mode}: silence: never in sync, nothing heard", lk2 == 0 and max(spk2) == 0, (lk2, max(spk2)))

# the transmitter keeps up in real time
tx = fdv.make_tx("RADEV1", "N0CALL"); t0 = time.time()
for k in range(250): tx.process(VOICE[k % 50], 0.5)
cpu = (time.time() - t0) / 5; tx.close()
t("RADE V1 transmitter uses under 40% of a core", cpu < 0.4, f"{cpu:.2f}")

# an over that starts again: a second over after end() and reset()
tx = fdv.make_tx("RADEV1", "K1ABC"); out = bytearray()
for over in range(2):
    tx.reset()
    for k in range(250): out += tx.process(VOICE[k % 50], 0.5)
    tx.end()
    while tx.pending() > 0: out += tx.process(bytes(CH), 0.5)
    out += bytes(48000 * 2)
tx.close()
rx = fdv.make_rx("RADEV1"); calls = []
for i in range(0, len(out) - CH + 1, CH):
    rx.process(out[i:i + CH])
    if rx.heard and (not calls or rx.heard[1] != calls[-1][1]): calls.append(rx.heard)
rx.close()
t("two overs: the call sign comes in after each", [c[0] for c in calls] == ["K1ABC", "K1ABC"], calls)

# RADE on the air must not light the older modes' sync dot
sig = send("RADEV1", "N0CALL", 20)
for m in ("700D", "700E", "1600"):
    rx = fdv.make_rx(m); lk = 0; raw = 0
    for i in range(0, len(sig) - CH + 1, CH):
        rx.process(sig[i:i + CH]); lk += rx.locked; raw += rx.sync
    rx.close()
    t(f"a RADE V1 signal into {m}: no sync shown", lk == 0, (lk, raw))

# analog: hear the radio while not in sync
tone = array.array("h", [int(6000 * math.sin(2 * math.pi * 1000 * i / 48000)) for i in range(48000 * 2)]).tobytes()
rx = fdv.make_rx("RADEV1", analog=True); o = b"".join(rx.process(tone[i:i + CH]) for i in range(0, len(tone), CH)); rx.close()
t("analog on, no RADE signal: the radio is heard", rms(o) > 3000, rms(o))

# FreeDV's own recording off the air (rade_c's FDV_offair.wav, 8 kHz)
wav = sys.argv[1] if len(sys.argv) > 1 else os.path.expanduser("~/rade-build/rade_c/FDV_offair.wav")
if os.path.exists(wav):
    w = wave.open(wav); fs = w.getframerate(); ch = w.getnchannels(); d = array.array("h", w.readframes(w.getnframes()))
    if ch > 1: d = d[::ch]
    up = array.array("h", (v for v in d for _ in range(48000 // fs)))       # (crude, but the receiver's filter follows)
    lk, snrs, spk, heard, _ = receive("RADEV1", up.tobytes())
    t(f"FreeDV's off-air recording ({len(d) / fs:.0f} s): in sync", lk > 2, lk)
    t("... speech comes out", max(spk) > 500, max(spk))
    print("     off-air SNRs:", snrs[::50][:10], "call:", heard)
else: print("(no FDV_offair.wav: skipped)")
print(f"{ok} passed, {bad} failed")
