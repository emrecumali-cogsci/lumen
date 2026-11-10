"""LSL marker outlet (`LumenMarkers`) with graceful fallback when pylsl is missing."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Callable

log = logging.getLogger(__name__)

STREAM_NAME = "LumenMarkers"


def _make_clock() -> Callable[[], float]:
    try:
        import pylsl  # type: ignore[import-not-found]

        pylsl.local_clock()
        return pylsl.local_clock  # type: ignore[no-any-return]
    except Exception:
        return time.monotonic


# pylsl.local_clock() if pylsl is available, else time.monotonic(): the clock that
# LSL sample timestamps (after inlet clock sync) and marker reception times share.
local_clock = _make_clock()


class MarkerOutlet:
    """Writes game markers to an LSL string stream, or logs them if LSL is unavailable."""

    def __init__(self, name: str = STREAM_NAME) -> None:
        self.name = name
        self._outlet: Any = None
        self._warned = False
        try:
            import pylsl  # type: ignore[import-not-found]
        except Exception:  # ImportError, or RuntimeError when liblsl is missing
            return
        try:
            info = pylsl.StreamInfo(
                name=name,
                type="Markers",
                channel_count=1,
                nominal_srate=pylsl.IRREGULAR_RATE,
                channel_format="string",
                source_id="lumen-bridge-markers" if name == STREAM_NAME
                else f"lumen-bridge-markers-{name}",
            )
            self._outlet = pylsl.StreamOutlet(info)
            log.info("LSL marker outlet '%s' created", name)
        except Exception as exc:
            log.warning("Could not create LSL outlet: %s", exc)

    @property
    def available(self) -> bool:
        return self._outlet is not None

    def push(self, marker: dict[str, Any]) -> None:
        """Push one marker; the timestamp is taken by LSL at push time."""
        payload = json.dumps(
            {
                "name": marker.get("name", ""),
                "frame": marker.get("frame"),
                "extra": marker.get("extra", {}),
                "t": marker.get("t"),
            },
            separators=(",", ":"),
        )
        if self._outlet is not None:
            self._outlet.push_sample([payload])
            return
        if not self._warned:
            log.warning("pylsl not available; markers are only logged (pip install -e .[lsl])")
            self._warned = True
        log.info("marker (no LSL): %s", payload)
