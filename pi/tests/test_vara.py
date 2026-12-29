src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# The VARA page: packets through xara (the bridge's own, other KISS clients' through the pass-through on 18100, what xara hears),
# decoded (APRS, Reticulum announce), the live log, the receive filter file for the modem, and the monitor's sessions (fed JSON records
# directly). ap_fake.py stands in for xara: nothing is transmitted and no sound card is needed.
sys.path.insert(0,"."); import ft897_vmon as vm, ft897_aprs as aprs
A=os.environ.get("FT897_TEST_IP","127.0.0.2")
def ap(**j): return req(A,"/api/aprs",j)
def va(**j): return req(A,"/api/vara",j)
def V(since=0): return req(A,f"/api/vara?since={since}")[1]
def S(): return st(A)
def sent(): return open("ap_sent.txt").read().splitlines() if os.path.exists("ap_sent.txt") else []
def hear(*l):
    open("ap_hear.t","w").write("\n".join(l)+"\n"); os.replace("ap_hear.t","ap_hear.txt")
def waitfor(fn,sec=10):
    t0=time.time()
    while time.time()-t0<sec:
        r=fn()
        if r: return r
        time.sleep(.2)
    return None
def keepalive():
    while keepalive.on:
        try: S()
        except OSError: pass
        time.sleep(2)
keepalive.on=True; threading.Thread(target=keepalive,daemon=True).start()
for f in ("ap_sent.txt","ap_hear.txt","ap_args.json"):
    if os.path.exists(f): os.remove(f)
# a Reticulum announce for "W5PL Radio" (LXMF-style app data: msgpack [name, stamp cost])
dest=bytes(range(16)); app=b"\x92\xc4\x0aW5PL Radio\xc0"
ann=bytes([0x01,0])+dest+bytes([0])+bytes(64)+bytes(10)+bytes(10)+bytes(64)+app
r=vm.rns_decode(ann)
t("Reticulum announce decoded: type, destination, name",r and r["type"]=="announce" and r["dest"]==dest.hex() and r.get("name")=="W5PL Radio",r)
_ann=bytes([0x01,2])+bytes(range(16))+b"\x00"+bytes(64+10+10+64)
_st=b"\xc1\x00"+bytes(range(16))                                       # RNS 1.6 announce stamp, 18 bytes
t("announce names with the RNS 1.6 stamp: plain text and msgpack",vm.rns_decode(_ann+b"Test Node"+_st).get("name")=="Test Node" and vm.rns_decode(_ann+b"\x92\xc4\x09Test Node\xc0"+_st).get("name")=="Test Node" and "name" not in vm.rns_decode(_ann+_st))
t("a packet with access codes shows no hop count","hops" not in vm.rns_decode(b"\x81\x55"+bytes(40)))
t("not Reticulum: too short, or an 'announce' too short to be one",vm.rns_decode(b"\x01\x00abc") is None and vm.rns_decode(bytes(range(1,40))) is None)
# OpenQTC frames made by OpenQTC's own code (station/src/view.rs `explain`): the same words. The brief one names its
# addressee by check bytes only: known from the frame before
qf=lambda h: vm.decode(2,bytes.fromhex(h))
QT=(("2057314157805077610309004d6953c91df67147ac","W1AW is on the air in LH98 and lists 1 it hears, introduces Q0AAA in DK59",None),
    ("2c51314242871170208000079270a680","Q1BB-7 to Q1BB-7: got part 8, send the rest",None),
    ("2251324343434343801170208000070102","Q2CCCCC agrees with Q1BB-7 on channel 2",None),
    ("27513041414180116c10410000f2f9000000ffff","Q0AAA asks Q0AAA for its location",None),
    ("2d4e3043414c4c8fe5c4c826f3d607a12048d7e84b4a87f9b76705aa6c2bd475","N0CALL-15 to Q2CCCCC: message from N0CALL-15 for Q2CCCCC","Two lines\nGrüße"))
