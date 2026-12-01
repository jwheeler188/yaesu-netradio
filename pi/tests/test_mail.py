import base64, urllib.parse
src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# The Mail tab: Pat's mailbox through the bridge (Pat's API). The bridge is started with FT897_WL_FAKE=wl_fake.py (its fake Pat
# keeps a mailbox in xara-state/fake-mbox.json), FT897_MAIL_IDLE=12, --pat-port 18092 and the Winlink test's --xara / --pat.
def M(ip=A,path="",**j): return req(ip,"/api/mail"+path,j if j else None)
def mp(ip=A,**j): return req(ip,"/api/mail",j)
def get_raw(ip,path):
    c=http.client.HTTPConnection("127.0.0.1",W,timeout=15,source_address=(ip,0)); h={"Host":f"192.168.1.50:{W}"}
    if ip in ck: h["Cookie"]="ft897s="+ck[ip]
    c.request("GET",path,None,h); r=c.getresponse(); return r.status,dict(r.getheaders()),r.read()
def waitfor(fn,sec):
    t0=time.time()
    while time.time()-t0<sec:
        if fn(): return True
        time.sleep(.2)
    return False
def procs(): return subprocess.run(["pgrep","-f","wl_fake.py pat"],capture_output=True).stdout.split()
keep([A])
s,j=M(); t("state: no Pat yet, no sign-in needed (no passwords set)",s==200 and j["pat"]=="" and j["need_pw"] is False,j)
s,j=mp(op="open"); t("open without a call sign: refused",s==409 and "call sign" in j["error"],(s,j))
s,j=M(path="/in"); t("the mailbox without Pat: 503",s==503,(s,j))
req(A,"/api/winlink",{"op":"set","call":"n1aaa"})
s,j=mp(op="open"); t("open: the mail Pat starts",s==200 and j["pat"]=="mail",(s,j))
t("... with no radio, listeners or password in its settings",(lambda c:"hamlib_rigs" not in c and c["listen"]==[] and c["varahf"]["rig"]=="" and not c.get("secure_login_password") and c["mycall"]=="N1AAA")(json.load(open("pat-mail-config.json"))))
t("... one Pat",len(procs())==1,procs())
s,j=mp(op="open"); t("open again: the same Pat",s==200 and len(procs())==1)
s,j=M(path="/in"); L=j.get("list") or []
t("Inbox listed, newest first",s==200 and [m["mid"] for m in L]==["BBBB33334444","AAAA11112222"],(s,j))
t("... addresses flattened, files, unread",L and L[0]["from"]=="x@example.org" and L[0]["to"]==["N0CALL"] and L[0]["unread"] and [f["name"] for f in L[0]["files"]]==["RMS_Express_Form_ICS213.xml","notes.txt"] and "body" not in L[0],L[:1])
s,j=M(path="/in/BBBB33334444"); t("a message: body, and now read",s==200 and j["body"]=="See the form.\r\n" and j["unread"] is False,(s,j))
t("... read in the list too",not M(path="/in")[1]["list"][0]["unread"])
s,h,d=get_raw(A,"/api/mail/in/BBBB33334444/notes.txt")
t("attachment: downloaded, sandboxed",s==200 and d==b"hello" and h.get("Content-Disposition","").startswith("attachment") and h.get("Content-Security-Policy")=="sandbox" and h.get("Content-Type")=="application/octet-stream",(s,h))
s,j=M(path="/in/BBBB33334444/RMS_Express_Form_ICS213.xml?html=1"); t("a form as a page: sent as text for a sandboxed frame",s==200 and "rendered RMS_Express_Form_ICS213.xml" in j.get("html",""),(s,j))
t("unknown box, bad id, bad file name: 404",M(path="/nope")[0]==404 and M(path="/in/..%2F..%2Fx")[0]==404 and M(path="/in/BBBB33334444/..%2Fx")[0]==404 and M(path="/in/a/b/c")[0]==404)
s,j=M(path="/in/ZZZZ00000000"); t("a missing message: no file paths in the answer",s>=400 and "/" not in j.get("error","") and "no longer there" in j.get("error",""),(s,j))
s,j=M(path="/sent"); t("Sent listed",s==200 and [m["subject"] for m in j["list"]]==["Sent one"])
# compose
t("send: bad address refused",mp(op="send",to="not an address!",subject="x",body="y")[0]==400)
t("send: no subject refused",mp(op="send",to="n0aaa",subject="",body="y")[0]==400)
t("send: nobody refused",mp(op="send",to="",subject="x",body="y")[0]==400)
t("send: a two-line subject refused",mp(op="send",to="n0aaa",subject="a\nb",body="y")[0]==400)
t("send: a bad attachment name refused",mp(op="send",to="n0aaa",subject="x",body="y",files=[{"name":"../x","data":""}])[0]==400)
big=base64.b64encode(bytes(4_100_000)).decode(); t("send: attachments over 4 MB refused",mp(op="send",to="n0aaa",subject="x",body="y",files=[{"name":"b.bin","data":big}])[0]==400)
s,j=mp(op="send",to="n0aaa, n0bbb-10",cc="x@example.org",subject="Test message",body="one\ntwo",files=[{"name":"a b.txt","data":base64.b64encode(b"abc").decode()}])
o=M(path="/out")[1]["list"]
t("send: in the Outbox",s==200 and len(o)==1 and o[0]["to"]==["N0AAA","N0BBB-10"] and o[0]["cc"]==["x@example.org"] and o[0]["subject"]=="Test message" and o[0]["files"]==[{"name":"a b.txt","size":3}],(s,j,o))
t("... CRLF line ends and a date",(lambda m:m["body"]=="one\r\ntwo" and m["date"].endswith("Z"))(M(path="/out/"+o[0]["mid"])[1]))
s,j=mp(op="send",to="n0aaa",subject="Fwd: With a form",body="fyi",attach_from={"box":"in","mid":"BBBB33334444"})
o=M(path="/out")[1]["list"]; f=[m for m in o if m["subject"]=="Fwd: With a form"]
t("forward: the original's attachments go too",s==200 and f and [x["name"] for x in f[0]["files"]]==["RMS_Express_Form_ICS213.xml","notes.txt"],(s,j,f))
# move, unread, delete
t("move to the Outbox refused (it would be sent)",mp(op="move",box="in",mid="AAAA11112222",to="out")[0]==400)
s,j=mp(op="move",box="in",mid="AAAA11112222",to="archive"); t("move to the Archive",s==200 and [m["mid"] for m in M(path="/archive")[1]["list"]]==["AAAA11112222"] and len(M(path="/in")[1]["list"])==1,(s,j))
s,j=mp(op="read",box="archive",mid="AAAA11112222",read=False); t("mark unread",s==200 and M(path="/archive")[1]["list"][0]["unread"])
s,j=mp(op="delete",box="out",mid=f[0]["mid"]); t("delete",s==200 and len(M(path="/out")[1]["list"])==1,(s,j))
s,j=mp(op="delete",box="out",mid=f[0]["mid"]); t("delete again: an error, no paths",s>=400 and "/" not in j["error"],(s,j))
t("bad ops refused",mp(op="delete",box="nope",mid="X")[0]==400 and mp(op="what")[0]==400 and mp(op="read",box="in",mid="../x")[0]==400)
# sign-in: with a password set, Mail needs it; it never needs control of the radio
P=secrets.token_urlsafe(12)
s,j=req(A,"/api/admin",{"op":"setup","password":P}); t("administrator password set (A signed in)",s==200 and j["role"]=="admin",(s,j))
s,j=M(B); t("B: state says sign in",s==200 and j["need_pw"] is True)
t("B: the mailbox, a message and an attachment refused",M(B,"/in")[0]==401 and M(B,"/in/BBBB33334444")[0]==401 and get_raw(B,"/api/mail/in/BBBB33334444/notes.txt")[0]==401)
t("B: open, send and delete refused",mp(B,op="open")[0]==401 and mp(B,op="send",to="n0aaa",subject="x",body="y")[0]==401 and mp(B,op="delete",box="in",mid="BBBB33334444")[0]==401)
t("A (signed in): works",M(A,"/in")[0]==200)
r=req(A,"/api/take",{}); t("A takes control",r[0]==200 and st(A)["owner"]==A,r)
s,j=req(B,"/api/login",{"password":P}); t("B signs in, not in control",s==200 and not st(B)["allowed"])
t("B: Mail works without control of the radio",M(B,"/in")[0]==200 and mp(B,op="read",box="in",mid="BBBB33334444",read=True)[0]==200)
# Winlink starts: its Pat takes over (same mailbox); stops: the tab opens the mail Pat again
r=req(A,"/api/winlink",{"op":"start","link":"telnet"}); time.sleep(3)
s,j=M(A); t("Winlink (Telnet) starts: Mail uses Winlink's Pat",r[0]==200 and j["pat"]=="winlink" and len(procs())==1,(r,j,procs()))
t("... the same mailbox",[m["mid"] for m in M(A,"/archive")[1]["list"]]==["AAAA11112222"])
t("... the bridge says why the mail Pat stopped","Pat for the Mail tab stopped (Winlink starts" in open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read())
req(A,"/api/winlink",{"op":"stop"}); time.sleep(4)
s,j=M(A); t("Winlink stops: no Pat",j["pat"]=="" and procs()==[],(j,procs()))
s,j=mp(A,op="open"); t("open: the mail Pat again",s==200 and j["pat"]=="mail")
# idle: stops by itself (FT897_MAIL_IDLE=12 here, 15 min on the Pi)
t("not used: stops by itself",waitfor(lambda:procs()==[],30) and M(A)[1]["pat"]=="","" )
t("... said in the bridge log","Pat for the Mail tab stopped (not used for" in open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read())
print(f"{ok} passed, {bad} failed")
