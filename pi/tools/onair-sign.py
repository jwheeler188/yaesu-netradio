#!/usr/bin/env python3
"""onair-sign: turns an "On Air" sign on when the radio transmits and off after a quiet spell.

It follows the bridge's own log (journalctl -u ft897-netbridge; the bridge runs with -v, so it logs every
"radio KEYED" and "radio un-keyed"), so it never asks the bridge anything and needs no bridge change.

  * Any transmit turns the sign on (it sends "on" again at most every 5 min while you keep transmitting,
    in case someone switched the sign off by hand).
  * After IDLE seconds (default 30 min) with no transmit it turns the sign off, but only if this program
    turned it on: a sign you switch on yourself is left alone.
  * A failed command is retried every 30 s until it works or is no longer needed.
  * The timer survives a restart (state file).
  * The bridge's Settings page can switch it off ("On Air sign" card, setting "onair" in the bridge's settings.json):
    while off it sends no commands at all and the sign stays as it is.

Settings: a JSON file (default ~/.config/onair-sign.json):
  {"on": ["ssh", "user@host", "some-cmd on"], "off": ["ssh", "user@host", "some-cmd off"], "idle": 1800}
Commands are argument lists, run without a shell, each with a 20 s time limit.
"""
import argparse, json, os, select, subprocess, sys, time

RESEND = 300; RETRY = 30; CMD_TIMEOUT = 20


def log(msg): print(time.strftime("%Y-%m-%d %H:%M:%S ") + msg, flush=True)


class Sign:
    def __init__(self, on, off, idle, state_file, clock=time.time, settings=None):
        self.on_cmd, self.off_cmd, self.idle, self.state_file, self.now = on, off, idle, state_file, clock
        self.settings = settings; self.enabled = True; self.checked = 0.0
        self.keyed = False; self.last_tx = 0.0; self.ours = False; self.sent_on = 0.0; self.want = None; self.fail_at = 0.0
        try:
            s = json.load(open(state_file))
            self.last_tx, self.ours = float(s.get("last_tx", 0)), bool(s.get("ours"))
        except (OSError, ValueError): pass
        if self.ours: log(f"carrying on: sign on since a transmit {(self.now() - self.last_tx) / 60:.0f} min ago")

    def save(self):
        tmp = self.state_file + ".tmp"
        try:
            with open(tmp, "w") as f: json.dump({"last_tx": self.last_tx, "ours": self.ours}, f)
            os.replace(tmp, self.state_file)
        except OSError as e: log(f"can't save {self.state_file}: {e}")

    def line(self, text):
        """One line of the bridge log."""
        if " radio KEYED" in text: self.keyed = True
        elif " radio un-keyed" in text: self.keyed = False
        else: return
        self.last_tx = self.now()
        if self.want == "off": self.want = None
        if not self.ours or self.now() - self.sent_on > RESEND: self.want = "on"
        self.save()

    def allowed(self):
        """The Settings page's "Switch the sign" box (read every 3 s; a missing or unreadable file = allowed)."""
        if self.settings and time.time() - self.checked >= 3:
            self.checked = time.time()
            try:
                with open(self.settings) as f: v = json.load(f).get("onair", True)
            except (OSError, ValueError, AttributeError): v = True
            v = v is not False
            if v != self.enabled: log("sign commands " + ("on again (Settings page)" if v else "off (Settings page): the sign is left as it is"))
            if not v and self.ours: self.ours = False; self.save()      # it's yours now: switching back on never turns it off
            self.enabled = v
        return self.enabled

    def tick(self):
        now = self.now()
        if not self.allowed():
            self.want = None; self.fail_at = 0.0
            if self.keyed: self.last_tx = now
            return
        if self.keyed: self.last_tx = now
        elif self.ours and self.want != "on" and now - self.last_tx >= self.idle:
            self.want = "off"
        if self.want and now - self.fail_at >= RETRY: self.run(self.want)

    def run(self, what):
        cmd = self.on_cmd if what == "on" else self.off_cmd
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=CMD_TIMEOUT, stdin=subprocess.DEVNULL)
            ok, out = r.returncode == 0, (r.stdout + r.stderr).strip().replace("\n", " | ")[-200:]
        except (OSError, subprocess.TimeoutExpired) as e: ok, out = False, str(e)
        if not ok:
            self.fail_at = self.now(); log(f"sign {what} FAILED (retrying in {RETRY} s): {out}"); return
        self.fail_at = 0.0; self.want = None
        if what == "on":
            if not self.ours: log(f"sign on (transmitting): {out}")
            self.ours = True; self.sent_on = self.now()
        else:
            self.ours = False; log(f"sign off ({self.idle / 60:g} min without transmitting): {out}")
        self.save()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", default=os.path.expanduser("~/.config/onair-sign.json"))
    ap.add_argument("--state", default=os.path.expanduser("~/.config/onair-sign.state"))
    ap.add_argument("--follow", default="journalctl -u ft897-netbridge -f -n 0 -o cat",
                    help="command whose output is the bridge log (tests use tail -F)")
    ap.add_argument("--idle", type=float, help="seconds without transmitting before the sign goes off")
    ap.add_argument("--settings", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "settings.json"),
                    help="the bridge's settings.json, for its On Air switch")
    a = ap.parse_args()
    cfg = json.load(open(a.config))
    sign = Sign(cfg["on"], cfg["off"], a.idle or float(cfg.get("idle", 1800)), a.state, settings=a.settings)
    log(f"watching the bridge log; sign off after {sign.idle / 60:g} min without transmitting")
    while True:
        p = subprocess.Popen(a.follow.split(), stdout=subprocess.PIPE, stdin=subprocess.DEVNULL); buf = b""
        try:
            while p.poll() is None:
                if select.select([p.stdout], [], [], 1.0)[0]:
                    d = os.read(p.stdout.fileno(), 65536)
                    if not d: break
                    *lines, buf = (buf + d).split(b"\n")
                    for l in lines: sign.line(l.decode("utf-8", "replace"))
                sign.tick()
        except Exception as e: log(f"error: {e!r}")
        finally:
            try: p.kill()
            except OSError: pass
        log("the log reader stopped; starting it again in 5 s")
        for _ in range(5): time.sleep(1); sign.tick()


if __name__ == "__main__":
    try: main()
    except KeyboardInterrupt: sys.exit(0)
