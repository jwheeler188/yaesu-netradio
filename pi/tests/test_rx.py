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
def cat(ip, c):
    s=socket.create_connection(("127.0.0.1",14633),3,source_address=(ip,0)); s.sendall(c.encode()+b"\n"); time.sleep(.4); r=s.recv(999).decode(); s.close(); return r.strip()
r=cat("127.0.0.1","F 8502000"); time.sleep(.5)
t("a program on the Pi tuning (CAT) leaves receive mode on",R()["on"] and "RPRT 0" in r,(r,R()["on"]))
r=cat("127.0.0.3","F 7074000"); time.sleep(.5)
t("a program on another computer tuning (WSJT-X) takes the radio out of receive mode",not R()["on"] and raw("f")=="7074000",(r,R()["on"],raw("f")))
r=cmd(a="mode",mode="DRX"); time.sleep(.8)
t("... and receive mode back on: the dial back on New Orleans",R()["on"] and raw("f")=="8502000",(r,raw("f")))

# weather fax: start tone, phasing, a chart, stop tone
CHW=400; chart=[bytes(255 if (xx//40)%2 else 0 for xx in range(CHW)) if y<20 else bytes(xx*255//CHW for xx in range(CHW)) for y in range(40)]   # (W is the web port)
play(X.fax_encode(chart))
w=waitfor(lambda: R()["fax"]["state"]=="image",30); t("start tone and phasing heard, chart coming in",w is not None,R()["fax"])
waitfor(lambda: R()["fax"]["lines"]>=2,10); t("... the chart so far as PNG",w is not None and req(A,"/wefax/live.png")[0]==200)
w=waitfor(lambda: R()["charts"],60); C=R()["charts"]
t("... the chart kept when the stop tone comes",w is not None and C and "New Orleans" in C[0]["station"],C[:1])
if C: t("... the chart itself",req(A,"/wefax/"+C[0]["name"])[0]==200)
import struct as _st
def pngwh(f): d=open(f,"rb").read(24); return _st.unpack(">II",d[16:24])
if C:
    n=C[0]["name"]; lw,lh=pngwh("wefax/"+n); ow,oh=pngwh("wefax/original/"+n)
    t("... kept turned a quarter left (NOAA sends them sideways) and labelled, and as received in original/",ow==1809 and lw==oh>=20 and lh>1809 and req(A,"/wefax/original/"+n)[0]==200,(n,lw,lh,ow,oh))
    import zlib as _z
    def pngrows(f):
        d=open(f,"rb").read(); w,h=_st.unpack(">II",d[16:24]); i=8; idat=b""
        while i<len(d):
            L=_st.unpack(">I",d[i:i+4])[0]; tp=d[i+4:i+8]; idat+=d[i+8:i+8+L] if tp==b"IDAT" else b""; i+=12+L
        raw=_z.decompress(idat); return [raw[y*(w+1)+1:(y+1)*(w+1)] for y in range(h)]
    O=pngrows("wefax/original/"+n); T=pngrows("wefax/"+n)
    t("... the turned chart is the one received, turned left (its last column on top)",T[-1]==bytes(r[0] for r in O) and T[-1809]==bytes(r[1808] for r in O))
    x=R(); t("the turns are in the state: NOAA stations turned left",x.get("fax_turns",{}).get("Boston NMF")==270 and x["fax_turns"].get("New Orleans NMG")==270,x.get("fax_turns"))
    r=req(A,"/api/rx",{"op":"fax_turn","station":"New Orleans NMG","deg":0}); nope=req(A,"/api/rx",{"op":"fax_turn","station":"Nowhere","deg":0})[0]
    t("a station's turn changed from the panel (and a bad one refused)",r[0]==200 and R()["fax_turns"]["New Orleans NMG"]==0 and nope!=200,(r,nope))
    n0=len(R()["charts"]); play(X.fax_encode(chart)); waitfor(lambda: len(R()["charts"])>n0,90); n2=R()["charts"][0]["name"]
    t("... the next chart is saved as received (not turned)",n2!=n and pngwh("wefax/"+n2)[0]==1809,(n2,pngwh("wefax/"+n2)))
    req(A,"/api/rx",{"op":"fax_turn","station":"New Orleans NMG","deg":270})
    t("... back to the default: nothing kept for it",R()["fax_turns"]["New Orleans NMG"]==270 and "New Orleans NMG" not in R().get("fax_turn",{}),R().get("fax_turn"))
    t("... named by when it started and the station (a start tone: 'tone')",n.startswith(time.strftime("%Y%m%d",time.gmtime())) and "-New-Orleans-NMG" in n and "chart" in C[0],C[0])
if C:
    L=[json.loads(l) for l in open("fax-log.jsonl")]; e=L[-1] if L else {}
    t("... in the reception log: station, frequency, how it started, how clean",e.get("k")=="chart" and e.get("station")=="New Orleans NMG" and e.get("how")=="tone" and isinstance(e.get("clean"),int) and e.get("lines",0)>=20,e)
    j=req(A,"/api/faxlog?days=7")[1]; r0=[r for r in j.get("rows",[]) if r["station"]=="New Orleans NMG"]
    t("... and in the summary by station, frequency and hour",j.get("days")==7 and r0 and r0[0]["charts"]>=1 and r0[0]["hour"]==time.gmtime(e["t"]).tm_hour,j)
t("no files outside original/ either",req(A,"/wefax/original/..%2F..%2Fsettings.json")[0]==404)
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

# weather fax decoding, offline (no bridge): NOAA's phasing (black lines, a white pulse), charts back to back with their tones
# lost in noise, a chart joined part way through
import random
def chart(n,mark):
    # 200 px wide: a black frame line at the left edge (px 0-5), white, a black bar whose height says which chart it is
    return [bytes([0]*6+[255]*90+([0]*20 if (y//10)%mark==0 else [255]*20)+[255]*84) for y in range(n)]
def noisy(x,sd,seed=1):
    r=random.Random(seed); return [v+r.gauss(0,sd) for v in x]
def run(sig, start_now=False):
    got=[]; f=X.FaxRx(on_done=lambda rx: got.append((list(rx.rows),rx.why)))
    if start_now: f.start_now()
    for i in range(0,len(sig),2400): f.feed(sig[i:i+2400])
    f.stop("end"); return got
def frame_at(rows):
    # where the left frame line is: the darkest 2 % window on average over the chart, as a share of the width
    W=X.FAX_W; prof=[sum(r[i] for r in rows) for i in range(W)]; w=W//50
    return min(range(W),key=lambda i: sum(prof[(i+k)%W] for k in range(w)))/W

c1=chart(120,2); c2=chart(120,3)
# 1. NOAA phasing (black, white pulse) after a start tone: the chart lined up
g=run(X.fax_encode(c1,noaa=True))
fa=frame_at(g[0][0]) if g else None
t("NOAA phasing after the start tone: chart lined up (frame at the left edge)",g and (fa<0.03 or fa>0.99),(len(g),fa))
# 2. two charts back to back, the first's stop tone and the second's start tone lost, in noise
sig=noisy(X.fax_encode(c1,noaa=True,stop=False)+X.fax_encode(c2,noaa=True,start=False),0.9)
g=run(sig)
t("two charts, tones lost in noise: saved as two",len(g)==2,[(len(r),w) for r,w in g])
if len(g)==2:
    fb=frame_at(g[1][0]); t("... the second lined up by its phasing",fb<0.03 or fb>0.99,fb)
    t("... the first ended by the next chart",g[0][1]=="next chart",g[0][1])
# 3. joined part way through a chart (Start now, no phasing heard), then the next chart's phasing: split and lined up
s1=X.fax_encode(c1,noaa=True,stop=False); half=s1[len(s1)//2+1234:]
g=run(noisy(half+X.fax_encode(c2,noaa=True,start=False),0.6,2),start_now=True)
t("joined part way: the rest saved, then the next chart",len(g)==2,[(len(r),w) for r,w in g])
if len(g)==2: fc=frame_at(g[1][0]); t("... the next chart lined up",fc<0.03 or fc>0.99,fc)
# 4. a stop tone that noise breaks up still ends the chart
g=run(noisy(X.fax_encode(c1,noaa=True),1.2,3))
t("a stop tone in heavy noise still ends the chart",g and g[0][1]=="stop tone",[w for r,w in g])
# 5. the old kind of phasing (white, black pulse) still works from the start tone
g=run(X.fax_encode(c1)); fd=frame_at(g[0][0]) if g else None
t("white phasing with a black pulse still lines up",g and (fd<0.03 or fd>0.99),fd)

# 5b. a start tone that fades in and out (5 of every 12 quarter-seconds there, the rest noise), strong when it is there: started
#     on it; weak readings 5 times in 12 (noise) don't start anything
def fade(sig,seed=4):
    r=random.Random(seed); out=list(sig)
    for q in range(20):                                   # the 5 s start tone: 20 quarter-seconds of 3000 samples
        if q%12>=5: out[q*3000:(q+1)*3000]=[r.gauss(0,1.0) for _ in range(3000)]
    return out
hw=[]; f=X.FaxRx(on_done=lambda rx: hw.append((rx.how,len(rx.rows)))); sig=fade(X.fax_encode(c1,noaa=True))
for i in range(0,len(sig),2400): f.feed(sig[i:i+2400])
f.stop("end"); fe=frame_at(f.rows) if f.rows else None
t("a fading start tone (5 of 12, strong): the chart started on it",hw and hw[0][0]=="tone" and hw[0][1]>=100,(hw,f.tone_words()))
f=X.FaxRx(); h=[]; seen=[f._tone_seen(h,v,True) for v in [0.2,0.02,0.3,0.25,0.01,0.2,0.02,0.18]]
t("... 5 weak readings in 12 don't start a chart; one strong one with them does",not any(seen) and f._tone_seen(h,0.6,True),seen)
h=[0.2]*4; t("... mid-chart (the next chart's start) still needs 8 of 12",not f._tone_seen(h,0.9,False))
# 6. a sound card clock 80 ppm off, in noise: the phasing measures it, and one noisy phasing can't move it far
def stretch(sig, ppm):
    f=1+ppm*1e-6; return [sig[int(i/f)] for i in range(int(len(sig)*f))]     # a sound card running ppm fast (nearest sample)
def run2(sig, ppm=0.0):
    got=[]; f=X.FaxRx(on_done=lambda rx: got.append((list(rx.rows),rx.why,rx.ppm)), ppm=ppm)
    for i in range(0,len(sig),2400): f.feed(sig[i:i+2400])
    f.stop("end"); return got
c3=chart(30,2)
g=run2(noisy(stretch(X.fax_encode(c3,noaa=True),80),0.7,4))
t("a clock 80 ppm off: measured from the phasing",g and abs(g[0][2]-80)<30,[round(p) for _,_,p in g])
if g: fe=frame_at(g[0][0]); t("... and the chart straight (lined up)",fe<0.03 or fe>0.99,fe)
g=run2(noisy(stretch(X.fax_encode(c3,noaa=True),600),0.7,5),ppm=-150)
t("a phasing far from the last correction moves it at most 100 ppm",g and -251<=g[0][2]<=-49,[round(p) for _,_,p in g])
# chart names from the timetables (ft897_faxtimes) and the label strip (ft897_faxlabel)
import calendar, ft897_faxtimes as FT, ft897_faxlabel as FL
TT="""TRANS TIME  CONTENTS OF TRANSMISSION                RPM/IOC   VALID MAP
0230/1400  TEST PATTERN                             120/576
0325/1525  SURFACE ANALYSIS (PART 1 NE ATLANTIC)    120/576   00/12   2
0338/1538  SURFACE ANALYSIS (PART 2 NW ATLANTIC)    120/576   00/12   3
0402/1723  (REBROADCAST OF 0325/1525 NE ATLANTIC)   120/576   00/12   2
----/1810  24HR SURFACE FORECAST                    120/576   1200    8
0845/1955  48HR SURFACE FORECAST                    120/576   00/12   4
"""
P=FT.parse(TT); D=dict(P)
t("timetable read: both times of a line, '----' skipped",D.get(205)=="SURFACE ANALYSIS (PART 1 NE ATLANTIC)" and D.get(925) and 1090 in D and len(P)==11,P)
t("... a rebroadcast named after the chart it repeats",D.get(242)=="SURFACE ANALYSIS (PART 1 NE ATLANTIC) (rebroadcast)",D.get(242))
ts=lambda h,m,s=0: calendar.timegm((2026,12,2,h,m,s))
X=FT.FaxTimes("fax-times-test.json")
t("chart on its start tone: the nearest in the timetable",X.chart("Boston NMF",ts(3,25,4),True)=="SURFACE ANALYSIS (PART 1 NE ATLANTIC)")
t("... joined partway through: the one before",X.chart("Boston NMF",ts(3,31),False)=="SURFACE ANALYSIS (PART 1 NE ATLANTIC)")
t("... nothing near: no name",X.chart("Boston NMF",ts(12,0),True)=="")
t("... across midnight",X.chart("New Orleans NMG",ts(23,59,50),True)=="TEST PATTERN")
n=X.refresh(lambda u: TT if "marsh" in u else "not a timetable")
t("refresh: a good download is used, a bad one keeps the old timetable",n==1 and dict(X.t["Boston NMF"])==D and len(X.t["New Orleans NMG"])>20 and "New Orleans" in X.err,(n,X.err))
Y=FT.FaxTimes("fax-times-test.json"); t("... and kept for next time",dict(Y.t["Boston NMF"])==D)
os.remove("fax-times-test.json")
import ft897_rx as _RX
q=[bytes([y*10+x for x in range(3)]) for y in range(2)]
t("fax_turn: a quarter left, right, upside down, and as it is",_RX.fax_turn(q,3,270)==([b"\x02\x0c",b"\x01\x0b",b"\x00\n"],2) and _RX.fax_turn(q,3,90)==([b"\n\x00",b"\x0b\x01",b"\x0c\x02"],2)
  and _RX.fax_turn(q,3,180)==([b"\x0c\x0b\n",b"\x02\x01\x00"],3) and _RX.fax_turn(q,3,0)==(q,3))
R2=FL.label([bytes(1809)]*10,["Boston NMF - Surface Analysis","2026-12-02 03:25 UTC"],1809)
t("label strip: on top, full width, white text on black",len(R2)>10+40 and all(len(r)==1809 for r in R2) and 255 in R2[20] and R2[-1]==bytes(1809),len(R2))
# a chart whose stop tone was lost runs on in noise: the noise (and the stop tone's black band) cut off the bottom
import ft897_rx as RXM
rr=random.Random(7); W=1809
def line(y): return bytes(0 if (x%150<3 or (y%40<2) or (y%25==0 and x%7<3)) else 255 for x in range(W))   # grid, text-ish dots
def nz(): return bytes(max(0,min(255,int(rr.gauss(93,37)))) for _ in range(W))
ch=[line(y) for y in range(300)]
t("trim: a clean chart is kept whole",RXM.fax_trim(ch)==300,RXM.fax_trim(ch))
tail=ch+[bytes([0,255]*(W//2)+[0])]*8+[bytes(W)]*20+[nz() for _ in range(200)]
t("... noise after a lost stop tone cut off, with the stop tone's band",RXM.fax_trim(tail)==300,RXM.fax_trim(tail))
t("... a short bit of noise left alone",RXM.fax_trim(ch+[nz() for _ in range(20)])==320)
allnz=[nz() for _ in range(300)]; t("... a chart that's noise all the way down kept as it is",RXM.fax_trim(allnz)==300)

# the reception log on its own: grouping, a damaged line skipped, the days limit, trimmed to the newest lines
import ft897_faxlog as FLG
if os.path.exists("fl-test.jsonl"): os.remove("fl-test.jsonl")
G=FLG.FaxLog("fl-test.jsonl"); T0=calendar.timegm((2026,12,2,8,5,0))
for c in (82,78,5): G.add({"k":"chart","t":T0,"station":"Boston NMF","khz":6340.5,"clean":c,"s":7})
G.add({"k":"chart","t":T0+600,"station":"Boston NMF","khz":9110.0,"clean":4,"s":None})
G.add({"k":"run","t":T0,"end":T0+3600,"station":"Boston NMF","khz":6340.5,"name":"night","charts":3,"tone":0.9})
G.add({"k":"run","t":T0+86400*40,"end":T0+86400*40+60,"station":"Boston NMF","khz":9110.0,"name":"day","charts":0,"tone":0.02})
open("fl-test.jsonl","a").write('{"k":"chart","t":12\n')
S_=G.summary(30,now=T0+3600); a=[r for r in S_ if r["khz"]==6340.5]
t("reception log: grouped by station, frequency and hour, best first",a and a[0]["charts"]==3 and a[0]["good"]==2 and a[0]["clean"]==55 and a[0]["best"]==82 and a[0]["s"]==7 and a[0]["runs"]==1 and a[0]["empty"]==0 and S_[0]["khz"]==6340.5 and a[0]["hour"]==8,S_)
t("... a damaged line skipped, the days limit kept to",len(G.entries())==6 and len(S_)==2,(len(G.entries()),S_))
t("... an empty run counted",[r for r in G.summary(400,now=T0+86400*41) if r["khz"]==9110.0][0]["empty"]==1)
Rc=G.record("Boston NMF",8,30,now=T0+3600)
t("... a frequency's record round an hour: charts by clean %, an empty run a 0",Rc.get(6340.5)==(55,3) and Rc.get(9110.0)==(2,2),Rc)
n0=G.record("Boston NMF",9,30,now=T0+3600)[9110.0][1]
G.add({"k":"run","t":T0+3600,"end":T0+3600+5400,"station":"Boston NMF","khz":9110.0,"name":"day","charts":0,"tone":0.02})
Rc=G.record("Boston NMF",9,30,now=T0+7200)
t("... an empty run counts once for each hour it covered (09 and 10 UTC are near 09)",Rc[9110.0][1]==n0+2,(n0,Rc))
FLG.KEEP=20
for i in range(200): G.add({"k":"run","t":T0+i,"end":T0+i,"station":"Kodiak NOJ","khz":4298.0,"name":"x","charts":0,"tone":0})
t("... trimmed to the newest lines now and then",len(G.entries())<=200 and G.entries()[-1]["t"]==T0+199,len(G.entries()))
os.remove("fl-test.jsonl"); FLG.KEEP=5000

print(f"{ok} passed, {bad} failed")