vm.openqtc.KNOWN.clear(); r=[qf(h) for h,_,_ in QT]
t("OpenQTC packets by name, not as Reticulum",all(d["proto"]=="OpenQTC" and d["sum"]==s and d.get("text")==x for d,(_,s,x) in zip(r,QT)),r)
vm.openqtc.KNOWN.clear(); t("OpenQTC: an addressee whose call sign was not heard yet",qf(QT[-1][0])["sum"]=="N0CALL-15 to a station not known here: a message")
t("a damaged OpenQTC frame and a Reticulum announce are not OpenQTC",all((vm.openqtc.decode(b) is None) for b in (bytes.fromhex("2a413142801170208000070101"),ann,b"",b"\x20")) and vm.decode(2,ann)["proto"]=="Reticulum")
k=vm.Kiss(); fr=k.feed(b"\xc0\x02a\xdb\xdcb\xc0\xc0\x00xy\xc0")
t("KISS frames of every type, unescaped",fr==[(2,b"a\xc0b"),(0,b"xy")],fr)
t("filter off: no effects; on: passband and notch",vm.filter_fx(vm.FDEF)==[] and vm.filter_fx(dict(vm.FDEF,on=True,n1=True))==["sinc","-t","100","1200-1800","bandreject","1500","60h"])
c=vm.filter_clean({"on":True,"low":2000,"high":2050,"n1_w":9999,"on2":1})
t("filter settings kept sane (200 Hz passband at least, widths in range)",c["high"]-c["low"]>=200 and c["n1_w"]==400,c)
# the monitor: sessions from xara-monitor's JSON records
H=vm.Hub(); M=vm.Monitor(H,"/nonexistent")
for rec in ({"t":"cq","unix":100,"call":"N0CALL","bw":"500","text":"CQ N0CALL 500"},
            {"t":"header","unix":101,"call":"N0CALL","answerer":"W1AW","encryption":0,"text":"HEADER"},
            {"t":"payload","unix":102,"sender":"caller","status":"data","data":"[WL2K-5.0-B2FWIHJM$]\r;PQ: 12345678\rFC EM ABCDEF123456 812 500 0\rF> 3C\r"},
            {"t":"payload","unix":103,"sender":"answerer","status":"data","data":"FS Y\r"},
            {"t":"payload","unix":104,"sender":"caller","status":"data","data":"\x01\x18Weather report\x000\x00\x02\xfa"+"".join(chr(x) for x in range(128,200))},
            {"t":"payload","unix":105,"sender":"answerer","status":"data","data":"Hello from VarAC, 73\r"},
            {"t":"link_end","unix":106,"caller":"N0CALL","answerer":"W1AW","why":"disconnect","text":"link ended"}):
    M.handle(rec)
s=M.view()["sessions"]
t("monitor: one session, caller and answerer, ended",len(s)==1 and s[0]["caller"]=="N0CALL" and s[0]["answerer"]=="W1AW" and s[0]["ended"]==106,s)
t("monitor: Winlink B2F lines and the message subject",s and s[0]["kind"]=="Winlink" and "N0CALL: FC EM ABCDEF123456 812 500 0" in s[0]["b2f"] and "W1AW: FS Y" in s[0]["b2f"] and s[0]["b2f"].index("W1AW: FS Y")>s[0]["b2f"].index("N0CALL: F> 3C") and s[0]["subjects"]==["Weather report"],s and (s[0]["b2f"],s[0]["subjects"]))
t("monitor: readable text kept, compressed data summarised",s and any("Hello from VarAC" in m.get("text","") for m in s[0]["msgs"]) and any("compressed message" in m.get("text","") for m in s[0]["msgs"]),s and s[0]["msgs"])
t("monitor: the CQ and the session start are in the packet list",[x["sum"] for x in H.since(0)["items"]]==["CQ N0CALL · 500 Hz","session N0CALL → W1AW"],H.since(0)["items"])
# a KISS broadcast: its pieces (payloads of an unknown sender) aren't a session, the whole packet is one item
H2=vm.Hub(); M2=vm.Monitor(H2,"/nonexistent"); ax="".join(chr(x) for x in aprs.ax25_encode("N0CALL","APRS",[],">testing"))
for rec in ({"t":"unproto","unix":200,"text":"UNPROTO"},{"t":"payload","unix":201,"sender":None,"status":"data","data":ax[:20]},
            {"t":"payload","unix":202,"status":"data","data":ax[20:]},{"t":"kiss","unix":203,"cmd":0,"data":ax}): M2.handle(rec)
