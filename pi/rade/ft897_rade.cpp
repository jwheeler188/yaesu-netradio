// ft897_rade.cpp - RADE (FreeDV's Radio Autoencoder, V1 and V2) for the FT-897 bridge, as a small C library for Python.
//
// The bridge hands it the radio's audio at 8 kHz and gets speech back at 16 kHz (receive), and the reverse for transmit.
// Underneath: FreeDV's rade_c library (librade), Opus's LPCNet feature extractor and FARGAN vocoder, and FreeDV's
// rade_text (the call sign sent at the end of each V1 over, LDPC coded, as FreeDV 2.x sends it). The steps follow
// freedv-backend's RADETransmitStep / RADEReceiveStep so the signal is the same as FreeDV's own.
//
// Built by build-rade.sh. GPL-3.0 like the rest of yaesu-netradio; rade_c, Opus and rade_text are BSD licensed.

#include <math.h>
#include <string.h>
#include <stdlib.h>
#include <mutex>

extern "C" {
#include "rade_api.h"
#include "lpcnet.h"
#include "fargan.h"
#include "cpu_support.h"
}
#include "rade_text.h"

#define SCALE 16383.0f                       // freedv-backend's RADE_SCALING_FACTOR (TX), and 32767 on receive
#define TAIL_SILENCE (200 * RADE_MODEM_SAMPLE_RATE / 1000)

struct fr {
    struct rade *r;
    int v2;
    std::mutex lock;
    // receive
    RADE_COMP *rxc; short *rxbuf; int rxn, rxcap;
    float *feat, *eoo; float pend[NB_TOTAL_FEATURES]; int pendi;
    FARGANState fargan;
    rade_text_t text; char heard[16]; int heard_new;
    // transmit
    LPCNetEncState *enc; int arch;
    short pcm[LPCNET_FRAME_SIZE]; int pcmi;
    float *flist; int flisti;
    RADE_COMP *txo, *eooo;
};

static std::once_flag inited;

static void on_text(rade_text_t, const char *txt, int len, void *state) {
    fr *f = (fr *)state;
    int n = len < 15 ? len : 15; int k = 0;
    for (int i = 0; i < n; i++) if (txt[i] > ' ' && txt[i] < 127) f->heard[k++] = txt[i];
    f->heard[k] = 0;
    if (k) f->heard_new = 1;
}

static void fargan_start(fr *f) {
    float zeros[320] = {0}; float in[5 * NB_TOTAL_FEATURES] = {0};
    fargan_init(&f->fargan); fargan_cont(&f->fargan, zeros, in);
}

