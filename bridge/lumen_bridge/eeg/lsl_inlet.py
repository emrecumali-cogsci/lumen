"""LSL EEG inlet: stream resolution, channel labels and chunked reading.

pylsl is imported lazily so the rest of the bridge works without it.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import numpy as np

log = logging.getLogger(__name__)

# Labels that are clearly not EEG (Unicorn/BrainAccess auxiliary channels).
NON_EEG_PREFIXES = ("acc", "gyr", "bat", "cnt", "counter", "valid", "aux", "trig", "marker",
                    "sample", "time")


def _pylsl() -> Any:
    try:
        import pylsl  # type: ignore[import-not-found]
    except Exception as exc:  # ImportError, or RuntimeError when liblsl is missing
        raise RuntimeError(
            "pylsl is required for EEG backends (pip install -e .[lsl])"
        ) from exc
    return pylsl


def local_clock() -> float:
    """LSL clock if pylsl is available, else the monotonic clock (both in seconds)."""
    try:
        return float(_pylsl().local_clock())
    except RuntimeError:
        return time.monotonic()


def resolve_stream(name: str | None = None, stream_type: str | None = None,
                   timeout: float = 5.0) -> Any | None:
    """Find one numeric LSL stream by name, else by type, else any EEG/Data stream.

    Returns a pylsl.StreamInfo or None if nothing was found within `timeout` seconds.
    """
    pylsl = _pylsl()
    if name:
        found = pylsl.resolve_byprop("name", name, 1, timeout)
    elif stream_type:
        found = pylsl.resolve_byprop("type", stream_type, 1, timeout)
    else:
        found = pylsl.resolve_bypred("type='EEG' or type='Data'", 1, timeout)
    found = [s for s in found if s.channel_format() != pylsl.cf_string]
    if not found:
        return None
    if len(found) > 1:
        log.warning("several matching LSL streams, using the first: %s",
                    [s.name() for s in found])
    return found[0]


def stream_channel_labels(info: Any) -> list[str]:
    """Channel labels from `<desc><channels><channel><label>` (empty list if absent)."""
    labels: list[str] = []
    try:
        ch = info.desc().child("channels").child("channel")
        while not ch.empty():
            labels.append(ch.child_value("label").strip())
            ch = ch.next_sibling("channel")
    except Exception:  # malformed description: treat as missing
        return []
    if len(labels) != info.channel_count() or not all(labels):
        return []
    return labels


def assign_labels(n_channels: int, stream_labels: list[str],
                  fallback: list[str] | None) -> tuple[list[str], list[bool]]:
    """Choose channel labels and an EEG mask.

    Stream labels win if present (auxiliary channels are recognised by name).
    Otherwise the `fallback` list names the first channels and the rest become
    `ch<i>` (non-EEG), e.g. the Unicorn LSL stream's accelerometer/battery/counter.
    """
    if stream_labels:
        mask = [not lab.lower().startswith(NON_EEG_PREFIXES) for lab in stream_labels]
        return list(stream_labels), mask
    fallback = list(fallback or [])
    labels = fallback[:n_channels] + [f"ch{i + 1}" for i in range(len(fallback), n_channels)]
    mask = [i < len(fallback) for i in range(n_channels)]
    return labels, mask


class LslEegReader:
    """Opens an inlet on a resolved stream and pulls chunks in the local LSL clock."""

    def __init__(self, info: Any, fallback_labels: list[str] | None = None,
                 max_buflen_s: int = 10) -> None:
        pylsl = _pylsl()
        self.inlet = pylsl.StreamInlet(
            info, max_buflen=max_buflen_s,
            processing_flags=pylsl.proc_clocksync | pylsl.proc_dejitter,
        )
        full = self.inlet.info(timeout=5.0)
        self.name = full.name()
        self.n_channels = full.channel_count()
        self.srate = float(full.nominal_srate())
        if self.srate <= 0:
            raise RuntimeError(f"LSL stream '{self.name}' has an irregular rate; EEG needs a fixed rate")
        stream_labels = stream_channel_labels(full)
        self.labels, self.eeg_mask = assign_labels(self.n_channels, stream_labels, fallback_labels)
        self.labels_from_stream = bool(stream_labels)
        self.inlet.open_stream(timeout=5.0)
        log.info("LSL inlet '%s': %d ch @ %.1f Hz, labels %s (%s)", self.name, self.n_channels,
                 self.srate, self.labels, "stream" if stream_labels else "configured")

    def pull(self, timeout: float = 0.1) -> tuple[np.ndarray, np.ndarray]:
        """One chunk: (samples (n, n_channels) float64, timestamps (n,))."""
        samples, stamps = self.inlet.pull_chunk(timeout=timeout)
        if not stamps:
            return np.zeros((0, self.n_channels)), np.zeros(0)
        return np.asarray(samples, dtype=np.float64), np.asarray(stamps, dtype=np.float64)

    def close(self) -> None:
        try:
            self.inlet.close_stream()
        except Exception:
            pass


def pick_channels(labels: list[str], wanted: list[str]) -> list[int]:
    """Indices of `wanted` labels present in `labels` (case-insensitive, `wanted` order)."""
    lower = [lab.lower() for lab in labels]
    return [lower.index(w.lower()) for w in wanted if w.lower() in lower]
