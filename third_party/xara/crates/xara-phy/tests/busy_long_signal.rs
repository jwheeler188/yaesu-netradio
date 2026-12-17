#[test]
fn fm_hiss_after_a_long_signal_is_clear_again() {
    use xara_phy::busy::Busy;
    let mut x = 0x9E37_79B9_7F4A_7C15u64;
    let mut u = move || { x ^= x << 13; x ^= x >> 7; x ^= x << 17; (x >> 11) as f64 / (1u64 << 53) as f64 };
    let mut b = Busy::fm();
    let mut n = 0u64;
    let mut run = |b: &mut Busy, secs: f64, signal: bool| {
        for _ in 0..(secs * 100.0) as usize {
            let v: Vec<f64> = (0..480).map(|_| {
                n += 1;
                let g = (-2.0 * u().max(1e-300).ln()).sqrt() * (2.0 * std::f64::consts::PI * u()).cos();
                let s: f64 = (0..20).map(|k| (n as f64 / 48000.0 * (600.0 + 90.0 * k as f64) * 2.0 * std::f64::consts::PI + (k * k) as f64).sin()).sum();
                0.02 * g + if signal { 0.03 * s } else { 0.0 }
            }).collect();
            b.feed(&v, false);
        }
    };
    run(&mut b, 5.0, false);
    assert!(!b.is_on());
    run(&mut b, 40.0, true);
    assert!(b.is_on(), "a long signal stays busy");
    run(&mut b, 4.0, false);
    assert!(!b.is_on(), "the hiss reads busy after a long signal");
    run(&mut b, 1.0, true);
    assert!(b.is_on(), "the next signal is seen");
}
