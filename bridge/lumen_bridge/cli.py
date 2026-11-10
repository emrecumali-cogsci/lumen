"""Command line entry point: python -m lumen_bridge --backend simulator [--auto]."""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys
import threading

from lumen_bridge.backends import BACKENDS, create_backend
from lumen_bridge.backends.base import Backend
from lumen_bridge.backends.simulator import SimulatorBackend
from lumen_bridge.server import DEFAULT_HOST, DEFAULT_PORT, BridgeServer

log = logging.getLogger("lumen_bridge")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="lumen_bridge", description="Lumen EEG intent bridge")
    parser.add_argument("--backend", choices=sorted(BACKENDS), default="simulator")
    parser.add_argument("--auto", action="store_true",
                        help="simulator: headless synthetic data instead of the control window")
    parser.add_argument("--display-latency-ms", type=float, default=0.0,
                        help="fixed screen latency (photodiode-measured) added to stim_start "
                             "times before SSVEP decoding (default 0)")
    eeg = parser.add_argument_group("EEG backends (unicorn, maxi)")
    eeg.add_argument("--lsl-stream", default=None,
                     help="LSL EEG stream name (default: first stream of type EEG or Data)")
    eeg.add_argument("--lsl-type", default=None, help="resolve the EEG stream by type instead")
    eeg.add_argument("--channels", default=None,
                     help="comma-separated channel labels if the stream has none "
                          "(unicorn default: Fz,C3,Cz,C4,Pz,PO7,Oz,PO8)")
    eeg.add_argument("--line-freq", type=float, default=50.0,
                     help="mains frequency for the notch filter, 0 disables (default 50)")
    eeg.add_argument("--eeg-scale", type=float, default=None,
                     help="multiplier from stream units to µV (default: auto; volt streams -> 1e6)")
    eeg.add_argument("--ssvep-margin", type=float, default=None,
                     help="SSVEP decision margin best/second score (default 1.35; lower = faster but "
                          "more false selections)")
    eeg.add_argument("--ssvep-consecutive", type=int, default=None,
                     help="same winner this many evaluations in a row (default 2)")
    eeg.add_argument("--lsl-timeout", type=float, default=5.0,
                     help="seconds per stream resolution attempt (retries until found)")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--log-level", default="INFO",
                        choices=["DEBUG", "INFO", "WARNING", "ERROR"])
    return parser.parse_args(argv)


def run_headless(server: BridgeServer) -> None:
    """Run the bridge in the main thread until Ctrl+C."""
    try:
        asyncio.run(server.serve())
    except KeyboardInterrupt:
        log.info("interrupted")


def run_with_gui(server: BridgeServer, sim: SimulatorBackend) -> bool:
    """Run Tk in the main thread and asyncio in a worker thread.

    Returns False if no GUI could be created (caller falls back to headless).
    """
    try:
        from lumen_bridge.gui import ControlPanel

        panel = ControlPanel(sim, status=lambda: _status(server))
    except Exception as exc:  # ImportError (no tkinter) or TclError (no display)
        log.warning("tkinter control window unavailable (%s); falling back to --auto", exc)
        return False

    loop_ready = threading.Event()
    state: dict[str, object] = {}

    async def bridge_main() -> None:
        stop = asyncio.Event()
        state["loop"], state["stop"] = asyncio.get_running_loop(), stop
        loop_ready.set()
        await server.serve(stop)

    def worker() -> None:
        try:
            asyncio.run(bridge_main())
        except Exception:
            log.exception("bridge stopped with an error")
        finally:
            loop_ready.set()

    thread = threading.Thread(target=worker, name="bridge-asyncio", daemon=True)
    thread.start()
    loop_ready.wait(timeout=5)

    interrupted = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: interrupted.set())

    def request_stop() -> None:
        loop, stop = state.get("loop"), state.get("stop")
        if isinstance(loop, asyncio.AbstractEventLoop) and isinstance(stop, asyncio.Event):
            if not loop.is_closed():
                loop.call_soon_threadsafe(stop.set)

    panel.run(should_close=lambda: interrupted.is_set() or not thread.is_alive(),
              on_close=request_stop)
    request_stop()
    thread.join(timeout=5)
    if thread.is_alive():
        log.warning("bridge thread did not stop within 5 s")
    return True


def _status(server: BridgeServer) -> str:
    if not server.ready.is_set():
        return "starting…"
    n = len(server.clients)
    return f"ws://{server.host}:{server.port}  ·  {n} client{'s' if n != 1 else ''} connected"


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    logging.basicConfig(level=args.log_level,
                        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    if args.log_level != "DEBUG":
        logging.getLogger("websockets").setLevel(logging.WARNING)
    try:
        backend: Backend = create_backend(
            args.backend,
            auto=args.auto,
            display_latency_ms=args.display_latency_ms,
            stream_name=args.lsl_stream,
            stream_type=args.lsl_type,
            channels=[c.strip() for c in args.channels.split(",") if c.strip()]
            if args.channels else None,
            line_freq=args.line_freq,
            resolve_timeout=args.lsl_timeout,
            margin=args.ssvep_margin,
            eeg_scale=args.eeg_scale,
            consecutive=args.ssvep_consecutive,
        )
    except (NotImplementedError, RuntimeError) as exc:
        log.error("%s", exc)
        sys.exit(2)

    server = BridgeServer(backend, host=args.host, port=args.port)
    if isinstance(backend, SimulatorBackend) and not backend.auto:
        if run_with_gui(server, backend):
            return
        backend.auto = True
    try:
        run_headless(server)
    except OSError as exc:
        log.error("could not start server on %s:%d: %s", args.host, args.port, exc)
        sys.exit(1)
