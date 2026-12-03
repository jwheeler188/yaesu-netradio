src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# fldigi as the modem engine (mode DFL), with tests/fl_fake.py standing in for fldigi (run_all.sh sets FT897_FL_FAKE). The fake
# keys through the CAT port the way fldigi's Hamlib does and is the audio link, sending a 1500 Hz tone while it "transmits".
import array, xmlrpc.client
A="127.0.0.2"; B="127.0.0.3"; RAW=os.environ.get("FT897_TX_RAW","tx.raw")
def cmd(**j): return req(A,"/api/cmd",j)
def fl(**j): return req(A,"/api/fl",j)
def F(ip=A): return st(ip)["fl"]
FAKE=xmlrpc.client.ServerProxy("http://127.0.0.1:%d" % (CAT+3000))
def fk(): return FAKE.fake.state()
def mark(): return os.path.getsize(RAW) if os.path.exists(RAW) else 0
def waitfor(fn, sec):
    t0=time.time()
    while time.time()-t0<sec:
        try:
            if fn(): return time.time()-t0
        except (OSError, xmlrpc.client.Error): pass
        time.sleep(.1)
    return None
def tone_at(p0):
    """The strongest audio frequency (Hz) sent to the radio since byte p0, by a crude DFT over 300-3000 Hz, and the peak."""
    d=open(RAW,"rb").read()[p0:]; s=array.array("h",d[:len(d)//2*2])[:48000*4]
    if len(s)<4800: return 0,0
    import math
    best=(0,0)
    for f in range(300,3001,50):
        re_=sum(s[i]*math.cos(2*math.pi*f*i/48000) for i in range(0,len(s),4)); im=sum(s[i]*math.sin(2*math.pi*f*i/48000) for i in range(0,len(s),4))
        best=max(best,(re_*re_+im*im,f))
    return best[1], max(map(abs,s))

keep([A])
cmd(a="freq",hz=7070000); cmd(a="mode",mode="USB"); time.sleep(.6)
x=F(); t("off at first",x["on"] is False and not x["missing"],x)
t("... the modes offered",any(m[0]=="OLIVIA-8/500" for m in x["modes"]) and any(m[0]=="MT63-2KL" for m in x["modes"]))
t("text refused outside the mode",fl(op="text",text="x")[0]==409)
t("bad settings change nothing",fl(op="set",mode="NOPE",f=99999,level=7,afc="yes")[0]==200 and (lambda y:y["mode"]=="OLIVIA-8/500" and y["f"]==1500 and y["level"]==0.0 and y["afc"] is True)(F()),F())
fl(op="set",level=-6)
r=cmd(a="mode",mode="DFL"); x=st(A)
t("fldigi mode on: the radio in DIG on the same dial",r[0]==200 and x["rig"]["mode"]=="DFL" and x["rig"]["freq"]==7070000 and x["fl"]["on"],(r,x["rig"]))
t("... in the mode list","DFL" in x["modes"])
t("... fldigi answers and gets the settings",waitfor(lambda: F()["up"] and fk()["mode"]=="OLIVIA-8/500" and fk()["carrier"]==1500,15) is not None,(F(),))
t("... the audio link is fldigi's",waitfor(lambda: "fldigi" in ((st(A).get("audio") or {}).get("name") or ""),10) is not None,st(A).get("audio"))
fl(op="set",mode="MT63-1KL",f=1200,afc=False)
t("mode and audio frequency go to fldigi",waitfor(lambda: fk()["mode"]=="MT63-1KL" and fk()["carrier"]==1200 and fk()["afc"] is False,5) is not None,fk())
r=fl(op="tune",f=900); t("tune: a click on the waterfall moves fldigi's carrier",r[0]==200 and r[1].get("f")==900 and waitfor(lambda: fk()["carrier"]==900,3) is not None,(r,fk()))
t("tune: outside the passband refused",fl(op="tune",f=3500)[0]==409)
fl(op="set",mode="Cont-4/250")
t("Contestia 4/250: offered, and sent to fldigi by its own (mixed case) name",any(m[0]=="Cont-4/250" and m[2]==250 for m in F()["modes"]) and waitfor(lambda: fk()["mode"]=="Cont-4/250",5) is not None and F()["width"]==250,(fk(),F()["width"]))
fl(op="set",mode="OLIVIA-8/500",f=1500)
waitfor(lambda: fk()["carrier"]==1500,3)
# RxID and Reverse: the panel's switches go to fldigi; when RxID finds a station, fldigi changes mode and the panel follows
r=fl(op="set",rsid=True,rev=True)
t("RxID and Rev: to fldigi, and in the state",r[0]==200 and waitfor(lambda: fk()["rsid"] and fk()["rev"],5) is not None and F()["rsid"] is True and F()["rev"] is True,(r,fk(),F()))
t("... saved",(lambda j:j["rsid"] is True and j["rev"] is True)(json.load(open("fldigi.json"))))
t("bad values change nothing",fl(op="set",rsid="yes",rev=1)[0]==200 and F()["rsid"] is True and F()["rev"] is True)
FAKE.fake.rsid_found("MT63-2KL",1700)
t("RxID finds MT63-2KL at 1700 Hz: the panel follows",waitfor(lambda: F()["mode"]=="MT63-2KL" and F()["f"]==1700,5) is not None,F())
time.sleep(1.5); t("... and the bridge doesn't switch fldigi back",fk()["mode"]=="MT63-2KL" and fk()["carrier"]==1700,fk())
t("... said in the log","RxID found" in open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read())
fl(op="set",rsid=False,rev=False,mode="OLIVIA-8/500",f=1500)
t("RxID and Rev off, back to Olivia",waitfor(lambda: not fk()["rsid"] and not fk()["rev"] and fk()["mode"]=="OLIVIA-8/500" and fk()["carrier"]==1500,5) is not None,fk())
FAKE.fake.rsid_found("MT63-2KL",1700); time.sleep(1.5)
t("RxID off: a mode change in fldigi is not taken as the setting",F()["mode"]=="OLIVIA-8/500",F())
fl(op="set",mode="MT63-1KL"); fl(op="set",mode="OLIVIA-8/500",f=1500); waitfor(lambda: fk()["mode"]=="OLIVIA-8/500" and fk()["carrier"]==1500,5)

# send: keyed through the CAT port, the tone on the air, back to receive after the text
p0=mark(); v0=st(A)["rig"]
r=fl(op="text",text="CQ CQ de W5PL ^t test")
t("text accepted",r[0]==200,r)
t("... the radio keyed by fldigi (its Hamlib's T 2 made plain PTT)",waitfor(lambda: st(A)["keyed"] and F()["keyed"],5) is not None,(st(A)["keyed"],st(A).get("keyed_by")))
t("... back to receive after the text, the radio let go",waitfor(lambda: not st(A)["keyed"] and F()["trx"]=="RX",15) is not None,F())
time.sleep(.5); f_,pk=tone_at(p0)
t("... fldigi's audio reached the radio while keyed",abs(f_-1500)<=50 and pk>1000,(f_,pk))
x=st(A); c=FAKE.fake.cat()
t("... fldigi's frequency and VFO commands answered by the bridge, the radio untouched",any(l=="F 7000000" and a.endswith("RPRT 0") for l,a in c) and any(l=="V VFOB" and a.endswith("RPRT 0") for l,a in c) and x["rig"]["freq"]==7070000 and x["rig"].get("vfo")==v0.get("vfo"),(c,x["rig"]))
adds=[a for a in FAKE.fake.calls() if a[0]=="text.add_tx"]
t("... '^' typed is dropped, only the bridge's ' ^r' (back to receive) is added",adds and adds[-1][1]=="CQ CQ de W5PL t test ^r",adds[-1:])
t("... what it 'heard' shows in the panel",waitfor(lambda: "CQ CQ de W5PL t test" in F()["rx"],5) is not None,F()["rx"][-80:])
t("clear empties the received text",fl(op="clear")[0]==200 and F()["rx"]=="")

# stop while sending
FAKE.fake.hold(True)
fl(op="text",text="a long message that takes a while")
t("sending (slowly)",waitfor(lambda: st(A)["keyed"],5) is not None)
t("settings refused while transmitting",fl(op="set",mode="MT63-2KL")[0]==409 and fl(op="tune",f=1000)[0]==409)
t("stop: back to receive at once, the radio let go",fl(op="stop")[0]==200 and waitfor(lambda: not st(A)["keyed"] and fk()["trx"]=="RX" and fk()["tx"]=="",4) is not None,(st(A)["keyed"],fk()))
FAKE.fake.hold(False)

# typed with "more" (Enter, not Ctrl+Enter): fldigi stays transmitting idle; after 30 s with nothing typed it goes back to receive
fl(op="text",text="hi",more=True)
t("Enter: sent, still transmitting (idle)",waitfor(lambda: st(A)["keyed"],5) is not None and (time.sleep(2) or st(A)["keyed"]))
t("... nothing typed for 30 s: back to receive by itself",waitfor(lambda: not st(A)["keyed"] and fk()["trx"]=="RX",40) is not None,fk())

# someone else has the radio keyed: fldigi's PTT is refused, and the bridge stops fldigi's transmission
s,o=cat(B,["T 1"],close=False)
t("(another app keys the radio)",st(A)["keyed"],o)
t("text refused while another app transmits",fl(op="text",text="x")[0]==409)
FAKE.main.tx()                                     # fldigi going to transmit by itself (a macro, say): its PTT is refused
t("... fldigi's PTT refused; the bridge stops its transmission and says why",waitfor(lambda: fk()["trx"]=="RX" and "not keyed" in F()["err"],8) is not None,(fk(),F()["err"]))
t("... the other app still has the radio",st(A)["keyed"] and not F()["keyed"],st(A).get("keyed_by"))
s.sendall(b"T 0\n"); time.sleep(.5); s.close(); time.sleep(.5)
t("(let go)",not st(A)["keyed"])

# leaving: another mode, or the radio's own mode changed
r=cmd(a="mode",mode="USB"); time.sleep(1)
t("another mode chosen: fldigi stopped",r[0]==200 and not F()["on"] and st(A)["rig"]["mode"]=="USB" and waitfor(lambda: not F()["alive"],5) is not None,F())
def fake_up():
    try: FAKE.fldigi.version(); return True
    except (OSError, xmlrpc.client.Error): return False
t("... the fake fldigi is gone",waitfor(lambda: not fake_up(),5) is not None)
cmd(a="mode",mode="DFL"); waitfor(lambda: F()["up"],15)
cat(B,["M USB 0"]); time.sleep(3)
t("an app sets the radio's mode: fldigi off",not F()["on"],F())
cmd(a="mode",mode="DFL"); waitfor(lambda: F()["up"],15)
r=cmd(a="mode",mode="DKB"); time.sleep(.5)
t("PSK/RTTY chosen: fldigi off, PSK/RTTY on",r[0]==200 and not F()["on"] and st(A)["rig"]["mode"]=="DKB")
# fldigi's control port (XML-RPC: it can make fldigi transmit) must be open to this Pi only; flany makes the fake listen on
# every network, as fldigi 4.2 does without localonly.so
open("flany","w").close()
cmd(a="mode",mode="DFL")
t("control port open to the network: fldigi stopped",waitfor(lambda: not F()["on"],20) is not None and "open to the network" in open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read(),F())
os.remove("flany"); t("... the fake fldigi is gone",waitfor(lambda: not fake_up(),5) is not None)
cmd(a="mode",mode="DFL"); time.sleep(6)
t("on this Pi only: fldigi stays on",F()["on"] and F()["up"],F())
cmd(a="mode",mode="USB")
print(f"{ok} passed, {bad} failed")
