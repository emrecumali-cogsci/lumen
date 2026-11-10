"""End-to-end SSVEP selection through real LSL streams (localhost).

replay tool (synthetic EEG outlet, follows the marker stream)
  + BridgeServer with the unicorn backend (EEG inlet) and a marker outlet
  + websockets client acting as the game (targets, stim_start)
  -> select for the looked-at target.

If LSL stream discovery does not work on this machine (multicast blocked), the LSL
test is skipped and `test_inprocess_*` covers the same classes with a fake inlet.
"""

from __future__ import annotations

import asyncio
import threading
import time
import uuid
from typing import Any

import numpy as np
import pytest
import websockets

from lumen_bridge.backends.lsl_eeg import UnicornBackend
from lumen_bridge.decoding.ssvep import parse_code
from lumen_bridge.eeg.synthetic import SyntheticEeg
from lumen_bridge.markers import MarkerOutlet, local_clock
from lumen_bridge.replay import (
    STIMULUS_TABLE,
    UNICORN_LABELS,
    MarkerListener,
    StimulusTracker,
    make_outlet,
    stream_synthetic,
)
from lumen_bridge.server import BridgeServer
from tests.test_bridge import recv_until, send

pylsl = pytest.importorskip("pylsl")

TARGETS = [{"id": tid, "code": code} for tid, code in STIMULUS_TABLE.items()]
SRATE = 250.0


async def _run_game_window(server: BridgeServer, window: list[str]) -> dict[str, Any] | None:
    async with websockets.connect(f"ws://127.0.0.1:{server.port}") as ws:
        await recv_until(ws, "hello")
        await send(ws, "targets", targets=TARGETS)
        await asyncio.sleep(1.0)  # let the inlet fill the filter run-in buffer
        await send(ws, "marker", name="stim_start", frame=0,
                   extra={"targets": window, "refresh_hz": 60, "window_s": 4.0})
        try:
            return await recv_until(ws, "select", timeout=4.5)
        except asyncio.TimeoutError:
            return None
        finally:
            await send(ws, "marker", name="stim_end", frame=240, extra={"reason": "selected"})


@pytest.mark.slow
def test_lsl_end_to_end_select() -> None:
    tag = uuid.uuid4().hex[:8]
    eeg_name, marker_name = f"LumenReplayTest-{tag}", f"LumenMarkersTest-{tag}"
    stop = threading.Event()
    look_at = "crystal_3"

    tracker = StimulusTracker(look_at, parse_code(STIMULUS_TABLE[look_at]))
    listener = MarkerListener(tracker, marker_name, stop)
    outlet = make_outlet(eeg_name, UNICORN_LABELS, SRATE)
    generator = SyntheticEeg(UNICORN_LABELS, SRATE, seed=7)
    streamer = threading.Thread(target=stream_synthetic, args=(outlet, generator, tracker, stop),
                                daemon=True)
    backend = UnicornBackend(stream_name=eeg_name, resolve_timeout=2.0)
    server = BridgeServer(backend, host="127.0.0.1", port=0, markers=MarkerOutlet(marker_name))
    assert server.markers.available
    streamer.start()
    listener.start()

    async def scenario() -> dict[str, Any] | None:
        stop_server = asyncio.Event()
        task = asyncio.create_task(server.serve(stop_server))
        try:
            await asyncio.wait_for(server.ready.wait(), 5)
            loop = asyncio.get_running_loop()
            ok = await loop.run_in_executor(None, backend.connected.wait, 10.0)
            ok = ok and await loop.run_in_executor(None, listener.connected.wait, 10.0)
            if not ok:
                pytest.skip("LSL stream discovery failed on this host (multicast blocked?); "
                            "see test_inprocess_end_to_end_select")
            return await _run_game_window(server, ["crystal_1", look_at, "crystal_5", "crystal_8"])
        finally:
            stop_server.set()
            await asyncio.wait_for(task, 5)

    t_start = time.monotonic()
    try:
        select = asyncio.run(scenario())
    finally:
        stop.set()
        streamer.join(2)
    assert select is not None, "no select within the 4 s window"
    assert select["target"] == look_at
    assert 0.0 <= select["confidence"] <= 1.0
    assert time.monotonic() - t_start < 20


class FakeReader:
    """Stands in for LslEegReader: synthetic samples in real time on the LSL clock."""

    def __init__(self, tracker: StimulusTracker) -> None:
        self.name, self.srate = "fake", SRATE
        self.labels, self.eeg_mask = list(UNICORN_LABELS), [True] * 8
        self.n_channels = 8
        self.tracker = tracker
        self.gen = SyntheticEeg(UNICORN_LABELS, SRATE, seed=11)
        self.t_start = local_clock()
        self.sent = 0

    def pull(self, timeout: float = 0.1) -> tuple[np.ndarray, np.ndarray]:
        time.sleep(0.02)
        due = int((local_clock() - self.t_start) * SRATE) - self.sent
        times = self.t_start + (self.sent + np.arange(max(due, 0))) / SRATE
        self.sent += max(due, 0)
        if times.size == 0:
            return np.zeros((0, 8)), times
        return self.gen.generate(times, self.tracker.snapshot(times[0])), times

    def close(self) -> None:
        pass


def test_inprocess_end_to_end_select(monkeypatch: pytest.MonkeyPatch) -> None:
    """Same pipeline without LSL networking: fake inlet, markers routed in-process."""
    import lumen_bridge.backends.lsl_eeg as lsl_eeg

    look_at = "crystal_6"
    tracker = StimulusTracker(look_at, parse_code(STIMULUS_TABLE[look_at]))
    monkeypatch.setattr(lsl_eeg, "resolve_stream", lambda *a, **k: object())
    monkeypatch.setattr(lsl_eeg, "LslEegReader", lambda info, labels: FakeReader(tracker))

    class Backend(UnicornBackend):
        def on_marker(self, name: str, extra: dict[str, Any], t_local: float) -> None:
            tracker.on_marker(name, extra, t_local)  # what MarkerListener would do via LSL
            super().on_marker(name, extra, t_local)

    backend = Backend()
    server = BridgeServer(backend, host="127.0.0.1", port=0)

    async def scenario() -> dict[str, Any] | None:
        stop = asyncio.Event()
        task = asyncio.create_task(server.serve(stop))
        try:
            await asyncio.wait_for(server.ready.wait(), 5)
            await asyncio.get_running_loop().run_in_executor(None, backend.connected.wait, 5.0)
            return await _run_game_window(server, ["crystal_2", look_at])
        finally:
            stop.set()
            await asyncio.wait_for(task, 5)

    select = asyncio.run(scenario())
    assert select is not None and select["target"] == look_at
