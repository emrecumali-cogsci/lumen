"""Fixed-capacity, thread-safe ring buffer of multichannel samples with timestamps."""

from __future__ import annotations

import threading

import numpy as np


class RingBuffer:
    """Keeps the most recent `capacity` samples (rows) and their timestamps.

    `push` may be called from a reader thread while `get`/`last` are called from
    another thread; all access is serialised with an internal lock.
    """

    def __init__(self, n_channels: int, capacity: int) -> None:
        if n_channels < 1 or capacity < 1:
            raise ValueError("n_channels and capacity must be >= 1")
        self.n_channels = n_channels
        self.capacity = capacity
        self._data = np.zeros((capacity, n_channels), dtype=np.float64)
        self._times = np.zeros(capacity, dtype=np.float64)
        self._write = 0  # next write position
        self._count = 0  # number of valid samples
        self._lock = threading.Lock()

    @classmethod
    def for_duration(cls, n_channels: int, srate: float, seconds: float) -> "RingBuffer":
        return cls(n_channels, max(1, int(np.ceil(srate * seconds))))

    def __len__(self) -> int:
        return self._count

    @property
    def latest_time(self) -> float | None:
        with self._lock:
            if self._count == 0:
                return None
            return float(self._times[(self._write - 1) % self.capacity])

    def clear(self) -> None:
        with self._lock:
            self._write = 0
            self._count = 0

    def push(self, samples: np.ndarray, timestamps: np.ndarray) -> None:
        """Append `samples` (n, n_channels) with `timestamps` (n,)."""
        samples = np.asarray(samples, dtype=np.float64)
        timestamps = np.asarray(timestamps, dtype=np.float64).reshape(-1)
        if samples.ndim == 1:
            samples = samples.reshape(1, -1)
        if samples.shape[1] != self.n_channels:
            raise ValueError(f"expected {self.n_channels} channels, got {samples.shape[1]}")
        if samples.shape[0] != timestamps.shape[0]:
            raise ValueError("samples and timestamps differ in length")
        n = samples.shape[0]
        if n == 0:
            return
        if n > self.capacity:  # only the newest samples fit
            samples, timestamps = samples[-self.capacity:], timestamps[-self.capacity:]
            n = self.capacity
        with self._lock:
            end = self._write + n
            if end <= self.capacity:
                self._data[self._write:end] = samples
                self._times[self._write:end] = timestamps
            else:
                first = self.capacity - self._write
                self._data[self._write:] = samples[:first]
                self._times[self._write:] = timestamps[:first]
                self._data[:n - first] = samples[first:]
                self._times[:n - first] = timestamps[first:]
            self._write = end % self.capacity
            self._count = min(self.capacity, self._count + n)

    def _ordered(self) -> tuple[np.ndarray, np.ndarray]:
        """Chronological copy of the valid contents. Caller holds the lock."""
        start = (self._write - self._count) % self.capacity
        idx = (start + np.arange(self._count)) % self.capacity
        return self._times[idx].copy(), self._data[idx].copy()

    def last(self, n: int) -> tuple[np.ndarray, np.ndarray]:
        """The newest `n` samples (fewer if not available): (timestamps, data)."""
        with self._lock:
            times, data = self._ordered()
        n = max(0, min(int(n), times.shape[0]))
        return times[times.shape[0] - n:], data[data.shape[0] - n:]

    def get(self, t_start: float, t_end: float | None = None) -> tuple[np.ndarray, np.ndarray]:
        """Samples with t_start <= timestamp <= t_end: (timestamps, data)."""
        with self._lock:
            times, data = self._ordered()
        mask = times >= t_start
        if t_end is not None:
            mask &= times <= t_end
        return times[mask], data[mask]
