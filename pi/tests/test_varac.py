src=open("acctest.py").read().split("# ---- 1 other websites")[0]; exec(src)
# The read-only VarAC log page: served, and says so plainly when VarAC.db isn't there (the test Pi has no VarAC).
A="127.0.0.2"; keep([A])
r=req(A,"/varac"); t("the page is served",r[0]==200,r[0])
r=req(A,"/api/varac"); t("the data answers, and only reads",r[0]==200 and isinstance(r[1],dict) and "ok" in r[1],r)
t("... no VarAC.db here: says so",r[1].get("ok") is False and "not found" in str(r[1].get("error","")).lower(),r[1])
t("nothing to write to VarAC through the bridge",req(A,"/api/varac",{"op":"anything"})[0] in (403,404,405),req(A,"/api/varac",{"op":"anything"})[0])
log=open("log_"+os.path.basename(sys.argv[0])[:-3]+".txt").read(); t("no tracebacks",log.count("Traceback")==0)
keep.on=False; print(f"{ok} passed, {bad} failed")