extern "C" {

int fr_version(void) { return rade_version(); }

fr *fr_open(int v2) {
    std::call_once(inited, [] { rade_initialize(); });
    fr *f = new fr();
    char model[1] = {0};
    f->v2 = v2;
    f->r = rade_open(model, RADE_USE_C_ENCODER | RADE_USE_C_DECODER | RADE_VERBOSE_0 | (v2 ? RADE_MODE_V2 : 0));
    if (!f->r) { delete f; return nullptr; }
    f->rxcap = rade_nin_max(f->r) + 8000;
    f->rxc = new RADE_COMP[rade_nin_max(f->r)]; f->rxbuf = new short[f->rxcap]; f->rxn = 0;
    f->feat = new float[rade_n_features_in_out(f->r)];
    int ne = rade_n_eoo_bits(f->r); f->eoo = new float[ne > 0 ? ne : 1];
    fargan_start(f);
    f->text = rade_text_create(); rade_text_set_rx_callback(f->text, on_text, f);
    f->enc = lpcnet_encoder_create(); f->arch = opus_select_arch();
    f->flist = new float[rade_n_features_in_out(f->r)];
    f->txo = new RADE_COMP[rade_n_tx_out(f->r)]; f->eooo = new RADE_COMP[rade_n_tx_eoo_out(f->r)];
    return f;
}

void fr_close(fr *f) {
    if (!f) return;
    rade_close(f->r); rade_text_destroy(f->text); lpcnet_encoder_destroy(f->enc);
    delete[] f->rxc; delete[] f->rxbuf; delete[] f->feat; delete[] f->eoo; delete[] f->flist; delete[] f->txo; delete[] f->eooo;
    delete f;
}

// ---- receive: n samples at 8 kHz in, speech at 16 kHz out (returns how many; out has room for maxout)
int fr_rx(fr *f, const short *in, int n, short *out, int maxout) {
    std::lock_guard<std::mutex> g(f->lock);
    int got = 0;
    while (n > 0) {
        int k = f->rxcap - f->rxn; if (k > n) k = n;
        memcpy(f->rxbuf + f->rxn, in, k * sizeof(short)); f->rxn += k; in += k; n -= k;
        while (true) {
            int nin = rade_nin(f->r);
            if (f->rxn < nin) break;
            for (int i = 0; i < nin; i++) { f->rxc[i].real = f->rxbuf[i] / 32767.0f; f->rxc[i].imag = 0; }
            memmove(f->rxbuf, f->rxbuf + nin, (f->rxn - nin) * sizeof(short)); f->rxn -= nin;
            int eoo = 0;
            int nout = rade_rx(f->r, f->feat, &eoo, f->v2 ? nullptr : f->eoo, f->rxc);
            if (eoo) {
                if (!f->v2) rade_text_rx(f->text, f->eoo, rade_n_eoo_bits(f->r) / 2);
                continue;
            }
            for (int i = 0; i < nout; i++) {
                f->pend[f->pendi++] = f->feat[i];
                if (f->pendi == NB_TOTAL_FEATURES) {
                    f->pendi = 0;
                    float fpcm[LPCNET_FRAME_SIZE];
                    fargan_synthesize(&f->fargan, fpcm, f->pend);
                    for (int j = 0; j < LPCNET_FRAME_SIZE && got < maxout; j++) {
                        float v = 32768.f * fpcm[j]; v = v > 32767.f ? 32767.f : v < -32767.f ? -32767.f : v;
                        out[got++] = (short)floorf(.5f + v);
                    }
                }
            }
        }
    }
    return got;
}

// sync (0/1), SNR (dB, 3 kHz) and frequency offset (Hz)
void fr_rx_stats(fr *f, int *sync, float *snr, float *foff) {
    std::lock_guard<std::mutex> g(f->lock);
    *sync = rade_sync(f->r) ? 1 : 0;
    *snr = *sync ? rade_snrdB_3k_est(f->r) : 0; *foff = *sync ? rade_freq_offset(f->r) : 0;
}

// a call sign that came in since the last call: copied to out (16 bytes), returns 1
int fr_rx_call(fr *f, char *out) {
    std::lock_guard<std::mutex> g(f->lock);
    if (!f->heard_new) return 0;
    f->heard_new = 0; memcpy(out, f->heard, 16); return 1;
}

void fr_rx_reset(fr *f) {
    std::lock_guard<std::mutex> g(f->lock);
    f->rxn = 0; f->pendi = 0;
}

// ---- transmit
void fr_tx_set_call(fr *f, const char *call) {
    std::lock_guard<std::mutex> g(f->lock);
    int ne = rade_n_eoo_bits(f->r);
    if (f->v2 || ne <= 0) return;
    float *bits = new float[ne];
    rade_text_generate_tx_string(f->text, call, (int)strlen(call), bits, ne);
    rade_tx_set_eoo_bits(f->r, bits);
    delete[] bits;
}

void fr_tx_reset(fr *f) {
    std::lock_guard<std::mutex> g(f->lock);
    f->pcmi = 0; f->flisti = 0;
}

// n speech samples at 16 kHz in, the modem signal at 8 kHz out (returns how many)
int fr_tx(fr *f, const short *in, int n, short *out, int maxout) {
    std::lock_guard<std::mutex> g(f->lock);
    int got = 0, need = rade_n_features_in_out(f->r);
    for (int s = 0; s < n; s++) {
        f->pcm[f->pcmi++] = in[s];
        if (f->pcmi < LPCNET_FRAME_SIZE) continue;
        f->pcmi = 0;
        float features[NB_TOTAL_FEATURES];
        lpcnet_compute_single_frame_features(f->enc, f->pcm, features, f->arch);
        for (int i = 0; i < NB_TOTAL_FEATURES; i++) {
            f->flist[f->flisti++] = features[i];
            if (f->flisti < need) continue;
            f->flisti = 0;
            int m = rade_tx(f->r, f->txo, f->flist);
            for (int j = 0; j < m && got < maxout; j++) out[got++] = (short)(f->txo[j].real * SCALE);
        }
    }
    return got;
}

// the end-of-over frame (V1: carries the call sign) and 200 ms of silence; returns how many samples
int fr_tx_eoo(fr *f, short *out, int maxout) {
    std::lock_guard<std::mutex> g(f->lock);
    int m = rade_tx_eoo(f->r, f->eooo), got = 0;
    for (int j = 0; j < m && got < maxout; j++) out[got++] = (short)(f->eooo[j].real * SCALE);
    for (int j = 0; j < TAIL_SILENCE && got < maxout; j++) out[got++] = 0;
    f->pcmi = 0; f->flisti = 0;
    return got;
}

int fr_n_eoo(fr *f) { return rade_n_tx_eoo_out(f->r) + TAIL_SILENCE; }

}

