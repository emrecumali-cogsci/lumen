"""EEG utilities: ring buffer, channel quality, labels, CSV loading."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from lumen_bridge.eeg.lsl_inlet import assign_labels, pick_channels
from lumen_bridge.eeg.preprocessing import channel_quality
from lumen_bridge.eeg.ringbuffer import RingBuffer
from lumen_bridge.eeg.synthetic import SyntheticEeg
from lumen_bridge.replay import load_csv


def test_ringbuffer_wraps_and_orders() -> None:
    rb = RingBuffer(2, 5)
    assert len(rb) == 0 and rb.latest_time is None
    for i in range(7):
        rb.push(np.array([[i, -i]]), np.array([float(i)]))
    times, data = rb.last(10)
    assert times.tolist() == [2, 3, 4, 5, 6]
    assert data[:, 1].tolist() == [-2, -3, -4, -5, -6]
    assert rb.latest_time == 6.0 and len(rb) == 5
    times, _ = rb.get(3.0, 5.0)
    assert times.tolist() == [3, 4, 5]


def test_ringbuffer_chunk_larger_than_capacity_and_split_write() -> None:
    rb = RingBuffer(1, 4)
    rb.push(np.arange(3).reshape(-1, 1), np.arange(3.0))
    rb.push(np.arange(3, 6).reshape(-1, 1), np.arange(3.0, 6.0))  # wraps around the end
    assert rb.last(4)[0].tolist() == [2, 3, 4, 5]
    rb.push(np.arange(10).reshape(-1, 1), np.arange(10.0))
    assert rb.last(4)[1][:, 0].tolist() == [6, 7, 8, 9]
    with pytest.raises(ValueError):
        rb.push(np.zeros((2, 3)), np.zeros(2))
    rb.clear()
    assert len(rb) == 0


def test_channel_quality_flat_noisy_good() -> None:
    srate = 250.0
    gen = SyntheticEeg(["Oz", "Pz", "C3"], srate, seed=0)
    x = gen.generate(np.arange(500) / srate)
    x[:, 1] = 3.0  # flat line (constant offset)
    x[:, 2] += 40.0 * np.sin(2 * np.pi * 50.0 * np.arange(500) / srate) \
        + 400.0 * np.random.default_rng(0).standard_normal(500)
    q = channel_quality(x, srate)
    assert q[0] > 0.8
    assert q[1] == 0.0
    assert q[2] < 0.3


def test_assign_labels_and_picks() -> None:
    labels, mask = assign_labels(17, [], ["Fz", "C3", "Cz", "C4", "Pz", "PO7", "Oz", "PO8"])
    assert labels[:8] == ["Fz", "C3", "Cz", "C4", "Pz", "PO7", "Oz", "PO8"]
    assert labels[8] == "ch9" and mask == [True] * 8 + [False] * 9
    labels, mask = assign_labels(3, ["O1", "AccX", "Oz"], ["x", "y", "z"])
    assert labels == ["O1", "AccX", "Oz"] and mask == [True, False, True]
    assert pick_channels(["o1", "OZ", "PO8"], ["O1", "Oz", "O2", "PO8"]) == [0, 1, 2]


def test_load_csv(tmp_path: Path) -> None:
    f = tmp_path / "rec.csv"
    f.write_text("timestamp,Oz,Pz\n0.000,1,2\n0.004,3,4\n0.008,5,6\n")
    times, data, labels = load_csv(f)
    assert labels == ["Oz", "Pz"] and data.shape == (3, 2) and times[-1] == pytest.approx(0.008)
    g = tmp_path / "nohdr.csv"
    g.write_text("0.0,1\n0.004,2\n")
    assert load_csv(g)[2] is None
