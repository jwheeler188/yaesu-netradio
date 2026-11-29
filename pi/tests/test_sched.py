src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# The mode scheduler (ft897_sched.py + the bridge). Runs with real UTC: entries are put at the current minute.
import datetime
sys.path.insert(0, "."); import ft897_sched as K
A="127.0.0.2"
def cmd(**j): return req(A,"/api/cmd",j)
def sc(**j): return req(A,"/api/sched",j)
def SC(): return st(A)["sched"]
def raw(c):
    s=socket.create_connection(("127.0.0.1",14635),3); s.sendall(c.encode()+b"\n"); time.sleep(.15); r=s.recv(999).decode(); s.close(); return r.strip()
def waitfor(fn, sec):
    t0=time.time()
    while time.time()-t0<sec:
        if fn(): return time.time()-t0
        time.sleep(.3)
    return None
def hm(dm=0): return (datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(minutes=dm)).strftime("%H:%M")
def ent(id_): return next(e for e in SC()["entries"] if e["id"]==id_)
def eid(name): return next(e["id"] for e in SC()["entries"] if e["name"]==name)

# ---- the timetable itself
U=datetime.timezone.utc; D=lambda h,m: datetime.datetime(2026,11,30,h,m,tzinfo=U)
E=[{"id":"a","on":True,"what":"aprs","name":"APRS","utc":"00:00","minutes":1440,"days":list(range(7))},
   {"id":"f","on":True,"what":"fax","name":"fax","station":"New Orleans NMG","khz":"auto","utc":"06:05","minutes":30,"days":list(range(7))},
   {"id":"w","on":False,"what":"wspr","name":"off","khz":7038.6,"utc":"06:10","minutes":5,"days":list(range(7))}]
T=K.target(E,D(6,10),{}); t("nested windows: the one that started last runs",T and T[0]["id"]=="f",T)
T=K.target(E,D(6,40),{}); t("... and the longer one comes back after it",T and T[0]["id"]=="a",T)
T=K.target(E,D(6,10),{K.key(E[1],D(6,5)):{"state":"skipped"}}); t("a skipped window doesn't count",T and T[0]["id"]=="a")
T=K.target(E,D(0,30),{}); t("a window from yesterday that runs past midnight",T and T[0]["id"]=="a" and T[1]==D(0,0))
E2=[dict(E[1],utc="23:50",minutes=30)]; T=K.target(E2,D(0,10),{}); t("... a short one across midnight",T and T[1]==datetime.datetime(2026,11,29,23,50,tzinfo=U),T)
E3=[dict(E[1],days=[0])]; t("only on chosen days (30 Nov 2026 is a Monday)",K.target(E3,D(6,10),{}) and not K.target(E3,D(6,10)+datetime.timedelta(days=1),{}))
tl=K.timeline(E,D(6,0),{}); t("timeline: in order, switched-off entries left out",[r["id"] for r in tl][:2]==["a","f"] and all(r["id"]!="w" for r in tl),[(r["id"],r["start"]) for r in tl])
t("fax auto: the higher frequency by day, the lower at night",K.fax_khz(E[1],D(18,0))==8503.9 and K.fax_khz(E[1],D(6,0))==4317.9)
t("... with a prediction: the best one on the air",K.fax_khz(E[1],D(18,0),{4317.9:.1,8503.9:.5,12789.9:.7,17146.4:.9})==17146.4 and K.fax_khz(E[1],D(22,0),{4317.9:.1,8503.9:.5,12789.9:.7,17146.4:.9})==12789.9)
t("on the air: part-time frequencies by NOAA's hours (also across midnight)",not K.on_air("New Orleans NMG",17146.4,D(21,0)) and K.on_air("New Orleans NMG",17146.4,D(13,0)) and K.on_air("Honolulu KVM70",16135.0,D(2,0)) and not K.on_air("Honolulu KVM70",16135.0,D(10,0)))
t("97.221: receive-only entries anywhere",K.rule_check("fax",8502000)=="")
t("... APRS on 2 m allowed",K.rule_check("aprs",144390000)=="")
t("... HF transmitting only in the automatic-control segments",K.rule_check("aprs",7104000)=="" and "97.221" in K.rule_check("aprs",7110000) and K.rule_check("aprs",10147600)=="",K.rule_check("aprs",7110000))
d=K.defaults(); t("defaults: New Orleans on (auto frequency), Point Reyes off",all(x["on"] for x in d if x["station"]=="New Orleans NMG") and not any(x["on"] for x in d if x["station"]=="Point Reyes NMC") and all(x["khz"]=="auto" for x in d) and len(d)==8)

