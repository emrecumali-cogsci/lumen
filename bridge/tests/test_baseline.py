"""Baseline (Uyanış) scales and the signal-check channel exclusion."""

from __future__ import annotations

import numpy as np
import pytest

from lumen_bridge.backends.lsl_eeg import MaxiBackend, UnicornBackend
from lumen_bridge.eeg.baseline import MIN_SAMPLES, BaselineRecorder, BaselineScale


# -- BaselineScale ---------------------------------------------------------------

def test_scale_anchors_percentiles_at_quarter_half_three_quarters():
    scale = BaselineScale(p10=0.2, median=0.3, p90=0.4, n=100)
    assert scale(0.3) == pytest.approx(0.5)
    assert scale(0.2) == pytest.approx(0.25)
    assert scale(0.4) == pytest.approx(0.75)


def test_scale_is_monotone_and_clamped_to_unit_range():
    scale = BaselineScale(p10=0.2, median=0.3, p90=0.4, n=100)
    values = [scale(v) for v in np.linspace(-1.0, 2.0, 50)]
    assert values == sorted(values)
    assert min(values) == 0.0 and max(values) == 1.0
    # 0 and 1 are reached two half-spreads out from the median.
    assert scale(0.3 - 2 * 0.1) == pytest.approx(0.0)
    assert scale(0.3 + 2 * 0.1) == pytest.approx(1.0)


def test_flat_baseline_does_not_blow_up_the_scale():
    scale = BaselineScale(p10=0.3, median=0.3, p90=0.3, n=100)
    assert 0.0 <= scale(0.3) <= 1.0
    assert scale(0.3) == pytest.approx(0.5)
    assert scale(0.31) == 1.0  # a flat baseline makes the scale a comparator; still valid


def test_scale_reports_neutral_for_non_finite_values():
    # A broken feature is not evidence of calm, so it must not read as 1.0.
    scale = BaselineScale(p10=0.2, median=0.3, p90=0.4, n=100)
    assert scale(float("nan")) == 0.5
    assert scale(float("inf")) == 0.5
    assert scale(float("-inf")) == 0.5


def test_from_samples_needs_enough_finite_values():
    assert BaselineScale.from_samples([0.3] * (MIN_SAMPLES - 1)) is None
    assert BaselineScale.from_samples([float("nan")] * 100) is None
    scale = BaselineScale.from_samples(np.linspace(0.0, 1.0, 101))
    assert scale is not None
    assert scale.median == pytest.approx(0.5, abs=0.01)
    assert scale.p10 == pytest.approx(0.1, abs=0.01)
    assert scale.n == 101


# -- BaselineRecorder ------------------------------------------------------------

def _record(recorder: BaselineRecorder, calm_values, focus_values=None):
    recorder.start()
    focus_values = focus_values if focus_values is not None else calm_values
    for c, f in zip(calm_values, focus_values):
        recorder.add(calm=c, focus=f)
    return recorder.finish()


def test_recorder_freezes_a_scale_per_feature():
    rec = BaselineRecorder()
    assert not rec.ready and not rec.active
    scales = _record(rec, np.linspace(0.2, 0.4, 60))
    assert set(scales) == {"calm", "focus"}
    assert rec.ready and not rec.active
    assert rec.scale("calm") is not None
    assert rec.scale("calm")(rec.scale("calm").median) == pytest.approx(0.5)


def test_recorder_ignores_samples_outside_the_window():
    rec = BaselineRecorder()
    rec.add(calm=99.0)          # before baseline_start
    assert rec.collected == 0
    _record(rec, [0.3] * 40)
    rec.add(calm=99.0)          # after baseline_end
    assert rec.scale("calm").n == 40


def test_too_short_baseline_keeps_the_previous_scale():
    rec = BaselineRecorder()
    _record(rec, np.linspace(0.2, 0.4, 60))
    first = rec.scale("calm")
    _record(rec, [0.9] * (MIN_SAMPLES - 1))   # operator cut the awakening short
    assert rec.scale("calm") is first


