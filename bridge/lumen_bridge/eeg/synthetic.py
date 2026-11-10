"""Synthetic EEG with SSVEP responses, for the replay tool and for tests.

Model per channel (µV): pink background + white sensor noise + narrow-band alpha
(occipital/parietal emphasis) + 50 Hz line noise + an SSVEP response on occipital
channels while a stimulus is on. The SSVEP follows the contract's sampled-sinusoid
stimulus: harmonic h has frequency h*f and phase h*phi, delayed by `response_delay_s`.
Default amplitudes give roughly the SNR of a good, attentive subject with a
consumer headset (see tests/test_ssvep.py for the resulting FBCCA accuracy).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Sequence

import numpy as np
from scipy import signal

from lumen_bridge.decoding.ssvep import RESPONSE_DELAY_S, SsvepCode

# Relative SSVEP gain per scalp site; unlisted channels get none.
SSVEP_GAIN = {
    "oz": 1.0, "o1": 0.9, "o2": 0.9, "poz": 0.85, "po7": 0.8, "po8": 0.8,
    "po3": 0.8, "po4": 0.8, "pz": 0.5, "p3": 0.35, "p4": 0.35,
}
ALPHA_GAIN = {"oz": 1.0, "o1": 1.0, "o2": 1.0, "poz": 0.9, "po7": 0.9, "po8": 0.9,
              "po3": 0.9, "po4": 0.9, "pz": 0.8, "p3": 0.6, "p4": 0.6}
HARMONIC_GAIN = (1.0, 0.55, 0.3, 0.15, 0.08)

# Pink-noise IIR approximation (J. O. Smith), about -3 dB/octave.
_PINK_B = np.array([0.049922035, -0.095993537, 0.050612699, -0.004408786])
_PINK_A = np.array([1.0, -2.494956002, 2.017265875, -0.522189400])


def _unit_noise_std(filt: Callable[[np.ndarray], np.ndarray], n: int = 4096) -> float:
    """Output std of a linear filter driven by unit white noise (from its impulse response)."""
    impulse = np.zeros(n)
    impulse[0] = 1.0
    return float(np.sqrt(np.sum(filt(impulse) ** 2)))


@dataclass
class Stimulus:
    """A flicker interval [t_on, t_off) in the stream clock (screen-on time)."""

    t_on: float
    code: SsvepCode
    t_off: float = float("inf")


class SyntheticEeg:
    """Stateful generator: call `generate` with consecutive sample times."""

    def __init__(
        self,
        labels: list[str],
        srate: float = 250.0,
        seed: int | None = None,
        ssvep_uv: float = 3.0,
        alpha_uv: float = 3.0,
        pink_uv: float = 10.0,
        white_uv: float = 2.0,
        line_uv: float = 3.0,
        line_freq: float = 50.0,
        response_delay_s: float = RESPONSE_DELAY_S,
    ) -> None:
        self.labels = list(labels)
        self.srate = float(srate)
        self.ssvep_uv = ssvep_uv
        self.alpha_uv = alpha_uv
        self.pink_uv = pink_uv
        self.white_uv = white_uv
        self.line_uv = line_uv
        self.line_freq = line_freq
        self.response_delay_s = response_delay_s
        self.rng = np.random.default_rng(seed)
        n = len(self.labels)
        low = [lab.lower() for lab in self.labels]
        self.ssvep_gain = np.array([SSVEP_GAIN.get(lab, 0.0) for lab in low])
        self.alpha_gain = np.array([ALPHA_GAIN.get(lab, 0.3) for lab in low])
        # Small per-channel latency differences -> per-channel phase offsets.
        self.channel_lag = self.rng.normal(0.0, 0.004, n)
        self._pink_zi = np.zeros((len(_PINK_A) - 1, n))
        self._pink_scale = pink_uv / _unit_noise_std(lambda u: signal.lfilter(_PINK_B, _PINK_A, u))
        self._alpha_sos = signal.butter(2, [8.5, 11.5], btype="bandpass", fs=self.srate,
                                        output="sos")
        self._alpha_zi = np.zeros((self._alpha_sos.shape[0], 2, n))
        self._alpha_scale = alpha_uv / _unit_noise_std(lambda u: signal.sosfilt(self._alpha_sos, u))
        self._alpha_env = 1.0
        self._line_phase = self.rng.uniform(0, 2 * np.pi)

    def generate(self, times: np.ndarray, stimuli: Sequence[Stimulus] = ()) -> np.ndarray:
        times = np.asarray(times, dtype=np.float64)
        n, n_ch = times.shape[0], len(self.labels)
        if n == 0:
            return np.zeros((0, n_ch))
        white = self.rng.standard_normal((n, n_ch))
        pink, self._pink_zi = signal.lfilter(_PINK_B, _PINK_A, white, axis=0, zi=self._pink_zi)
        x = pink * self._pink_scale
        x += self.white_uv * self.rng.standard_normal((n, n_ch))

        alpha, self._alpha_zi = signal.sosfilt(self._alpha_sos, self.rng.standard_normal((n, n_ch)),
                                               axis=0, zi=self._alpha_zi)
        # Slowly drifting alpha envelope (bounded random walk).
        self._alpha_env = float(np.clip(self._alpha_env + self.rng.normal(0, 0.05), 0.4, 1.6))
        x += alpha * self._alpha_scale * self._alpha_env * self.alpha_gain

        x += self.line_uv * np.sin(2 * np.pi * self.line_freq * times + self._line_phase)[:, None]

        for stim in stimuli:
            x += self.ssvep_response(times, stim)
        return x

    def ssvep_response(self, times: np.ndarray, stim: Stimulus) -> np.ndarray:
        """Noise-free SSVEP for one stimulus at `times` (n, ch); zero outside the response."""
        t = times[:, None] - stim.t_on - self.response_delay_s - self.channel_lag[None, :]
        t_end = stim.t_off - stim.t_on
        on = (t >= 0) & (t < t_end)
        out = np.zeros((times.shape[0], len(self.labels)))
        if not on.any():
            return out
        # 0.1 s raised-cosine attack so onsets are not perfectly sharp.
        ramp = np.clip(t / 0.1, 0.0, 1.0)
        ramp = 0.5 - 0.5 * np.cos(np.pi * ramp)
        for h, gain in enumerate(HARMONIC_GAIN, start=1):
            if h * stim.code.freq >= self.srate / 2.0:
                break
            out += gain * np.sin(2 * np.pi * h * stim.code.freq * t + h * stim.code.phase)
        return np.where(on, out * ramp * self.ssvep_uv * self.ssvep_gain[None, :], 0.0)
