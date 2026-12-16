# About this copy of xara

xara is a VARA-compatible HF/FM modem by **x0rro**, released under the MIT licence (see `LICENSE`). Its original
repository, github.com/x0rro/xara, was discontinued and emptied by its author on 2026-11-08. This is a copy
of release **v0.1.3** (commit 09a9201381b00499ada9d9c816bd05bb8f175705) with six changes, the first three released here as
**0.1.4a** (see `CHANGELOG.md`), kept here so yaesu-netradio's Winlink on the Pi
can be built. Thanks to x0rro for writing it.

Differences from that release:
- `vectors/` (test data, 3.9 MB) is left out: only xara's own tests use it, not the build.
- `vendor/` and `.cargo/config.toml` are added: the 13 Rust libraries xara builds with (as `cargo vendor` saves them),
  so it builds with no internet. Each keeps its own licence files; all are MIT, Apache-2.0, zlib or 0BSD.
- **Change 1 to xara's code, by yaesu-netradio (2026-11-27), version 0.1.4: the FM busy-channel detector**
  (`crates/xara-phy/src/busy.rs`, test `fm_tilted_hiss_is_not_busy_but_vara_fm_in_it_is` in
  `crates/xara-phy/tests/busy.rs`). On FM, xara used its HF single-bin "carrier" test. A real FM receiver's hiss with the
  squelch open is tilted by 15-20 dB across the passband, and that test took the tilt for a carrier: on an FT-897D it held
  BUSY on 97 % of the time with nobody there, so Pat waited for a clear channel for ever. On FM it now learns the
  receiver's hiss bin by bin and calls the channel busy when the last 0.34 s differs from it by more than 2 dB across the
  band (a station quietens the hiss and puts its own shape in its place). On a recording of that FT-897D: hiss alone 0 %
  busy; xara's VARA FM, narrow and wide, busy within 0.12-0.25 s, even 15 dB under the hiss. HF is unchanged.

- **Change 2, version 0.1.4: registered speeds on by default.** The `registered` build feature (in x0rro's code, off
  by default) is now among the default features and switches the higher speed levels on at start; the new
  `--unregistered` flag keeps a run to the lower ones. The same idea as github.com/anelson/xara (2026-11-20). See
  `CHANGELOG.md`, `README.md` (registered mode) and the yaesu-netradio manual. Not part of the FM busy patch.

- **Change 3, by yaesu-netradio (2026-11-30), version 0.1.4a: the FM busy detector relearns the hiss after a retune**
  (`crates/xara-phy/src/busy.rs` `relearn` and `SETTLE_BLOCKS`, `crates/xara/src/ptt.rs` frequency read,
  `crates/xara/src/station/fm.rs`; tests `fm_retune_relearns_the_hiss`, `fm_retune_waits_for_the_radio_to_settle` and
  `rigctld_frequency_poll_counts_retunes`). Change 1 learns the hiss in xara's first second; when Pat then tuned the
  radio to the gateway, the new frequency's hiss didn't match and the channel read busy for a minute or more. With
  rigctld PTT, xara now reads the frequency (`f`) about once a second while not keyed and, on a change, waits about 2 s
  for the radio to settle (a band change mutes its audio for a moment) and then relearns the hiss. Cargo only takes
  x.y.z, so `Cargo.toml` says 0.1.4; `--version` says 0.1.4a (`crates/xara/src/lib.rs`). As a patch for 0.1.4:
  `third_party/xara-0.1.4a-fm-retune.patch`.

- **Change 4, by yaesu-netradio (2026-12-08), not released yet: HF header flags logged, encrypted links refused**
  (`crates/xara-phy/src/hf/frame.rs` `Header::enc`, `crates/xara-arq/src/hf/session.rs` `on_header`,
  `crates/xara/src/station/hf.rs`; tests `answerer_logs_the_callers_raw_header_flags`,
  `answerer_refuses_a_caller_asking_for_encryption`, `header_encryption_bits_round_trip`). When xara answers, it logs
  the caller's full header flags byte, and it refuses (REJECT) a caller whose flag bits 4-5 ask for encryption, which
  xara can't do. What xara sends is unchanged.

- **Change 5, by yaesu-netradio (2026-12-16), not released yet: HF calls leave 0.3 s more for the reply**
  (`crates/xara-arq/src/hf/timing.rs` `CALL_GRACE`, `crates/xara-arq/src/hf/session.rs` `on_tx_done`; test
  `a_late_reply_is_heard_between_calls`). The fixed wait after each call had no room for the delay between modem and
  radio, so the next call could cover a late reply. Only the spacing of the calls changes. See `CHANGELOG.md`.

- **Change 6, by yaesu-netradio (2026-12-16), not released yet: an HF connect reply needs 11 of its 15 tones, not 13**
  (`crates/xara-phy/src/hf/rx/ctrl.rs` `CONNECT_REPLY_MIN_HITS`; tests in `crates/xara-phy/tests/faded_reply.rs`).
  Fading took 2-4 tones of most replies of a real gateway, and xara missed them. Only a caller looks for these replies,
  and only for those of the station it is calling. See `CHANGELOG.md`.

`pi/winlink-install.sh` builds it (`cargo build --release --offline -p xara --no-default-features --features alsa`).
Problems with this copy belong to yaesu-netradio, not to xara's author.
