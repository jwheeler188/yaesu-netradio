src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# FreeDV through DIG (mode DDV). Run by run_all.sh with FT897_TX_RAW (what goes to the radio lands in tx.raw) and FT897_RX_FILE
# (what the "radio" hears: written here, played once each time it changes). Needs libcodec2 (the Pi has it).
import array, collections, math, urllib.parse, urllib.request
sys.path.insert(0, "."); import ft897_freedv as fdv
A="127.0.0.2"; B="127.0.0.3"; RAW=os.environ.get("FT897_TX_RAW","tx.raw"); RXF=os.environ.get("FT897_RX_FILE","rx.raw")
def raw(c):
    s=socket.create_connection(("127.0.0.1",14635),3); s.sendall(c.encode()+b"\n"); time.sleep(.15); r=s.recv(999).decode(); s.close(); return r.strip()
def cmd(**j): return req(A,"/api/cmd",j)
def dv(**j): return req(A,"/api/dv",j)
def D(): return st(A)["dv"]
def mark(): return os.path.getsize(RAW) if os.path.exists(RAW) else 0
def waitfor(fn, sec):
    t0=time.time()
    while time.time()-t0<sec:
        if fn(): return time.time()-t0
        time.sleep(.1)
    return None
def put(b): open(RXF+".tmp","wb").write(b); os.replace(RXF+".tmp",RXF)
def voice(k):
    """20 ms of a voice-like sound (a 140 Hz buzz with a moving formant, rising and falling), 48 kHz."""
    return array.array("h",[int(7000*(0.6+0.4*math.sin(2*math.pi*3*(k*960+i)/48000))*sum(math.sin(2*math.pi*140*h*(k*960+i)/48000)/h for h in (1,2,3,5))/2) for i in range(960)]).tobytes()
VOICE=[voice(k) for k in range(50)]

# a fake FreeDV Reporter (socket.io over HTTP polling, as qso.freedv.org): logins, what the bridge sends, stations to show
import http.server, uuid
FR={"logins":[],"ev":[],"q":{},"closed":0,"lock":threading.Lock()}
FR_ST=[["new_connection",{"sid":"s1","callsign":"K1ABC","grid_square":"FN42","version":"FreeDV 2.4.1","rx_only":False,"last_update":"2026-01-01T00:00:00+00:00"}],
       ["freq_change",{"sid":"s1","callsign":"K1ABC","grid_square":"FN42","freq":7177000}],
       ["tx_report",{"sid":"s1","callsign":"K1ABC","grid_square":"FN42","mode":"RADEV1","transmitting":True,"last_tx":"x"}],
       ["message_update",{"sid":"s1","message":"Bob <b>in</b> Boston"}],
       ["new_connection",{"sid":"s2","callsign":"G0XYZ","grid_square":"IO91","version":"FreeDV 3.0","rx_only":False}],
       ["freq_change",{"sid":"s2","callsign":"G0XYZ","grid_square":"IO91","freq":14236000}],
       ["rx_report",{"sid":"s2","callsign":"K1ABC","receiver_callsign":"G0XYZ","receiver_grid_square":"IO91","snr":7,"mode":"RADEV1"}],
       ["new_connection",{"sid":"s3","callsign":"JA1AAA","grid_square":"PM95","version":"x","rx_only":True}],
       ["remove_connection",{"sid":"s3","callsign":"JA1AAA"}]]
