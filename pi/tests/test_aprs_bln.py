src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# Our own APRS bulletins / announcements: schedule maths, validation, the list, stop/resume/delete, saving.
# (Dummy mode has no Dire Wolf, so nothing is actually sent here: test_aprs covers the radio side.)
import json, time
import ft897_aprs as aprs
A="127.0.0.2"
def ap(**j): return req(A,"/api/aprs",j)
def full(): return req(A,"/api/aprs")[1]
def mine(): return full()["my_bulletins"]
keep([A])
ap(op="set",call="W5PL-10",grid="DM79mp",beacon=0,show_is=False)

# ---- addresses and the information field
t("bulletin line",aprs.bulletin_kind("BLN1")=="bulletin" and aprs.bulletin_kind("bln0")=="bulletin")
t("announcement",aprs.bulletin_kind("BLNA")=="announcement")
t("group bulletin",aprs.bulletin_kind("BLN1WX")=="group" and aprs.bulletin_kind("BLN2ARES1")=="group")
t("not bulletins",not any(aprs.bulletin_kind(x) for x in ("BLN","W5PL","BLN1TOOLONG","BLNAB","NWS")))
t("no message number, padded addressee",aprs.bulletin_info("BLN1","Net at 7 pm")==":BLN1     :Net at 7 pm")
t("{ | ~ removed, 67 characters max",aprs.bulletin_info("BLNA","a{b|c~"+"x"*80)==":BLNA     :a b c "+"x"*61)

# ---- schedule maths
T0=time.mktime((2026,12,10,18,0,0,0,0,-1))
def sends(it,until):
    out=[]; x=it["start"]-1
    while True:
        n=aprs.bulletin_next(it,x)
        if n is None or n>until: return out
        out.append(round((n-it["start"])/60)); x=n
r=sends({"start":T0,"every":10,"for_h":2},T0+10*86400)
t("every 10 min for 2 h: 13 sends, 0..120 min",r==list(range(0,121,10)),r)
t("once",sends({"start":T0},T0+86400)==[0])
r=sends({"start":T0,"daily":True,"end":T0+3*86400+60},T0+10*86400)
t("daily once: 4 days",r==[0,1440,2880,4320],r)
r=sends({"start":T0,"every":30,"for_h":1,"daily":True,"end":T0+86400+3600},T0+10*86400)
t("daily, every 30 min for 1 h",r==[0,30,60,1440,1470,1500],r)
r=sends({"start":T0,"every":60,"end":T0+3*3600},T0+86400)
t("every hour until the end",r==[0,60,120,180],r)
t("after a missed slot it waits for the next one, never catches up",aprs.bulletin_next({"start":T0,"every":30,"for_h":2},T0+25*60)==T0+30*60)

# ---- validation (APRS is off: saving works, sending doesn't)
now=time.time()
def save(**j): return ap(op="bln_save",**j)
r=save(addr="W5PL",text="x"); t("not a bulletin address: refused",r[0]!=200 and "BLN" in r[1].get("error",""),r)
r=save(addr="BLN1",text=""); t("empty text: refused",r[0]!=200,r)
r=save(addr="BLN1",text="x"*68); t("68 characters: refused",r[0]!=200,r)
r=save(addr="BLN1",text="x",every=3,for_h=1); t("repeat under 5 min: refused",r[0]!=200 and "5" in r[1].get("error",""),r)
r=save(addr="BLN1",text="x",every=10,for_h=200); t("over 7 days: refused",r[0]!=200,r)
r=save(addr="BLN1",text="x",every=10); t("open-ended repeat with no end: refused",r[0]!=200 and "until" in r[1].get("error",""),r)
r=save(addr="BLN1",text="x",daily=True,every=10,for_h=0,end=now+86400*3); t("daily repeat with no hours: refused",r[0]!=200,r)
r=save(addr="BLN1",text="x",daily=True,end=now+86400*40); t("more than 31 days: refused",r[0]!=200 and "31" in r[1].get("error",""),r)
r=save(addr="BLN1",text="x",start=now+7200,end=now+3600); t("end before start: refused",r[0]!=200,r)
t("nothing saved by the refusals",mine()==[])

