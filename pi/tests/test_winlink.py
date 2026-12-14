import threading, urllib.parse
src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# Winlink on the Pi: start/stop, the local audio link, keying over CAT, take-over. Needs the loopback card (snd-aloop) and
# the bridge started with FT897_WL_FAKE=wl_fake.py FT897_WL_CAT=14633 --xara <any executable file> --pat python3 --pat-port 18092.
A="127.0.0.2"; B="127.0.0.3"
def wl(**j): return req(A,"/api/winlink",j)
def W_(ip=A): return st(ip)["winlink"]
def waitfor(fn, sec):
    t0=time.time()
    while time.time()-t0<sec:
        if fn(): return time.time()-t0
        time.sleep(.1)
    return None
keep([A])
x=W_(); t("state shown, off",x["on"] is False and x["missing"]=="",x)
t("start without a call sign refused",wl(op="start")[0]==409)
t("bad call signs refused",wl(op="set",call="not a call")[0]==409 and wl(op="set",call="N0CALL")[0]==409 and W_()["call"]=="")
r=wl(op="set",call="w5pl",locator="dm79mp",bw=2300,drive=-8); x=W_(); t("settings kept",r[0]==200 and x["call"]=="W5PL" and x["locator"]=="DM79mp" and x["drive"]==-8 and json.load(open("winlink.json"))["call"]=="W5PL",(r,x))
v=Audio(B); time.sleep(1.2)
t("a voice client connected: start refused",wl(op="start")[0]==409 and not W_()["on"])
r=wl(op="start",stop_voice=True); time.sleep(4.5); x=W_(); s=st(A)
t("start with stop_voice: running",r[0]==200 and x["on"] and all(x["alive"].values()) and len(x["alive"])==3,(r,x))
t("the audio link is Winlink's",s["audio"] and s["audio"]["ip"]=="127.0.0.1" and "Winlink" in s["audio"]["name"],s["audio"])
t("Pat's settings written, no password in them",(lambda c:c["mycall"]=="W5PL" and c["varahf"]["addr"]=="127.0.0.1:8300" and not c.get("secure_login_password"))(json.load(open("pat-config.json"))))
t("Pat's page answers",http.client.HTTPConnection("127.0.0.1",18092,timeout=3).request("GET","/") or True)
k=waitfor(lambda: st(A)["keyed"],6); s=st(A); t("xara keys the radio over CAT",k is not None and (s["keyed_by"] or "").startswith("127.0.0.1"),s["keyed_by"])
u=waitfor(lambda: not st(A)["keyed"],3); t("and lets go",u is not None)
time.sleep(5); log=open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read(); t("no safety un-keys (the audio link keeps sending)","SAFETY" not in log,[l for l in log.splitlines() if "SAFETY" in l][-2:])
lat=[float(m) for m in re.findall(r"T 1 -> RPRT 0 in ([0-9.]+) s","\n".join(W_()["log"]))]; t("PTT answers well under xara's 1 s limit",lat and max(lat)<0.5,lat)
t("settings locked while running",wl(op="set",call="n1call")[0]==409)
# xara reads the frequency about once a second (to relearn its busy detector's hiss after a retune): the bridge answers
# from the frequency it last set or read, so the radio's CAT line stays quiet
r=cat("127.0.0.1",["F 145090000","f"]); t("Winlink: a CAT 'f' from the Pi answers what was just set",r[1].strip()=="145090000",r)
req(A,"/api/cmd",{"a":"freq","hz":145070000}); time.sleep(.3)
r=cat("127.0.0.1",["f"]); t("... and what the panel set",r[0].strip()=="145070000",r)
r=cat("127.0.0.1",["+f"]); t("... the extended form still goes to the radio",r[0].startswith("get_freq:") and "RPRT 0" in r[0],r)
# another computer takes control: Winlink stops
req(B,"/api/take",{}); time.sleep(.5); req(A,"/api/answer",{"yes":True}); time.sleep(5); x=W_()
t("someone else takes control: Winlink stops",not x["on"] and st(A)["audio"] is None,(x["on"],st(A)["audio"]))
req(B,"/api/release",{}); time.sleep(.5)
r=wl(op="start"); time.sleep(3); t("starts again",r[0]==200 and W_()["on"])
r=wl(op="stop"); time.sleep(5); x=W_(); r2=cat("127.0.0.1",["f"]); t("Winlink off: 'f' goes to the radio again",r2[0].strip().isdigit(),r2)
t("stop: all gone",not x["on"] and st(A)["audio"] is None and not st(A)["keyed"],x)
t("no stray processes",subprocess.run(["pgrep","-f","-u .*(wl_fake.py (xara|pat|direwolf)|ft897-winlink-audio)"],capture_output=True).stdout.strip()==b"")
# ---- VARA FM and packet (Dire Wolf + Pat over AGW)
def listeners(port):
    out=[]
    for fn in ("/proc/net/tcp","/proc/net/tcp6"):
        for l in open(fn).read().splitlines()[1:]:
            f=l.split()
            if int(f[1].split(":")[1],16)==port and f[3]=="0A": out.append(f[1].split(":")[0])
    return out
