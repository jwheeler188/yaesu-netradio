"""The VARA page's monitor comes back after a bridge restart, and stays off once it was stopped. Starts its own bridge (--dummy)
on its own ports, with a pretend xara-monitor. Run by run_all.sh in its scratch folder."""
import json, os, signal, stat, subprocess, sys, time, urllib.request
ok=bad=0
def t(n,c,x=""):
    global ok,bad
    if c: ok+=1; print("pass",n)
    else: bad+=1; print("FAIL",n,"  ",str(x)[:300])
D=os.path.abspath("vkeep"); os.makedirs(D,exist_ok=True); W="http://127.0.0.1:18083"
for f in os.listdir("."):
    if f.endswith((".py",".html")): open(os.path.join(D,f),"wb").write(open(f,"rb").read())
for f in ("vara.json","settings.json","passwords.json"):
    if os.path.exists(f"{D}/{f}"): os.remove(f"{D}/{f}")
exe=f"{D}/fakemon"
open(exe,"w").write("#!/usr/bin/env python3\nimport sys\nprint('{\"t\":\"start\"}',flush=True)\nwhile sys.stdin.buffer.read(320): pass\n"); os.chmod(exe,0o755)
def start():
    p=subprocess.Popen([sys.executable,"-u",f"{D}/nb.py","--dummy","-v","--cat-port","14653","--audio-port","14654","--web-port","18083","--tls-port","18453","--rigctld-port","14655","--xara-monitor",exe],
        cwd=D,stdout=open(f"{D}/log.txt","ab"),stderr=subprocess.STDOUT,start_new_session=True)
    for _ in range(80):
        try: V(); break
        except OSError: time.sleep(.5)
    return p
def stop(p):
    p.send_signal(signal.SIGTERM)
    try: p.wait(15)
    except subprocess.TimeoutExpired: p.kill(); p.wait()
    time.sleep(1)
def V(): return json.load(urllib.request.urlopen(W+"/api/vara",timeout=5))
def op(**j):
    r=urllib.request.Request(W+"/api/vara",json.dumps(j).encode(),{"Content-Type":"application/json","X-Panel":"1"})
    try: return urllib.request.urlopen(r,timeout=8).status
    except urllib.error.HTTPError as e: return e.code
def on(want,s=20):
    end=time.time()+s
    while time.time()<end:
        if V()["mon"]["on"]==want: return True
        time.sleep(.5)
    return V()["mon"]["on"]==want
b=start()
try:
    time.sleep(9); t("never started: off after a start",V()["mon"]["on"] is False)
    r=op(op="mon_start",bw=500,blind=False,calls=""); t("started on the page",r==200 and on(True,3),r)
    stop(b); b=start(); t("bridge restarted: the monitor is on again by itself",on(True),V()["mon"])
    m=V()["mon"]; t("... with the same settings",m["opts"]=={"bw":500,"blind":False},m)
    t("... and the log says why","it was on before the restart" in open(f"{D}/log.txt").read())
    t("stopped on the page",op(op="mon_stop")==200 and on(False,3))
    stop(b); b=start(); time.sleep(11); t("bridge restarted: it stays off",V()["mon"]["on"] is False)
    op(op="mon_start",bw=500,blind=False,calls=""); on(True,3); stop(b); os.remove(exe); b=start(); time.sleep(11)
    t("xara-monitor gone: the bridge runs, off, and the log says so",V()["mon"]["on"] is False and "not started again" in open(f"{D}/log.txt").read())
finally: stop(b)
t("no tracebacks",open(f"{D}/log.txt").read().count("Traceback")==0)
print(f"{ok} passed, {bad} failed")
