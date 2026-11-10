"""End-to-end tests: auto simulator + bridge server + websockets client."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import pytest
import websockets

from lumen_bridge.backends import create_backend
from lumen_bridge.backends.simulator import SimulatorBackend
from lumen_bridge.server import BridgeServer


@asynccontextmanager
async def running_bridge(**sim_options: Any) -> AsyncIterator[BridgeServer]:
    sim = SimulatorBackend(auto=True, seed=1, **sim_options)
    server = BridgeServer(sim, host="127.0.0.1", port=0)
    stop = asyncio.Event()
    task = asyncio.create_task(server.serve(stop))
    await asyncio.wait_for(server.ready.wait(), 5)
    try:
        yield server
    finally:
        stop.set()
        await asyncio.wait_for(task, 5)


async def recv_until(ws: Any, msg_type: str, timeout: float = 5.0,
                     pred: Any = lambda m: True) -> dict[str, Any]:
    async def loop() -> dict[str, Any]:
        while True:
            msg = json.loads(await ws.recv())
            if msg["type"] == msg_type and pred(msg):
                return msg
    return await asyncio.wait_for(loop(), timeout)


def send(ws: Any, msg_type: str, **fields: Any) -> Any:
    return ws.send(json.dumps({"v": 1, "type": msg_type, "t": 0.0, **fields}))


def test_hello_and_state() -> None:
    async def scenario() -> None:
        async with running_bridge() as server:
            async with websockets.connect(f"ws://127.0.0.1:{server.port}") as ws:
                hello = json.loads(await asyncio.wait_for(ws.recv(), 5))
                assert hello["type"] == "hello" and hello["v"] == 1
                assert hello["backend"] == "simulator"
                assert set(hello["capabilities"]) == {"state", "select", "move", "trigger"}
                assert isinstance(hello["t"], float)
                await send(ws, "hello", game="lumen", version="0.1.0")

                states = [await recv_until(ws, "state") for _ in range(5)]
                for s in states:
                    for key in ("calm", "focus", "quality"):
                        assert 0.0 <= s[key] <= 1.0
                ts = [s["t"] for s in states]
                assert ts == sorted(ts)
                # ~10 Hz: 5 consecutive states span roughly 0.4 s
                assert 0.2 < ts[-1] - ts[0] < 1.5

                quality = await recv_until(ws, "quality")
                assert quality["channels"]
                assert all(0.0 <= q <= 1.0 for q in quality["channels"].values())

    asyncio.run(scenario())


def test_select_known_target() -> None:
    async def scenario() -> None:
        async with running_bridge(select_interval=(0.2, 0.3)) as server:
            async with websockets.connect(f"ws://127.0.0.1:{server.port}") as ws:
                await recv_until(ws, "hello")
                targets = [{"id": "crystal_a", "code": "ssvep:12.0"},
                           {"id": "crystal_b", "code": "ssvep:15.0"}]
                await send(ws, "targets", targets=targets)
                select = await recv_until(ws, "select")
                assert select["target"] in {"crystal_a", "crystal_b"}
                assert 0.0 <= select["confidence"] <= 1.0

                # Manual injection path used by the GUI (thread-safe).
                assert isinstance(server.backend, SimulatorBackend)
                server.backend.select("crystal_b", confidence=0.99)
                manual = await recv_until(ws, "select", pred=lambda m: m["confidence"] == 0.99)
                assert manual["target"] == "crystal_b"

    asyncio.run(scenario())


def test_marker_and_unknown_messages_do_not_crash() -> None:
    async def scenario() -> None:
        async with running_bridge() as server:
            async with websockets.connect(f"ws://127.0.0.1:{server.port}") as ws:
                await recv_until(ws, "hello")
                await send(ws, "marker", name="level_start", frame=120, extra={"level": 1})
                await send(ws, "mode", mode="fair")
                await send(ws, "something_new", foo=1)
                await ws.send("not json")
                await ws.send(json.dumps({"v": 2, "type": "marker", "name": "x", "frame": 1}))
                # Bridge must still be streaming afterwards.
                await recv_until(ws, "state")
                await recv_until(ws, "state")

    asyncio.run(scenario())


def test_hardware_backends_are_registered() -> None:
    pytest.importorskip("pylsl")
    from lumen_bridge.backends.lsl_eeg import MaxiBackend, UnicornBackend

    unicorn = create_backend("unicorn", auto=True, display_latency_ms=20.0, stream_name="X",
                             channels=None)
    assert isinstance(unicorn, UnicornBackend)
    assert unicorn.display_latency_s == pytest.approx(0.02) and unicorn.stream_name == "X"
    assert set(unicorn.capabilities) == {"state", "select"}
    assert isinstance(create_backend("maxi"), MaxiBackend)
    with pytest.raises(ValueError):
        create_backend("nope")


def test_markers_are_forwarded_to_backend() -> None:
    from lumen_bridge.markers import local_clock

    seen: list[tuple[str, dict[str, Any], float]] = []

    async def scenario() -> None:
        async with running_bridge(select_interval=(100.0, 200.0)) as server:
            server.backend.on_marker = lambda *a: seen.append(a)  # type: ignore[method-assign]
            async with websockets.connect(f"ws://127.0.0.1:{server.port}") as ws:
                await recv_until(ws, "hello")
                before = local_clock()
                await send(ws, "marker", name="stim_start", frame=7,
                           extra={"targets": ["a"], "window_s": 4.0})
                await send(ws, "marker", name="level_start", frame=8)  # no extra
                await recv_until(ws, "state")
                await recv_until(ws, "state")
                after = local_clock()
        assert [s[0] for s in seen] == ["stim_start", "level_start"]
        assert seen[0][1] == {"targets": ["a"], "window_s": 4.0} and seen[1][1] == {}
        assert before <= seen[0][2] <= after

    asyncio.run(scenario())


def test_simulator_answers_stimulus_window() -> None:
    async def scenario() -> None:
        async with running_bridge(select_interval=(100.0, 200.0)) as server:
            async with websockets.connect(f"ws://127.0.0.1:{server.port}") as ws:
                await recv_until(ws, "hello")
                await send(ws, "marker", name="stim_start", frame=1,
                           extra={"targets": ["crystal_2", "crystal_5"], "window_s": 4.0})
                t0 = asyncio.get_running_loop().time()
                select = await recv_until(ws, "select", timeout=4.0)
                delay = asyncio.get_running_loop().time() - t0
                assert select["target"] in {"crystal_2", "crystal_5"}
                assert 1.4 <= delay <= 2.8

                # A window that is closed early gets no answer.
                await send(ws, "marker", name="stim_start", frame=2,
                           extra={"targets": ["crystal_1"], "window_s": 4.0})
                await send(ws, "marker", name="stim_end", frame=3, extra={"reason": "cancelled"})
                with pytest.raises(asyncio.TimeoutError):
                    await recv_until(ws, "select", timeout=3.0)

    asyncio.run(scenario())
