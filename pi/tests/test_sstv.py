src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# SSTV through DIG (mode DSV). Run by run_all.sh with FT897_TX_RAW (what goes to the radio) and FT897_RX_FILE (what the "radio"
# hears), and --tls-port 18443 (the same panel over HTTPS).
import array, base64, ssl, urllib.request
sys.path.insert(0, "."); import ft897_sstv as V
A="127.0.0.2"; RAW=os.environ.get("FT897_TX_RAW","tx.raw"); RXF=os.environ.get("FT897_RX_FILE","rx.raw")
def cmd(**j): return req(A,"/api/cmd",j)
def sv(**j): return req(A,"/api/sstv",j)
def SV(): return st(A)["sv"]
def mark(): return os.path.getsize(RAW) if os.path.exists(RAW) else 0
def waitfor(fn, sec):
    t0=time.time()
    while time.time()-t0<sec:
        if fn(): return time.time()-t0
        time.sleep(.2)
    return None
def err(a, b): return sum(abs(x-y) for r1, r2 in zip(a, b) for p1, p2 in zip(r1, r2) for x, y in zip(p1, p2)) / (len(b) * len(b[0]) * 3)

keep([A])
cmd(a="freq",hz=14230000); cmd(a="mode",mode="USB"); time.sleep(.6)
t("send refused outside the mode",sv(op="send",mode="robot36",rgb="")[0]==409)
r=cmd(a="mode",mode="DSV"); time.sleep(.8); x=st(A)
t("SSTV mode on: radio in DIG on the same dial",r[0]==200 and x["rig"]["mode"]=="DSV" and x["rig"]["freq"]==14230000 and x["sv"]["on"],(r,x["rig"]))
t("... default Scottie S1",x["sv"]["mode"]=="scottie1" and x["sv"]["modes"]["scottie1"][:2]==[320,256])
t("... HTTPS port given to the page",x["sv"]["tls_port"]==(0 if os.name=="nt" else 18443))

# receive: a Robot 36 picture played to the "radio"
s=V.Sstv("robot36"); card=V.test_card(s.w,s.h)
aud=bytes(48000)+s.audio(card,48000,0.3)+bytes(48000)
open(RXF+".tmp","wb").write(aud); os.replace(RXF+".tmp",RXF)      # all at once: the bridge never plays a half-written file
w=waitfor(lambda: SV()["rx"]["lines"]>20,15); t("a picture starts coming in (VIS header read)",w is not None and SV()["rx"]["mode"]=="Robot 36",SV()["rx"])
r=req(A,"/sstv/live.png"); t("... the picture so far as PNG",r[0]==200,r[0])
w=waitfor(lambda: any(not p["sent"] for p in SV()["pictures"]),60); P=[p for p in SV()["pictures"] if not p["sent"]]
t("... received and kept in the gallery",w is not None and P and P[0]["mode"]=="Robot 36",SV()["pictures"])
if P:
    r=req(A,"/sstv/"+P[0]["name"]); t("... the picture itself",r[0]==200,r[0])
t("not found for a made-up name",req(A,"/sstv/20990101-000000-robot36.png")[0]==404)
t("no files outside the gallery",req(A,"/sstv/..%2Fsettings.json")[0]==404)

