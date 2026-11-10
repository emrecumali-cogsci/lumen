"""Simple windowed preprocessing and signal-quality estimates (pure functions).

All functions take `x` shaped (n_samples, n_channels) in microvolts and filter along
axis 0. Filtering is zero-phase on the given window (`sosfiltfilt`), which is fine
because every consumer works on short windows that are re-extracted each time.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np
from scipy import signal


@lru_cache(maxsize=64)
def _notch_ba(srate: float, freq: float, q: float) -> tuple[np.ndarray, np.ndarray]:
    return signal.iirnotch(freq, q, fs=srate)


@lru_cache(maxsize=128)
def bandpass_sos(srate: float, low: float, high: float, order: int = 4) -> np.ndarray:
    nyq = srate / 2.0
    high = min(high, 0.95 * nyq)
    if not 0 < low < high:
        raise ValueError(f"invalid band {low}-{high} Hz at {srate} Hz")
    return signal.butter(order, [low, high], btype="bandpass", fs=srate, output="sos")


def _padlen(x: np.ndarray, wanted: int) -> int:
    return max(0, min(wanted, x.shape[0] - 1))


def notch(x: np.ndarray, srate: float, freq: float | None = 50.0, q: float = 30.0) -> np.ndarray:
    """Remove line noise at `freq` (and nothing else). `freq` None/0 disables it."""
    if not freq or freq >= srate / 2.0 or x.shape[0] < 16:
        return x
    b, a = _notch_ba(float(srate), float(freq), float(q))
    return signal.filtfilt(b, a, x, axis=0, padlen=_padlen(x, 3 * max(len(a), len(b))))


def bandpass(x: np.ndarray, srate: float, low: float, high: float, order: int = 4) -> np.ndarray:
    sos = bandpass_sos(float(srate), float(low), float(high), order)
    return signal.sosfiltfilt(sos, x, axis=0, padlen=_padlen(x, 3 * (2 * len(sos) + 1)))


def band_power(x: np.ndarray, srate: float, bands: list[tuple[float, float]]) -> np.ndarray:
    """Mean Welch PSD per band and channel: shape (len(bands), n_channels)."""
    x = signal.detrend(x, axis=0)
    nperseg = min(x.shape[0], int(srate))
    freqs, psd = signal.welch(x, fs=srate, nperseg=nperseg, axis=0)
    out = np.zeros((len(bands), x.shape[1]))
    for i, (lo, hi) in enumerate(bands):
        mask = (freqs >= lo) & (freqs <= hi)
        if mask.any():
            out[i] = psd[mask].mean(axis=0)
    return out


def channel_quality(
    x: np.ndarray,
    srate: float,
    line_freq: float | None = 50.0,
    flat_uv: float = 0.5,
    good_uv: float = 50.0,
    bad_uv: float = 250.0,
) -> np.ndarray:
    """Heuristic per-channel contact quality in 0..1 from a few seconds of raw EEG.

    Combines three cues (the worst one wins):
    - flatline: std of the 1-40 Hz signal below `flat_uv` -> 0
    - amplitude: std up to `good_uv` is fine, falling (log-scale) to 0 at `bad_uv`
    - line noise: mean PSD around `line_freq` relative to mean 1-40 Hz PSD; <= 1 -> 1,
      10 -> 0.5, >= 100 -> 0 (mild mains pickup is normal and is notched anyway)
    """
    x = np.asarray(x, dtype=np.float64)
    n_ch = x.shape[1] if x.ndim == 2 else 0
    if x.ndim != 2 or x.shape[0] < max(16, int(0.5 * srate)):
        return np.zeros(n_ch)
    detrended = signal.detrend(x, axis=0)
    eeg = bandpass(detrended, srate, 1.0, 40.0)
    std = eeg.std(axis=0)

    amp = np.clip(1.0 - np.log(np.maximum(std, good_uv) / good_uv) / np.log(bad_uv / good_uv),
                  0.0, 1.0)
    amp[std < flat_uv] = 0.0

    line_score = np.ones(n_ch)
    if line_freq and line_freq + 2 < srate / 2.0:
        powers = band_power(detrended, srate, [(1.0, 40.0), (line_freq - 2, line_freq + 2)])
        ratio = powers[1] / np.maximum(powers[0], 1e-12)
        line_score = np.clip(1.0 - np.log10(np.maximum(ratio, 1e-12)) / 2.0, 0.0, 1.0)
    return np.minimum(amp, line_score)
