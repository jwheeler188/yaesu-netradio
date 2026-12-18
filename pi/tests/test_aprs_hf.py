src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# APRS over VARA HF: the link setting, what xara is started with, and packets both ways over its KISS port (ap_fake.py stands in for
# xara; nothing is transmitted and no sound card is needed).
A=os.environ.get("FT897_TEST_IP","127.0.0.2")
def ap(**j): return req(A,"/api/aprs",j)
def full(): return req(A,"/api/aprs")[1]
def S(): return st(A)
def sent(): return open("ap_sent.txt").read().splitlines() if os.path.exists("ap_sent.txt") else []
def hear(*l):
    open("ap_hear.t","w").write("\n".join(l)+"\n"); os.replace("ap_hear.t","ap_hear.txt")
def waitfor(fn,sec=10):
    t0=time.time()
    while time.time()-t0<sec:
        if fn(): return True
        time.sleep(.2)
    return False
def keepalive():
    while keepalive.on:
        try: S()
        except OSError: pass
        time.sleep(2)
keepalive.on=True; threading.Thread(target=keepalive,daemon=True).start()
for f in ("ap_sent.txt","ap_hear.txt","ap_args.json"):
    if os.path.exists(f): os.remove(f)
f=full()["settings"]
t("defaults: FM, HF listen only, beacon off, direct path",f["link"]=="fm" and f["hf_listen"] is True and f["hf_beacon"]==0 and f["hf_path"]=="" and f["hf_freq"]==7083500,f)
t("bad HF settings refused",ap(op="set",link="x")[0]==409 and ap(op="set",hf_freq=144390000)[0]==409 and ap(op="set",hf_freq="7")[0]==409)
ap(op="set",call="W5PL-10",grid="DM79mp",beacon=30,path="WIDE1-1",show_is=False)
r=ap(op="bln_save",addr="BLN1",text="FM only",every=10,for_h=1)
t("(a bulletin scheduled while on FM)",r[0]==200,r)
r=ap(op="set",link="vara-hf",hf_freq=14083500,hf_drive=-9); f=full()["settings"]
t("link and HF settings kept, FM's untouched",r[0]==200 and (f["link"],f["hf_freq"],f["hf_drive"],f["freq"],f["path"],f["beacon"],f["drive"])==("vara-hf",14083500,-9,144390000,"WIDE1-1",30,-12),f)
talks=lambda: open("log_test_aprs_hf.txt").read().count("talking to xara")
r=ap(op="start"); w=waitfor(lambda: talks()==1,20); o=json.load(open("ap_args.json")); x=S()
t("listen only: xara gets no way to key the radio and no real sound card to play to",r[0]==200 and w and x["aprs"]["listen"] and not any(k in o for k in ("--radio","--ptt")) and o[o.index("--playback")+1]=="null",o)
hear("N0CALL>APRS::W5PL-10  :Listening?{41"); w=waitfor(lambda: full()["msgs"]); r1=ap(op="beacon"); r2=ap(op="send",to="n0call",text="x"); time.sleep(2)
t("... hears, but acks, beacons and messages are not sent",w and r1[0]==409 and r2[0]==409 and "Listen only" in str(r1[1]) and sent()==[],(r1,r2,sent()))
ap(op="stop"); waitfor(lambda: not S()["aprs"]["on"]); ap(op="set",hf_listen=False); os.remove("ap_args.json")
r=ap(op="start"); ok1=waitfor(lambda: talks()==2,20); x=S()
t("starts on VARA HF, KISS connected",r[0]==200 and ok1 and x["aprs"]["on"] and x["aprs"]["link"]=="vara-hf" and x["aprs"]["freq"]==14083500 and not x["aprs"]["err"],(r,x["aprs"]))
t("radio on 14.0835 in DIG",waitfor(lambda: S()["rig"].get("freq")==14083500 and S()["rig"].get("mode")=="PKTUSB",15),S()["rig"])
o=json.load(open("ap_args.json")); g=lambda k:o[o.index(k)+1]
t("xara: 500 Hz (so it waits for a clear channel), KISS on this Pi only, our call without SSID, through the bridge's CAT port, 60 s PTT limit",
  g("--hf")=="500" and g("--addr")=="127.0.0.1" and g("--kiss-port")=="18100" and g("--call")=="W5PL" and g("--ptt")==f"rigctld:127.0.0.1:{CAT}" and g("--drive-db")=="-9" and g("--ptt-max-s")=="60" and "--radio" in o and "--ui-control" not in o,o)
