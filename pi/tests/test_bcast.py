src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# Receive > Broadcast: FM / AM stations near you (Wikidata + Wikipedia), the band scan, and shortwave on the air now (EiBi).
# run_all.sh sets FT897_BC_BASE: a little server here stands in for callook.info, Wikidata, Wikipedia and eibispace.de
# (made-up stations, a made-up licence).
import datetime, http.server, socketserver, urllib.parse
sys.path.insert(0, "."); import ft897_bcast as BCM
A="127.0.0.2"
def cmd(**j): return req(A,"/api/cmd",j)
def rx(**j): return req(A,"/api/rx",j)
def R(): return st(A)["rx"]
def raw(c):
    s=socket.create_connection(("127.0.0.1",14635),3); s.sendall(c.encode()+b"\n"); time.sleep(.15); r=s.recv(999).decode(); s.close(); return r.strip()
def waitfor(fn, sec):
    t0=time.time()
    while time.time()-t0<sec:
        if fn(): return time.time()-t0
        time.sleep(.3)
    return None

CALLOOK={"status":"VALID","current":{"callsign":"N0CALL"},"address":{"line1":"1 TEST RD","line2":"TESTVILLE, KS 66000"},
         "location":{"latitude":"39.000000","longitude":"-98.000000","gridsquare":"EM09aa"}}
MHZ,KHZ="http://www.wikidata.org/entity/Q732707","http://www.wikidata.org/entity/Q3194304"
def wd_row(q,label,km,call=None,amt=None,unit=None,title=None,place="Testville"):
    r={"s":{"value":f"http://www.wikidata.org/entity/{q}"},"sLabel":{"value":label},"dist":{"value":str(km)},"placeLabel":{"value":place}}
    if call: r["call"]={"value":call}
    if amt: r["amt"]={"value":str(amt)}; r["unit"]={"value":unit}
    if title: r["title"]={"value":title}
    return r
WD={"results":{"bindings":[wd_row("Q1","KTST",40.2,"KTST",101.5,MHZ,"KTST (FM)",place="Fartown"), wd_row("Q1","KTST",45.0,"KTST",101.5,MHZ,"KTST (FM)"),
    wd_row("Q2","KAAA-FM",3.1,title="KAAA-FM"), wd_row("Q3","KXYZ (AM)",5.0,"KXYZ",1410,MHZ,"KXYZ (AM)"),       # (an AM station "in MHz", as Wikidata often has it)
    wd_row("Q4","KQRS",80.0,"KQRS",title="KQRS"), wd_row("Q5","WXJ99",9.0,"WXJ99",162.4,MHZ),                 # (a weather radio: no broadcast band)
    wd_row("Q6","KFAR",130.0,"KFAR",99.1,MHZ)]}}                                                              # (FM beyond 100 km: left out)
WP={"batchcomplete":True,"query":{"redirects":[{"from":"KQRS","to":"KQRS (AM)"}],"pages":[
    {"title":"KTST (FM)","revisions":[{"slots":{"main":{"content":"{{Infobox radio station\n| frequency = {{frequency|101.5|[[MHz]]}}\n| city = [[Fartown, Kansas]]\n| erp = {{val|50000|u=watts}}\n}}"}}}]},
    {"title":"KAAA-FM","revisions":[{"slots":{"main":{"content":"{{Infobox radio station\n| frequency = 88.3 ([[megahertz|MHz]])\n| city = [[Testville, Kansas]]\n| erp = 500 [[watt]]s\n}}"}}}]},
    {"title":"KXYZ (AM)","revisions":[{"slots":{"main":{"content":"{{Infobox radio station\n| frequency = {{Frequency|1410|[[kHz]]}}\n| city = Testville, Kansas\n| power = {{ubl|5,000 watts (day)|1,000 watts (night)}}\n}}"}}}]},
    {"title":"KQRS (AM)","revisions":[{"slots":{"main":{"content":"{{Infobox radio station\n| frequency = 720 kHz\n| city = [[Fartown, Kansas|Fartown]]\n| power = 10,000 watts\n}}"}}}]}]}}
