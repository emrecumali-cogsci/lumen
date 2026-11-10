"""EEG backends that read an LSL stream (Unicorn, BrainAccess MAXI, replay tool).

A daemon reader thread resolves the stream, pulls chunks into a ring buffer and an
SsvepSession; SSVEP decisions are handed to the asyncio loop with
call_soon_threadsafe. The asyncio side emits `state` (~10 Hz) and `quality` (~1 Hz)
from the ring buffer and forwards `select` decisions.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Any

import numpy as np

from lumen_bridge.backends.base import Backend, Emit
from lumen_bridge.decoding.ssvep import Decision, SsvepSession
from lumen_bridge.eeg.lsl_inlet import LslEegReader, pick_channels, resolve_stream
from lumen_bridge.eeg.preprocessing import band_power, channel_quality
from lumen_bridge.eeg.ringbuffer import RingBuffer
from lumen_bridge.protocol import clamp01, now

log = logging.getLogger(__name__)


class RunningRange:
    """Running min/max normaliser that slowly forgets old extremes."""

    def __init__(self, forget: float = 0.002) -> None:
        self.lo: float | None = None
        self.hi: float | None = None
        self.forget = forget

    def __call__(self, value: float) -> float:
        if self.lo is None or self.hi is None:
            self.lo = self.hi = value
            return 0.5
        self.lo = min(self.lo + self.forget * (value - self.lo), value)
        self.hi = max(self.hi + self.forget * (value - self.hi), value)
        span = self.hi - self.lo
        return 0.5 if span < 1e-9 else clamp01((value - self.lo) / span)


class LslEegBackend(Backend):
    """Base class for LSL EEG devices. Subclasses set name, default labels and picks."""

    name = "lsl_eeg"
    capabilities = ("state", "select")  # "trigger" (blink/jaw) planned
    default_stream_name: str | None = None
    default_labels: list[str] | None = None
    decode_channels: list[str] = []
    occipital_channels: list[str] = []

    def __init__(
        self,
        stream_name: str | None = None,
        stream_type: str | None = None,
        channels: list[str] | None = None,
        display_latency_ms: float = 0.0,
        line_freq: float | None = 50.0,
        resolve_timeout: float = 5.0,
        eeg_scale: float | None = None,
        state_hz: float = 10.0,
        quality_hz: float = 1.0,
        buffer_s: float = 10.0,
        **ssvep_options: Any,
    ) -> None:
        super().__init__()
        # Multiplier to µV. None = auto-detect from the first ~2 s (volt-scaled streams -> ×1e6).
        self.eeg_scale = eeg_scale
        self.stream_name = stream_name or self.default_stream_name
        self.stream_type = stream_type
        self.fallback_labels = list(channels) if channels else (
            list(self.default_labels) if self.default_labels else None)
        self.display_latency_s = float(display_latency_ms) / 1000.0
        self.line_freq = line_freq or None
        self.resolve_timeout = resolve_timeout
        self.state_period = 1.0 / state_hz
        self.quality_period = 1.0 / quality_hz
        self.buffer_s = buffer_s
        self.ssvep_options = ssvep_options

        self.reader: LslEegReader | None = None
        self.buffer: RingBuffer | None = None
        self.session: SsvepSession | None = None
        self.labels: list[str] = []
        self.eeg_idx: list[int] = []
        self.picks: list[int] = []
        self.connected = threading.Event()
        self._lock = threading.Lock()  # guards session (reader thread vs loop thread)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._decisions: asyncio.Queue[Decision] | None = None
        self._calm_range = RunningRange()
        self._focus_range = RunningRange()
        self._calm = 0.5
        self._focus = 0.5

    # -- game inputs (loop thread) -----------------------------------------
    def on_targets(self, targets: list[dict[str, Any]]) -> None:
        super().on_targets(targets)
        with self._lock:
            if self.session is not None:
                self.session.set_targets(self.targets)

    def on_marker(self, name: str, extra: dict[str, Any], t_local: float) -> None:
        with self._lock:
            if self.session is not None:
                self.session.on_marker(name, extra, t_local)
            elif name == "stim_start":
                log.warning("stim_start before the EEG stream is connected; ignored")

    # -- connection (reader thread) ----------------------------------------
    def _connect(self) -> bool:
        what = (f"name '{self.stream_name}'" if self.stream_name else
                f"type '{self.stream_type}'" if self.stream_type else "type EEG/Data")
        info = resolve_stream(self.stream_name, self.stream_type, self.resolve_timeout)
        if info is None:
            log.warning("no LSL EEG stream with %s found yet (start the device's LSL app); "
                        "retrying", what)
            return False
        reader = LslEegReader(info, self.fallback_labels)
        picks = pick_channels(reader.labels, self.decode_channels)
        if not picks:
            reader.close()
            raise RuntimeError(
                f"LSL stream '{reader.name}' has none of the SSVEP channels "
                f"{self.decode_channels} (labels: {reader.labels}); pass --channels")
        missing = [c for c in self.decode_channels
                   if c.lower() not in (lab.lower() for lab in reader.labels)]
        if missing:
            log.info("SSVEP channels not in stream (skipped): %s", missing)
        session = SsvepSession(reader.srate, len(picks), display_latency_s=self.display_latency_s,
                               line_freq=self.line_freq, **self.ssvep_options)
        session.set_targets(self.targets)
        with self._lock:
            self.reader = reader
            self.labels = reader.labels
            self.eeg_idx = [i for i, ok in enumerate(reader.eeg_mask) if ok]
            self.picks = picks
            self.buffer = RingBuffer.for_duration(reader.n_channels, reader.srate, self.buffer_s)
            self.session = session
        log.info("%s: decoding on %s", self.name, [reader.labels[i] for i in picks])
        self.connected.set()
        return True

    def _reader_main(self) -> None:
        try:
            while not self._stop.is_set() and self.reader is None:
                if not self._connect():
                    self._stop.wait(0.5)
            while not self._stop.is_set():
                assert self.reader is not None and self.buffer is not None
                samples, stamps = self.reader.pull(timeout=0.05)
                if stamps.size == 0:
                    continue
                if self.eeg_scale is None:
                    held = self._detect_scale(samples, stamps)
                    if held is None:
                        continue
                    samples, stamps = held
                samples = samples * self.eeg_scale
                self.buffer.push(samples, stamps)
                with self._lock:
                    assert self.session is not None
                    decisions = self.session.push(samples[:, self.picks], stamps)
                for d in decisions:
                    log.info("SSVEP select %s (ratio %.2f, %.2f s data)", d.target, d.ratio,
                             d.data_s)
                    self._hand_over(d)
        except Exception:
            log.exception("%s reader thread failed", self.name)
            self._hand_over(None)
        finally:
            if self.reader is not None:
                self.reader.close()

    def _detect_scale(self, samples: np.ndarray, stamps: np.ndarray
                      ) -> tuple[np.ndarray, np.ndarray] | None:
        """Hold the first ~2 s, then decide the unit scale. Returns the held data once decided."""
        self._held = getattr(self, "_held", [])
        self._held.append((samples, stamps))
        n = sum(len(t) for _, t in self._held)
        assert self.reader is not None
        if n < 2.0 * self.reader.srate:
            return None
        x = np.concatenate([a for a, _ in self._held])
        t = np.concatenate([b for _, b in self._held])
        self._held = []
        eeg = x[:, self.eeg_idx] if self.eeg_idx else x
        std = float(np.median(np.std(eeg - eeg.mean(axis=0), axis=0)))
        # Real scalp EEG has a std of roughly 2-100 µV. A median std below 1e-3 can only be volts.
        self.eeg_scale = 1e6 if 0.0 < std < 1e-3 else 1.0
        log.info("%s: EEG unit scale %s (median channel std %.3g in stream units)%s", self.name,
                 f"{self.eeg_scale:g}", std,
                 " - stream looks volt-scaled, converting to µV" if self.eeg_scale != 1.0 else "")
        return x, t

    def _hand_over(self, decision: Decision | None) -> None:
        loop, queue = self._loop, self._decisions
        if loop is not None and queue is not None and not loop.is_closed():
            loop.call_soon_threadsafe(queue.put_nowait, decision)  # type: ignore[arg-type]

    # -- asyncio side --------------------------------------------------------
    async def run(self, emit: Emit) -> None:
        self._loop = asyncio.get_running_loop()
        self._decisions = asyncio.Queue()
        self._stop.clear()
        self._thread = threading.Thread(target=self._reader_main, name=f"{self.name}-lsl",
                                        daemon=True)
        self._thread.start()
        try:
            await asyncio.gather(self._tick(emit), self._pump(emit))
        finally:
            self._stop.set()
            await asyncio.get_running_loop().run_in_executor(None, self._thread.join, 1.0)
            self._loop = None
            self._decisions = None

    async def _pump(self, emit: Emit) -> None:
        assert self._decisions is not None
        while True:
            decision = await self._decisions.get()
            if decision is None:
                raise RuntimeError(f"{self.name}: EEG reader stopped (see log)")
            await emit("select", target=decision.target, confidence=decision.confidence)

    async def _tick(self, emit: Emit) -> None:
        next_quality = now()
        while True:
            t = now()
            channel_q = self._channel_quality()
            if channel_q is None:
                await emit("state", calm=0.5, focus=0.5, quality=0.0)
            else:
                pick_labels = {self.labels[i] for i in self.picks}
                picked = [q for lab, q in channel_q.items() if lab in pick_labels]
                quality = float(np.mean(picked)) if picked else 0.0
                self._update_calm_focus()
                await emit("state", calm=round(self._calm, 4), focus=round(self._focus, 4),
                           quality=round(clamp01(quality), 4))
                if t >= next_quality:
                    await emit("quality", channels=channel_q)
            if t >= next_quality:
                next_quality = t + self.quality_period
            await asyncio.sleep(self.state_period)

    # -- signal summaries (loop thread) -------------------------------------
    def _recent(self, seconds: float) -> np.ndarray | None:
        reader, buffer = self.reader, self.buffer
        if reader is None or buffer is None:
            return None
        _, data = buffer.last(int(seconds * reader.srate))
        if data.shape[0] < int(0.5 * reader.srate):
            return None
        return data

    def _channel_quality(self) -> dict[str, float] | None:
        """Per-channel contact quality (0..1) over the last 2 s, or None without data."""
        data = self._recent(2.0)
        if data is None or self.reader is None:
            return None
        q = channel_quality(data[:, self.eeg_idx], self.reader.srate, self.line_freq)
        return {self.labels[i]: round(float(v), 3) for i, v in zip(self.eeg_idx, q)}

    def _update_calm_focus(self) -> None:
        # PLACEHOLDER — NOT A VALIDATED MEASURE. calm = occipital alpha relative power,
        # focus = beta / (theta + alpha) "engagement index", each normalised by a running
        # min/max over the session. Replace with a calibrated model before any claims.
        data = self._recent(2.0)
        if data is None or self.reader is None:
            return
        occ = pick_channels(self.labels, self.occipital_channels) or self.picks
        p = band_power(data[:, occ], self.reader.srate,
                       [(2.0, 30.0), (4.0, 8.0), (8.0, 12.0), (13.0, 30.0)]).mean(axis=1)
        total, theta, alpha, beta = (max(float(v), 1e-12) for v in p)
        calm = self._calm_range(alpha / total)
        focus = self._focus_range(beta / (theta + alpha))
        self._calm += 0.2 * (calm - self._calm)    # light smoothing at 10 Hz
        self._focus += 0.2 * (focus - self._focus)


class UnicornBackend(LslEegBackend):
    """g.tec Unicorn Hybrid Black via the Unicorn LSL app (8 EEG ch @ 250 Hz)."""

    name = "unicorn"
    default_labels = ["Fz", "C3", "Cz", "C4", "Pz", "PO7", "Oz", "PO8"]
    decode_channels = ["PO7", "Oz", "PO8", "Pz"]
    occipital_channels = ["PO7", "Oz", "PO8"]


class MaxiBackend(LslEegBackend):
    """BrainAccess MAXI via BrainAccess Board's LSL output (labels taken from the stream)."""

    name = "maxi"
    default_labels = None  # montage is user-configurable: needs stream labels or --channels
    decode_channels = ["O1", "Oz", "O2", "PO3", "POz", "PO4", "PO7", "PO8"]
    occipital_channels = ["O1", "Oz", "O2"]
