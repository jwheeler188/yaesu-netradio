# The whole station on one Windows PC (test version)

The radio's Digirig plugs into the Windows PC itself: no Raspberry Pi. For an FT-897D, FT-897 or FT-857D.

> **Not yet tried with a real radio.** Tested on Windows 11 with a pretend radio and a virtual sound cable. Use a dummy load and low power first, stay
> next to the radio, and see that it goes back to receive every time.

## What works, what doesn't yet

- **Works:** the panel with waterfall, tuning, scan, favorites and repeaters; voice with a headset; CW keyer, PSK31, RTTY, SSTV, weather fax, NAVTEX;
  WSJT-X and other programs through Hamlib and VB-CABLE.
- **Not on Windows yet:** VARA, APRS, Winlink, packet, fldigi modes, FreeDV, WSPR. These still need a Raspberry Pi or a Linux computer.

## Install

1. Radio menus: **019 CAT RATE** 38400, **020 CAT/LIN/TUN** on CAT (FT-857D), **038 DIG MODE** USER-U. Switch the radio off and on.
2. Plug in the Digirig and give Windows a minute to set it up.
3. Open **PowerShell** (not as administrator) and paste:
   ```powershell
   irm https://raw.githubusercontent.com/jwheeler188/yaesu-netradio/windows-test/windows/install.ps1 | iex
   ```
   It asks before it installs Python 3.12, gets Hamlib 4.7.2, and puts two icons on the desktop. The same line updates it later; your settings stay.
4. **Settings › System › Sound:** choose your headset as output **and** input. Windows likes to choose a new sound card by itself: if it uses the Digirig,
   its own sounds go out on the air while you transmit, and your microphone doesn't. The Digirig is usually called *USB PnP Sound Device*.

## Use

- **Net Radio** starts it and opens the panel, http://127.0.0.1:8080. **Net Radio Voice** connects your headset.
- Mode **DIG** is upper sideband, **LSB voice** is lower. Hold the space bar or the PTT button to talk.
- Closing the Net Radio window stops everything; the radio is un-keyed first. While it runs, the PC doesn't go to sleep by itself.
- **Levels:** Settings › System › Sound › USB PnP Sound Device. Start with the output volume at about 10 %, talk into a dummy load, and raise it until the
  ALC just starts to move.
- **WSJT-X:** install VB-CABLE, then use `windows\Start FT-897 Audio.bat` in place of Net Radio Voice. Rig *Hamlib NET rigctl*, server `127.0.0.1:4533`,
  PTT *CAT*, input *CABLE Output*, output *CABLE Input*.

## Settings and trouble

Everything is in `%LOCALAPPDATA%\yaesu-netradio`: settings in `app\settings.txt`, the log in `state\bridge.log`.

| What you see | What to do |
|---|---|
| "waiting for the Digirig's CP2102 serial port" | Is it in Device Manager under Ports? If it has a yellow mark there, install Silicon Labs' CP210x driver. Else set `serial = COM5` (your number) |
| "more than one USB sound card" | Your headset is USB too: set `card = USB PnP Sound Device` (part of the Digirig's name) |
| "rigctld does not answer" | Radio on? CAT RATE 38400? CAT cable in the CAT/LINEAR jack? |
| No sound from the radio, waterfall black | Settings › Privacy › Microphone: allow desktop apps |
| Another program uses the port | Close WSJT-X, Ham Radio Deluxe, FT8 programs that open the COM port themselves |

## How it un-keys

As on Linux (lost audio, closed browser, time limit, locked bands), plus a guard program of its own: if the bridge crashes, it un-keys the radio within
about a second; if it freezes, after about 11 seconds. Windows doing this is tested with a pretend radio only. Set the radio's own time-out timer (menu TOT)
as a last resort, and keep its power switch in reach.

To remove it: delete the folder `%LOCALAPPDATA%\yaesu-netradio` and the two icons.
