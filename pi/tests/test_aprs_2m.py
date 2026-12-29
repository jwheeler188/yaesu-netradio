exec(open("test_aprs_hf.py").read().split('f=full()["settings"]')[0])
# The 2 m feed from another radio: shown on the page, and it must never make this radio send. HF runs with sending allowed here.
import socket
F=socket.create_connection(("127.0.0.1",18110)); 
def m2(*l): F.sendall(("\n".join(l)+"\n").encode("latin-1"))
def st1(c): return next((s for s in full()["stations"] if s["call"]==c),None)
t("feed shown as connected, APRS off",waitfor(lambda: full()["m2"]["on"]))
m2("N0CALL-1>APRS,N0CALL-3*:!3940.00N/10500.00W-two metres"); t("station shown with APRS off, marked 2 m",waitfor(lambda: st1("N0CALL-1")) and st1("N0CALL-1")["m2"] and st1("N0CALL-1")["path"]=="N0CALL-3*",st1("N0CALL-1"))
ap(op="set",call="W5PL-10",grid="DM79mp",show_is=False); ap(op="set",link="vara-hf",hf_freq=14083500,hf_listen=False,hf_beacon=0)
r=ap(op="start"); t("HF running, allowed to send",r[0]==200 and waitfor(lambda: "talking to xara" in open("log_test_aprs_2m.txt").read(),20) and not S()["aprs"]["listen"],r)
m2("N0CALL-1>APRS::W5PL-10  :Hello on two{51","N0CALL-1>APRS::W5PL-10  :Hello on two{51","N0CALL-1>APRS::W5PL-10  :?APRSP","N0CALL-1>APRS::W5PL-10  :ack1","N0CALL-1>APRS::BLN1     :net tonight","W5PL-10>APRS,N0CALL-3*:=3940.00N/10500.00W-us")
t("message shown once, marked 2 m",waitfor(lambda: len(full()["msgs"])==2) and [m["src"] for m in full()["msgs"]]==["2m","2m"],full()["msgs"])
t("bulletin shown",any(b["text"]=="net tonight" and b["src"]=="2m" for b in full()["bulletins"]))
time.sleep(8); t("NOTHING was sent because of 2 m packets",sent()==[] and not any(p["src"]=="tx" for p in full()["packets"]),sent())
t("our own call heard on 2 m is no echo and no station",full()["echo"] is None and st1("W5PL-10") is None)
r=ap(op="send",to="n0call-1",text="Hi"); waitfor(lambda: sent()); m=[m for m in full()["msgs"] if m["dir"]=="out"][-1]
m2(f"N0CALL-1>APRS::W5PL-10  :ack{m['msgno']}"); time.sleep(1.5); t("an ack heard on 2 m does not mark an HF message delivered",[m for m in full()["msgs"] if m["dir"]=="out"][-1]["state"]!="acked")
hear("N0CALL-5>APRS::W5PL-10  :On HF{52"); t("HF messages are still acknowledged (the check above can fail)",waitfor(lambda: any("ack52" in l for l in sent())),sent())
hear("N0CALL-1>APRS:!3940.00N/10500.00W-now on HF"); t("heard on HF since: no longer marked 2 m",waitfor(lambda: not st1("N0CALL-1")["m2"]))
n=full()["m2"]["n"]; m2("","rubbish","x"*9000,"\x00\xff>:","N0CALL-7>APRS:"); m2("N0CALL-8>SP0P3W,WIDE2*:`{@4l#\x1f>[/\"4Q}"); t("rubbish is skipped, the next packet still works",waitfor(lambda: st1("N0CALL-8")),full()["m2"])
F.settimeout(1)
try: got=F.recv(10)
except TimeoutError: got=None
t("nothing is ever written back",got is None)
F.close(); t("shown as disconnected",waitfor(lambda: not full()["m2"]["on"]))
ap(op="stop"); waitfor(lambda: not S()["aprs"]["on"]); time.sleep(1)
t("2 m stations are saved","N0CALL-8" in json.load(open("aprs-stations.json"))["stations"])
t("no tracebacks",open("log_test_aprs_2m.txt").read().count("Traceback")==0)
keepalive.on=False; print(f"{ok} passed, {bad} failed")
