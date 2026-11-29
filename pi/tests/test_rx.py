src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# Receive only (mode DRX): weather fax, NAVTEX, WWV clock. Run by run_all.sh with FT897_RX_FILE (what the "radio" hears).
import array, math, datetime
sys.path.insert(0, "."); import ft897_rx as X
A="127.0.0.2"; RXF=os.environ.get("FT897_RX_FILE","rx.raw")
def cmd(**j): return req(A,"/api/cmd",j)
def rx(**j): return req(A,"/api/rx",j)
def R(): return st(A)["rx"]
def raw(c):
    s=socket.create_connection(("127.0.0.1",14635),3); s.sendall(c.encode()+b"\n"); time.sleep(.15); r=s.recv(999).decode(); s.close(); return r.strip()
def waitfor(fn, sec):
    t0=time.time()
    while time.time()-t0<sec:
        if fn(): return time.time()-t0
        time.sleep(.5)
    return None
def play(x12):
    """12 kHz floats (-1..1) -> the 48 kHz file the dummy radio plays, written all at once."""
    a=array.array("h");
    for v in x12: s=int(9000*v); a.extend((s,s,s,s))
    open(RXF+".tmp","wb").write(bytes(48000)+a.tobytes()+bytes(96000)); os.replace(RXF+".tmp",RXF)

keep([A])
cmd(a="freq",hz=7100000); cmd(a="mode",mode="USB"); time.sleep(.6)
r=cmd(a="mode",mode="DRX"); time.sleep(.8); x=st(A)
t("Receive mode on: weather fax, the dial 1.9 kHz below New Orleans 8503.9",r[0]==200 and x["rig"]["mode"]=="DRX" and raw("f")=="8502000" and x["rx"]["kind"]=="fax",(r,x["rig"],raw("f")))
r=req(A,"/api/ptt",{"on":True,"start":True}); time.sleep(.5)
t("no transmitting in this mode",r[0]!=200 or not st(A)["keyed"],r); req(A,"/api/ptt",{"on":False})
t("... and nothing keyed",not st(A)["keyed"])