# send
rgb=base64.b64encode(bytes(c for row in card for p in row for c in p)).decode()
t("wrong size refused",sv(op="send",mode="scottie1",rgb=rgb)[0]==409)
t("bad data refused",sv(op="send",mode="robot36",rgb="!!notbase64")[0]==409)
sv(op="set",level=-6); p0=mark(); r=sv(op="send",mode="robot36",rgb=rgb)
t("send accepted, with its length",r[0]==200 and 36<=r[1].get("seconds",0)<=38,r)
w=waitfor(lambda: st(A)["keyed"],5); t("... the radio is keyed",w is not None and SV()["keyed"])
time.sleep(3); t("... still keyed after 3 s (no audio-link safety)",st(A)["keyed"])
t("... a second picture refused meanwhile",sv(op="send",mode="robot36",rgb=rgb)[0]==409)
t("... progress shown",0<SV()["progress"]<1,SV()["progress"])
w=waitfor(lambda: not st(A)["keyed"],50); t("... let go at the end",w is not None)
time.sleep(.5); d=open(RAW,"rb").read()[p0:]; pcm=array.array("h",d[:len(d)//2*2])
got=[]; rx=V.SstvRx(on_done=lambda r: got.append([list(row) for row in r.rows]))
x=[(pcm[i]+pcm[i+1]+pcm[i+2]+pcm[i+3])/4 for i in range(0,len(pcm)-3,4)]
for i in range(0,len(x),480): rx.feed(x[i:i+480])
rx.feed([0.0]*24000)                                   # (the last line counts once a little audio follows it)
t("what went to the radio decodes as the picture",got and err(got[0],card)<12,(len(got),err(got[0],card) if got else None,rx.mode,len(rx.rows),rx.state,len(pcm),p0,sum(1 for v in pcm[::4800] if v)))
t("the sent picture is in the gallery, marked sent",any(p["sent"] for p in SV()["pictures"]))
pk=max(map(abs,pcm)) if pcm else 0; t("... at the level set (-6 dBFS)",15000<pk<17500,pk)

# PD290: the timing of the standard, its own picture back through the decoder (a short one: the first 40 lines), and the time limit
pd=V.Sstv("pd290"); L=V.LINES["pd290"]; t("PD290: 800 x 616, 937.28 ms for two lines, 290 s",(pd.vis,pd.w,pd.h)==(94,800,616) and abs(L[0]-937.28)<.001 and 289<pd.seconds()<290.5 and SV()["modes"]["pd290"][:2]==[800,616],(L,pd.seconds()))
c2=V.test_card(800,616); tx2=V.SstvTx("pd290",c2,12000); rx2=V.SstvRx(); t0=time.time(); sec=0
while len(rx2.rows)<40 and sec<30: rx2.feed(array.array("h",tx2.frame(240,0.5))); sec+=.02
t("... decodes its own picture",rx2.mode=="pd290" and len(rx2.rows)>=40 and err(rx2.rows[:40],c2[:40])<12,(rx2.mode,len(rx2.rows),err(rx2.rows[:40],c2[:40]) if rx2.rows else None)); print("   PD290: %.1f s of sound made and decoded in %.1f s"%(sec,time.time()-t0))
r=sv(op="send",mode="pd290",rgb=base64.b64encode(bytes(800*616*3)).decode()); t("... accepted under the 300 s limit",r[0]==200 and r[1].get("seconds")==290,r)
w=waitfor(lambda: st(A)["keyed"],10); sv(op="stop"); t("... and starts and stops",w is not None and waitfor(lambda: not st(A)["keyed"],3) is not None)

# the header missed: every mode starts from its sync pulses, with the lines already heard, and ends with the signal; noise starts nothing
import random
rnd=random.Random(1); NZ=[rnd.gauss(0,3000) for _ in range(48000)]
for m in V.MODES:
    s_=V.Sstv(m); tj=V.SstvTx(m,V.test_card(s_.w,s_.h),12000); tj.frame(int(12000*(1.2 if m=="robot36" else 20)),0.3); per=V.LINES[m][0]*(1 if m in V.PD else 2)/2000; G=[]      # (seconds per line)
    rj=V.SstvRx(on_done=lambda r: G.append((r.mode,r.joined,[list(x) for x in r.rows]))); n=0; want=min(30,tj.total-20 if m!="robot36" else 30)
    for k in range(int((4+want+22)*50)):
        z=NZ[(k*240)%47760:][:240]; u=array.array("h",tj.frame(240,0.3)) if 200<=k<(4+want)*50 else [0]*240; rj.feed([a+b for a,b in zip(z,u)])
    exp=want/per; t(f"{m}: header missed, started from the sync pulses",len(G)==1 and G[0][0]==m and G[0][1] and abs(len(G[0][2])-exp)<=8,([(g[0],g[1],len(g[2])) for g in G],exp,rj.state))
rn=V.SstvRx(); [rn.feed([rnd.gauss(0,3000) for _ in range(240)]) for _ in range(3000)]; t("... 60 s of noise starts nothing",rn.state=="vis" and not rn.rows)

# stop
sv(op="send",mode="robot36",rgb=rgb); waitfor(lambda: st(A)["keyed"],5); time.sleep(1)
sv(op="stop"); w=waitfor(lambda: not st(A)["keyed"],3); t("Stop lets go at once",w is not None,w)

# HTTPS: the same panel
ctx=ssl.create_default_context(); ctx.check_hostname=False; ctx.verify_mode=ssl.CERT_NONE
try:
    rq=urllib.request.Request("https://127.0.0.1:18443/api/state",headers={"Host":"192.168.1.50:18443"})
    j=json.load(urllib.request.urlopen(rq,context=ctx,timeout=10)); ok_=("rig" in j)
except Exception as e: ok_=repr(e)
if os.name!="nt": t("the panel answers over HTTPS",ok_ is True,ok_)
if os.name!="nt": t("... with a certificate made on the Pi, key not readable by others",os.path.exists("tls/panel.crt") and (os.stat("tls/panel.key").st_mode & 0o077)==0)

r=sv(op="set",keep=10); t("keep setting",r[0]==200 and SV()["keep"]==10)
r=cmd(a="mode",mode="DKB"); time.sleep(.8); t("PSK/RTTY switches SSTV off",not SV()["on"] and st(A)["kb"]["on"])
r=cmd(a="mode",mode="USB"); time.sleep(.6)
# LSB, as SSTV is sent on 40 and 80 m: the dial 3 kHz below the frequency shown, the audio turned over both ways
from ft897_lsb import Invert
def raw(c):
    so=socket.create_connection(("127.0.0.1",14635),3); so.sendall(c.encode()+b"\n"); time.sleep(.15); r_=so.recv(999).decode(); so.close(); return r_.strip()
def decode(b):
    pc=array.array("h",b[:len(b)//2*2]); g=[]; rx_=V.SstvRx(on_done=lambda r: g.append([list(row) for row in r.rows]))
    xs=[(pc[i]+pc[i+1]+pc[i+2]+pc[i+3])/4 for i in range(0,len(pc)-3,4)]
    for i in range(0,len(xs),480): rx_.feed(xs[i:i+480])
    rx_.feed([0.0]*24000); return g
cmd(a="freq",hz=7171000); cmd(a="mode",mode="DSV"); time.sleep(.5)
w=waitfor(lambda: SV()["lsb"],4); x=st(A)
t("SSTV on 7.171 MHz: LSB by itself (Auto: below 10 MHz)",w is not None and x["sv"]["side"]=="auto" and x["rig"]["freq"]==7171000 and raw("f")=="7168000",(x["sv"].get("lsb"),x["rig"]["freq"],raw("f")))
s36=V.Sstv("robot36"); aud=Invert().process(bytes(48000)+s36.audio(card,48000,0.3)+bytes(48000))     # (an LSB picture, heard with the dial 3 kHz low)
n0=sum(1 for p in SV()["pictures"] if not p["sent"])
open(RXF+".tmp","wb").write(aud); os.replace(RXF+".tmp",RXF)
w=waitfor(lambda: sum(1 for p in SV()["pictures"] if not p["sent"])>n0,60)
t("... an LSB picture is received",w is not None and [p for p in SV()["pictures"] if not p["sent"]][0]["mode"]=="Robot 36",SV()["rx"])
p0=mark(); r=sv(op="send",mode="robot36",rgb=rgb); waitfor(lambda: st(A)["keyed"],5); w=waitfor(lambda: not st(A)["keyed"],50); time.sleep(.5)
d=open(RAW,"rb").read()[p0:]
g_lsb=decode(Invert().process(d)); g_usb=decode(d)
t("... a picture sent goes out in LSB (it decodes once turned back over, as an LSB receiver hears it)",r[0]==200 and w is not None and g_lsb and err(g_lsb[0],card)<14,(r,w,len(g_lsb),err(g_lsb[0],card) if g_lsb else None))
t("... and not in USB",not g_usb or err(g_usb[0],card)>40,(len(g_usb),err(g_usb[0],card) if g_usb else None))
t("... the transmit frequency checked is the one shown",x["access"]["tx_why"]=="",x["access"]["tx_why"])
cmd(a="freq",hz=14230000); w=waitfor(lambda: not SV()["lsb"] and st(A)["rig"]["freq"]==14230000,4)     # (the next poll of the radio settles the frequency shown)
t("14.230 MHz: back to USB by itself, the dial on the frequency",w is not None and st(A)["rig"]["freq"]==14230000 and raw("f")=="14230000",(st(A)["rig"]["freq"],raw("f")))
sv(op="set",side="LSB"); w=waitfor(lambda: SV()["lsb"] and st(A)["rig"]["freq"]==14230000,4)
t("LSB chosen on 14.230: the dial 3 kHz below, 14.230 still shown",w is not None and st(A)["rig"]["freq"]==14230000 and raw("f")=="14227000",(st(A)["rig"]["freq"],raw("f")))
sv(op="set",side="USB"); cmd(a="freq",hz=7171000); time.sleep(1.5)
t("USB chosen: stays USB on 7.171",not SV()["lsb"] and raw("f")=="7171000",(SV()["lsb"],raw("f")))
sv(op="set",side="auto"); w=waitfor(lambda: SV()["lsb"],4)
cmd(a="mode",mode="USB"); time.sleep(.8); x=st(A)
t("leaving SSTV in LSB: the dial back on the frequency shown",w is not None and x["rig"]["mode"]=="USB" and x["rig"]["freq"]==7171000 and raw("f")=="7171000" and not x["sv"]["lsb"],(x["rig"],raw("f")))
# saved cards: kept on the Pi by name, served back, chosen one remembered; bad names and data refused
import zlib
def png1(r,g,b):
    raw_=b"".join(b"\x00"+bytes([r,g,b])*4 for _ in range(4))
    ch=lambda k,d: struct.pack(">I",len(d))+k+d+struct.pack(">I",zlib.crc32(k+d)&0xffffffff)
    return b"\x89PNG\r\n\x1a\n"+ch(b"IHDR",struct.pack(">IIBBBBB",4,4,8,2,0,0,0))+ch(b"IDAT",zlib.compress(raw_))+ch(b"IEND",b"")
P1=png1(255,0,0)
r=sv(op="card_save",name="CQ card",png=base64.b64encode(P1).decode()); time.sleep(.3)
t("a card saved (outside SSTV mode too)",r[0]==200 and "CQ card" in SV()["cards"],(r,SV()["cards"]))
r=req(A,"/sstv/cards/CQ%20card.png"); t("... served back as it was",r[0]==200,r[0])
t("... bad names refused",sv(op="card_save",name="../x",png=base64.b64encode(P1).decode())[0]==409 and sv(op="card_save",name="",png=base64.b64encode(P1).decode())[0]==409)
t("... not a PNG refused",sv(op="card_save",name="bad",png=base64.b64encode(b"GIF89a....").decode())[0]==409)
t("... no files outside the cards",req(A,"/sstv/cards/..%2Fsettings.png")[0]==404 and req(A,"/sstv/cards/nope.png")[0]==404)
r=sv(op="set",card="CQ card"); time.sleep(.3); t("... the chosen card remembered",SV()["card"]=="CQ card" and json.load(open("sstv.json")).get("card")=="CQ card",SV()["card"])
sv(op="card_save",name="73",png=base64.b64encode(png1(0,0,255)).decode()); time.sleep(.3)
t("... listed by name",SV()["cards"]==["73","CQ card"],SV()["cards"])
r=sv(op="card_delete",name="CQ card"); time.sleep(.3)
t("... deleted, and no longer the chosen one",r[0]==200 and SV()["cards"]==["73"] and SV()["card"]=="",(r,SV()["cards"],SV()["card"]))
t("... deleting one that is not there refused",sv(op="card_delete",name="nope")[0]==409)
log=open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read(); t("no tracebacks",log.count("Traceback")==0)
print(f"{ok} passed, {bad} failed")