class FRH(http.server.BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def _ok(s,b):
        b=b.encode(); s.send_response(200); s.send_header("Content-Type","text/plain"); s.send_header("Content-Length",str(len(b))); s.end_headers(); s.wfile.write(b)
    def do_GET(s):
        q=urllib.parse.parse_qs(urllib.parse.urlparse(s.path).query); sid=(q.get("sid") or [""])[0]
        if not sid:
            sid=uuid.uuid4().hex[:8]
            with FR["lock"]: FR["q"][sid]=[]
            return s._ok("0"+json.dumps({"sid":sid,"upgrades":[],"pingInterval":1000,"pingTimeout":2000,"maxPayload":1000000}))
        t0=time.time()
        while time.time()-t0<1:
            with FR["lock"]: out=FR["q"].get(sid,[]); FR["q"][sid]=[]
            if out: return s._ok("\x1e".join(out))
            time.sleep(.05)
        s._ok("2")
    def do_POST(s):
        q=urllib.parse.parse_qs(urllib.parse.urlparse(s.path).query); sid=(q.get("sid") or [""])[0]
        b=s.rfile.read(int(s.headers.get("Content-Length",0))).decode()
        for p in b.split("\x1e"):
            with FR["lock"]:
                if p.startswith("40"):
                    a=json.loads(p[2:]); FR["logins"].append(a); FR["q"].setdefault(sid,[]).append('40{"sid":"me%s"}'%sid)
                    if a.get("role")=="report": FR["q"][sid].append('42["connection_successful",{}]')
                    FR["q"][sid].append("42"+json.dumps(["bulk_update",FR_ST]))
                elif p.startswith("42"): FR["ev"].append(json.loads(p[2:]))
                elif p=="1": FR["closed"]+=1
        s._ok("ok")
threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1",18096),FRH).serve_forever,daemon=True).start()
def fr_ev(name): 
    with FR["lock"]: return [e[1] if len(e)>1 else None for e in FR["ev"] if e[0]==name]
def stations(): return json.loads(urllib.request.urlopen("http://127.0.0.1:18080/api/freedv/stations",timeout=5).read())
def fdv_signal(mode, call, sec):
    """sec seconds of a FreeDV signal carrying VOICE and the call sign, 48 kHz, with half a second of silence each side."""
    tx=fdv.Tx(mode,call); out=bytearray(48000)
    for k in range(int(sec*50)): out+=tx.process(VOICE[k%50],0.3)
    tx.close(); return bytes(out)+bytes(48000)
def rms(b):
    s=array.array("h",b[:len(b)//2*2]); return math.sqrt(sum(v*v for v in s)/len(s)) if s else 0
class V(Audio):
    """A voice client: sends VOICE, keeps the last 2 s of what it hears."""
    mode=True
    def __init__(s,ip): s.heard=collections.deque(maxlen=100); super().__init__(ip)
    def rx(s):
        b=b""
        try:
            while s.run:
                d=s.s.recv(65536)
                if not d: break
                b+=d
                while len(b)>=3:
                    n=struct.unpack(">H",b[1:3])[0]
                    if len(b)<3+n: break
                    if b[:1]==b"A": s.heard.append(b[3:3+n])
                    b=b[3+n:]
        except OSError: pass
        s.run=False
    def tx(s):
        n=0
        while s.run:
            try:
                s.f(b"A",VOICE[n%50]); n+=1
                if n%10==0: s.f(b"P"); s.f(b"S",json.dumps({"voice":s.mode,"client":"t","set":{"drive":-5}}).encode())
            except OSError: s.run=False
            time.sleep(.02)
    def level(s,sec=.6):
        s.heard.clear(); time.sleep(sec); return rms(b"".join(s.heard))

t("codec2 found",fdv.why()=="",fdv.why()); t("RADE built",fdv.why("RADEV1")=="",fdv.why("RADEV1"))
keep([A]); v=V(A); time.sleep(1.5)
req(A,"/api/packet",{"op":"set","call":"n0call"})
cmd(a="freq",hz=14236000); cmd(a="mode",mode="USB"); time.sleep(.6)
t("off at first",D()["on"] is False)
r=cmd(a="mode",mode="DDV"); time.sleep(.8); x=st(A)
t("FreeDV on: the radio in DIG on the same dial",r[0]==200 and x["rig"]["mode"]=="DDV" and x["rig"]["freq"]==14236000 and x["dv"]["on"],(r,x["rig"]))
t("... the radio itself in DIG",raw("m").startswith("PKTUSB") and raw("f")=="14236000",(raw("m"),raw("f")))
t("... in the mode list",("DDV" in x["modes"]))
t("... RADE V1 by default, our call sign to send",x["dv"]["mode"]=="RADEV1" and x["dv"]["call"]=="N0CALL" and x["dv"]["rade"]=="",x["dv"])
dv(op="set",mode="700E"); time.sleep(.3)
t("no signal: not in sync, the client hears silence",not D()["sync"] and v.level()==0)

# receive: a 700E signal carrying a call sign
put(fdv_signal("700E","W1AW",16))
w=waitfor(lambda: D()["sync"],8); t("700E signal: in sync",w is not None,D())
time.sleep(1); lv=v.level(); t("... the client hears the decoded voice",lv>300,lv)
t("... SNR shown",(D()["snr"] or 0)>5,D()["snr"])
w=waitfor(lambda: any(h["call"]=="W1AW" for h in D()["heard"]),25); t("... its call sign comes in",w is not None,D()["heard"])
waitfor(lambda: not D()["sync"],10); time.sleep(.5)
t("signal gone: out of sync, silence again",not D()["sync"] and v.level()==0)
t("... the call sign stays in the list",D()["heard"] and D()["heard"][0]["call"]=="W1AW")
dv(op="clear"); t("clear empties the list",D()["heard"]==[])

# "hear the radio when not in sync"
tone=b"".join(struct.pack("<h",int(6000*math.sin(2*math.pi*1000*i/48000))) for i in range(48000*4))
r=dv(op="set",analog=True); t("analog on",r[0]==200 and D()["analog"] is True,r)
put(tone); time.sleep(1); lv=v.level(.5); t("... no FreeDV signal: the radio is heard",lv>1000,lv)
dv(op="set",analog=False); time.sleep(.3); put(tone); time.sleep(1); lv=v.level(.5); t("analog off: silence",lv==0,lv)
time.sleep(3)

# the other modes
for m in ("700D","1600"):
    r=dv(op="set",mode=m); t(f"{m} chosen",r[0]==200 and D()["mode"]==m,r)
    put(fdv_signal(m,"K1ABC",14)); w=waitfor(lambda: D()["sync"],10); time.sleep(1.5); lv=v.level()
    t(f"... {m} received and decoded",w is not None and lv>300,(D(),lv))
    w=waitfor(lambda: any(h["call"]=="K1ABC" for h in D()["heard"]),25); t(f"... {m} call sign",w is not None,D()["heard"])
    waitfor(lambda: not D()["sync"],10); dv(op="clear")
t("a mode that doesn't exist is ignored",dv(op="set",mode="2020")[0]==200 and D()["mode"]=="1600")

# transmit: the voice client's voice goes out as FreeDV
dv(op="set",mode="700E",level=-6)
p0=mark(); h=Hold(A); time.sleep(18); k=st(A); h.up(); time.sleep(.8)
t("keyed with PTT as usual",k["keyed"],h.last)
d=open(RAW,"rb").read()[p0:]; s=array.array("h",d[:len(d)//2*2]); pk=max(map(abs,s)) if s else 0
t("... the level set (-6 dBFS)",14000<pk<18500,pk)
rx=fdv.Rx("700E"); synced=0; spk=0
for i in range(0,len(d)-1919,1920):
    o=rx.process(d[i:i+1920]); synced+=rx.sync; spk=max(spk,rms(o))
t("what went to the radio is FreeDV 700E: it locks",synced>300,synced)
t("... it carries the voice",spk>300,spk)
t("... and our call sign",rx.heard and rx.heard[0]=="N0CALL",rx.heard)
rx.close()
o=[rms(d[i:i+960]) for i in range(0,min(len(d),48000*2*12),960)]
first=next((i for i,x in enumerate(o) if x>500),None)
t("... the signal starts within 0.4 s of the key",first is not None and first*0.01<0.4+0.2,first)        # (+0.2: the TX buffer)
h=Hold(A); time.sleep(.6)
t("FreeDV mode change while transmitting refused",dv(op="set",mode="1600")[0]==409 and D()["mode"]=="700E")
t("... leaving the mode while transmitting refused",cmd(a="mode",mode="USB")[0]==409 and st(A)["rig"]["mode"]=="DDV")
h.up(); time.sleep(.6)
req(A,"/api/admin",{"op":"setup","password":secrets.token_urlsafe(9)},who="adm")
req(A,"/api/admin",{"op":"save","cfg":{"max_drive":-12}},who="adm"); time.sleep(.3)
p0=mark(); h=Hold(A); time.sleep(2); h.up(); time.sleep(.6)
d=open(RAW,"rb").read()[p0:]; s=array.array("h",d[:len(d)//2*2]); pk=max(map(abs,s)) if s else 0
t("... at -12 dBFS",7000<pk<9300,pk)
req(A,"/api/admin",{"op":"save","cfg":{"max_drive":-1}},who="adm")

# RADE V1: receive (with the call sign at the end of the over), transmit (the end-of-over frame goes out before the un-key)
def rade_signal(call, sec):
    tx=fdv.make_tx("RADEV1",call); out=bytearray(48000)
    for k in range(int(sec*50)): out+=tx.process(VOICE[k%50],0.3)
    tx.end()
    while tx.pending()>0: out+=tx.process(bytes(1920),0.3)
    tx.close(); return bytes(out)+bytes(96000)
r=dv(op="set",mode="RADEV1"); t("RADE V1 chosen",r[0]==200 and D()["mode"]=="RADEV1",r)
time.sleep(1); put(rade_signal("W1AW",10))
w=waitfor(lambda: D()["sync"],8); t("RADE V1 signal: in sync",w is not None,D())
time.sleep(1); lv=v.level(); t("... the client hears the decoded voice",lv>300,lv)
t("... SNR and frequency offset shown",(D()["snr"] or 0)>5 and D()["foff"] is not None,D())
w=waitfor(lambda: any(h["call"]=="W1AW" for h in D()["heard"]),15); t("... its call sign comes in at the end of the over",w is not None,D()["heard"])
waitfor(lambda: not D()["sync"],10); time.sleep(.5); t("... then silence",v.level()==0)
dv(op="clear")
p0=mark(); h=Hold(A); time.sleep(8); h.up(); t_up=time.time(); time.sleep(1.5)
d=open(RAW,"rb").read()[p0:]
rx=fdv.make_rx("RADEV1"); synced=0; spk=0; call=None
for i in range(0,len(d)-1919,1920):
    o=rx.process(d[i:i+1920]); synced+=rx.locked; spk=max(spk,rms(o))
    if rx.heard: call=rx.heard[0]
rx.close()
t("RADE V1 transmit: what went to the radio locks",synced>150,synced)
t("... it carries the voice",spk>300,spk)
t("... and our call sign, sent after PTT was let go",call=="N0CALL",call)
s_=array.array("h",d[:len(d)//2*2]); pk=max(map(abs,s_)) if s_ else 0
t("... at the level set (-6 dBFS)",14000<pk<18500,pk)
t("... not keyed any more",not st(A)["keyed"])
sf=(st(A)["access"].get("safety") or {}).get("why","")
t("... let go normally, not cut short by the 'PTT button stopped' safety check",not sf,sf)
# the worst case: the browser's last 'still held' came 0.3 s before the release, with a full voice queue
h=Hold(A); time.sleep(3); h.on=False; time.sleep(.3); t0=time.time(); ptt(A,False); took=time.time()-t0; time.sleep(.3)
sf=(st(A)["access"].get("safety") or {}).get("why","")
t("... a late release still ends normally",not sf and not st(A)["keyed"],(sf,round(took,2)))
r=dv(op="set",mode="RADEV2"); time.sleep(.5)
tx2=fdv.make_tx("RADEV2",""); put(bytes(48000)+b"".join(tx2.process(VOICE[k%50],0.3) for k in range(500))+bytes(96000)); tx2.close()
w=waitfor(lambda: D()["sync"],10); time.sleep(1); lv=v.level(); t("RADE V2: received and decoded",w is not None and lv>300,(D(),lv))
waitfor(lambda: not D()["sync"],12); time.sleep(1)
dv(op="set",mode="700E"); time.sleep(.3)

# other computers, locks
req(A,"/api/take",{}); r=req(B,"/api/dv",{"op":"set","level":-3}); req(A,"/api/release",{})
t("settings not from a computer that is not in control",r[0]==403,r)
req(A,"/api/admin",{"op":"save","cfg":{"modes":{"DDV":"not here"}}},who="adm"); time.sleep(.3)
p=ptt(A,start=True); time.sleep(.2); k=st(A)["keyed"]; ptt(A,False)
t("FreeDV locked by the administrator: PTT refused",p[0]==409 and not k and "FreeDV" in str(p),p)
req(A,"/api/admin",{"op":"save","cfg":{"modes":{}}},who="adm"); time.sleep(.3)

# leaving
cmd(a="mode",mode="USB"); time.sleep(.6); t("another mode: FreeDV off",not D()["on"] and st(A)["rig"]["mode"]=="USB" and raw("m").startswith("USB"))
cmd(a="mode",mode="DDV"); time.sleep(.5); o=cat(B,["M USB 2400"]); time.sleep(.5); t("an app that sets the mode turns it off",not D()["on"],o)
cmd(a="mode",mode="DDV"); time.sleep(.5); cmd(a="mode",mode="DKB"); time.sleep(.5); t("PSK/RTTY chosen: FreeDV off",not D()["on"] and st(A)["kb"]["on"])
cmd(a="mode",mode="DDV"); time.sleep(.5); t("FreeDV chosen: PSK/RTTY off",D()["on"] and not st(A)["kb"]["on"])
raw("S 1 VFOB"); cmd(a="mode",mode="USB"); time.sleep(.3); t("split on: refused",cmd(a="mode",mode="DDV")[0]==409); raw("S 0 VFOA")
v.mode=False; time.sleep(1.5); t("it can't be turned on with a data audio client",cmd(a="mode",mode="DDV")[0]==409)
v.mode=True; time.sleep(1); cmd(a="mode",mode="DDV"); time.sleep(.5); v.mode=False; time.sleep(1.5)
t("a data audio client turns it off",not D()["on"]); v.mode=True; time.sleep(1)
# favorites
cmd(a="mode",mode="USB"); time.sleep(.3)
req(A,"/api/repeaters",{"op":"put","item":{"id":"d1","freq":7177000,"mode":"DDV","name":"FreeDV 40","fav":True}},who="adm")
req(A,"/api/cmd",{"a":"repeater","id":"d1"}); time.sleep(.6); x=st(A)
t("a FreeDV favorite",x["rig"]["mode"]=="DDV" and x["rig"]["freq"]==7177000 and raw("f")=="7177000",(x["rig"],raw("f")))
x=json.load(open("dv.json")); t("settings saved",x.get("mode")=="700E" and x.get("level")==-6,x)

# FreeDV Reporter: the list while FreeDV is on (viewing only, until "Put me on the list"); then our station on it
cmd(a="mode",mode="DDV"); dv(op="set",mode="RADEV1"); time.sleep(.5)
w=waitfor(lambda: D()["rep"]["status"]=="connected",15); t("Reporter: connected while FreeDV is on",w is not None,D()["rep"])
t("... only viewing: nothing about us sent",FR["logins"] and FR["logins"][-1].get("role")=="view" and "callsign" not in FR["logins"][-1] and not fr_ev("freq_change"),(FR["logins"],FR["ev"][:3]))
L=stations()["stations"]; c={s_["call"]:s_ for s_ in L}
t("... the stations listed: frequency, mode, transmitting, message",c.get("K1ABC",{}).get("freq")==7177000 and c["K1ABC"]["mode"]=="RADEV1" and c["K1ABC"]["tx"] and c["K1ABC"]["msg"]=="Bob <b>in</b> Boston",c.get("K1ABC"))
t("... who they heard, and how well",c.get("G0XYZ",{}).get("rx_call")=="K1ABC" and c["G0XYZ"]["snr"]==7,c.get("G0XYZ"))
t("... a station that left is not listed",("JA1AAA" not in c) and len(L)==2,[s_["call"] for s_ in L])
r=dv(op="set",report=True,grid="fn31PR",msg="  test   station  "); time.sleep(.3)
t("... reporting on: the grid tidied, the message trimmed",r[0]==200 and D()["report"] and D()["grid"]=="FN31pr" and D()["msg"]=="test station",D())
w=waitfor(lambda: FR["logins"][-1].get("role")=="report" and fr_ev("freq_change"),15)
lg=FR["logins"][-1]
t("Reporter: on the list as our call sign and grid",w is not None and lg.get("callsign")=="N0CALL" and lg.get("grid_square")=="FN31pr" and lg.get("protocol_version")==2 and lg.get("rx_only") is False and lg.get("version","").startswith("yaesu-netradio"),lg)
time.sleep(1)
t("... our frequency, mode and message sent",fr_ev("freq_change")[-1]=={"freq":int(st(A)["rig"]["freq"])} and fr_ev("tx_report")[-1]=={"mode":"RADEV1","transmitting":False} and fr_ev("message_update")[-1]=={"message":"test station"},(fr_ev("freq_change"),fr_ev("tx_report"),fr_ev("message_update")))
cmd(a="freq",hz=7177000); time.sleep(1.5)
t("... a new frequency sent",fr_ev("freq_change")[-1]=={"freq":7177000},fr_ev("freq_change"))
h=Hold(A); time.sleep(2); tx_on=fr_ev("tx_report")[-1]; h.up(); time.sleep(1.5)
t("... Transmitting while keyed, then not",tx_on=={"mode":"RADEV1","transmitting":True} and fr_ev("tx_report")[-1]=={"mode":"RADEV1","transmitting":False},(tx_on,fr_ev("tx_report")[-3:]))
n0=len(fr_ev("rx_report")); put(rade_signal("K5ABC",10))
w=waitfor(lambda: any(e["callsign"]=="K5ABC" for e in fr_ev("rx_report")[n0:]),25)
rr=fr_ev("rx_report")[n0:]
t("... what we decode is reported (call sign, mode, SNR)",w is not None and all(e["mode"]=="RADEV1" and isinstance(e["snr"],int) for e in rr),rr)
t("... and while in sync before the call sign came in, a report without one",any(e["callsign"]=="" for e in rr),rr)
L=[s_["call"] for s_ in stations()["stations"]]; t("... we are not listed to ourselves",L and "N0CALL" not in L,L)
c0=FR["closed"]; cmd(a="mode",mode="USB"); w=waitfor(lambda: FR["closed"]>c0,5)
t("FreeDV off: off the list (disconnected)",w is not None and D()["rep"]["status"]=="off",D()["rep"])
x=json.load(open("dv.json")); t("... the Reporter settings saved",x.get("report") is True and x.get("grid")=="FN31pr" and x.get("msg")=="test station",x)
print(f"{ok} passed, {bad} failed")