// ---- the bridge's side: 48 kHz audio, the same amount out as in (so the link keeps its pace)

#include <deque>
#include <vector>

// windowed-sinc low-pass, for an integer rate change by m (cut off at 0.45 of the lower rate)
static std::vector<float> lowpass(int m, int per) {
    int n = m * per + 1; std::vector<float> h(n); double fc = 0.45 / m, s = 0;
    for (int i = 0; i < n; i++) {
        double x = i - (n - 1) / 2.0, w = 0.42 - 0.5 * cos(2 * M_PI * i / (n - 1)) + 0.08 * cos(4 * M_PI * i / (n - 1));
        h[i] = (float)((x == 0 ? 2 * fc : sin(2 * M_PI * fc * x) / (M_PI * x)) * w); s += h[i];
    }
    for (auto &v : h) v = (float)(v / s);
    return h;
}
struct Dec {                                   // 48 kHz -> 48/m kHz
    int m; std::vector<float> h, x; int ph = 0;
    explicit Dec(int m_) : m(m_), h(lowpass(m_, 16)), x(h.size(), 0.f) {}
    void run(const short *in, int n, std::vector<short> &out) {
        for (int i = 0; i < n; i++) {
            memmove(&x[1], &x[0], (x.size() - 1) * sizeof(float)); x[0] = in[i];
            if (++ph < m) continue;
            ph = 0; float acc = 0; for (size_t k = 0; k < h.size(); k++) acc += h[k] * x[k];
            out.push_back((short)(acc > 32767 ? 32767 : acc < -32767 ? -32767 : acc));
        }
    }
};
struct Int {                                   // 48/m kHz -> 48 kHz
    int m; std::vector<float> h, x;
    explicit Int(int m_) : m(m_), h(lowpass(m_, 16)), x((h.size() + m_ - 1) / m_ + 1, 0.f) {}
    void run(const short *in, int n, short *out, float g) {
        for (int i = 0; i < n; i++) {
            memmove(&x[1], &x[0], (x.size() - 1) * sizeof(float)); x[0] = in[i];
            for (int p = 0; p < m; p++) {
                float acc = 0; for (size_t k = 0; k * m + p < h.size(); k++) acc += h[k * m + p] * x[k];
                acc *= m * g; *out++ = (short)(acc > 32767 ? 32767 : acc < -32767 ? -32767 : acc);
            }
        }
    }
};

