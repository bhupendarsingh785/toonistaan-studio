"""vfx — awaaz ko robotic se insaan jaisa banane ke tools (numpy/scipy only).

Robotic awaaz ke asli kaaran (naap kar dekhe):
  1. `asetrate` + `atempo` se sur badalne par signal do-baar periodic ho jaata hai
     (buzz/phasiness). Isliye sur badalne ke liye STFT phase vocoder use karte hain.
  2. Piper medium model 2.5-4 kHz par harsh hota hai -> halka cut.
  3. Bilkul sookhi (dry) awaaz dead lagti hai -> chhota room.
  4. Sur ekdum flat rehta hai -> micro-prosody (halka sur ka hilna).
  5. Saans nahi -> line ke beech halki saans.
"""
from __future__ import annotations

import numpy as np
from scipy import signal

SR = 44100


# ------------------------------------------------------------------ filters
def _biquad(kind: str, f0: float, q: float, gain_db: float = 0.0, sr: int = SR):
    """RBJ cookbook biquad -> (b, a)."""
    A = 10 ** (gain_db / 40.0)
    w0 = 2 * np.pi * f0 / sr
    cw, sw = np.cos(w0), np.sin(w0)
    alpha = sw / (2 * q)
    if kind == "peak":
        b = [1 + alpha * A, -2 * cw, 1 - alpha * A]
        a = [1 + alpha / A, -2 * cw, 1 - alpha / A]
    elif kind == "highpass":
        b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]
        a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "lowpass":
        b = [(1 - cw) / 2, 1 - cw, (1 - cw) / 2]
        a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "lowshelf":
        sq = 2 * np.sqrt(A) * alpha
        b = [A * ((A + 1) - (A - 1) * cw + sq),
             2 * A * ((A - 1) - (A + 1) * cw),
             A * ((A + 1) - (A - 1) * cw - sq)]
        a = [(A + 1) + (A - 1) * cw + sq,
             -2 * ((A - 1) + (A + 1) * cw),
             (A + 1) + (A - 1) * cw - sq]
    elif kind == "highshelf":
        sq = 2 * np.sqrt(A) * alpha
        b = [A * ((A + 1) + (A - 1) * cw + sq),
             -2 * A * ((A - 1) + (A + 1) * cw),
             A * ((A + 1) + (A - 1) * cw - sq)]
        a = [(A + 1) - (A - 1) * cw + sq,
             2 * ((A - 1) - (A + 1) * cw),
             (A + 1) - (A - 1) * cw - sq]
    else:
        raise ValueError(kind)
    return np.array(b, float), np.array(a, float)


def _apply(y, b, a):
    return signal.lfilter(b, a, y).astype("float32")


