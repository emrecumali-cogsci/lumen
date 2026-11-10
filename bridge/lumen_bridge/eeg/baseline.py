"""Per-person baselines for the calm/focus scales (docs/OYUN_TASARIMI_v1.md, "Uyanış").

During the 60 s awakening the game sends a `baseline_start` marker, the player looks
calmly at the light, and the game closes the window with `baseline_end`. Everything the
backend measures in between is collected here; on `baseline_end` the distribution of
each feature is frozen into a :class:`BaselineScale`.

The scale is deliberately robust and boring: percentiles, not a fitted model. A feature
value is reported relative to *this person's own* resting distribution, so the game sees
a comparable 0..1 range for everyone, instead of the session-wide running min/max that
drifts with whatever happened to be the extreme so far.

This replaces the *normalisation* of the placeholder calm/focus features, not the
features themselves (occipital alpha relative power, beta engagement index). Those are
still uncalibrated heuristics — see the note in backends/lsl_eeg.py.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

import numpy as np

from lumen_bridge.protocol import clamp01

log = logging.getLogger(__name__)

#: Fewest samples a usable baseline needs (~2 s at the 10 Hz state rate).
MIN_SAMPLES = 20

#: Smallest spread we will divide by, so a flat baseline cannot blow the scale up.
MIN_SPREAD = 1e-9

#: Marker names the game uses to open and close the baseline window.
START_MARKER = "baseline_start"
END_MARKER = "baseline_end"


@dataclass(frozen=True)
class BaselineScale:
    """Maps one feature to 0..1 against the distribution measured during the baseline.

    `p10` -> 0.25, `median` -> 0.5, `p90` -> 0.75, linear in between and beyond, so the
    player's resting state sits mid-range with headroom in both directions: 0 and 1 are
    reached two half-spreads below and above the median. Values are clamped to 0..1.
    """

    p10: float
    median: float
    p90: float
    n: int

    @property
    def spread(self) -> float:
        """Half the central 80 % range; never zero."""
        return max((self.p90 - self.p10) / 2.0, MIN_SPREAD)

    def __call__(self, value: float) -> float:
        value = float(value)
        if not np.isfinite(value):
            return 0.5
        z = (value - self.median) / self.spread
        return clamp01(0.5 + 0.25 * z)

    def as_dict(self) -> dict[str, float]:
        return {
            "p10": round(self.p10, 6),
            "median": round(self.median, 6),
            "p90": round(self.p90, 6),
            "n": self.n,
        }

    @classmethod
    def from_samples(cls, samples: Iterable[float]) -> BaselineScale | None:
        """Percentiles of `samples`, or None when there are too few finite values."""
        values = np.asarray([float(v) for v in samples], dtype=np.float64)
        values = values[np.isfinite(values)]
        if values.size < MIN_SAMPLES:
            return None
        p10, median, p90 = (float(v) for v in np.percentile(values, [10.0, 50.0, 90.0]))
        return cls(p10=p10, median=median, p90=p90, n=int(values.size))


class BaselineRecorder:
    """Collects named features between `baseline_start` and `baseline_end`.

    Single-threaded by design: in the LSL backends both the markers and the feature
    updates arrive on the asyncio loop thread.
    """

    def __init__(self, min_samples: int = MIN_SAMPLES) -> None:
        self.min_samples = int(min_samples)
        self._samples: dict[str, list[float]] = {}
        self._scales: dict[str, BaselineScale] = {}
        self._active = False

    # -- state ---------------------------------------------------------------
    @property
    def active(self) -> bool:
        """True while the baseline window is open."""
        return self._active

    @property
    def ready(self) -> bool:
        """True once at least one feature has a frozen scale."""
        return bool(self._scales)

    @property
    def scales(self) -> Mapping[str, BaselineScale]:
        return self._scales

    @property
    def collected(self) -> int:
        """Samples collected for the feature with the fewest, while recording."""
        return min((len(v) for v in self._samples.values()), default=0)

    # -- recording -----------------------------------------------------------
    def start(self) -> None:
        """Open the window, discarding anything collected by a previous attempt.

        A frozen scale from an earlier attempt stays in use until the new window is
        closed successfully, so a restarted baseline never leaves the game worse off.
        """
        self._samples = {}
        self._active = True
        log.info("baseline window opened")

    def add(self, **features: float) -> None:
        """Record one sample per named feature. Ignored unless the window is open."""
        if not self._active:
            return
        for name, value in features.items():
            value = float(value)
            if np.isfinite(value):
                self._samples.setdefault(name, []).append(value)

    def finish(self) -> Mapping[str, BaselineScale]:
        """Close the window and freeze the scales. Returns the scales now in use.

        With too few samples (operator skipped or cut the awakening short) nothing is
        frozen and the caller keeps whatever normalisation it was using.
        """
        if not self._active:
            log.warning("%s without %s; ignored", END_MARKER, START_MARKER)
            return self._scales
        self._active = False
        frozen: dict[str, BaselineScale] = {}
        for name, samples in self._samples.items():
            scale = BaselineScale.from_samples(samples)
            if scale is None:
                log.warning("baseline for '%s' discarded: %d samples (need %d)",
                            name, len(samples), self.min_samples)
                continue
            frozen[name] = scale
        self._samples = {}
        if not frozen:
            log.warning("baseline produced no usable scale; keeping the previous one")
            return self._scales
        self._scales = frozen
        for name, scale in frozen.items():
            log.info("baseline %s: median %.4g, p10 %.4g, p90 %.4g (%d samples)",
                     name, scale.median, scale.p10, scale.p90, scale.n)
        return self._scales

    def abort(self) -> None:
        """Close the window without freezing anything (e.g. the stream dropped)."""
        if self._active:
            log.info("baseline window aborted after %d samples", self.collected)
        self._samples = {}
        self._active = False

    # -- use -----------------------------------------------------------------
    def scale(self, name: str) -> BaselineScale | None:
        return self._scales.get(name)

    def summary(self) -> dict[str, Any]:
        """Human- and log-friendly description of the frozen baseline."""
        return {name: scale.as_dict() for name, scale in self._scales.items()}

    def on_marker(self, name: str, extra: Mapping[str, Any] | None = None) -> bool:
        """Handle a game marker. Returns True when it was a baseline marker."""
        if name == START_MARKER:
            self.start()
            return True
        if name == END_MARKER:
            self.finish()
            return True
        return False