wl(op="set",link="nonsense"); t("an unknown link is ignored",W_()["link"]=="hf")
r=wl(op="set",link="fm",fm="narrow"); x=W_(); t("VARA FM chosen",r[0]==200 and x["link"]=="fm" and x["fm"]=="narrow" and x["link_name"]=="VARA FM narrow",x)
r=wl(op="start"); time.sleep(4); x=W_(); s=st(A)
t("VARA FM: xara, audio and Pat run, radio in FM",r[0]==200 and x["on"] and set(x["alive"])=={"audio","xara","pat"} and s["rig"]["mode"]=="FM",(x["alive"],s["rig"]["mode"]))
t("... Pat's VARA FM points at xara through the bridge",(lambda c:c["varafm"]["addr"]=="127.0.0.1:8300" and c["varafm"]["rig"]=="ft897" and c["varafm"]["ptt_ctrl"] is False)(json.load(open("pat-config.json"))))
t("... link locked while running",wl(op="set",link="hf")[0]==409)
wl(op="stop"); time.sleep(5)
req(A,"/api/cmd",{"a":"mode","mode":"FM"}); req(A,"/api/cmd",{"a":"shift","dir":"-"}); req(A,"/api/cmd",{"a":"offset","hz":600000}); req(A,"/api/cmd",{"a":"tone","hz":103.5}); req(A,"/api/cmd",{"a":"TONE","on":True})
r=wl(op="set",link="packet"); t("packet chosen",r[0]==200 and W_()["link_name"]=="packet 1200")
r=wl(op="start"); time.sleep(4); x=W_(); s=st(A)
t("packet: Dire Wolf instead of xara, radio in FM",r[0]==200 and x["on"] and set(x["alive"])=={"audio","direwolf","pat"} and s["rig"]["mode"]=="FM",(r,x["alive"],x["err"]))
t("... simplex, no tone: Winlink FM never transmits on a repeater shift",s["rpt"]["shift"]=="0" and s["rpt"]["mode"]=="none",s["rpt"])
L=listeners(18010); t("... Dire Wolf's AGW port is on this computer only (localonly.so)",L and all(a in ("0100007F","00000000000000000000000001000000") for a in L),L)
t("... Pat uses it",(lambda c:c["ax25"]["engine"]=="agwpe" and c["agwpe"]["addr"]=="127.0.0.1:18010")(json.load(open("pat-config.json"))))
t("... the Dire Wolf settings: no digipeater, no network KISS",(lambda d:"AGWPORT 18010" in d and "KISSPORT 0" in d and "DIGIPEAT" not in d and "PTT RIG 2 localhost:14633" in d)(open("xara-state/direwolf-winlink.conf").read()))
wl(op="stop"); time.sleep(5)
open("noshim","w").close(); r=wl(op="start"); time.sleep(10); x=W_()
t("open to the network (no localonly.so): stopped at once",not x["on"] and "open to the network" in x["err"],(x["on"],x["err"]))
os.remove("noshim"); time.sleep(2)
wl(op="set",link="hf"); t("back to VARA HF",W_()["link"]=="hf")
# ---- the link can come with Start (the panel's dropdown), and Telnet needs no radio
r=wl(op="start",link="packet"); time.sleep(4); x=W_(); t("start with a link: that link runs and is kept",r[0]==200 and x["on"] and x["link"]=="packet" and "direwolf" in x["alive"],(r,x["link"],x["alive"]))
t("... a different link can't be slipped in while running",wl(op="start",link="fm")[0]==200 and W_()["link"]=="packet")
wl(op="stop"); time.sleep(5)
req(A,"/api/cmd",{"a":"mode","mode":"USB"}); time.sleep(1)
v=Audio(B); time.sleep(1.2)
r=wl(op="start",link="telnet"); time.sleep(3); x=W_(); s=st(A)
t("Telnet: only Pat runs",r[0]==200 and x["on"] and set(x["alive"])=={"pat"} and x["link_name"]=="Telnet (internet)",(r,x["alive"]))
t("... the voice client stays and the radio is left alone",s["audio"] and s["audio"]["ip"]!="127.0.0.1" and s["rig"]["mode"]=="USB",(s["audio"],s["rig"]["mode"]))
req(B,"/api/take",{}); time.sleep(.5); req(A,"/api/answer",{"yes":True}); time.sleep(3)
t("... someone else taking control doesn't stop it",W_()["on"])
req(B,"/api/release",{}); time.sleep(.5)
wl(op="stop"); time.sleep(4); t("Telnet stops",not W_()["on"])
v.run=False; waitfor(lambda: st(A)["audio"] is None, 20)
# ---- Pat's page through the bridge: the transport picked in Pat switches the modem and the radio mode
def pat(path):
    c=http.client.HTTPConnection("127.0.0.1",18092,timeout=20); c.request("GET",path); r=c.getresponse(); return r.status, r.read().decode(errors="replace")