# ---- in the bridge
keep([A])
x=SC(); t("schedule in the state, empty in test mode",x["entries"]==[] and not x["paused"] and x["run"] is None,x)
r=sc(op="defaults"); x=SC(); t("Add the default weather fax times",r[0]==200 and len(x["entries"])==8,len(x["entries"]))
r=sc(op="defaults"); t("... not twice",len(SC()["entries"])==8)
t("bad time refused",sc(op="add",entry={"what":"clock","khz":10000,"utc":"25:99","minutes":5})[0]==409)
t("unknown fax station refused",sc(op="add",entry={"what":"fax","station":"Nowhere","utc":"01:00","minutes":5})[0]==409)
t("a fax frequency the station doesn't use refused",sc(op="add",entry={"what":"fax","station":"New Orleans NMG","khz":7000,"utc":"01:00","minutes":5})[0]==409)
for e in SC()["entries"]: sc(op="delete",id=e["id"])
t("delete",SC()["entries"]==[])
t("schedule kept in schedule.json",json.load(open("schedule.json"))["entries"]==[])

# a run: the radio was on 20 m USB; the clock entry starts now
cmd(a="freq",hz=14200000); cmd(a="mode",mode="USB"); time.sleep(.6)
r=sc(op="add",entry={"what":"clock","name":"WWV","khz":10000,"utc":hm(),"minutes":5}); CL=eid("WWV")
w=waitfor(lambda: SC()["waiting"],6); t("someone just used the controls: it waits",w is not None and "controls" in SC()["waiting"],SC()["waiting"])
sc(op="resume")
w=waitfor(lambda: (SC()["run"] or {}).get("id")==CL,8); x=st(A)
t("Resume: the clock starts on 9.999 MHz",w is not None and x["rx"]["on"] and x["rx"]["kind"]=="clock" and raw("f")=="9999000",(x["sched"]["run"],x["rx"]["kind"],raw("f")))
t("... shown as running in the next 24 hours",any(o["id"]==CL and o["state"]=="running" for o in SC()["timeline"]),SC()["timeline"][:2])
r=sc(op="add",entry={"what":"fax","name":"Chart","station":"New Orleans NMG","khz":8503.9,"utc":hm(),"minutes":5}); FX=eid("Chart")
w=waitfor(lambda: (SC()["run"] or {}).get("id")==FX,8); x=st(A)
t("an entry inside it takes over: weather fax on 8502.0",w is not None and x["rx"]["kind"]=="fax" and raw("f")=="8502000",(x["sched"]["run"],raw("f")))
t("... the clock is paused for it",any(o["id"]==CL and o["state"]=="interrupted" for o in SC()["timeline"]),[(o["name"],o["state"]) for o in SC()["timeline"]])
sc(op="delete",id=FX)
w=waitfor(lambda: (SC()["run"] or {}).get("id")==CL,8); x=st(A)
t("... and comes back after it",w is not None and x["rx"]["kind"]=="clock" and raw("f")=="9999000",(x["sched"]["run"],raw("f")))
# the window ends: the radio goes back to 20 m USB
e=dict(ent(CL)); e.update(utc=hm(-3),minutes=1); sc(op="update",entry=e)
w=waitfor(lambda: SC()["run"] is None and not st(A)["rx"]["on"],8); time.sleep(1.5); x=st(A)
t("window over: the radio is back as it was (14.200 USB)",w is not None and raw("f")=="14200000" and x["rig"]["mode"]=="USB",(raw("f"),x["rig"]["mode"],x["sched"]["log"][-2:]))
sc(op="delete",id=CL)
# manual control wins
sc(op="add",entry={"what":"clock","name":"WWV 2","khz":10000,"utc":hm(),"minutes":5}); C2=eid("WWV 2"); sc(op="resume")
w=waitfor(lambda: (SC()["run"] or {}).get("id")==C2,8); t("(another clock run)",w is not None)
cmd(a="freq",hz=10000000); time.sleep(2.5); x=SC()
t("using the controls takes it over: the scheduler steps back",x["run"] is None and any(o["id"]==C2 and o["state"]=="taken" for o in x["timeline"]) and "taken over" in "\n".join(x["log"]),(x["run"],x["log"][-2:]))
t("... the radio is left as the operator has it",st(A)["rx"]["on"] and raw("f")=="10000000")
sc(op="resume"); w=waitfor(lambda: (SC()["run"] or {}).get("id")==C2,8)
t("Resume: what runs already is its own again, without a restart",w is not None and "resumed" in "\n".join(SC()["log"][-2:]),SC()["log"][-3:])
sc(op="delete",id=C2); w=waitfor(lambda: SC()["run"] is None and not st(A)["rx"]["on"],8)
t("entry deleted: its run stops",w is not None)
# an all-day entry rolls over into its next day without a restart (its window here: started yesterday at the next minute)
sc(op="add",entry={"what":"clock","name":"All day","khz":10000,"utc":hm(1),"minutes":1440}); AD=eid("All day"); sc(op="resume")
w=waitfor(lambda: (SC()["run"] or {}).get("id")==AD,8); k0=(SC()["run"] or {}).get("key"); n0="\n".join(SC()["log"]).count("All day: started")
t("(all-day entry running)",w is not None,SC()["waiting"])
w=waitfor(lambda: (SC()["run"] or {}).get("key") not in (None,k0),80); x=SC()
t("next day's window carries straight on: same run, not restarted",w is not None and "\n".join(x["log"]).count("All day: started")==n0 and st(A)["rx"]["on"] and any(o["id"]==AD and o["note"]=="carried on" for o in x["timeline"]),(x["run"],x["log"][-3:]))
sc(op="delete",id=AD); waitfor(lambda: SC()["run"] is None,8)
# busy: a voice client connected
au=Audio("127.0.0.3"); time.sleep(1)
sc(op="add",entry={"what":"wspr","name":"WSPR","khz":7038.6,"utc":hm(),"minutes":5}); WS=eid("WSPR"); sc(op="resume")
w=waitfor(lambda: "client" in SC()["waiting"],6); x=st(A)
t("radio in use (voice client): the slot waits, nothing changes",w is not None and x["sched"]["run"] is None and not x["rx"]["on"],(x["sched"]["waiting"],x["sched"]["run"]))
au.close(); time.sleep(1)
w=waitfor(lambda: (SC()["run"] or {}).get("id")==WS,8); t("... and starts when the radio is free",w is not None and st(A)["rx"]["kind"]=="wspr")
r=sc(op="pause"); time.sleep(1.5); x=SC()
t("Pause: nothing more is started or stopped, the run is left to the operator",r[0]==200 and x["paused"] and x["run"] is None and st(A)["rx"]["on"],x)
t("... the paused state is kept",json.load(open("schedule.json"))["paused"] is True)
sc(op="delete",id=WS); sc(op="resume"); cmd(a="mode",mode="USB"); time.sleep(.6)
log=open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read(); t("no tracebacks",log.count("Traceback")==0)
print(f"{ok} passed, {bad} failed")
