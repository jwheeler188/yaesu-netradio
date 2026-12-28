# the whole bridge against sim_ft897.py through the real Hamlib (see run_ft897.sh): the VFO may only change when asked
src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
import json, subprocess
nid=[0]
def F(**k):
    if "op" in k: nid[0]+=1; k["id"]=str(nid[0])
    open("f.json","w").write(json.dumps(k))
A="127.0.0.2"; APP="127.0.0.3"; keep([A]); time.sleep(4); cmd=lambda **j: req(A,"/api/cmd",j); L=lambda: open("log_ft897.txt").read(); R=lambda: st(A)["rig"]
def sim(): return open("log.txt").read() if os.path.exists("log.txt") else ""
def swaps(): return sim().count("SWAP")
def w(f,s=5):
    e=time.time()+s
    while time.time()<e:
        if f(): return True
        time.sleep(.1)
    return False
def lose(app,**k):          # one lost answer, then wait until rigctld has reopened the port
    n=sim().count("UNANSWERED"); F(**k); o=cat(APP,[app],wait=.6); w(lambda:sim().count("UNANSWERED")>n); F(); time.sleep(2.5); return o
A_,B_=7102750,7292500
t("runs as Hamlib's plain FT-897","-m 1023 " in L(),L()[:400]); t("start: no swap",swaps()==0,sim()); t("reads VFO A",w(lambda:R().get("freq")==A_ and R().get("vfo")=="VFOA" and R().get("split") is False),R())
# ---- the radio is locked: refuses every mode command, also the mode it is in
r=cmd(a="mode",mode="PKTUSB"); F(locked=True); n=sim().count("REFUSED MODE"); r=cmd(a="mode",mode="PKTUSB")
t("locked, already in that mode: fine",r[0]==200 and sim().count("REFUSED MODE")>n and "is it locked" not in L(),(r,sim()[-200:]))
r=cmd(a="mode",mode="USB"); t("locked, another mode: refused, and the log says why",r[0]==409 and "refused the mode USB (it is in PKTUSB): is it locked" in L(),(r,L()[-300:]))
F(); r=cmd(a="mode",mode="USB"); t("unlocked: the mode changes",r[0]==200 and w(lambda:R().get("mode")=="USB"),(r,R())); cmd(a="mode",mode="PKTUSB")
# ---- a program retunes while another one's transmission is just ending (a program that follows the modem's PTT OFF, 2026-12-24)
def line(c,x): c.sendall(x.encode()+b"\n")
def ans(c,s=5):
    c.settimeout(s)
    try: return c.recv(999).decode().strip()
    except OSError: return "nothing"
modem=socket.create_connection(("127.0.0.1",14633),source_address=(APP,0)); qtc=socket.create_connection(("127.0.0.1",14633),source_address=(APP,0))
for what,gap in (("just after the PTT off",.03),("just before it",-.1)):
    line(modem,"T 1"); o=[ans(modem)]; keyed=w(lambda:st(A)["keyed"]); time.sleep(.5); n=sim().count("REFUSED FREQ")
    if gap>0: line(modem,"T 0"); time.sleep(gap); line(qtc,"F 7099500")
    else: line(qtc,"F 7099500"); time.sleep(-gap); line(modem,"T 0")
    o+=[ans(modem),ans(qtc)]; t(f"retune {what}: waits, then done",keyed and o==["RPRT 0"]*3 and sim().count("REFUSED FREQ")==n and w(lambda:R().get("freq")==7099500),(o,R(),sim()[-200:],L()[-500:]))
    line(qtc,"F 7102750"); t0=time.time(); o=ans(qtc); t("... receiving: no wait",o=="RPRT 0" and time.time()-t0<.45,(o,time.time()-t0)); w(lambda:R().get("freq")==A_)