def procs(): return subprocess.run(["ps","-eo","args"],capture_output=True,text=True).stdout
wl(op="set",link="hf",bw=2300,drive=-8); r=wl(op="start"); time.sleep(4); x=W_()
t("VARA HF running, Pat's page answers through the bridge",r[0]==200 and x["on"] and pat("/")==(200,"fake Pat"),x["alive"])
t("... the panel is told xara's page port",x.get("xara_port")==8090,x.get("xara_port"))
def ui():
    c=http.client.HTTPConnection("127.0.0.1",18092,timeout=20); c.request("GET","/ui",headers={"Accept-Encoding":"gzip, deflate"}); r=c.getresponse(); b=r.read().decode(); return b
def opts(b, sel): i=b.index('id="'+sel+'"'); return re.findall(r'<option value="([^"]*)"', b[i:b.index("</select>",i)])
b=ui(); T=opts(b,"transportSelect"); M=opts(b,"modeSearchSelect")
t("Pat's Connect window: VARA HF/FM, AX.25, ARDOP, Telnet; no PACTOR or the advanced AX.25 ones",sorted(T)==["ardop","ax25","telnet","varafm","varahf"] and "advanced" not in b,T)
t("... its gateway list has no Pactor",M==["","ardop","packet","varafm","varahf"] and "40m" in b,M)
r=wl(op="set",pat_show=["varahf","varafm","ax25","telnet","ax25+agwpe","pactor","ax25+linux"]); x=W_()
t("transports setting kept (only ones that can be shown)",r[0]==200 and x["pat_show"]==["varahf","varafm","ax25","telnet","ax25+agwpe","pactor"] and json.load(open("winlink.json"))["pat_show"]==x["pat_show"],x.get("pat_show"))
b=ui(); T=opts(b,"transportSelect"); M=opts(b,"modeSearchSelect")
t("... ARDOP off: gone from both lists; AX.25+agwpe and PACTOR shown",sorted(T)==["ax25","ax25+agwpe","pactor","telnet","varafm","varahf"] and "ardop" not in M and "pactor" in M and "advanced" in b,(T,M))
r=pat("/api/connect?url="+urllib.parse.quote("ardop:///N0CALL?freq=7102")); t("... and Connect with ARDOP refused, says why",r[0]==409 and "Transports shown in Pat" in r[1],r)
r=pat("/api/connect?url="+urllib.parse.quote("pactor:///N0CALL")); t("PACTOR shown but Connect refused (no PACTOR modem)",r[0]==400 and "not available" in r[1],r)
wl(op="set",pat_show=["varahf","varafm","ax25","ardop","telnet"])
t("Pat itself listens on this Pi only",json.load(open("pat-config.json"))["http_addr"]=="127.0.0.1:18093")
pat("/api/rmslist?mode=varafm&band=&force-download=false"); time.sleep(4); x=W_(); s=st(A)
t("VARA FM picked in Pat: xara restarted for FM, radio in FM",x["link"]=="fm" and set(x["alive"])=={"audio","xara","pat"} and all(x["alive"].values()) and s["rig"]["mode"]=="FM",(x["link"],x["alive"],s["rig"]["mode"]))
t("... and it says so in the log",any("changed to VARA FM" in l for l in x["log"]),x["log"][-3:])
wlf=open("xara-state/winlink.log").read() if os.path.exists("xara-state/winlink.log") else ""
t("... and in the Winlink log file, with the modem's lines and dates",all(l in wlf for l in x["log"]) and "changed to VARA FM" in wlf and re.search(r"^20\d\d-\d\d-\d\d \d\d:\d\d:\d\d xara: ",wlf,re.M),wlf[-300:])
pat("/api/rmslist?mode=packet"); time.sleep(4); x=W_()
t("packet picked in Pat: Dire Wolf instead of xara",x["link"]=="packet" and set(x["alive"])=={"audio","direwolf","pat"},x["alive"])
t("... its audio turned down by Drive (-8 dB)","ft897-winlink-audio.py --port 14634 --name Winlink on the Pi (Dire Wolf) --gain-db -8" in procs())
r=pat("/api/connect?url="+urllib.parse.quote("varahf:///N0CALL?bw=500&freq=7101.5")); waitfor(lambda: st(A)["rig"]["mode"]=="PKTUSB", 8); x=W_(); s=st(A)
t("Connect with VARA HF 500: switched first, then passed on to Pat",r==(200,"fake Pat") and x["link"]=="hf" and x["bw"]==500 and "xara" in x["alive"] and s["rig"]["mode"]=="PKTUSB",(r,x["link"],x["bw"],s["rig"]["mode"]))
th=threading.Thread(target=pat,args=("/api/connect?url="+urllib.parse.quote("varahf:///N0CALL?bw=500&freq=7101.5&hold=1"),)); th.start(); time.sleep(1.5)
pat("/api/rmslist?mode=ardop"); time.sleep(3); x=W_()
t("during a call, Pat asking for the ARDOP list doesn't stop xara",x["link"]=="hf" and "xara" in x["alive"] and "ardop" not in x["alive"],(x["link"],x["alive"]))
t("... it says why in the log",any("not changing to ARDOP" in l for l in x["log"]),x["log"][-3:])
th.join()
pat("/api/rmslist?mode=ardop"); time.sleep(4); x=W_(); s=st(A)
t("ARDOP picked in Pat: ardopcf runs, radio in DIG",x["link"]=="ardop" and set(x["alive"])=={"audio","ardop","pat"} and s["rig"]["mode"]=="PKTUSB" and x["link_name"]=="ARDOP",(x["link"],x["alive"],s["rig"]["mode"]))
time.sleep(2); t("... its audio link is named for ARDOP, not xara","(ARDOP)" in (st(A)["audio"] or {}).get("name","") and "xara" not in (st(A)["audio"] or {}).get("name",""),st(A)["audio"])
L=listeners(18515); t("... its host port is on this computer only (localonly.so)",L and all(a in ("0100007F","00000000000000000000000001000000") for a in L),L)
t("... Pat keys the radio for ARDOP, through the bridge",(lambda c:c["ardop"]["addr"]=="127.0.0.1:18515" and c["ardop"]["rig"]=="ft897" and c["ardop"]["ptt_ctrl"] is True)(json.load(open("pat-config.json"))))
r=pat("/api/connect?url="+urllib.parse.quote("ardop:///N0CALL?freq=7102")); t("Connect with ARDOP passed on to Pat",r==(200,"fake Pat") and W_()["link"]=="ardop",r)
t("PACTOR refused with a reason",(lambda r:r[0]==400 and "not available" in r[1])(pat("/api/connect?url="+urllib.parse.quote("pactor:///N0CALL"))))
r=pat("/api/connect?url="+urllib.parse.quote("telnet://{mycall}:CMSTelnet@cms.winlink.org:8772/wl2k")); x=W_(); s=st(A)
t("Connect with Telnet: the modem and audio link stop, the radio is free",r[0]==200 and x["link"]=="telnet" and set(x["alive"])=={"pat"} and s["audio"] is None,(r,x["alive"]))
v=Audio(B); time.sleep(1.2)
r=pat("/api/connect?url="+urllib.parse.quote("varafm:///N0CALL")); x=W_()
t("a voice client connected: Pat can't take the radio (says why)",r[0]==409 and "voice client" in r[1] and x["link"]=="telnet" and st(A)["audio"]["ip"]!="127.0.0.1",(r,x["link"]))
v.run=False; waitfor(lambda: st(A)["audio"] is None, 20)
wl(op="stop"); time.sleep(5); x=W_()
t("stop: Winlink is off",not x["on"])
try: pat("/"); closed=False
except OSError: closed=True
t("... nothing listens on the mailbox port",closed)
t("no stray processes after the link changes",not re.search(r"wl_fake.py (xara|pat|direwolf)|ft897-winlink-audio|ardopcf",procs()))
# per-link Drive and the drive advisor
wl(op="set",link="hf",bw=2300,drive=-8)
r=wl(op="set",link="ardop",drive=-4,drive_link="ardop"); x=W_()
t("Drive per link: ARDOP's own",r[0]==200 and x["link"]=="ardop" and x["drive"]==-4 and x["drives"]=={"ardop":-4.0},x.get("drives"))
wl(op="set",link="hf"); x=W_(); t("... VARA HF keeps the shared one",x["drive"]==-8 and x["shared_drive"]==-8,x["drive"])
t("... saved",json.load(open("winlink.json"))["drives"]=={"ardop":-4.0})
t("advice: none before any transmission",W_()["advice"]["ardop"] is None)
inj=lambda L,recs: wl(op="adv_inject",link=L,recs=recs)
inj("ardop",[{"peak":-2,"alc":0.33}]*3); a_=W_()["advice"]["ardop"]
t("advice: too few transmissions",a_["verdict"]=="few" and a_["suggest"] is None and a_["n"]==3,a_)
inj("ardop",[{"peak":-0.1,"alc":0.4}]*4); a_=W_()["advice"]["ardop"]
t("advice: clipping -> 3 dB down",a_["verdict"]=="lower" and a_["suggest"]==-7 and a_["clip"]==4 and "full scale" in a_["why"],a_)
wl(op="set",drive=-7,drive_link="ardop"); inj("ardop",[{"peak":-3,"alc":0.6}]*6); a_=W_()["advice"]["ardop"]
t("advice: only the transmissions at the new Drive; high ALC -> 2 dB down",a_["n"]==6 and a_["drive"]==-7 and a_["verdict"]=="lower" and a_["suggest"]==-9 and a_["alc"]==9,a_)
inj("hf",[{"peak":-12,"alc":0.0,"po":0.13}]*6); a_=W_()["advice"]["hf"]
t("advice: low peaks, ALC idle -> up, at most 3 dB",a_["verdict"]=="raise" and a_["suggest"]==-5 and a_["drive"]==-8,a_)
inj("hf",[{"peak":-5,"alc":0.2}]*30); a_=W_()["advice"]["hf"]
t("advice: about right",a_["verdict"]=="ok" and a_["suggest"] is None and a_["n"]==30,a_)
inj("packet",[{"peak":-3}]*6); a_=W_()["advice"]["packet"]
t("advice: FM links say deviation can't be judged",a_["verdict"]=="ok" and a_["fm"] and "deviation" in a_["why"],a_)
inj("packet",[{"peak":-0.2}]*2); t("... but clipping still counts",W_()["advice"]["packet"]["verdict"]=="lower")
inj("ardop",[{"peak":-1,"sound":0.1}]*9); t("blips (under 0.3 s of sound) are left out",W_()["advice"]["ardop"]["n"]==6)
wl(op="set",link="hf",bw=2300)
log=open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read(); t("no tracebacks",log.count("Traceback")==0)
keep.on=False; v.run=False; print(f"{ok} passed, {bad} failed")
