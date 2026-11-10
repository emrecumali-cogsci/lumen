#!/usr/bin/env python3
"""Lumen trailer soundtrack — fully procedural (numpy/scipy).

Renders three independent arrangements that follow docs/TRAILER.md:
    lumen_60.wav  (60.000 s)   lumen_30.wav (30.000 s)   lumen_15.wav (15.000 s)
48 kHz / 24-bit / stereo, ~-16 LUFS integrated, true peak <= -1 dBTP.

Every arrangement is described as a list of segments (cut time -> source time).
Continuous layers (drone, air, swells) read their parameters through the
source-time mapping; discrete things (chords, bells, pulse notes, SFX events)
are generated in source time and re-timed into the cut, so cutdowns are
re-arranged rather than spliced.

Usage:  python3 make_audio.py            (render + verify + spectrogram + mp3)
        python3 make_audio.py --no-verify
"""
import json
import os
import subprocess
import sys

import numpy as np
from scipy import signal
from scipy.interpolate import CubicSpline
from scipy.ndimage import minimum_filter1d

SR = 48000
HERE = os.path.dirname(os.path.abspath(__file__))
EVENTS_JSON = os.path.normpath(os.path.join(HERE, "..", "render", "events.json"))

# --------------------------------------------------------------------------
# Contract (docs/TRAILER.md) — source (60 s) timeline
# --------------------------------------------------------------------------
CONTRACT = {
    "ignite": (0.0, 3.5),
    "blink": 17.0,
    "windows": [22.0, 29.0],
    "selects": [25.5, 31.5],
    "select_idx": [0, 1],        # W1 -> A (1st target), W2 -> E (2nd target)
    "hit": 55.3,
    "silence": 59.5,
}

VERSIONS = {
    60: dict(dur=60.0, segs=[(0.0, 60.0, 0.0)], fade=(57.4, 59.5)),
    30: dict(dur=30.0, segs=[(0.0, 8.0, 4.0), (8.0, 12.0, 16.0), (12.0, 22.0, 22.0),
                             (22.0, 26.0, 46.0), (26.0, 30.0, 55.0)], fade=(28.1, 29.88)),
    15: dict(dur=15.0, segs=[(0.0, 4.0, 8.0), (4.0, 9.0, 22.0), (9.0, 12.0, 47.0),
                             (12.0, 15.0, 55.0)], fade=(13.5, 14.88)),
}

TARGET_LUFS = -16.0
TP_CEIL_DB = -1.3   # a little margin under -1 dBTP


def load_events():
    """Use the video renderer's events.json if present (adapt to real times)."""
    ev = dict(CONTRACT)
    ev["windows"] = list(ev["windows"]); ev["selects"] = list(ev["selects"])
    ev["select_idx"] = list(ev["select_idx"])
    notes = []
    if not os.path.exists(EVENTS_JSON):
        return ev, ["events.json not found -> contract times used"]
    try:
        data = json.load(open(EVENTS_JSON))
        es = data.get("events", [])
        bl = [e["t"] for e in es if e.get("type") == "blink"]
        wi = [e for e in es if e.get("type") == "window"]
        se = [e for e in es if e.get("type") == "select"]
        if bl:
            ev["blink"] = float(bl[0])
        if len(wi) >= 2:
            ev["windows"] = [float(w["t"]) for w in wi[:2]]
        if len(se) >= 2:
            ev["selects"] = [float(s["t"]) for s in se[:2]]
            for i in range(2):
                tg = wi[i].get("targets", []) if i < len(wi) else []
                if se[i].get("target") in tg:
                    ev["select_idx"][i] = tg.index(se[i]["target"])
        for k in ("blink",):
            if abs(ev[k] - CONTRACT[k]) > 1 / 30:
                notes.append(f"{k}: events.json {ev[k]} != contract {CONTRACT[k]} (using events.json)")
        for k in ("windows", "selects"):
            for a, b in zip(ev[k], CONTRACT[k]):
                if abs(a - b) > 1 / 30:
                    notes.append(f"{k}: events.json {a} != contract {b} (using events.json)")
        if not notes:
            notes.append("events.json matches contract")
    except Exception as exc:  # malformed file -> contract
        notes.append(f"events.json unreadable ({exc}) -> contract times used")
        ev = dict(CONTRACT)
    return ev, notes


# --------------------------------------------------------------------------
# Harmony — D major / lydian colour, slow changes on section boundaries
# --------------------------------------------------------------------------
NOTE = {"C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5, "F#": 6, "G": 7,
        "G#": 8, "A": 9, "A#": 10, "B": 11}


def hz(name):
    n, o = name[:-1], int(name[-1])
    return 440.0 * 2 ** ((NOTE[n] + 12 * (o + 1) - 69) / 12)


def H(*names):
    return [hz(n) for n in names]


# (src start, name, pad voicing, bell/arp tones)
CHORDS = [
    (0.0,  "D5",       H("D3", "A3"),                         H("A5", "D6")),
    (6.0,  "Dmaj9",    H("D3", "A3", "E4", "F#4", "A4"),      H("F#5", "A5", "E6", "D6")),
    (16.0, "G6/9/D",   H("G2", "D3", "B3", "E4", "F#4", "A4"), H("B5", "D6", "F#6", "A5")),
    (21.0, "Bm9",      H("B2", "F#3", "D4", "A4", "C#5"),     H("F#5", "A5", "C#6", "D6")),
    (29.0, "Gmaj7#11", H("G2", "D3", "B3", "F#4", "C#5"),     H("B5", "D6", "F#6", "C#6")),
    (36.0, "Asus2",    H("A2", "E3", "B3", "E4", "A4"),       H("E5", "A5", "B5", "E6")),
    (41.0, "D/F#",     H("F#2", "A3", "D4", "E4", "A4"),      H("F#5", "A5", "D6", "E6")),
    (46.0, "Gadd9",    H("G2", "D3", "A3", "B3", "D4", "A4"),  H("B5", "D6", "A6", "G6")),
    (50.0, "Em9",      H("E2", "B2", "G3", "D4", "F#4", "B4"), H("B5", "D6", "F#6", "G6")),
    (53.0, "Asus4",    H("A2", "E3", "A3", "D4", "E4", "B4"),  H("A5", "D6", "E6", "B6")),
    (55.0, "-",        [], []),
]
PULSE_T0, PULSE_PER = 36.0, 60.0 / 84.0 / 2.0     # eighth notes at 84 bpm