# weather fax: start tone, phasing, a chart, stop tone
CHW=400; chart=[bytes(255 if (xx//40)%2 else 0 for xx in range(CHW)) if y<20 else bytes(xx*255//CHW for xx in range(CHW)) for y in range(40)]   # (W is the web port)
play(X.fax_encode(chart))
w=waitfor(lambda: R()["fax"]["state"]=="image",30); t("start tone and phasing heard, chart coming in",w is not None,R()["fax"])
waitfor(lambda: R()["fax"]["lines"]>=2,10); t("... the chart so far as PNG",w is not None and req(A,"/wefax/live.png")[0]==200)
w=waitfor(lambda: R()["charts"],60); C=R()["charts"]
t("... the chart kept when the stop tone comes",w is not None and C and "New Orleans" in C[0]["station"],C[:1])
if C: t("... the chart itself",req(A,"/wefax/"+C[0]["name"])[0]==200)
t("no files outside the gallery",req(A,"/wefax/..%2Fsettings.json")[0]==404)
r=rx(op="set",fax_ppm=-135); t("clock correction setting",r[0]==200 and R()["fax"]["ppm"]==-135)
r=rx(op="fax_start"); time.sleep(1); t("Start now begins a chart at once",R()["fax"]["state"]=="image")
rx(op="fax_stop"); time.sleep(1); t("Stop",R()["fax"]["state"]=="wait")

# NAVTEX
r=rx(op="set",kind="navtex",nav_khz=518.0); time.sleep(.8)
t("NAVTEX: dial 517.0 kHz (the signal at 1000 Hz)",r[0]==200 and raw("f")=="517000" and R()["kind"]=="navtex",(r,raw("f")))
msg="ZCZC GA42\nNEW ORLEANS NAVTEX TEST\nGULF OF MEXICO BUOY 42001 ADRIFT.\nNNNN\n"
play(X.nav_encode(msg,1000.0))
w=waitfor(lambda: R()["nav"]["msgs"],40); M=R()["nav"]["msgs"]
t("... the message received, with its id",w is not None and M and M[0]["id"]=="GA42" and "BUOY 42001 ADRIFT" in M[0]["text"],M[:1])
t("... kept across a restart of the page",json.load(open("navtex.json"))["msgs"][0]["id"]=="GA42" if os.path.exists("navtex.json") else False)

# WWV clock: three minutes of a made-up WWV signal carrying a known time
r=rx(op="set",kind="clock",wwv_khz=10000); time.sleep(.8)
t("Clock: dial 9.999 MHz (WWV's carrier at 1000 Hz)",r[0]==200 and raw("f")=="9999000",raw("f"))
def wwv(minute0, hour, doy, year, n):
    out=[]; ph=0.0
    for k in range(n):
        mi=minute0+k; bits={}
        def put(v, pos):
            for p,w in pos: bits[p]=1 if v & w else 0
        u=mi%10; tn=mi//10; put(u,[(10,1),(11,2),(12,4),(13,8)]); put(tn,[(15,1),(16,2),(17,4)])
        put(hour%10,[(20,1),(21,2),(22,4),(23,8)]); put(hour//10,[(25,1),(26,2)])
        put(doy%10,[(30,1),(31,2),(32,4),(33,8)]); put(doy//10%10,[(35,1),(36,2),(37,4),(38,8)]); put(doy//100,[(40,1),(41,2)])
        put(year%10,[(4,1),(5,2),(6,4),(7,8)]); put(year//10%10,[(51,1),(52,2),(53,4),(54,8)])
        for sec in range(60):
            end=0 if sec==0 else 0.8 if sec in (9,19,29,39,49,59) else 0.5 if bits.get(sec) else 0.2
            for i in range(12000):
                tt=i/12000; on=0.03<=tt<end; m=1+(0.5 if on else 0.09)*math.sin(2*math.pi*100*(sec+tt))
                ph+=2*math.pi*1000/12000; out.append(0.5*m*math.sin(ph))
    return out
play(wwv(41,13,333,26,4))
w=waitfor(lambda: (R().get("clock") or {}).get("time"),250); c=(R().get("clock") or {}).get("time")
t("... the time decoded from the time code (13:4x UTC, day 333, 2026)",c and c["hour"]==13 and 41<=c["minute"]<=44 and c["doy"]==333 and c["year"]==2026,c)

# (scheduled charts: test_sched)
# propagation: VOACAP for every fax station (only where voacapl is installed)
import shutil
if shutil.which("voacapl") or os.path.exists("/usr/local/bin/voacapl"):
    req(A,"/api/winlink",{"op":"set","locator":"FN31pr"})
    w=waitfor(lambda: (R().get("prop") or {}).get("ok"),20); P=R().get("prop") or {}
    t("VOACAP prediction for every fax station, this hour",w is not None and set(P.get("st",{}))==set(n for n,_ in X.FAX_STATIONS) and P["ssn"]>0,P.get("err"))
    nmg=P.get("st",{}).get("New Orleans NMG",{})
    t("... each frequency: reliability %, SNR, on the air now",len(nmg)==4 and all(0<=v[0]<=100 and isinstance(v[2],bool) for v in nmg.values()),nmg)
    hr=datetime.datetime.now(datetime.timezone.utc).hour
    t("... 17146.4 kHz shown off the air outside 12:00-20:45 UTC",nmg.get("17146.4",[0,0,None])[2]==(12<=hr<=20),nmg.get("17146.4"))
else: print("(VOACAP not installed: prediction checks skipped)")
r=cmd(a="mode",mode="USB"); time.sleep(.8); t("another mode leaves Receive",not R()["on"])
log=open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read(); t("no tracebacks",log.count("Traceback")==0)
print(f"{ok} passed, {bad} failed")
