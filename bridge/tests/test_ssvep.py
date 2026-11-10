"""SSVEP decoding: code parser, FBCCA accuracy, decision rule and SsvepSession timing."""

from __future__ import annotations

import math

import numpy as np
import pytest

from lumen_bridge.decoding.ssvep import (
    CodeError,
    DecisionRule,
    SsvepCode,
    SsvepSession,
    fbcca_scores,
    margin_confidence,
    parse_code,
    reference_signals,
)
from lumen_bridge.eeg.preprocessing import notch
from lumen_bridge.eeg.synthetic import Stimulus, SyntheticEeg

SRATE = 250.0
LABELS = ["Fz", "C3", "Cz", "C4", "Pz", "PO7", "Oz", "PO8"]
PICKS = [LABELS.index(c) for c in ("PO7", "Oz", "PO8", "Pz")]
# docs/STIMULUS.md table
TABLE = [(8.0, 0.0), (9.0, 0.5), (10.0, 1.0), (11.0, 1.5), (12.0, 0.0),
         (13.0, 0.5), (14.0, 1.0), (15.0, 1.5), (8.5, 1.0)]
TARGETS = [{"id": f"crystal_{i}", "code": f"ssvep:f={f};ph={p}"} for i, (f, p) in enumerate(TABLE)]
CODES = [parse_code(t["code"]) for t in TARGETS]


# ----------------------------------------------------------------------- parser
@pytest.mark.parametrize("code, expected", [
    ("ssvep:f=8.0;ph=0.5", (8.0, 0.5)),
    ("ssvep:f=12;ph=0", (12.0, 0.0)),
    ("SSVEP: ph=1.5 ; f=11.0 ", (11.0, 1.5)),
    ("ssvep:f=8.5", (8.5, 0.0)),
    ("ssvep:f=8.5;ph=1.0;", (8.5, 1.0)),
    ("ssvep:12.0", (12.0, 0.0)),  # PROTOCOL.md legacy example
])
def test_parse_code_valid(code: str, expected: tuple[float, float]) -> None:
    parsed = parse_code(code)
    assert (parsed.freq, parsed.phase_pi) == expected
    assert parsed.phase == pytest.approx(expected[1] * math.pi)


@pytest.mark.parametrize("code, message", [
    ("cvep:m0", "not an SSVEP code"),
    ("f=8.0;ph=0.5", "prefix"),
    ("ssvep:ph=0.5", "missing frequency"),
    ("ssvep:f=abc", "not a number"),
    ("ssvep:f=8;x=1", "unknown field"),
    ("ssvep:f=8;f=9", "given twice"),
    ("ssvep:f8", "key=value"),
    ("ssvep:f=0", "out of range"),
    (None, "must be a string"),
])
def test_parse_code_errors(code: object, message: str) -> None:
    with pytest.raises(CodeError, match=message):
        parse_code(code)  # type: ignore[arg-type]


def test_reference_signals_phase_and_harmonics() -> None:
    code = SsvepCode(10.0, 0.5)
    ref = reference_signals(code, 250, SRATE, n_harmonics=3)
    assert ref.shape == (250, 6)
    assert ref[0, 0] == pytest.approx(math.sin(0.5 * math.pi))       # h=1 sin, phase phi
    assert ref[0, 2] == pytest.approx(math.sin(2 * 0.5 * math.pi))   # h=2 sin, phase 2*phi
    # 5th harmonic of 10 Hz sits on 50 Hz mains and is dropped; >= max_freq too.
    assert reference_signals(code, 100, SRATE, 5, line_freq=50.0).shape[1] == 8
    assert reference_signals(SsvepCode(15.0, 0), 100, SRATE, 5, max_freq=50.0).shape[1] == 6


# ----------------------------------------------------------------------- FBCCA
def _epochs(code_idx: int, seed: int, ssvep_uv: float = 3.0) -> np.ndarray:
    """5 s of synthetic EEG (decoding channels, notched), stimulus on at t=1 s."""
    gen = SyntheticEeg(LABELS, SRATE, seed=seed, ssvep_uv=ssvep_uv)
    times = np.arange(int(5 * SRATE)) / SRATE
    x = gen.generate(times, [Stimulus(1.0, CODES[code_idx])])
    return notch(x[:, PICKS], SRATE)


def fbcca_accuracy(lengths: tuple[float, ...], trials: int, ssvep_uv: float = 3.0
                   ) -> dict[float, float]:
    start, pad = int(round(1.14 * SRATE)), int(0.5 * SRATE)
    hits = dict.fromkeys(lengths, 0)
    for trial in range(trials):
        for k in range(len(CODES)):
            x = _epochs(k, seed=1000 * trial + k, ssvep_uv=ssvep_uv)
            for length in lengths:
                epoch = x[start - pad:start + int(length * SRATE)]
                hits[length] += int(np.argmax(fbcca_scores(epoch, SRATE, CODES, pad=pad)) == k)
    return {length: h / (trials * len(CODES)) for length, h in hits.items()}


