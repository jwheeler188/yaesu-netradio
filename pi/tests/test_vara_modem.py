src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# The VARA modem started by itself (VARA page / panel), HF and FM, with APRS switched on and off on top of it and another program on its
# KISS port. ap_fake.py stands in for xara: nothing is transmitted and no sound card is needed.
sys.path.insert(0,"."); import ft897_aprs as aprs
A=os.environ.get("FT897_TEST_IP","127.0.0.2"); LOG="log_test_vara_modem.txt"
def ap(**j): return req(A,"/api/aprs",j)
def va(**j): return req(A,"/api/vara",j)
def V(): return req(A,"/api/vara?since=0")[1]
def S(): return st(A)
def L(): return open(LOG).read()
def sent(): return open("ap_sent.txt").read().splitlines() if os.path.exists("ap_sent.txt") else []
def hear(*l):
    open("ap_hear.t","w").write("\n".join(l)+"\n"); os.replace("ap_hear.t","ap_hear.txt")
def waitfor(fn,sec=12):
    e=time.time()+sec
    while time.time()<e:
        if fn(): return True
        time.sleep(.2)
    return False
def args():
    waitfor(lambda: os.path.exists("ap_args.json")); time.sleep(.3); o=json.load(open("ap_args.json")); os.remove("ap_args.json"); return o
def off(): return waitfor(lambda: not S()["vara"]["on"])
def keepalive():
    while keepalive.on:
        try: S()
        except OSError: pass
        time.sleep(2)
keepalive.on=True; threading.Thread(target=keepalive,daemon=True).start()
for f in ("ap_sent.txt","ap_hear.txt","ap_args.json"):
    if os.path.exists(f): os.remove(f)