EIBI=("kHz:75;Time(UTC):93;Days:59;ITU:49;Station:201;Lng:49;Target:62;Remarks:135;P:35;Start:60;Stop:60;\n"
      "9555;0000-2400;;USA;Test World Radio;E;NAm;tw;1;;\n"
      "11880;0000-2400;;CHN;Test China Radio;M;EAs;tc;1;;\n"
      "6000;0000-2400;;CUB;Test Habana;S;CAm;th;1;;\n"
      "10000;0000-2400;;USA;WWV;-TS;NAm;fc;1;;\n")   # (10000 kHz: a time signal outside the broadcast bands: left out)
REQS=[]
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_GET(self):
        REQS.append(self.path); p=urllib.parse.urlsplit(self.path).path
        body = (json.dumps(CALLOOK) if p=="/N0CALL/json" else json.dumps({"status":"INVALID"}) if p.endswith("/json")
                else json.dumps(WD) if p=="/sparql" else json.dumps(WP) if p=="/w/api.php" else EIBI if p.startswith("/dx/sked-") else None)
        if body is None: self.send_response(404); self.end_headers(); return
        self.send_response(200); self.end_headers(); self.wfile.write(body.encode("latin-1"))
class TS(socketserver.ThreadingMixIn, http.server.HTTPServer): allow_reuse_address=True; daemon_threads=True
srv=TS(("127.0.0.1",18097),H); threading.Thread(target=srv.serve_forever,daemon=True).start()

# the module on its own
t("grid squares: FN31pr and back",BCM.grid_latlon("FN31pr")==(41.7292,-72.7083) and BCM.latlon_grid(41.714707,-72.728411)=="FN31pr" and BCM.grid_latlon("EM10")==(30.5,-97.0))
t("... a bad grid refused",not BCM.grid_ok("ZZ99") and BCM.grid_ok("em10") and BCM.grid_ok("FN31pr"))
t("EiBi seasons: B runs late October to late March",BCM.season(datetime.date(2026,12,3))=="b26" and BCM.season(datetime.date(2027,3,1))=="b26" and BCM.season(datetime.date(2027,4,15))=="a27")
t("EiBi days: digits, Mo-Fr, Sa,Su",BCM._day_ok("12345",3) and not BCM._day_ok("67",3) and BCM._day_ok("Mo-Fr",5) and not BCM._day_ok("Mo-Fr",6) and BCM._day_ok("Sa,Su",7) and BCM._day_ok("",4))
L=BCM.eibi_parse(EIBI); now=datetime.datetime(2026,12,3,1,30)
t("EiBi: only the broadcast bands (a time signal on 10000 kHz left out)",sorted(r["khz"] for r in L)==[6000,9555,11880],L)
t("... on the air now, in English",[r["call"] for r in BCM.on_air(L,now,"E")]==["Test World Radio"] and BCM.on_air(L,now,"E")[0]["lang"]=="English")
wd=BCM.wd_parse(WD); wp=BCM.wp_parse(WP); fm,am=BCM.merge(wd,wp)
t("Wikidata: one row per station, its nearest point; AM 'in MHz' read as kHz; a weather radio left out",wd["http://www.wikidata.org/entity/Q1"]["km"]==40.2 and
  wd["http://www.wikidata.org/entity/Q3"]["khz"]==1410 and wd["http://www.wikidata.org/entity/Q5"]["khz"] is None,wd)
t("Wikipedia: frequency, city, power from the infobox (a redirect followed back)",wp["KAAA-FM"]["khz"]==88300 and wp["KQRS"]["khz"]==720 and wp["KQRS"]["city"]=="Fartown"
  and wp["KXYZ (AM)"]["power"]=="5 kW" and wp["KXYZ (AM)"]["night"]=="1 kW" and wp["KTST (FM)"]["power"]=="50 kW",wp)
t("merged: FM and AM lists nearest first (FM beyond 100 km left out)",[r["call"] for r in fm]==["KAAA-FM","KTST"] and [r["call"] for r in am]==["KXYZ","KQRS"]
  and fm[0]["khz"]==88300 and fm[0]["city"]=="Testville, Kansas" and am[0]["night"]=="1 kW" and am[1]["night"]=="10 kW",(fm,am))
M=BCM.scan_mark(fm,{88300:6,101500:1,95100:9,90100:1,92100:0,94100:1},"FM")
t("a scan marks what is heard (above the band's noise) and adds strong channels not listed, strongest first",[(r["khz"],r["call"],r["heard"]) for r in M]==
  [(95100,"",9),(88300,"KAAA-FM",6),(101500,"KTST",None)],M)