struct fr48 {
    fr *f; int tx;
    Dec *d; Int *u;
    std::deque<short> q;                       // receive: speech at 16 kHz waiting to play; transmit: the signal at 8 kHz
    bool playing = false, ending = false;
    std::vector<short> tmp; std::vector<short> tmp2;
};

extern "C" {

fr48 *fr48_open(int v2, int tx) {
    fr *f = fr_open(v2); if (!f) return nullptr;
    fr48 *s = new fr48(); s->f = f; s->tx = tx;
    s->d = new Dec(tx ? 3 : 6); s->u = new Int(tx ? 6 : 3);
    return s;
}
void fr48_close(fr48 *s) { if (!s) return; fr_close(s->f); delete s->d; delete s->u; delete s; }
fr *fr48_core(fr48 *s) { return s->f; }

// receive: n samples (a multiple of 6) of the radio at 48 kHz -> n samples of speech at 48 kHz (silence until there is some)
void fr48_rx(fr48 *s, const short *in, int n, short *out) {
    s->tmp.clear(); s->d->run(in, n, s->tmp);
    short sp[16000]; int k = fr_rx(s->f, s->tmp.data(), (int)s->tmp.size(), sp, 16000);
    for (int i = 0; i < k; i++) s->q.push_back(sp[i]);
    int want = n / 3, frame = 120 * 16;        // (speech comes in bursts of one modem frame, 120 ms: keep a frame in hand)
    if (!s->playing && (int)s->q.size() >= frame + want) s->playing = true;
    s->tmp2.assign(want, 0);
    if (s->playing && (int)s->q.size() >= want) { for (int i = 0; i < want; i++) { s->tmp2[i] = s->q.front(); s->q.pop_front(); } }
    else s->playing = false;
    while ((int)s->q.size() > 4 * frame) s->q.pop_front();
    s->u->run(s->tmp2.data(), want, out, 1.0f);
}

// transmit: n samples (a multiple of 6) of speech at 48 kHz -> n samples of the signal at 48 kHz, times g
// (after fr48_end, the speech is ignored and the end-of-over frame goes out instead; fr48_pending says how much is left)
void fr48_tx(fr48 *s, const short *in, int n, short *out, float g) {
    if (!s->ending) {
        s->tmp.clear(); s->d->run(in, n, s->tmp);
        short mo[8000]; int k = fr_tx(s->f, s->tmp.data(), (int)s->tmp.size(), mo, 8000);
        for (int i = 0; i < k; i++) s->q.push_back(mo[i]);
    }
    int want = n / 6; s->tmp2.assign(want, 0);
    // the signal comes in blocks of one modem frame (120 ms): start once a block and this call's share are in hand, so
    // it then runs on without a gap
    if (!s->playing && ((int)s->q.size() >= rade_n_tx_out(s->f->r) + want || s->ending)) s->playing = true;
    if (s->playing) {
        for (int i = 0; i < want && !s->q.empty(); i++) { s->tmp2[i] = s->q.front(); s->q.pop_front(); }
    }
    s->u->run(s->tmp2.data(), want, out, g);
}
void fr48_end(fr48 *s) {
    if (s->ending) return;
    short eo[16000]; int k = fr_tx_eoo(s->f, eo, 16000);
    for (int i = 0; i < k; i++) s->q.push_back(eo[i]);
    s->ending = true;
}
int fr48_pending(fr48 *s) { return (int)s->q.size() * 6; }
void fr48_reset(fr48 *s) {
    s->q.clear(); s->playing = false; s->ending = false;
    if (s->tx) fr_tx_reset(s->f); else fr_rx_reset(s->f);
    delete s->d; delete s->u; s->d = new Dec(s->tx ? 3 : 6); s->u = new Int(s->tx ? 6 : 3);
}

}