def test_restarted_baseline_discards_the_abandoned_attempt():
    rec = BaselineRecorder()
    rec.start()
    for _ in range(50):
        rec.add(calm=9.0)       # a first attempt that goes wrong
    rec.start()                  # operator restarts the awakening
    assert rec.collected == 0
    for v in np.linspace(0.2, 0.4, 60):
        rec.add(calm=v)
    rec.finish()
    assert rec.scale("calm").median == pytest.approx(0.3, abs=0.01)


def test_end_without_start_is_ignored():
    rec = BaselineRecorder()
    assert rec.finish() == {}
    assert not rec.ready


def test_abort_closes_the_window_without_freezing():
    rec = BaselineRecorder()
    rec.start()
    for _ in range(50):
        rec.add(calm=0.3)
    rec.abort()
    assert not rec.active and not rec.ready


def test_on_marker_recognises_only_baseline_markers():
    rec = BaselineRecorder()
    assert rec.on_marker("baseline_start") is True
    assert rec.active
    assert rec.on_marker("stim_start", {"targets": []}) is False
    assert rec.on_marker("baseline_end") is True
    assert not rec.active


def test_summary_is_json_friendly():
    rec = BaselineRecorder()
    _record(rec, np.linspace(0.2, 0.4, 60))
    summary = rec.summary()
    assert set(summary["calm"]) == {"p10", "median", "p90", "n"}
    assert all(isinstance(v, (int, float)) for v in summary["calm"].values())


# -- backend wiring --------------------------------------------------------------

def test_backend_markers_drive_the_baseline_without_a_stream():
    backend = UnicornBackend()
    backend.on_marker("baseline_start", {}, 0.0)
    assert backend.baseline.active
    backend.on_marker("baseline_end", {}, 1.0)
    assert not backend.baseline.active
    # stim_start before a stream is connected must still be tolerated
    backend.on_marker("stim_start", {"targets": ["crystal_0"]}, 2.0)


def test_calm_uses_the_baseline_scale_once_frozen():
    backend = UnicornBackend()
    rec = backend.baseline
    rec.start()
    for v in np.linspace(0.2, 0.4, 60):
        rec.add(calm=v, focus=v)
    rec.finish()
    scale = rec.scale("calm")
    assert scale(scale.median) == pytest.approx(0.5)
    assert scale(scale.p90) == pytest.approx(0.75)


def test_signal_check_excludes_channels_from_decoding_and_features():
    backend = MaxiBackend()
    backend.on_marker("signal_check_end", {"excluded": ["O2", "POz"]}, 0.0)
    labels = backend._decode_labels()
    assert "O2" not in labels and "POz" not in labels
    assert "O1" in labels and "Oz" in labels


def test_signal_check_exclusion_is_case_insensitive_and_tolerates_junk():
    backend = MaxiBackend()
    backend.on_marker("signal_check_end", {"excluded": ["o2", " ", 7, None]}, 0.0)
    assert "O2" not in backend._decode_labels()
    # a malformed marker must not wipe the decode set
    backend.on_marker("signal_check_end", {"excluded": "not-a-list"}, 1.0)
    assert backend._decode_labels() == list(MaxiBackend.decode_channels)


def test_excluding_everything_keeps_the_previous_picks():
    backend = MaxiBackend()
    backend.labels = ["O1", "Oz", "O2"]
    backend.picks = [0, 1, 2]

    class _Reader:
        srate = 250.0

    backend.reader = _Reader()  # type: ignore[assignment]
    backend.on_marker("signal_check_end",
                      {"excluded": list(MaxiBackend.decode_channels)}, 0.0)
    assert backend.picks == [0, 1, 2]


def test_signal_check_rebuilds_picks_and_session():
    backend = MaxiBackend()
    backend.labels = ["O1", "Oz", "O2"]
    backend.picks = [0, 1, 2]

    class _Reader:
        srate = 250.0

    backend.reader = _Reader()  # type: ignore[assignment]
    backend.on_marker("signal_check_end", {"excluded": ["O2"]}, 0.0)
    assert backend.picks == [0, 1]
    assert backend.session is not None