it=H2.since(0)["items"]
t("monitor: a broadcast makes no '? to ?' session, only its packet",M2.view()["sessions"]==[] and len(it)==1 and it[0]["proto"]=="APRS",(M2.view()["sessions"],it))
M2.handle({"t":"header","unix":210,"call":"N0CALL","answerer":"W1AW","text":"H"}); M2.handle({"t":"payload","unix":211,"sender":None,"status":"data","data":"hello\r"})
t("monitor: a real session after a broadcast still gets its text",len(M2.view()["sessions"])==1 and M2.view()["sessions"][0]["msgs"][0].get("text","").startswith("hello"),M2.view()["sessions"])
# compressed text heard halfway through a connection (xara-monitor hands it over packed), a message in two frames, reconnects
import ft897_vtext as vtext
P1,P2=(bytes.fromhex(x) for x in ("15b7f7af2ac975253d6493b24a58d1843c939a19f079deeebee60299a34e76d1c440","3059e75079dbf7fb4eaa80")); lat=lambda b:b.decode("latin-1")
FULL="62 The weather here is fine, about 20 degrees and a light wind today."
t("text compression: both frames unpacked",(vtext.unpack(P1)+vtext.unpack(P2)).decode()==FULL,(vtext.unpack(P1),vtext.unpack(P2)))
t("text compression: nothing, or what isn't it, gives None",vtext.unpack(b"") is None and vtext.unpack(b"\x00") is None and vtext.unpack(b"\xff\xff") is None)
pay=lambda u,d,last=None,**k: dict({"t":"payload","unix":u,"sender":"caller","status":"data","data":d,"last":last,"compressed":False},**k)
M3=vm.Monitor(vm.Hub(),"/nonexistent")
for rec in (pay(300,lat(P1),compressed=True),pay(305,lat(P2),5,compressed=True),{"t":"link_end","unix":310,"caller":"?","answerer":"#04363C","why":"new connect","text":"x"},
            {"t":"link_end","unix":320,"caller":"?","answerer":"#04363C","why":"new connect","text":"x"},pay(330,"Second one",5),pay(340,"(third) ",None),pay(345,"goes on",5)): M3.handle(rec)
