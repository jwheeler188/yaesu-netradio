src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# PSK31 / RTTY through DIG (mode DKB). Run by run_all.sh with FT897_TX_RAW (what goes to the radio lands in tx.raw) and
# FT897_RX_FILE (what the "radio" hears: written here, played once each time it changes).
import array
sys.path.insert(0, "."); import ft897_kb as kbm
A="127.0.0.2"; B="127.0.0.3"; RAW=os.environ.get("FT897_TX_RAW","tx.raw"); RXF=os.environ.get("FT897_RX_FILE","rx.raw")
def cmd(**j): return req(A,"/api/cmd",j)
def kb(**j): return req(A,"/api/kb",j)
def K(ip=A): return st(ip)["kb"]
def mark(): return os.path.getsize(RAW) if os.path.exists(RAW) else 0
def waitfor(fn, sec):
    t0=time.time()
    while time.time()-t0<sec:
        if fn(): return time.time()-t0
        time.sleep(.1)
    return None
def signal(T, text, f, **kw):
    """48 kHz S16LE of T sending text at audio frequency f, with half a second of silence each side."""
    tx=T(48000); tx.start(f=f, **kw); tx.feed(text); out=bytearray(48000); fin=False
    while not tx.done:
        out+=tx.frame(960,0.3)
        if not fin and not tx.queued(): tx.finish(); fin=True
    return bytes(out)+bytes(48000)