# crystal tones of the two windows (consonant with the chord underneath)
WIN_TONES = [H("F#5", "A5", "C#6"), H("B5", "D6", "F#6")]


def chord_at(s):
    c = CHORDS[0]
    for ch in CHORDS:
        if ch[0] <= s + 1e-9:
            c = ch
    return c


# --------------------------------------------------------------------------
# Parameter curves (source time), smoothstep interpolated
# --------------------------------------------------------------------------
PARAMS = {
    "drone":  [(0, 0), (2.8, 1.0), (16, 1.0), (21, 0.85), (46, 0.85), (54.9, 1.0)],
    "pad":    [(0, 0.0), (1.5, 0.22), (6, 0.32), (14, 0.72), (21, 0.78), (36, 0.82),
               (46, 0.85), (54.9, 2.1)],
    "cutoff": [(0, 320), (6, 420), (14, 1500), (21, 1700), (36, 1900), (46, 2000),
               (54.9, 4400)],
    "air":    [(0, 0.35), (6, 0.45), (14, 1.0), (46, 1.0), (54.9, 1.5)],
    "pulse":  [(0, 0), (36, 0), (38, 1.0), (46, 1.0), (54.9, 1.35)],
    "cresc":  [(0, 0), (46, 0), (54.9, 1.0)],
    "duck":   [(0, 1), (54.97, 1), (55.12, 0), (60, 0)],
}


def curve(points, s):
    xs = np.array([p[0] for p in points], float)
    ys = np.array([p[1] for p in points], float)
    s = np.clip(s, xs[0], xs[-1])
    i = np.clip(np.searchsorted(xs, s, side="right") - 1, 0, len(xs) - 2)
    u = (s - xs[i]) / (xs[i + 1] - xs[i])
    u = u * u * (3 - 2 * u)
    return ys[i] + (ys[i + 1] - ys[i]) * u


# --------------------------------------------------------------------------
# DSP helpers
# --------------------------------------------------------------------------
def ramp(n):
    """raised-cosine 0->1 of n samples"""
    if n <= 0:
        return np.ones(0)
    return 0.5 - 0.5 * np.cos(np.pi * np.arange(n) / n)


def slow_noise(n, rate, rng):
    npts = max(4, int(n / SR * rate) + 4)
    pts = rng.standard_normal(npts)
    x = np.linspace(0, npts - 3, n)
    return CubicSpline(np.arange(npts), pts)(x)


def pan_gains(p):
    th = (np.clip(p, -1, 1) + 1) * np.pi / 4
    return np.cos(th), np.sin(th)


def add(buf, t0, x, pan=0.0):
    """mix mono (pan) or stereo (2,n) array into stereo buffer at time t0"""
    st = int(round(t0 * SR))
    if x.ndim == 1:
        gl, gr = pan_gains(pan)
        x = np.vstack([x * gl, x * gr])
    n = x.shape[1]
    a, b = max(0, st), min(buf.shape[1], st + n)
    if b > a:
        buf[:, a:b] += x[:, a - st:b - st]


def stft_shape(x, maskfn, nper=1024, hop=256):
    """time-varying spectral shaping of x (mono) with mask(f[:,None], t[None,:])"""
    f, t, Z = signal.stft(x, SR, nperseg=nper, noverlap=nper - hop)
    Z *= maskfn(f[:, None], t[None, :])
    _, y = signal.istft(Z, SR, nperseg=nper, noverlap=nper - hop)
    return y[:len(x)]


def env_ar(n, a, r_start, r, a_shape="cos"):
    """attack a (s) from 0, release of r (s) beginning at r_start (s)"""
    e = np.ones(n)
    na = min(n, max(1, int(a * SR)))
    e[:na] = ramp(na)
    rs = int(r_start * SR)
    nr = max(1, int(r * SR))
    if rs < n:
        seg = 1 - ramp(nr)
        m = min(n - rs, nr)
        e[rs:rs + m] *= seg[:m]
        e[rs + m:] = 0
    return e


def butter(x, kind, fc, order=2):
    sos = signal.butter(order, fc, kind, fs=SR, output="sos")
    return signal.sosfilt(sos, x, axis=-1)


# --------------------------------------------------------------------------
# Instruments
# --------------------------------------------------------------------------
def saw_additive(f0, n, cutoff, rng, cents=0.0, drift=3.0, maxk=28, fmax=14000):
    """band-limited saw (random partial phases) through a moving 2-pole lowpass"""
    dr = slow_noise(n, 0.18, rng) * drift + cents
    f = f0 * 2 ** (dr / 1200)
    ph = 2 * np.pi * np.cumsum(f) / SR + rng.uniform(0, 2 * np.pi)
    out = np.zeros(n)
    K = int(min(maxk, fmax / f0))
    cmax = np.max(cutoff)
    for k in range(1, K + 1):
        if k * f0 > 4 * cmax:
            break
        g = (1.0 / k) / np.sqrt(1 + (k * f0 / cutoff) ** 4)
        out += g * np.sin(k * ph + rng.uniform(0, 2 * np.pi))
    return out


def pad_note(f0, n, cutoff, rng, width=0.7, voices=3, spread=7.0):
    """detuned stereo pad voice stack with slow amplitude breathing"""
    L = np.zeros(n); R = np.zeros(n)
    for v in range(voices):
        c = (v - (voices - 1) / 2) * spread * 2 / max(1, voices - 1)
        x = saw_additive(f0, n, cutoff, rng, cents=c)
        x *= 1 + 0.18 * np.tanh(slow_noise(n, 0.25, rng))
        p = (v - (voices - 1) / 2) / max(1, (voices - 1) / 2) * width
        gl, gr = pan_gains(p)
        L += x * gl; R += x * gr
    return np.vstack([L, R]) / voices


GLASS = ([1.0, 2.0, 3.003, 4.17, 5.43], [1.0, 0.32, 0.12, 0.06, 0.03],
         [1.0, 0.55, 0.33, 0.2, 0.12])