def test_fbcca_accuracy_all_nine_targets(capsys: pytest.CaptureFixture[str]) -> None:
    acc = fbcca_accuracy((1.0, 2.0, 3.0), trials=12)
    with capsys.disabled():
        print("\nFBCCA 9-class accuracy (synthetic, 3 µV SSVEP, 4 ch, 12 trials/target): "
              + ", ".join(f"{k:.0f} s={v:.1%}" for k, v in acc.items()))
    assert acc[2.0] >= 0.90
    assert acc[3.0] >= acc[1.0]


def test_fbcca_pure_signal_is_perfect() -> None:
    t = np.arange(int(SRATE)) / SRATE
    rng = np.random.default_rng(0)
    for k, code in enumerate(CODES):
        x = np.sin(2 * np.pi * code.freq * t + code.phase)[:, None] + 0.2 * rng.standard_normal((t.size, 4))
        assert np.argmax(fbcca_scores(x, SRATE, CODES)) == k


# ----------------------------------------------------------------------- rule
def test_rule_requires_consecutive_winner() -> None:
    rule = DecisionRule(margin=1.15, consecutive=2)
    assert not rule.update({"a": 2.0, "b": 1.0}).accepted        # first time
    assert rule.update({"a": 2.0, "b": 1.0}).accepted            # 2nd in a row


def test_rule_winner_change_resets_streak() -> None:
    rule = DecisionRule()
    rule.update({"a": 2.0, "b": 1.0})
    assert not rule.update({"a": 1.0, "b": 2.0}).accepted
    assert rule.update({"a": 1.0, "b": 2.0}).accepted


def test_rule_margin() -> None:
    rule = DecisionRule(margin=1.15)
    rule.update({"a": 1.1, "b": 1.0})
    ev = rule.update({"a": 1.1, "b": 1.0})           # same winner, ratio 1.10 < 1.15
    assert ev.winner == "a" and not ev.accepted
    assert rule.update({"a": 1.15, "b": 1.0}).accepted  # ratio exactly at the margin


def test_rule_eligible_and_minimum() -> None:
    rule = DecisionRule()
    rule.update({"a": 3.0, "b": 1.0})
    assert not rule.update({"a": 3.0, "b": 1.0}, eligible=["b"]).accepted
    with pytest.raises(ValueError):
        rule.update({"a": 1.0})


def test_margin_confidence() -> None:
    assert margin_confidence(1.0) == 0.0
    assert margin_confidence(1.5) == pytest.approx(0.5)
    assert margin_confidence(3.0) == 1.0
    assert margin_confidence(math.inf) == 1.0


# ----------------------------------------------------------------------- session
T0 = 100.0  # stim_start time (LSL clock) in session tests


def _feed(session: SsvepSession, gen: SyntheticEeg, stimuli: list[Stimulus],
          t_from: float, t_to: float, chunk: int = 10) -> list:
    """Stream generated samples in [t_from, t_to) in chunks; return all decisions."""
    decisions = []
    n0, n1 = int(round(t_from * SRATE)), int(round(t_to * SRATE))
    for i in range(n0, n1, chunk):
        times = np.arange(i, min(i + chunk, n1)) / SRATE
        x = gen.generate(times, stimuli)[:, PICKS]
        decisions += session.push(x, times)
    return decisions


def _session(**kw: object) -> SsvepSession:
    s = SsvepSession(SRATE, len(PICKS), **kw)  # type: ignore[arg-type]
    s.set_targets(TARGETS)
    return s


def _clean_gen(seed: int = 0) -> SyntheticEeg:
    return SyntheticEeg(LABELS, SRATE, seed=seed, ssvep_uv=6.0, alpha_uv=1.0, pink_uv=4.0)


def test_session_selects_looked_at_target() -> None:
    session, gen = _session(), _clean_gen()
    stim = [Stimulus(T0, CODES[3], T0 + 4.0)]
    _feed(session, gen, stim, T0 - 2.0, T0)
    session.on_marker("stim_start", {"targets": ["crystal_1", "crystal_3", "crystal_5"],
                                     "window_s": 4.0}, T0)
    decisions = _feed(session, gen, stim, T0, T0 + 4.0)
    assert len(decisions) == 1
    d = decisions[0]
    assert d.target == "crystal_3" and 0.0 <= d.confidence <= 1.0
    # Earliest possible: >= 1.0 s data from t0 + 0.14 -> eval at t0+1.25, 2nd at t0+1.5.
    assert d.t == pytest.approx(T0 + 1.5)
    assert d.data_s >= 1.0
    assert session.window is None  # one selection per window


