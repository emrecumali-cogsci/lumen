"""Training-free SSVEP decoding with filter-bank CCA (FBCCA), see docs/STIMULUS.md.

Layers, each usable on its own:
- `parse_code`             "ssvep:f=8.0;ph=0.5" -> SsvepCode(freq=8.0, phase_pi=0.5)
- `reference_signals`      sin/cos templates with per-target phase and harmonics
- `filter_bank`, `cca_corr`, `fbcca_scores`   pure scoring functions
- `DecisionRule`           ratio margin + consecutive-winner rule (contract §3)
- `SsvepSession`           stateful glue: samples/timestamps + markers in, decisions out

References: Chen et al. 2014 (sampled sinusoidal stimulation, JFPM),
Chen et al. 2015 (FBCCA: sub-bands [8k-2, 90] Hz, weights k^-1.25 + 0.25).
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Iterable, Mapping

import numpy as np
from scipy import signal

from lumen_bridge.eeg.preprocessing import notch
from lumen_bridge.eeg.ringbuffer import RingBuffer

log = logging.getLogger(__name__)

# Contract defaults (docs/STIMULUS.md §2-3)
RESPONSE_DELAY_S = 0.14
STEP_S = 0.25
MIN_DATA_S = 1.0
MARGIN = 1.35
# "Null" decoy frequencies that no target uses (between the table's frequencies, no harmonic overlap with
# the table's fundamentals). They compete in every evaluation: when the user looks at none of the window's
# targets, a decoy or a non-window code usually wins and nothing is selected. Measured on synthetic data
# (docs/STIMULUS.md §3): false selections when not looking 100 % -> ~5 %, true selections unchanged at
# realistic SNR. Selecting a decoy is impossible (they are never eligible).
NULL_FREQS = (8.25, 9.5, 10.5, 11.5, 12.5, 13.5, 14.5, 15.5)
CONSECUTIVE = 2
DEFAULT_WINDOW_S = 4.0


# --------------------------------------------------------------------------- codes
class CodeError(ValueError):
    """A target `code` that is not a valid SSVEP code."""


@dataclass(frozen=True)
class SsvepCode:
    freq: float      # Hz
    phase_pi: float  # phase in units of pi rad, as in the contract

    @property
    def phase(self) -> float:
        """Phase in radians."""
        return self.phase_pi * math.pi


_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)"


def parse_code(code: str) -> SsvepCode:
    """Parse `"ssvep:f=<Hz>;ph=<pi units>"` (fields in any order, `ph` optional = 0).

    The bare legacy form `"ssvep:12.0"` (PROTOCOL.md example) is accepted as f=12, ph=0.
    Raises CodeError with a human-readable reason otherwise.
    """
    if not isinstance(code, str):
        raise CodeError(f"code must be a string, got {type(code).__name__}")
    text = code.strip()
    prefix, sep, body = text.partition(":")
    if not sep:
        raise CodeError(f"code {code!r} has no '<paradigm>:' prefix (expected 'ssvep:f=..;ph=..')")
    if prefix.strip().lower() != "ssvep":
        raise CodeError(f"code {code!r} is not an SSVEP code (paradigm {prefix.strip()!r})")
    body = body.strip()
    if re.fullmatch(_NUMBER, body):
        fields = {"f": body}
    else:
        fields = {}
        for part in filter(None, (p.strip() for p in body.split(";"))):
            key, eq, value = part.partition("=")
            key = key.strip().lower()
            if not eq or not key:
                raise CodeError(f"code {code!r}: field {part!r} is not 'key=value'")
            if key not in ("f", "ph"):
                raise CodeError(f"code {code!r}: unknown field {key!r} (allowed: f, ph)")
            if key in fields:
                raise CodeError(f"code {code!r}: field {key!r} given twice")
            fields[key] = value.strip()
    if "f" not in fields:
        raise CodeError(f"code {code!r}: missing frequency 'f=<Hz>'")
    values: dict[str, float] = {}
    for key, value in fields.items():
        if not re.fullmatch(_NUMBER, value):
            raise CodeError(f"code {code!r}: {key}={value!r} is not a number")
        values[key] = float(value)
    freq = values["f"]
    if not 0.0 < freq < 100.0:
        raise CodeError(f"code {code!r}: frequency {freq} Hz out of range (0, 100)")
    return SsvepCode(freq=freq, phase_pi=values.get("ph", 0.0))


def parse_targets(targets: Iterable[Mapping[str, Any]]) -> dict[str, SsvepCode]:
    """id -> SsvepCode for every SSVEP target; invalid or non-SSVEP codes are logged and skipped."""
    out: dict[str, SsvepCode] = {}
    for target in targets:
        tid, code = target.get("id"), target.get("code")
        if tid is None:
            continue
        try:
            out[str(tid)] = parse_code(code)  # type: ignore[arg-type]
        except CodeError as exc:
            log.warning("target %s ignored for SSVEP: %s", tid, exc)
    return out


# --------------------------------------------------------------------------- FBCCA
def reference_signals(code: SsvepCode, n_samples: int, srate: float, n_harmonics: int = 5,
                      max_freq: float | None = None, line_freq: float | None = None) -> np.ndarray:
    """(n_samples, 2*H) sin/cos references; t=0 is the first analysed sample.

    Harmonic h uses frequency h*f and phase h*phi (sampled-sinusoid stimulation).
    Harmonics at or above `max_freq` are dropped, and so are harmonics within 1 Hz of
    `line_freq` (e.g. the 5th harmonic of 10 Hz at 50 Hz would otherwise lock onto
    mains noise). The fundamental is always kept.
    """
    t = np.arange(n_samples) / srate
    cols = []
    for h in range(1, n_harmonics + 1):
        if h > 1 and max_freq is not None and h * code.freq >= max_freq:
            break
        if h > 1 and line_freq and abs(h * code.freq - line_freq) < 1.0:
            continue
        arg = 2 * np.pi * h * code.freq * t + h * code.phase
        cols += [np.sin(arg), np.cos(arg)]
    return np.column_stack(cols)


def subband_weights(n_bands: int = 5, a: float = 1.25, b: float = 0.25) -> np.ndarray:
    k = np.arange(1, n_bands + 1, dtype=np.float64)
    return k ** -a + b


@lru_cache(maxsize=32)
def _filter_bank_sos(srate: float, n_bands: int, high: float) -> tuple[np.ndarray, ...]:
    nyq = srate / 2.0
    high = min(high, 0.9 * nyq)
    bank = []
    for k in range(1, n_bands + 1):
        low = 8.0 * k - 2.0
        if low >= high - 2.0:
            raise ValueError(f"sub-band {k} ({low}-{high} Hz) does not fit at {srate} Hz")
        bank.append(signal.butter(4, [low, high], btype="bandpass", fs=srate, output="sos"))
    return tuple(bank)


def filter_bank(x: np.ndarray, srate: float, n_bands: int = 5, high: float = 90.0) -> list[np.ndarray]:
    """Zero-phase band-pass `x` (n, ch) into sub-bands [8k-2, high] Hz, k = 1..n_bands."""
    out = []
    for sos in _filter_bank_sos(float(srate), n_bands, float(high)):
        padlen = max(0, min(3 * (2 * len(sos) + 1), x.shape[0] - 1))
        out.append(signal.sosfiltfilt(sos, x, axis=0, padlen=padlen))
    return out


def cca_corr(x: np.ndarray, y: np.ndarray) -> float:
    """Largest canonical correlation between column spaces of x (n, p) and y (n, q)."""
    x = x - x.mean(axis=0)
    y = y - y.mean(axis=0)
    qx, _ = np.linalg.qr(x)
    qy, _ = np.linalg.qr(y)
    s = np.linalg.svd(qx.T @ qy, compute_uv=False)
    return float(np.clip(s[0], 0.0, 1.0)) if s.size else 0.0


def fbcca_scores(
    epoch: np.ndarray,
    srate: float,
    codes: list[SsvepCode],
    n_bands: int = 5,
    n_harmonics: int = 5,
    weights: np.ndarray | None = None,
    pad: int = 0,
    high: float = 90.0,
    line_freq: float | None = 50.0,
) -> np.ndarray:
    """FBCCA score per code: sum_k w_k * rho_k^2.

    `epoch` is (n, ch) EEG, ideally already notch-filtered. The first `pad` samples are filter run-in only: they are
    filtered with the rest and then discarded before CCA (reduces edge transients).
    """
    epoch = np.asarray(epoch, dtype=np.float64)
    if epoch.ndim != 2 or epoch.shape[0] - pad < 8:
        raise ValueError(f"epoch too short or not 2-D: shape {epoch.shape}, pad {pad}")
    weights = subband_weights(n_bands) if weights is None else np.asarray(weights)
    bands = [b[pad:] for b in filter_bank(epoch, srate, n_bands, high)]
    n = epoch.shape[0] - pad
    max_freq = min(high, 0.9 * srate / 2.0)
    refs = [reference_signals(c, n, srate, n_harmonics, max_freq, line_freq) for c in codes]
    scores = np.zeros(len(codes))
    for i, ref in enumerate(refs):
        rho = np.array([cca_corr(band, ref) for band in bands])
        scores[i] = float(np.sum(weights * rho ** 2))
    return scores


# --------------------------------------------------------------------------- decisions
def margin_confidence(ratio: float, margin: float = MARGIN, saturate: float = 2.0) -> float:
    """Normalised margin in 0..1: 0 at ratio 1, 1 at ratio >= `saturate` (linear between)."""
    if not math.isfinite(ratio):
        return 1.0
    return max(0.0, min(1.0, (ratio - 1.0) / (saturate - 1.0)))


@dataclass
class Evaluation:
    winner: str
    ratio: float
    accepted: bool  # rule fired on this evaluation


@dataclass
class DecisionRule:
    """Contract §3: best/second >= margin AND the same target first `consecutive` times in a row.

    The margin is checked on the deciding evaluation; the streak only requires the
    target to rank first on each of the consecutive evaluations.
    """

    margin: float = MARGIN
    consecutive: int = CONSECUTIVE
    _last: str | None = field(default=None, init=False)
    _streak: int = field(default=0, init=False)

    def reset(self) -> None:
        self._last, self._streak = None, 0

    def update(self, scores: Mapping[str, float], eligible: Iterable[str] | None = None) -> Evaluation:
        """Feed one evaluation's scores (target -> score). `eligible` limits who may win."""
        if len(scores) < 2:
            raise ValueError("need at least two scored targets to compute a margin")
        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        (best, s1), (_, s2) = ranked[0], ranked[1]
        ratio = s1 / s2 if s2 > 0 else math.inf
        if best == self._last:
            self._streak += 1
        else:
            self._last, self._streak = best, 1
        allowed = eligible is None or best in set(eligible)
        accepted = allowed and ratio >= self.margin and self._streak >= self.consecutive
        return Evaluation(winner=best, ratio=ratio, accepted=accepted)