def heard(p0, R, f, **kw):
    """Decodes what went to the radio since byte p0 with receiver R."""
    d=open(RAW,"rb").read()[p0:]; s=array.array("h",d[:len(d)//2*2])
    x=[sum(s[i:i+6])/6 for i in range(0,len(s)-5,6)]; r=R(f,**kw)
    for i in range(0,len(x),160): r.feed(x[i:i+160])
    return r.text, (max(map(abs,s)) if s else 0)

keep([A])
cmd(a="freq",hz=7070000); cmd(a="mode",mode="USB"); time.sleep(.6)
t("off at first",K()["on"] is False)
t("text refused outside the mode",kb(op="text",text="x")[0]==409)
r=cmd(a="mode",mode="DKB"); time.sleep(.8); x=st(A)
t("PSK/RTTY mode on: the radio in DIG on the same dial",r[0]==200 and x["rig"]["mode"]=="DKB" and x["rig"]["freq"]==7070000 and x["kb"]["on"],(r,x["rig"]))
t("... in the mode list",("DKB" in x["modes"]))
kb(op="set",mode="psk31",afc=True,level=-6)
r=kb(op="tune",f=1000,search=False); t("tune: the audio frequency",r[0]==200 and r[1].get("f")==1000 and K()["f"]==1000,r)
t("tune: outside the passband refused",kb(op="tune",f=3500)[0]==409)

# receive PSK31: a signal 3 Hz off, found by the AFC
msg_="CQ CQ de N0CALL N0CALL pse k"
open(RXF,"wb").write(signal(kbm.PskTx,"\n"+msg_+"\n",1003))
w=waitfor(lambda: msg_ in K()["rx"], 40)
k=K(); t("PSK31 received and decoded",w is not None,(k["rx"][-80:],k["q"],k["f"]))
t("... the AFC followed it to 1003 Hz",abs(k["f"]-1003)<=1,k["f"])
t("... quality shown",k["q"]>=60,k["q"])
kb(op="clear"); t("clear empties the received text",K()["rx"]=="")

# send PSK31
p0=mark(); r=kb(op="text",text="TEST de N0CALL 73\n",end=True)
t("send: accepted",r[0]==200,r)
w1=waitfor(lambda: st(A)["keyed"],5); t("... the radio is keyed",w1 is not None)
t("... by the keyboard mode",st(A)["kb"]["keyed"])
w2=waitfor(lambda: not st(A)["keyed"],40); t("... and let go after the text and the tail",w2 is not None)
time.sleep(.5); txt,pk=heard(p0,kbm.PskRx,1003)
t("what went to the radio decodes as PSK31",("TEST de N0CALL 73" in txt),(txt,pk))
t("... at the level set (-6 dBFS)",15000<pk<17500,pk)

# typing live: Transmit, then text, then Receive
p0=mark(); kb(op="tx"); waitfor(lambda: st(A)["keyed"],5)
time.sleep(1.5); kb(op="text",text="LIVE "); kb(op="text",text="TYPING\n"); kb(op="rx")
w=waitfor(lambda: not st(A)["keyed"],40); time.sleep(.5); txt,_=heard(p0,kbm.PskRx,1003)
t("Transmit, typing, Receive",w is not None and "LIVE TYPING" in txt,txt)
p0=mark(); kb(op="tx"); waitfor(lambda: st(A)["keyed"],5); kb(op="text",text="a long line that will not get out "*3); time.sleep(1)
kb(op="stop"); w=waitfor(lambda: not st(A)["keyed"],3); t("Stop lets go at once",w is not None,w)
t("... and empties the queue",K()["queue"]=="")

# a second panel can't send while this one transmits; another computer in control can't either
kb(op="tx"); waitfor(lambda: st(A)["keyed"],5)
t("changing the mode while transmitting refused",kb(op="set",mode="rtty")[0]==409)
kb(op="stop"); waitfor(lambda: not st(A)["keyed"],3)
req(A,"/api/take",{}); r=req(B,"/api/kb",{"op":"text","text":"x"}); req(A,"/api/release",{})
t("not from a computer that is not in control",r[0]==403,r)

# RTTY
r=kb(op="set",mode="rtty",rev=False); t("RTTY chosen",r[0]==200 and K()["mode"]=="rtty")
msg2="CQ TEST DE N0CALL 599 73"
open(RXF,"wb").write(signal(kbm.RttyTx,"\n"+msg2+"\n",1500))
r=kb(op="tune",f=1500,search=False); time.sleep(.3)
w=waitfor(lambda: msg2 in K()["rx"], 30); t("RTTY received and decoded",w is not None,K()["rx"][-80:])
p0=mark(); kb(op="text",text="ryry de n0call 599 tu 73\n",end=True)
waitfor(lambda: st(A)["keyed"],5); w=waitfor(lambda: not st(A)["keyed"],40); time.sleep(.5)
txt,pk=heard(p0,kbm.RttyRx,1500); t("RTTY sent (in capitals)",w is not None and "RYRY DE N0CALL 599 TU 73" in txt,txt)
kb(op="set",rev=True); time.sleep(.3)
p0=mark(); kb(op="text",text="REVERSED\n",end=True); waitfor(lambda: st(A)["keyed"],5); waitfor(lambda: not st(A)["keyed"],40); time.sleep(.5)
t("Reverse swaps mark and space",("REVERSED" in heard(p0,kbm.RttyRx,1500,reverse=True)[0]) and ("REVERSED" not in heard(p0,kbm.RttyRx,1500)[0]))
kb(op="set",rev=False)

# click to tune: the signal nearest the click
kb(op="set",mode="psk31")
open(RXF,"wb").write(signal(kbm.PskTx,"tune "*24,1240)); time.sleep(4)   # (long enough to still be playing at the click)
r=kb(op="tune",f=1228); t("a click 12 Hz off lands on the signal",r[0]==200 and abs(r[1]["f"]-1240)<=4,r)

t("settings kept",json.load(open("kb.json"))["mode"]=="psk31")
r=cmd(a="mode",mode="DCW"); time.sleep(.8); t("the CW keyer switches PSK/RTTY off",r[0]==200 and st(A)["cw"]["on"] and not K()["on"],(st(A)["cw"]["on"],K()["on"]))
cmd(a="mode",mode="DKB"); time.sleep(.8); t("... and PSK/RTTY the CW keyer",K()["on"] and not st(A)["cw"]["on"])
r=cmd(a="mode",mode="USB"); time.sleep(.8); t("another mode leaves PSK/RTTY",r[0]==200 and not K()["on"] and st(A)["rig"]["mode"]=="USB")
log=open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read(); t("no tracebacks",log.count("Traceback")==0)
print(f"{ok} passed, {bad} failed")
