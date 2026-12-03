"""W5PL FT-897D network radio - fldigi as a headless modem engine (mode "DFL" to the panel).

fldigi (Ubuntu's package) runs under Xvfb with a config folder and HOME of its own, so nothing of a desktop fldigi is touched:
  - its ALSA "default" device (in that HOME's .asoundrc) is the loopback card, the same audio link as Winlink's modems: the
    bridge's receive audio in, its transmit audio out (the bridge passes that on only while the radio is keyed);
  - it keys the radio through the bridge's CAT port (Hamlib "NET rigctl"), so every transmit lock of the bridge applies;
  - the bridge drives it over XML-RPC on 127.0.0.1: mode, audio frequency, text to send, text received.
"""
import html, re, xmlrpc.client

# (fldigi's name, the panel's label, about how wide on the air in Hz)
MODES = [
    ("OLIVIA-8/250", "Olivia 8/250", 250), ("OLIVIA-8/500", "Olivia 8/500", 500), ("OLIVIA-16/500", "Olivia 16/500", 500),
    ("OLIVIA-32/1K", "Olivia 32/1000", 1000), ("CONTESTIA", "Contestia", 500),
    ("Cont-4/250", "Contestia 4/250", 250),                     # (fldigi's own name for this one is mixed case)
    ("MFSK16", "MFSK16", 316), ("MFSK32", "MFSK32", 630),
    ("THOR16", "Thor 16", 355), ("THOR22", "Thor 22", 524),
    ("MT63-500L", "MT63 500", 500), ("MT63-1KL", "MT63 1000", 1000), ("MT63-2KL", "MT63 2000", 2000),
    ("FELDHELL", "Feld Hell", 245), ("BPSK63", "PSK63", 63),
]
NAMES = {m[0] for m in MODES}
WIDTH = {m[0]: m[2] for m in MODES}


def asoundrc(capture, playback):
    """fldigi's own ALSA config: "default" captures from / plays to the loopback card (PortAudio lists only a fixed set of
    device names, "default" among them, so a name of our own would not be offered to fldigi)."""
    return (f'pcm.!default {{\n type asym\n capture.pcm {{ type plug\n  slave.pcm "{capture}" }}\n'
            f' playback.pcm {{ type plug\n  slave.pcm "{playback}" }}\n}}\n')


def def_xml(cat_port, call="", rsid=False):
    """fldigi_def.xml: PortAudio "default" at 48 kHz, PTT through Hamlib NET rigctl on the bridge's CAT port (plain PTT, which
    the bridge turns into "T 1"), no TXID, RxID as the panel says (searching the whole passband, switching to what it finds,
    staying on), no spotting to PSK Reporter, never asks anything on exit."""
    k = {"AUDIOIO": 1, "PORTINDEVICE": "default", "PORTININDEX": -1, "PORTOUTDEVICE": "default", "PORTOUTINDEX": -1,
         "SAMPLERATE": 48000, "INSAMPLERATE": 48000, "OUTSAMPLERATE": 48000,
         "CHKUSEHAMLIBIS": 1, "HAMRIGMODEL": 2, "HAMRIGDEVICE": f"127.0.0.1:{cat_port}", "HAMLIBCMDPTT": 1, "HAMLIBPTTONDATA": 0,
         "HAMRIGPOLLRATE": 2000, "CHKUSERIGCATIS": 0, "CHKUSEXMLRPCIS": 0, "RTSPTT": 0, "DTRPTT": 0, "TTYPTT": 0,
         "TRANSMITRSID": 0, "RECEIVERSID": int(bool(rsid)), "RSIDWIDESEARCH": 1, "RSIDNOTIFYONLY": 0, "RSIDAUTODISABLE": 0, "RSIDMARK": 1, "PSKREPAUTO": 0, "PSKREP_AUTOSTART": 0, "CONFIRMEXIT": 0, "SAVECONFIG": 0,
         "TXATTEN": 0, "TXLEVEL_BY_MODE": 0, "PTTOFFDELAY": 250, "MYCALL": call}
    return "<?xml version=\"1.0\"?>\n<FLDIGI_DEFS>\n" + "".join(f"<{n}>{html.escape(str(v))}</{n}>\n" for n, v in k.items()) + "</FLDIGI_DEFS>\n"


def prefs(mode, carrier, afc, sql):
    """fldigi.prefs: the mode and audio frequency it starts in (set again over XML-RPC once it answers)."""
    return (f"version:4.2.03\nmode_name:{mode}\nsquelch_enabled:{int(bool(sql))}\nafc_enabled:{int(bool(afc))}\n"
            f"wf_carrier:{int(carrier)}\nreverse:0\nlog_enabled:0\n")


def clean_text(t, n=1000):
    """Text to send: printable ASCII and new lines only. "^" is dropped: in fldigi's transmit text "^r", "^t" etc. are
    commands (back to receive, tune), which only the bridge may add."""
    if not isinstance(t, str): return ""
    t = t.replace("\r\n", "\n").replace("\r", "\n").replace("^", "")
    return "".join(c for c in t if c == "\n" or " " <= c <= "~")[:n]


def text_of(v):
    """text.get_rx answers with base64 (xmlrpc Binary) or a string."""
    if isinstance(v, xmlrpc.client.Binary): v = v.data
    if isinstance(v, bytes): v = v.decode("utf-8", "replace")
    return re.sub(r"[^\n\t -~]", "", v if isinstance(v, str) else "")


class _Transport(xmlrpc.client.Transport):
    def __init__(self, timeout):
        super().__init__(); self.timeout = timeout

    def make_connection(self, host):
        c = super().make_connection(host); c.timeout = self.timeout; return c


def proxy(port, timeout=2.0):
    return xmlrpc.client.ServerProxy(f"http://127.0.0.1:{port}", transport=_Transport(timeout), allow_none=True)
