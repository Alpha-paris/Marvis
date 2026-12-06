"""Studio finish for Marvis's voice: 48 kHz, 24-bit, mono, clean.

Applied to every spoken sentence (needs numpy; used inside the Kokoro voice worker, and for the Mac
voice when numpy is available). Light-handed on purpose: it keeps the speaker's tone and breaths.

  1. remove DC offset and low rumble / breath pops (gentle high-pass at 75 Hz)
  2. resample to 48 kHz (band-limited, no aliasing, no crackle)
  3. gentle EQ: -1.5 dB "boxiness" at 300 Hz, +2.5 dB presence at 3.5 kHz for crisp consonants,
     -2 dB above 9 kHz to soften the metallic edge of synthetic voices — no pitch or speed change
  4. noise gate on the pauses only: hiss and static between words drop by ~20 dB, breaths stay
  5. tiny fades at both ends: no click between sentences
  6. peak normalise to -1 dBFS: loud and clear, never clipped
No reverb, no music, no effects.
"""
from __future__ import annotations

import io
import wave

import numpy as np

TARGET_SR = 48000


def _gain_curve(freqs: np.ndarray, source_sr: int) -> np.ndarray:
    f = np.maximum(freqs, 1.0)
    g_db = np.zeros_like(f)
    oct_ = lambda f0: np.log2(f / f0)            # noqa: E731
    g_db += -1.5 * np.exp(-(oct_(300.0) ** 2) / (2 * 0.6 ** 2))       # less boxy
    g_db += 2.5 * np.exp(-(oct_(3500.0) ** 2) / (2 * 0.7 ** 2))       # presence: consonants
    g_db += -2.0 / (1 + np.exp(-(f - 9000.0) / 900.0))                  # soften metallic air
    gain = 10 ** (g_db / 20)
    gain *= (f / 75.0) ** 2 / np.sqrt(1 + (f / 75.0) ** 4)              # 2nd-order high-pass, 75 Hz
    gain[freqs >= source_sr / 2 * 0.98] = 0.0                           # nothing above the original band
    return gain


def studio(samples: np.ndarray, sr: int) -> tuple[np.ndarray, int]:
    """float samples in [-1, 1] at `sr` -> cleaned float samples at 48 kHz."""
    x = np.asarray(samples, dtype=np.float64).reshape(-1)
    if x.size < 64 or not np.isfinite(x).all():
        return np.nan_to_num(x).astype(np.float32), sr
    x = x - x.mean()
    pad = int(sr * 0.05)                                     # padding: no wrap-around ringing
    x = np.concatenate([np.zeros(pad), x, np.zeros(pad)])
    n = x.size
    m = int(round(n * TARGET_SR / sr))
    spec = np.fft.rfft(x)
    out = np.zeros(m // 2 + 1, dtype=complex)
    k = min(spec.size, out.size)
    out[:k] = spec[:k]
    freqs = np.fft.rfftfreq(m, 1 / TARGET_SR)
    out *= _gain_curve(freqs, sr)
    y = np.fft.irfft(out, m) * (m / n)
    p2 = int(TARGET_SR * 0.05)
    y = y[p2: m - p2] if m > 2 * p2 + 64 else y

    # Gate the pauses (10 ms frames, smooth gain so words are never chopped).
    hop = TARGET_SR // 100
    frames = max(1, y.size // hop)
    rms = np.sqrt(np.mean(y[: frames * hop].reshape(frames, hop) ** 2, axis=1) + 1e-12)
    loud = np.percentile(rms, 95) if frames > 4 else rms.max()
    floor = np.percentile(rms, 10) if frames > 4 else 0.0     # the hiss/static level in the pauses
    # Just above the hiss, never above quiet speech or breaths (which sit 20+ dB under the loud parts).
    threshold = min(loud * 10 ** (-24 / 20), max(floor * 2.0, loud * 10 ** (-50 / 20)))
    g = np.where(rms >= threshold, 1.0, 0.1)
    kernel = np.ones(5) / 5                                   # ~50 ms smoothing
    g = np.convolve(np.concatenate([np.full(2, g[0]), g, np.full(2, g[-1])]), kernel, mode="valid")
    gain = np.repeat(g, hop)
    gain = np.concatenate([gain, np.full(max(0, y.size - gain.size), gain[-1] if gain.size else 1.0)])[: y.size]
    y = y * gain

    # Click-free edges.
    fin, fout = min(y.size // 4, int(TARGET_SR * 0.006)), min(y.size // 4, int(TARGET_SR * 0.015))
    if fin:
        y[:fin] *= np.linspace(0, 1, fin)
    if fout:
        y[-fout:] *= np.linspace(1, 0, fout)

    peak = np.max(np.abs(y)) if y.size else 0.0
    if peak > 1e-6:
        y = y * (10 ** (-1 / 20) / peak)                     # -1 dBFS
    return y.astype(np.float32), TARGET_SR


def wav24(samples: np.ndarray, sr: int) -> bytes:
    """Mono 24-bit PCM WAV."""
    v = np.clip(np.round(np.asarray(samples, dtype=np.float64) * 8388607), -8388608, 8388607).astype("<i4")
    data = v.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(3)
        w.setframerate(sr)
        w.writeframes(data)
    return buf.getvalue()


def read_wav(data: bytes) -> tuple[np.ndarray, int]:
    with wave.open(io.BytesIO(data)) as r:
        sr, ch, width, raw = r.getframerate(), r.getnchannels(), r.getsampwidth(), r.readframes(r.getnframes())
    if width == 2:
        x = np.frombuffer(raw, "<i2").astype(np.float64) / 32768
    elif width == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3)
        v = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16))
        v = np.where(v & 0x800000, v - 0x1000000, v)
        x = v.astype(np.float64) / 8388608
    elif width == 4:
        x = np.frombuffer(raw, "<i4").astype(np.float64) / 2147483648
    else:
        x = (np.frombuffer(raw, np.uint8).astype(np.float64) - 128) / 128
    if ch > 1:
        x = x.reshape(-1, ch).mean(axis=1)
    return x, sr


def process_wav(data: bytes) -> bytes:
    x, sr = read_wav(data)
    y, sr2 = studio(x, sr)
    return wav24(y, sr2)
