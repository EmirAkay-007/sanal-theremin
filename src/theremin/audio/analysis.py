"""Offline analysis of the DSP core: smoothing response, zipper, spectrogram.

Used by tools/render_offline.py and the tests; never by the audio callback.
"""

from __future__ import annotations

import math

import numpy as np

from theremin.audio.dsp import Renderer
from theremin.mapping import Params


def predicted_ratio(f_hz: float, tau_s: float) -> float:
    """Amplitude kept by a one-pole low-pass at f: 1/sqrt(1 + (f/fc)^2), fc = 1/(2 pi tau)."""
    fc = 1.0 / (2.0 * math.pi * tau_s)
    return 1.0 / math.sqrt(1.0 + (f_hz / fc) ** 2)


def _amplitude_at(x: np.ndarray, f_hz: float, fs: float) -> float:
    """Amplitude of the f_hz component of x (x spans whole periods)."""
    n = np.arange(len(x))
    ph = 2.0 * math.pi * f_hz * n / fs
    return 2.0 * abs(np.mean((x - x.mean()) * np.exp(-1j * ph)))


def measured_ratio(
    f_hz: float, tau_s: float, fs: float = 48000, block_size: int = 16, periods: int = 12
) -> float:
    """Drive the pitch smoother with a sinusoidal log2f target, return out/in amplitude.

    The target changes every block (16 samples = 0.33 ms by default), close
    enough to continuous for 6-30 Hz. The first periods are skipped to let
    the filter settle.
    """
    r = Renderer(block_size=block_size, fs=fs, glide_tau_s=tau_s, initial_log2f=0.0)
    depth = 0.025  # log2 units (30 cent)
    period_blocks = fs / f_hz / block_size
    settle = int(round(4 * period_blocks))
    total = settle + int(round(periods * period_blocks))
    trace_in = np.empty(total * block_size)
    trace_out = np.empty(total * block_size)
    for b in range(total):
        t = b * block_size / fs
        target = depth * math.sin(2.0 * math.pi * f_hz * t)
        r.render(Params(target, 0.0, 0))
        trace_in[b * block_size:(b + 1) * block_size] = target
        trace_out[b * block_size:(b + 1) * block_size] = r.lf
    start = settle * block_size
    n_keep = int(round(periods * fs / f_hz))
    a_in = _amplitude_at(trace_in[start:start + n_keep], f_hz, fs)
    a_out = _amplitude_at(trace_out[start:start + n_keep], f_hz, fs)
    return a_out / a_in


def stepped_vibrato_trajectory(
    tau_s: float,
    seconds: float = 4.0,
    frame_hz: float = 30.0,
    vibrato_hz: float = 6.0,
    vibrato_cents: float = 30.0,
    fs: float = 48000,
    block_size: int = 256,
) -> np.ndarray:
    """Per-sample log2f in cents for a vibrato seen by a frame_hz camera (sample-and-hold).

    tau_s = 0 gives the raw staircase the audio would follow without glide.
    Frames are taken at exact 1/frame_hz intervals, so the steps are the
    only high-frequency content.
    """
    r = Renderer(block_size=block_size, fs=fs, glide_tau_s=tau_s, initial_log2f=0.0)
    n_blocks = int(seconds * fs / block_size)
    out = np.empty(n_blocks * block_size)
    target = 0.0
    next_frame = 0.0
    for b in range(n_blocks):
        t = b * block_size / fs
        while next_frame <= t:
            target = vibrato_cents / 1200.0 * math.sin(2.0 * math.pi * vibrato_hz * next_frame)
            next_frame += 1.0 / frame_hz
        r.render(Params(target, 0.0, 0))
        out[b * block_size:(b + 1) * block_size] = r.lf
    return out * 1200.0


def band_power(x: np.ndarray, fs: float, f_lo: float, f_hi: float | None = None) -> float:
    """Power of x in [f_lo, f_hi) Hz (f_hi None = up to fs/2), Hann-windowed FFT."""
    w = np.hanning(len(x))
    spec = np.abs(np.fft.rfft((x - x.mean()) * w)) ** 2
    freqs = np.fft.rfftfreq(len(x), 1.0 / fs)
    mask = freqs >= f_lo
    if f_hi is not None:
        mask &= freqs < f_hi
    return float(spec[mask].sum())


def zipper_reduction_db(tau_s: float, fs: float = 48000, **kwargs) -> float:
    """How much the glide lowers the >= 20 Hz content of a 30 Hz stepped vibrato, in dB.

    The 6 Hz vibrato itself sits below 20 Hz; everything above comes from the
    frame steps (around 30, 60, ... Hz). Positive = less zipper.
    """
    skip = int(0.5 * fs)  # let the smoother settle
    raw = stepped_vibrato_trajectory(0.0, fs=fs, **kwargs)[skip:]
    smooth = stepped_vibrato_trajectory(tau_s, fs=fs, **kwargs)[skip:]
    return 10.0 * math.log10(band_power(raw, fs, 20.0) / band_power(smooth, fs, 20.0))


def stft_db(x: np.ndarray, fs: float, n_fft: int = 4096, hop: int = 512) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Magnitude spectrogram in dB re full-scale sine. Returns (times, freqs, S[freq, time])."""
    if len(x) < n_fft:
        x = np.pad(x, (0, n_fft - len(x)))
    w = np.hanning(n_fft)
    n_frames = 1 + (len(x) - n_fft) // hop
    idx = np.arange(n_fft)[None, :] + hop * np.arange(n_frames)[:, None]
    spec = np.abs(np.fft.rfft(x[idx] * w, axis=1)) * (2.0 / w.sum())
    s_db = 20.0 * np.log10(np.maximum(spec.T, 1e-12))
    times = (np.arange(n_frames) * hop + n_fft / 2) / fs
    freqs = np.fft.rfftfreq(n_fft, 1.0 / fs)
    return times, freqs, s_db