t("the scan's channels: FM 88.1-107.9 every 200 kHz, AM 530-1700 every 10",len(BCM.scan_steps("FM"))==100 and BCM.scan_steps("AM")[:2]==[530,540] and len(BCM.scan_steps("AM"))==118)

keep([A])
cmd(a="freq",hz=7100000); cmd(a="mode",mode="USB"); time.sleep(.6)
r=rx(op="on",kind="bcast"); x=R()
t("Broadcast chosen with no station yet: receive mode on, the radio left in DIG",r[0]==200 and x["on"] and x["kind"]=="bcast" and x["bc_khz"]==0,(r,x.get("bc_khz")))
time.sleep(3); t("... and it stays on (the radio's DIG is what it expects until a station is picked)",R()["on"])
rx(op="set",bc_grid="not a grid"); t("a bad grid square is not kept",R()["bc_grid"]=="")
rx(op="set",bc_call="N0CALL"); REQS.clear()
r=rx(op="bc_lookup"); w=waitfor(lambda: not R()["bc"]["busy"] and R()["bc"]["at"],15); b=R()["bc"]
t("Find stations: the call sign's licence gives the place",r[0]==200 and w is not None and b["loc"]["grid"]=="EM09aa" and b["loc"]["from"]=="N0CALL" and "TESTVILLE" in b["loc"]["where"],b)
t("... FM, AM and shortwave lists",b["n"]=={"FM":2,"AM":2,"SW":3},b["n"])
t("... Wikidata asked about that place (to about 1 km), Wikipedia for the articles",any(q.startswith("/sparql") and "Point%28-98.00%2039.00%29" in q for q in REQS) and any(q.startswith("/w/api.php") for q in REQS),REQS)
j=req(A,"/api/bcast?band=FM")[1]; t("the FM list, nearest first",[r["call"] for r in j["list"]]==["KAAA-FM","KTST"],j)
j=req(A,"/api/bcast?band=SW")[1]; t("shortwave on the air now: English, aimed at the Americas (the default)",[r["call"] for r in j["list"]]==["Test World Radio"],j)
rx(op="set",bc_lang="",bc_americas=False); j=req(A,"/api/bcast?band=SW")[1]
t("... all languages, everywhere",sorted(r["call"] for r in j["list"])==["Test China Radio","Test Habana","Test World Radio"],j)
r=rx(op="bc_tune",band="FM",khz=101500); time.sleep(.8); x=st(A)
t("an FM station picked: tuned, in WFM",r[0]==200 and raw("f")=="101500000" and raw("m").split()[0]=="WFM" and x["rx"]["on"] and x["rx"]["bc_band"]=="FM",(r,raw("f"),raw("m")))
time.sleep(3); t("... and receive mode stays on in WFM",R()["on"] and R()["kind"]=="bcast")
r=rx(op="bc_tune",band="AM",khz=1410); time.sleep(.8)
t("an AM station: tuned, in AM",r[0]==200 and raw("f")=="1410000" and raw("m").split()[0]=="AM",(r,raw("f"),raw("m")))
r=rx(op="bc_tune",band="SW",khz=9555); time.sleep(.8)
t("a shortwave station: tuned, in AM",r[0]==200 and raw("f")=="9555000" and raw("m").split()[0]=="AM",(r,raw("f"),raw("m")))
t("a frequency outside the band refused",rx(op="bc_tune",band="FM",khz=1410)[0]==409)
r=req(A,"/api/ptt",{"on":True,"start":True}); time.sleep(.5); x=st(A); req(A,"/api/ptt",{"on":False})
t("nothing is transmitted in broadcast receive",r[0]==409 and not x["keyed"] and "receive-only" in r[1].get("error",""),r)
rx(op="set",bc_grid="FN31pr"); REQS.clear(); rx(op="bc_lookup"); waitfor(lambda: not R()["bc"]["busy"],15); b=R()["bc"]
t("a grid square typed in is used instead of the call sign",b["loc"]["from"]=="grid" and b["loc"]["grid"]=="FN31pr" and not any(q.endswith("/json") for q in REQS)
  and any("Point%28-72.71%2041.73%29" in q for q in REQS),(b["loc"],REQS))
