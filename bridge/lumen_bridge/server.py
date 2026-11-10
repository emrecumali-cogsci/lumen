"""asyncio WebSocket server: broadcasts backend intents, receives game messages."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import websockets

from lumen_bridge.backends.base import Backend
from lumen_bridge.markers import MarkerOutlet, local_clock
from lumen_bridge.protocol import PROTOCOL_VERSION, encode, make_message

log = logging.getLogger(__name__)

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


class BridgeServer:
    """Owns the WebSocket server, the connected clients and the running backend."""

    def __init__(
        self,
        backend: Backend,
        host: str = DEFAULT_HOST,
        port: int = DEFAULT_PORT,
        markers: MarkerOutlet | None = None,
    ) -> None:
        self.backend = backend
        self.host = host
        self.port = port
        self.markers = markers or MarkerOutlet()
        self.clients: set[Any] = set()
        self.ready = asyncio.Event()

    async def emit(self, msg_type: str, **fields: Any) -> None:
        """Broadcast one protocol message to all connected clients."""
        if not self.clients:
            return
        message = make_message(msg_type, **fields)
        if msg_type not in ("state", "quality"):
            log.info("-> %s %s", msg_type, fields)
        # broadcast() never blocks; it skips clients whose buffers are full.
        websockets.broadcast(self.clients, encode(message))

    async def serve(self, stop: asyncio.Event | None = None) -> None:
        """Run until `stop` is set (or forever), then shut down cleanly."""
        stop = stop or asyncio.Event()
        async with websockets.serve(self._handle, self.host, self.port) as server:
            self.port = server.sockets[0].getsockname()[1]
            log.info("bridge listening on ws://%s:%d (backend=%s)",
                     self.host, self.port, self.backend.name)
            self.ready.set()
            backend_task = asyncio.create_task(self.backend.run(self.emit), name="backend")
            stop_task = asyncio.create_task(stop.wait(), name="stop")
            try:
                done, _ = await asyncio.wait(
                    {backend_task, stop_task}, return_when=asyncio.FIRST_COMPLETED
                )
                if backend_task in done:
                    backend_task.result()  # re-raise backend errors
                    log.warning("backend finished unexpectedly")
            finally:
                for task in (backend_task, stop_task):
                    task.cancel()
                await asyncio.gather(backend_task, stop_task, return_exceptions=True)
                log.info("bridge stopped")

    async def _handle(self, ws: Any) -> None:
        peer = ws.remote_address
        log.info("client connected: %s", peer)
        self.clients.add(ws)
        try:
            await ws.send(encode(make_message(
                "hello", backend=self.backend.name, capabilities=list(self.backend.capabilities)
            )))
            async for raw in ws:
                self._on_message(raw)
        except websockets.ConnectionClosed:
            pass
        finally:
            self.clients.discard(ws)
            log.info("client disconnected: %s", peer)

    def _on_message(self, raw: str | bytes) -> None:
        try:
            msg = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            log.warning("ignoring non-JSON message: %r", raw[:200])
            return
        if not isinstance(msg, dict):
            log.warning("ignoring non-object message: %r", msg)
            return
        if msg.get("v") != PROTOCOL_VERSION:
            log.warning("protocol version mismatch (got v=%r, expected %d)",
                        msg.get("v"), PROTOCOL_VERSION)

        msg_type = msg.get("type")
        if msg_type == "hello":
            log.info("game hello: game=%s version=%s", msg.get("game"), msg.get("version"))
        elif msg_type == "targets":
            targets = msg.get("targets")
            if not isinstance(targets, list):
                log.warning("targets message without a list: %r", targets)
                return
            log.info("targets: %s", [t.get("id") for t in targets if isinstance(t, dict)])
            self.backend.on_targets(targets)
        elif msg_type == "marker":
            t_local = local_clock()  # reception time, in the EEG (LSL) clock
            log.debug("marker: %s frame=%s", msg.get("name"), msg.get("frame"))
            self.markers.push(msg)
            name, extra = msg.get("name"), msg.get("extra")
            if isinstance(name, str):
                try:
                    self.backend.on_marker(name, extra if isinstance(extra, dict) else {}, t_local)
                except Exception:
                    log.exception("backend failed to handle marker %r", name)
        elif msg_type == "mode":
            log.info("presentation mode: %s", msg.get("mode"))
        else:
            log.debug("ignoring unknown message type %r", msg_type)
