"""W5PL FT-897D network radio - HF propagation predictions for the weather fax stations, from VOACAP (voacapl).

voacapl is optional (pi/winlink-install.sh offers it; Pat uses it too). For each station one run gives the circuit reliability
(REL: the chance the signal is readable) and SNR for every one of its frequencies, for each hour of the day, this month, at
the predicted smoothed sunspot number (Pat keeps SIDC's prediction in ~/.local/share/pat). Runs in a folder of its own, so
it never meets Pat's runs.
"""
import datetime, json, os, re, shutil, subprocess

# transmitter sites (approximate) of the NOAA / US Coast Guard radiofax stations
FAX_SITES = {"Boston NMF": (42.08, -70.71), "New Orleans NMG": (29.88, -89.95), "Point Reyes NMC": (37.92, -122.73),
             "Kodiak NOJ": (57.78, -152.54), "Honolulu KVM70": (21.43, -158.15)}
FAX_SITES.update({                                   # the international stations (approximate)
    "Northwood GYA": (51.63, -0.42), "Hamburg DDK": (53.67, 9.80), "Tokyo JMH": (35.75, 139.50),
    "Valparaiso CBV": (-33.03, -71.64), "Punta Arenas CBM": (-53.16, -70.91), "Seoul HLL2": (37.45, 126.80),
    "Charleville VMC": (-26.33, 146.26), "Wiluna VMW": (-26.59, 120.23)})
FAX_KW = 4.0                 # the NOAA stations' listed power
FAX_POWER = {"Northwood GYA": 10.0, "Hamburg DDK": 10.0, "Tokyo JMH": 5.0, "Valparaiso CBV": 1.0,
             "Punta Arenas CBM": 1.0, "Seoul HLL2": 3.0, "Charleville VMC": 1.0, "Wiluna VMW": 1.0}
REQ_SNR = 50.0               # dB in 1 Hz: a fax chart is readable at roughly 15 dB in 3 kHz

def deck(tx, rx, year, month, ssn, mhz, label=("TX", "RX"), kw=FAX_KW):
    """The VOACAP input for one circuit, every hour (method 30), up to 11 frequencies in MHz."""
    f = list(mhz)[:11] + [0.0] * (11 - len(mhz[:11]))
    circ = "CIRCUIT   " + f"{abs(tx[0]):5.2f}{'N' if tx[0] >= 0 else 'S'}{abs(tx[1]):9.2f}{'E' if tx[1] >= 0 else 'W'}" \
           f"{abs(rx[0]):9.2f}{'N' if rx[0] >= 0 else 'S'}{abs(rx[1]):9.2f}{'E' if rx[1] >= 0 else 'W'}  S     0"
    return "\n".join([
        "LINEMAX      55       number of lines-per-page",
        "COEFFS    CCIR",
        "TIME          1   24    1    1",
        f"MONTH     {year:5d}{month:5.2f}",
        f"SUNSPOT   {ssn:5.2f}",
        f"LABEL     {label[0][:20]:<20}{label[1][:20]:<20}",
        circ,
        f"SYSTEM       1. 145. 3.00  90. {REQ_SNR:4.1f} 3.00 0.10",
        "FPROB      1.00 1.00 1.00 0.00",
        f"ANTENNA       1    1    2   30     0.000[{'default/isotrope':<21}]  0.0{kw:10.4f}",
        f"ANTENNA       2    2    2   30     0.000[{'default/swwhip.voa':<21}]  0.0    0.0000",
        "FREQUENCY " + "".join(f"{x:5.2f}" for x in f),
        "METHOD       30    0", "EXECUTE", "QUIT", ""])

def parse(text, n):
    """voacapl's output -> {hour UTC: {"rel": [n values 0..1], "snr": [n values dB]}}."""
    out = {}; hour = None
    for line in text.splitlines():
        t = line.split()
        if not t: continue
        if t[-1] == "FREQ" and len(t) >= 3:
            try: hour = int(float(t[0])) % 24
            except ValueError: hour = None
            continue
        if hour is None: continue
        if t[-1] in ("REL", "SNR") and len(t) >= n + 2:
            try: v = [float(x) if x != "-" else 0.0 for x in t[1:1 + n]]
            except ValueError: continue
            out.setdefault(hour, {})["rel" if t[-1] == "REL" else "snr"] = v
    return out

def pat_ssn(now, path=os.path.expanduser("~/.local/share/pat/.predicted-ssn-silso.json")):
    """This month's predicted smoothed sunspot number from Pat's copy of SIDC's prediction, or None."""
    try:
        with open(path) as f: P = json.load(f).get("predictions") or []
    except (OSError, ValueError, AttributeError): return None
    tag = now.strftime("%Y-%m")
    v = next((p.get("PredictedSSN") for p in P if p.get("TimeTag") == tag), None)
    return float(v) if isinstance(v, (int, float)) else None

class Prop:
    def __init__(self, run_dir, itshfbc=os.path.expanduser("~/itshfbc"), exe=None):
        self.run_dir = run_dir; self.itshfbc = itshfbc; self.exe = exe; self.tab = {}; self.key = None; self.err = ""; self.ssn = None
    def voacapl(self): return self.exe or shutil.which("voacapl") or ("/usr/local/bin/voacapl" if os.path.exists("/usr/local/bin/voacapl") else None)
    def ready(self): return bool(self.voacapl()) and os.path.isdir(os.path.join(self.itshfbc, "coeffs"))
    def run(self, tx, rx, now, ssn, khz, label=("TX", "RX"), kw=FAX_KW):
        os.makedirs(self.run_dir, exist_ok=True)
        with open(os.path.join(self.run_dir, "in.dat"), "w") as f: f.write(deck(tx, rx, now.year, now.month, ssn, [k / 1000 for k in khz], label, kw))
        p = subprocess.run([self.voacapl(), "-s", f"--run-dir={self.run_dir}", self.itshfbc, "in.dat", "out.out"], cwd=self.run_dir,
                           capture_output=True, timeout=60)
        with open(os.path.join(self.run_dir, "out.out"), errors="replace") as f: return parse(f.read(), len(khz))
    def refresh(self, stations, rx, now, ssn):
        """stations: [(name, [kHz, ...])]. Recomputed when the month, sunspot number or place changes."""
        key = (now.year, now.month, ssn, round(rx[0], 2), round(rx[1], 2))
        if key == self.key and self.tab: return False
        tab = {}
        for name, khz in stations:
            if name in FAX_SITES: tab[name] = {"khz": list(khz), "h": self.run(FAX_SITES[name], rx, now, ssn, list(khz), (name, "here"), FAX_POWER.get(name, FAX_KW))}
        self.tab = tab; self.key = key; self.ssn = ssn; return True
    def at(self, name, hour):
        """{kHz: (rel 0..1, snr dB)} for a station at an hour UTC, or {}."""
        s = self.tab.get(name)
        if not s: return {}
        h = s["h"].get(hour % 24) or {}
        rel = h.get("rel") or []; snr = h.get("snr") or []
        return {k: (rel[i] if i < len(rel) else 0.0, snr[i] if i < len(snr) else 0.0) for i, k in enumerate(s["khz"])}
