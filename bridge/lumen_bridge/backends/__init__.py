"""Backend registry. Add hardware backends here as they are implemented."""

from __future__ import annotations

from typing import Any, Callable

from lumen_bridge.backends.base import Backend

# CLI options that only make sense for LSL EEG backends.
EEG_OPTIONS = ("stream_name", "stream_type", "channels", "display_latency_ms", "line_freq",
               "resolve_timeout", "margin", "consecutive", "eeg_scale")


def _simulator(auto: bool = False, **_: object) -> Backend:
    from lumen_bridge.backends.simulator import SimulatorBackend

    return SimulatorBackend(auto=auto)


def _lsl_eeg(class_name: str) -> Callable[..., Backend]:
    def factory(**options: Any) -> Backend:
        from lumen_bridge.backends import lsl_eeg
        from lumen_bridge.eeg.lsl_inlet import _pylsl

        _pylsl()  # fail early with an install hint if pylsl/liblsl is missing

        cls = getattr(lsl_eeg, class_name)
        kwargs = {k: v for k, v in options.items() if k in EEG_OPTIONS and v is not None}
        return cls(**kwargs)

    return factory


BACKENDS: dict[str, Callable[..., Backend]] = {
    "simulator": _simulator,
    "unicorn": _lsl_eeg("UnicornBackend"),
    "maxi": _lsl_eeg("MaxiBackend"),
}


def create_backend(name: str, **options: object) -> Backend:
    """Instantiate a backend by registry name."""
    try:
        factory = BACKENDS[name]
    except KeyError:
        raise ValueError(f"Unknown backend '{name}'. Available: {', '.join(BACKENDS)}") from None
    return factory(**options)