@dataclass
class Decision:
    target: str
    confidence: float
    ratio: float
    t: float                     # evaluation time (EEG/LSL clock)
    data_s: float                # seconds of data used
    scores: dict[str, float]


@dataclass
class _Window:
    t0: float
    targets: list[str]
    competitors: list[str]
    window_s: float
    next_eval: float


class SsvepSession:
    """Online SSVEP selection for one EEG stream.

    Feed EEG with `push(samples, timestamps)` (only the decoding channels, µV, timestamps
    in the same clock as marker times, i.e. pylsl.local_clock()) and game markers with
    `on_marker`. `push` returns the decisions made on the newly covered evaluation times.

    Evaluation schedule is data-driven: an evaluation at t0 + k*step runs once a sample
    with timestamp >= that time has arrived, using data in
    [t0 + display_latency + response_delay, t_eval]. Not thread-safe; callers serialise.
    """

    def __init__(
        self,
        srate: float,
        n_channels: int,
        display_latency_s: float = 0.0,
        response_delay_s: float = RESPONSE_DELAY_S,
        step_s: float = STEP_S,
        min_data_s: float = MIN_DATA_S,
        margin: float = MARGIN,
        consecutive: int = CONSECUTIVE,
        line_freq: float | None = 50.0,
        n_bands: int = 5,
        n_harmonics: int = 5,
        pad_s: float = 0.5,
        buffer_s: float = 10.0,
        confidence_saturation: float = 2.0,
        null_freqs: Iterable[float] = NULL_FREQS,
    ) -> None:
        self.srate = float(srate)
        self.n_channels = n_channels
        self.display_latency_s = display_latency_s
        self.response_delay_s = response_delay_s
        self.step_s = step_s
        self.min_data_s = min_data_s
        self.line_freq = line_freq
        self.n_bands = n_bands
        self.n_harmonics = n_harmonics
        self.pad_s = pad_s
        self.confidence_saturation = confidence_saturation
        self.rule = DecisionRule(margin=margin, consecutive=consecutive)
        self.buffer = RingBuffer.for_duration(n_channels, self.srate, buffer_s)
        self.codes: dict[str, SsvepCode] = {}
        self.window: _Window | None = None
        self.last_scores: dict[str, float] = {}
        self.null_freqs = tuple(float(f) for f in null_freqs)
        self._nulls: dict[str, SsvepCode] = {}

    @property
    def null_codes(self) -> dict[str, SsvepCode]:
        """Decoy codes (ids start with '_null_'), skipping any within 0.2 Hz of a real target frequency."""
        real = [c.freq for c in self.codes.values()]
        return {f"_null_{f:g}": parse_code(f"ssvep:f={f:g};ph=0")
                for f in self.null_freqs if all(abs(f - r) > 0.2 for r in real)}

    # -- inputs --------------------------------------------------------------
    def set_targets(self, targets: Iterable[Mapping[str, Any]]) -> None:
        self.codes = parse_targets(targets)

    def on_marker(self, name: str, extra: Mapping[str, Any] | None, t_local: float) -> None:
        extra = extra or {}
        if name == "stim_start":
            self._open(extra, t_local)
        elif name == "stim_end":
            if self.window is not None:
                log.debug("stim_end (%s): window closed", extra.get("reason"))
            self.window = None

    def _open(self, extra: Mapping[str, Any], t0: float) -> None:
        requested = extra.get("targets")
        if not isinstance(requested, list):
            requested = list(self.codes)
        targets = [str(t) for t in requested if str(t) in self.codes]
        missing = [str(t) for t in requested if str(t) not in self.codes]
        if missing:
            log.warning("stim_start targets without a valid SSVEP code ignored: %s", missing)
        if not targets:
            log.warning("stim_start without decodable targets; no SSVEP window opened")
            self.window = None
            return
        # Every evaluation scores the window's targets against ALL other known codes and the null decoys;
        # only the window's targets are eligible to be selected (see NULL_FREQS).
        self._nulls = self.null_codes
        competitors = list(targets) + [t for t in self.codes if t not in targets] + list(self._nulls)
        try:
            window_s = float(extra.get("window_s", DEFAULT_WINDOW_S))
        except (TypeError, ValueError):
            window_s = DEFAULT_WINDOW_S
        self.rule.reset()
        self.window = _Window(t0=t0, targets=targets, competitors=competitors,
                              window_s=window_s, next_eval=t0 + self.step_s)
        log.debug("SSVEP window open t0=%.3f targets=%s", t0, targets)

    def push(self, samples: np.ndarray, timestamps: np.ndarray) -> list[Decision]:
        self.buffer.push(samples, timestamps)
        return self.poll()

    # -- evaluation ----------------------------------------------------------
    @property
    def data_start(self) -> float | None:
        if self.window is None:
            return None
        return self.window.t0 + self.display_latency_s + self.response_delay_s

    def poll(self) -> list[Decision]:
        """Run every evaluation that the buffered data now covers."""
        decisions: list[Decision] = []
        latest = self.buffer.latest_time
        while self.window is not None and latest is not None and latest >= self.window.next_eval:
            w = self.window
            t_eval = w.next_eval
            if t_eval > w.t0 + w.window_s + 1e-9:
                log.debug("SSVEP window expired without a decision")
                self.window = None
                break
            w.next_eval += self.step_s
            decision = self._evaluate(w, t_eval)
            if decision is not None:
                decisions.append(decision)
                self.window = None  # one selection per window
        return decisions

    def _evaluate(self, w: _Window, t_eval: float) -> Decision | None:
        start = w.t0 + self.display_latency_s + self.response_delay_s
        half = 0.5 / self.srate
        times, data = self.buffer.get(start - self.pad_s - half, t_eval + half)
        n_analysis = int(np.count_nonzero(times >= start - half))
        data_s = n_analysis / self.srate
        if data_s < self.min_data_s - half:
            return None
        pad = data.shape[0] - n_analysis
        x = notch(data, self.srate, self.line_freq)
        codes = [self.codes[t] if t in self.codes else self._nulls[t] for t in w.competitors]
        scores = fbcca_scores(x, self.srate, codes, self.n_bands, self.n_harmonics, pad=pad,
                              line_freq=self.line_freq)
        self.last_scores = dict(zip(w.competitors, (float(s) for s in scores)))
        ev = self.rule.update(self.last_scores, eligible=w.targets)
        log.debug("SSVEP eval t=%.2f data=%.2fs winner=%s ratio=%.3f", t_eval - w.t0, data_s,
                  ev.winner, ev.ratio)
        if not ev.accepted:
            return None
        return Decision(
            target=ev.winner,
            confidence=round(margin_confidence(ev.ratio, self.rule.margin,
                                               self.confidence_saturation), 3),
            ratio=ev.ratio, t=t_eval, data_s=data_s, scores=dict(self.last_scores),
        )
