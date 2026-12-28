# yaesu-netradio user manual

Remote operation of a Yaesu FT-897D (and, untested, FT-891) through a Raspberry Pi and a Digirig: WSJT-X and other
programs over the network, and voice from a web page with a headset.

> ## ⚠️ Beta software: use at your own risk
>
> This project is **beta** and still being tested. It has run one FT-897D, on one Raspberry Pi 4, with one Digirig,
> from Mac laptops. The FT-891 support and Windows voice have **not** been tried on real hardware yet.
>
> **Remote operation is at your own risk.** The software can key your transmitter. A bug, a network fault or a radio
> fault can leave you unable to see or stop what the radio is doing. You remain the control operator and are
> responsible for every transmission, for identifying, and for following your licence's rules on remote control. Before
> you rely on it remotely, have a way to switch the radio's power off from where you are (see
> [Safety](#9-safety-what-the-software-does-and-what-it-cant)).
>
> **One lock-up has happened** (see [Known issues](#12-known-issues-and-limitations)). The radio stopped answering
> and had to be power-cycled at the radio. The most likely cause is CAT polling while transmitting, but that isn't
> proven. The polling has been reduced, and checks have been added that notice a radio that stops answering.

---

## Contents

1. [What it does](#1-what-it-does)
2. [What you need](#2-what-you-need)
3. [Installing](#3-installing)
4. [First-day setup and calibration](#4-first-day-setup-and-calibration)
5. [Operating from the web panel](#5-operating-from-the-web-panel)
6. [Audio settings reference](#6-audio-settings-reference)
7. [Administration page reference](#7-administration-page-reference)
8. [Command-line options](#8-command-line-options)
9. [Safety: what the software does, and what it can't](#9-safety-what-the-software-does-and-what-it-cant)
10. [Troubleshooting](#10-troubleshooting)
11. [Testing](#11-testing)
12. [Known issues and limitations](#12-known-issues-and-limitations)
13. [Yaesu CAT documentation](#13-yaesu-cat-documentation)
14. [Files, updating and removing](#14-files-updating-and-removing)

---

## 1. What it does

<p align="center"><img src="../screenshots/1-panel-20m.png" alt="The web panel on 20 m" width="720"><br><em>The web panel: the radio it is connected to beside the name, waterfall and scan on top, the radio display with its meters and PTT, under it the row of what can be started (voice client, APRS, Winlink), then Tune, Band, Mode (with CW keyer, PSK/RTTY, SSTV, Receive and fldigi) and Filter side by side. The tabs (Audio, Favorites, Repeaters, Winlink, Mail, Packet, Schedule, Options) are below. (Taken on the simulated radio.)</em></p>

The radio and Digirig stay at home, plugged into a Raspberry Pi. From any computer on your network or VPN you get:

- **Audio processing:** noise reduction (a standard method and a neural one), automatic and manual notch, levelling
  (AGC), bass and treble, voice squelch, a software FM squelch, and removal of the clicks that CAT data leaks into the
  audio. On transmit: microphone levelling, compression, a clarity boost, filters and a limiter. The limiter keeps
  your peaks at the drive level you set.
- **Filtering:** the receive passband is set by sliders, preset buttons, or by dragging its edges in the waterfall.
- **Waterfall and spectrum** of the receive audio. Point at a signal to read its frequency, and double-click to notch
  a whistle.
- **Voice auto-tuning ("Tune in voice"):** it listens to an SSB voice and moves the dial until the voice sounds right.
- **Voice scan and band scope:** it steps through the voice segments you pick, stops on a voice and tunes it in.
- **LSB voice** on the FT-897D: real LSB on the air, even though the radio only takes rear-jack audio in its USB
  data mode (the panel's LSB button does it).
- **Repeaters and favorites:** one click sets frequency, mode, shift, offset and tone, plus your audio settings if
  you like.
- **Sharing:** several people can watch. Only one has control at a time, with hand-over requests and optional
  passwords.
- **Safety un-keys** for lost audio, lost connections, timeouts, high SWR, locked bands and a radio that stops
  answering.
- **WSJT-X, VARA and Pat** use the radio through the standard Hamlib network protocol.

## 2. What you need

| Item | Notes |
|---|---|
| Yaesu FT-897D (or FT-897) | FT-891: see the README's FT-891 section; not yet tested on a real radio |
| Digirig (Mobile) and its FT-897 cables | It provides CAT, audio, and PTT on RTS |
| Raspberry Pi 4 (or similar) | Tested with Ubuntu 24.04; Raspberry Pi OS should work. Wired Ethernet or a clean Wi-Fi link |
| A Mac or Windows laptop | Mac: Homebrew, Python 3, and BlackHole 2ch for WSJT-X. Windows: Python 3 x64 and VB-Audio Virtual Cable |
| A headset | For voice. Wired is best; Bluetooth works but adds delay |
| A VPN for use away from home | WireGuard or similar. **Never** forward these ports to the internet |
| A way to cut the radio's power remotely | Strongly recommended, e.g. a smart switch on the DC supply with the radio's internal batteries removed |

## 3. Installing

### 3.1 The radio (FT-897D)

| Menu | Setting | Why |
|---|---|---|
| 019 CAT RATE | **38400** (or match `--baud`) | Must equal the bridge's baud rate. Power-cycle the radio after changing it |
| 038 DIG MODE | **USER-U** | The panel's DIG = USB data. The 897 only takes rear DATA-jack audio in DIG/PKT modes |
| AGC, NB, DSP, IPO, ATT | as you like | These have no CAT command, so set them on the front panel before you leave |
| Squelch / RF gain knob | **RF gain fully clockwise** for remote use | A closed squelch mutes the rear jack, and there's no CAT command to open it. Use the panel's FM squelch instead |
| Internal batteries | **out** for unattended use | With them in, the radio stays on when you cut the DC |

### 3.2 The Raspberry Pi

Any other Debian or Ubuntu computer works the same way (the installer only needs apt, systemd and ALSA); read "Pi" as
that computer. macOS can't run the bridge. For Windows there is a test version with fewer modes: [WINDOWS.md](WINDOWS.md).

1. Plug the Digirig's USB cable into the Pi.
2. Get the project onto the Pi: `git clone https://github.com/jwheeler188/yaesu-netradio`
3. Install it. The installer asks for your sudo password, installs Hamlib, alsa-utils and pyserial, and sets up the
   `ft897-netbridge` service:
   ```bash
   cd ~/yaesu-netradio/pi && ./install.sh
   ```
   If your cable keys the radio by CAT instead of RTS: `./install.sh --ptt CAT`. Any option from
   [section 8](#8-command-line-options) can be added.
4. Check that it found the radio:
   ```bash
   journalctl -u ft897-netbridge -n 30 --no-pager -o cat
   ```
   You should see `radio answering: 14.0740 MHz` (or your frequency).

### 3.3 Mac

1. Install [Homebrew](https://brew.sh), then BlackHole 2ch (`brew install --cask blackhole-2ch`), then restart.
2. Run `macOS/install.sh` once. It also sets up the panel's **Start voice client** button (see 5.7); to set up only
   that, run `macOS/install-link.sh`. Run it again if you move the folder.
3. For WSJT-X and other data modes, double-click **macOS/Start FT-897 Audio.command**. For voice, double-click
   **macOS/Start FT-897 Voice.command**. The first start asks for the Pi's address and saves it in `server.txt`.
4. macOS may refuse to open the files the first time: right-click › Open.

### 3.4 Windows

1. Install Python 3 **x64** from python.org and tick "Add python.exe to PATH". Use x64 even on ARM PCs.
2. Install VB-Audio Virtual Cable (vb-audio.com/Cable) and restart.
3. Double-click **windows/Start FT-897 Audio.bat** (data) or **windows/Start FT-897 Voice.bat** (voice). The first
   start installs PyAudio and asks for the Pi's address.
4. For the panel's **Start voice client** button, double-click **windows/install-link.bat** once (for your Windows user
   only; no administrator needed).
5. Windows voice is untested (including install-link.bat), and neural noise reduction isn't available on Windows yet.

### 3.5 Linux

Not yet tested on a real Linux laptop: reports welcome. It needs a desktop with PipeWire or PulseAudio (Ubuntu,
Debian, Fedora and Mint all have one).

1. Install PyAudio and the PulseAudio tools (they work with PipeWire too):
   ```bash
   sudo apt install python3-pyaudio pulseaudio-utils libasound2-plugins
   ```
   Fedora: `sudo dnf install python3-pyaudio pulseaudio-utils alsa-plugins-pulseaudio`.
2. For WSJT-X and other data modes, run **linux/ft897.sh** from a terminal in your desktop session (not over ssh). For
   voice, pick your headset as the default output and input in the sound settings and run **linux/ft897-voice.sh**.
   The first start asks for the Pi's address and saves it in `server.txt`.
3. In place of BlackHole or VB-CABLE, `ft897.sh` makes two virtual sound devices with `pactl` (null sinks), and makes
   them again each time because they go away when you log out:
   - **FT-897-RX**: the client plays the radio's receive audio into it; programs record from **Monitor of FT-897-RX**.
   - **FT-897-TX**: programs play their transmit audio into it; the client records it from its monitor.
   The client reaches them through ALSA's `pulse` device (`--rx-audio pulse --tx-audio pulse`, with `PULSE_SINK` and
   `PULSE_SOURCE` set by the script). `python3 client/ft897-audio.py --list` shows the devices it can see.
4. The panel's **Start voice client** button isn't set up on Linux: start and stop the voice client with the script.
5. The bridge itself also runs on any Debian or Ubuntu PC, not only a Pi: follow 3.2 there.

### 3.6 WSJT-X, VARA, Pat

- WSJT-X › Settings › Radio: Rig **Hamlib NET rigctl**, Network Server **`<Pi address>`:4533**, PTT **CAT**, Mode
  **Data/Pkt**. Audio: Mac **BlackHole 2ch** in and out; Windows Input **CABLE Output**, Output **CABLE Input**; Linux Input
  **Monitor of FT-897-RX**, Output **FT-897-TX**.
- VARA (via xara or similar): `--ptt rigctld:<Pi address>:4533`. Pat: rig address `<Pi address>:4533`.
- Only one audio client runs at a time: the data client (WSJT-X) or the voice client.
- If the panel is in **Receive** (weather fax, NAVTEX, clock, WSPR, broadcast), the first time WSJT-X or another program on
  another computer tunes the radio it takes it out of Receive, so its PTT works. (Programs on the Pi itself don't.)

### 3.7 Winlink on the Pi (optional)

Winlink email can run on the Pi itself, so no laptop software is needed: xara (a VARA-compatible modem, MIT
licence, included in `third_party/xara`), ardopcf (the ARDOP modem, MIT licence, included in `third_party/ardopcf`) and
[Pat](https://getpat.io) (the mail program). The installer builds both modems from the included source.

- **The easy way:** `./install.sh` asks "Also set up Winlink email on this Pi?" (it installs Dire Wolf for APRS too). Or run `pi/winlink-install.sh` any time.
  It installs the build tools and Pat, adds the loopback sound card that joins xara and the bridge (card 10, so the
  other sound cards keep their numbers), offers to install Rust with rustup if Rust 1.85 or newer isn't there (about
  250 MB in your home folder, no sudo, checked against its published checksum), builds xara with no internet (about
  3 minutes on a Pi 4) and installs it as `~/.local/bin/xara`, with `xara-monitor` next to it. It also installs `sox`;
  the VARA page's monitor and receive filter need these two. Steps already done are skipped.
- **VOACAP (optional):** at the end it offers to install [voacapl](https://github.com/jawatson/voacapl), the propagation
  predictor. With it, Pat's gateway list can sort by predicted link quality. It is downloaded from GitHub (checked against its
  checksum), built on the Pi (a few minutes, needs `gfortran`, `autoconf` and `automake`, which it installs) and goes in
  `/usr/local/bin`, with its data in `~/itshfbc`. It isn't bundled with this project because its licence isn't stated.
- **Pat:** Ubuntu 24.04's own `pat` is 0.15.1, which has no settings page. For a newer one, put Pat's package
  (`pat_<version>_linux_arm64.deb` from [github.com/la5nta/pat/releases](https://github.com/la5nta/pat/releases)) in the
  `winlink/` folder before running the installer. A newer xara source archive (`xara….zip` / `.tar.gz`) there is used
  instead of the bundled one. Git ignores everything in `winlink/`.
- Then restart the bridge if it was already running. The panel's **Winlink** tab says "Not ready: …" until all is there.

See [5.14](#514-winlink-email) for using it. The loopback sound card it adds is also what the fldigi mode
([5.18](#518-fldigi-olivia-contestia-mt63-mfsk-thor-feld-hell)) uses.

### 3.8 "On Air" sign (optional)

`pi/tools/onair-sign.py` switches an On Air sign (any lamp on a smart plug you can switch with a command) on as soon as
the radio transmits, and off again after 30 minutes without transmitting. It reads the bridge's log, so it works for
every way of transmitting (panel, WSJT-X, VARA, voice client, CW, schedule) and changes nothing in the bridge.

- It turns the sign off only if it turned it on: a sign you switch on yourself stays on.
- **Settings → On Air sign → Switch the sign** (administrator page; the card appears only when the service is set up)
  turns its commands off and on. Off, it sends nothing at all and forgets that it lit the sign, so turning it back on
  never switches off a sign you have been controlling; the next transmit lights it again.
- APRS beacons and digipeating are transmits too, so while APRS runs the sign usually stays lit.
- A failed command is retried every 30 s, and the 30-minute timer carries on after a restart.
- Settings go in `~/.config/onair-sign.json`: `{"on": [...], "off": [...], "idle": 1800}`, where `on` and `off` are
  the commands as argument lists (for example `ssh` to the box that controls the plug) and `idle` is in seconds.
- Run it as a service with `pi/tools/onair-sign.service` (first change its `User=` and path to your Pi login)
  (`sudo install -m 644 pi/tools/onair-sign.service /etc/systemd/system/ && sudo systemctl enable --now onair-sign`).
  `journalctl -u onair-sign` shows each switch. The bridge must run with `-v` (the installer's default).
- If the commands use ssh, give the Pi its own key and limit it on the other box to just those two commands
  (`restrict,command="..."` in `authorized_keys`).

## 4. First-day setup and calibration

Do these once, at the radio if you can, into a **dummy load** or at low power.

1. **Administrator password.** Open `http://<Pi address>:8080/admin`. The first visit sets the administrator password.
   Use one you don't use anywhere else, because the page isn't encrypted on your network.
2. **Bands.** On the administration page, lock the bands your antenna can't handle, and check the band edges against
   your licence. The defaults are the US band edges.
3. **Pi sound levels** (administration page, *Sound levels on the Pi*). Starting points measured on the author's
   radio: **Receive (Mic capture) 12** gives about −30 dBFS of receive noise with no clipping. **Transmit (Speaker)
   2**: the ALC starts at about −10 dBFS of app audio. The bridge sets these at every start, and again whenever the
   Digirig is plugged back in (the Digirig resets itself to very loud defaults).
4. **Transmit drive.** Key into a dummy load with the voice client's test tone or WSJT-X and watch the panel's ALC
   meter. Set **Drive** so the ALC just moves on voice peaks. On the author's radio that was −5 dBFS for FM and −4 to
   −3 for SSB. In WSJT-X, set Pwr so there's no ALC (about −12 dB).
5. **FM squelch.** Tune to an empty FM channel and raise **FM squelch** until the hiss is muted (8 is a good start;
   below 6 it never closes). The thresholds assume Mic capture 12, so recheck if you change that.
6. **Operator password** (optional, recommended if others can reach the Pi). Taking control then asks for it.
7. **Check your on-air audio** with a friend, a web SDR, or your repeater's audio monitor page if it has one.

## 5. Operating from the web panel

Open `http://<Pi address>:8080` in any browser: Mac, Windows, phone.

The page runs top to bottom in the order you use it: the **waterfall**, then **Scan** and **Tune in voice**, then the
**radio display** (frequency, mode, thin meters and the PTT button), then one row with **Tune · Band · Mode ·
Filter** side by side, so changing band, mode or filter needs no scrolling. On a computer the radio display stays
pinned to the top of the window when you scroll down to the tabs (Audio & filters, Favorites, Repeaters, Options,
Connected). On a narrow window the columns stack.

### 5.1 Top bar

- **Take control / Release.** This gives your computer the radio. If someone else has it, they're asked to hand it
  over. With no answer in 30 s you get it (configurable). The administrator can take over at once, which ends their
  transmission. Control is released after 2 minutes without contact.
- **Shared** shows who has control. The **Connected** tab lists every computer connected. **Admin** opens the
  administration page.

### 5.2 Frequency, mode, VFO

- **Frequency:** click a digit's upper or lower half (scrolling over it doesn't tune the radio). ← → tune by the chosen step. You can also type a
  frequency (14.250 = MHz) and press Set. Each band button remembers your last frequency and mode in that browser. In the Pi's own modes (fldigi, PSK/RTTY,
  CW keyer, SSTV, Receive) a band button keeps that mode: it goes to where you last were in that mode on the band, else to
  the band's usual frequency for it (the PSK31 frequencies for PSK/RTTY, fldigi and Receive, e.g. 14.070 MHz; the CW end for
  the keyer; 14.230, 21.340 and 28.680 MHz for SSTV).
- **Bands and modes you may transmit on come first.** Receive-only ones (locked on the administration page, with a
  padlock) follow after a "Receive only" line. The **Options** tab can hide them on your computer, and the
  administrator can hide them for everyone. The band and mode you are on always stay visible.

<p align="center"><img src="../screenshots/11-receive-only-bands-modes.png" alt="Receive-only bands and modes" width="720"><br><em>Bands and modes you may transmit on first; the locked ones, with a padlock, after "Receive only". The Filter column is on the right.</em></p>

- **Modes:** LSB, USB, CW, CWR, AM and FM, then the Pi's own modes (CW keyer, PSK/RTTY, SSTV, Receive, fldigi).
  On the FT-897D the radio only takes the Digirig's audio in its DIG mode, so **USB and LSB are both voice through the
  Digirig**: USB is DIG itself (USER-U, the radio shows DIG), and LSB is DIG with the dial 3 kHz lower (below). Band
  buttons and favorites use them too, and data programs (WSJT-X, VARA) see the same DIG mode as before. The radio's own
  RTTY (FSK, which needs a keying line) isn't offered (RTTY is under **PSK/RTTY**), and WFM is under **Receive >
  Broadcast**, which tunes a broadcast station first (the 897 accepts WFM only on 76–108 MHz).
- **LSB through the Digirig:** the radio stays in DIG with its dial 3 kHz below the carrier, and the Pi flips the audio. It is
  real LSB on the air. The panel shows the true LSB frequency, and the radio's own display shows 3 kHz less. It needs
  the voice client, and doesn't work with split or VFO A/B.
- **VFO A/B, Split, Lock** are under Tune. The bridge asks the radio which VFO it is on before each change and checks it
  afterwards; if the radio doesn't answer, nothing is changed. With Split on, the VFO that isn't on the display transmits. An app
  that sets a split frequency makes the radio go to its other VFO and back for a moment, so in WSJT-X "Fake It" is the better choice.
- **If the frequency changes and nobody did it:** the bridge's log (`journalctl -u ft897-netbridge`) has a line "the dial changed
  from ... to ..., not by a command through the bridge", and a "CAT: no answer" line for answers the radio missed. Changes are
  noticed only while a panel or an app reads the frequency.
- **Radio locked** (menu 054 LOCK MODE on ALL, FT-897D): it refuses every mode change, but its frequency can still be set from
  here. APRS, Winlink and the digital modes start all the same if the radio is already in DIG; else unlock it first.
- **RIT** shows below the deck in SSB, CW and DIG; it can be set but not
  read back (the 897 can't report it).
- **FM** (this row replaces RIT in FM): repeater shift, offset, CTCSS tone, Tone/TSQL, DCS/DSQL, and **Simplex** (turns shift and tones off). The
  897 can't report these either, so the panel shows what was last set over CAT, and "?" until something sets them.
  The transmit frequency is shown in amber, or red when it would be out of band or locked.

<p align="center"><img src="../screenshots/3-repeater-shift-tone.png" alt="Repeater settings on the display" width="560"><br><em>FM on a 70 cm repeater: +5 MHz shift and 103.5 Hz tone shown in amber, the transmit frequency below, and Simplex to clear them.</em></p>

### 5.3 Meters

Thin bars inside the radio display.

- **S-meter** while receiving. With an audio client connected it is off by default, because reading it puts faint
  clicks into the audio. Click the S-meter (or tick **Live S-meter** in the Options tab) to turn it on; the voice
  client removes most of the clicks.
- **PO (power), ALC, SWR** while transmitting. The FT-897 reports them in 16 steps, not watts or a ratio. Power is
  relative to the power set on the radio.

### 5.4 Waterfall

- It shows the receive audio from 0 to 3.4 kHz, newest line at the top. The FT-897 has no wide-band output, so this
  is not a band scope.
- The **blue lines** are your passband: drag them. A **red line** is a notch. Double-click to set the first manual notch, double-click again
  to set **Notch 2**; with both on, a double-click moves the nearer one. Drag a red line to move it. Dashed red lines
  without a box are the auto notches.
- Point at a signal to read its audio frequency and, in SSB/DIG, its RF frequency.
- Speed, brightness and contrast are remembered. While you transmit it shows your transmit audio with a red edge.
- Up to 6 viewers at once. It stops while the browser tab is hidden.

<p align="center"><img src="../screenshots/2-waterfall-filter.png" alt="Waterfall with the weak-signal preset" width="720"><br><em>A weak SSB voice with the "SSB: weak signal / DX" preset: the blue lines are the 350–2200 Hz passband, and you can drag them.</em></p>

### 5.5 Tune in voice (USB, LSB, DIG)

Press **Tune in voice** while someone is talking. After 4 s or more it moves the dial so the voice sounds natural.
Press it again to stop, or **Undo** to go back. On a weak voice it keeps listening for up to 45 s, and after 9 s it
offers its best guess as a button. "Automatically, once after I tune" does this once after each dial change. It moves
your transmit frequency too.

It works from the voice's overtones, so it needs speech and does nothing when it's unsure. In simulation it was sure
about 83% of clips at 10 dB above the noise and 56% at 0 dB, and about 1 in 60 of those were wrong, usually by
100–250 Hz. FT8 and similar signals can fool it.

<p align="center"><img src="../screenshots/5-20m-voice-overtones.png" alt="Voice overtones in the waterfall" width="720"><br><em>A 20 m voice. The evenly spaced peaks in the spectrum are the overtones that Tune in voice measures: when they line up as a natural voice, the dial is right.</em></p>

### 5.6 Scan and band scope (USB, LSB, DIG)

- **Up / Down** step 1.5 kHz through the voice segments you tick: US Technician, General, Extra; the 60 m channels;
  SSB parts of 6 m, 2 m and 70 cm; or a **Custom** range. The scan stops only for a voice. Then it tunes the voice in
  and does what **On a voice** says: stop there, go on when it goes quiet, or go on after 10 s.
- **Skip always** remembers a frequency in that browser.
- **Band scope** draws the range in 2.3 kHz pieces. Click a signal to tune to it.
- Using PTT or tuning by hand stops the scan, and that PTT press transmits nothing.
- 200 kHz takes about 48 s to scope and about 80 s to scan. Broadcast music can stop it, and a station that is silent
  as the scan passes is missed.

### 5.7 PTT

Hold the **PTT** button or the **Space bar**. Release to un-key. If the browser closes or the network drops, the Pi
un-keys within about 1 s. After any safety un-key, a PTT that is still held does nothing: press it again.

**What the radio is doing.** Under the radio display one row holds **Voice**, **APRS** and **Winlink**, each with its
own Start/Stop. The one that is running lights up green and its name reads "● on", so you can see at a glance what
has the radio. When anything is running, **⏹ Stop all** shows at the right: after asking, it stops CW sending, APRS,
Winlink (xara and Pat) and the voice client, and un-keys. A voice client on someone else's computer can only be
stopped from that computer or by the administrator; Stop all says so if it cannot. If APRS is not ready (Dire Wolf
missing, or no internet for the internet features) a short amber note shows next to it.

**Start / Stop voice client** (the Voice part of that row):

- **▶ Start client** shows when no audio client is connected. It starts "Start FT-897 Voice" on the computer
  you are using, in its own Terminal (Mac) or command window (Windows). The browser asks the first time whether to
  allow it. It needs the one-time setup from section 3 (install-link); without it the button does nothing.
- **■ Stop voice client** ends the voice client on this computer; its window stays open and says so. Only the
  computer it runs on, or the administrator, can stop it, and not while transmitting.
- Closing the browser does **not** stop the voice client: it keeps playing the radio until you stop it here, close
  its window, or press Ctrl-C in it.

### 5.8 Repeaters and favorites

- **Repeaters tab:** search, filter by band, add, edit, mark favorites. **Import** a CSV exported from your own
  RepeaterBook account, or a CHIRP CSV. The list is stored on the Pi, so every computer sees the same one. The
  project ships with an empty list, because RepeaterBook data may not be redistributed.
- **Favorites tab:** **Save what I have now** stores the frequency, mode and repeater settings, and optionally the
  receive and transmit audio settings (never volume, mic gain or drive). One click brings it all back, from any
  computer.

### 5.9 Recording and test tone

- **Record** (button or the `r` key) saves the last 30 s and what follows to `~/FT897 Recordings`. `_raw.wav` is the
  radio's audio untouched; `_heard.wav` is after the processing.
- **Test tone 3 s:** after a confirmation, it keys the radio with 3 s of 1 kHz at the Drive level. The tone starts
  only once the voice client says it's ready. A second click, leaving the page or losing the network ends it. On
  SSB/DIG a tone is full power: turn the power down or use a dummy load. Identify, and remember that linked
  repeaters carry it everywhere.

### 5.10 CW keyer (send CW from the keyboard)

The FT-897 can't send CW over its CAT cable, so the **CW keyer** mode button does it through DIG: the radio sits in DIG
with its dial one pitch (700 Hz) below the carrier, and the Pi plays a keyed tone with soft edges. On the air that is a
single carrier switched on and off: CW, as clean as from the KEY jack. The display shows the carrier, where you are on
the air, and band locks check that. Sending needs no voice client; you need it to listen. The radio's own **CW** and
**CWR** buttons stay for listening with its CW filter (they would need a key in the KEY jack to send).

<p align="center"><img src="../screenshots/12-cw-keyer.png" alt="The CW keyer" width="720"><br><em>The CW keyer sending typed text: what has gone out is grey, the rest is highlighted. The settings row, the received text on the left and the Send box with its buttons on the right.</em></p>

- **Keys:** **Space** (or holding the PTT button) is a straight key in every setting. **← →** work as a **bug** (hold
  ← for a stream of dits, → for a dah as long as you hold it) or as **iambic paddles** (← dit, → dah; squeeze for
  alternating). In CW keyer mode ↑ ↓ tune instead of ← →.
- **Timing:** you hear the sidetone in this browser at once; the radio sends your exact timing 0.25 s later, so the
  network can't change a dit. The radio stays keyed for the **Hang** time after your last element.
- **Speed** 5–50 WPM, **Spacing** (Farnsworth: characters at full speed, slower overall), **Pitch** (300–2700 Hz; chosen here the dial
  moves with it so the carrier stays put; a click on the waterfall moves the pitch instead), **Level** (watch ALC, like the Drive slider), **Sidetone** on/off and
  volume.
- **Send box:** type and press Enter; keep typing while it sends. The grey text has gone out, the highlighted text is
  waiting. Prosigns: `<AR>` `<SK>` `<BT>` `<KN>` `<AS>` `<BK>`. **Stop** or **Esc** stops at once. The buttons below
  (CQ, QRZ, Call, RST, Name, 73…) send their text; **Edit…** changes them and sets your call sign. `{CALL}` is your
  call sign, `{RST}` whatever is in the Send box (599 if empty).
- **Received:** the Pi decodes what it hears at your pitch and shows the text, with the tone, the other station's speed
  and the signal strength. **Follow the signal** moves to a station up to about 150 Hz off.
  **Click a station on the waterfall** to call it, as in FT8: the dial stays put and your pitch (the pink line) moves onto
  that station (300–2700 Hz), so you send zero beat on it and the decoder copies it. With **narrow filter on click** (and the voice client running) the receive filter
  closes to 300 Hz around the pitch, like the CW: narrow preset; **Reset filter** opens it again. It copies clean signals
  well; weak, fading or crowded ones less so, like every decoder.
- **Safety:** if the browser stops answering while a key is held, the key is let go after 1 s; a key held 15 s is let
  go. The administrator can lock **CW keyer** under Modes. Another computer taking control clears your queue.

### 5.11 PSK31 and RTTY (keyboard modes)

The **PSK/RTTY** mode button puts the radio in DIG on the dial shown, and the Pi itself sends and decodes **PSK31** (the
everyday keyboard mode: 31 baud, about 60 Hz wide) and **RTTY** (45.45 baud, 170 Hz shift, Baudot: capitals only, used in
contests and by DX stations). No fldigi and no voice client are needed. (The 897's own FSK RTTY mode isn't offered:
it needs a keying line the Digirig doesn't provide here.)

<p align="center"><img src="../screenshots/21-psk31-rtty.png" alt="PSK31 and RTTY" width="720"><br><em>PSK31: the signal being received on the left, the Send box and its buttons on the right, and All signals: every PSK31 signal in the passband, decoded at once; click one to answer it. (Test stations, on the simulated radio.)</em></p>

- **Tuning:** click a signal on the waterfall. The Pi looks within about 20 Hz of the click for it and moves there; a pink
  line marks where you listen (two lines for RTTY: mark and space). **Audio** shows that frequency; on the air you are at the
  dial plus that (the line under the frequency says where). For PSK31, **AFC** follows a station that drifts or is a few Hz
  off. For RTTY, **Reverse** swaps mark and space for a station sending upside down (in DIG, mark is the higher tone).
  The usual PSK31 spots: 14.070, 7.070 (7.035 in some regions), 3.580, 21.070, 28.120 MHz, dial about 1 kHz below the signal.
- **Received:** the decoded text, with the signal **quality** (0–100). **Squelch** prints nothing while the quality is below
  it, so noise doesn't print garbage: raise it if it does, lower it for weak stations. Double-click a call sign in the text to
  put it in **Their call**.
- **All signals** (on unless you untick it): every PSK31 signal in the passband (or every RTTY one, in RTTY) is decoded at
  the same time, like an FT8 band activity list. Each gets a line under the Send box (its audio frequency, the call sign of
  the station sending when its text shows one, its quality and its latest text) and a yellow mark on the waterfall with the
  same call. A signal shows a second or two after it starts and goes 45 s after it stops; moving the dial starts the list
  again. **Click a line or a mark to answer that station:** the main receiver (and what you send) moves onto it, its text so
  far is copied into Received, and its line and mark turn pink. Up to 12 PSK31 or 5 RTTY signals at once (each takes
  a little of the Pi's processor); receive only, nothing is sent until you type.
- **Sending:** type in the Send box and press **Enter**: the radio is keyed and the line goes out; keep typing while it sends
  (the grey text has gone out, the highlighted text is waiting). **Ctrl+Enter** sends the line and then goes back to receive;
  **Enter** on an empty box, or **Receive**, goes back to receive after what is queued. **Transmit** keys the radio with
  nothing queued (PSK31 sends its idle, RTTY its LTRS), for typing live. **Stop** or **Esc** ends at once. The PTT button
  switches between Transmit and Receive.
- **Buttons:** CQ, Answer, Over, Report, Name, 73. `{CALL}` is your call sign, `{THEIR}` the call in Their call, `\n` a new
  line, and `<RX>` at the end goes back to receive after the text. **Edit…** changes them.
- **Level:** PSK31 must not drive the ALC (it splatters over its neighbours): start at −6 dBFS, check the ALC stays at zero
  and lower it if not. RTTY is a single tone at a time and can take more. The administrator's Drive limit applies.
- **Safety:** every transmit lock applies as for voice; the radio is let go after 60 s with nothing typed, and when another
  mode, another computer taking control, Winlink or APRS takes over. The administrator can lock **PSK31 / RTTY** under Modes.

### 5.12 SSTV (pictures)

The **SSTV** mode button puts the radio in DIG on the dial shown. The Pi decodes the pictures it hears and keeps them, and sends
a picture from your camera or a file. Modes: **Scottie S1** (most used in the US, 110 s; the default), **Martin M1** (Europe,
114 s), **Robot 36** (quick, 36 s), **PD120** (sharper, 640 × 496, 126 s) and **PD290** (sharpest, 800 × 616, 290 s: nearly
five minutes of full carrier, so turn the power down; it needs "Longest transmission" at 292 s or more). The usual calling frequencies are 14.230,
21.340 and 28.680 MHz (USB); the **SSTV frequencies** list next to the sideband tunes to them with one click. On 40 and 80 m SSTV is sent in LSB (usually 7.171 and 3.845 MHz): the **sideband** choice next to the mode does
that, **Auto** (the default) picking LSB below 10 MHz. In LSB the radio's dial sits 3 kHz below the frequency shown and the Pi
turns the audio over both ways, as for LSB voice; receive, send and the waterfall all work as in USB.

A picture starts by itself when its header (the tones before it) is heard. When a fade or noise hid the header, or you tuned in late,
it starts from the sync pulses instead, after about 12 to 20 seconds, and goes back over the lines it already heard (up to about 20 s);
such a picture ends when the signal has been gone for 15 s, and the part nobody heard is simply missing. The modes are the ones listed here.

**Cards:** pictures you send often (a CQ picture, "thanks for the QSO", 73) kept on the Pi by name. Show a picture (camera,
file or test card), press **Save as card…** and name it; choose it from **Cards** next time. The card chosen comes up by itself
when SSTV opens. Cards are saved without the text the panel puts on them, so the call sign and report are added fresh each
time. **Report to** / **RSV**: the station you are answering and your report on their picture (Readability 1-5, Signal 1-9,
Video 1-5; 595 is perfect) go on the picture in yellow, on the other edge from your own text, for example "K1ABC  UR 595".
**Clear** empties them for the next station.

<p align="center"><img src="../screenshots/22-sstv.png" alt="SSTV" width="720"><br><em>SSTV: the picture to send on the left (camera, a file or the test card), the picture received on the right, and the pictures kept below it. (A test card, on the simulated radio.)</em></p>

- **Received:** a picture starts by itself when its header (VIS) is heard, whatever the mode, and builds on the right line by
  line; the Pi corrects the slant two sound cards' clocks give. Finished pictures go into the gallery below it (click one for
  the full size); **Stop this one** keeps what came in and waits for the next. **Keep** sets how many pictures the Pi keeps,
  received and sent together (50 out of the box); they are in `pi/sstv/` as PNG files.
- **Sending:** **Camera** shows your computer's camera, **Take picture** freezes it; or **Picture file…**, or **Test card**.
  The picture is cropped to the mode's size, with your call sign on a band at the top (or the bottom, or other text: **On it**).
  **Send** says how long the radio will transmit and asks first; the progress shows below, **Stop** ends at once. Sent pictures
  are kept too, outlined in amber.
- **The camera** works only on the secure page: browsers allow a camera only over HTTPS. The bridge also serves the panel at
  `https://<the Pi>:8443/` with a certificate it made for itself the first time (in `pi/tls/`, never shared); the browser warns
  once that it doesn't know who made it: accept it for this address. The plain page at :8080 works as before, files and the
  test card work there too. `--tls-port 0` turns HTTPS off.
- **Level:** SSTV is one tone at a time, so a little ALC does no harm; start at −6 dBFS. Every transmit lock applies.

### 5.13 Receive: weather fax, NAVTEX, radio clock, broadcast radio

The **Receive** mode button is for signals you only listen to. The radio goes to DIG on the dial each one needs, and the Pi
decodes them. **Nothing is transmitted in this mode**: PTT and every sending feature are refused until you pick another mode.

**Listen here** (next to the receive tabs) plays the radio in this browser, phone included, with no voice client. It uses
the audio the Pi already streams for the waterfall, not the voice client's link, so scheduled runs still start while you
listen (a connected voice client stops them), and nothing can be sent from it. It works without taking control. Next to
it: the volume (in this browser only) and the quality: **Standard** is 8 kHz with the CAT ticks removed on the Pi;
**Wide** is the 48 kHz stream, cut at 9 kHz: the FT-897's data jack gives FM broadcast audio up to about 8–10 kHz
(above that there is only hiss and the edges of the CAT ticks), about three times what Standard or the voice client carry; **Auto** (the default) is Wide for FM
broadcast and Standard for the rest. On **Broadcast**, while Wide plays, the Pi reads the radio only once a minute, so there
are no CAT ticks in the sound: the S-meter shows "off", and turning the dial by hand can take up to a minute to show.
**Live S-meter** brings the meter back, and the ticks with it. The sound is about 0.3 s behind the radio. Listening stops when you leave Receive.
If it says the browser hasn't allowed sound yet, press Stop listening and then Listen here again.

- **Weather fax:** the NOAA / US Coast Guard HF stations (Boston NMF, New Orleans NMG, Point Reyes NMC, Kodiak NOJ, Honolulu
  KVM70) and, under **International** in the list, eight more from NOAA's *Worldwide Marine Radiofacsimile Broadcast
  Schedules* (March 2025): Northwood GYA (UK, 10 kW), Hamburg DDK (Germany, 10 kW), Tokyo JMH (Japan, 5 kW), Seoul HLL2
  (Korea, 3 kW), Valparaiso CBV and Punta Arenas CBM (Chile, 1 kW), and Charleville VMC and Wiluna VMW (Australia, 1 kW),
  each with its frequencies (Canada's stations ended in 2019 and New Zealand's in 2023). They are far away and most send
  with less power, so they depend on the band and the hour: the VOACAP prediction next to each station shows when one is
  worth a try (Europe in the evening and at night on 4-8 MHz is the best bet from North America). Their charts get no
  chart names (there are no timetables for them built in); **Tune** sets the dial 1.9 kHz below the assigned frequency, as fax needs. A chart starts by
  itself when its start tone is heard (a tone that fades in and out counts too, if it is strong when it is there), lines up on its phasing signal (that also measures your sound card's clock, the
  **Clock correction**, kept for the next chart), builds on the page line by line and is kept when its stop tone comes
  (`pi/wefax/`, newest 50). **Start now** begins at once if you tune in partway through (no start tone heard; the lines start
  wherever they happen to, and the saved clock correction keeps them straight). Charts are sent at set times: see NOAA's
  [radiofax schedules](https://www.weather.gov/marine/radiofax_charts).
  - **Charts back to back:** NOAA sends its charts one after another, each with a start tone and about half a minute of
    phasing (black lines with a short white mark where each line starts). If the stop or start tone is lost in the noise,
    the phasing lines still end the chart that is coming in, save it, and line the next one up on the white mark. So a
    chart joined partway through (or after **Start now**) is straightened out at the next chart, and each chart is kept
    as its own picture. Two phasings in a row also measure the sound card's clock, taking the slant out.
  - **Noise:** the decoder listens only to 1300–2500 Hz and ignores noise spikes outside fax's black–white range, so a weak
    chart is speckled grey, not salt-and-pepper. Many charts fill only part of the line: the rest arrives as white (a
    blank margin on paper), so a chart sits on the left with white beside it.
  - **Labels:** each chart is saved with a strip on top: the station, which chart it is, when it started (UTC and your
    local time), the frequency, and how it started and ended. Which chart it is comes from the station's timetable (NOAA's
    radiofax schedule files): built in, and downloaded again from NOAA about once a week (a download that doesn't read as a
    timetable is ignored). The file name says it too: `20261202-032500-Boston-NMF--Surface-Analysis-Part-1-Ne-Atlantic.png`
    (the time is when the chart started, UTC). The same chart without the strip is kept in `pi/wefax/original/`. To copy
    charts elsewhere (a NomadNet page, say), copy the files whose names start with a date: `live.png` is the chart still
    coming in, and only the newest ones are kept (Keep, above).
  - **Noise at the bottom:** a chart whose stop tone is lost runs on until the next chart starts (or 20 minutes), picking
    up plain noise after the chart. That noise, and the stop tone's dark band above it, are cut off before the chart is
    saved, and the label says how many lines went. Only a long run of noise (40 lines or more) at the very bottom is cut,
    and a chart that is noisy all the way down is kept as it is.
  - **Reception log:** every chart saved and every scheduled fax run is written to `pi/fax-log.jsonl` (one line each:
    station, frequency, when, how it started and ended, the S-meter while it came in, and how clean it was: the share of
    its lines that aren't noise, about 80 % for a good chart and under 10 % for one lost in the noise). **Reception log**
    under the charts groups the last 7, 30 or 90 days by station, frequency and hour (your local time), best first, with
    how many charts were good and how many scheduled runs saved nothing. After a week or two it shows which frequency to
    use for each station at each time of day; set the schedule from it.
  - **Auto learns from the log:** a scheduled fax run whose frequency is **auto** uses the log. Once a frequency has
    5 or more tries round that hour (an hour either side, last 30 days; each chart is a try scored by how clean it was,
    each run that saved nothing a try scored 0) and averages 30 % clean or better, auto picks the best of those. A
    frequency tried that often that never gets there is passed over for the best predicted of the others, so auto keeps
    trying new ones until something works. With too little history yet, auto uses the propagation prediction as before.
    The schedule log says which it did (`started on 9110 kHz (auto: it has done best at this hour, 81 % clean over 7
    tries)`). At the end of a run, if its frequency has given little at that hour over 5 or more tries, the log says so,
    and for a fixed frequency suggests auto or another one. The test-pattern scan, when on, still has the last word:
    it listens to every frequency and stays on the one that is actually coming in.
  - **Clock correction:** each phasing measures the sound card's clock again, but one phasing can move the correction by at
    most 100 ppm, so a phasing spoiled by noise can't make the next charts lean.
  - **The right way up:** NOAA sends its charts sideways, so the Pi turns every chart from the five US stations a quarter
    turn to the left before it saves it; the international stations' charts are kept as received (the copy as received, in `pi/wefax/original/`, isn't turned). **Rotate** changes
    how the chosen station's charts are turned, a quarter turn left each time you press it: from the next chart on, and the
    chart coming in now. It is kept on the Pi, so every browser sees the same.
  - **Looking at a chart:** click a chart below, or the big picture, to see it over the page: **⟲ Left** and **⟳ Right**
    turn it (that view only; the arrow keys work too), **Full size** shows it pixel for pixel, **Save** downloads it as you
    see it, and Esc or a click beside it closes it. Ctrl- or Cmd-click opens the file itself in a new tab.
- **Propagation:** with VOACAP installed (`pi/winlink-install.sh` offers it), the station menu shows each station's best
  frequency for this hour and its predicted reliability (the chance a chart is readable), and the frequency menu shows every
  frequency's %, marking those that are off the air at this hour. Picking a station tunes its best predicted frequency.
  The prediction uses the Pi's position (the APRS position, else the Winlink grid), this month's sunspot number (from
  Pat's copy of SIDC's prediction), each station's 4 kW, and a short whip here. It is a monthly average for the hour, not
  today's conditions.
- **Charts by themselves at set times:** the **Schedule** tab (5.17). A weather fax schedule made in an earlier version moves
  there by itself.
- **NAVTEX:** marine safety messages on 518 kHz (international, English), 490 kHz (national) and 4209.5 kHz. **Tune** puts the
  dial 1 kHz below. Messages (ZCZC … NNNN) are listed newest first with their id (station letter, type, number) and kept
  (`pi/navtex.json`); a message heard again is not listed twice. Stations send in set 10-minute slots every 4 hours, and 518
  kHz needs a decent antenna for the low bands.
- **WSPR:** weak-signal beacons on the standard WSPR dial frequencies (160 to 6 m). Every two minutes, from each even UTC
  minute, the Pi records the slot and hands it to `wsprd` (part of WSJT-X: `sudo apt install --no-install-recommends wsjtx`);
  the stations heard are listed with call, grid, distance from you (your APRS position or Winlink grid), SNR, audio frequency,
  drift and power, and kept (`pi/wspr.json`). Nothing is reported to wsprnet.org. 40 and 30 m are good at night, 20 m by day.
- **Radio clock:** WWV (and WWVH) on 2.5, 5, 10, 15, 20 or 25 MHz. The Pi reads the time code WWV sends on a 100 Hz subcarrier
  and shows UTC, the day of the year and UT1 − UTC, and whether it agrees with the Pi's own clock. It needs about two whole
  minutes of signal; it adds what it hears over several minutes, so a noisy signal still gets there.
- **Broadcast:** FM and AM broadcast stations near you, and shortwave broadcasters on the air now. Click one to tune it:
  FM in WFM (88–108 MHz), AM and shortwave in AM. The same row as the other receive tabs works too: choose the station
  in the list box and press **Tune**.
  - **Hearing it:** picking a station plays it in this browser (see **Listen here** below), unless the voice client on
    this computer is already playing it. With the voice client, its receive audio is set for radio listening when you
    pick a station: the **Broadcast: FM radio** preset (full width, no noise reduction, slow levelling, bass and a little
    treble back) or **Broadcast: AM radio** (hiss above 3 kHz cut, light noise reduction). Both are in the Preset list
    under Audio & filters, and "Change the preset with the radio's mode" picks them too. The voice client's link carries
    sound up to 3.4 kHz; **Listen here** in Wide gives FM everything the radio's data jack puts out.
  - **Where you are:** from the **call sign** (the APRS, Winlink or packet one this Pi knows, or one typed in): callook.info
    gives its licence's location (US calls). A **grid square** typed in (4 or 6 characters, e.g. FN31pr) is used instead.
    Nothing is looked up until you press **Find stations**: it sends the call sign to callook.info and the position (to
    about 1 km) to Wikidata.
  - **FM and AM:** stations within 100 km (FM) and 160 km (AM), nearest first, from Wikidata, with the frequency, city of
    licence and power (AM: day / night; some AM stations are off the air or very weak at night) from each station's
    Wikipedia article. It takes 10–20 seconds. Small stations (low-power FM, translators) may be missing, and a distance is
    sometimes to the city rather than the transmitter. (The FCC's own station queries refuse programs since late 2026.)
  - **Scan the band:** the radio tunes every FM channel (88.1–107.9 MHz, 200 kHz apart) or AM channel (530–1700 kHz, 10 kHz
    apart) in turn and reads its S-meter: about 40 seconds. The **Heard** column then shows the S-meter for each listed
    station you can receive here, and strong channels that aren't in the list are added ("not in the list"), strongest
    first. The last scan of each band is kept. **Stop scan**, picking a station, or anything else that tunes the radio
    (a scheduled run) stops it; afterwards the station you had picked is tuned again.
  - **Shortwave:** the EiBi schedule (eibispace.de, updated each season, fetched again at most once a week): what is on
    the air at this minute in the broadcast bands, by language, and by default only what is aimed at the Americas.
    Reception still depends on the band and time of day: in the evening the 31, 41 and 49 m bands (9.4–9.9, 7.2–7.6 and
    5.9–6.2 MHz) are the best bet.

<p align="center"><img src="../screenshots/17-weather-fax.png" alt="Weather fax" width="720"><br><em>Weather fax: the station and frequency, the chart coming in (here the last one, with its label strip on top), and the charts saved below it, newest first.</em></p>

<p align="center"><img src="../screenshots/18-fax-reception-log.png" alt="The reception log" width="720"><br><em>The reception log: each station's frequencies by hour, best first. Auto picks from it once a frequency has had 5 tries at that hour. (Example data.)</em></p>

<p align="center"><img src="../screenshots/23-navtex.png" alt="NAVTEX" width="720"><br><em>NAVTEX on 518 kHz: a message received, with its id, station letter and time. (A test message.)</em></p>

### 5.14 Winlink email

With [Winlink on the Pi](#37-winlink-on-the-pi-optional) installed, you pick the **link** in the Winlink part of the row
under the radio display and press **▶ Start**; the **Winlink** tab has your call sign, grid, and for VARA the bandwidth
(or narrow/wide for VARA FM) and **Drive** (start at −12 dBFS and check for no ALC, as with WSJT-X). For packet, Drive
turns Dire Wolf's audio down before the radio (Dire Wolf always plays at full scale), so the FM deviation isn't too high.
Each link keeps **its own Drive**: the slider sets the one for the link picked under the radio display (VARA HF, ARDOP and
packet rarely want the same level).

**Drive check.** Every transmission leaves its audio peak and the radio's ALC and power readings, and under the Drive slider
the Winlink tab says what they show for that link, from its last 30 transmissions at the current Drive (it needs 5):
- **Lower it** when the audio reached full scale (0 dBFS: the sound card clips, which distorts the signal) in more than one
  transmission, or when ALC runs high (4/15 or more): 3 dB down for clipping, 2 dB for ALC. It also goes back down to a
  lower Drive that gave the same power with less ALC: once the radio's power has levelled off, more drive only adds ALC
  (on the author's FT-897D power stops rising at about −8 dBFS peak, with ALC 2–3/15).
- **Raise it** when ALC stays idle and the peaks are below −6 dBFS: up to 3 dB, leaving the peaks about 3 dB below full scale.
- Otherwise **about right**. For VARA FM and packet there is no ALC to read and FM deviation can't be measured here, so only
  clipping counts; check your deviation on another radio.

The same check runs for the Pi's own modes (fldigi, PSK/RTTY, the CW keyer and SSTV), each on its own **Level**, shown under
its settings once it has 3 transmissions at that Level; **Use** sets the Level it suggests (between transmissions).

**Use** sets the suggested level (Winlink must be stopped). It only advises: nothing changes by itself. The same check, for
Dire Wolf, is under **Transmit level** on the APRS page. The readings are kept in `drive-advice.json` next to the bridge.

| Link | For | Modem on the Pi | Radio | In Pat, connect with |
|---|---|---|---|---|
| **VARA HF** | HF gateways | xara (500, 2300 or 2750) | DIG | VARA HF |
| **VARA FM** | 2 m / 70 cm VARA FM gateways | xara (narrow for 12.5 kHz channels, or wide) | FM | VARA FM |
| **AX.25 packet** (1200 baud) | 2 m / 70 cm packet gateways and nodes | Dire Wolf | FM | AX.25 |
| **ARDOP** | HF gateways (ARDOP is free and open) | ardopcf | DIG | ARDOP |
| **Telnet** | a Winlink server over the internet | none | left alone | Telnet |

Telnet uses no radio at all: the voice client and APRS keep running, and another computer taking control doesn't stop it.
PACTOR needs an SCS hardware modem and is not supported. For ARDOP, Pat keys the radio itself (through the bridge, so
every lock applies), and **Drive** sets ardopcf's own transmit level (−12 dB is 25 %); like Dire Wolf, ardopcf's
connection for Pat is kept to the Pi itself, or Winlink stops.

For packet, Dire Wolf runs only for Pat: no digipeater and no beacons (that is APRS's job). Its connection for Pat is
kept to the Pi itself (a small library, `localonly.c`, built the first time); if it were ever open to the network, the
bridge stops Winlink at once and says so. APRS and Winlink can't run at the same time: both need the radio.

**xara's speeds ("registered").** VARA itself has two tiers. Without a licence key, VARA keeps to its lower speed levels.
With a key, bought from VARA's author, it uses all of them. xara is separate, open-source software (MIT licence) and
has no licence key of its own. The VARA key belongs to VARA's software and is never needed or read by xara. xara's
`registered` setting is left over from copying VARA's two tiers: it only decides whether xara offers the higher speed
levels. It is **on** in this project's build (`pi/winlink-install.sh` builds with `--features alsa,registered`, and
xara then starts with the higher speeds), as in other maintained copies of xara. A link still runs only as fast as both
stations and the band allow, so the higher levels are used only when the other station offers them too. To keep xara to the
lower speeds, add `--unregistered` to xara's start-up options, or build without `registered`.


<p align="center"><img src="../screenshots/13-winlink-tab.png" alt="The Winlink tab" width="720"><br><em>The Winlink tab: call sign, grid, and for VARA HF the bandwidth and Drive. The link is picked, and Winlink started, in the row under the radio display; while it runs, the latest log lines show below.</em></p>

1. **Pick the link and press ▶ Start** (under the radio display). Over the radio, if the voice client is connected, the panel asks to stop it: there is one audio link at a time.
   The radio goes to DIG (VARA HF) or FM (VARA FM, packet).
2. **✉ Mailbox** opens Pat's page on the Pi (port 8092). Write mail, then **Connect**, pick the transport (**VARA HF**,
   **VARA FM**, **AX.25** or **Telnet**) and a gateway from the list, and connect: Pat tunes the radio and the modem does the rest.
   **You don't have to stop and restart to change links:** picking another transport in Pat's Connect window switches the
   modem and the radio's mode (DIG or FM) right away, while you open the gateway list; Connect itself checks it once more
   (and for VARA HF uses the bandwidth Pat asks for). Over the radio, a connected voice client or APRS keeps Pat from taking
   the radio, and Pat shows why. PACTOR isn't available here. Pat asks for your Winlink password
   the first time; it stays in Pat's settings on the Pi.
   **Transports shown in Pat** (Winlink settings) picks which transports Pat's Connect window and its gateway list offer:
   VARA HF, VARA FM, AX.25, ARDOP and Telnet out of the box; AX.25+agwpe and PACTOR if you tick them. PACTOR needs an SCS
   modem, which isn't supported here, so a Connect over it is refused. AX.25+linux and AX.25+serial-tnc need hardware the Pi
   doesn't have, so they never appear. Reload Pat's page after a change; a Connect
   on a transport that is turned off is refused.
3. **■ Stop** when you are done (or **⏹ Stop all**).

**Waiting for a clear channel.** Before calling, Pat waits until the modem hears the channel clear. On VARA FM, xara
tells a station from the radio's own hiss (squelch open) by learning that hiss: in its first second, and again after every retune, such as Pat's tuning to the gateway. After a
retune it first gives the radio about 2 seconds to settle (a band change mutes the radio for a moment), then learns for
a second, so allow about 4 seconds. It learns the frequency the bridge last set, so a turn of the radio's own dial isn't
noticed. If Pat waits a long time with nothing on the frequency, cancel and Connect again.

The tab shows the last lines of the Winlink log. The whole log (Pat, xara and the bridge, with dates) is kept on the Pi
in `~/.local/state/xara/winlink.log`; past 2 MB the old one is kept as `winlink.log.1`.

**xara's own page.** While Winlink runs over VARA HF or VARA FM, xara shows its own page at `http://<Pi address>:8090/`:
the link state, the station and the frames going back and forth. It is read-only: it can't key the radio or change
anything, and it isn't there when Winlink is stopped or uses packet, ARDOP or telnet.
The **📡 xara** button next to ✉ Mailbox opens it. ▶ Start with VARA HF or VARA FM opens it by itself in its own tab
(it shows "Waiting for xara to start…" until xara is up); untick *Open xara's page* in the Winlink tab to stop that
(saved in that browser). While that tab stays open it reloads whenever xara starts again, for example after you switch
back to VARA in Pat. During a call, Pat's gateway list never changes the modem, so the page keeps running.

The modem keys the radio through the bridge's CAT port, so every lock, the transmit time limit and the high-SWR shutdown
apply. If another computer takes control, Winlink stops. Pat's
page has no password of its own: anyone who can open the panel can open it while Winlink runs.

### 5.15 APRS

APRS runs on the Pi with [Dire Wolf](https://github.com/wb2osz/direwolf) as the modem, digipeater and iGate (installed by
`pi/winlink-install.sh`, or `sudo apt install direwolf`). Like Winlink, it takes over the radio while it runs: the radio goes
to the APRS frequency in FM, the voice client can't connect, and every transmit lock and safety check applies, because Dire Wolf
keys the radio through the bridge.

APRS has **its own page**, `http://<Pi address>:8080/aprs`: the **APRS** part of the row under the radio display has Start/Stop and
**APRS page** (with the number of unread messages). Keep it open on another screen or a tablet; it uses the same sign-in and control rules as the panel.

<p align="center"><img src="../screenshots/14-aprs-page.png" alt="The APRS page" width="760"><br><em>The APRS page: the map with each station's symbol, a moving station's track, internet stations outlined in blue, and the Messages tab. (Test stations.)</em></p>

- **Top bar:** whether APRS is running and on which frequency, internet, digipeater and iGate status, **Start / Stop APRS**,
  **Beacon now** (your position, once) and **📍 My position** (then click the map where your station is).
- **Map:** every station with a position, with its APRS symbol and call; your own in green. Moving stations leave a track
  (orange; dashed blue if from the internet). A track point is recorded each time a station moves 75 m, not on a timer: while a
  station sits in one place, that point's time range just grows. Click a station for its comment, distance and bearing, how it was
  heard, its speed and altitude, and these buttons:
  - **Message**.
  - **Follow:** the map keeps the station in view and draws its whole kept track in pink, with a dot at each track point.
    Hover over a dot to see when the station was there: a time, or a range with how long it stayed. If it came back to
    the same spot (within 75 m) on another trip or day, every visit is listed. **stop** in the bar at the top ends it.
  - **Pop out:** the same, in a window of its own with only that station, until you close it.
  - **Add to my list:** adds the station to **Only these** on the Maps tab.

  Online the map is OpenStreetMap; without internet it uses the maps downloaded to the Pi (below).
- **Weather stations:** their popup shows temperature, humidity, wind (direction, speed, gusts), pressure, rain (last hour, 24
  hours, since midnight), snow and sunlight, whatever the station sends, in your units; the list shows their temperature.
- **Stations:** the same stations as a list, newest first, with distance and bearing, how long ago, and the path. Type in
  "Find a station" to filter; click one to see it on the map. **Clear list** empties the list and packet log.
  Stations heard on the radio are **remembered** when APRS, the bridge or the Pi restarts (internet-only stations are not:
  they come back from APRS-IS by themselves). **Forget stations** (Settings) clears out ones not heard for 1 hour up to
  30 days, or never; 1 day out of the box.
- **Messages:** one button per station you've exchanged messages with. Messages to you are acknowledged automatically, every time a
  copy arrives, and shown once; yours are sent with a number and repeated after 30, 60, 120 and 240 s until acknowledged:
  "✓ delivered", or "✗ no answer" after 5 tries (about 11 minutes). "✗ refused by their radio" means the other station's radio sent
  back a reject: usually its message memory is full, or it is set not to accept messages. Bulletins heard show below. The To box takes call signs only: a bulletin address (BLN…) is refused there, because a bulletin has no number and nobody acknowledges it. The tab shows a red count of unread messages, and the panel's **APRS page** button the same number.
- **Bulletins:** send your own bulletins to every station, repeated on a schedule (nobody acknowledges a bulletin, so
  repeating it is how it gets heard).
  - **Type:** **Bulletin** (news, lines 0-9, sent to BLN0-BLN9), **Announcement** (a coming event, letters A-Z, BLNA-BLNZ)
    or **Group** (a line plus a group name of up to 5 letters or digits, e.g. BLN1WX). "sent to" shows the address.
  - **Text:** up to 67 characters.
  - **Start:** now, or **At…** a date and time. **Repeat:** once, or **Every…** 5 to 1440 minutes **for** a number of
    hours (0 = until the end time). **Daily:** the same again each day at the start time. **Until:** when to stop; needed
    for daily and for repeats with no hours, 31 days ahead at most. The line under **Schedule** reads the schedule back.
  - **Quick start** fills in common schedules: a bulletin every 10 minutes for 2 hours, an announcement hourly for 24
    hours, or a daily net reminder (every 30 minutes for 2 hours from 5 pm, for a week). Check the text and times, then
    press **Schedule**.
  - **My bulletins** lists each one with its schedule, how many times it has been sent, and the next send. **Send now**
    sends it once more at once; **Edit** fills the form (leave the start time alone and the schedule carries on; change
    it and the schedule starts again); **Stop**, **Resume**, **Delete**. Up to 20 can be scheduled at once.
  - They go out only while APRS is running. A send missed while APRS was off is skipped, not sent late, and two of
    yours are always at least 20 s apart. **Heard from others** lists bulletins other stations sent.
- **Packets:** everything heard, with what came from the internet in blue and what this station sent in amber.
- **Maps, stations on the map:** live filters, kept in your browser, that change only the map: stations **heard on the radio** and
  **from the internet**; the kinds **moving**, **fixed**, **weather**, **digipeaters, iGates** and **objects**; **track lines** for
  radio and internet stations, and how far back they go (**Tracks from** the last hour to all that is kept). **Only these** takes calls
  separated by commas, with `*` as a wildcard (`KF5*`); tick **show only the stations in that list** to hide the rest. A followed
  station is always shown. **Forget stations** is here too (the same setting as on the Settings tab).
- **Maps (offline maps):** download maps to the Pi so the map works with no internet. Choose **Around** (your position or
  the centre of the map now), **Radius**, **Detail up to** (zoom 10 region, 12 towns and main roads, 14 streets, 16 most detail),
  **Street detail within** (the zooms above 12 only within this distance: much smaller files) and the **Map** (USGS topo or
  imagery, public domain, US only). It shows the number of tiles and the size before anything is downloaded, and refuses more than
  the administrator's limit or the free space. Downloading runs on the Pi: the page can be closed, and **Cancel** stops it.
  **Saved on the Pi** lists each area with **Show**, **Update** (fetches what is missing) and **Delete**. **Map shown** is
  *automatic* (online with internet, offline without), OpenStreetMap, or an offline map. Areas are MBTiles files in
  `~/.local/share/yaesu-netradio/maps` on the Pi. Typical sizes: 15 miles to zoom 14 with streets within 5 miles, about 5 MB;
  60 miles to zoom 14 with streets within 15 miles, about 100 MB.

<p align="center"><img src="../screenshots/16-aprs-offline-maps.png" alt="Offline maps" width="760"><br><em>An offline USGS topo map, drawn from the Pi with no internet, and the Maps tab with the download settings and the saved area. (Test stations.)</em></p>

- **Settings:** your call sign with an SSID (-10 is usual for a home station or iGate), symbol, position (grid square or
  latitude/longitude, or the 📍 button), comment, beacon interval (or off), **Transmit level** (Dire Wolf's audio turned down before the radio, −12 dB out of the
  box: lower it if stations can't decode you cleanly), path (WIDE2-1 for a fixed station, WIDE1-1,WIDE2-1
  for mobile or portable), your region's APRS frequency, **internet stations**, **Forget stations** (how long a station not heard stays on the
  list), and **Units** (miles, mph and feet, or kilometres,
  km/h and metres; kept per browser).
- **Internet stations:** stations near you from APRS-IS, read only. Anything that came from the internet and was not heard on
  the radio is outlined in **blue** on the map, in the list and in messages, so you always know whether you can reach a station by
  radio. The Pi checks for internet when APRS starts and every few minutes; without it, the internet features switch off by
  themselves and come back when it returns.
- The digipeater and iGate are set on the [administration page](#7-administration-page-reference): fill-in digipeating
  (WIDE1-1) is on out of the box; wide-area digipeating, extra aliases and the iGate are there too.
- Not yet: worldwide offline maps (Protomaps), a second receiver for APRS in the background, weather and HF APRS.


**On HF, over VARA.** APRS can also run on the VARA modem (section 5.23). If VARA is running, **▶ Start** next to APRS switches APRS on on it
and the frequency stays as it is. If it isn't, and the Link in the APRS page's Settings is VARA HF, Start starts both on the APRS page's own frequency.

### 5.16 VarAC log (read only)

**VarAC log** (next to the APRS page button) opens a page that shows VarAC's own database on the Pi, read only: chat grouped by
QSO, CQs and beacons, broadcasts, VMail, alerts, the QSO log, and what is connected now. It never changes anything in VarAC and
can't control it: VarAC runs in its own window, set up and operated as its author intends. The page reads
`~/VarAC/VarAC.db` (the bridge's `--varac-db` option changes that) and says so if it isn't there.

### 5.17 Schedule (modes at set times)

The **Schedule** tab (next to Winlink) runs modes by themselves at set times: weather fax, NAVTEX, the radio clock, WSPR and
APRS. Each entry has a start time in **UTC**, a length (1 minute to a whole day) and the days it runs (every day, or chosen weekdays).

<p align="center"><img src="../screenshots/19-schedule.png" alt="The Schedule tab" width="720"><br><em>The Schedule tab: what runs in the next 24 hours (one run skipped by hand), and the entries with their UTC time, length, days and what they do.</em></p>

- **Overlapping entries:** the one that started last runs, and the longer one comes back after it. For example, APRS all day
  (00:00 for 1440 minutes) with weather charts at 06:05 gives APRS, then the charts, then APRS again.
- **Receive mode that is only listening** (fax waiting between charts, NAVTEX, the radio clock or WSPR) doesn't stop a
  scheduled entry: it takes the radio, and afterwards Receive comes back on with your station and frequency.
- **Warnings 10 and 5 minutes ahead:** every open panel shows a pop-up, **Scheduled run coming up**, with the entry, its
  start time and what it will stop, for example "It will stop PSK31 / RTTY and put it back when it is over".
  - **Skip this run** keeps the radio as it is: that one run is skipped ("skipped by …" in Next 24 hours and the Log). It
    needs control of the radio, like the rest of the Schedule tab.
  - **Let it run**, closing the pop-up, or no panel open at all: nobody skipped it, so at the start it takes over what you
    are doing that it can put back afterwards: Receive (even with a chart coming in), PSK31 / RTTY, CW, SSTV, fldigi, LSB
    voice and APRS, and it starts even if someone has control or used the controls just now. The Log says what it took
    over.
  - **Never taken over**, warning or not: transmitting, Winlink, the packet terminal, a voice or data client, or an app on
    the CAT port. The pop-up says so ("It can't start while Winlink is running"); the slot then waits up to 5 minutes and
    is **skipped** ("radio in use").
  - The takeover needs the warning to have been up since at least 4 minutes before the start. If the bridge was restarted
    just before a slot, the slot instead waits for the radio to be free (nobody in control, no mode on, controls not used
    for 10 minutes), as without a warning.
- **Manual control wins:** using any control during a scheduled run makes it yours ("taken over") and the schedule leaves the
  radio alone. **⏸ Pause** stops it starting or stopping anything; **▶ Resume** hands the radio back. What is already running
  and matches the current slot is taken back without a restart.
- **Afterwards:** when nothing more is scheduled, the radio goes back to the frequency and mode it had before the first run,
  and what the run took over comes back on (for example Receive on your fax station, or PSK31 on your frequency). If that
  can't be started again, the Log says why.
- **A chart still coming in when the time is up:** a fax run doesn't cut it off. It keeps going until that chart's stop
  tone (at most 20 minutes more), unless another scheduled run needs the radio, and the Log says "time's up, but a chart is
  coming in".
- **Weather fax defaults:** **Add the default weather fax times** adds New Orleans (NMG; the analyses from 23:58, 05:58, 11:58 and
  17:58 UTC, 37 minutes each, and the forecast blocks at 06:55 and 18:55) and Point Reyes (NMC, 03:05 and 15:05, switched off). They are on
  **auto** frequency: when the slot starts, the one VOACAP predicts best among those on the air then (without VOACAP, the
  lower one at night and the higher one by day). A new Pi starts with them. The times are from
  NOAA's schedules (dated 2023–2024), so check and edit them. The analyses start 2 minutes before New Orleans' test pattern
  (00:00, 06:00, 12:00, 18:00, five minutes before each analysis): if no test pattern comes in, the station isn't reaching
  you on that band.
- **Test pattern scan** (fax entries, **Scan at the test pattern**, ticked by default): a run that starts 1 to 3 minutes
  before the hour, like the New Orleans :58 slots, listens at the hour to each of the station's frequencies on the air
  then. The station sends the same on all of them. Each gets 2 s for the radio to settle and 10 s scored from the audio:
  the fax band (1500-2300 Hz) against a part of the passband a fax doesn't use, in dB, so band noise reads about 0 dB
  whatever the S-meter says. It stays on the best for the chart: one at 6 dB or more, or 3 dB or more and 3 dB above the
  worst. Nothing like that: it tries again until 3 minutes past the hour, then goes back to the entry's own frequency.
  It is settled by about 4 minutes past, before the chart at 5 past. One line in the Log, for example "test pattern scan:
  4317.9 kHz 11 dB, 8503.9 kHz 0 dB, 12789.9 kHz 1 dB, 17146.4 kHz -1 dB: staying on 4317.9 kHz, New Orleans NMG is
  reaching you there", or "… nothing above the noise, back on 4317.9 kHz (New Orleans NMG may not be on the air, or isn't
  reaching you)". Afterwards your Receive station and frequency come back as before.
- **Test pattern check** (when the scan is unticked): the run stays on its frequency and logs whether a start tone came by
  5 minutes past the hour, for example "a start tone heard at 18:00:12Z on 8503.9 kHz, S7: New Orleans NMG is reaching
  you" or "no start tone from 18:00Z to 18:05:00Z on 8503.9 kHz, S8: New Orleans NMG may not be reaching you on this
  frequency (or sent no test pattern)".
- Entries still at the old times (00:05 and so on) count as the defaults, so they aren't added twice. From December 1 to May 14 the tropical cyclone slot carries the
  48-hour high wind/wave warning chart instead.
- **Control (transmitting entries only):** an entry that transmits (APRS) has a **Control** setting. Receive-only entries
  don't have one and can be anywhere.
  - **Automatic** (the default; nobody is watching): FCC 97.221(b) applies, so the entry must be on 6 m or higher, or in
    the HF segments where automatic control is allowed (for example 7.100–7.105 or 14.0950–14.0995 MHz). Anywhere else
    it is refused when saved and again when it starts, with the reason, for example "7.1100 MHz is outside the FCC
    97.221(b) automatic-control segments". Ticking **Proceed outside the 97.221(b) segments (operator override)** lets
    it run there anyway. That is your decision as control operator: below 6 m outside those segments, 97.221(c) allows
    automatic control only when answering a station under local or remote control.
  - **Remote** ("I'm monitoring this station"): you, the control operator, watch the station while the entry runs and can
    stop it (97.109(c)), so there is no segment check.
  - **Confirmation:** turning on Remote, or an override that is actually needed, opens a pop-up. Tick **I am the control
    operator. I am responsible for the legal operation of this station.** to save. The confirmation is kept with the entry,
    together with the station's call sign (the APRS page's, without the SSID) and the date, and it is logged. Editing the
    entry otherwise doesn't ask again. Turning the setting off and on again, or changing the station's call sign, does:
    until the entry is saved again, it is not started ("edit and save it again"). The software can't tell whether you are
    really monitoring: Remote is your word for it.
  - **What still applies, whatever the setting:** the high-SWR lock, the transmit time limit, forced simplex (no repeater shift) for data modes, one
    owner of the radio at a time, and every other transmit check. The Entries list shows each entry's control, and the
    log records "remote control" or "operator override" with the call sign each time it starts.
- **Next 24 hours** shows each window with what happened: running, done, skipped, taken over, or paused for another entry.
  The **Log** keeps the last 200 lines. The schedule, its state and the log are kept in `pi/schedule.json` across restarts.

### 5.18 fldigi (Olivia, Contestia, MT63, MFSK, Thor, Feld Hell)

The **fldigi** mode button runs [fldigi](http://www.w1hkj.org/) on the Pi as the modem, with no screen (it runs under Xvfb),
and the radio in DIG on the dial shown. The panel picks the mode, sends what you type and shows what fldigi decodes. fldigi's
own window and settings are never used: the bridge writes them each time (in `~/.local/state/ft897-fldigi`, so a desktop
fldigi's settings are not touched).

<p align="center"><img src="../screenshots/24-fldigi.png" alt="fldigi" width="720"><br><em>fldigi in Olivia 8/500: the mode, audio frequency and switches on top, the received text on the left, the Send box and buttons on the right. (On the simulated radio.)</em></p>

- **Install once:** `sudo apt install --no-install-recommends fldigi xvfb` (about 8.6 MB with flmsg and flamp). The loopback
  sound card from [3.7](#37-winlink-on-the-pi-optional) is needed too. Until both are there the mode says what is missing.
- **Modes:** Olivia 8/250, 8/500, 16/500 and 32/1000, Contestia and Contestia 4/250, MFSK16 and MFSK32, Thor 16 and 22, MT63 500, 1000 and 2000,
  Feld Hell and PSK63. Olivia and Contestia copy well below the noise but are slow; MT63 is robust, fast and wide (the NBEMS
  nets use MT63 2000 on VHF and Olivia or MT63 on HF); MFSK and Thor are in between; Feld Hell prints the text as a picture.
  The width is shown in the list and as two pink lines on the waterfall.
- **Tuning:** click the signal on the waterfall: its centre goes to **Audio** (on the air you are at the dial plus that, as
  the line under the frequency says). **AFC** follows a station that is a little off; **Squelch** is fldigi's own.
  **Rev** swaps the high and low tones (some RTTY, or a station on the other sideband).
- **RxID:** many digital stations start each over with a short mode ID (RSID), and some also paint their call or mode as
  text on the waterfall (a "video ID"). With **RxID** on, fldigi listens for the mode ID across the whole passband; when it
  hears one it switches to that mode and tunes to it, and the panel follows (the bridge's log notes what it found).
  Receive only: the panel never sends an ID (TXID stays off).
- **Sending:** type in Send. **Enter** sends the line and keeps transmitting (fldigi sends its idle) so you can keep typing;
  **Ctrl+Enter** sends and goes back to receive; **Receive** goes back after what is queued; **Stop** or **Esc** ends at once.
  The buttons (CQ, Answer, …) are the same as for PSK/RTTY, with the same `{CALL}`, `{THEIR}`, `\n` and `<RX>`. After 30 s
  of nothing to send the bridge puts fldigi back to receive.
- **Level:** 0 dB sends fldigi's audio as fldigi plays it, which for Olivia, Contestia and the other tone modes is only
  about −12 dBFS at its loudest: on the FT-897 that is about a fifth of full power and no ALC. Above 0 the bridge boosts it,
  up to +12 dB (clipped at full scale, so don't go past the point where the power stops rising). These modes splatter when
  driven into ALC: raise Level until the power is where you want it with the ALC at zero or just moving. Changing it while
  fldigi runs restarts only the audio link.
- **How it is joined:** fldigi's audio goes through the loopback sound card and the bridge's audio link (as Winlink's modems
  do), so it needs the audio link: a voice client is asked to stop first. fldigi keys the radio through the bridge's CAT port,
  so every transmit lock applies; its own frequency, mode and VFO commands are answered by the bridge and never reach the radio.
  If the bridge refuses its PTT (a safety lock, or someone else is transmitting), fldigi's transmission is stopped and the
  reason shown. TXID and PSK Reporter spotting are off. fldigi's control port (XML-RPC, which can make it transmit) is kept
  on the Pi: fldigi 4.2 opens it to the whole network whatever it is told, so the bridge starts it with `localonly.so` (as
  for Dire Wolf; a C compiler is needed once to build it) and stops fldigi if the port is open to the network anyway.
- **Leaving:** another mode, a favorite, an app changing the radio's mode, APRS, Winlink or another computer taking control
  stops fldigi. The administrator can lock **fldigi** under Modes.

### 5.19 Packet terminal (BBS and nodes)

The **Packet** tab is a terminal for connected-mode packet (AX.25, 1200 baud) through Dire Wolf on the Pi: for reading and
sending messages on a packet BBS, or using a node. It needs Dire Wolf and the loopback sound card, as APRS does.

<p align="center"><img src="../screenshots/20-packet-terminal.png" alt="The packet terminal" width="720"><br><em>Connected to a BBS through a digipeater, with <b>Keep trying</b> ticked; the command line under the terminal is open once connected. Below: every packet heard (Monitor all) and the stations heard here. (Test stations.)</em></p>

- **Settings:** your **call sign** (with an SSID if you like, e.g. W5PL-1), the **frequency** in MHz (FM simplex on 2 m,
  1.25 m or 70 cm; ask locally which one your BBS or node uses) and the **Level** (about −12 dBFS, as for APRS).
  **AX.25 2.0** is for an old BBS that never answers Dire Wolf's version 2.2 connect request.
- **▶ Start** puts the radio on the frequency in FM, simplex, and the terminal has the radio to itself (like APRS: a voice
  client is asked to stop; APRS, Winlink, fldigi and the DIG modes are refused while it runs). **■ Stop** disconnects first.
- **Connect to** a BBS or node, **via** up to 7 digipeaters or nodes in order. The terminal shows what it sends; type a
  command in the line below and press Enter (for example `L` to list messages, `R 12` to read number 12, `B` to leave).
  **Disconnect** ends the connection, **Clear** empties the screen.
  - **Command buttons** under the terminal hold the usual commands, so you don't need to know them: pick **BBS** or
    **Node** (it follows the prompt by itself: a node's prompt ends in `}`, a BBS's in `>`). A button without … sends
    its command at once (`L` new messages, `LM` yours, `LB` bulletins, `RM` read yours, `I` info, `?` help, `B` bye;
    on a node `N` nodes, `P` ports, `U` users, `BBS` its mailbox). A button with … puts the command in the line for you
    to finish, for example `R ` then the message number, and press Enter. Hold the pointer on a button for what it does.
    Most BBSs (BPQ, FBB, JNOS, a TNC's mailbox) know these; `?` lists the ones yours has.
  - **✉ Write…** (BBS only) sends a message in one go: personal (`SP`, to a call, or `call@BBS`) or a bulletin
    (`SB`, to ALL), a subject and the text, ended with `/EX`, as you would type them. The BBS answers with the
    message's number and sends it on when it next forwards. Up to 1000 characters in all. The command line stays locked until you are
  connected (what you type goes to the station you are connected to); its hint says what it is waiting for.
  - **Through a digipeater** each packet goes out twice (you to the digipeater, the digipeater onward) and the answer
    comes back the same way, so everything takes longer. Dire Wolf allows for it: it waits 4 s for an answer, times
    (2 x the number of digipeaters + 1), and asks 8 times before giving up (about 2 minutes with one digipeater). Use
    the SSID a node's beacon names: `N0NODE Packet Node ... Connect via MYTOWN to: N0NODE-13 for the node` means
    Connect to `N0NODE-13`, via `MYTOWN`. Dire Wolf remembers the path it first used to each station and would use it
    again, so when you change **via** for a station you have already tried, the terminal restarts Dire Wolf first (a few
    seconds; the terminal says so).
  - **Keep trying:** with it ticked, a connect that gets no answer is sent again, up to 4 attempts in all; the panel
    shows which attempt it is on, and **Disconnect** stops it. Over a slow path the station often answers just after
    this end has given up (Dire Wolf then tells it "not connected", and it keeps calling back); the next attempt
    connects properly.
- **Monitor all** shows every packet heard below the terminal (ours are always shown).
- **Heard here:** every station the terminal hears (with Monitor all on) is listed with its frequency, when it was last
  heard and its last text, nodes and BBSs first (a station sending an ID, beacon or node broadcast, or naming BBS, BPQ,
  JNOS, FBB, RMS and the like), then stations in a connected-mode QSO. **Use** puts one in **Connect to** (and its
  frequency, which applies at the next Start). The list is kept on the Pi (`pi/packet-heard.json`); **Clear** forgets it.
  There is no directory of packet BBSs and nodes, so this is how to find them: listen.
- **Winlink packet gateways nearby:** the 1200 baud packet gateways on 2 m, 1.25 m and 70 cm within 300 km, nearest first,
  from Pat's copy of Winlink's gateway list (with distance, bearing, and **Heard** if their call has been heard here).
  **Refresh** has Pat download the current list from winlink.org (at most every 10 minutes). These gateways speak
  Winlink's mail protocol, not a chat prompt, so connect to them with Pat (Winlink tab, AX.25): click the Pat address to
  copy it, then paste it in Pat's Connect.
- **Safety:** nothing is sent but what you do (a connect, a line, a disconnect, and the acknowledgements AX.25 needs while
  connected). Your call is not offered to others, so nobody can connect to you. A connect that is never answered is retried
  6 times; a connection with nothing typed for 30 minutes is closed. Every transmit lock applies; Dire Wolf keys through the
  bridge's CAT port and its AGW port is open to the Pi only.

### 5.20 Mail (read and write Winlink mail)

The **Mail** tab reads and writes your Winlink mail on the Pi without opening Pat's page. Pat still keeps the mailbox and
does the sending and receiving: the tab talks to Pat for you. Reading and writing never use the radio.

<p align="center"><img src="../screenshots/25-mail.png" alt="The Mail tab" width="720"><br><em>The Mail tab: the Inbox on the left and the message picked on the right, read on the Pi without using the radio. (Test messages.)</em></p>

- **Folders:** Inbox, Outbox, Sent and Archive. Unread messages are in bold, and the tab shows how many there are
  (**Mail (2)**). Opening a message marks it read; **Mark unread** undoes that.
- **A message:** who it is from and to, the date, the text and its attachments. Click an attachment to download it.
  Winlink forms (`.xml`) also have **View form**, which shows the form as Pat draws it, in a locked frame where nothing in
  it can run.
- **Reply**, **Reply all** (leaves out your own call), **Forward** (the attachments go too), **Archive** (or **To the
  Inbox** from the Archive) and **Delete**. Pat has no deleted-items folder, so Delete asks first and can't be undone.
- **✉ New message:** To and Cc take call signs (`N0AAA`, `N0AAA-10`) and e-mail addresses, separated by commas. You can
  attach up to 10 files, 4 MB in all (Winlink is slow: keep them small). **Peer-to-peer only** keeps the message off the
  gateways. **Put in the Outbox** files the message; it goes at the next Winlink connect (start Winlink under the radio
  display, then Connect in Pat with **✉ Mailbox**).

**Which Pat.** While Winlink runs, the tab uses Winlink's Pat. Otherwise, opening the tab starts Pat by itself on the Pi
for Mail only: with no radio, no modems and no listening, so it can't transmit. It stops after 15 minutes without use,
and as soon as Winlink starts (Winlink's Pat takes over, with the same mailbox). Your call sign comes from the Winlink tab.

**Sign-in.** When the panel has a password (operator or administrator), Mail asks for it: anyone who can open the panel
could otherwise read your mail. Mail doesn't need control of the radio, so you can read mail while someone else operates.
Without any password set, Mail is open to anyone who can open the panel.

### 5.21 FreeDV (digital voice)

FreeDV is digital voice for HF. Nearly every FreeDV station now uses **RADE** (the Radio Autoencoder, FreeDV 2.x): a
neural network turns your voice into a block of tones about 1.5 kHz wide, centred about 1.5 kHz up the audio, and the
other end turns it back into natural-sounding speech. The older modes (700E, 700D, 1600) use the Codec 2 speech codec.
A weak FreeDV signal sounds clean, with no hiss, or not at all; there is nothing in between. Both stations need FreeDV:
an SSB listener hears only a buzz.

- **Starting:** press **FreeDV** in the mode buttons. The radio goes into DIG (USB) on the dial shown, like PSK/RTTY, and
  stays there. It needs the **voice client** (Start FT-897 Voice), with your headset, as for voice; an FT8 / data audio client
  can't be used with it. FreeDV is upper sideband on every band, including 40 and 80 m. The usual frequencies are
  **14.236 MHz** and **7.177 MHz**, then 3.625, 18.118, 21.313, 24.933 and 28.330 MHz; the band buttons start there.
- **Talking:** hold PTT (the button or Space) as for voice. The Pi turns your voice into FreeDV as it goes out. The signal starts
  a little after the key (FreeDV sends voice in blocks: 40-160 ms, RADE 120 ms, so up to about 0.3 s), so wait a moment
  before you speak, and keep PTT down until you have finished the last word. In RADE V1, when you let go of PTT the radio
  stays keyed about 0.3 s more to send the end-of-over frame with your call sign.
- **Listening:** the Pi decodes what it hears and the voice client plays the voice. The line under the mode shows **in sync**
  and the signal-to-noise ratio while a FreeDV signal is coming in (a green dot; in RADE also how far off frequency it is,
  which RADE corrects by itself), or "no FreeDV signal". The dot comes on once the lock has held for a second at a usable
  SNR, so noise and other modes don't flicker it. Out of sync you hear
  silence; tick **Hear the radio when not in sync** to hear the radio itself instead (hiss, or an SSB station on the frequency),
  which helps to tune. The waterfall still shows what the radio hears, so you can see the FreeDV block.
- **Mode:** **RADE V1** (the default) is what almost everyone uses now, in FreeDV 2.x: natural-sounding speech, copes well
  with fading, needs a fair signal (about 0 dB SNR and up). **RADE V2** is the newer RADE of FreeDV 3.0, still in beta,
  for weaker signals. **700E**, **700D** and **1600** are the older modes, rarely heard now. The other station must use the
  same one. Check FreeDV Reporter (qso.freedv.org) to see who is on and in which mode.
- **Call signs:** your call sign (the one entered under APRS, Winlink or Packet) goes out with every transmission, as FreeDV
  itself does it, and the call signs of the stations you hear come up under **Heard**, with the time and SNR. In RADE V1 a
  call sign comes at the end of each over (FreeDV's own coded format, so FreeDV users and FreeDV Reporter see yours); in
  700D/700E/1600 about 10 s after the station starts talking. RADE V2 doesn't send call signs yet. **Clear** empties the list.
- **Level:** how hard the FreeDV signal drives the radio. FreeDV is a data mode on the air: keep the ALC at zero or just
  moving, and expect the power meter to read well below the radio's full power (FreeDV's average power is well below its peaks). The administrator's maximum transmit level applies. -6 dBFS is a good start; set it with the radio
  into a dummy load the first time.
- **The voice client's settings** still apply. The receive side gets decoded speech, so its preset is "No processing";
  noise reduction does little on FreeDV. On the transmit side, leave compression low: Codec 2 does best with natural speech.
- **FreeDV Reporter** ([qso.freedv.org](https://qso.freedv.org)), the live list of FreeDV stations that FreeDV users
  watch. While FreeDV mode is on, the panel lists the stations on your band (or **all bands**): call sign, frequency, mode,
  who they heard last and how well, how long ago, grid square and their message. A station transmitting now is
  highlighted. **Click a station** to tune the radio to it; if it uses a mode the panel has (RADE V1, RADE V2, 700E, 700D,
  1600), that mode is chosen too. You need control of the radio, and not while transmitting.
  Tick **Put me on the list** to be on it yourself, as the FreeDV app does: your call sign, grid square, frequency and mode,
  "Transmitting" while you talk, and the stations you decode with their SNR. That is how other operators see you are on and
  call you. **Grid** is the grid square shown (empty: worked out from your APRS position); **Message** is a line shown next
  to your call sign (name, place, radio). Unticked, nothing about you is sent: the Pi only reads the list. Either way the Pi
  connects only while FreeDV mode is on, and leaves when you change mode.
- **Locks and safety:** the same as voice. The administrator can lock FreeDV on its own (mode **FreeDV** on the
  administration page). A program that sets the radio's mode, another mode, or a data audio client ends FreeDV.
- **How it works:** RADE is FreeDV's own C library (rade_c, with Opus's FARGAN vocoder), built on the Pi once by
  `pi/rade/build-rade.sh` (about 330 MB of downloads, 6 minutes on a Pi 5; it needs `cmake libtool autoconf automake g++`),
  through a small wrapper of ours (`pi/rade/ft897_rade.cpp`). Until it is built the RADE choices are greyed out. The older
  modes use Codec 2's library (`libcodec2`, from the `codec2` package, which `install.sh` installs). Both are called by the
  bridge: no other program runs. Tested on FreeDV's own off-air RADE recording (it decodes, call sign included), by
  decoding what the Pi would send, and on generated signals; not yet on the air.

### 5.22 Waterfall ID (text on the waterfall)

Text drawn on other stations' waterfalls, for example your call sign or "CQ" over it, sent after an over. It shows in USB and
LSB voice, FM, FreeDV, SSTV, the CW keyer, PSK/RTTY and fldigi: the modes where the Pi's audio goes to the air. (Not in
AM, the receive-only mode, or while APRS, Winlink or the packet terminal has the radio.)

- **The text:** type up to 3 lines of 12 characters (letters, digits, space and `/ - . ? ! + = : #`); `{CALL}` becomes your
  call sign. A longer line is broken between words. **How it looks on a waterfall** shows it as it will come out, or says
  why it won't send (too long, or a character that can't be drawn).
- **Saved texts:** **Save** keeps the text in the box, on the Pi; choose one from the list to use it again, **Delete** removes
  it. It starts with `{CALL}`, `CQ / {CALL}`, `{CALL} / RADE` and `73 / {CALL}`.
- **Height:** how tall the letters come out. A fast waterfall needs taller letters, a slow one shorter.
- **Level:** like any data mode, keep ALC at or near zero. Many tones at once share the power, so the letters are weaker
  than your voice.
- **In CW, PSK/RTTY and fldigi** it goes out around your signal and only as wide as the text needs: about 550 Hz for a
  4-character call, up to 1200 Hz for 9 characters or more. The panel shows the audio range. Text still waiting to be
  sent goes first.
- **In those modes, check where you are.** The FCC rules keep image emissions out of the CW and data parts of the HF bands,
  and whether text drawn this way is an image is not spelled out. You are the control operator: keep it short, listen
  first, and use it where you are sure it is allowed.
- **In FM** only a waterfall of the receiver's audio shows it, not an SDR's view of the band. Don't send it over a
  repeater.
- **Always identified:** every waterfall ID ends with **DE** and your call sign in CW at 20 WPM, half a second after the
  picture, in the same transmission. **Stop** skips the rest of the picture but never the CW ID. Without a call sign set
  (APRS, Winlink or Packet) it won't send. The picture is a friendly extra; the CW is the identification.
- **How it works:** each column of the letters is a tone between 900 and 2100 Hz and each row a moment in time, so a
  waterfall draws the letters. The bottom row goes first: on a waterfall that scrolls down it ends up lowest, so the text
  reads upright (on the few that scroll up it comes out upside down). In LSB the Pi turns the audio over, as for LSB voice.
  Tested by reading back what went to the radio, tone by tone, and decoding the CW.

### 5.23 VARA modem (HF and FM)

Xara, the VARA-compatible modem, can be started by itself and then used for several things. Pick **HF** or **FM** next to **VARA** under the
radio display and press **▶ Start**. Its settings are on the **📡 VARA page**, Modem tab:

- **Frequency:** its own, for HF and FM each. Left empty, the radio stays where it is.
- **Call sign, transmit level, Listen only.** Listen only is on until you untick it: nothing can be sent then. HF's level and Listen only are the
  same settings as on the APRS page.
- **Bandwidth:** HF is always 500 Hz, the width at which Xara waits for a clear channel before it sends a packet. FM: narrow or wide, the same as everyone else there.

Then, under **Use it for**:

- **APRS:** on and off while the modem keeps running, on the same frequency.
- **Winlink:** stops this modem and starts Winlink with its own on the same band (section 5.14).
- **Monitor:** other stations' VARA HF sessions; it never transmits.
- **Other programs** connect to Xara's KISS port, 8100, on the Pi itself. The list shows who is connected.

**Stop APRS** leaves VARA running if you started VARA itself, or if a program is connected to it. **■ Stop** next to VARA stops everything on it.
After a restart of the bridge VARA stays off until you start it. **Take control** on another computer also stops it.

## 6. Audio settings reference

All audio settings live in the **voice client** on your laptop. They're remembered in `~/.ft897-audio.json` and
changed from the panel's **Audio & filters** tab. Double-click a slider to put it back to its default.

<p align="center"><img src="../screenshots/4-audio-controls.png" alt="Audio and filters tab" width="720"><br><em>The Audio & filters tab: receive on the left, transmit on the right (greyed here: the administrator has locked transmit audio). The Notch 2 sliders show while Notch 2 is ticked.</em></p>

### 6.1 Receive

| Setting | Range | Default | What it does / advice |
|---|---|---|---|
| Volume | −40 to +20 dB | −12 | Headset volume. Also beside the waterfall and on the `+` `-` keys |
| Mute | | off | Receive is also muted automatically while you transmit (loop protection) |
| Noise reduction | 0 (off) to 24 dB | 8 | How much noise is removed. Standard method: 8 has no artefacts, 13 is slightly watery, 20 clearly "tinkles". For weak voices more is not better: try 6–10 |
| Noise method | Standard / Neural (RNNoise) | Standard | **Standard** removes steady hiss. **Neural** is a small network trained on speech, and adds 20 ms of delay. On one 40 m recording it kept the voice about 7 dB louder at the same noise; on a very weak 20 m voice it turned the voice down too. Compare both on the same station. Mac only for now |
| Low cut / High cut | 50–1500 / 600–3400 Hz | 100 / 2800 | The passband. Also on the preset buttons (SSB, SSB mid, SSB narrow, CW 500, CW 250, FM, AM) and the blue lines in the waterfall |
| Shift | −1000 to +1000 Hz | 0 | Moves the whole passband up or down without changing its width, like a radio's IF shift: slide away from a station next to you. The blue lines follow it. Presets, the passband buttons and Reset filter set it back to 0; dragging an edge adds the shift into the cuts |
| Sharp filter edges | on/off | on | Cuts signals just outside the passband hard: about 47 dB down 100 Hz outside the edge and 62 dB at 200 Hz (the gentler filter of earlier versions: 7 and 12 dB). The edge itself is where a signal is 6 dB down. Turn it off only to compare |
| Bass / Treble | ±12 dB | 0 | Tone controls (500 Hz / 1.5 kHz shelves) |
| Levelling | Off / Slow / Fast | Off | AGC. Fast suits nets with mixed signal levels |
| Auto notch | on/off | off | Finds and removes whistles and carriers (−62 dB on a steady tone). Leave it off for CW |
| Notch, Notch at, width | 100–3300 Hz, 20–400 Hz | off, 1000, 100 | Double-click the waterfall to place it |
| Notch 2, Notch 2 at, width | 100–3300 Hz, 20–400 Hz | off, 1500, 100 | A second manual notch: a second double-click places it. With auto notch on you can have up to 6 notches at once (2 manual, 4 automatic) |
| Remove CAT ticks | on/off | on | Repairs the clicks CAT data leaks into the audio; loud speech is left alone |
| Voice squelch | on/off | off | Mutes when no voice is detected |
| FM squelch | 0 (off) to 30 | 0 (presets: 8) | Mutes by the hiss above the voice. 8 is a good start; below 6 it stays open |

**Receive presets:** SSB everyday, SSB noisy band, SSB weak signal / DX, SSB net, AM, CW wide, CW narrow, FM strong
repeater, FM AllStar standard, FM noisy signal, No processing. "Change the preset with the radio's mode" switches
presets automatically. Presets you save yourself are stored in that browser.

**Crowded band tips:** narrow the passband (SSB narrow, 350–2200 Hz) and use **Shift** to move it away from the
neighbour's splatter, keeping Sharp filter edges on. Watch the waterfall: put the loud signal outside a blue line.

**Weak-signal tips:** use a wired headset; use "SSB: weak signal / DX"; keep Noise reduction moderate; replay with
Record; and set the radio's DSP and noise blanker before you leave. A quieter antenna helps more than any processing.

### 6.2 Transmit

| Setting | Range | Default | What it does / advice |
|---|---|---|---|
| Drive (ALC) | −20 to −1 dBFS | −5 | Where your peaks are limited. Set it so the ALC just moves (section 4). The administrator can cap it |
| Mic gain | ±20 dB | 0 | Extra microphone gain before processing |
| Compression | 0 to 14 dB | 8 | Raises quiet syllables. 2–4 for a natural sound, 8 for DX punch |
| Clarity | 0 to 12 dB | 6 | Presence boost around 2 kHz |
| Low cut / High cut | 80–500 / 2000–3200 Hz | 300 / 2800 | FM presets use 300–3000 to keep voice clear of the CTCSS tone |

**Transmit presets:** SSB everyday, SSB DX punch, SSB natural, FM AllStar style, FM louder. The meters **Mic now** and
**Sent** show your levels live.

### 6.3 Keys in the voice client window

`+` `-` volume · `n` noise reduction (off / 8 / 13 / 20) · `]` `[` transmit drive · `r` record.

## 7. Administration page reference

`http://<Pi address>:8080/admin`. Nothing changes until you press **Save** (**Undo** discards your changes).

<p align="center"><img src="../screenshots/6-admin-bands.png" alt="Administration: transmitting and bands" width="600"><br><em>Transmitting, bands and locked ranges (the Modes card, which sits between them, is shown next). In this example, bands the antenna can't handle are locked with a reason, and 14.000–14.025 MHz is locked as Extra-only.</em></p>

<p align="center"><img src="../screenshots/10-admin-modes.png" alt="Administration: modes" width="600"><br><em>Modes. In this example plain LSB/USB are locked because the FT-897 only takes the Digirig's audio in DIG, CW because no key is connected, and RTTY in favour of DIG with a data program.</em></p>

<p align="center"><img src="../screenshots/15-admin-aprs.png" alt="Administration: APRS" width="600"><br><em>APRS digipeater and iGate: fill-in digipeating out of the box; the passcode is kept apart and never shown again.</em></p>

<p align="center"><img src="../screenshots/7-admin-high-swr.png" alt="Administration: high-SWR shutdown" width="600"><br><em>High-SWR shutdown with its default settings.</em></p>

<p align="center"><img src="../screenshots/8-admin-control-and-locks.png" alt="Administration: control and locked settings" width="600"><br><em>Who may use the radio, and settings that only the administrator may change.</em></p>

<p align="center"><img src="../screenshots/9-admin-levels-passwords.png" alt="Administration: sound levels and passwords" width="600"><br><em>The Pi's sound levels (12 and 2 on the author's radio) and the passwords.</em></p>

| Section | Setting | Default | Notes |
|---|---|---|---|
| Transmitting | Allow transmitting | on | Off = receive only, for everyone; a transmission under way stops |
| | Only inside the bands below | on | Untick it if you're licensed outside the amateur bands (MARS, CAP) |
| | Longest transmission | 300 s | 10–600 s. Then the radio is un-keyed |
| Bands | Transmit per band, From/To MHz, reason | US edges | A locked band can still be listened to. Applies to the panel, WSJT-X and all CAT programs. It can't stop the microphone or a key plugged into the radio |
| Modes | Transmit per mode, reason | all allowed | A locked mode can still be listened to: the radio won't transmit in it from the panel, WSJT-X or other CAT programs. Switching into a locked mode while transmitting is refused, and changing to one on the radio itself un-keys it |
| APRS | Digipeater | fill-in | Off; fill-in (repeats WIDE1-1: the polite choice where full digipeaters cover the area); wide area (also WIDEn-N, like a hilltop digipeater: for emergencies or no coverage) |
| | Extra aliases | none | Further names to repeat, e.g. an emergency or county alias agreed with your group |
| | iGate | off | Receive only (radio to the internet) or two-way (internet messages on the air, only to stations heard here recently, at most 6 a minute). Needs internet and the passcode |
| | APRS-IS server / passcode | noam.aprs2.net / none | The passcode is kept in its own file on the Pi (`aprs-secret.json`) and never shown again; tick "remove it" to delete it |
| | Largest offline-map download | 2000 MB | The APRS page's Maps tab refuses anything bigger, and anything that would leave less than 1 GB free |
| | Hide locked bands and modes on the panel | off | Their buttons disappear for everyone. A band locked by high SWR always stays visible |
| Locked ranges | From/To MHz, reason | none | E.g. where your antenna isn't matched, or a local band-plan limit |
| High-SWR shutdown | Shutdown on | on | The meters are read about 5 times a second while transmitting |
| | Use the radio's own high-SWR warning | on | |
| | Also stop at this SWR meter step | 4 (FT-891: 7) | 1–15. A good antenna shows 0 or 1. The author's radio read step 2 at about 1.3:1 |
| | Readings in a row | 3 | 1–20; 3 is about 0.6 s |
| | Who may reset it | anyone who may use the radio | or only the administrator. The band stays locked until reset |
| Who may use the radio | Nobody may tune or transmit without taking control | off | Turn it on together with an operator password |
| | Time to answer a control request | 30 s | 10–300 |
| | If there is no answer | They get control | or They don't |
| | Release control after no contact | 120 s | 30–3600 |
| | Other names this panel may be opened by | none | Only for names with a dot, e.g. a DDNS name. Other websites can't control the radio |
| Locked settings | Transmit audio, Test tone, Repeater list | off | Only the administrator can change the ticked ones |
| | Highest drive for voice | −1 (no limit) | −20 to −1 dBFS |
| Sound levels on the Pi | Receive (Mic capture), Transmit (Speaker) | empty | 0–35 / 0–37. Empty = left alone. See section 4 |
| Passwords | Operator password, administrator password | none | Stored as scrypt hashes. Five wrong tries block that computer for 5 minutes. Forgot the admin password: delete `pi/passwords.json` on the Pi (the locks stay) |

## 8. Command-line options

### 8.1 Bridge (on the Pi): `ft897-netbridge.py`

Add them to `./install.sh`, which writes them into the service. Run `python3 ft897-netbridge.py --help` for the full
list.

| Option | Default | Meaning |
|---|---|---|
| `--radio ft897d\|ft891` | ft897d | Which radio |
| `--serial` | the Digirig's CP2102 | CAT serial device |
| `--baud` | 38400 (FT-891: found by asking) | Must equal the radio's CAT RATE menu |
| `--ptt RTS\|DTR\|CAT` | RTS (FT-891: CAT) | How to key the radio |
| `--ptt-serial` | the CAT device | Separate device for RTS/DTR keying |
| `--model` | usual | Hamlib model, e.g. 1023 = FT-897, 1022 = FT-857 |
| `--card` | first USB sound card | ALSA device |
| `--cat-port` / `--audio-port` / `--web-port` | 4533 / 4534 / 8080 | Network ports (web 0 = off) |
| `--bind` | 0.0.0.0 | Address to listen on |
| `--stall` | 1.5 s | Un-key if the laptop's transmit audio stops this long |
| `--no-audio-check` | off | Allow keying with no laptop audio link (e.g. an external CW keyer program). The panel's own CW keyer doesn't need it. Use with care |
| `--xara` | ~/.local/bin/xara | xara, for Winlink on the Pi |
| `--pat` | pat-winlink or pat | Pat, for Winlink on the Pi |
| `--fldigi` | fldigi | fldigi, for the fldigi mode (run under Xvfb) |
| `--pat-port` | 8092 | Pat's mailbox page while Winlink runs |
| `--dummy` | off | Test mode: no radio, no serial port, no sound card |
| `-v` | | Log PTT, frequency changes and connections |

### 8.2 Laptop client: `client/ft897-audio.py`

| Option | Default | Meaning |
|---|---|---|
| `--server` | from `server.txt`, else asks | The Pi's address |
| `--voice` | off | Use your headset (the system's default devices) instead of BlackHole / VB-CABLE |
| `--open-panel` | off | Open the web panel in the browser |
| `--rx-audio` / `--tx-audio` | BlackHole 2ch / CABLE | Audio devices (part of a name, or `default`); `--list` lists them |
| `--rx-buffer` / `--tx-buffer` | 200/160 ms (voice 400/300) | Raise on poor Wi-Fi; lower for less delay |
| `--rx-gain`, `--nr`, `--voice-peak`, `--mic-gain` | last used | Starting volume, noise reduction, drive, mic gain |
| `--no-processing` | off | Send the microphone as it is |
| `--rec-dir` | `~/FT897 Recordings` | Where recordings go |
| `-v` | | Log buffer under- and overruns |

## 9. Safety: what the software does, and what it can't

**The bridge un-keys the radio itself:**

- when the laptop's transmit audio stops for 1.5 s (network drop, laptop asleep, client closed)
- when the program that keyed it disconnects (WSJT-X crash, network drop), or the panel's PTT heartbeat stops for
  about 1 s
- after the longest-transmission time (300 s by default)
- on high SWR, or when the dial is turned into a locked band or range (within about half a second)
- when the radio stops answering. The bridge checks the radio's own status bytes, which Hamlib can't fake: tuning and
  transmitting are refused until the radio answers again.
- after every un-key, it asks the radio whether it is really back in receive. If not, it un-keys again, locks
  transmitting, and shows the problem in red on the panel. A radio that comes back still transmitting after it
  stopped answering is un-keyed at once.

**Also:** transmit audio reaches the radio only while it is keyed by CAT. Receive audio is muted at the laptop while
transmitting, so it can't loop back. The end of each transmission isn't cut off. Requests from other websites are
refused, raw CAT bytes from programs are refused, and a held PTT doesn't re-key after a safety un-key.

**What it can't do:**

- It can't switch the radio off, and it can't stop the microphone, a key, or another program plugged into the radio
  itself.
- If the radio itself hangs while transmitting, no command reaches it. **Have a remote power cut.**
- The FT-897's meters are coarse (16 steps). The SWR shutdown is a backup, not a substitute for a matched antenna.
- The radio's own repeater shift (ARS) and front-panel changes are not seen by the software.

**Recommended:** a remote-switchable DC supply with the internal batteries removed; the radio's own power set
sensibly; first sessions at low power, watched from the shack; a timeout on the radio where it has one (FT-891 TX
TOT, menu 05-14).

## 10. Troubleshooting

| Symptom | What to check |
|---|---|
| Panel says the radio is not answering | Is the radio on? Is CAT RATE (019) the same as `--baud`? Is the CAT cable seated? `journalctl -u ft897-netbridge -n 50`. If the radio's screen is dark or it is warm and unresponsive, see [Known issues](#12-known-issues-and-limitations) |
| WSJT-X "rig control error" | Same as above. Network Server is `<Pi address>:4533`, not a `.local` name over a VPN |
| No waterfall, or a waterfall but no sound | Is an audio client connected (its window says "connected")? Is your headset the system's sound output? Mac: the client warns if output is left on BlackHole. Check the Pi's Receive level (12) |
| Radio doesn't key | `--ptt RTS` vs `CAT` for your cable; the log shows "radio KEYED". Is transmitting allowed, and the band unlocked (admin)? Did you take control? Is an audio client connected (needed unless `--no-audio-check`)? |
| PTT refused, "out of band" | The transmit frequency (shown under the dial) is outside an unlocked band. Check the repeater shift and offset, or press Simplex |
| Voice heard but nobody hears you | DIG for USB (not plain USB); the panel's LSB is already through the Digirig. The Tone is on and correct for the repeater. Drive isn't too low (watch the ALC and Sent meters) |
| Audio drops out, "network stall", TX underruns | Wi-Fi. Use 5 GHz, keep the laptop near the access point, close Wi-Fi scanners and the Wi-Fi settings pane, and on a Mac try AirDrop off. Put the Pi on Ethernet if you can. Raise `--rx-buffer` |
| Faint crackle in receive | CAT data leaking into the audio. Keep "Remove CAT ticks" on, and leave Live S-meter off when you don't need it |
| Noise reduction sounds watery or "tinkles" | Lower it to 6–8, or compare the Neural method |
| Weak station unreadable | See the weak-signal tips in 6.1 |
| Bluetooth headset silent or robotic | Wait for the 2 s mic warm-up. Both RX and TX must show the same rate (24000 Hz for AirPods). Wired is better |
| "radio in use by …" | Another laptop's audio client is connected. Close it there; an idle one is replaced after 5 s |
| Admin password forgotten | Delete `pi/passwords.json` on the Pi, then open /admin to set a new one |
| Digirig re-plugged and levels far too loud | The bridge restores the admin page's levels automatically; check that they are filled in |
| Bridge won't start | `journalctl -u ft897-netbridge -n 50`. Is the radio's serial port taken by another program? Never open the CAT port with another program while the bridge runs (RTS = PTT) |

**Restarting the bridge** drops audio for a few seconds, signs everyone out and clears Take control. Check that
nothing is transmitting first: `sudo systemctl restart ft897-netbridge`.

## 11. Testing

### 11.1 What has been tested

| Area | Status |
|---|---|
| FT-897D CAT, PTT on RTS, meters, FM repeater shift and tone | On air, one radio |
| Voice on FM (repeaters) and SSB (DIG and LSB voice) | On air; LSB voice confirmed on frequency on several web SDRs |
| WSJT-X over the network | On air (FT8 contacts) |
| Transmit locks (PTT refused on a locked band) | On air with WSJT-X |
| APRS bulletins (sending) | Software tests; not yet on air |
| On Air sign | Software tests (`tests/test_onair.py`); waiting for the first real transmit |
| Tune in voice, scan | On air (a few tests) plus simulation |
| High-SWR shutdown, dial-turn un-key, split lock, DCS | Simulation only |
| FT-891 | Simulation only (a pretend radio built from Yaesu's CAT book) |
| Windows voice, Linux client | Not tested |
| Neural noise reduction | Recordings and one evening on air; Mac only |

### 11.2 Automated tests

On the Pi (or any Linux machine with Hamlib):

```bash
pi/tests/run_all.sh        # bridge in --dummy mode: stuck transmitter, LSB voice, dead radio, repeater state, access (254 checks)
pi/tests/run_ft891.sh      # the whole bridge against a pretend FT-891 (76 checks)
```

Both run in `/tmp` on different ports and never touch a running bridge or the radio.

### 11.3 Testing safely on your own station

1. Start with the bridge in `--dummy` mode (stop the service first) to learn the panel without a radio.
2. Then use the real radio into a **dummy load** at low power, at the radio, with the panel on a laptop beside it.
3. Try each safety: close the browser while keyed, switch off Wi-Fi while keyed, lock a band and key on it. Each
   should un-key within about 1 s.
4. Only then operate remotely, at first with someone near the radio.

### 11.4 Reporting problems

Open an issue on GitHub with: radio model, Hamlib version (`rigctld --version`), what you did, what happened, and the
log (`journalctl -u ft897-netbridge --since "10 min ago" -o cat`). **Remove your IP addresses, callsigns of others, and
passwords before posting.**

## 12. Known issues and limitations

- **One radio lock-up (2026-11-24).** During remote use the FT-897D stopped answering CAT and its audio went silent,
  right after a transmission ended. At the radio, the screen was dark and the radio was very warm. It recovered only
  after the DC and the internal batteries were removed, and has worked normally since. **The cause isn't proven.** The
  leading suspect is CAT polling while transmitting (then about 10 reads a second); RF getting into the radio, a supply
  dip or a firmware fault are also possible. It also can't be ruled out that the radio stayed keyed for part of that
  time. Since then:
  - polling while transmitting is about 5 meter reads a second, and while receiving with audio connected, one
    frequency and mode read every 10 s
  - the bridge checks the radio's own status after every un-key and alarms if it doesn't return to receive
  - a radio that stops answering is detected, and transmitting is refused
  - the remote power cut and battery removal are now recommended above

  If it happens to you, please report it with the log (11.4).
- The FT-897D can't report RIT, repeater shift, offset, tone or DCS, and has no CAT command for AF/RF gain, squelch,
  noise blanker, DSP, AGC, IPO/ATT, memories or menus.
- The FT-897D only takes rear-jack audio in DIG/PKT modes, which is why DIG and LSB voice are used for voice.
- Reading the meters or S-meter leaks faint clicks into the receive audio through the Digirig cable. The client removes
  most of them.
- Levels, squelch thresholds and drive defaults come from one radio; calibrate yours (section 4).
- The band edges, scan segments and band plan are US only.
- Neural noise reduction is Mac only. Windows voice and the FT-891 are untested.
- Only Hamlib 4.5.5 has been tested with a real radio (on Windows 4.7.2, with a pretend radio). Other versions may answer the raw meter reads differently.
- The web panel isn't encrypted. Use it only on your own network or over a VPN.

## 13. Yaesu CAT documentation

Yes, Yaesu publishes the CAT protocol for both radios:

- **FT-897D:** the *CAT System* chapter of the FT-897D Operating Manual (around page 63) documents the 5-byte binary
  commands: four parameter bytes then the command byte, 8 data bits, no parity, 2 stop bits. It covers frequency, mode,
  PTT, split, lock, clarifier, repeater shift and offset, CTCSS/DCS, and the receive/transmit status reads. Some
  commands that Hamlib and this bridge use, such as the meter read (0xBD) and the EEPROM read, are not in the manual;
  they were worked out by the amateur community. This software only ever **reads** the EEPROM, because writing it has
  damaged radios.
- **FT-891:** the *FT-891 CAT Operation Reference Book*, a separate document of ASCII commands ending in `;`
  (e.g. `FA014250000;`). Available from Yaesu and mirrored online.

## 14. Files, updating and removing

| Where | What |
|---|---|
| `pi/` on the Pi | the bridge, panel and admin page, plus your `settings.json` (locks, levels), `passwords.json` (hashes) and `repeaters.json`. These three are never part of git |
| Laptop `~/.ft897-audio.json` | your voice audio settings |
| Laptop `server.txt` (project folder) | the Pi's address |
| Laptop `~/FT897 Recordings` | recordings |
| Browser storage | band memories, your own presets, waterfall settings, skipped scan frequencies |

- **Update:** `git pull` in the project folder on the Pi, run `pi/install.sh` again, and restart the laptop client.
  Your settings, passwords and repeater list are kept.
- **Remove:** `pi/install.sh --remove` on the Pi, then delete the folder.

---

yaesu-netradio is GPL-3.0, by W5PL. It's not affiliated with Yaesu or Digirig. See the README for credits.
