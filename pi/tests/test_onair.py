#!/usr/bin/env python3
"""Tests pi/tools/onair-sign.py with a fake bridge log (tail -F) and fake sign commands that write to a file.
No bridge, no radio, no sign.   python3 pi/tests/test_onair.py"""
import json, os, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__)); TOOL = os.path.join(HERE, "..", "tools", "onair-sign.py")
D = tempfile.mkdtemp(prefix="onair-"); LOG = f"{D}/bridge.log"; OUT = f"{D}/sign.txt"; FAIL = f"{D}/fail"
open(LOG, "w").close()
sh = lambda w: ["sh", "-c", f'[ -e {FAIL} ] && {{ echo down >&2; exit 1; }}; echo {w} >> {OUT}; echo "{w} sent"']
json.dump({"on": sh("on"), "off": sh("off"), "idle": 1800}, open(f"{D}/cfg.json", "w"))
ok = bad = 0
def t(name, cond, extra=""):
    global ok, bad
    if cond: ok += 1; print("pass", name)
    else: bad += 1; print("FAIL", name, extra)
def sign(): return open(OUT).read().split() if os.path.exists(OUT) else []
def emit(s):
    with open(LOG, "a") as f: f.write(f"2026-12-08 01:00:00 {s}\n")
def wait(cond, secs):
    end = time.time() + secs
    while time.time() < end:
        if cond(): return True
        time.sleep(0.2)
    return cond()
def start(idle=4):
    return subprocess.Popen([sys.executable, "-u", TOOL, "--config", f"{D}/cfg.json", "--state", f"{D}/state.json",
                             "--follow", f"tail -n 0 -F {LOG}", "--idle", str(idle), "--settings", f"{D}/settings.json"],
                            stdout=open(f"{D}/out.txt", "a"), stderr=subprocess.STDOUT)

p = start(); time.sleep(1.5)
emit("schedule: something else"); time.sleep(1.5)
t("other log lines do nothing", sign() == [])
emit("radio KEYED")
t("a transmit turns the sign on", wait(lambda: sign() == ["on"], 3), sign())
time.sleep(5)
t("it stays on while still keyed (longer than idle)", sign() == ["on"], sign())
emit("radio un-keyed: 13.7 s keyed")
time.sleep(2.5); emit("radio KEYED"); time.sleep(0.5); emit("radio un-keyed: 13.7 s keyed")
time.sleep(2.5)
t("another transmit within idle restarts the timer and doesn't resend on", sign() == ["on"], sign())
t("then off after idle without transmitting", wait(lambda: sign() == ["on", "off"], 4), sign())
time.sleep(5)
t("off only once", sign() == ["on", "off"], sign())

# a sign command that fails is retried (retry is 30 s, so check the first attempt fails and nothing is recorded)
open(FAIL, "w").close(); emit("radio KEYED"); time.sleep(2)
t("a failed command is logged", "sign on FAILED" in open(f"{D}/out.txt").read())
os.remove(FAIL)
t("and retried within 30 s", wait(lambda: sign() == ["on", "off", "on"], 32), sign())

# restart while on: the state file keeps the timer
emit("radio un-keyed: 1 s keyed"); time.sleep(1.5); p.terminate(); p.wait()
s = json.load(open(f"{D}/state.json")); t("state saved", s.get("ours") is True and s.get("last_tx", 0) > 0, s)
p = start()
t("after a restart it still turns the sign off on time", wait(lambda: sign() == ["on", "off", "on", "off"], 8), sign())

# a sign switched on by hand (not by us) is never switched off
p.terminate(); p.wait(); json.dump({"last_tx": 0, "ours": False}, open(f"{D}/state.json", "w"))
p = start(); time.sleep(7)
t("a sign it didn't turn on is left alone", sign() == ["on", "off", "on", "off"], sign())
p.terminate(); p.wait()

# the Settings page's switch (the bridge's settings.json "onair")
def onair(v): json.dump({"tx": True, "onair": v}, open(f"{D}/settings.json", "w"))
json.dump({"last_tx": 0, "ours": False}, open(f"{D}/state.json", "w")); open(OUT, "w").close()
onair(True); p = start(); time.sleep(1.5)
emit("radio KEYED"); t("switch on: a transmit turns the sign on", wait(lambda: sign() == ["on"], 4), sign())
onair(False); time.sleep(4)
t("switch off: logged", "sign commands off" in open(f"{D}/out.txt").read())
t("switch off: forgets it lit the sign", json.load(open(f"{D}/state.json"))["ours"] is False)
emit("radio un-keyed: 1 s keyed"); time.sleep(6); emit("radio KEYED"); time.sleep(2); emit("radio un-keyed: 1 s keyed"); time.sleep(6)
t("switch off: no commands at all, not even off after the idle time", sign() == ["on"], sign())
onair(True); time.sleep(6)
t("switch on again: a sign it no longer owns is left alone", sign() == ["on"], sign())
emit("radio KEYED"); t("... until the next transmit", wait(lambda: sign() == ["on", "on"], 6), sign())
emit("radio un-keyed: 1 s keyed"); t("... then off after the idle time again", wait(lambda: sign() == ["on", "on", "off"], 8), sign())
p.terminate(); p.wait()
t("no tracebacks", "Traceback" not in open(f"{D}/out.txt").read(), open(f"{D}/out.txt").read()[-500:])
print(f"{ok} passed, {bad} failed")
