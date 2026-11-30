src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# The packet terminal (connected-mode AX.25 through Dire Wolf's AGW port), with tests/pk_fake.py standing in for Dire Wolf
# (run_all.sh sets FT897_PK_FAKE): a pretend BBS TSTBBS, and TSTNON that never answers.
A="127.0.0.2"
def cmd(**j): return req(A,"/api/cmd",j)
def pk(**j): return req(A,"/api/packet",j)
def P(): return st(A)["packet"]
def waitfor(fn, sec):
    t0=time.time()
    while time.time()-t0<sec:
        if fn(): return time.time()-t0
        time.sleep(.1)
    return None

keep([A])
cmd(a="freq",hz=7070000); cmd(a="mode",mode="USB"); time.sleep(.6)
x=P(); t("off at first, nothing missing",x["on"] is False and not x["missing"],x)
t("start without a call sign refused",pk(op="start")[0]==409)
t("a bad call sign refused",pk(op="set",call="not a call")[0]==409 and P()["call"]=="")
t("HF refused (1200 baud packet is for VHF / UHF FM)",pk(op="set",freq=14105000)[0]==409 and P()["freq"]==145010000)
t("digipeaters: at most 7 good call signs",pk(op="set",via="A,B,C,D,E,F,G,H")[0]==409 and pk(op="set",via="WIDE1-1, TSTDGI-7")[0]==200 and P()["via"]=="WIDE1-1,TSTDGI-7")
t("settings kept",pk(op="set",call="n0call",freq=145010000,target="TSTBBS",via="")[0]==200 and (lambda y:y["call"]=="N0CALL" and y["target"]=="TSTBBS")(P()))
t("connect refused before start",pk(op="connect")[0]==409)
r=pk(op="start"); x=st(A)
t("started: the radio on the packet frequency in FM, simplex",r[0]==200 and x["packet"]["on"] and x["rig"]["freq"]==145010000 and x["rig"]["mode"]=="FM" and x["rpt"]["shift"]=="0" and x["rpt"]["mode"]=="none",(r,x["rig"],x["rpt"]))
t("... other modes refused while it has the radio",cmd(a="mode",mode="DKB")[0]==409 and cmd(a="mode",mode="DFL")[0]==409 and "packet terminal" in str(cmd(a="mode",mode="DRX")[1]))
t("... APRS refused while it runs",req(A,"/api/aprs",{"op":"start"})[0]==409)
r=pk(op="connect",target="TSTBBS",via="WIDE1-1")
t("connect via a digipeater",r[0]==200 and waitfor(lambda: (P()["conn"] or {}).get("call")=="TSTBBS",5) is not None,(r,P()["conn"]))
x=P(); t("... the BBS banner shows, and the path went to Dire Wolf",x["term"].count("Welcome to the test BBS (via WIDE1-1)")==1 and "*** CONNECTED With Station TSTBBS" in x["term"],x["term"][-200:])
t("... our SABM and a beacon heard in the monitor",any("SABME" in l and "Via WIDE1-1" in l for l in x["mon"]) and any("BEACON" in l for l in x["mon"]),x["mon"])
t("a second connect refused while connected",pk(op="connect",target="TSTBBS")[0]==409)
t("settings that need a restart refused while connected",pk(op="set",freq=145030000)[0]==409)
r=pk(op="send",text="L"); t("a line typed goes out and the BBS answers",r[0]==200 and waitfor(lambda: "you said: L" in P()["term"],3) is not None,P()["term"][-120:])
pk(op="send",text="BYE"); t("BYE: the BBS disconnects",waitfor(lambda: P()["conn"] is None and "DISCONNECTED From Station TSTBBS" in P()["term"],3) is not None,P()["term"][-120:])
t("send refused when not connected",pk(op="send",text="x")[0]==409)
pk(op="connect",target="TSTNON",via="")
t("a station that never answers: retry-out, not connected",waitfor(lambda: "RETRYOUT With TSTNON" in P()["term"] and P()["conn"] is None and not P()["connecting"],5) is not None,P()["term"][-120:])
pk(op="connect",target="TSTBBS"); waitfor(lambda: P()["conn"],5)
t("disconnect",pk(op="disconnect")[0]==200 and waitfor(lambda: P()["conn"] is None,3) is not None)
t("clear empties the terminal",pk(op="clear")[0]==200 and P()["term"]=="" and P()["mon"]==[])
# heard here, and the Winlink gateways nearby (from a small made-up copy of Pat's list; position from the APRS grid DM79mp)
def D(): return st(A)["packet"]["dir"]
h=next((x for x in D()["heard"] if x["call"]=="TSTBCN"),None)
t("a station heard is listed (its beacon: a node / BBS kind)",h is not None and h["kind"]=="node" and h["freq"]==145010000 and h["dest"]=="BEACON",D()["heard"])
t("... not ourselves",not any(x["call"]=="N0CALL" for x in D()["heard"]))
r=pk(op="use",call="TSTBCN",freq=145010000); t("Use: it becomes the station to connect to",r[0]==200 and P()["target"]=="TSTBCN",r)
r=pk(op="use",call="TSTBCN",freq=146520000); t("... another frequency while running: saved, applies at the next start",r[0]==200 and "stop and start" in str(r[1]) and P()["freq"]==146520000,r)
pk(op="set",freq=145010000)
t("no gateway list yet: says so",D()["gw"]==[] and "gateway list" in D()["gw_err"],D()["gw_err"])
gw=lambda c,lat,lon,f,modes="Packet 1200",baud="1200": {"Callsign":c,"Latitude":lat,"Longitude":lon,"HoursSinceStatus":1,"GatewayChannels":[{"SupportedModes":modes,"Gridsquare":"DM79","Frequency":f,"OperatingHours":"00-23","Baud":baud}]}
json.dump({"Gateways":[gw("TSTGWA-10",39.70,-104.90,145090000),gw("TSTGWB-10",39.90,-105.10,446150000),gw("TSTHF-10",39.65,-104.95,7101200,"ARDOP 2000",""),
    gw("TSTNIN-10",39.66,-104.96,145090000,"Packet 9600","9600"),gw("TSTFAR-10",30.0,-95.0,145090000),gw("TSTBCN-10",39.80,-105.0,145030000)]},open(os.environ.get("FT897_RMSLIST","rmslist.json"),"w"))
