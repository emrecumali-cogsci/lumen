"""Publish an EEG LSL stream for testing the EEG backends without hardware.

Synthetic mode (follows the game's LumenMarkers to know when a stimulus is on):

    python -m lumen_bridge.replay --synthetic --look-at crystal_3
    python -m lumen_bridge.replay --synthetic --look-at crystal_3 --stream-name Unicorn \\
        --channels Fz,C3,Cz,C4,Pz,PO7,Oz,PO8 --srate 250
    python -m lumen_bridge.replay --synthetic --code "ssvep:f=11;ph=1.5" --always

CSV mode (first column timestamp in seconds, then one column per channel; an optional
header row gives the channel labels):

    python -m lumen_bridge.replay --csv recording.csv --stream-name Unicorn [--loop]
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np

from lumen_bridge.decoding.ssvep import CodeError, SsvepCode, parse_code
from lumen_bridge.eeg.lsl_inlet import _pylsl
from lumen_bridge.eeg.synthetic import Stimulus, SyntheticEeg
from lumen_bridge.markers import STREAM_NAME as MARKER_STREAM

log = logging.getLogger("lumen_bridge.replay")

UNICORN_LABELS = ["Fz", "C3", "Cz", "C4", "Pz", "PO7", "Oz", "PO8"]

# Copy of the docs/STIMULUS.md table, used ONLY by this test tool to turn
# `--look-at <id>` into a frequency/phase (the game does not tell LSL the codes).
# The bridge itself never uses this table; it reads `code` from the game.
STIMULUS_TABLE = {
    "crystal_0": "ssvep:f=8.0;ph=0.0",
    "crystal_1": "ssvep:f=9.0;ph=0.5",
    "crystal_2": "ssvep:f=10.0;ph=1.0",
    "crystal_3": "ssvep:f=11.0;ph=1.5",
    "crystal_4": "ssvep:f=12.0;ph=0.0",
    "crystal_5": "ssvep:f=13.0;ph=0.5",
    "crystal_6": "ssvep:f=14.0;ph=1.0",
    "crystal_7": "ssvep:f=15.0;ph=1.5",
    "crystal_8": "ssvep:f=8.5;ph=1.0",
}


class StimulusTracker:
    """Turns stim_start/stim_end markers into SSVEP stimulus intervals (thread-safe)."""

    def __init__(self, look_at: str | None, code: SsvepCode, display_latency_s: float = 0.0,
                 always: bool = False) -> None:
        self.look_at = look_at
        self.code = code
        self.display_latency_s = display_latency_s
        self._lock = threading.Lock()
        self._stimuli: list[Stimulus] = []
        if always:
            self._stimuli.append(Stimulus(t_on=0.0, code=code))  # t_off = inf

    def on_marker(self, name: str, extra: dict[str, Any], timestamp: float) -> None:
        t_screen = timestamp + self.display_latency_s
        with self._lock:
            if name == "stim_start":
                targets = extra.get("targets")
                if isinstance(targets, list) and self.look_at is not None \
                        and self.look_at not in [str(t) for t in targets]:
                    log.info("stim_start without %s (%s): no response injected",
                             self.look_at, targets)
                    return
                window_s = float(extra.get("window_s", 4.0) or 4.0)
                self._close(t_screen)
                self._stimuli.append(Stimulus(t_on=t_screen, code=self.code,
                                              t_off=t_screen + window_s))
                log.info("stim_start: injecting %.2f Hz SSVEP (window %.1f s)",
                         self.code.freq, window_s)
            elif name == "stim_end":
                self._close(t_screen)
                log.info("stim_end (%s)", extra.get("reason"))

    def _close(self, t: float) -> None:
        for stim in self._stimuli:
            if math.isfinite(stim.t_off) and stim.t_off > t:
                stim.t_off = t

    def snapshot(self, since: float) -> list[Stimulus]:
        with self._lock:
            # Forget stimuli whose response ended long ago.
            self._stimuli = [s for s in self._stimuli if s.t_off > since - 5.0]
            return [Stimulus(s.t_on, s.code, s.t_off) for s in self._stimuli]


class MarkerListener(threading.Thread):
    """Follows the LumenMarkers LSL stream (re-resolving if it disappears)."""

    def __init__(self, tracker: StimulusTracker, stream_name: str = MARKER_STREAM,
                 stop: threading.Event | None = None) -> None:
        super().__init__(name="replay-markers", daemon=True)
        self.tracker = tracker
        self.stream_name = stream_name
        self.stop_event = stop or threading.Event()
        self.connected = threading.Event()

    def run(self) -> None:
        pylsl = _pylsl()
        while not self.stop_event.is_set():
            found = pylsl.resolve_byprop("name", self.stream_name, 1, 1.0)
            if not found:
                continue
            inlet = pylsl.StreamInlet(found[0], processing_flags=pylsl.proc_clocksync)
            inlet.open_stream(timeout=5.0)
            log.info("following marker stream '%s'", self.stream_name)
            self.connected.set()
            try:
                while not self.stop_event.is_set():
                    sample, ts = inlet.pull_sample(timeout=0.2)
                    if sample is None:
                        continue
                    try:
                        marker = json.loads(sample[0])
                    except (ValueError, TypeError):
                        continue
                    extra = marker.get("extra") or {}
                    self.tracker.on_marker(str(marker.get("name", "")),
                                           extra if isinstance(extra, dict) else {}, ts)
            except Exception as exc:  # lost stream: resolve again
                log.warning("marker stream lost (%s); re-resolving", exc)
            finally:
                self.connected.clear()
                inlet.close_stream()


def make_outlet(name: str, labels: list[str], srate: float, stream_type: str = "EEG",
                source_id: str | None = None) -> Any:
    pylsl = _pylsl()
    info = pylsl.StreamInfo(name, stream_type, len(labels), srate, "float32",
                            source_id or f"lumen-replay-{name}")
    chans = info.desc().append_child("channels")
    for lab in labels:
        ch = chans.append_child("channel")
        ch.append_child_value("label", lab)
        ch.append_child_value("unit", "microvolts")
        ch.append_child_value("type", "EEG")
    info.desc().append_child_value("manufacturer", "lumen_bridge.replay")
    return pylsl.StreamOutlet(info, chunk_size=0, max_buffered=60)


def stream_synthetic(outlet: Any, generator: SyntheticEeg, tracker: StimulusTracker,
                     stop: threading.Event, chunk_s: float = 0.02) -> None:
    """Push generated samples in real time, timestamped on the LSL clock."""
    pylsl = _pylsl()
    srate = generator.srate
    t_start = pylsl.local_clock()
    sent = 0
    while not stop.is_set():
        due = int((pylsl.local_clock() - t_start) * srate) - sent
        if due > 0:
            times = t_start + (sent + np.arange(due)) / srate
            data = generator.generate(times, tracker.snapshot(times[0]))
            outlet.push_chunk(data.astype(np.float32), float(times[-1]))
            sent += due
        stop.wait(chunk_s)


def load_csv(path: Path) -> tuple[np.ndarray, np.ndarray, list[str] | None]:
    """(timestamps, data, labels or None) from a CSV with a leading timestamp column."""
    with path.open() as fh:
        first = fh.readline()
    labels: list[str] | None = None
    skip = 0
    cells = [c.strip() for c in first.split(",")]
    try:
        [float(c) for c in cells]
    except ValueError:
        labels, skip = cells[1:], 1
    table = np.loadtxt(path, delimiter=",", skiprows=skip, ndmin=2)
    if table.shape[1] < 2:
        raise ValueError(f"{path}: need a timestamp column and at least one channel")
    return table[:, 0], table[:, 1:], labels


def stream_csv(outlet: Any, times: np.ndarray, data: np.ndarray, stop: threading.Event,
               loop: bool = False, chunk_s: float = 0.02) -> None:
    """Replay recorded samples at their original pace, rebased onto the LSL clock."""
    pylsl = _pylsl()
    rel = times - times[0]
    period = float(np.median(np.diff(rel))) if rel.size > 1 else 0.004
    while not stop.is_set():
        t_start = pylsl.local_clock()
        i = 0
        while i < rel.size and not stop.is_set():
            j = int(np.searchsorted(rel, pylsl.local_clock() - t_start, side="right"))
            if j > i:
                outlet.push_chunk(data[i:j].astype(np.float32), float(t_start + rel[j - 1]))
                i = j
            stop.wait(chunk_s)
        if not loop:
            return
        stop.wait(period)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="python -m lumen_bridge.replay",
                                description="Publish a synthetic or recorded EEG LSL stream")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--synthetic", action="store_true", help="generate synthetic EEG + SSVEP")
    src.add_argument("--csv", type=Path, help="replay a CSV (timestamp, channels...)")
    p.add_argument("--look-at", default=None,
                   help="target id the simulated user looks at (table in docs/STIMULUS.md)")
    p.add_argument("--code", default=None, help="explicit SSVEP code, e.g. 'ssvep:f=11;ph=1.5'")
    p.add_argument("--always", action="store_true",
                   help="inject the SSVEP continuously instead of following LumenMarkers")
    p.add_argument("--stream-name", default="LumenReplay", help="LSL stream name to publish")
    p.add_argument("--stream-type", default="EEG")
    p.add_argument("--channels", default=",".join(UNICORN_LABELS),
                   help="comma-separated channel labels (CSV header labels win)")
    p.add_argument("--srate", type=float, default=None,
                   help="sampling rate (synthetic default 250; CSV default: from timestamps)")
    p.add_argument("--marker-stream", default=MARKER_STREAM)
    p.add_argument("--display-latency-ms", type=float, default=0.0,
                   help="simulated screen latency added to marker times")
    p.add_argument("--ssvep-uv", type=float, default=3.0, help="SSVEP fundamental amplitude (µV)")
    p.add_argument("--alpha-uv", type=float, default=3.0, help="alpha amplitude (µV)")
    p.add_argument("--seed", type=int, default=None)
    p.add_argument("--loop", action="store_true", help="CSV: start over at the end")
    p.add_argument("--log-level", default="INFO", choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    return p.parse_args(argv)


def resolve_code(look_at: str | None, code: str | None) -> SsvepCode:
    if code:
        return parse_code(code)
    if look_at is None:
        raise ValueError("--synthetic needs --look-at <id> or --code <ssvep code>")
    if look_at not in STIMULUS_TABLE:
        raise ValueError(f"unknown target {look_at!r}; known: {', '.join(STIMULUS_TABLE)} "
                         "(or pass --code)")
    return parse_code(STIMULUS_TABLE[look_at])


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=args.log_level,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    labels = [c.strip() for c in args.channels.split(",") if c.strip()]
    stop = threading.Event()
    try:
        if args.synthetic:
            try:
                code = resolve_code(args.look_at, args.code)
            except (ValueError, CodeError) as exc:
                raise SystemExit(f"error: {exc}")
            srate = args.srate or 250.0
            tracker = StimulusTracker(args.look_at, code, args.display_latency_ms / 1000.0,
                                      always=args.always)
            if not args.always:
                MarkerListener(tracker, args.marker_stream, stop).start()
            generator = SyntheticEeg(labels, srate, seed=args.seed, ssvep_uv=args.ssvep_uv,
                                     alpha_uv=args.alpha_uv)
            outlet = make_outlet(args.stream_name, labels, srate, args.stream_type)
            log.info("publishing synthetic '%s' (%d ch @ %g Hz), %s %.2f Hz ph=%.2fπ, %s",
                     args.stream_name, len(labels), srate, args.look_at or "code", code.freq,
                     code.phase_pi, "always on" if args.always
                     else f"following '{args.marker_stream}'")
            stream_synthetic(outlet, generator, tracker, stop)
        else:
            times, data, csv_labels = load_csv(args.csv)
            labels = csv_labels or labels
            if len(labels) != data.shape[1]:
                labels = labels[:data.shape[1]] + [f"ch{i + 1}" for i in
                                                   range(len(labels), data.shape[1])]
            srate = args.srate or (1.0 / float(np.median(np.diff(times))))
            outlet = make_outlet(args.stream_name, labels, srate, args.stream_type)
            log.info("replaying %s: %d samples, %d ch @ %.1f Hz as '%s'", args.csv,
                     data.shape[0], data.shape[1], srate, args.stream_name)
            stream_csv(outlet, times, data, stop, loop=args.loop)
    except KeyboardInterrupt:
        log.info("interrupted")
    finally:
        stop.set()
        time.sleep(0.05)


if __name__ == "__main__":
    main()