# ------------------------------------------------------- phase vocoder shift
def _stft(y, n=1024, hop=256):
    win = np.hanning(n).astype("float32")
    pad = n
    y = np.pad(y, (pad, pad), mode="reflect")
    frames = 1 + (len(y) - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(frames)[:, None]
    return y[idx] * win, win, pad


def _istft(S, win, hop, length, n):
    frames, nb = S.shape
    out = np.zeros(hop * (frames - 1) + n, dtype="float32")
    wsum = np.zeros_like(out)
    for i in range(frames):
        out[i * hop:i * hop + n] += np.fft.irfft(S[i], n=n).astype("float32") * win
        wsum[i * hop:i * hop + n] += win ** 2
    out /= np.maximum(wsum, 1e-6)
    return out[:length]


def pitch_shift(y: np.ndarray, semitones: float, sr: int = SR) -> np.ndarray:
    """Formant-friendly pitch shift: phase-vocoder time stretch, then resample.

    `asetrate`+`atempo` se yeh isliye behtar hai ki stretch phase-locked hota hai,
    to signal do-baar periodic nahi hota (wahi buzz ki jad thi).
    """
    if abs(semitones) < 0.01:
        return y
    r = 2 ** (semitones / 12.0)
    n, hop = 1024, 256
    S, win, pad = _stft(y, n, hop)
    mag = np.abs(S)
    phase = np.angle(S)
    frames, nb = mag.shape
    omega = 2 * np.pi * hop * np.arange(nb) / n
    out_phase = np.zeros((frames, nb), dtype="float32")
    acc = phase[0].copy()
    out_phase[0] = acc
    for i in range(1, frames):
        d = phase[i] - phase[i - 1] - omega
        d = np.mod(d + np.pi, 2 * np.pi) - np.pi
        acc = acc + omega + d
        out_phase[i] = acc
    # time-stretch by r  (semitones up -> longer intermediate)
    n_out = int(round(frames * r))
    src_idx = np.linspace(0, frames - 1, n_out)
    i0 = np.floor(src_idx).astype(int)
    i1 = np.minimum(i0 + 1, frames - 1)
    frac = (src_idx - i0)[:, None]
    mag_s = mag[i0] * (1 - frac) + mag[i1] * frac
    ph_s = out_phase[i0] * (1 - frac) + out_phase[i1] * frac
    Ss = mag_s * np.exp(1j * ph_s)
    stretched = _istft(Ss, win, hop, int(round(len(y) * r)), n)
    # resample back -> pitch moves by r
    target = len(y)
    xi = np.linspace(0, len(stretched) - 1, target)
    return np.interp(xi, np.arange(len(stretched)), stretched).astype("float32")


# ------------------------------------------------------------- humanising
def _envelope(y, ms=8):
    k = max(1, int(SR * ms / 1000))
    return np.convolve(np.abs(y), np.ones(k) / k, mode="same")


def compress(y, thresh_db=-22.0, ratio=2.6, atk=0.006, rel=0.12):
    env = _envelope(y)
    db = 20 * np.log10(env + 1e-9)
    over = np.maximum(0.0, db - thresh_db)
    gain_db = -over * (1 - 1 / ratio)
    g = 10 ** (gain_db / 20.0)
    # attack/release smoothing
    a = np.exp(-1 / (atk * SR))
    r = np.exp(-1 / (rel * SR))
    sm = np.empty_like(g)
    prev = 1.0
    for i, v in enumerate(g):
        coef = a if v < prev else r
        prev = coef * prev + (1 - coef) * v
        sm[i] = prev
    return (y * sm).astype("float32")


def deess(y, f0=5200, q=1.1, thresh=0.55):
    """Sirf 's/sh' wale tez hisse ko dabao, poore signal ko nahi."""
    b, a = _biquad("highpass", f0, q)
    hi = _apply(y, b, a)
    env = _envelope(hi, 4)
    ref = np.percentile(env, 96) + 1e-9
    duck = np.clip(env / (ref * thresh), 0, 1)
    return (y - hi * duck * 0.55).astype("float32")


def breath(n, level=0.006, seed=0):
    """Line ke shuru me halki saans — insaan wali feeling."""
    rng = np.random.default_rng(seed)
    x = rng.standard_normal(int(n * SR)).astype("float32")
    b, a = _biquad("lowpass", 2200, 0.7)
    x = _apply(x, b, a)
    b2, a2 = _biquad("highpass", 420, 0.7)
    x = _apply(x, b2, a2)
    env = np.linspace(0, 1, len(x)) ** 2 * np.linspace(1, 0, len(x)) ** 0.6
    return x * env * level


def room(y, wet=0.14, ms=320, seed=7):
    """Chhota kamra — sookhi/dead awaaz ko zinda karta hai."""
    rng = np.random.default_rng(seed)
    n = int(ms / 1000 * SR)
    ir = rng.standard_normal(n).astype("float32")
    ir *= np.exp(-np.arange(n) / (n * 0.28))
    b, a = _biquad("lowpass", 5200, 0.8)
    ir = _apply(ir, b, a)
    ir /= np.max(np.abs(ir)) + 1e-9
    w = signal.fftconvolve(y, ir, mode="full")[:len(y)]
    return ((1 - wet) * y + wet * w).astype("float32")


def micro_prosody(y, semitones=0.18, rate=0.55, seed=3):
    """Ekdum flat sur ko halka sa hilao — robot nahi, insaan.

    Block-wise shift karte hain, par 50% overlap + Hann se crossfade — warna
    block ke jod par click aata hai.
    """
    t = np.arange(len(y)) / SR
    rng = np.random.default_rng(seed)
    ph = rng.uniform(0, 2 * np.pi, 3)
    contour = (np.sin(2 * np.pi * rate * t + ph[0]) * 0.55
               + np.sin(2 * np.pi * rate * 0.37 * t + ph[1]) * 0.30
               + np.sin(2 * np.pi * rate * 1.9 * t + ph[2]) * 0.15)
    blk = int(0.22 * SR)
    hop = blk // 2
    win = np.hanning(blk).astype("float32") + 1e-3
    out = np.zeros(len(y) + blk, dtype="float32")
    wsum = np.zeros(len(y) + blk, dtype="float32")
    for i in range(0, max(1, len(y) - hop), hop):
        seg = y[i:i + blk]
        if len(seg) < 512:
            break
        st = semitones * float(contour[min(i, len(contour) - 1)])
        seg = pitch_shift(seg, st)
        if len(seg) < blk:
            seg = np.pad(seg, (0, blk - len(seg)))
        seg = seg[:blk]
        w = win[:len(seg)]
        out[i:i + len(seg)] += seg * w
        wsum[i:i + len(seg)] += w
    out /= np.maximum(wsum, 1e-3)
    return out[:len(y)].astype("float32")



def noise_gate(y, thresh_db=-42.0, ratio=0.55, atk=0.004, rel=0.09):
    """Shabd ke beech ka hiss/noise dabao — 'buzz' ka bada hissa yahi hota hai."""
    env = _envelope(y, 6)
    db = 20 * np.log10(env + 1e-9)
    under = np.clip((thresh_db - db) / 18.0, 0, 1) * (1.0 - ratio)
    g = 1.0 - under
    a = np.exp(-1 / (atk * SR)); r = np.exp(-1 / (rel * SR))
    sm = np.empty_like(g); prev = 1.0
    for i, v in enumerate(g):
        coef = a if v < prev else r
        prev = coef * prev + (1 - coef) * v
        sm[i] = prev
    return (y * sm).astype("float32")


def clarity(y, presence_db=1.6, hiss_db=-2.6):
    """Sunai badhao: 2.8 kHz par halka boost, 8 kHz par hiss cut."""
    b, a = _biquad("peak", 2800, 0.85, presence_db); y = _apply(y, b, a)
    b, a = _biquad("highshelf", 8000, 0.7, hiss_db);   y = _apply(y, b, a)
    return y


def smooth_chain(y, *, warm=1.6, harsh=-2.6, presence=1.0, wet=0.14, add_breath=True,
                 prosody=0.0, seed=0):
    """Poora chain — isi se robotic awaaz sudharti hai."""
    y = y.astype("float32")
    y = y / (np.max(np.abs(y)) + 1e-9) * 0.9
    if prosody > 0:
        y = micro_prosody(y, semitones=prosody, seed=seed)
    # 1. rumble hatao
    b, a = _biquad("highpass", 68, 0.75)
    y = _apply(y, b, a)
    # 2. harsh high-mid dabao (robot buzz ki jad)
    b, a = _biquad("peak", 3100, 1.15, harsh)
    y = _apply(y, b, a)
    b, a = _biquad("peak", 5400, 1.4, harsh * 0.45)
    y = _apply(y, b, a)
    # 3. garam karo
    b, a = _biquad("lowshelf", 190, 0.7, warm)
    y = _apply(y, b, a)
    b, a = _biquad("highshelf", 7200, 0.7, -1.4)
    y = _apply(y, b, a)
    # 4. saaf sunai ke liye halka presence
    if presence:
        b, a = _biquad("peak", 2600, 0.9, presence)
        y = _apply(y, b, a)
    # 5. gate -> de-ess -> compress -> clarity
    y = noise_gate(y)
    y = deess(y)
    y = compress(y, ratio=2.2)
    y = clarity(y)
    # 6. saans
    if add_breath:
        y = np.concatenate([breath(0.16, seed=seed), y])
    # 7. kamra
    y = room(y, wet=min(wet, 0.05), seed=seed)
    # 8. normalize
    y = y / (np.max(np.abs(y)) + 1e-9) * 0.92
    return np.clip(y, -0.98, 0.98).astype("float32")


# ------------------------------------------------------------------ metrics
def hnr_db(y):
    """Harmonic-to-noise ratio — zyada = saaf/smooth, kam = buzzy/robotic."""
    n, hop = 1024, 512
    S, _, _ = _stft(y, n, hop)
    mag = np.abs(S)
    if mag.size == 0:
        return 0.0
    ac = np.abs(np.fft.irfft(mag, n=n))
    ac = ac / (ac[:, :1] + 1e-9)
    peak = ac[:, 1:].max(axis=1)
    return float(np.median(20 * np.log10(np.clip(peak, 1e-6, 1))))


def harshness(y):
    """2.5-5 kHz ka hissa 0.3-2.5 kHz ke muqable — zyada = tez/chubhne wali awaaz."""
    X = np.abs(np.fft.rfft(y * np.hanning(len(y))))
    f = np.fft.rfftfreq(len(y), 1 / SR)
    hi = X[(f > 2500) & (f < 5000)].mean()
    mid = X[(f > 300) & (f < 2500)].mean() + 1e-9
    return float(hi / mid)