def test_session_minimum_data() -> None:
    session, gen = _session(), _clean_gen()
    stim = [Stimulus(T0, CODES[0], T0 + 4.0)]
    _feed(session, gen, stim, T0 - 1.0, T0)
    session.on_marker("stim_start", {"targets": ["crystal_0", "crystal_4"]}, T0)
    # Until t0+1.25 s (first 0.25 s step with >= 1.0 s after t0+0.14 s) nothing is scored.
    assert _feed(session, gen, stim, T0, T0 + 1.2) == []
    assert session.last_scores == {}
    _feed(session, gen, stim, T0 + 1.2, T0 + 1.3)
    # first eval at t0+1.25: window targets + all other known codes + null decoys are scored
    assert {"crystal_0", "crystal_4"} <= set(session.last_scores)
    assert set(session.last_scores) == {t["id"] for t in TARGETS} | set(session.null_codes)


def test_session_display_latency_offsets_data_window() -> None:
    latency = 0.3
    session, gen = _session(display_latency_s=latency), _clean_gen(1)
    # The screen shows the flicker `latency` after the marker time.
    stim = [Stimulus(T0 + latency, CODES[5], T0 + latency + 4.0)]
    _feed(session, gen, stim, T0 - 1.0, T0)
    session.on_marker("stim_start", {"targets": ["crystal_5", "crystal_6"]}, T0)
    assert session.data_start == pytest.approx(T0 + latency + 0.14)
    assert _feed(session, gen, stim, T0, T0 + 1.4) == []
    assert session.last_scores == {}  # 1.4 - 0.44 < 1.0 s
    decisions = _feed(session, gen, stim, T0 + 1.4, T0 + 4.0)
    assert [d.target for d in decisions] == ["crystal_5"]
    assert decisions[0].t == pytest.approx(T0 + 1.75)


def test_session_no_decision_after_stim_end_or_without_window() -> None:
    session, gen = _session(), _clean_gen(2)
    stim = [Stimulus(T0, CODES[2], T0 + 4.0)]
    assert _feed(session, gen, stim, T0 - 1.0, T0 + 2.0) == []  # no stim_start seen
    session.on_marker("stim_start", {"targets": ["crystal_2", "crystal_7"]}, T0 + 2.0)
    session.on_marker("stim_end", {"reason": "cancelled"}, T0 + 2.5)
    assert _feed(session, gen, stim, T0 + 2.0, T0 + 6.0) == []


def test_session_window_expires() -> None:
    session = _session(margin=100.0)  # never satisfied
    gen = _clean_gen(3)
    stim = [Stimulus(T0, CODES[2], T0 + 2.0)]
    _feed(session, gen, stim, T0 - 1.0, T0)
    session.on_marker("stim_start", {"targets": ["crystal_2", "crystal_7"], "window_s": 2.0}, T0)
    assert _feed(session, gen, stim, T0, T0 + 3.0) == []
    assert session.window is None


def test_session_single_target_uses_other_codes_as_rivals() -> None:
    session, gen = _session(), _clean_gen(4)
    stim = [Stimulus(T0, CODES[7], T0 + 4.0)]
    _feed(session, gen, stim, T0 - 1.0, T0)
    session.on_marker("stim_start", {"targets": ["crystal_7"]}, T0)
    decisions = _feed(session, gen, stim, T0, T0 + 4.0)
    assert [d.target for d in decisions] == ["crystal_7"]
    assert len(decisions[0].scores) == len(TARGETS) + len(session.null_codes)


def test_session_ignores_unknown_targets() -> None:
    session = _session()
    session.on_marker("stim_start", {"targets": ["nope", "also_nope"]}, T0)
    assert session.window is None


def test_session_rarely_selects_when_user_looks_at_no_target() -> None:
    """Null decoys + all known codes compete: no-look windows must rarely produce a selection
    (was 100 % before the decoys), while looked-at windows still select correctly."""
    false_sel = true_ok = 0
    n = 16
    for k in range(n):
        ids = [f"crystal_{(k + j) % 9}" for j in range(3)]
        for look in (False, True):
            session = _session()
            gen = SyntheticEeg(LABELS, SRATE, seed=500 + k)
            stim = [Stimulus(T0, CODES[k % 9], T0 + 4.0)] if look else []
            _feed(session, gen, stim, T0 - 2.0, T0)
            session.on_marker("stim_start", {"targets": ids, "window_s": 4.0}, T0)
            d = _feed(session, gen, stim, T0, T0 + 4.0)
            if look:
                true_ok += bool(d) and d[0].target == ids[0]
            else:
                false_sel += bool(d)
    assert false_sel <= 2, f"{false_sel}/{n} false selections"
    assert true_ok >= n - 1, f"{true_ok}/{n} correct selections"


def test_null_codes_never_selectable_and_skip_real_frequencies() -> None:
    s = _session(null_freqs=(8.25, 9.0, 20.0))
    assert set(s.null_codes) == {"_null_8.25", "_null_20"}  # 9.0 collides with crystal_1