line(modem,"T 1"); o=[ans(modem)]; time.sleep(.5); t0=time.time(); line(qtc,"F 7099500"); o.append(ans(qtc)); d=time.time()-t0
t("retune in the middle of a transmission: still refused, soon",o==["RPRT 0","RPRT -9"] and d<2 and st(A)["keyed"],(o,d,sim()[-200:])); line(modem,"T 0"); o=ans(modem)
t("... and the radio stayed where it was",o=="RPRT 0" and w(lambda:not st(A)["keyed"]) and w(lambda:R().get("freq")==A_),(o,R())); modem.close(); qtc.close()
# ---- the fault of 2026-12-23
F(op=0xBB,addr=0x68,n=6); time.sleep(3); F(); t("VFO reads lost for a while: no swap",swaps()==0 and w(lambda:R().get("vfo")=="VFOA"),(sim(),R()))
for i in range(3): o=lose("m",op=3); t(f"lost answer {i+1}: still on VFO A",swaps()==0 and w(lambda:R().get("freq")==A_),(o,R(),sim()))
t("lost answers are logged","CAT: no answer from the radio to" in L() and "transmission" in L(),L()[-600:])
F(dead=True); time.sleep(14); t("dead radio noticed",w(lambda:not st(A)["rig_ok"],15)); F(); t("back on VFO A after an outage, no swap",w(lambda:st(A)["rig_ok"] and R().get("freq")==A_,20) and swaps()==0,(R(),sim()))
time.sleep(2); o=lose("m",op=3); t("... and after one more lost answer",swaps()==0 and w(lambda:R().get("freq")==A_),R())
t("no false alarm about the dial","the dial changed" not in L(),[l for l in L().splitlines() if "dial changed" in l])
# ---- A / B from the panel
r=cmd(a="vfo",vfo="VFOB"); t("panel: to B, one swap",r[0]==200 and swaps()==1 and w(lambda:R()["freq"]==B_ and R()["vfo"]=="VFOB"),(r,R())); r=cmd(a="vfo",vfo="VFOB"); t("B again: no swap",r[0]==200 and swaps()==1,r)
o=lose("m",op=3); t("lost answer on B: stays on B",swaps()==1 and w(lambda:R()["freq"]==B_),R())
F(op=0xBB,addr=0x68,n=99); n=swaps(); r=cmd(a="vfo",vfo="VFOA"); t("VFO unknown: refused, no blind swap",r[0]==409 and swaps()==n,(r,sim()[-200:])); F(); time.sleep(1)
F(op=0x81); r=cmd(a="vfo",vfo="VFOA"); F(); time.sleep(3); t("swap done but its answer lost: one swap only",swaps()==n+1 and w(lambda:R()["vfo"]=="VFOA" and R()["freq"]==A_),(r,sim()[-200:]))
t("own changes are no alarm","the dial changed" not in L(),[l for l in L().splitlines() if "dial changed" in l])
# ---- split
r=cmd(a="split",on=True); t("split on",r[0]==200 and w(lambda:R().get("split") and R().get("tx_vfo")=="VFOB"),(r,R())); r=cmd(a="split",on=False); t("split off",r[0]==200 and w(lambda:R().get("split") is False) and R()["vfo"]=="VFOA",(r,R()))
# ---- apps
q=lambda *c: [x.strip().replace("\n"," ") for x in cat(APP,list(c),wait=.9)]
o=q("v","s","+v","+s"); t("app: v, s",o[0]=="VFOA" and o[1]=="0 VFOA" and o[2]=="get_vfo: VFO: VFOA RPRT 0" and o[3].startswith("get_split_vfo: Split: 0") and o[3].endswith("RPRT 0"),o)
n=swaps(); o=q("S 0 VFOA","V VFOA","V currVFO"); t("app: nothing to do, no swap",o==["RPRT 0"]*3 and swaps()==n,o)
o=cat(APP,["S 1 VFOB","I 7180000","i","f"],wait=1.6); o=[x.strip() for x in o]; t("app: split frequency on B, back on A",o==["RPRT 0","RPRT 0","7180000",str(A_)] and "FREQ B 7180000" in sim() and sim().count("SPLIT 1")>=2 and w(lambda:R()["vfo"]=="VFOA"),(o,sim()[-300:]))
o=cat(APP,["K 7181000 PKTUSB 0","+I 7182000"],wait=1.8); t("app: split frequency and mode",o[0].strip()=="RPRT 0" and "set_split_freq: 7182000\nRPRT 0" in o[1] and "FREQ B 7182000" in sim(),o)
t("another app never saw the other VFO","the dial changed" not in L(),[l for l in L().splitlines() if "dial changed" in l])
o=q("S 0 VFOA","I 7000000","V MEM","I junk","v"); t("app: refused cleanly",o[0]=="RPRT 0" and o[1]=="RPRT -9" and o[2]=="RPRT -1" and o[3]=="RPRT -1" and o[4]=="VFOA",o)
o=q("F 7102750","M PKTUSB 0","f","m"); t("app: F, M, f, m through Hamlib",o[0]=="RPRT 0" and o[1]=="RPRT 0" and o[2]==str(A_) and o[3].startswith("PKTUSB"),o)
# ---- the rest of the panel's commands on this model
for j in ({"a":"freq","hz":7105000},{"a":"mode","mode":"USB"},{"a":"mode","mode":"FM"},{"a":"shift","dir":"-"},{"a":"shift","dir":"0"},{"a":"offset","hz":600000},{"a":"tone","hz":100.0},{"a":"TONE","on":True},{"a":"TSQL","on":True},{"a":"TONE","on":False},{"a":"dcs","code":23,"on":"dcs"},{"a":"dcs","code":23,"on":"off"},{"a":"rit","hz":100},{"a":"rit","hz":0},{"a":"LOCK","on":True},{"a":"LOCK","on":False},{"a":"mode","mode":"PKTUSB"},{"a":"freq","hz":7102750}):
    r=cmd(**j); t("panel "+json.dumps(j),r[0]==200,r)