def glass(f0, dur, rng, amp=1.0, bright=1.0, attack=0.004, strike=0.0):
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    if strike > 0:   # short bright 'ting' so the onset reads as the loudest moment
        for r, a in ((2.0, 1.0), (3.003, 0.7), (4.17, 0.5)):
            if f0 * r < 15000:
                out += strike * a * np.exp(-t / 0.035) * np.sin(2 * np.pi * f0 * r * t + rng.uniform(0, 6.3))
    for r, a, d in zip(*GLASS):
        f = f0 * r
        if f > 16000:
            continue
        tau = dur * d / 4.0
        aa = a * (bright if r > 1 else 1.0)
        det = 1 + rng.uniform(0.0006, 0.0018)      # slow beating = shimmer
        out += aa * np.exp(-t / tau) * 0.5 * (np.sin(2 * np.pi * f * t + rng.uniform(0, 6.3))
                                              + np.sin(2 * np.pi * f * det * t + rng.uniform(0, 6.3)))
    e = np.ones(n)
    na = max(8, int(attack * SR))
    e[:na] = ramp(na)
    e[-int(0.05 * SR):] *= 1 - ramp(int(0.05 * SR))
    return out * e * amp


def pluck(f0, rng, amp=1.0, dur=0.9):
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = (np.sin(2 * np.pi * f0 * t) * np.exp(-t / 0.32)
         + 0.35 * np.sin(2 * np.pi * 2 * f0 * t + 0.4) * np.exp(-t / 0.16)
         + 0.12 * np.sin(2 * np.pi * 3 * f0 * t + 1.1) * np.exp(-t / 0.08))
    e = np.ones(n); na = int(0.007 * SR); e[:na] = ramp(na)
    e[-int(0.08 * SR):] *= 1 - ramp(int(0.08 * SR))
    return x * e * amp


# --------------------------------------------------------------------------
# Reverb: synthetic IR (frequency-dependent decay, decorrelated stereo)
# --------------------------------------------------------------------------
def make_ir(rt_lo, rt_mid, rt_hi, length, predelay, seed):
    rng = np.random.default_rng(seed)
    n = int(length * SR)
    irs = []
    for ch in range(2):
        noise = rng.standard_normal(n)
        def mask(f, t):
            lf = np.log10(np.maximum(f, 20))
            rt = np.interp(lf, [np.log10(150), 3.0, np.log10(9000)], [rt_lo, rt_mid, rt_hi])
            return 10 ** (-3 * t / rt) * (1 / np.sqrt(1 + (f / 11000) ** 4))
        ir = stft_shape(noise, mask, nper=2048, hop=512)
        t = np.arange(n) / SR
        ir *= 1 - np.exp(-t / 0.025)                  # soft build-up
        ir[-int(0.2 * SR):] *= 1 - ramp(int(0.2 * SR))
        # sparse early reflections
        er = np.zeros(n)
        for _ in range(14):
            k = int(rng.uniform(0.006, 0.075) * SR)
            er[k] += rng.uniform(-1, 1) * 0.9 * (1 - k / (0.09 * SR))
        ir = ir / np.sqrt(np.sum(ir ** 2)) + er * 0.15 / max(1e-9, np.sqrt(np.sum(er ** 2)))
        ir = np.concatenate([np.zeros(int(predelay * SR)), ir])
        irs.append(ir)
    return np.vstack(irs)


def reverb(x, ir, cross=0.25):
    L = x[0] + cross * x[1]
    R = x[1] + cross * x[0]
    n = x.shape[1]
    wl = signal.oaconvolve(L, ir[0])[:n]
    wr = signal.oaconvolve(R, ir[1])[:n]
    return np.vstack([wl, wr])