S3=M3.view()["sessions"]
t("joined halfway: unpacked, its two frames one message, one session over reconnects",len(S3)==1 and [m.get("text") for m in S3[0]["msgs"]]==[FULL,"Second one","(third) goes on"],S3)
M3.handle(pay(2000,"Much later",5)); S3=M3.view()["sessions"]
t("quiet for long: another session, the first is kept",len(S3)==2 and S3[0]["msgs"][0]["text"]=="Much later" and S3[1]["msgs"][0]["text"]==FULL,S3)
M4=vm.Monitor(vm.Hub(),"/nonexistent"); hd={"t":"header","call":"N0CALL","answerer":"W1AW","text":"H"}
for rec in (dict(hd,unix=400),pay(401,"already text",5,compressed=True),{"t":"link_end","unix":402,"caller":"N0CALL","answerer":"W1AW","text":"x"},dict(hd,unix=410),pay(411,lat(P1),5,compressed=True)): M4.handle(rec)
S4=M4.view()["sessions"]
t("the same two connect again: both sessions stay",len(S4)==2 and S4[1]["msgs"][0]["text"]=="already text" and len({x["id"] for x in S4})==2,S4)
t("... and a connection heard from its start is left as xara-monitor gives it","bytes" in S4[0]["msgs"][0]["text"],S4[0]["msgs"])
# the live bridge
v=V(); t("the page gets the bridge's start id",bool(v.get("boot")) and v["boot"]==V()["boot"]); t("page and its data",req(A,"/vara")[0]==200 and not v["aprs"]["on"] and v["filter"]["on"] is False and v["clients"]==[],v.get("aprs"))
r=va(op="filter",filter={"on":True,"low":1150,"high":1850,"n1":True,"n1_f":1490,"n1_w":40})
j=json.load(open("xara-state/modem-filter.json")) if os.path.exists("xara-state/modem-filter.json") else {}
t("filter saved and written for the modem's audio link",r[0]==200 and j.get("on") and j.get("n1_f")==1490 and V()["fx"]==["sinc","-t","100","1150-1850","bandreject","1490","40h"],(r,j))
t("monitor refused when xara-monitor is missing",va(op="mon_start")[0]==409)
t("unknown command refused",va(op="nope")[0]==409)
ap(op="set",call="W5PL-10",grid="DM79mp",show_is=False,link="vara-hf",hf_freq=7083500,hf_listen=True)
talks=lambda: open("log_test_vara.txt").read().count("talking to xara")
r=ap(op="start"); w=waitfor(lambda: talks()==1,20); o=json.load(open("ap_args.json"))
t("xara on its own KISS port; the audio link gets the filter file",r[0]==200 and w and o[o.index("--kiss-port")+1]=="18109",o)
v=V(); t("page: APRS over VARA HF, listen only",v["aprs"]["on"] and v["aprs"]["hf"] and v["aprs"]["listen"],v["aprs"])
# another program on the KISS port, as APRStac or Reticulum through the station's tunnel
cl=socket.create_connection(("127.0.0.1",18100),timeout=5)
waitfor(lambda: V()["clients"],5)
t("the client shows as connected",len(V()["clients"])==1,V()["clients"])
cl.sendall(aprs.kiss_wrap(aprs.ax25_encode("W5PL-4","APRTAC",[],":N0CALL   :hi there{7")))
cl.sendall(aprs.kiss_wrap(ann).replace(b"\xc0\x00",b"\xc0\x02",1))
w=waitfor(lambda: [x for x in V()["items"] if x.get("way")=="tx"] if len([x for x in V()["items"] if x.get("way")=="tx"])>=2 else None,8)
tx=w or []
t("what the client sends: shown, decoded, marked not sent (listen only)",len(tx)==2 and tx[0]["proto"]=="APRS" and "hi there" in tx[0].get("text","") and tx[1]["proto"]=="Reticulum" and tx[1].get("name")=="W5PL Radio" and all("Listen only" in x.get("note","") for x in tx),tx)
t("... and passed on to xara unchanged",waitfor(lambda: any("W5PL-4>APRTAC::N0CALL   :hi there{7" in x for x in sent()),5),sent())
hear("N0CALL>APRS:>on the air","RAW "+ann.hex())
rx=waitfor(lambda: [x for x in V()["items"] if x.get("way")=="rx"] if len([x for x in V()["items"] if x.get("way")=="rx"])>=2 else None,8) or []
t("what xara hears: listed once, decoded",len(rx)==2 and rx[0]["proto"]=="APRS" and rx[0]["src"]=="N0CALL" and rx[1]["proto"]=="Reticulum" and rx[1].get("name")=="W5PL Radio",rx)
cl.settimeout(3); got=b""
try:
    while got.count(b"\xc0")<4: got+=cl.recv(4096)
except OSError: pass
k=vm.Kiss(); kinds=[x[0] for x in k.feed(got)]
t("... and reaches the client too, raw frames included",kinds==[0,2],(kinds,got[:60]))
lg=V()["logs"]
t("log: xara's lines and the bridge's notes",any(l["src"]=="xara" for l in lg) and any(l["src"]=="bridge" and "connected" in l["text"] for l in lg),lg[-5:])
n=V()["last"]; t("since: only what is new",V(n)["items"]==[] and V(n)["logs"]==[])
cl.close(); waitfor(lambda: not V()["clients"],5); t("client gone from the list",V()["clients"]==[])
ap(op="stop"); waitfor(lambda: not S()["aprs"]["on"],10); time.sleep(1)
def is_open(p):
    try: socket.create_connection(("127.0.0.1",p),timeout=2).close(); return True
    except OSError: return False
t("APRS stopped: port 18100 closed",waitfor(lambda: not is_open(18100),3))
px=vm.KissProxy(vm.Hub(),18177,18178); px.start(); time.sleep(.3); px.stop(); time.sleep(.2)
try: px.start(); again=True; time.sleep(.2); px.stop()
except OSError as e: again=str(e)
t("the KISS port can be opened again right after it was closed",again is True,again)
t("clear",va(op="clear")[0]==200 and V()["items"]==[])
keepalive.on=False
log=open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read(); t("no tracebacks",log.count("Traceback")==0)
print(f"{ok} passed, {bad} failed")
