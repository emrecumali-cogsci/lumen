"""lumen_bridge.check helpers: unit detection and the eyes-open/closed alpha test."""

import numpy as np

from lumen_bridge.check import alpha_ratio, alpha_verdict, detect_scale

SR = 250.0


def _eeg(seconds: float, alpha_uv: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * SR)) / SR
    noise = rng.normal(0, 8.0, (t.size, 3))
    alpha = alpha_uv * np.sin(2 * np.pi * 10.0 * t + rng.uniform(0, 6))[:, None]
    return noise + alpha


def test_detect_scale_volts_and_microvolts() -> None:
    x = _eeg(4, 5, 0)
    assert detect_scale(x)[0] == 1.0
    assert detect_scale(x * 1e-6)[0] == 1e6
    assert detect_scale(np.zeros((500, 3)))[0] == 1.0  # flat: don't rescale


def test_alpha_ratio_detects_eyes_closed() -> None:
    r = alpha_ratio(_eeg(15, 2, 1), _eeg(15, 15, 2), SR)
    assert np.all(r > 2.0)
    assert alpha_verdict(float(r.max())).startswith("iyi")
    same = alpha_ratio(_eeg(15, 2, 3), _eeg(15, 2, 4), SR)
    assert np.all(same < 1.3)
