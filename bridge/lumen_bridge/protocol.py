"""Message helpers for the Lumen intent protocol (docs/PROTOCOL.md, v0.1)."""

from __future__ import annotations

import json
import time
from typing import Any

PROTOCOL_VERSION = 1
CAPABILITIES = ("state", "select", "move", "trigger")


def now() -> float:
    """Bridge monotonic clock in seconds."""
    return time.monotonic()


def make_message(msg_type: str, **fields: Any) -> dict[str, Any]:
    """Build a protocol message with `v`, `type` and `t` filled in."""
    return {"v": PROTOCOL_VERSION, "type": msg_type, "t": now(), **fields}


def encode(message: dict[str, Any]) -> str:
    return json.dumps(message, separators=(",", ":"))


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, float(value)))