talks=lambda: L().count("talking to xara")
def again(n): return waitfor(lambda: talks()>n)
m=V()["modem"]; t("defaults: off, HF, stays where the radio is, listen only on both bands",not m["on"] and m["set"]["band"]=="hf" and m["set"]["hf_freq"]==0 and m["set"]["hf_listen"] is True and m["set"]["fm_listen"] is True,m)
t("no call sign: refused",va(op="start")[0]==409)
t("bad settings refused",va(op="set",hf_freq=145000000)[0]==409 and va(op="set",fm_freq=7100000)[0]==409 and va(op="set",hf_freq="x")[0]==409 and va(op="set",call="??")[0]==409)
r=va(op="start",call="w5pl",band="hf"); t("HF with no frequency, radio on 2 m: says so, nothing starts",r[0]==409 and "145.0000" in str(r[1]) and not S()["vara"]["on"],r)
# ---- HF, on its own
r=va(op="start",band="hf",hf_freq=7102750,hf_drive=-9,hf_listen=False); o=args(); g=lambda k:o[o.index(k)+1]
t("starts on HF: 500 Hz, our call, PTT through the bridge",r[0]==200 and g("--hf")=="500" and g("--call")=="W5PL" and g("--drive-db")=="-9" and g("--ptt")==f"rigctld:127.0.0.1:{CAT}" and g("--ptt-max-s")=="60" and g("--addr")=="127.0.0.1" and "--ui-control" not in o,(r,o))
t("radio on 7.10275 in DIG, not on the APRS frequency",waitfor(lambda: S()["rig"].get("freq")==7102750 and S()["rig"].get("mode")=="PKTUSB"),S()["rig"])
s=S(); t("the panel sees VARA on and APRS off",s["vara"]["on"] and s["vara"]["band"]=="hf" and not s["vara"]["aprs"] and not s["aprs"]["on"],(s["vara"],s["aprs"]))
t("the bridge listens in on xara",waitfor(lambda: talks()==1),L()[-300:])
hear("N0CALL>APRS:!4903.50N/07201.75W-HF station"); t("packets show on the VARA page",waitfor(lambda: any("N0CALL" in i["sum"] for i in V()["items"])),V()["items"])
time.sleep(1); t("... but APRS is off: no station, no message sent",req(A,"/api/aprs")[1]["stations"]==[] and ap(op="beacon")[0]==409 and sent()==[],sent())
k=socket.create_connection(("127.0.0.1",18100),5); t("another program connects to it",waitfor(lambda: len(V()["clients"])==1),V()["clients"])
k.sendall(aprs.kiss_wrap(aprs.ax25_encode("W5PL","APRS",[],">from a program"))); t("... and sends through it",waitfor(lambda: any("from a program" in x for x in sent())),sent())
t("Winlink refused, naming VARA",waitfor(lambda: True) and req(A,"/api/winlink",{"op":"set","call":"W5PL"})[0]==200 and "stop VARA first" in str(req(A,"/api/winlink",{"op":"start","link":"hf"})[1]))
t("a data mode is refused, naming VARA","VARA" in str(req(A,"/api/cmd",{"a":"mode","mode":"DKB"})[1]))
# ---- APRS on top
t("APRS needs its own call sign first" ,va(op="aprs",on=True)[0]==409); ap(op="set",call="W5PL-10",grid="DM79mp",show_is=False)
r=ap(op="start"); t("APRS page set to FM: not started on VARA by mistake",r[0]==409 and "VARA page" in str(r[1]),r)
r=va(op="aprs",on=True); s=S(); t("APRS on: same modem, same frequency",r[0]==200 and s["aprs"]["on"] and s["vara"]["aprs"] and s["aprs"]["link"]=="vara-hf" and s["aprs"]["freq"]==7102750 and s["rig"]["freq"]==7102750 and not os.path.exists("ap_args.json"),(r,s["aprs"]))
hear("N0CALL>APRS::W5PL-10  :Hello{42"); t("messages come in and are acknowledged",waitfor(lambda: any(l=="W5PL-10>APZYNR::N0CALL   :ack42" for l in sent())),sent())
r=ap(op="beacon"); t("beacon now",r[0]==200 and waitfor(lambda: any(":=3938.75N" in l for l in sent())),(r,sent()))
r=ap(op="stop"); time.sleep(1); s=S(); t("Stop APRS leaves VARA and the other program running",r[0]==200 and not s["aprs"]["on"] and s["vara"]["on"] and len(V()["clients"])==1,(r,s["vara"]))
n=len(sent()); hear("N0CALL>APRS::W5PL-10  :Again{43"); time.sleep(2); t("... and nothing is acknowledged any more",len(sent())==n,sent())
r=va(op="start"); t("start again while it runs: nothing changes",r[0]==200 and talks()==1,r)
t("changing a setting while it runs says when it applies","stop and start" in str(va(op="set",hf_freq=7105000)[1])); va(op="set",hf_freq=0)
r=va(op="stop"); t("stop: all gone, the other program is cut off",r[0]==200 and off() and V()["clients"]==[] and subprocess.run(["pgrep","-f",os.getcwd()+"/ap_fake.py"],capture_output=True).stdout.strip()==b"")
k.close()
# ---- stays where the radio is; listen only
n=talks(); r=va(op="start",hf_listen=True); o=args(); again(n); s=S(); t("no frequency set: starts where the radio is",r[0]==200 and s["rig"]["freq"]==7102750 and V()["modem"]["set"]["hf_freq"]==0 and V()["aprs"]["freq"]==7102750,(r,s["rig"]))
t("listen only: xara can't key the radio","--radio" not in o and "--ptt" not in o and o[o.index("--playback")+1]=="null",o)
va(op="aprs",on=True); r=ap(op="beacon"); t("... and APRS on it can't send either",r[0]==409 and "VARA page" in str(r[1]),r); va(op="stop"); off()
# ---- FM
n=talks(); r=va(op="start",band="fm",fm_freq=145010000,fm_bw="wide",fm_drive=-6,fm_listen=False); o=args(); g=lambda k:o[o.index(k)+1]
t("starts on FM: wide, its own level",r[0]==200 and g("--fm")=="wide" and "--hf" not in o and g("--drive-db")=="-6",(r,o))
t("radio on 145.010 in FM",waitfor(lambda: S()["rig"].get("freq")==145010000 and S()["rig"].get("mode")=="FM") and S()["vara"]["band"]=="fm",S()["rig"]); again(n)
va(op="aprs",on=True); time.sleep(1); s=S(); t("APRS on VARA FM",s["aprs"]["on"] and s["aprs"]["link"]=="vara-fm",s["aprs"]); va(op="stop"); t("stop ends both",off() and not S()["aprs"]["on"])
# ---- started from the APRS page, as before
ap(op="set",link="vara-hf",hf_freq=7083500,hf_listen=False); n=talks(); r=ap(op="start"); args(); again(n)
s=S(); t("APRS page still starts both on its own frequency",r[0]==200 and s["aprs"]["on"] and s["vara"]["on"] and waitfor(lambda: S()["rig"]["freq"]==7083500),s["aprs"])
k=socket.create_connection(("127.0.0.1",18100),5); waitfor(lambda: len(V()["clients"])==1); r=ap(op="stop"); time.sleep(1); s=S()
t("Stop APRS with a program connected: VARA stays, and says so","keeps running" in str(r[1]) and s["vara"]["on"] and not s["aprs"]["on"],r)
n=talks(); r=ap(op="start"); t("Start APRS puts it back on the running modem",r[0]==200 and S()["aprs"]["on"] and talks()==n,r); k.close(); va(op="stop"); off()
n=talks(); ap(op="start"); args(); again(n); waitfor(lambda: V()["clients"]==[]); ap(op="stop"); t("Stop APRS with nobody else on it stops the modem",off())
# ---- over to Winlink
n=talks(); va(op="start",band="hf",hf_listen=False); args(); again(n); r=va(op="winlink")
t("over to Winlink: this modem stops, Winlink starts on VARA HF",r[0]==200 and "(Winlink chosen)" in L() and L().rfind("Winlink on the Pi started")>L().rfind("(Winlink chosen)") and "VARA HF" in L()[L().rfind("Winlink on the Pi started"):][:120],(r,L()[-500:]))
req(A,"/api/winlink",{"op":"stop"}); time.sleep(2)
t("take control by someone else stops it",va(op="start")[0]==200 and waitfor(lambda: S()["vara"]["on"]) and req("127.0.0.3","/api/take",{})[0]==200 and off())
t("no tracebacks","Traceback" not in L()); keepalive.on=False; print(f"{ok} passed, {bad} failed")