# --------------------------------------------------------------------------
# Arrangement render
# --------------------------------------------------------------------------
class Timeline:
    def __init__(self, spec, ev):
        self.dur = spec["dur"]
        self.segs = spec["segs"]
        self.fade = spec["fade"]
        self.n = int(round(self.dur * SR))
        self.ev = ev
        t = np.arange(self.n) / SR
        self.t = t
        src = np.zeros(self.n)
        for c0, c1, s0 in self.segs:
            m = (t >= c0) & (t < c1 + 1e-12)
            src[m] = s0 + t[m] - c0
        self.src = src

    def map(self, s):
        """source time -> cut time (or None) and the segment end in cut time"""
        for c0, c1, s0 in self.segs:
            if s0 - 1e-9 <= s < s0 + (c1 - c0) - 1e-9:
                return c0 + s - s0, c1
        return None, None

    def param(self, name, smooth=0.22):
        p = curve(PARAMS[name], self.src)
        if len(self.segs) > 1 and smooth:
            w = int(smooth * SR) | 1
            pad = np.pad(p, (w // 2, w // 2), mode="edge")
            c = np.cumsum(np.insert(pad, 0, 0))
            p = (c[w:] - c[:-w]) / w
        return p

    def src_items(self, items):
        """items: list of (src_time, payload) -> list of (cut_time, seg_end, src_time, payload)"""
        out = []
        for s, pl in items:
            ct, ce = self.map(s)
            if ct is not None:
                out.append((ct, ce, s, pl))
        return out


def render(version, ev, seed=7, stems=None):
    spec = VERSIONS[version]
    tl = Timeline(spec, ev)
    n = tl.n
    rng = np.random.default_rng(seed)
    music = np.zeros((2, n))     # -> hall reverb, ducked at the end
    music_send = np.zeros((2, n))
    sfx = np.zeros((2, n))       # -> hall reverb, not ducked
    sfx_send = np.zeros((2, n))
    hit = np.zeros((2, n))       # -> long reverb
    hit_send = np.zeros((2, n))

    P = {k: tl.param(k) for k in PARAMS}
    first_src = tl.segs[0][2]

    # ---------------- drone: D1 + D2 (+A2 whisper), continuous -------------
    drone = np.zeros((2, n))
    for f, a, cut in ((hz("D1"), 0.55, 180.0), (hz("D2"), 0.40, 260.0), (hz("A2"), 0.10, 400.0)):
        for v, (c, p) in enumerate(((-4, -0.5), (4, 0.5))):
            x = saw_additive(f, n, np.full(n, cut), rng, cents=c * 0.3, drift=0.6, maxk=10)
            gl, gr = pan_gains(p)
            drone[0] += x * gl * a; drone[1] += x * gr * a
    drone += np.vstack([np.sin(2 * np.pi * hz("D1") * tl.t)] * 2) * 0.35
    drone *= P["drone"] * 0.065
    if first_src > 0:
        drone[:, :int(0.6 * SR)] *= ramp(int(0.6 * SR))
    music += drone
    music_send += drone * 0.25

    if stems is not None: stems['ck0'] = (music.copy(), sfx.copy())
    # ---------------- pad chords ------------------------------------------
    spans = []
    for si, (c0, c1, s0) in enumerate(tl.segs):
        s1 = s0 + (c1 - c0)
        here = [ch for ch in CHORDS if s0 < ch[0] < s1 - 1e-9]
        act = chord_at(s0)
        entry = [(c0, act, si > 0 or s0 > 0)] + [(c0 + ch[0] - s0, ch, False) for ch in here]
        for j, (ct, ch, is_cut) in enumerate(entry):
            end = entry[j + 1][0] if j + 1 < len(entry) else c1
            spans.append((ct, end, ch, is_cut, j + 1 == len(entry)))
    for ct, end, ch, is_cut, last_in_seg in spans:
        notes = ch[2]
        if not notes:
            continue
        if is_cut:
            start, att = ct - (0.13 if ct > 0 else 0), (0.35 if ct > 0 else 0.5)
        elif ch[0] == 0.0:
            start, att = 0.3, 4.5
        else:
            start, att = ct - 0.45, 2.2
        start = max(0.0, start)
        rel_start = end - (0.13 if last_in_seg and end < tl.dur else 0.45)
        rel = 0.8 if last_in_seg else 3.0
        stop = min(tl.dur, rel_start + rel)
        a, b = int(start * SR), int(stop * SR)
        m = b - a
        cutoff = P["cutoff"][a:b]
        gain = P["pad"][a:b]
        # gentle forward pump in sections 5/6 (quarter notes, synced to pulse grid)
        sp = tl.src[a:b]
        ph = ((sp - PULSE_T0) / (2 * PULSE_PER)) % 1.0
        pump = 1 - 0.16 * P["pulse"][a:b] * (1 - np.exp(-ph / 0.03)) * np.exp(-ph * 5) * (sp >= PULSE_T0)
        x = np.zeros((2, m))
        for i, f in enumerate(notes):
            lvl = 1.0 if f > 140 else 0.75
            x += pad_note(f, m, cutoff * (1.0 if f > 140 else 0.7), rng) * lvl
        # crescendo layer: chord an octave up, softer + brighter
        cr = P["cresc"][a:b]
        if cr.max() > 0.01:
            for f in notes[-3:]:
                x += pad_note(f * 2, m, cutoff * 1.3, rng, width=0.95, voices=2) * 0.55 * cr
        e = env_ar(m, att, rel_start - start, rel)
        x *= e * gain * pump * (0.30 / np.sqrt(len(notes)))
        add(music, start, x)
        add(music_send, start, x * 0.55)

    if stems is not None: stems['ck1'] = (music.copy(), sfx.copy())
    # ---------------- air: filtered noise texture (continuous) ------------
    air = np.zeros((2, n))
    for ch in range(2):
        wn = rng.standard_normal(n)
        def mask(f, t):
            return (1 / np.sqrt(np.maximum(f, 30) / 1000)) * np.exp(-0.5 * (np.log2(np.maximum(f, 20) / 4200) / 1.1) ** 2)
        x = stft_shape(wn, mask, nper=2048, hop=512)
        x *= 0.55 + 0.45 * np.tanh(slow_noise(n, 0.12, rng))
        air[ch] = x
    air *= P["air"] * 0.040
    low_wind = np.zeros((2, n))
    for ch in range(2):
        wn = rng.standard_normal(n)
        x = stft_shape(wn, lambda f, t: np.exp(-0.5 * (np.log2(np.maximum(f, 20) / 420) / 0.9) ** 2))
        x *= 0.5 + 0.5 * np.tanh(slow_noise(n, 0.08, rng))
        low_wind[ch] = x
    low_wind *= 0.022 * (1 - 0.6 * np.clip((tl.src - 6) / 10, 0, 1))
    music += air + low_wind
    music_send += (air + low_wind) * 0.6

    if stems is not None: stems['ck2'] = (music.copy(), sfx.copy())
    # ---------------- crescendo noise swell into the logo ------------------
    cr = P["cresc"]
    if cr.max() > 0.01:
        sw = np.zeros((2, n))
        for ch in range(2):
            wn = rng.standard_normal(n)
            # centre frequency rises with source time 46 -> 55
            def mask(f, t, _src=tl.src):
                idx = np.clip((t * SR).astype(int), 0, n - 1)
                fc = 500 * 2 ** (3.4 * np.clip((_src[idx] - 46) / 9, 0, 1))
                return np.exp(-0.5 * (np.log2(np.maximum(f, 20) / fc) / 0.8) ** 2)
            sw[ch] = stft_shape(wn, mask, nper=2048, hop=512)
        sw *= 0.018 * cr ** 2.2
        music += sw
        music_send += sw * 0.7

    if stems is not None: stems['ck3'] = (music.copy(), sfx.copy())
    # ---------------- random crystal bells (source time) ------------------
    dens = [(6, 0.18), (16, 0.26), (21, 0.12), (36, 0.32), (46, 0.45), (54.3, 0.0)]
    bells, s = [], 6.0
    brng = np.random.default_rng(1234)
    while s < 54.3:
        d = [v for t0, v in dens if t0 <= s][-1]
        s += brng.exponential(1 / d) if d > 0 else 1.0
        in_win = any(w - 0.5 < s < sel + 1.5 for w, sel in zip(ev["windows"], ev["selects"]))
        near = abs(s - ev["blink"]) < 1.0 or s >= 54.3
        if not in_win and not near:
            bells.append((s, (brng.integers(0, 4), brng.uniform(-0.7, 0.7), brng.uniform(0.6, 1.0))))
    for ct, ce, s, (k, p, v) in tl.src_items(bells):
        f = chord_at(s)[3][k]
        g = glass(f, 3.2, rng, amp=0.045 * v, bright=0.7)
        add(music, ct, g, p)
        add(music_send, ct, g * 1.6, p)

    if stems is not None: stems['ck4'] = (music.copy(), sfx.copy())
    # ---------------- forward pulse (sections 5/6) ------------------------
    pattern = [0, 2, 1, 3, 2, 4, 3, 1]
    pulses = []
    k = 0
    while PULSE_T0 + k * PULSE_PER < 54.95:
        pulses.append((PULSE_T0 + k * PULSE_PER, k)); k += 1
    for ct, ce, s, k in tl.src_items(pulses):
        pa = curve(PARAMS["pulse"], np.array([s]))[0]
        if pa < 0.02:
            continue
        notes = sorted(chord_at(s)[2])
        tones = [f for f in notes if f > 140] or notes
        f = tones[pattern[k % 8] % len(tones)]
        while f > 520:
            f /= 2
        acc = 1.0 if k % 2 == 0 else 0.7
        g = pluck(f * 2 if k % 8 == 6 else f, rng, amp=0.11 * pa * acc)
        add(music, ct, g, 0.35 * np.sin(k * 0.9))
        add(music_send, ct, g * 0.8, 0.35 * np.sin(k * 0.9))

    if stems is not None: stems['ck5'] = (music.copy(), sfx.copy())
    # ---------------- SFX: ignition breath (0-3.5) ------------------------
    if tl.map(0.0)[0] is not None:
        dur = 6.0
        m = int(dur * SR)
        for ch in range(2):
            wn = rng.standard_normal(m)
            def mask(f, t):
                fc = 380 * 2 ** (1.9 * np.clip(t / 3.5, 0, 1))
                g = np.exp(-0.5 * (np.log2(np.maximum(f, 20) / fc) / 0.7) ** 2)
                g += 0.5 * np.exp(-0.5 * (np.log2(np.maximum(f, 20) / (fc * 2.6)) / 0.5) ** 2)
                return g
            x = stft_shape(wn, mask)
            tt = np.arange(m) / SR
            inh = np.clip((tt - 0.4) / 3.0, 0, 1) ** 2.2          # inhale to 3.4
            exh = np.exp(-np.clip(tt - 3.45, 0, None) / 0.55)
            e = np.where(tt < 3.45, inh, exh)
            x *= e * (1 + 0.15 * np.sin(2 * np.pi * 0.7 * tt + ch))
            x[-int(0.1 * SR):] *= 1 - ramp(int(0.1 * SR))
            sfx[ch, :m] += x * 0.07
            sfx_send[ch, :m] += x * 0.07
        # warm bloom as the wisp ignites at 3.5
        bloom = np.zeros((2, int(6.5 * SR)))
        mb = bloom.shape[1]
        for f, a in ((hz("D4"), 1.0), (hz("A4"), 0.7), (hz("D5"), 0.35)):
            bloom += pad_note(f, mb, np.full(mb, 1200.0), rng, voices=2) * a
        bloom *= env_ar(mb, 0.35, 0.6, 5.5) * np.exp(-np.arange(mb) / SR / 3.5) * 0.06
        add(sfx, 3.4, bloom)
        add(sfx_send, 3.4, bloom * 1.2)
        gl = glass(hz("A5"), 4.0, rng, amp=0.05, bright=0.6)
        add(sfx, 3.5, gl, -0.2); add(sfx_send, 3.5, gl * 1.5, -0.2)

    if stems is not None: stems['ck6'] = (music.copy(), sfx.copy())
    # ---------------- SFX: blink whoosh + shimmer -------------------------
    ct, ce = tl.map(ev["blink"])
    if ct is not None:
        pre, post = 0.45, 1.6
        m = int((pre + post) * SR)
        tt = np.arange(m) / SR - pre
        wh = np.zeros((2, m))
        for ch in range(2):
            wn = rng.standard_normal(m)
            def mask(f, t):
                tc = t - pre
                fc = np.where(tc < 0, 350 * 2 ** (3.4 * (1 + tc / pre)), 3700 * 2 ** (-1.2 * np.clip(tc / post, 0, 1)))
                return np.exp(-0.5 * (np.log2(np.maximum(f, 20) / fc) / 0.9) ** 2)
            wh[ch] = stft_shape(wn, mask, nper=512, hop=128)
        e = np.where(tt < 0, 0.6 * np.exp(tt / 0.07), 0.7 * np.exp(-tt / 0.15) + 0.3 * np.exp(-tt / 0.6))
        e[:int(0.03 * SR)] *= ramp(int(0.03 * SR))
        e[-int(0.1 * SR):] *= 1 - ramp(int(0.1 * SR))
        panL = 0.5 + 0.5 * np.tanh(tt / 0.25)        # ring expands left -> right/wide
        wh[0] *= e * (1.1 - 0.4 * panL); wh[1] *= e * (0.7 + 0.4 * panL)
        wh *= 0.30
        add(sfx, ct - pre, wh)
        add(sfx_send, ct - pre, wh * 0.35)
        tones = chord_at(ev["blink"])[3]
        for i, f in enumerate(sorted(tones)):
            g = glass(f, 2.6, rng, amp=0.20 * (0.8 ** i), bright=1.0, attack=0.005,
                      strike=2.0 if i == 0 else 0.0)
            add(sfx, ct + i * 0.022, g, -0.6 + 0.4 * i)
            add(sfx_send, ct + i * 0.022, g * 0.8, -0.6 + 0.4 * i)
        # soft low body under the shimmer
        lb = pluck(hz("D3"), rng, amp=0.22, dur=1.4)
        add(sfx, ct, lb, 0.0)

    if stems is not None: stems['ck7'] = (music.copy(), sfx.copy())
    # ---------------- SFX: window crystal shimmer + select chimes ---------
    for wi, (w, sel) in enumerate(zip(ev["windows"], ev["selects"])):
        ct, ce = tl.map(w)
        if ct is None:
            continue
        tones = WIN_TONES[wi]
        sct, _ = tl.map(sel)
        end = sct if (sct is not None and sct <= ce) else ce
        L = end - ct + 1.2
        m = int(L * SR)
        tt = np.arange(m) / SR
        layer = np.zeros((2, m))
        rates = [0.7, 1.1, 1.5]                   # <= 2 Hz, like the visual glow
        for j, f in enumerate(tones):
            x = (np.sin(2 * np.pi * f * tt) + np.sin(2 * np.pi * f * 1.0011 * tt + 1.0)
                 + 0.25 * np.sin(2 * np.pi * 2 * f * tt + 0.3)) / 2.25
            x *= 0.55 + 0.45 * np.sin(2 * np.pi * rates[j] * tt + j * 2.1)
            gl, gr = pan_gains(-0.6 + 0.6 * j)
            layer[0] += x * gl; layer[1] += x * gr
        # sparse irregular grains (Poisson, not periodic)
        grng = np.random.default_rng(99 + wi)
        g_t = 0.25
        while g_t < end - ct - 0.45:
            f = tones[grng.integers(0, 3)] * (2 if grng.random() < 0.35 else 1)
            gg = glass(f, 0.9, rng, amp=0.35 * grng.uniform(0.4, 1.0), bright=0.8, attack=0.006)
            st = int(g_t * SR); k2 = min(m - st, gg.size)
            gl, gr = pan_gains(grng.uniform(-0.8, 0.8))
            layer[0, st:st + k2] += gg[:k2] * gl; layer[1, st:st + k2] += gg[:k2] * gr
            g_t += grng.exponential(1 / 4.0)
        # envelope: fade in, slight rise toward the select, fade out at select
        win_len = end - ct
        e = np.clip(tt / 0.9, 0, 1)
        e = e * e * (3 - 2 * e)
        e *= 0.75 + 0.35 * np.clip(tt / max(win_len, 0.1), 0, 1)
        fo = (tt >= win_len)
        e[fo] *= np.exp(-(tt[fo] - win_len) / 0.25)
        e[-int(0.15 * SR):] *= 1 - ramp(int(0.15 * SR))
        layer *= e * 0.065
        layer = butter(layer, "highpass", 500)
        add(sfx, ct, layer)
        add(sfx_send, ct, layer * 1.5)

        if sct is None or sct > ce:
            continue
        # awakening chime: selected crystal's tone + fifth + octaves, strummed
        base = tones[ev["select_idx"][wi]]
        strum = [base, base * 1.5, base * 2, base * 3]
        for i, f in enumerate(strum):
            g = glass(f, 4.5 - i * 0.6, rng, amp=0.30 * (0.7 ** i), bright=0.9, attack=0.005,
                      strike=1.2 if i == 0 else 0.0)
            p = (-0.3, 0.25, -0.1, 0.4)[i]
            add(sfx, sct + i * 0.018, g, p)
            add(sfx_send, sct + i * 0.018, g * 0.8, p)
        # swell/bloom: soft pad of the tone two octaves down + fifth
        mb = int(4.5 * SR)
        bl = pad_note(base / 2, mb, np.full(mb, 2500.0), rng, voices=3, width=0.9) * 1.0
        bl += pad_note(base * 0.75, mb, np.full(mb, 2500.0), rng, voices=2, width=0.9) * 0.6
        tb = np.arange(mb) / SR
        bl *= (1 - np.exp(-tb / 0.35)) * np.exp(-tb / 1.6) * 0.22
        bl[:, -int(0.1 * SR):] *= 1 - ramp(int(0.1 * SR))
        add(sfx, sct, bl)
        add(sfx_send, sct, bl * 1.0)
        # warm low body for weight
        add(sfx, sct, pluck(chord_at(sel)[2][0] * 2, rng, amp=0.25, dur=1.6), 0.0)

    if stems is not None: stems['ck8'] = (music.copy(), sfx.copy())
    # ---------------- logo hit --------------------------------------------
    ct, _ = tl.map(ev["hit"])
    if ct is not None:
        tail = min(6.0, tl.dur - ct)
        m = int(tail * SR)
        tt = np.arange(m) / SR
        # sub boom with slight pitch settle, soft-saturated for harmonics
        f = hz("D1") * (1 + 0.5 * np.exp(-tt / 0.05))
        sub = np.tanh(1.6 * np.sin(2 * np.pi * np.cumsum(f) / SR)) / np.tanh(1.6)
        sub *= np.exp(-tt / 1.6) * 0.42
        sub[:int(0.004 * SR)] *= ramp(int(0.004 * SR))
        x = np.vstack([sub, sub])
        # warm Dadd9 chord with closing brightness
        cut = 3500 * np.exp(-tt / 0.9) + 450
        for fn, a in (("D2", 1.0), ("A2", 0.8), ("D3", 0.8), ("F#3", 0.55), ("A3", 0.55),
                      ("E4", 0.35), ("D4", 0.4)):
            pn = pad_note(hz(fn), m, cut, rng, voices=3, width=0.9)
            x += pn * a * 0.11
        x[:, :] *= np.exp(-tt / 2.3)
        x[:, :int(0.006 * SR)] *= ramp(int(0.006 * SR))
        # soft noise thud
        th = butter(rng.standard_normal(m), "lowpass", 900) * np.exp(-tt / 0.07) * 0.10
        th[:int(0.003 * SR)] *= ramp(int(0.003 * SR))
        x += np.vstack([th, th])
        # glass sparkle on top
        for i, fn in enumerate(("D6", "A6", "F#6")):
            g = glass(hz(fn), min(4.5, tail), rng, amp=0.035, bright=0.7)
            gl, gr = pan_gains(-0.5 + 0.5 * i)
            k2 = min(m, g.size)
            x[0, :k2] += g[:k2] * gl; x[1, :k2] += g[:k2] * gr
        x *= 1.9
        add(hit, ct, x)
        add(hit_send, ct, x * 0.9)
        # short reverse "inhale" from the cut to black into the hit
        pr = 0.28
        mp = int(pr * SR)
        tp = np.arange(mp) / SR
        rv = butter(rng.standard_normal((2, mp)), "bandpass", [300, 5000])
        rv *= (np.exp((tp - pr) / 0.08) - np.exp(-pr / 0.08)) * 0.05
        rv[:, -int(0.008 * SR):] *= 1 - ramp(int(0.008 * SR))
        add(hit, ct - pr, rv)
        add(hit_send, ct - pr, rv)

    if stems is not None: stems['ck9'] = (music.copy(), sfx.copy())
    # ---------------- reverbs & bus --------------------------------------
    hall = make_ir(3.4, 3.0, 1.6, 5.5, 0.022, seed=11)
    longv = make_ir(6.5, 5.0, 2.6, 7.5, 0.030, seed=23)
    duck = P["duck"]
    # music cuts with the picture at 55.0; a little of its reverb tail survives
    mus = music * duck + reverb(music_send, hall) * 0.55 * (0.12 + 0.88 * duck)
    sf = sfx + reverb(sfx_send, hall) * 0.55
    ht = hit + reverb(hit_send, longv) * 0.85
    mix = mus + sf + ht
    if stems is not None:
        stems.update(drone=drone, music=mus, sfx=sf, hit=ht)

    # final fade / silence
    f0, f1 = spec["fade"]
    a, b = int(f0 * SR), int(f1 * SR)
    fade = np.ones(n)
    fade[a:b] = 1 - ramp(b - a)
    fade[b:] = 0
    fade[:int(0.01 * SR)] *= ramp(int(0.01 * SR))
    mix *= fade
    return master(mix, fade)


# --------------------------------------------------------------------------
# Master bus: DC/HPF, glue compression, loudness, true-peak limiter
# --------------------------------------------------------------------------
def k_weight(x):
    b1 = [1.53512485958697, -2.69169618940638, 1.19839281085285]
    a1 = [1.0, -1.69065929318241, 0.73248077421585]
    b2 = [1.0, -2.0, 1.0]
    a2 = [1.0, -1.99004745483398, 0.99007225036621]
    return signal.lfilter(b2, a2, signal.lfilter(b1, a1, x, axis=-1), axis=-1)


def lufs(x):
    y = k_weight(x)
    blk, hop = int(0.4 * SR), int(0.1 * SR)
    nb = 1 + (y.shape[1] - blk) // hop
    c = np.cumsum(np.pad(y ** 2, ((0, 0), (1, 0))), axis=1)
    idx = np.arange(nb) * hop
    z = ((c[:, idx + blk] - c[:, idx]) / blk).sum(0)
    l = -0.691 + 10 * np.log10(np.maximum(z, 1e-20))
    g = z[l > -70]
    if g.size == 0:
        return -np.inf
    rel = -0.691 + 10 * np.log10(g.mean()) - 10
    g2 = z[(l > -70) & (l > rel)]
    return -0.691 + 10 * np.log10(g2.mean())


def short_term(x, win=3.0, hop=0.1):
    y = k_weight(x)
    blk, h = int(win * SR), int(hop * SR)
    c = np.cumsum(np.pad(y ** 2, ((0, 0), (1, 0))), axis=1)
    idx = np.arange(0, y.shape[1] - blk, h)
    z = ((c[:, idx + blk] - c[:, idx]) / blk).sum(0)
    return (idx + blk / 2) / SR, -0.691 + 10 * np.log10(np.maximum(z, 1e-20))


def true_peak(x):
    up = signal.resample_poly(x, 4, 1, axis=-1)
    return 20 * np.log10(np.max(np.abs(up)) + 1e-20)


def limiter(x, ceil_db, look=0.004):
    ceil = 10 ** (ceil_db / 20)
    for _ in range(4):
        up = np.abs(signal.resample_poly(x, 4, 1, axis=-1)).max(0)
        pk = up[:x.shape[1] * 4].reshape(-1, 4).max(1)
        if pk.max() <= ceil:
            break
        req = np.minimum(1.0, ceil / np.maximum(pk, 1e-12))
        w = int(look * SR) * 2 + 1
        g = minimum_filter1d(req, w, mode="nearest")
        k = np.ones(w) / w
        g = np.convolve(np.pad(g, (w // 2, w // 2), mode="edge"), k, mode="valid")
        # additional slower release so gain recovers smoothly
        rel = signal.lfilter([1 - np.exp(-1 / (0.08 * SR))], [1, -np.exp(-1 / (0.08 * SR))],
                             g - 1, zi=[0])[0] + 1
        g = np.minimum(g, rel)
        x = x * g
    return x


def compress(x, ratio=1.8, knee_below_peak=7.0):
    mono = 0.5 * (x[0] + x[1])
    a = np.exp(-1 / (0.06 * SR))
    pw = signal.lfilter([1 - a], [1, -a], mono ** 2)
    lvl = 10 * np.log10(np.maximum(pw, 1e-12))
    thr = np.percentile(lvl[lvl > -80], 99) - knee_below_peak
    gr = np.maximum(0, lvl - thr) * (1 - 1 / ratio)
    b = np.exp(-1 / (0.25 * SR))
    gr = signal.filtfilt([1 - b], [1, -b], gr)          # smooth, no pumping
    return x * 10 ** (-gr / 20)


def master(mix, fade):
    mix = butter(mix, "highpass", 26, order=2)            # sub-rumble & DC
    mix -= mix.mean(axis=1, keepdims=True)
    mix = compress(mix)
    for _ in range(4):
        L = lufs(mix)
        mix *= 10 ** ((TARGET_LUFS - L) / 20)
        mix = limiter(mix, TP_CEIL_DB)
    mix *= fade                                           # keep exact silence
    mix[:, fade == 0] = 0.0
    return mix


def write_wav24(path, x):
    import wave
    x = np.clip(x, -1, 1 - 2 ** -23)
    rng = np.random.default_rng(0)
    d = (rng.random(x.shape) - rng.random(x.shape)) * (1 / 2 ** 23)   # TPDF dither
    q = np.round((x + d * (np.abs(x) > 0)) * 2 ** 23).astype("<i4")
    inter = q.T.reshape(-1)
    b = inter.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(3); w.setframerate(SR)
        w.writeframes(b)


def read_wav24(path):
    import wave
    with wave.open(path, "rb") as w:
        n, ch, sw = w.getnframes(), w.getnchannels(), w.getsampwidth()
        raw = np.frombuffer(w.readframes(n), np.uint8).reshape(-1, 3)
    q = (raw[:, 0].astype(np.int32) | (raw[:, 1].astype(np.int32) << 8)
         | (raw[:, 2].astype(np.int32) << 16))
    q = np.where(q >= 2 ** 23, q - 2 ** 24, q)
    return (q.reshape(-1, ch).T / 2 ** 23), w.getframerate()


# --------------------------------------------------------------------------
# Verification
# --------------------------------------------------------------------------
def onset_near(x, t_ev, search=0.25):
    """time of the steepest rise of a 20 ms RMS envelope (dB) near t_ev"""
    mono = butter(0.5 * (x[0] + x[1]), "highpass", 60)
    hop, win = int(0.005 * SR), int(0.02 * SR)
    c = np.cumsum(np.insert(mono ** 2, 0, 0))
    idx = np.arange(0, mono.size - win, hop)
    rms = np.sqrt((c[idx + win] - c[idx]) / win)
    db = 20 * np.log10(rms + 1e-9)
    tt = (idx + win) / SR                                  # time at window end
    d = np.diff(db, prepend=db[0])
    m = (tt > t_ev - search) & (tt < t_ev + search)
    k = np.argmax(np.where(m, d, -1e9))
    # RMS peak within 0.4 s after onset
    m2 = (tt >= tt[k] - 0.02) & (tt < tt[k] + 0.4)
    kp = np.argmax(np.where(m2, db, -1e9))
    return tt[k], d[k], tt[kp]


def verify(paths, ev):
    import wave
    report = {}
    for v, p in paths.items():
        x, sr = read_wav24(p)
        with wave.open(p) as w:
            n = w.getnframes()
        ffm = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", p, "-af",
                              "ebur128=peak=true", "-f", "null", "-"],
                             capture_output=True, text=True).stderr
        def grab(key):
            for line in ffm.splitlines()[::-1]:
                if line.strip().startswith(key):
                    return line.split(":")[1].strip()
        dc = np.abs(x.mean(axis=1)).max()
        jump = np.abs(np.diff(x, axis=1)).max()
        # click detector: 2nd difference spikes vs local level of HF residual
        hp = butter(x, "highpass", 12000, order=4)
        e = np.abs(hp).max(0)
        loc = np.convolve(e, np.ones(4800) / 4800, mode="same")
        clicks = int(np.sum(e > 12 * loc + 1e-4))
        r = dict(samples=n, dur=n / sr, lufs=lufs(x), tp=true_peak(x),
                 sample_peak=20 * np.log10(np.abs(x).max()),
                 ff_I=grab("I:"), ff_TP=grab("Peak:"), ff_LRA=grab("LRA:"),
                 dc=dc, max_jump=jump, hf_click_candidates=clicks,
                 end_rms_db=20 * np.log10(np.sqrt(np.mean(x[:, -int(0.05 * sr):] ** 2)) + 1e-12))
        tl = Timeline(VERSIONS[v], ev)
        evs = [("blink", ev["blink"])] + [("select", s) for s in ev["selects"]] + [("hit", ev["hit"])]
        al = []
        for name, s in evs:
            ct, _ = tl.map(s)
            if ct is None:
                continue
            on, dd, pk = onset_near(x, ct)
            al.append((name, round(ct, 3), round(on - ct, 3), round(dd, 1), round(pk - ct, 3)))
        r["align"] = al
        report[v] = r
        print(f"\n== lumen_{v}.wav ==")
        for k2, val in r.items():
            if k2 != "align":
                print(f"  {k2:22s} {val}")
        print("  events (name, t_cut, onset_offset_s, rise_dB/5ms, rms_peak_offset_s):")
        for a in al:
            print("   ", a)
    return report


def spectrogram(path, png, ev):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    x, sr = read_wav24(path)
    mono = 0.5 * (x[0] + x[1])
    f, t, S = signal.spectrogram(mono, sr, nperseg=4096, noverlap=3072)
    fig, ax = plt.subplots(2, 1, figsize=(16, 9), sharex=True,
                           gridspec_kw=dict(height_ratios=[3, 1]))
    ax[0].pcolormesh(t, f, 10 * np.log10(S + 1e-14), shading="auto", cmap="magma",
                     vmin=-130, vmax=-40)
    ax[0].set_yscale("symlog", linthresh=200); ax[0].set_ylim(20, 20000)
    ax[0].set_ylabel("Hz")
    ts, st = short_term(x)
    ax[1].plot(ts, st, color="k", lw=1); ax[1].set_ylabel("short-term LUFS")
    ax[1].set_ylim(-45, -8); ax[1].axhline(TARGET_LUFS, color="gray", ls=":")
    marks = [(ev["blink"], "blink")] + [(w, "window") for w in ev["windows"]] + \
            [(s, "select") for s in ev["selects"]] + [(ev["hit"], "hit"), (ev["silence"], "silence")]
    for b in (6, 16, 21, 36, 46, 55):
        for a in ax:
            a.axvline(b, color="w" if a is ax[0] else "0.7", lw=0.6, ls="--")
    for tm, lab in marks:
        ax[0].axvline(tm, color="cyan", lw=0.8)
        ax[0].text(tm + 0.1, 15000, lab, color="cyan", fontsize=8)
    ax[1].set_xlabel("s")
    fig.tight_layout(); fig.savefig(png, dpi=90); plt.close(fig)


def main():
    ev, notes = load_events()
    for m in notes:
        print("[events]", m)
    paths = {}
    for v in (60, 30, 15):
        print(f"rendering {v} s ...", flush=True)
        y = render(v, ev)
        assert y.shape[1] == int(round(VERSIONS[v]["dur"] * SR))
        p = os.path.join(HERE, f"lumen_{v}.wav")
        write_wav24(p, y)
        paths[v] = p
    if "--no-verify" in sys.argv:
        return
    verify(paths, ev)
    spectrogram(paths[60], os.path.join(HERE, "lumen_60_spectrogram.png"), ev)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", paths[60], "-c:a", "libmp3lame",
                    "-b:a", "192k", os.path.join(HERE, "lumen_60_preview.mp3")], check=True)
    print("\nspectrogram + preview mp3 written")


if __name__ == "__main__":
    main()
