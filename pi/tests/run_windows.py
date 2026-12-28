#!/usr/bin/env python3
"""The feature tests that make sense on Windows, against the bridge in --dummy mode (as run_all.sh does on Linux).
  python -X utf8 run_windows.py hamlib/bin/rigctld.exe [test ...]       in a scratch copy, see test_windows.py"""
import glob, json, os, shutil, socket, subprocess, sys, time
D = os.getcwd(); ham = os.path.abspath(sys.argv[1]); shutil.copy("ft897-netbridge.py", "nb.py"); shutil.copy("test_access.py", "acctest.py")
ALL = "test_stuck_tx test_lsb test_dead_radio test_repeater_state test_access test_cw test_kb test_sstv test_wfid test_rx test_bcast test_sched test_varac test_maps".split()
E = dict(os.environ, FT897_FAKE_METERS=D + "/meters.json", FT897_TX_RAW=D + "/tx.raw", FT897_RX_FILE=D + "/rx.raw", FT897_TILE_URL="http://127.0.0.1:18099/t/{z}/{y}/{x}",
         FT897_BC_BASE="http://127.0.0.1:18097", FT897_REPORTER_URL="http://127.0.0.1:18096", PYTHONUTF8="1")
bad = []
for t in sys.argv[2:] or ALL:
    for f in glob.glob("*.json") + ["tx.raw", "rx.raw", "fax-log.jsonl"]:
        if f not in ("simf.json",) and os.path.exists(f): os.remove(f)
    for d in ("maps", "sstv", "sstv-cards", "wefax", "wspr-run", "xara-state"): shutil.rmtree(d, ignore_errors=True)
    json.dump({"swr": 0}, open("meters.json", "w"))
    with open(f"log_{t}.txt", "w") as lf:
        b = subprocess.Popen([sys.executable, "-X", "utf8", "-u", "nb.py", "--dummy", "-v", "--cat-port", "14633", "--audio-port", "14634", "--web-port", "18080", "--tls-port", "18443",
                              "--rigctld-port", "14635", "--rigctld", ham], stdout=lf, stderr=lf, stdin=subprocess.DEVNULL, env=E, creationflags=0x08000000 if os.name == "nt" else 0)
        for _ in range(60):
            try: socket.create_connection(("127.0.0.1", 18080), 1).close(); break
            except OSError: time.sleep(0.5)
        time.sleep(2)
        try: r = subprocess.run([sys.executable, "-X", "utf8", t + ".py"], capture_output=True, text=True, timeout=600, env=E); o = r.stdout + r.stderr[-1500:]
        except subprocess.TimeoutExpired as e: o = "TIMEOUT " + str((e.stdout or b"")[-800:])
        b.kill(); b.wait(); time.sleep(2)
    print("==", t); print("\n".join(x for x in o.splitlines() if not x.startswith("pass")), flush=True)
    n = open(f"log_{t}.txt").read().count("Traceback")
    if n: print(f"   bridge log: {n} errors")
    if " 0 failed" not in o or n: bad.append(t)
print("FAILED: " + " ".join(bad) if bad else "ALL PASSED"); sys.exit(bool(bad))
