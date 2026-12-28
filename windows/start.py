"""Starts the bridge with the settings in settings.txt, opens the panel, and starts it again if it stops by itself."""
import os, subprocess, sys, threading, time, urllib.request, webbrowser
here = os.path.dirname(os.path.abspath(__file__)); top = os.path.dirname(here); args = []
try:
    with open(os.path.join(top, "settings.txt"), encoding="utf-8-sig") as f:
        for n, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"): continue
            k, eq, v = (x.strip() for x in line.partition("="))
            if k not in ("serial", "ptt", "baud", "card", "bind", "radio") or not v: sys.exit(f"settings.txt, line {n}: {line!r} is not known")
            args += [f"--{k}", v.upper() if k == "ptt" else v]
except FileNotFoundError: pass
url = "http://127.0.0.1:8080/"
def up():
    try: return urllib.request.urlopen(url, timeout=1).status == 200
    except OSError: return False
if up(): print("Net Radio is already running."); webbrowser.open(url); time.sleep(3); sys.exit(0)
def show():
    for _ in range(60):
        time.sleep(0.5)
        if up(): webbrowser.open(url); return
if not os.environ.get("NETRADIO_NO_BROWSER"): threading.Thread(target=show, daemon=True).start()
print("Net Radio. Closing this window stops it.\n", flush=True)
while True:
    try: rc = subprocess.call([sys.executable, "-X", "utf8", "-u", os.path.join(top, "pi", "ft897-netbridge.py"), "-v", *args])
    except KeyboardInterrupt: break
    if rc in (0, 2): sys.exit(rc)              # stopped on purpose, or a wrong setting
    print(f"The bridge stopped (code {rc}): starting it again in 3 s", flush=True); time.sleep(3)
