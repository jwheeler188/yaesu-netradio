# Changelog

## Unreleased (yaesu-netradio, W5PL, 2026-12-16)

The version stays 0.1.4a until this is released. The HF changes as a patch: `third_party/xara-0.1.4a-hf-calling.patch`.

- bugfix: the FM busy detector no longer sticks on busy after a long signal. The learned hiss crept towards a long
  signal, so the hiss itself read busy for up to about a minute once the signal ended. The hiss from before the signal
  is now kept, and a channel that sounds like it again is clear. Test: `fm_hiss_after_a_long_signal_is_clear_again`.

- HF callers accept a connect reply with 11 of its 15 tones; 13 were needed (`CONNECT_REPLY_MIN_HITS`). HF fading often
  takes 2-4 tones. In a recording of a real gateway answering seven calls in a row, two replies passed with 13 and six
  do with 11, the first 17 s earlier. A caller looks only for the replies of the station it is calling: one false reply
  in four hours of simulated noise, none in recorded band noise. Every other frame keeps its limit, and what xara sends
  is unchanged. Tests: `a_connect_reply_survives_four_faded_tones`, `other_frames_still_need_thirteen_tones`.
- bugfix: HF calls leave 0.3 s more for the reply (`CALL_GRACE`). xara listened a fixed 1.27 s after each call, with no
  allowance for the delay between modem and radio (known only once a reply has been heard). Through a network radio a
  real gateway's reply was decoded 0.07 s before the next call was due; a slightly later one would have been covered by
  our own call, every time. In the simulated link a caller now connects on its first call with the path 150 ms late each
  way; before, 50 ms was too much. The calls are 0.3 s further apart; their audio, and the timing once connected
  (measured from the reply), are unchanged. Tests: `a_late_reply_is_heard_between_calls`, `ptt_lead_is_absorbed`,
  `connect_retries_then_gives_up`; the `hf_link.txt` golden transcript changes only in its times.

- HF answerer logs the caller's header flags byte in full, e.g. `header from N0CALL: flags 81 (registered 1,
  compression 0, encryption 0, other bits 00)`. It goes to the trace/log file, not to the host. Its purpose is to
  record what real VARA stations send, including the bits xara doesn't use. Test:
  `answerer_logs_the_callers_raw_header_flags`; the `hf_link.txt` golden transcript gains these lines and is otherwise
  unchanged.
- HF answerer refuses a caller whose header asks for an encrypted link (flag bits 4-5, the field xara's own monitor
  already labels "encryption"; VARA only uses it for non-amateur calls such as SHARES). Before, xara ignored those bits
  and took the link, which it can't decrypt. It now sends REJECT, logs `refusing <call>: it asked for an encrypted
  link (mode n), which xara does not support` and never reports CONNECTED. `Header` gains an `enc` field; xara always
  sends 0. Tests: `answerer_refuses_a_caller_asking_for_encryption`, `header_encryption_bits_round_trip`.

## 0.1.4a (yaesu-netradio, W5PL, 2026-11-30)

0.1.4 with two fixes for FM after a retune. Cargo only takes x.y.z, so `Cargo.toml` still says 0.1.4; `--version`, the
log and the web page say 0.1.4a. Patch for 0.1.4: `third_party/xara-0.1.4a-fm-retune.patch`.

- bugfix: FM busy detection relearns the receiver's hiss after the radio is retuned. 0.1.4 learns the hiss in its first
  second; when Pat tuned the radio to the gateway after xara had started (on another band or frequency), the new hiss
  no longer matched, the channel read busy, and while busy the learned hiss follows only very slowly, so Pat waited for
  a clear channel for a minute or more. With rigctld PTT, xara now reads the frequency about once a second while not
  keyed (`f`), and on FM relearns the hiss when it changes. Other PTT methods and HF are unchanged. Tests:
  `fm_retune_relearns_the_hiss`, `rigctld_frequency_poll_counts_retunes`.
- bugfix: after a retune, the FM busy detector waits about 2 s for the radio to settle before it learns the hiss
  again. A band change (17 m to 2 m) mutes the FT-897D's audio for a moment; learnt as the hiss, that mute made the
  real hiss read as a station, and Pat waited for a clear channel for about a minute. The hiss test reports nothing
  while the radio settles (VARA's own signature is still seen). Test: `fm_retune_waits_for_the_radio_to_settle`.

## 0.1.4 (yaesu-netradio, W5PL, 2026-11-27)

Not from xara's author: x0rro's repository was discontinued and emptied on 2026-11-08. Kept with yaesu-netradio
(github.com/jwheeler188/yaesu-netradio, `third_party/xara`); the same change as a patch for 0.1.3 is
`third_party/xara-0.1.4-fm-busy.patch` there.

- bugfix: FM busy-channel detection no longer takes an open squelch's hiss for a station. The HF single-bin carrier
  test assumed flat noise; a real FM receiver's hiss is tilted 15-20 dB across the passband, so on an FT-897D xara
  held BUSY on 97 % of the time with nobody there and Pat waited for a clear channel for ever. On FM, xara now learns
  the receiver's hiss bin by bin and calls the channel busy when the last 0.34 s differs from it by more than 2 dB
  across the band. Measured on that radio: hiss alone 0 % busy; VARA FM narrow and wide busy within 0.12-0.25 s, even
  15 dB under the hiss. HF is unchanged. Test: `fm_tilted_hiss_is_not_busy_but_vara_fm_in_it_is`.
- registered speeds are on by default: the `registered` feature is in the default features and turns them on at start;
  the new `--unregistered` flag keeps a run to the unregistered speeds. The same idea as github.com/anelson/xara's 2026-11-20 change. Not in the FM busy patch.

## 0.1.3

- macOS / CoreAudio support thanks to NR5P's work in x0rro/xara#19
- FreeBSD support thanks to dcasati's work in x0rro/xara#29
- experimental (tr)uSDX support, thanks to VA3SHC's work in x0rro/xara#12
- revamped TX latency model

## 0.1.2

- `--log` produces timestamped log files
- new audio resampling and buffering path
- bugfix: call signs with SSID are encoded properly

## 0.1.1

recording feature and bugfixes

- `--record` flag captures rx, tx, and PTT in FLAC
- bugfix: long squelch tails no longer trigger false receive
- bugfix: phantom frames no longer send inappropriate compression

## 0.1.0

first release

- modem is fully compatible with VARA HF 4.9.0 and VARA FM 4.4.0
- web UI for configuration and management
- all the usual TCP ports (works with your favorite software)
- pipewire, pulse, and alsa support

