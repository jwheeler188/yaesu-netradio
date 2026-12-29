#!/usr/bin/env bash
# Runs the FT-897D bridge tests: copies the bridge to a scratch folder and starts it in --dummy mode (no radio, no serial
# port, no sound card) on other ports, once per test file. Needs rigctld (Hamlib). Never touches a running bridge.
#   pi/tests/run_all.sh [scratch folder]        then pi/tests/run_ft891.sh for the FT-891
set -e; HERE="$(cd "$(dirname "$0")/.." && pwd)"; D=${1:-/tmp/ft897test}; mkdir -p "$D"; cd "$D"
cp "$HERE"/*.py "$HERE"/*.model "$HERE"/*.c "$HERE"/*.html "$HERE"/tests/test_*.py "$HERE"/tests/wl_fake.py "$HERE"/tests/fl_fake.py "$HERE"/tests/pk_fake.py "$HERE"/tests/ap_fake.py .; chmod +x wl_fake.py; cp "$HERE/tests/test_access.py" acctest.py; cp ft897-netbridge.py nb.py
rm -rf rade; [[ -d "$HERE/rade/lib" ]] && { mkdir -p rade; cp -r "$HERE/rade/lib" rade/; }     # RADE, if built (rade/build-rade.sh)
export FT897_FAKE_METERS="$D/meters.json" FT897_TX_RAW="$D/tx.raw" FT897_RX_FILE="$D/rx.raw" FT897_TILE_URL="http://127.0.0.1:18099/t/{z}/{y}/{x}" FT897_FL_FAKE="$D/fl_fake.py" FT897_PK_FAKE="$D/pk_fake.py" FT897_AP_FAKE="" FT897_RMSLIST="$D/rmslist.json" FT897_MAIL_IDLE=12 FT897_BC_BASE="http://127.0.0.1:18097" FT897_REPORTER_URL="http://127.0.0.1:18096"; B=""     # (FreeDV Reporter: test_freedv's fake; never qso.freedv.org)
stop() { [[ -n "$B" ]] && { kill $B 2>/dev/null || true; sleep 6; kill -9 $B 2>/dev/null || true; }; B=""
        pkill -f "direwolf -c $D/" 2>/dev/null || true; pkill -f "^rigctld -m 1 -T 127.0.0.1 -t 14635" 2>/dev/null || true; pkill -f "^$(command -v python3) -u $D/(ft897-winlink-audio|wl_fake|fl_fake|pk_fake|ap_fake)" 2>/dev/null || true; }   # what a crashed test left
trap stop EXIT; bad=0; skipped=""
LOOP_TESTS=" test_aprs test_winlink "     # these start the real Dire Wolf / audio link on the loopback sound card, which only one program can hold
loop_busy() {   # who has the loopback card open now (a live APRS, Winlink, fldigi or packet terminal), or nothing
  local f p who=""
  for f in /proc/asound/Loopback/pcm*/sub*/status; do
    [[ -r $f ]] || continue; p=$(awk '/owner_pid/{print $3}' "$f"); [[ -n $p ]] || continue
    p=$(awk '/^Tgid:/{print $2}' /proc/$p/status 2>/dev/null || echo $p)              # (the owner can be a thread of the program)
    [[ $who == *" $p,"* ]] || who+="$(cat /proc/$p/comm 2>/dev/null || echo ?) $p, "
  done; echo "${who%, }"; }
for t in ${TESTS:-test_stuck_tx test_lsb test_dead_radio test_repeater_state test_access test_cw test_kb test_freedv test_rade_lib test_fldigi test_packet test_sstv test_wfid test_rx test_bcast test_wspr test_sched test_varac test_winlink test_mail test_aprs test_aprs_local test_aprs_hf test_aprs_2m test_vara test_vara_keep test_vara_modem test_aprs_bln test_aprs_keep test_maps}; do
  rm -f vara.json settings.json passwords.json repeaters.json cw.json winlink.json aprs.json aprs-messages.json aprs-stations.json aprs-bulletins.json aprs-secret.json log_test_aprs_keep_2.txt noshim tx.raw rx.raw kb.json sstv.json receive.json fax-log.jsonl bcast.json navtex.json drive-advice.json wspr.json schedule.json fldigi.json dv.json wfid.json packet.json packet-heard.json rmslist.json; rm -f flany xara-state/fake-mbox.json xara-state/winlink.log xara-state/winlink.log.1 xara-state/aprs-xara.log xara-state/aprs-xara.log.1 pat-mail-config.json; rm -rf maps sstv sstv-cards wefax wspr-run voacap-run fldigi-state; echo '{"swr":0}' > meters.json
  if [[ $LOOP_TESTS == *" $t "* ]]; then b=$(loop_busy)
    if [[ -n $b ]]; then echo "== $t: SKIPPED: the loopback sound card is in use ($b): run it when APRS, Winlink, fldigi and packet are off"; skipped+=" $t"; continue; fi; fi
  X=""; [[ $t == test_winlink || $t == test_mail ]] && X="--xara $D/wl_fake.py --ardop $D/wl_fake.py --pat python3 --pat-port 18092"
  [[ $t == test_vara ]] && X="--xara-monitor $D/not-there"
  [[ $t == test_vara_modem ]] && X="--xara $D/wl_fake.py --pat python3 --pat-port 18092"
  F=""; [[ $t == test_aprs_hf || $t == test_aprs_2m || $t == test_vara || $t == test_vara_modem ]] && F="$D/ap_fake.py"
  FT897_AP_FAKE="$F" FT897_WL_FAKE="$D/wl_fake.py" FT897_WL_CAT=14633 setsid python3 nb.py --dummy -v --cat-port 14633 --audio-port 14634 --web-port 18080 --tls-port 18443 --rigctld-port 14635 $X > "log_$t.txt" 2>&1 < /dev/null & B=$!
  for _ in $(seq 60); do (exec 3<>/dev/tcp/127.0.0.1/18080) 2>/dev/null && break; sleep 0.5; done; sleep 1; echo "== $t"   # (a busy Pi can take over 5 s to start the bridge)
  timeout 600 python3 "$t.py" 2>&1 | grep -v '^pass' | tee "out_$t.txt" || true
  grep -q " 0 failed" "out_$t.txt" || bad=1
  n=$(grep -c "Traceback" "log_$t.txt" || true); [[ "$n" == 0 ]] || { echo "   bridge log: $n errors (log_$t.txt)"; bad=1; }
  stop
done
[[ $bad == 0 ]] || { echo "SOME FAILED (logs in $D)${skipped:+; not run:$skipped}"; exit 1; }
[[ -z $skipped ]] && echo "ALL PASSED" || echo "ALL RUN PASSED; not run (loopback card in use):$skipped"
