src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# WSPR in the receive-only mode: a slot recorded and decoded by wsprd (from WSJT-X). The signal is made from wsprcode's channel
# symbols: four tones 1.4648 Hz apart, 8192 samples each at 12 kHz, starting one second into the slot, in noise.
import array, math, random, shutil, subprocess
A="127.0.0.2"; RXF=os.environ.get("FT897_RX_FILE","rx.raw")
def cmd(**j): return req(A,"/api/cmd",j)
def rx(**j): return req(A,"/api/rx",j)
def R(): return st(A)["rx"]
def waitfor(fn, sec):
    t0=time.time()
    while time.time()-t0<sec:
        if fn(): return time.time()-t0
        time.sleep(.5)
    return None
keep([A])
if not shutil.which("wsprd") or not shutil.which("wsprcode"):
    print("wsprd / wsprcode not installed (apt install wsjtx): skipped"); print(f"{ok} passed, {bad} failed"); raise SystemExit
out=subprocess.run(["wsprcode","K1ABC FN42 37"],capture_output=True,text=True).stdout
sym=[int(v) for v in out.split("Channel symbols:")[1].split("Decoded")[0].split()][:162]
t("162 channel symbols from wsprcode",len(sym)==162,len(sym))
random.seed(4); fs=12000; n=fs*118; x=[random.gauss(0,3000) for _ in range(n)]; ph=0.0
for k,s_ in enumerate(sym):
    for i in range(8192):
        j=fs+k*8192+i; ph+=2*math.pi*(1500+(s_-1.5)*fs/8192)/fs; x[j]+=900*math.sin(ph)
a=array.array("h")
for v in x: s_=max(-32768,min(32767,int(v))); a.extend((s_,s_,s_,s_))
cmd(a="freq",hz=7100000); cmd(a="mode",mode="USB"); time.sleep(.5)
r=cmd(a="mode",mode="DRX"); r=rx(op="set",kind="wspr",wspr_khz=14095.6); time.sleep(1)
t("WSPR: dial on 14.0956 MHz",r[0]==200 and st(A)["rig"]["freq"]==14095600 and R()["kind"]=="wspr",st(A)["rig"])
t("... wsprd found",R()["wspr"]["ready"])
rx(op="wspr_now"); open(RXF+".tmp","wb").write(a.tobytes()); os.replace(RXF+".tmp",RXF)
w=waitfor(lambda: R()["wspr"]["recording"],10); t("a slot is recorded",w is not None)
w=waitfor(lambda: R()["wspr"]["spots"],150); S=R()["wspr"]["spots"]
t("... and decoded: K1ABC FN42 37 dBm",w is not None and S and S[0]["call"]=="K1ABC" and S[0]["grid"]=="FN42" and S[0]["dbm"]==37,S[:1])
t("... about 1500 Hz up the audio",S and abs(S[0]["mhz"]*1e6-14095600-1500)<5,S[:1])
t("... band named",S and S[0]["band"]=="20 m")
t("... kept on the Pi",os.path.exists("wspr.json") and json.load(open("wspr.json"))["spots"][0]["call"]=="K1ABC")
t("... the recording removed after decoding",not [f for f in os.listdir("wspr-run") if f.endswith(".wav")] if os.path.isdir("wspr-run") else True)
t("bad band refused (ignored)",rx(op="set",wspr_khz=14000.0)[0]==200 and R()["wspr_khz"]==14095.6)
rx(op="wspr_clear"); t("clear",R()["wspr"]["spots"]==[])
r=req(A,"/api/ptt",{"on":True,"start":True}); time.sleep(.3); t("nothing transmitted in this mode",not st(A)["keyed"]); req(A,"/api/ptt",{"on":False})
cmd(a="mode",mode="USB"); time.sleep(.5)
log=open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read(); t("no tracebacks",log.count("Traceback")==0)
print(f"{ok} passed, {bad} failed")
