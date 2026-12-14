#!/usr/bin/env bash
# W5PL FT-897D network radio - laptop audio client for Linux (PipeWire or PulseAudio desktops). Untested on real Linux.
# Needs (Debian/Ubuntu): sudo apt install python3-pyaudio pulseaudio-utils libasound2-plugins
#        (Fedora:        sudo dnf install python3-pyaudio pulseaudio-utils alsa-plugins-pulseaudio)
#   ./ft897.sh                         data modes (WSJT-X, VARA, Pat): asks for the Pi's address the first time (saved in server.txt)
#   ./ft897.sh --server 192.168.1.50   another address;  --help for all options
#   ./ft897.sh --voice --open-panel    voice with your headset (the system's default output and input); see ft897-voice.sh
# The virtual audio cable is two PipeWire/PulseAudio null sinks, made here if missing (they go away when you log out):
#   FT-897-RX  the radio's receive audio      WSJT-X Input:  "Monitor of FT-897-RX"
#   FT-897-TX  the app's transmit audio       WSJT-X Output: "FT-897-TX"
# WSJT-X: Rig "Hamlib NET rigctl", Network Server <Pi address>:4533, PTT CAT.
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

python3 -c "import pyaudio" 2>/dev/null || {
  echo "PyAudio is missing. Debian/Ubuntu: sudo apt install python3-pyaudio pulseaudio-utils libasound2-plugins"
  echo "                    Fedora:        sudo dnf install python3-pyaudio pulseaudio-utils alsa-plugins-pulseaudio"
  exit 1; }

pkill -f '[f]t897-audio[.]py' 2>/dev/null && sleep 0.5   # one audio client at a time

voice=0
for a in "$@"; do [[ "$a" == "--voice" || "$a" == "--list" ]] && voice=1; done
if (( voice )); then
  exec python3 -u ../client/ft897-audio.py "$@"
fi

command -v pactl >/dev/null || { echo "pactl not found: sudo apt install pulseaudio-utils (works with PipeWire too)"; exit 1; }
sinks="$(pactl list short sinks 2>/dev/null)" || { echo "Can't reach PipeWire/PulseAudio (pactl failed). Run this from your desktop session."; exit 1; }
for s in rx tx; do
  S=$(echo "$s" | tr a-z A-Z)
  grep -qw "ft897_$s" <<<"$sinks" || pactl load-module module-null-sink "sink_name=ft897_$s" \
      "sink_properties=device.description=FT-897-$S" >/dev/null || { echo "Could not create the FT-897-$S sink"; exit 1; }
done

# The ALSA "pulse" device sends to / records from the sinks named here (needs libasound2-plugins / alsa-plugins-pulseaudio).
export PULSE_SINK=ft897_rx PULSE_SOURCE=ft897_tx.monitor
exec python3 -u ../client/ft897-audio.py --rx-audio pulse --tx-audio pulse "$@"
