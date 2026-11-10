"""Abstract backend interface."""

from __future__ import annotations

import abc
from typing import Any, Awaitable, Callable

# emit(type, **fields) -> broadcast a protocol message to all game clients
Emit = Callable[..., Awaitable[None]]


class Backend(abc.ABC):
    """A source of intents (simulator, Unicorn, MAXI, ...)."""

    name: str = "base"
    capabilities: tuple[str, ...] = ()

    def __init__(self) -> None:
        self.targets: list[dict[str, Any]] = []

    @abc.abstractmethod
    async def run(self, emit: Emit) -> None:
        """Produce intents until cancelled, calling `await emit(type, **fields)`."""

    def on_targets(self, targets: list[dict[str, Any]]) -> None:
        """Called when the game announces its current selectable targets."""
        self.targets = [t for t in targets if isinstance(t, dict) and "id" in t]

    def on_marker(self, name: str, extra: dict[str, Any], t_local: float) -> None:
        """Called for every game `marker` (e.g. stim_start/stim_end), optional.

        `t_local` is the bridge's reception time in the LSL clock (pylsl.local_clock(),
        or time.monotonic() without pylsl), i.e. the clock EEG timestamps are in.
        """
