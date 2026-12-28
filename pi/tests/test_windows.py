#!/usr/bin/env python3
"""The bridge on Windows, without a radio: un-keying when it is killed, freezes or is closed; sound through a virtual audio cable.
  python -X utf8 test_windows.py FOLDER-WITH-hamlib [CABLE NAME]      in a scratch copy: pi/*.py, *.html, tests/sim_ft897.py next to this file"""
import array, ctypes, json, math, os, signal, socket, subprocess, sys, time, urllib.request
import ft897_win as win
HAM = os.path.join(sys.argv[1], "bin", "rigctld.exe"); CABLE = sys.argv[2] if len(sys.argv) > 2 else ""
good = bad = 0
def t(name, ok, more=""):
    global good, bad
    good += bool(ok); bad += not ok; print(("pass" if ok else "FAIL"), name, more if not ok or more else "", flush=True)
def call(path, j=None):
    r = urllib.request.Request("http://127.0.0.1:18080" + path, data=None if j is None else json.dumps(j).encode(), headers={"X-Panel": "1", "Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=8) as f: return json.load(f)
def cat(line):
    s = socket.create_connection(("127.0.0.1", 14633), timeout=5); s.sendall(line.encode() + b"\n"); return s, s.recv(200)
def sim(): 
    try: return open("simlog.txt").read()
    except OSError: return ""
def alive(name):
    return subprocess.run(["tasklist", "/fi", f"imagename eq {name}", "/nh"], capture_output=True, text=True).stdout.lower().count(name)
procs = []
def bridge(*extra, ptt="CAT"):
    f = open("bridge-out.txt", "a")
    b = subprocess.Popen([sys.executable, "-X", "utf8", "-u", "ft897-netbridge.py", "--serial", "127.0.0.1:14700", "--ptt", ptt, "--rigctld", HAM, "-v", "--no-audio-check",
                          "--cat-port", "14633", "--audio-port", "14634", "--web-port", "18080", "--rigctld-port", "14635", *extra], stdout=f, stderr=f, creationflags=0x200 | 0x08000000)
    procs.append(b)
    for _ in range(80):
        time.sleep(0.25)
        try:
            if call("/api/state")["rig"].get("freq"): return b
        except (OSError, KeyError, ValueError): pass
    print(open("bridge-out.txt").read()[-3000:]); raise SystemExit("the bridge did not start")
def wait(fn, s):
    e = time.time() + s
    while time.time() < e:
        if fn(): return round(time.time() - e + s, 1) or 0.1
        time.sleep(0.1)
def txs(): return [x.split()[1] for x in sim().splitlines() if x.startswith("TX")]
for f in ("simlog.txt", "bridge-out.txt"):
    if os.path.exists(f): os.remove(f)
open("simf.json", "w").write("{}")
S = subprocess.Popen([sys.executable, "sim_ft897.py", "tcp:14700", "simlog.txt", "simf.json"]); procs.append(S)
base = alive("rigctld.exe")
try:
    b = bridge("--card", "null"); f = call("/api/state")["rig"]["freq"]
    t("the panel shows the radio's frequency", f == 7102750, f)
    s, r = cat("F 14074000"); t("tuning through CAT", b"RPRT 0" in r and wait(lambda: "FREQ A 14074000" in sim(), 3), r); s.close()
    for p in ("/", "/admin", "/aprs", "/vara"):
        try: n = len(urllib.request.urlopen("http://127.0.0.1:18080" + p, timeout=8).read())
        except OSError as e: n = 0
        t("page " + p, n > 1000, n)
    try: q = socket.create_server(("127.0.0.1", 18080)); q.close(); t("a second bridge can't take the port", False)
    except OSError: t("a second bridge can't take the port", True)
    s, r = cat("T 1"); t("keyed", wait(lambda: txs()[-1:] == ["1"], 3), r)
    s.close(); w = wait(lambda: txs()[-1:] == ["0"], 3); t("the app disconnects: un-keyed", w, f"after {w} s")
    s, r = cat("T 1"); wait(lambda: txs()[-1:] == ["1"], 3); b.kill()
    w = wait(lambda: txs()[-1:] == ["0"], 8); t("the bridge is killed while transmitting: un-keyed", w, f"after {w} s")
    t("rigctld ended with it", wait(lambda: alive("rigctld.exe") == base, 5)); s.close()
    b = bridge("--card", "null"); s, r = cat("T 1"); wait(lambda: txs()[-1:] == ["1"], 3)
    h = ctypes.windll.kernel32.OpenProcess(0x0800, False, b.pid); ctypes.windll.ntdll.NtSuspendProcess.argtypes = [ctypes.c_void_p]; ctypes.windll.ntdll.NtSuspendProcess(h)
    w = wait(lambda: txs()[-1:] == ["0"], 20); t("the bridge freezes while transmitting: un-keyed", w and w < 14, f"after {w} s")
    t("the frozen bridge is ended, to be started again", wait(lambda: b.poll() is not None, 5)); s.close()
    b = bridge("--card", "null"); s, r = cat("T 1"); wait(lambda: txs()[-1:] == ["1"], 3)
    subprocess.run(["taskkill", "/f", "/im", "rigctld.exe"], capture_output=True) if not base else None
    w = wait(lambda: txs()[-1:] == ["0"], 8); t("rigctld dies while transmitting: un-keyed", w, f"after {w} s"); s.close()
    b.kill(); b.wait(); time.sleep(1)
    if CABLE:
        rate, n = 48000, 1920
        out, rec = win.Wave(CABLE, False, rate, n, 6), win.Wave(CABLE, True, rate, n, 10)
        t("sound card opens both ways", out.poll() is None and rec.poll() is None, out.err + rec.err)
        import threading
        got = []; stop = [0]
        def hear():
            while not stop[0] and rec.poll() is None: got.append((time.perf_counter(), rec.read(n)))
        threading.Thread(target=hear, daemon=True).start()
        tone = [array.array("h", [int(8000 * math.sin(2 * math.pi * 1000 * (i + k * 960) / rate)) for i in range(960)]).tobytes() for k in range(1)]
        for _ in range(100): out.write(bytes(n))                 # (the virtual cable first gives back what the last program left in it)
        t0 = time.perf_counter()
        for _ in range(250): out.write(tone[0])
        t1 = time.perf_counter()
        for _ in range(50): out.write(bytes(n))
        stop[0] = 1; time.sleep(0.2)
        t("playing keeps the card's pace", 4.7 < t1 - t0 < 5.3, f"5 s of sound took {t1 - t0:.2f} s")
        lv = [(x, max(array.array("h", d), default=0)) for x, d in got]; on = [x for x, v in lv if v > 1000 and x > t0]; old = sum(v > 1000 for x, v in lv if x <= t0)
        t("the tone arrives", len(on) > 200, f"{len(on)} blocks of 250, peak {max(v for _, v in lv)}, delay {(on[0] - t0) * 1000 if on else -1:.0f} ms; {old} old blocks before it")
        mid = [v for x, v in lv if on and on[0] + 0.1 < x < on[-1] - 0.1]; t("without gaps", mid and min(mid) > 1000, f"{sum(v <= 1000 for v in mid)} silent blocks")
        out._fail("end"); rec._fail("end")
        t("a wrong name says which cards there are", "there are:" in win.Wave("no such card", False, rate, n, 6).err)
        b = bridge("--card", CABLE); s, r = cat("T 1"); time.sleep(3); o = open("bridge-out.txt").read(); st = call("/api/state")
        t("the bridge runs with the card", "TX audio to " + CABLE in o and "audio stopped" not in o, o[-600:] if "audio stopped" in o else ""); s.sendall(b"T 0\n"); s.recv(99); s.close()
        b.kill(); b.wait()
finally:
    for x in procs:
        if x.poll() is None: x.kill()
print(f"{good} passed, {bad} failed")
sys.exit(bool(bad))
