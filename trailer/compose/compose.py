#!/usr/bin/env python3
"""Lumen trailer compositor (part C of docs/TRAILER.md).

Reads game frames + events.json (part A) and WAVs (part B), renders overlays (section texts,
tech lines, end card, synthetic EEG panel computed with the real bridge code), and encodes all
deliverables with ffmpeg.

    python compose.py [--placeholder] [--lang tr|en|all] [--cut 60|30|15|fair|all]
                      [--stills t1,t2,...] [--workers N]

--placeholder   use generated stand-in frames/events/silent audio (trailer/compose/_placeholder/)
--stills        export composited PNGs (times in the chosen cut's own timeline) to out/stills/
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import re
import shutil
import subprocess
import sys
import time
import wave
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from scipy import signal

try:
    import cairo
except ImportError:  # pragma: no cover
    sys.exit("pycairo gerekli:  pip install --break-system-packages pycairo")

ROOT = Path(__file__).resolve().parents[2]          # .../lumen
sys.path.insert(0, str(ROOT / "bridge"))
from lumen_bridge.decoding.ssvep import (  # noqa: E402
    CONSECUTIVE, MARGIN, DecisionRule, SsvepSession, parse_code,
)
from lumen_bridge.eeg.synthetic import Stimulus, SyntheticEeg  # noqa: E402

TRAILER = ROOT / "trailer"
RENDER_DIR = TRAILER / "render"
AUDIO_DIR = TRAILER / "audio"
OUT_DIR = TRAILER / "out"
PLACEHOLDER_DIR = TRAILER / "compose" / "_placeholder"
FONT_DIR = TRAILER / "assets" / "fonts"  # bundled Inter (SIL OFL) so it also runs on Windows
STIMULUS_MD = ROOT / "docs" / "STIMULUS.md"

# ------------------------------------------------------------------ contract constants
W, H, FPS = 1080, 1920, 30
MAIN_FRAMES = 1800
SAFE_TOP, SAFE_BOTTOM, SAFE_X = 220, 380, 90
FADE_S, RISE_PX = 0.6, 12.0
XFADE_FRAMES = 8
MIN_TEXT_S = 1.5

CUTS: dict[str, list[tuple[float, float]]] = {
    "60": [(0.0, 60.0)],
    "30": [(4.0, 12.0), (16.0, 20.0), (22.0, 32.0), (46.0, 50.0), (55.0, 59.0)],
    "15": [(8.0, 12.0), (22.0, 27.0), (47.0, 50.0), (55.0, 58.0)],
}
CUTS["fair"] = CUTS["60"]
AUDIO_FOR = {"60": "lumen_60.wav", "30": "lumen_30.wav", "15": "lumen_15.wav", "fair": None}

# Palette (game: HudStyle.cs, WorldGenerator.cs)
IVORY = (0.93, 0.90, 0.84)
WARM = (1.0, 0.78, 0.52)
AMBER = (1.0, 0.851, 0.678)           # #FFD9AD
CYAN = (0.278, 0.839, 1.0)            # #47D6FF
VIOLET = (0.620, 0.439, 1.0)          # #9E70FF
WARM_GREY = (0.80, 0.75, 0.68)
PANEL_BG = (0.02, 0.028, 0.04)

# Typography
TITLE_FONT, TITLE_SIZE, TITLE_TRACK = "InterDisplay-Light", 66, 0.045
TITLE_CY = 452                          # block centre, well below the 220 px top safe line
TITLE_MAXW = W - 2 * SAFE_X - 40

# Section texts: (t_in, t_out, TR, EN) -- exact contract timings
TEXTS = [
    (1.0, 5.5, "Karanlıkta bir ışık.", "In the dark, a light."),
    (7.0, 15.0, "Sakinliğin onu büyütür.", "Your calm makes it grow."),
    (16.5, 20.5, "Bir göz kırpışı, bir dalga.", "A blink, a wave."),
    (22.0, 28.5, "Bakışınla uyandır.", "Wake it with your gaze."),
]
TECH = [
    (36.5, 39.5, "Gerçek zamanlı EEG", "Real-time EEG"),
    (39.5, 42.5, "Kalibrasyon gerektirmez", "No calibration"),
    (42.5, 45.5, "8 ve 32 kanal", "8 & 32 channels"),
]
END_IN, END_OUT = 55.5, 60.0
TAGLINE = {"tr": "Zihninle oyna.", "en": "Play with your mind."}
LAB = {"tr": "V-Able Bilişsel Bilimler Laboratuvarı", "en": "V-Able Cognitive Science Lab"}
UNIVERSITY = "Recep Tayyip Erdoğan Üniversitesi"
URL = "vable.erdogan.edu.tr"
# Optional white logo (450x90 PNG); replaces the lab-name line when present. LUMEN_LOGO env overrides (tests).
LOGO_PATH = Path(__import__("os").environ.get("LUMEN_LOGO", str(TRAILER / "assets" / "vable-logo-white.png")))
LOGO_W = 360
BLACK_FROM, BLACK_TO = 55.0, 56.0       # guarantee the end card sits on pure black

PANEL_IN, PANEL_OUT = 21.5, 45.5  # panel stays through the tech section (contract §5 "panel sürer")
PANEL_X, PANEL_W, PANEL_H = SAFE_X, W - 2 * SAFE_X, 384
PANEL_Y = H - SAFE_BOTTOM - 14 - PANEL_H      # bottom edge 14 px above the safe line
PANEL_RISE = 16.0
PANEL_LABEL = {"tr": "SENTETİK VERİ", "en": "SYNTHETIC DATA"}
SELECTED_LABEL = {"tr": "SEÇİLDİ", "en": "SELECTED"}

# EEG
SRATE = 250.0
EEG_LABELS = ["O1", "Oz", "O2", "POz", "PO3", "PO4", "PO7", "PO8"]   # MAXI decoding channels
SHOWN = ["O1", "Oz", "O2", "POz"]
EEG_T0, EEG_T1 = 12.0, 40.0
TRACE_SPAN_S = 2.5
TRACE_COLORS = [AMBER, WARM, CYAN, VIOLET]


# ------------------------------------------------------------------ easing helpers
def clamp01(x: float) -> float:
    return 0.0 if x <= 0 else 1.0 if x >= 1 else x


def ease_io(p: float) -> float:            # sine in-out
    p = clamp01(p)
    return 0.5 - 0.5 * math.cos(math.pi * p)


def ease_out(p: float) -> float:           # cubic out
    p = clamp01(p)
    return 1 - (1 - p) ** 3


def envelope(t: float, t_in: float, t_out: float, fade: float = FADE_S, rise: float = RISE_PX):
    """(opacity, dy) for an element shown on [t_in, t_out] with soft in/out."""
    if t < t_in or t > t_out:
        return 0.0, 0.0
    pi, po = (t - t_in) / fade, (t_out - t) / fade
    op = ease_io(pi) * ease_io(po)
    dy = rise * (1 - ease_out(pi)) - rise * (1 - ease_out(po)) ** 2 * (po < 1)
    return op, dy


# ------------------------------------------------------------------ text sprites
# Sprites are premultiplied float32 arrays (h, w, 4) with an anchor (cx, cy) in sprite coordinates.
@dataclass
class Sprite:
    px: np.ndarray
    cx: float
    cy: float


@lru_cache(maxsize=None)
def font(name: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(str(FONT_DIR / f"{name}.otf"), size, layout_engine=ImageFont.Layout.RAQM)
    except (OSError, KeyError, ValueError):  # Pillow without libraqm (some Windows builds)
        return ImageFont.truetype(str(FONT_DIR / f"{name}.otf"), size, layout_engine=ImageFont.Layout.BASIC)


def _line_layout(text: str, f: ImageFont.FreeTypeFont, track: float, features=None):
    xs = [f.getlength(text[:i], features=features) + i * track for i in range(len(text))]
    width = f.getlength(text, features=features) + max(0, len(text) - 1) * track
    return xs, width


def text_width(text: str, fname: str, size: int, track_em: float, features=None) -> float:
    return _line_layout(text, font(fname, size), track_em * size, features)[1]


def text_mask(lines: list[str], fname: str, size: int, track_em: float, line_h: float,
              pad: int, features=None) -> tuple[Image.Image, float, float]:
    """Grayscale mask of centred lines with letter-spacing (kerning kept). Returns mask, cx, cy
    where (cx, cy) is the centre of the text block (cap-height centred)."""
    f = font(fname, size)
    track = track_em * size
    layouts = [_line_layout(s, f, track, features) for s in lines]
    maxw = max(w for _, w in layouts)
    ascent, descent = f.getmetrics()
    block_h = line_h * (len(lines) - 1) + ascent + descent
    img = Image.new("L", (int(math.ceil(maxw)) + 2 * pad, int(math.ceil(block_h)) + 2 * pad), 0)
    d = ImageDraw.Draw(img)
    for li, (s, (xs, w)) in enumerate(zip(lines, layouts)):
        x0 = pad + (maxw - w) / 2
        y0 = pad + li * line_h
        for ch, x in zip(s, xs):
            if ch != " ":
                d.text((x0 + x, y0), ch, font=f, fill=255, features=features)
    # optical centre: middle between cap top and baseline of the block
    cap = f.getbbox("H")[1]                     # top of capitals below the ascent line
    top = pad + cap
    bottom = pad + line_h * (len(lines) - 1) + ascent
    return img, pad + maxw / 2, (top + bottom) / 2


def make_sprite(mask: Image.Image, cx: float, cy: float, color, alpha: float,
                shadow: float = 0.0, size: int = 40) -> Sprite:
    a = np.asarray(mask, np.float32) / 255.0 * alpha
    rgb = np.asarray(color, np.float32)[None, None, :] * a[..., None]
    if shadow > 0:
        # tight soft shadow + wide dark halo -> legible on bright spots, no hard outline
        r1, r2 = max(1.5, size * 0.05), max(6.0, size * 0.42)
        s1 = np.asarray(mask.filter(ImageFilter.GaussianBlur(r1)), np.float32) / 255.0
        s2 = np.asarray(mask.filter(ImageFilter.GaussianBlur(r2)), np.float32) / 255.0
        sa = np.clip(shadow * (0.55 * s1 + 0.9 * np.minimum(1.0, s2 * 1.6)), 0, 1)
        out_a = a + sa * (1 - a)
    else:
        out_a = a
    px = np.dstack([rgb, out_a]).astype(np.float32)
    return Sprite(px, cx, cy)


def wrap_balanced(text: str, fname: str, size: int, track_em: float, maxw: float) -> list[str]:
    if text_width(text, fname, size, track_em) <= maxw:
        return [text]
    words = text.split(" ")
    best, best_w = [text], 1e9
    for i in range(1, len(words)):
        a, b = " ".join(words[:i]), " ".join(words[i:])
        w = max(text_width(a, fname, size, track_em), text_width(b, fname, size, track_em))
        if w < best_w:
            best, best_w = [a, b], w
    return best


def text_sprite(text: str, fname: str, size: int, track_em: float, color, alpha: float = 1.0,
                shadow: float = 0.0, maxw: float | None = None, line_spacing: float = 1.22,
                features=None) -> Sprite:
    lines = wrap_balanced(text, fname, size, track_em, maxw) if maxw else [text]
    pad = int(size * 0.9) if shadow else 4
    mask, cx, cy = text_mask(lines, fname, size, track_em, size * line_spacing, pad, features)
    return make_sprite(mask, cx, cy, color, alpha, shadow, size)


def blit(dst: np.ndarray, sp: Sprite, x: float, y: float, opacity: float = 1.0) -> None:
    """Composite sprite onto uint8/float RGB `dst` with its anchor at (x, y); subpixel in y and x."""
    if opacity <= 0.002:
        return
    px = sp.px
    fx, fy = x - sp.cx, y - sp.cy
    ix, iy = math.floor(fx), math.floor(fy)
    rx, ry = fx - ix, fy - iy
    if ry > 1e-3 or rx > 1e-3:              # bilinear subpixel shift (premultiplied, so exact)
        h, w = px.shape[:2]
        s = np.zeros((h + 1, w + 1, 4), np.float32)
        s[:h, :w] += px * ((1 - rx) * (1 - ry))
        s[1:, :w] += px * ((1 - rx) * ry)
        s[:h, 1:] += px * (rx * (1 - ry))
        s[1:, 1:] += px * (rx * ry)
        px = s
    h, w = px.shape[:2]
    x0, y0 = max(ix, 0), max(iy, 0)
    x1, y1 = min(ix + w, dst.shape[1]), min(iy + h, dst.shape[0])
    if x1 <= x0 or y1 <= y0:
        return
    src = px[y0 - iy:y1 - iy, x0 - ix:x1 - ix]
    a = src[..., 3:4] * opacity
    region = dst[y0:y1, x0:x1]
    if dst.dtype == np.uint8:
        r = region.astype(np.float32)
        r = r * (1 - a) + src[..., :3] * (255.0 * opacity)
        dst[y0:y1, x0:x1] = np.clip(r + 0.5, 0, 255).astype(np.uint8)
    elif dst.shape[2] == 4:                 # premultiplied RGBA layer
        region *= (1 - a)
        region += src * opacity
    else:
        region *= (1 - a)
        region += src[..., :3] * opacity


def radial_glow(radius: int, color, alpha: float, sx: float = 1.0, sy: float = 1.0) -> Sprite:
    rw, rh = int(radius * sx), int(radius * sy)
    yy, xx = np.mgrid[-rh:rh + 1, -rw:rw + 1].astype(np.float32)
    d2 = (xx / (rw / 2.2)) ** 2 + (yy / (rh / 2.2)) ** 2
    a = alpha * np.exp(-d2)
    px = np.dstack([np.asarray(color, np.float32)[None, None, :] * a[..., None], a])
    return Sprite(px.astype(np.float32), rw, rh)


# ------------------------------------------------------------------ inputs
@dataclass
class Window:
    t: float
    targets: list[str]
    select_t: float | None
    select: str | None


@dataclass
class Events:
    windows: list[Window]
    colors: dict[str, tuple[float, float, float]] = field(default_factory=dict)
    raw: dict = field(default_factory=dict)


def hex_rgb(s: str) -> tuple[float, float, float]:
    s = s.lstrip("#")
    return tuple(int(s[i:i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]


def load_events(path: Path) -> Events:
    raw = json.loads(path.read_text())
    if int(raw.get("fps", FPS)) != FPS:
        raise SystemExit(f"events.json fps {raw.get('fps')} != {FPS}")
    evs = sorted(raw.get("events", []), key=lambda e: float(e["t"]))
    windows: list[Window] = []
    for e in evs:
        if e.get("type") == "window":
            windows.append(Window(float(e["t"]), [str(x) for x in e.get("targets", [])], None, None))
        elif e.get("type") == "select" and windows and windows[-1].select is None:
            if str(e.get("target")) in windows[-1].targets:
                windows[-1].select, windows[-1].select_t = str(e["target"]), float(e["t"])
            else:
                print(f"UYARI: select {e.get('target')} t={e['t']} pencere hedeflerinde değil, yok sayıldı")
    colors = {}
    for k, v in (raw.get("colors") or raw.get("crystal_colors") or {}).items():
        colors[str(k)] = hex_rgb(v) if isinstance(v, str) else tuple(float(c) for c in v[:3])
    for w in windows:
        if len(w.targets) != 3:
            print(f"UYARI: pencere t={w.t} {len(w.targets)} hedef içeriyor (sözleşme: 3)")
        if w.select is None:
            print(f"UYARI: pencere t={w.t} için select yok; panelde vurgu olmayacak")
    return Events(windows, colors, raw)


def stimulus_codes() -> dict[str, str]:
    """crystal id -> code string, parsed from the docs/STIMULUS.md table."""
    codes = {}
    for m in re.finditer(r"^\|\s*(crystal_\d+)\s*\|\s*([\d.]+)\s*\|\s*([\d.]+)\s*\|", STIMULUS_MD.read_text(), re.M):
        codes[m.group(1)] = f"ssvep:f={float(m.group(2)):g};ph={float(m.group(3)):g}"
    if len(codes) < 9:
        raise SystemExit("STIMULUS.md hedef tablosu okunamadı")
    return codes


def crystal_color(cid: str, events: Events) -> tuple[float, float, float]:
    if cid in events.colors:
        return events.colors[cid]
    idx = int(re.sub(r"\D", "", cid) or 0)
    return CYAN if idx % 2 == 0 else VIOLET     # WorldGenerator: even clusters cyan, odd violet


# ------------------------------------------------------------------ synthetic EEG + FBCCA
@dataclass
class EegData:
    times: np.ndarray            # (n,)
    shown: np.ndarray            # (n, 4) display-filtered µV
    scale: np.ndarray            # (4,) µV per unit row half-height
    evals: list[list[tuple[float, dict[str, float]]]]   # per window: (t_eval, scores of all competitors)
    seed: int
    ssvep_uv: float
    rule_fire: list[float | None]


def simulate(events: Events, seed: int, ssvep_uv: float, codes: dict[str, str]):
    gen = SyntheticEeg(EEG_LABELS, SRATE, seed=seed, ssvep_uv=ssvep_uv)
    stims = []
    for w in events.windows:
        looked = w.select or w.targets[0]
        t_off = w.select_t if w.select_t is not None else w.t + 4.0
        stims.append(Stimulus(t_on=w.t, code=parse_code(codes[looked]), t_off=t_off))
    times = EEG_T0 + np.arange(int((EEG_T1 - EEG_T0) * SRATE)) / SRATE
    chunks = [gen.generate(times[i:i + 25], stims) for i in range(0, len(times), 25)]
    data = np.vstack(chunks)

    sess = SsvepSession(SRATE, len(EEG_LABELS), margin=float("inf"))   # record scores, never decide
    sess.set_targets([{"id": k, "code": v} for k, v in codes.items()])
    all_evals: list[list[tuple[float, dict[str, float]]]] = []
    wi = 0
    cur: list | None = None
    i = 0
    step = 5
    while i < len(times):
        t_next = times[i]
        if wi < len(events.windows) and cur is None and t_next >= events.windows[wi].t:
            w = events.windows[wi]
            end = w.select_t if w.select_t is not None else w.t + 4.0
            sess.on_marker("stim_start", {"targets": w.targets, "window_s": end - w.t + 1e-6}, w.t)
            cur = []
        before = sess.window.next_eval if sess.window is not None else None
        prev = sess.last_scores
        sess.push(data[i:i + step], times[i:i + step])
        if cur is not None and sess.last_scores is not prev and before is not None:
            cur.append((before, dict(sess.last_scores)))
        if cur is not None and sess.window is None:
            all_evals.append(cur)
            cur, wi = None, wi + 1
        i += step
    if cur is not None:
        all_evals.append(cur)
    return times, data, all_evals


def check_windows(events: Events, all_evals) -> tuple[bool, list[float | None], str]:
    fires: list[float | None] = []
    for w, ev in zip(events.windows, all_evals):
        if w.select is None:
            fires.append(None)
            continue
        upto = [(t, s) for t, s in ev if t <= w.select_t + 1e-6]
        if not upto:
            return False, fires, f"window {w.t}: no evaluation before select"
        t_last, s = upto[-1]
        ranked = sorted(s.items(), key=lambda kv: kv[1], reverse=True)
        if ranked[0][0] != w.select:
            return False, fires, f"window {w.t}: {ranked[0][0]} leads at select"
        if ranked[0][1] / ranked[1][1] < MARGIN:
            return False, fires, f"window {w.t}: margin {ranked[0][1] / ranked[1][1]:.2f}"
        shown = [s[c] for c in w.targets]
        if sorted(shown)[-1] / sorted(shown)[-2] < 1.6:       # visually clear lead among the 3 bars
            return False, fires, f"window {w.t}: bar lead too small"
        rule = DecisionRule(MARGIN, CONSECUTIVE)
        fire = None
        for t, sc in upto:
            e = rule.update(sc, eligible=w.targets)
            if e.accepted:
                if e.winner != w.select:
                    return False, fires, f"window {w.t}: rule fires for {e.winner}"
                fire = t
                break
        if fire is None:
            return False, fires, f"window {w.t}: real rule would not fire by select"
        fires.append(fire)
    return True, fires, "ok"


def compute_eeg(events: Events) -> EegData:
    codes = stimulus_codes()
    for w in events.windows:
        for c in w.targets:
            if c not in codes:
                raise SystemExit(f"{c} STIMULUS.md tablosunda yok")
    chosen = None
    for ssvep_uv in (3.0, 3.5, 4.0, 5.0):      # 3.0 = bridge default ("good, attentive subject")
        for seed in range(60):
            times, data, evals = simulate(events, seed, ssvep_uv, codes)
            ok, fires, why = check_windows(events, evals)
            if ok:
                chosen = (seed, ssvep_uv, times, data, evals, fires)
                break
        if chosen:
            break
    if not chosen:
        raise SystemExit("Uygun tohum bulunamadı: seçilen kristal seçim anında önde değil")
    seed, ssvep_uv, times, data, evals, fires = chosen
    # assertion (contract): selected crystal clearly leads at its select time
    ok, _, why = check_windows(events, evals)
    assert ok, why
    idx = [EEG_LABELS.index(c) for c in SHOWN]
    sos = signal.butter(3, [2.0, 35.0], btype="bandpass", fs=SRATE, output="sos")
    b, a = signal.iirnotch(50.0, 30.0, fs=SRATE)
    disp = signal.lfilter(b, a, signal.sosfilt(sos, data[:, idx], axis=0), axis=0)
    sel = (times > PANEL_IN - TRACE_SPAN_S) & (times < PANEL_OUT)
    scale = 3.2 * disp[sel].std(axis=0)
    return EegData(times, disp.astype(np.float32), scale, evals, seed, ssvep_uv, fires)


# ------------------------------------------------------------------ schedule (per cut)
@dataclass
class Segment:
    src0: float
    src1: float
    out_f0: int
    n: int

    @property
    def src_f0(self) -> int:
        return int(round(self.src0 * FPS))


def segments(cut: str) -> list[Segment]:
    out, f = [], 0
    for a, b in CUTS[cut]:
        n = int(round((b - a) * FPS))
        out.append(Segment(a, b, f, n))
        f += n
    return out


def clip(t_in: float, t_out: float, seg: Segment, min_len: float | None) -> tuple[float, float] | None:
    a, b = max(t_in, seg.src0), min(t_out, seg.src1)
    if b - a <= 1e-6 or (min_len is not None and b - a < min_len - 1e-6):
        return None
    return a, b


# ------------------------------------------------------------------ the compositor
class Compositor:
    def __init__(self, frames_dir: Path, events: Events, eeg: EegData, placeholder: bool):
        self.frames_dir = frames_dir
        self.events = events
        self.eeg = eeg
        self.placeholder = placeholder
        self._cache: dict = {}
        self.score_ref = 1.08 * max(max(s[c] for c in w.targets) for w, ev in zip(events.windows, eeg.evals)
                                    for _, s in ev) if any(eeg.evals) else 1.0

    # -- assets (lazy, per process) ------------------------------------------------
    def asset(self, key, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    def title(self, text: str) -> Sprite:
        return self.asset(("title", text), lambda: text_sprite(
            text, TITLE_FONT, TITLE_SIZE, TITLE_TRACK, (1, 1, 1), 0.92, shadow=0.55, maxw=TITLE_MAXW))

    def small(self, text: str, fname="Inter-Medium", size=22, track=0.16, color=IVORY, alpha=0.7,
              features=None) -> Sprite:
        return self.asset(("small", text, fname, size, track, color, alpha, str(features)),
                          lambda: text_sprite(text, fname, size, track, color, alpha, features=features))

    # -- source frames -----------------------------------------------------------------
    def frame(self, idx: int) -> np.ndarray:
        idx = min(max(idx, 0), MAIN_FRAMES - 1)
        p = self.frames_dir / f"{idx:05d}.png"
        im = Image.open(p).convert("RGB")
        if im.size != (W, H):
            im = im.resize((W, H), Image.LANCZOS)
        return np.array(im)

    # -- per-segment element list ------------------------------------------------------------
    def elements(self, seg: Segment, lang: str):
        li = 0 if lang == "tr" else 1
        els = []
        for t0, t1, tr, en in TEXTS:
            c = clip(t0, t1, seg, MIN_TEXT_S)
            if c:
                els.append(("title", c, (tr, en)[li]))
        for k, (t0, t1, tr, en) in enumerate(TECH):
            c = clip(t0, t1, seg, MIN_TEXT_S)
            if c:
                els.append(("tech", c, ((tr, en)[li], k)))
        for part, delay in (("word", 0.0), ("tag", 0.3), ("small", 0.6)):
            c = clip(END_IN + delay, END_OUT, seg, MIN_TEXT_S)
            if c:
                els.append(("end_" + part, c, lang))
        c = clip(PANEL_IN, PANEL_OUT, seg, None)
        if c:
            els.append(("panel", c, lang))
        return els

    # -- composite one source frame with a segment's elements ----------------------------------
    def compose(self, src_idx: int, seg: Segment, lang: str) -> np.ndarray:
        img = self.frame(src_idx)
        t = src_idx / FPS
        if t >= BLACK_FROM:
            k = 1.0 - ease_io((t - BLACK_FROM) / (BLACK_TO - BLACK_FROM))
            if k <= 0.001:
                img[:] = 0
            else:
                img = (img.astype(np.float32) * k + 0.5).astype(np.uint8)
        for kind, (a, b), arg in self.elements(seg, lang):
            if kind == "panel":
                op, dy = envelope(t, a, b, fade=0.7, rise=PANEL_RISE)
                if op > 0.002:
                    self.draw_panel(img, t, arg, op, dy)
            elif kind == "title":
                op, dy = envelope(t, a, b)
                blit(img, self.title(arg), W / 2, TITLE_CY + dy, op)
            elif kind == "tech":
                op, dy = envelope(t, a, b)
                self.draw_tech(img, arg, op, dy)
            elif kind.startswith("end_"):
                op, dy = envelope(t, a, b)
                self.draw_end(img, kind[4:], arg, op, dy)
        return img

    # -- section 5 tech lines -----------------------------------------------------------------
    def draw_tech(self, img, arg, op, dy):
        text, k = arg
        if op <= 0.002:
            return
        idx = self.small(f"0{k + 1}  /  03", "Inter-Medium", 22, 0.22, WARM, 0.85, features=["tnum"])
        line = self.asset("tech_rule", lambda: Sprite(
            np.dstack([np.full((2, 56, 3), WARM, np.float32) * 0.55, np.full((2, 56), 0.55, np.float32)]), 28, 1))
        main = self.asset(("techtext", text), lambda: text_sprite(
            text, "InterDisplay-ExtraLight", 70, 0.05, (1, 1, 1), 0.92, shadow=0.55, maxw=TITLE_MAXW))
        shadow_small = self.asset(("techidx_shadow", k), lambda: radial_glow(120, (0, 0, 0), 0.35, 1.6, 0.5))
        blit(img, shadow_small, W / 2, TITLE_CY - 78 + dy, op)
        blit(img, idx, W / 2, TITLE_CY - 78 + dy, op)
        blit(img, line, W / 2, TITLE_CY - 44 + dy, op)
        blit(img, main, W / 2, TITLE_CY + 12 + dy, op)

    # -- end card ----------------------------------------------------------------------------------
    def draw_end(self, img, part, lang, op, dy):
        cy = 846
        if part == "word":
            glow = self.asset("end_glow", lambda: radial_glow(520, AMBER, 0.13, 1.0, 0.42))
            word = self.asset("end_word", lambda: text_sprite(
                "LUMEN", "InterDisplay-Thin", 150, 0.30, (1.0, 0.975, 0.95), 0.96))
            # trailing tracking would shift the optical centre: anchor = glyph box centre
            blit(img, glow, W / 2, cy - 40 + dy, op)
            blit(img, word, W / 2, cy - 40 + dy, op)
        elif part == "tag":
            rule = self.asset("end_rule", lambda: Sprite(
                np.dstack([np.full((2, 64, 3), WARM, np.float32) * 0.5, np.full((2, 64), 0.5, np.float32)]), 32, 1))
            tag = self.asset(("end_tag", lang), lambda: text_sprite(
                TAGLINE[lang], "InterDisplay-Light", 52, 0.05, (1, 1, 1), 0.9))
            blit(img, rule, W / 2, cy + 88 + dy, op)
            blit(img, tag, W / 2, cy + 160 + dy, op)
        else:
            logo = self.asset("end_logo", load_logo)
            uni = self.asset("end_uni", lambda: text_sprite(UNIVERSITY, "Inter-Light", 24, 0.08, WARM_GREY, 0.66))
            url = self.asset("end_url", lambda: text_sprite(URL, "Inter-Light", 24, 0.10, WARM_GREY, 0.50))
            if logo is not None:
                blit(img, logo, W / 2, 1296 + dy, op)
                y = 1380
            else:
                lab = self.asset(("end_lab", lang), lambda: text_sprite(
                    LAB[lang], "Inter-Regular", 27, 0.12, WARM_GREY, 0.9))
                blit(img, lab, W / 2, 1316 + dy, op)
                y = 1362
            blit(img, uni, W / 2, y + dy, op)
            blit(img, url, W / 2, y + 42 + dy, op)

    # -- synthetic EEG panel --------------------------------------------------------------------------
    def panel_static(self, lang):
        def build():
            pw, ph = PANEL_W, PANEL_H
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, pw, ph)
            cr = cairo.Context(surf)
            r = 26
            # top sheen
            g = cairo.LinearGradient(0, 0, 0, ph)
            g.add_color_stop_rgba(0, 1, 1, 1, 0.055)
            g.add_color_stop_rgba(0.35, 1, 1, 1, 0.012)
            g.add_color_stop_rgba(1, 1, 1, 1, 0.0)
            rounded(cr, 0, 0, pw, ph, r)
            cr.set_source(g)
            cr.fill()
            # hairline border, brighter at the top edge
            rounded(cr, 0.5, 0.5, pw - 1, ph - 1, r - 0.5)
            g = cairo.LinearGradient(0, 0, 0, ph)
            g.add_color_stop_rgba(0, 1, 1, 1, 0.20)
            g.add_color_stop_rgba(0.25, 1, 1, 1, 0.09)
            g.add_color_stop_rgba(1, 1, 1, 1, 0.06)
            cr.set_source(g)
            cr.set_line_width(1.0)
            cr.stroke()
            # dividers
            cr.set_source_rgba(1, 1, 1, 0.08)
            cr.rectangle(28, 70, pw - 56, 1)
            cr.fill()
            g = cairo.LinearGradient(0, 88, 0, ph - 26)
            g.add_color_stop_rgba(0, 1, 1, 1, 0.0)
            g.add_color_stop_rgba(0.2, 1, 1, 1, 0.08)
            g.add_color_stop_rgba(0.8, 1, 1, 1, 0.08)
            g.add_color_stop_rgba(1, 1, 1, 1, 0.0)
            cr.set_source(g)
            cr.rectangle(SCORE_X - 26, 88, 1, ph - 114)
            cr.fill()
            # faint row baselines for traces
            for k in range(4):
                y = trace_row_y(k)
                g = cairo.LinearGradient(TRACE_X0, 0, TRACE_X1, 0)
                g.add_color_stop_rgba(0, 1, 1, 1, 0.0)
                g.add_color_stop_rgba(0.3, 1, 1, 1, 0.045)
                g.add_color_stop_rgba(1, 1, 1, 1, 0.045)
                cr.set_source(g)
                cr.rectangle(TRACE_X0, y, TRACE_X1 - TRACE_X0, 1)
                cr.fill()
            surf.flush()
            layer = cairo_to_premul(surf)
            # labels
            lab = self.small(PANEL_LABEL[lang], "Inter-SemiBold", 22, 0.18, IVORY, 0.86)
            blit_left(layer, lab, 58, 38)
            right = self.small("SSVEP  ·  FBCCA", "Inter-Medium", 20, 0.18, IVORY, 0.42)
            blit_right(layer, right, pw - 30, 38)
            for k, name in enumerate(SHOWN):
                s = self.small(name, "Inter-Medium", 20, 0.12, IVORY, 0.5)
                blit_left(layer, s, 30, trace_row_y(k))
            return layer
        return self.asset(("panel_static", lang), build)

    def panel_mask(self):
        def build():
            pad = 60
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, PANEL_W, PANEL_H)
            cr = cairo.Context(surf)
            rounded(cr, 0, 0, PANEL_W, PANEL_H, 26)
            cr.set_source_rgba(1, 1, 1, 1)
            cr.fill()
            surf.flush()
            m = cairo_to_premul(surf)[..., 3].copy()
            big = np.zeros((PANEL_H + 2 * pad, PANEL_W + 2 * pad), np.float32)
            big[pad:pad + PANEL_H, pad:pad + PANEL_W] = m
            sh = np.asarray(Image.fromarray((big * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(22)),
                            np.float32) / 255.0
            return m, sh, pad
        return self.asset("panel_mask", build)

    def score_state(self, t: float):
        """Rows to draw: list of (alpha, [(cid, value_norm, value_raw, hilite, dim)])."""
        out = []
        ws = self.events.windows
        for k, (w, ev) in enumerate(zip(ws, self.eeg.evals)):
            a_in = ease_io((t - w.t) / 0.4)
            a_out = 1.0 if k + 1 >= len(ws) else 1.0 - ease_io((t - (ws[k + 1].t - 0.4)) / 0.4)
            alpha = a_in * a_out
            if alpha <= 0.002:
                continue
            t_end = w.select_t if w.select_t is not None else (ev[-1][0] if ev else w.t)
            tt = min(t, t_end)
            pts = [(te, s) for te, s in ev if te <= t_end + 1e-6]
            rows = []
            for cid in w.targets:
                vals = [(te, s[cid]) for te, s in pts]
                v = interp_scores(vals, tt)
                hil = ease_io((t - t_end) / 0.45) if w.select is not None and t >= t_end else 0.0
                win = (cid == w.select)
                rows.append((cid, v / self.score_ref, v, hil if win else 0.0, hil if not win else 0.0))
            out.append((alpha, rows, w))
        return out

    def draw_panel(self, img: np.ndarray, t: float, lang: str, op: float, dy: float):
        pw, ph = PANEL_W, PANEL_H
        x0, y0 = PANEL_X, int(round(PANEL_Y + dy))
        mask, shadow, pad = self.panel_mask()
        # soft drop shadow under the glass
        sy0, sx0 = y0 - pad + 10, x0 - pad
        sreg = img[sy0:sy0 + shadow.shape[0], sx0:sx0 + shadow.shape[1]].astype(np.float32)
        sh = shadow[:sreg.shape[0], :sreg.shape[1], None] * (0.45 * op)
        img[sy0:sy0 + sreg.shape[0], sx0:sx0 + sreg.shape[1]] = (sreg * (1 - sh) + 0.5).astype(np.uint8)

        region = img[y0:y0 + ph, x0:x0 + pw].astype(np.float32) / 255.0
        # frosted backdrop: downsample -> blur -> upsample
        small = Image.fromarray((region * 255).astype(np.uint8)).resize((pw // 6, ph // 6), Image.BILINEAR)
        small = small.filter(ImageFilter.GaussianBlur(3.5)).resize((pw, ph), Image.BICUBIC)
        glass = np.asarray(small, np.float32) / 255.0
        glass = glass * 0.30 + np.asarray(PANEL_BG, np.float32) * 0.70
        # static chrome + labels
        st = self.panel_static(lang)
        glass = glass * (1 - st[..., 3:4]) + st[..., :3]
        # dynamic vector layer (traces, bars)
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, pw, ph)
        cr = cairo.Context(surf)
        self.draw_traces(cr, t)
        state = self.score_state(t)
        self.draw_bars(cr, state)
        breathe = 0.55 + 0.45 * math.sin(2 * math.pi * 0.5 * t)       # 0.5 Hz, tiny dot
        cr.arc(38, 38, 9, 0, 2 * math.pi)
        cr.set_source_rgba(*WARM, 0.10 + 0.10 * breathe)
        cr.fill()
        cr.arc(38, 38, 4, 0, 2 * math.pi)
        cr.set_source_rgba(*WARM, 0.85)
        cr.fill()
        surf.flush()
        dyn = cairo_to_premul(surf)
        glass = glass * (1 - dyn[..., 3:4]) + dyn[..., :3]
        self.draw_score_text(glass, state, lang)
        m = mask[..., None] * op
        out = region * (1 - m) + np.clip(glass, 0, 1) * m
        img[y0:y0 + ph, x0:x0 + pw] = (out * 255 + 0.5).astype(np.uint8)

    def draw_traces(self, cr, t):
        e = self.eeg
        i1 = int(np.searchsorted(e.times, t, side="right"))
        i0 = int(np.searchsorted(e.times, t - TRACE_SPAN_S, side="left"))
        if i1 - i0 < 4:
            return
        ts = e.times[i0:i1]
        xs = TRACE_X1 - (t - ts) / TRACE_SPAN_S * (TRACE_X1 - TRACE_X0)
        half = (ROW_H * 0.5) * 0.92
        for k in range(len(SHOWN)):
            ys = trace_row_y(k) - np.clip(e.shown[i0:i1, k] / e.scale[k], -1.15, 1.15) * half
            col = TRACE_COLORS[k]
            cr.push_group()
            for width, alpha in ((5.0, 0.10), (1.7, 0.92)):
                cr.move_to(xs[0], ys[0])
                for x, y in zip(xs[1:], ys[1:]):
                    cr.line_to(x, y)
                cr.set_line_width(width)
                cr.set_line_join(cairo.LINE_JOIN_ROUND)
                cr.set_line_cap(cairo.LINE_CAP_ROUND)
                cr.set_source_rgba(*col, alpha)
                cr.stroke()
            pat = cr.pop_group()
            cr.set_source(pat)
            fade = cairo.LinearGradient(TRACE_X0, 0, TRACE_X1, 0)
            fade.add_color_stop_rgba(0.0, 0, 0, 0, 0.0)
            fade.add_color_stop_rgba(0.28, 0, 0, 0, 0.75)
            fade.add_color_stop_rgba(1.0, 0, 0, 0, 1.0)
            cr.mask(fade)
            # leading point
            g = cairo.RadialGradient(xs[-1], ys[-1], 0, xs[-1], ys[-1], 10)
            g.add_color_stop_rgba(0, *col, 0.55)
            g.add_color_stop_rgba(1, *col, 0.0)
            cr.set_source(g)
            cr.arc(xs[-1], ys[-1], 10, 0, 2 * math.pi)
            cr.fill()
            cr.set_source_rgba(1, 1, 1, 0.95)
            cr.arc(xs[-1], ys[-1], 2.3, 0, 2 * math.pi)
            cr.fill()

    def draw_bars(self, cr, state):
        bw = SCORE_X1 - SCORE_X
        for alpha, rows, w in state:
            for r, (cid, vn, v, hil, dim) in enumerate(rows):
                col = crystal_color(cid, self.events)
                yb = score_row_y(r) + 22
                a = alpha * (1 - 0.6 * dim)
                # track
                rounded(cr, SCORE_X, yb - 3, bw, 6, 3)
                cr.set_source_rgba(1, 1, 1, 0.075 * alpha)
                cr.fill()
                fill = max(0.0, min(1.0, vn)) * bw
                if fill > 1:
                    g = cairo.LinearGradient(SCORE_X, 0, SCORE_X + fill, 0)
                    g.add_color_stop_rgba(0, *col, 0.35 * a)
                    g.add_color_stop_rgba(1, *col, 0.95 * a)
                    rounded(cr, SCORE_X, yb - 3, fill, 6, 3)
                    cr.set_source(g)
                    cr.fill()
                    # glow at the bar head; winner gets a wider soft bloom
                    rad = 12 + 18 * hil
                    gg = cairo.RadialGradient(SCORE_X + fill, yb, 0, SCORE_X + fill, yb, rad)
                    gg.add_color_stop_rgba(0, *col, (0.45 + 0.4 * hil) * a)
                    gg.add_color_stop_rgba(1, *col, 0.0)
                    cr.set_source(gg)
                    cr.arc(SCORE_X + fill, yb, rad, 0, 2 * math.pi)
                    cr.fill()
                # crystal glyph (diamond)
                cy = score_row_y(r) - 14
                cx = SCORE_X + 7
                cr.move_to(cx, cy - 8)
                cr.line_to(cx + 5.5, cy)
                cr.line_to(cx, cy + 8)
                cr.line_to(cx - 5.5, cy)
                cr.close_path()
                cr.set_source_rgba(*col, 0.95 * a)
                cr.fill_preserve()
                cr.set_source_rgba(1, 1, 1, 0.35 * a)
                cr.set_line_width(0.8)
                cr.stroke()
                if hil > 0:
                    gg = cairo.RadialGradient(cx, cy, 0, cx, cy, 22)
                    gg.add_color_stop_rgba(0, *col, 0.5 * hil * alpha)
                    gg.add_color_stop_rgba(1, *col, 0.0)
                    cr.set_source(gg)
                    cr.arc(cx, cy, 22, 0, 2 * math.pi)
                    cr.fill()

    def draw_score_text(self, glass, state, lang):
        for alpha, rows, w in state:
            for r, (cid, vn, v, hil, dim) in enumerate(rows):
                code = parse_code(stimulus_codes_cached()[cid])
                cy = score_row_y(r) - 14
                a = alpha * (1 - 0.55 * dim)
                hz = self.small(f"{code.freq:g} Hz", "Inter-Medium", 23, 0.04, IVORY, 0.9, features=["tnum"])
                blit_left(glass, hz, SCORE_X + 24, cy, a)
                if v > 0 and hil < 1:
                    val = self.small(f"{v:.2f}", "Inter-Light", 22, 0.04, IVORY, 0.62, features=["tnum"])
                    blit_right(glass, val, SCORE_X1, cy, a * (1 - hil))
                if hil > 0:
                    col = crystal_color(cid, self.events)
                    tag = self.small(SELECTED_LABEL[lang], "Inter-SemiBold", 18, 0.18,
                                     tuple(0.35 + 0.65 * c for c in col), 1.0)
                    blit_right(glass, tag, SCORE_X1, cy, alpha * hil)


def load_logo() -> Sprite | None:
    if not LOGO_PATH.exists():
        return None
    im = Image.open(LOGO_PATH).convert("RGBA")
    im = im.resize((LOGO_W, max(1, round(im.height * LOGO_W / im.width))), Image.LANCZOS)
    px = np.asarray(im, np.float32) / 255.0
    a = px[..., 3:4] * 0.92
    return Sprite(np.dstack([px[..., :3] * a, a]).astype(np.float32), im.width / 2, im.height / 2)


# panel geometry
TRACE_X0, TRACE_X1 = 96, 540
SCORE_X, SCORE_X1 = 600, PANEL_W - 30
BODY_Y0, BODY_Y1 = 92, PANEL_H - 26
ROW_H = (BODY_Y1 - BODY_Y0) / 4


def trace_row_y(k: int) -> float:
    return BODY_Y0 + ROW_H * (k + 0.5)


def score_row_y(r: int) -> float:
    rh = (BODY_Y1 - BODY_Y0) / 3
    return BODY_Y0 + rh * (r + 0.5) + 4


@lru_cache(maxsize=1)
def stimulus_codes_cached() -> dict[str, str]:
    return stimulus_codes()


def interp_scores(vals: list[tuple[float, float]], t: float) -> float:
    """Displayed score: 0 before the first evaluation, eased ramps between evaluations."""
    if not vals:
        return 0.0
    pts = [(vals[0][0] - 0.35, 0.0)] + vals
    if t <= pts[0][0]:
        return 0.0
    for (ta, va), (tb, vb) in zip(pts, pts[1:]):
        if t <= tb:
            return va + (vb - va) * ease_io((t - ta) / (tb - ta))
    return pts[-1][1]


def rounded(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def cairo_to_premul(surf) -> np.ndarray:
    h, w, stride = surf.get_height(), surf.get_width(), surf.get_stride()
    a = np.ndarray((h, stride // 4, 4), np.uint8, surf.get_data())[:, :w]
    return (a[..., [2, 1, 0, 3]].astype(np.float32) / 255.0)


def blit_left(dst, sp: Sprite, x, cy, op=1.0):
    """Left edge of the ink at x, optical centre at cy."""
    blit(dst, Sprite(sp.px, sp.cx - (sp.cx - _ink_left(sp)), sp.cy), x, cy, op)


def blit_right(dst, sp: Sprite, x, cy, op=1.0):
    blit(dst, Sprite(sp.px, _ink_right(sp), sp.cy), x, cy, op)


def _ink_left(sp: Sprite) -> float:
    cols = np.nonzero(sp.px[..., 3].max(axis=0) > 0.01)[0]
    return float(cols[0]) if cols.size else 0.0


def _ink_right(sp: Sprite) -> float:
    cols = np.nonzero(sp.px[..., 3].max(axis=0) > 0.01)[0]
    return float(cols[-1] + 1) if cols.size else 0.0


# ------------------------------------------------------------------ output frame plan
def frame_plan(cut: str, i: int):
    """[(weight, src_idx, segment)] for output frame i (8-frame centred crossfades at joins)."""
    segs = segments(cut)
    j = next(k for k, s in enumerate(segs) if s.out_f0 <= i < s.out_f0 + s.n)
    s = segs[j]
    plan = [(1.0, s.src_f0 + (i - s.out_f0), s)]
    half = XFADE_FRAMES // 2
    if j > 0 and i < s.out_f0 + half:                      # tail of previous segment fades out
        p = segs[j - 1]
        wb = (i - (s.out_f0 - half) + 0.5) / XFADE_FRAMES
        plan = [(1 - wb, p.src_f0 + (i - p.out_f0), p), (wb, plan[0][1], s)]
    elif j + 1 < len(segs) and i >= s.out_f0 + s.n - half:  # head of next segment fades in
        nx = segs[j + 1]
        f_b = s.out_f0 + s.n
        wb = (i - (f_b - half) + 0.5) / XFADE_FRAMES
        plan = [(1 - wb, plan[0][1], s), (wb, nx.src_f0 + (i - nx.out_f0), nx)]
    return plan


_COMP: Compositor | None = None


def render_out_frame(args) -> bytes:
    cut, lang, i = args
    return render_array(cut, lang, i).tobytes()


def render_array(cut, lang, i) -> np.ndarray:
    plan = frame_plan(cut, i)
    if len(plan) == 1:
        return _COMP.compose(plan[0][1], plan[0][2], lang)
    acc = np.zeros((H, W, 3), np.float32)
    for wgt, src, seg in plan:
        acc += _COMP.compose(src, seg, lang).astype(np.float32) * wgt
    return np.clip(acc + 0.5, 0, 255).astype(np.uint8)


# ------------------------------------------------------------------ placeholder sources
def make_placeholder(workers: int) -> None:
    fdir = PLACEHOLDER_DIR / "frames"
    fdir.mkdir(parents=True, exist_ok=True)
    events = {
        "fps": FPS, "frames": MAIN_FRAMES, "placeholder": True,
        "events": [
            {"t": 0.0, "type": "restart"}, {"t": 17.0, "type": "blink"},
            {"t": 22.0, "type": "window", "targets": ["crystal_3", "crystal_4", "crystal_5"]},
            {"t": 25.5, "type": "select", "target": "crystal_4"},
            {"t": 29.0, "type": "window", "targets": ["crystal_6", "crystal_7", "crystal_8"]},
            {"t": 31.5, "type": "select", "target": "crystal_7"},
        ],
        "calm": [[0.0, 0.15], [6.0, 0.15], [14.0, 0.9], [46.0, 0.95], [60.0, 0.95]],
    }
    (PLACEHOLDER_DIR / "events.json").write_text(json.dumps(events, indent=1))
    adir = PLACEHOLDER_DIR / "audio"
    adir.mkdir(exist_ok=True)
    for n in (60, 30, 15):
        p = adir / f"lumen_{n}.wav"
        if not p.exists():
            with wave.open(str(p), "wb") as wf:
                wf.setnchannels(2)
                wf.setsampwidth(2)
                wf.setframerate(48000)
                wf.writeframes(b"\0" * (48000 * n * 4))
    todo = [i for i in range(MAIN_FRAMES) if not (fdir / f"{i:05d}.png").exists()]
    if todo:
        print(f"placeholder: {len(todo)} kare üretiliyor ...")
        with mp.get_context("fork").Pool(workers) as pool:
            for _ in pool.imap_unordered(_placeholder_frame, todo, chunksize=8):
                pass


_PH_GRID = None


def _placeholder_frame(i: int) -> None:
    global _PH_GRID
    if _PH_GRID is None:
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        _PH_GRID = (xx, yy, np.random.default_rng(1).random((H, W, 1), dtype=np.float32))
    xx, yy, noise = _PH_GRID
    t = i / FPS
    lvl = ease_io(t / 2.0) * (1 - ease_io((t - 55.0) / 1.0))
    top = np.array([0.020, 0.028, 0.055], np.float32)
    bot = np.array([0.045, 0.055, 0.090], np.float32)
    v = (yy / H)[..., None]
    g = top + (bot - top) * v
    g = g * (1 + 0.25 * np.sin(2 * np.pi * (xx / W * 0.7 + t * 0.03))[..., None])
    gx = W * (0.5 + 0.22 * math.sin(t * 0.21))
    gy = H * (0.55 + 0.12 * math.sin(t * 0.13 + 1.0))
    ignite = ease_io((t - 3.0) / 1.5)
    size = 160 + 220 * ease_io((t - 6) / 8)
    d2 = ((xx - gx) ** 2 + (yy - gy) ** 2) / size ** 2
    glow = (np.exp(-d2)[..., None] * np.array(AMBER, np.float32) * (0.9 * ignite)
            + np.exp(-d2 * 12)[..., None] * 0.6 * ignite)
    img = (g + glow) * lvl
    img = np.clip(img * 255 + noise, 0, 255).astype(np.uint8)
    im = Image.fromarray(img)
    d = ImageDraw.Draw(im)
    d.text((60, 120), f"PLACEHOLDER  {i:05d}  t={t:05.2f}", font=font("Inter-Regular", 28),
           fill=(120, 130, 150))
    im.save(PLACEHOLDER_DIR / "frames" / f"{i:05d}.png", compress_level=1)


# ------------------------------------------------------------------ encoding
def wav_duration(p: Path) -> float:
    with wave.open(str(p)) as wf:
        return wf.getnframes() / wf.getframerate()


def encode(cut: str, lang: str, audio_dir: Path, workers: int) -> Path:
    n = sum(s.n for s in segments(cut))
    out = OUT_DIR / f"lumen_trailer_{cut}_{lang}.mp4"
    dur = n / FPS
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-"]
    audio = AUDIO_FOR[cut]
    if audio:
        ap = audio_dir / audio
        if not ap.exists():
            raise SystemExit(f"ses dosyası yok: {ap}")
        ad = wav_duration(ap)
        if abs(ad - dur) > 0.05:
            print(f"UYARI: {ap.name} süresi {ad:.3f} sn, kesim {dur:.3f} sn (kırpılır/sessizlikle doldurulur)")
        cmd += ["-i", str(ap), "-map", "0:v", "-map", "1:a",
                "-af", f"apad,atrim=0:{dur}", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
    else:
        cmd += ["-map", "0:v", "-an"]
    cmd += ["-vf", "scale=out_color_matrix=bt709:out_range=tv",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-preset", "veryfast",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
            "-movflags", "+faststart", "-t", f"{dur}", str(out)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    t0 = time.time()
    with mp.get_context("fork").Pool(workers) as pool:
        for k, buf in enumerate(pool.imap(render_out_frame, [(cut, lang, i) for i in range(n)], chunksize=3)):
            proc.stdin.write(buf)
            if k % 150 == 0:
                print(f"  {out.name}: {k}/{n}  ({time.time() - t0:.0f} sn)", flush=True)
    proc.stdin.close()
    if proc.wait() != 0:
        raise SystemExit(f"ffmpeg hata: {out}")
    print(f"  -> {out}  ({time.time() - t0:.0f} sn)")
    return out


def make_fair(lang: str, audio_dir: Path, workers: int) -> Path:
    src = OUT_DIR / f"lumen_trailer_60_{lang}.mp4"
    out = OUT_DIR / f"lumen_trailer_fair_{lang}.mp4"
    if src.exists():   # identical picture: copy the video stream, drop audio
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-map", "0:v", "-c", "copy",
                        "-an", "-movflags", "+faststart", str(out)], check=True)
        print(f"  -> {out}  (60'tan video kopyası, ses yok)")
        return out
    return encode("fair", lang, audio_dir, workers)


# ------------------------------------------------------------------ main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--placeholder", action="store_true")
    ap.add_argument("--lang", default="all", choices=["tr", "en", "all"])
    ap.add_argument("--cut", default="all", choices=["60", "30", "15", "fair", "all"])
    ap.add_argument("--stills", default=None, help="t1,t2,... (seconds, in the chosen cut's timeline)")
    ap.add_argument("--workers", type=int, default=max(1, mp.cpu_count()))
    args = ap.parse_args()

    if args.placeholder:
        make_placeholder(args.workers)
        frames_dir, ev_path, audio_dir = PLACEHOLDER_DIR / "frames", PLACEHOLDER_DIR / "events.json", PLACEHOLDER_DIR / "audio"
    else:
        frames_dir, ev_path, audio_dir = RENDER_DIR / "frames", RENDER_DIR / "events.json", AUDIO_DIR
        missing = [str(p) for p in (frames_dir / "00000.png", frames_dir / f"{MAIN_FRAMES - 1:05d}.png", ev_path)
                   if not p.exists()]
        if missing:
            raise SystemExit("Girdi eksik (render henüz hazır değil mi?): " + ", ".join(missing)
                             + "\nDenemek için: python compose.py --placeholder")
        n_png = len(list(frames_dir.glob("*.png")))
        if n_png != MAIN_FRAMES:
            print(f"UYARI: {n_png} kare bulundu, beklenen {MAIN_FRAMES}")

    events = load_events(ev_path)
    t0 = time.time()
    eeg = compute_eeg(events)
    print(f"EEG: seed={eeg.seed} ssvep={eeg.ssvep_uv} µV, skor ref ok, kural tetik={eeg.rule_fire} "
          f"({time.time() - t0:.1f} sn)")
    for w, ev in zip(events.windows, eeg.evals):
        if w.select:
            s = [sc for te, sc in ev if te <= w.select_t + 1e-6][-1]
            print("  pencere t=%.2f seçim %s @%.2f: " % (w.t, w.select, w.select_t)
                  + "  ".join(f"{c}={s[c]:.3f}" for c in w.targets))

    global _COMP
    _COMP = Compositor(frames_dir, events, eeg, args.placeholder)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    langs = ["tr", "en"] if args.lang == "all" else [args.lang]

    if args.stills:
        cut = "60" if args.cut == "all" else args.cut
        sd = OUT_DIR / "stills"
        sd.mkdir(exist_ok=True)
        n = sum(s.n for s in segments(cut))
        for lang in langs:
            for ts in args.stills.split(","):
                i = min(n - 1, int(round(float(ts) * FPS)))
                p = sd / f"{cut}_{lang}_t{float(ts):05.2f}.png"
                Image.fromarray(render_array(cut, lang, i)).save(p)
                print("  ", p)
        return

    cuts = ["60", "30", "15", "fair"] if args.cut == "all" else [args.cut]
    t_all = time.time()
    for lang in langs:
        for cut in cuts:
            if cut == "fair":
                make_fair(lang, audio_dir, args.workers)
            else:
                encode(cut, lang, audio_dir, args.workers)
    print(f"bitti: {time.time() - t_all:.0f} sn")


if __name__ == "__main__":
    main()