rx(op="set",bc_grid="",bc_call="K0NONE"); rx(op="bc_lookup"); waitfor(lambda: not R()["bc"]["busy"],15); b=R()["bc"]
t("a call sign with no licence: said so, the lists kept",b["err"] and "no licence" in b["err"] and b["n"]["FM"]==2,b)
t("kept across a restart of the page",json.load(open("bcast.json"))["loc"]["grid"]=="FN31pr")
# the band scan: each channel tuned and the S-meter read, then the station picked before tuned again
rx(op="bc_tune",band="AM",khz=1410); time.sleep(.5)
r=rx(op="bc_scan",band="FM"); time.sleep(1.5); x=R()["bc"]["scan"]
t("a scan of the FM band starts (in WFM, on the band)",r[0]==200 and x["band"]=="FM" and x["of"]==100 and raw("m").split()[0]=="WFM" and 88e6<=int(raw("f"))<=108e6,(r,x,raw("m"),raw("f")))
time.sleep(1.5); t("... receive mode stays on while it scans",R()["on"] and R()["kind"]=="bcast")
w=waitfor(lambda: not R()["bc"]["scan"]["band"],80); x=R()["bc"]["scan"]
t("... done: every channel read, then back on the station picked before (AM 1410)",w is not None and x["pos"]==100 and x["at"]["FM"]>0 and raw("f")=="1410000" and raw("m").split()[0]=="AM",(x,raw("f"),raw("m")))
t("... kept across a restart",len(json.load(open("bcast.json"))["scan"]["FM"])==100)
j=req(A,"/api/bcast?band=FM")[1]; t("the FM list says what was heard (a dummy radio: nothing above the noise)",all("heard" in r for r in j["list"]),j)
t("a scan needs Broadcast on, and FM or AM",rx(op="bc_scan",band="SW")[0]!=200)
r=rx(op="bc_scan",band="AM"); time.sleep(2); r2=rx(op="bc_tune",band="FM",khz=101500); time.sleep(1); x=R()["bc"]["scan"]
t("a station picked during a scan: the scan stops, the station is tuned",r[0]==200 and r2[0]==200 and not x["band"] and x["pos"]<118 and raw("f")=="101500000" and raw("m").split()[0]=="WFM",(r2,x,raw("f")))
r=rx(op="bc_scan",band="AM"); time.sleep(2); rx(op="bc_scan_stop"); time.sleep(1.5); x=R()["bc"]["scan"]
t("... Stop scan stops it, back on the station",not x["band"] and raw("f")=="101500000",(x,raw("f")))
# Wide listening: the radio is left alone (its CAT line ticks into the raw audio), read once a minute
class Ear:
    def __init__(self,full):
        self.go=True; self.c=http.client.HTTPConnection("127.0.0.1",W,timeout=10,source_address=(A,0)); self.c.request("GET","/api/audio"+("?full=1" if full else ""),headers={"Host":"127.0.0.1"}); self.r=self.c.getresponse()
        self.th=threading.Thread(target=self.run,daemon=True); self.th.start()
    def run(self):
        while self.go and self.r.read(960): pass
        self.r.close(); self.c.close()
    def stop(self): self.go=False; self.th.join(5)
def ages(sec):
    L=[]; t0=time.time()
    while time.time()-t0<sec: L.append(st(A)["rig_age"]); time.sleep(.25)
    return L
time.sleep(2.5); e=Ear(False); time.sleep(2); g=ages(5); t("Standard listening on Broadcast: read as before",max(g)<2 and st(A)["rig_quiet"] is False,g); e.stop()
e=Ear(True); time.sleep(2); g=ages(13); t("Wide listening on Broadcast: the radio is left alone",st(A)["rig_quiet"] is True and g[-1]>12 and sorted(g)==g,g)
cmd(a="smeter",on=True); time.sleep(2); g=ages(4); t("... Live S-meter: read twice a second again",max(g)<2 and not st(A)["rig_quiet"],g); cmd(a="smeter",on=False); time.sleep(3)
r=rx(op="bc_tune",band="FM",khz=88300); time.sleep(1); t("... a station picked meanwhile is tuned and shown",r[0]==200 and raw("f")=="88300000" and st(A)["rig"]["freq"]==88300000,(r,raw("f")))
time.sleep(4); e.stop(); time.sleep(4); g=ages(3); t("... listening stopped: read as before",max(g)<2 and not st(A)["rig_quiet"],g)
cmd(a="mode",mode="USB"); time.sleep(.8); t("another mode chosen: receive mode off",not R()["on"])
srv.shutdown()
print(f"{ok} passed, {bad} failed")