t("meter and status read",w(lambda:R().get("smeter")==5 and st(A)["rig_ok"]),R())
# locked after a lost answer: Hamlib 4.5.5 then no longer looks at the radio's "no" (ft817_read_ack) and says yes; the panel must still show the real mode
cmd(a="mode",mode="PKTUSB"); F(locked=True); r=cmd(a="mode",mode="PKTUSB"); t("locked after a lost answer, already in that mode: fine",r[0]==200,r)
cmd(a="mode",mode="USB"); time.sleep(3); t("... another mode: the panel shows the mode the radio is really in",w(lambda:R().get("mode")=="PKTUSB"),R())
F(); r=cmd(a="mode",mode="USB"); t("... unlocked: the mode changes",r[0]==200 and w(lambda:R().get("mode")=="USB"),(r,R())); cmd(a="mode",mode="PKTUSB")
# ---- a real change at the radio is logged
n=L().count("the dial changed"); time.sleep(4); subprocess.run(["python3","-c","import socket;s=socket.create_connection(('127.0.0.1',14635));s.sendall(b'G TOGGLE\\n');print(s.recv(99))"],stdout=subprocess.DEVNULL)       # behind the bridge's back
t("a jump nobody asked for is logged",w(lambda:L().count("the dial changed")==n+1,8),L()[-400:]); r=cmd(a="vfo",vfo="VFOA")
# ---- leftover connections
def cons(): return subprocess.run("ss -tnH state established '( dport = :14635 )' | wc -l",shell=True,capture_output=True,text=True).stdout.strip()
time.sleep(1); n=int(cons())
for _ in range(15): cat(APP,["f"],wait=.15)
t("closed apps leave no connection behind",w(lambda:int(cons())<=n,5),(n,cons()))
s_=socket.create_connection(("127.0.0.1",14633)); F(dead=True); s_.sendall(b"f\n"); time.sleep(.02); F(); s_.close()
t("bridge log clean","Traceback" not in L(),L()[-800:])
print(f"{ok} passed, {bad} failed")
