use xara_phy::call::call_hash;
use xara_phy::hf::ctrl::{Codebook, Fmt, Role, SYMBOL_SAMPLES, synth};
use xara_phy::hf::level::Bandwidth;
use xara_phy::hf::rx::ctrl::{CONNECT_REPLY_MIN_HITS, CtrlEntry};
use xara_phy::hf::rx::receiver::{Event, Receiver};

const REPLY: u32 = 17;
const GO_AHEAD: u32 = 14;

/// What a caller of N1CALL hears: frame `code` with its first `lost` tones faded out, in noise.
fn hear(code: u32, fmt: Fmt, lost: usize) -> Vec<(u32, usize)> {
    let bw = Bandwidth::Hz2300;
    let (caller, answerer) = (call_hash(b"N0CALL"), call_hash(b"N1CALL"));
    let tx = Codebook::new(answerer, [answerer; 5], Role::Answerer, bw);
    let rx = Codebook::new(answerer, [caller; 5], Role::Caller, bw);
    let entry = |code| CtrlEntry { code, fmt, tag: 0, codeword: rx.rx(fmt, code).clone() };
    let mut seed = 0x9E37_79B9_7F4A_7C15u64;
    let mut noise = || {
        seed ^= seed << 13;
        seed ^= seed >> 7;
        seed ^= seed << 17;
        (seed >> 11) as f64 / (1u64 << 53) as f64 - 0.5
    };
    let frame = synth(&[], tx.tx(fmt, code));
    let mut x = vec![0.0; 24_000];
    x.extend(frame.iter().enumerate().map(|(i, v)| if i < lost * SYMBOL_SAMPLES { 0.0 } else { 0.1 * v }));
    x.extend([0.0; 24_000]);
    x.iter_mut().for_each(|v| *v += 0.1 * noise());
    let mut r = Receiver::new(bw, &[], 1, Some(&[entry(REPLY), entry(GO_AHEAD)]));
    let heard = |e| if let Event::Ctrl(c) = e { Some((c.det.code, c.det.hits)) } else { None };
    x.chunks(960).flat_map(|c| r.feed(c)).filter_map(heard).collect()
}

#[test]
fn a_connect_reply_survives_four_faded_tones() {
    assert_eq!(CONNECT_REPLY_MIN_HITS, 11);
    for lost in [0, 2, 4] {
        let got = hear(REPLY, Fmt::F1, lost);
        assert!(matches!(got[..], [(REPLY, hits)] if hits >= 15 - lost), "{lost} lost: {got:?}");
    }
    assert_eq!(hear(REPLY, Fmt::F1, 8), []);
}

#[test]
fn other_frames_still_need_thirteen_tones() {
    assert_eq!(hear(GO_AHEAD, Fmt::F1, 0), [(GO_AHEAD, 15)]);
    assert_eq!(hear(GO_AHEAD, Fmt::F1, 6), []);
}
