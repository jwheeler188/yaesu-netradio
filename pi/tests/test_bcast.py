src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# Receive > Broadcast: FM / AM stations near you (FCC) and shortwave on the air now (EiBi). run_all.sh sets FT897_BC_BASE: a
# little server here stands in for callook.info, the FCC queries and eibispace.de (made-up stations, a made-up licence).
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
def fm_line(call,mhz,city,km,erp): return (f"|{call:<12}|{mhz:<6}MHz |FM |201 |ND  |{'':20}|A  |-  |LIC    |{city:<25}|KS |US |BLED-1 |{erp:<10}kW |{erp:<10}kW |1.0 |1.0 "
                                           f"|1 |N |39 |0 |0.0 |W |98 |0 |0.0 |TEST |{km:>7.2f} km |{km*0.62:>7.2f} mi |0.00 deg |1. m|1.0 m|- |0. |- | m|1 |x |y |")
def am_line(call,khz,dn,city,km,kw): return (f"|{call:<12}|{khz:<6}kHz |AM |    |{dn:<4}|{'Daytime' if dn=='DAY' else 'Nighttime':<20}|B  |-  |LIC    |{city:<25}|KS |US |BL-1 "
                                             f"|{kw:<7}kW |Directional|A |- |1 |N |39 |0 |0.0 |W |98 |0 |0.0 |TEST |{km:>7.2f} km |{km*0.62:>7.2f} mi |0.00 deg |1 |x |y |")
FM="\n".join([fm_line("KTST",101.5,"FARTOWN",40.2,"50."),fm_line("KAAA-FM",88.3,"TESTVILLE",3.1,"0.5")])+"\n"
AM="\n".join([am_line("KXYZ",1410,"DAY","TESTVILLE",5.0,"5.0"),am_line("KXYZ",1410,"NIG","TESTVILLE",5.0,"1.0"),am_line("KQRS",720,"DAY","FARTOWN",80.0,"10.0")])+"\n"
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
                else FM if p=="/fcc-bin/fmq" else AM if p=="/fcc-bin/amq" else EIBI if p.startswith("/dx/sked-") else None)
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
t("FCC answers: nearest first, an AM station's day and night as one",[r["call"] for r in BCM.fcc_parse(FM,"FM")]==["KAAA-FM","KTST"] and
  (lambda a:a[0]["call"]=="KXYZ" and a[0]["power"]=="5.0 kW" and a[0]["night"]=="1.0 kW" and len(a)==2)(BCM.fcc_parse(AM,"AM")),BCM.fcc_parse(AM,"AM"))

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
t("... the FCC asked about that place (to about 1 km)",any("fmq" in q and "dlat2=39" in q and "dlon2=98" in q and "EW=W" in q for q in REQS) and any("amq" in q for q in REQS),REQS)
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
  and any("dlat2=41" in q and "dlon2=72" in q for q in REQS),(b["loc"],REQS))
rx(op="set",bc_grid="",bc_call="K0NONE"); rx(op="bc_lookup"); waitfor(lambda: not R()["bc"]["busy"],15); b=R()["bc"]
t("a call sign with no licence: said so, the lists kept",b["err"] and "no licence" in b["err"] and b["n"]["FM"]==2,b)
t("kept across a restart of the page",json.load(open("bcast.json"))["loc"]["grid"]=="FN31pr")
cmd(a="mode",mode="USB"); time.sleep(.8); t("another mode chosen: receive mode off",not R()["on"])
srv.shutdown()
print(f"{ok} passed, {bad} failed")
