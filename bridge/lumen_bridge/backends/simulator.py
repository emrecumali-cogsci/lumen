"""Simulator backend: synthetic intents, driven headlessly (--auto) or by a tkinter panel."""

from __future__ import annotations

import asyncio
import logging
import math
from typing import Any

import numpy as np

from lumen_bridge.backends.base import Backend, Emit
from lumen_bridge.protocol import CAPABILITIES, clamp01, now

log = logging.getLogger(__name__)

# Unicorn Hybrid Black montage, so quality UIs look realistic.
CHANNELS = ("Fz", "C3", "Cz", "C4", "Pz", "PO7", "Oz", "PO8")


class SimulatorBackend(Backend):
    """Emits state/quality periodically plus select/move/trigger events.

    In manual mode `calm`, `focus` and `quality` are set by the control panel and
    events are injected with the thread-safe helpers (`select`, `blink`, ...).
    """

    name = "simulator"
    capabilities = CAPABILITIES

    def __init__(
        self,
        auto: bool = False,
        state_hz: float = 10.0,
        quality_hz: float = 1.0,
        select_interval: tuple[float, float] = (4.0, 8.0),
        blink_interval: tuple[float, float] = (3.0, 6.0),
        move_interval: tuple[float, float] = (5.0, 10.0),
        stim_select_delay: tuple[float, float] = (1.5, 2.5),
        seed: int | None = None,
    ) -> None:
        super().__init__()
        self.auto = auto
        self.state_period = 1.0 / state_hz
        self.quality_period = 1.0 / quality_hz
        self.select_interval = select_interval
        self.blink_interval = blink_interval
        self.move_interval = move_interval
        self.stim_select_delay = stim_select_delay
        self.calm = 0.5
        self.focus = 0.5
        self.quality = 0.9
        self._rng = np.random.default_rng(seed)
        self._walk = np.zeros(2)  # random-walk offsets for calm/focus
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue[tuple[str, dict[str, Any]]] | None = None
        # Open stimulus window in auto mode: (select at, window end, targets).
        self._stim: tuple[float, float, list[str]] | None = None

    # -- thread-safe event injection (used by the GUI thread) ---------------
    def inject(self, msg_type: str, **fields: Any) -> None:
        """Queue an event for emission; safe to call from any thread."""
        loop, queue = self._loop, self._queue
        if loop is None or queue is None or loop.is_closed():
            log.debug("backend not running, dropped %s", msg_type)
            return
        loop.call_soon_threadsafe(queue.put_nowait, (msg_type, fields))

    def select(self, target_id: str, confidence: float = 0.9) -> None:
        self.inject("select", target=target_id, confidence=clamp01(confidence))

    def move(self, direction: str, confidence: float = 0.85) -> None:
        self.inject("move", dir=direction, confidence=clamp01(confidence))

    def trigger(self, kind: str) -> None:
        self.inject("trigger", kind=kind)

    def on_marker(self, name: str, extra: dict[str, Any], t_local: float) -> None:
        """Auto mode: answer a stimulus window with a select after a human-like delay."""
        if name == "stim_end":
            self._stim = None
        if not self.auto or name != "stim_start":
            return
        targets = [str(t) for t in extra.get("targets", []) or []]
        if not targets:
            targets = [str(t["id"]) for t in self.targets]
        if not targets:
            return
        try:
            window_s = float(extra.get("window_s", 4.0))
        except (TypeError, ValueError):
            window_s = 4.0
        t = now()
        self._stim = (t + self._uniform(self.stim_select_delay), t + window_s, targets)

    # -- main loop ----------------------------------------------------------
    async def run(self, emit: Emit) -> None:
        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue()
        log.info("simulator running (%s mode)", "auto" if self.auto else "manual")
        try:
            await asyncio.gather(self._tick(emit), self._pump(emit))
        finally:
            self._loop = None
            self._queue = None

    async def _pump(self, emit: Emit) -> None:
        assert self._queue is not None
        while True:
            msg_type, fields = await self._queue.get()
            await emit(msg_type, **fields)

    async def _tick(self, emit: Emit) -> None:
        start = now()
        next_quality = start
        next_blink = start + self._uniform(self.blink_interval)
        next_select = start + self._uniform(self.select_interval)
        next_move = start + self._uniform(self.move_interval)
        while True:
            t = now()
            if self.auto:
                self._auto_update(t - start)
                if t >= next_blink:
                    await emit("trigger", kind="blink")
                    next_blink = t + self._uniform(self.blink_interval)
                if self._stim is not None:
                    select_at, window_end, stim_targets = self._stim
                    if t >= window_end:
                        self._stim = None
                    elif t >= select_at:
                        self._stim = None
                        target = stim_targets[int(self._rng.integers(len(stim_targets)))]
                        await emit("select", target=target,
                                   confidence=round(self._uniform((0.7, 0.98)), 3))
                    next_select = t + self._uniform(self.select_interval)
                elif t >= next_select:
                    if self.targets:
                        target = self.targets[int(self._rng.integers(len(self.targets)))]
                        await emit("select", target=str(target["id"]),
                                   confidence=round(self._uniform((0.7, 0.98)), 3))
                    next_select = t + self._uniform(self.select_interval)
                if t >= next_move:
                    direction = "left" if self._rng.random() < 0.5 else "right"
                    await emit("move", dir=direction,
                               confidence=round(self._uniform((0.6, 0.95)), 3))
                    next_move = t + self._uniform(self.move_interval)

            await emit("state", calm=round(clamp01(self.calm), 4),
                       focus=round(clamp01(self.focus), 4),
                       quality=round(clamp01(self.quality), 4))
            if t >= next_quality:
                await emit("quality", channels=self._channel_quality())
                next_quality = t + self.quality_period
            await asyncio.sleep(self.state_period)

    # -- synthetic data -----------------------------------------------------
    def _auto_update(self, elapsed: float) -> None:
        # Mean-reverting random walk on top of slow sines: smooth but not periodic.
        self._walk = 0.97 * self._walk + self._rng.normal(0.0, 0.015, 2)
        self.calm = clamp01(0.55 + 0.25 * math.sin(2 * math.pi * elapsed / 25.0) + self._walk[0])
        self.focus = clamp01(0.5 + 0.2 * math.sin(2 * math.pi * elapsed / 17.0 + 1.0) + self._walk[1])
        self.quality = clamp01(0.9 + self._rng.normal(0.0, 0.02))

    def _channel_quality(self) -> dict[str, float]:
        base = clamp01(self.quality)
        noise = self._rng.normal(0.0, 0.04, len(CHANNELS))
        return {ch: round(clamp01(base + n), 3) for ch, n in zip(CHANNELS, noise)}

    def _uniform(self, bounds: tuple[float, float]) -> float:
        return float(self._rng.uniform(*bounds))