req(A,"/api/winlink",{"op":"set","call":"w5pl"}); t("Winlink refused meanwhile",req(A,"/api/winlink",{"op":"start"})[0]==409)
f=full(); t("digipeater and iGate shown off",f["digi"]=="off" and f["igate"]=="off")
time.sleep(3); t("nothing sent by itself: no beacon, and the FM bulletin waits for FM",sent()==[],sent())
hear("N0CALL>APRS:!4903.50N/07201.75W-HF station","N0CALL>APRS::W5PL-10  :Hello on HF{42")
t("stations and messages heard on HF",waitfor(lambda: len(full()["msgs"])==2 and any(s["call"]=="N0CALL" and s["rf"] for s in full()["stations"])),full()["packets"])
t("the message is acknowledged, direct",waitfor(lambda: any(l=="W5PL-10>APZYNR::N0CALL   :ack42" for l in sent())),sent())
n=len(sent()); ap(op="inject",src="is",lines=["N0CALL>APRS,TCPIP*,qAC,T2TEST::W5PL-10  :From the internet{43"]); time.sleep(1)
t("a message seen only on the internet is not acked on HF",len(sent())==n and any(m["text"]=="From the internet" for m in full()["msgs"]),sent())
r=ap(op="send",to="n0call",text="Hi there"); t("message sent",r[0]==200 and waitfor(lambda: any(":N0CALL   :Hi there{" in l for l in sent())),(r,sent()))
m=[m for m in full()["msgs"] if m["dir"]=="out"][-1]; hear(f"N0CALL>APRS::W5PL-10  :ack{m['msgno']}")
t("their ack marks it delivered",m["link"]=="vara-hf" and waitfor(lambda: [m for m in full()["msgs"] if m["dir"]=="out"][-1]["state"]=="acked"))
r=ap(op="beacon"); t("beacon now",r[0]==200 and waitfor(lambda: any(l.startswith("W5PL-10>APZYNR:=3938.75N/10457.50W-") for l in sent())),(r,sent()))
r=ap(op="set",hf_beacon=10); n=len([l for l in sent() if ":=39" in l])
t("a timed beacon turned on: sent by the bridge",r[0]==200 and waitfor(lambda: len([l for l in sent() if ":=39" in l])>n,70),sent())
n=len([l for l in sent() if ":=39" in l]); time.sleep(4); t("... once, not again until its time",len([l for l in sent() if ":=39" in l])==n)
xl=open("xara-state/aprs-xara.log").read() if os.path.exists("xara-state/aprs-xara.log") else ""; t("xara's own lines are kept in xara-state/aprs-xara.log",re.search(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d xara: KISS",xl,re.M) is not None,xl[-300:])
r=ap(op="set",link="fm"); t("link changed while running: applies at the next start",r[0]==200 and S()["aprs"]["link"]=="vara-hf" and "stop and start" in str(r[1]),r)
r=ap(op="stop"); t("stop: all gone",waitfor(lambda: not S()["aprs"]["on"]) and S()["aprs"]["link"]=="fm" and subprocess.run(["pgrep","-f","ap_fake.py"],capture_output=True).stdout.strip()==b"")
log=open("log_test_aprs_hf.txt").read(); t("no tracebacks",log.count("Traceback")==0)
keepalive.on=False; print(f"{ok} passed, {bad} failed")