req(A,"/api/aprs",{"op":"set","grid":"DM79mp"}); time.sleep(.3)
g=D()["gw"]; t("gateways nearby: 1200 baud packet on 2 m / 70 cm only, nearest first",[x["call"] for x in g]==["TSTGWA-10","TSTBCN-10","TSTGWB-10"],[(x["call"],x["km"]) for x in g])
t("... distance and bearing",g and 5<=g[0]["km"]<=10 and 30<=g[0]["az"]<=60,g[:1])
t("... marked heard when its call was heard on the air",[x["heard"] for x in g]==[False,True,False],[x["heard"] for x in g])
r=pk(op="gw_refresh"); t("Refresh (test mode: no download)",r[0]==200 and waitfor(lambda: not D()["refreshing"] and "test mode" in D()["note"],5) is not None,(r,D()["note"]))
t("... not again within 10 minutes",pk(op="gw_refresh")[1].get("note","").startswith("downloaded less"))
pk(op="heard_clear"); t("Clear forgets the stations heard",D()["heard"]==[] and not any(x["heard"] for x in D()["gw"]))
pk(op="connect",target="TSTBBS"); waitfor(lambda: P()["conn"],5)
r=pk(op="stop"); t("stop while connected: disconnects first, then stops",r[0]==200 and waitfor(lambda: not P()["on"],10) is not None and "DISCONNECTED" in P()["term"],P())
t("... other modes allowed again",cmd(a="mode",mode="USB")[0]==200)
print(f"{ok} passed, {bad} failed")
