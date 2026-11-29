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
t("... HTTPS port given to the page",x["sv"]["tls_port"]==18443)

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

# stop
sv(op="send",mode="robot36",rgb=rgb); waitfor(lambda: st(A)["keyed"],5); time.sleep(1)
sv(op="stop"); w=waitfor(lambda: not st(A)["keyed"],3); t("Stop lets go at once",w is not None,w)

# HTTPS: the same panel
ctx=ssl.create_default_context(); ctx.check_hostname=False; ctx.verify_mode=ssl.CERT_NONE
try:
    rq=urllib.request.Request("https://127.0.0.1:18443/api/state",headers={"Host":"192.168.1.50:18443"})
    j=json.load(urllib.request.urlopen(rq,context=ctx,timeout=10)); ok_=("rig" in j)
except Exception as e: ok_=repr(e)
t("the panel answers over HTTPS",ok_ is True,ok_)
t("... with a certificate made on the Pi, key not readable by others",os.path.exists("tls/panel.crt") and (os.stat("tls/panel.key").st_mode & 0o077)==0)

r=sv(op="set",keep=10); t("keep setting",r[0]==200 and SV()["keep"]==10)
r=cmd(a="mode",mode="DKB"); time.sleep(.8); t("PSK/RTTY switches SSTV off",not SV()["on"] and st(A)["kb"]["on"])
r=cmd(a="mode",mode="USB"); time.sleep(.6)
log=open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read(); t("no tracebacks",log.count("Traceback")==0)
print(f"{ok} passed, {bad} failed")
