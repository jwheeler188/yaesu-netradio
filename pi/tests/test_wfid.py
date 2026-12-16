src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# Waterfall ID: text on the waterfall, then always the call sign in CW. Run by run_all.sh with FT897_TX_RAW (what goes to the
# radio). What went out is read back here: the picture row by row (the tone of each column), then the CW ID by ear.
import array, math, struct
sys.path.insert(0, "."); import ft897_wfid as WFM
from ft897_lsb import Invert
A="127.0.0.2"; RAW=os.environ.get("FT897_TX_RAW","tx.raw")
def cmd(**j): return req(A,"/api/cmd",j)
def wf(**j): return req(A,"/api/wfid",j)
def WF(): return st(A)["wf"]
def mark(): return os.path.getsize(RAW) if os.path.exists(RAW) else 0
def waitfor(fn, sec):
    t0=time.time()
    while time.time()-t0<sec:
        if fn(): return time.time()-t0
        time.sleep(.1)
    return None
def goertzel(x, f, rate=48000):
    w=2*math.pi*f/rate; c=2*math.cos(w); s1=s2=0.0
    for v in x: s0=v+c*s1-s2; s2=s1; s1=s0
    return s1*s1+s2*s2-c*s1*s2
def sent(p0):
    d=open(RAW,"rb").read()[p0:]; return array.array("h",d[:len(d)//2*2])
def read_picture(x, lines, height="normal", band=(WFM.F_LO,WFM.F_HI)):
    """The bitmap read back from the audio: rows top to bottom, 1 where the column's tone is there."""
    rows=WFM.bitmap(lines); cols=2*len(rows[0]); n=int(48000*WFM.HEIGHTS[height])
    s0=next(i for i,v in enumerate(x) if v)                                   # the first row starts here (its ramp up)
    got=[]
    for k in range(len(rows)):                                                # sent bottom row first
        if band!=(WFM.F_LO,WFM.F_HI):                                         # narrow: the columns are 24 Hz apart, so the whole row, windowed as a waterfall does
            seg=[v*(0.5-0.5*math.cos(2*math.pi*i/n)) for i,v in enumerate(x[s0+k*n:s0+(k+1)*n])]
            fr=[band[0]+(band[1]-band[0])*i/(cols-1) for i in range(cols)]; e=[goertzel(seg,fr[2*c])+goertzel(seg,fr[2*c+1]) for c in range(len(rows[0]))]
            top=max(max(e),1e-9); got.append([1 if v>top*0.15 else 0 for v in e]); continue
        seg=x[s0+k*n+n//5:s0+(k+1)*n-n//5]
        e=[goertzel(seg,band[0]+(band[1]-band[0])*(2*c)/(cols-1)) for c in range(len(rows[0]))]
        top=max(max(e),1e-9); got.append([1 if v>top*0.05 else 0 for v in e])
    return got[::-1], rows
def read_cw(x, start, hz=WFM.CW_HZ):
    """The CW after the picture, by its tone's level in 5 ms steps."""
    blk=240; on=[]
    for i in range(start,len(x)-blk,blk): on.append(goertzel(x[i:i+blk],hz))
    top=max(on); key=[v>top*0.1 for v in on]; runs=[]; cur=key[0]; n=0
    for k in key:
        if k==cur: n+=1
        else: runs.append((cur,n)); cur=k; n=1
    runs.append((cur,n))
    dit=min(r for k_,r in runs if k_)                                          # 5 ms steps
    rev={v:k_ for k_,v in WFM.MORSE.items()}; out=""; sym=""
    for k_,r in runs[1:] if not runs[0][0] else runs:
        if k_: sym+="." if r<2*dit else "-"
        elif r>=2*dit:
            out+=rev.get(sym,"?"); sym=""
            if r>=5*dit: out+=" "
    if sym: out+=rev.get(sym,"?")
    return out.strip(), dit*5

keep([A])
cmd(a="freq",hz=14236000); cmd(a="mode",mode="USB"); time.sleep(.6)
t("off in USB (no audio to the air): send refused, and why",wf(op="send",text="TEST")[0]==409 and "DIG" in WF()["why"],WF()["why"])
cmd(a="mode",mode="PKTUSB"); time.sleep(.6)
t("no call sign known: refused (it always ends with the CW ID)",wf(op="send",text="TEST")[0]==409 and "call sign" in WF()["why"],WF()["why"])
req(A,"/api/packet",{"op":"set","call":"n0call"}); time.sleep(.3)
t("voice in DIG with a call sign: ready",WF()["why"]=="" and WF()["call"]=="N0CALL",WF())
t("... starting texts, {CALL} in them",WF()["presets"][:2]==["{CALL}","CQ\n{CALL}"],WF()["presets"])

# the text checked
for txt_,why_ in (("A\nB\nC\nD","3 lines"),("ABCDEFGHIJKLM","12 char"),("CQ CQ CQ CQ CQ CQ CQ CQ CQ CQ CQ CQ CQ","too long"),("HELLO@","can't be drawn"),("","no text")):
    r=wf(op="send",text=txt_); t(f"refused: {why_}",r[0]==409 and why_ in str(r[1]),r)
t("a long line is broken between words",WFM.lines_of("{CALL} cq cq cq","W5PL")==(["W5PL CQ CQ","CQ"],""),WFM.lines_of("{CALL} cq cq cq","W5PL"))
t("... one that fits is left alone",WFM.lines_of("{CALL} CQ  CQ","W5PL")==(["W5PL CQ  CQ"],""),WFM.lines_of("{CALL} CQ  CQ","W5PL"))
t("... its preview shows",req(A,"/api/wfid/preview.png?text=%7BCALL%7D%20CQ%20CQ%20CQ")[0]==200)
r=req(A,"/api/wfid/preview.png?text=CQ%0A%7BCALL%7D"); t("preview picture",r[0]==200,r[0])
t("... a bad text: no picture",req(A,"/api/wfid/preview.png?text=%40")[0]==400)

# send: the picture, then the CW ID
p0=mark(); r=wf(op="send",text="cq\n{CALL}")
t("sent: keyed, with its length",r[0]==200 and 6<r[1].get("seconds",0)<12 and st(A)["keyed"],r)
t("... a second one refused meanwhile",wf(op="send",text="X")[0]==409)
w=waitfor(lambda: WF()["sending"] and WF()["part"]=="cw",15); t("... then the CW ID",w is not None,WF())
w=waitfor(lambda: not st(A)["keyed"],20); t("... then let go",w is not None)
time.sleep(.5); x=sent(p0)
got,rows=read_picture(x,["CQ","N0CALL"])
bad_=sum(1 for a_,b_ in zip(got,rows) for p,q in zip(a_,b_) if p!=q); tot=sum(len(r_) for r_ in rows)
t("what went out draws the text on a waterfall (read back column by column)",bad_<=tot*0.02,f"{bad_} of {tot} pixels wrong")
pic_end=next(i for i,v in enumerate(x) if v)+int(48000*WFM.HEIGHTS["normal"])*len(rows)
cw_,dit=read_cw(x,pic_end)
t("... and the CW ID after it: DE and the call sign, at 20 WPM",cw_=="DE N0CALL" and 50<=dit<=70,(cw_,dit))
pk=max(map(abs,x)); t("... at the level set (-10 dBFS)",9000<pk<11500,pk)
log_=open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read()
t("... logged, CW ID included","waterfall ID sent, CW ID DE N0CALL included" in log_)

# Stop: the rest of the picture skipped, never the CW ID
p0=mark(); wf(op="send",text="{CALL}\nTEST\nTEST"); time.sleep(1.0); wf(op="stop")
w=waitfor(lambda: not st(A)["keyed"],20); time.sleep(.5); x=sent(p0)
s0=next(i for i,v in enumerate(x) if v); cw_,_=read_cw(x,s0+int(48000*1.0))
t("Stop: the picture cut short, the CW ID still sent",w is not None and cw_.endswith("DE N0CALL") and len(x)/48000<9,(cw_,len(x)/48000))

# presets: saved, not twice, deleted; kept in wfid.json
r=wf(op="preset_save",text="QRZ?\n{CALL}"); t("a text saved",r[0]==200 and "QRZ?\n{CALL}" in WF()["presets"],r)
n=len(WF()["presets"]); wf(op="preset_save",text="QRZ?\n{CALL}"); t("... not twice",len(WF()["presets"])==n)
t("... a text that can't be drawn not saved",wf(op="preset_save",text="A@B")[0]==409)
x_=json.load(open("wfid.json")); t("... kept on the Pi","QRZ?\n{CALL}" in x_["presets"],x_)
r=wf(op="preset_delete",text="QRZ?\n{CALL}"); t("... deleted",r[0]==200 and "QRZ?\n{CALL}" not in WF()["presets"])
r=wf(op="set",height="tall",level=-12,text="73\n{CALL}"); time.sleep(.6)
t("height, level and text kept",WF()["height"]=="tall" and WF()["level"]==-12 and WF()["text"]=="73\n{CALL}",WF())

# LSB voice: the audio turned over, so on the air it is the same picture and the same CW
cmd(a="freq",hz=7177000); cmd(a="mode",mode="DLSB"); time.sleep(.8)
t("LSB voice: ready",WF()["why"]=="",WF()["why"])
p0=mark(); r=wf(op="send",text="LSB"); w=waitfor(lambda: not st(A)["keyed"],20); time.sleep(.5)
x=array.array("h",Invert().process(sent(p0).tobytes()))          # (what an LSB receiver hears, the dial 3 kHz below)
got,rows=read_picture(x,["LSB"],"tall")
bad_=sum(1 for a_,b_ in zip(got,rows) for p,q in zip(a_,b_) if p!=q); tot=sum(len(r_) for r_ in rows)
t("... the picture right way round in LSB",r[0]==200 and bad_<=tot*0.03,f"{bad_} of {tot} wrong")

# the CW keyer, PSK31 / RTTY (around the signal, as wide as the text needs) and FM
def spread(x, lo, hi):
    """The share of the picture's power inside lo-hi Hz."""
    n=4800; s0=next(i for i,v in enumerate(x) if v)+2000; e={f:0.0 for f in range(200,2900,10)}
    for k in range(4):
        seg=x[s0+k*n:s0+(k+1)*n]
        for f in e: e[f]+=goertzel(seg,f)
    return sum(v for f,v in e.items() if lo-40<=f<=hi+40)/max(sum(e.values()),1)
wf(op="set",height="normal",level=-10)
req(A,"/api/cw",{"op":"set","pitch":700}); req(A,"/api/kb",{"op":"set","mode":"psk31","f":1200,"afc":False})
adv0=st(A)["drive_advice"]
for md,name,hz,c in (("DCW","CW keyer",7030000,700),("DKB","PSK31",7070000,1200),("FM","FM",146520000,None)):
    cmd(a="freq",hz=hz); r=cmd(a="mode",mode=md); time.sleep(1); wf(op="set",text="TEST"); time.sleep(.6); w_=WF()
    b=WFM.band(["TEST"],c); t(f"{name}: ready",r[0]==200 and w_["why"]=="" and w_["band"]==([round(v) for v in b] if c else None),(r,w_))
    if c: t("... only as wide as the text needs, around the signal",abs((b[0]+b[1])/2-c)<1 and b[1]-b[0]<600,b)
    p0=mark(); r=wf(op="send",text="TEST"); w=waitfor(lambda: not st(A)["keyed"],20); time.sleep(.5); x=sent(p0)
    got,rows=read_picture(x,["TEST"],"normal",b); bad_=sum(1 for a_,b_ in zip(got,rows) for p,q in zip(a_,b_) if p!=q); tot=sum(len(r_) for r_ in rows)
    t("... the picture goes out there",r[0]==200 and w is not None and bad_<=tot*0.03,(r,f"{bad_} of {tot} wrong"))
    t("... and nowhere else",spread(x,*b)>0.95,spread(x,*b))
    pe=next(i for i,v in enumerate(x) if v)+int(48000*WFM.HEIGHTS["normal"])*len(rows); cw_,_=read_cw(x,pe,c or WFM.CW_HZ)
    t("... then the CW ID, on the signal's own frequency",cw_=="DE N0CALL",cw_)
    t("... the mode still on afterwards",st(A)["rig"]["mode"]==md,st(A)["rig"]["mode"])
t("the modes' drive advice is untouched by it",st(A)["drive_advice"]==adv0,st(A)["drive_advice"])
cmd(a="freq",hz=7030000); cmd(a="mode",mode="DCW"); time.sleep(1); req(A,"/api/cw",{"op":"text","text":"TEST TEST"}); time.sleep(.1)
t("CW text on its way: the waterfall text waits",wf(op="send",text="TEST")[0]==409); req(A,"/api/cw",{"op":"stop"}); waitfor(lambda: not st(A)["keyed"],10)
t("near the edge the picture stays inside the filter",WFM.band(["W5PL CQ CQ"],400)[0]==300 and WFM.band(["W5PL CQ CQ"],2600)[1]==2700)
r=cmd(a="mode",mode="DRX"); time.sleep(1); t("receive-only mode: refused",wf(op="send",text="TEST")[0]==409 and "receive-only" in WF()["why"],(r,WF()["why"]))
cmd(a="mode",mode="USB"); time.sleep(.6)
t("no tracebacks",open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read().count("Traceback")==0)
print(f"{ok} passed, {bad} failed")