r=save(addr="bln1",text="Net tonight 7 pm",every=10,for_h=2)
t("saved while APRS is off, with a note",r[0]==200 and "APRS" in (r[1].get("note") or ""),r)
M=mine(); b=M[0] if M else {}
t("listed: upper-case address, kind, state, next send",len(M)==1 and b["addr"]=="BLN1" and b["kind"]=="bulletin" and b["state"]=="on" and b["next"] and abs(b["next"]-now)<5,M)
d=time.localtime(now+86400); st=time.mktime((d.tm_year,d.tm_mon,d.tm_mday,17,0,0,0,0,-1))
r=save(addr="BLNN",text="Net reminder",start=st,every=30,for_h=2,daily=True,end=st+7*86400+7200)
M=mine(); n=[x for x in M if x["addr"]=="BLNN"]
t("daily announcement: next send is its start",r[0]==200 and n and n[0]["next"]==st and n[0]["kind"]=="announcement",(r,n))
# edit: a daily one keeps its clock time even when its first day is past
r=save(id=n[0]["id"],addr="BLNN",text="Net reminder (changed)",start=st-3*86400,every=30,for_h=2,daily=True,end=st+7*86400+7200)
n=[x for x in mine() if x["addr"]=="BLNN"]
t("edit keeps the id; a past daily start moves to the next day, same time",r[0]==200 and len(n)==1 and n[0]["text"].endswith("(changed)")
  and time.localtime(n[0]["start"]).tm_hour==17 and n[0]["start"]>=now-2*3600,(r,n))
r=save(id="nope",addr="BLN1",text="x"); t("editing one that's gone: refused",r[0]!=200)
time.sleep(61)      # BLN1's start is now over a minute in the past
o=[x for x in mine() if x["addr"]=="BLN1"][0]
r=save(id=o["id"],addr="BLN1",text="Net tonight 7:30 pm",start=o["start"],every=10,for_h=2); x=[y for y in mine() if y["id"]==o["id"]][0]
t("fixing the text keeps the schedule (same start, same next send)",r[0]==200 and x["start"]==o["start"] and x["next"]==o["next"] and x["text"].endswith("7:30 pm"),(o,x))

r=ap(op="send",to="BLN1",text="hello"); t("the message box refuses bulletin addresses",r[0]!=200 and "Bulletins tab" in r[1].get("error",""),r)
r=ap(op="bln_send",id=b.get("id")); t("send now needs APRS running",r[0]!=200 and "APRS" in r[1].get("error",""),r)

r=ap(op="bln_stop",id=b["id"]); x=[y for y in mine() if y["id"]==b["id"]][0]
t("stop",r[0]==200 and x["state"]=="stopped" and x["next"] is None,x)
r=ap(op="bln_resume",id=b["id"]); x=[y for y in mine() if y["id"]==b["id"]][0]
t("resume",r[0]==200 and x["state"]=="on" and x["next"],x)
save(addr="BLN2",text="once only"); oid=[y for y in mine() if y["addr"]=="BLN2"][0]["id"]
j=json.load(open("aprs-bulletins.json"))
t("saved to aprs-bulletins.json",{y["addr"] for y in j["items"]}=={"BLN1","BLNN","BLN2"},j)
r=ap(op="bln_delete",id=oid); t("delete",r[0]==200 and all(y["id"]!=oid for y in mine()))
r=ap(op="bln_delete",id=oid); t("delete again: gone",r[0]!=200)
t("delete is saved",all(y["id"]!=oid for y in json.load(open("aprs-bulletins.json"))["items"]))

# limit: 20 scheduled at once
for i in range(25): save(addr="BLN3",text=f"n{i}")
t("at most 20 scheduled",len([y for y in mine() if y["state"]=="on"])==20)
r=save(addr="BLN3",text="one more"); t("the 21st is refused with a reason",r[0]!=200 and "20" in r[1].get("error",""),r)

# heard bulletins from others still go to the heard list, not ours
ap(op="inject",lines=["N0CALL>APRS::BLN4     :Heard bulletin","N0CALL>APRS::BLN1WX   :Group one"]); f=full()
t("bulletins heard from others are listed separately",{b["id"] for b in f["bulletins"]}>={"BLN4","BLN1WX"} and all(y["addr"]!="BLN4" for y in f["my_bulletins"]),f["bulletins"])
t("limits for the page",f.get("bln_limits",{}).get("every_min")==5)
log=open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read(); t("no tracebacks",log.count("Traceback")==0)
keep.on=False; print(f"{ok} passed, {bad} failed")
