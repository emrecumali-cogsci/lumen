#!/usr/bin/env python3
"""Lumen benchmark report generator.

Reads one or more benchmark folders produced by ``Lumen.exe --bench``
(format: docs/BENCHMARK_FORMAT.md, v1) and writes a Markdown report (Turkish)
with PNG charts next to it.

Usage:
    python tools/perf_report.py <benchmark_dir> [<benchmark_dir> ...]
        [--out docs/perf/perf_raporu.md] [--presentmon <csv>]
        [--baseline-pass all_on]

Dependencies: numpy, matplotlib.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import quote

import numpy as np

SUPPORTED_FORMAT_VERSION = 1
MISMATCH_REL_TOL = 0.02  # 2 %
MAX_MISSED_PCT_VSYNC = 0.1  # vsync-on pass/fail: at most 0.1 % of frames may miss a vsync
MIN_RELIABLE_FRAMES = 300
GC_COLUMNS = ("gc0", "gc1", "gc2", "gc_pause_ms", "alloc_kb")
HITCH_FACTOR = 3.0        # a hitch is a frame slower than 3 × the pass median ...
HITCH_MIN_EXTRA_MS = 4.0  # ... and at least 4 ms above it
SHOT_WINDOW_S = 0.25      # frames this soon after a benchmark screenshot are attributed to the screenshot  # below this a pass's stats are too noisy to interpret

# Known passes in contract order, with Turkish descriptions.
KNOWN_PASSES: dict[str, str] = {
    "all_on": "Tüm efektler açık",
    "no_ssao": "SSAO kapalı",
    "no_ssr": "SSR kapalı",
    "no_volfog": "Volumetrik sis kapalı",
    "no_dof": "Alan derinliği (DOF) kapalı",
    "no_glow": "Glow kapalı",
    "minimal": "Tüm efektler kapalı",
}
EFFECT_NAMES: dict[str, str] = {
    "ssao": "SSAO",
    "ssr": "SSR",
    "volfog": "Volumetrik sis",
    "dof": "Alan derinliği (DOF)",
    "glow": "Glow",
}

# Fixed categorical order (validated palette); color follows the pass, never rank.
PASS_COLORS: dict[str, str] = {
    "all_on": "#2a78d6",
    "no_ssao": "#eb6834",
    "no_ssr": "#1baf7a",
    "no_volfog": "#eda100",
    "no_dof": "#e87ba4",
    "no_glow": "#008300",
    "minimal": "#6250d6",
}
EXTRA_COLORS = ["#e34948", "#7a7974", "#a8a7a1", "#3d3c39"]
INK = "#0b0b0b"
INK_2 = "#52514e"
INK_MUTED = "#8a8984"
GRID = "#e4e3de"
BUDGET_COLOR = "#3d3c39"
DPI = 150

DASH = "—"


class BenchmarkError(Exception):
    """User-facing error (message is Turkish and printed as-is)."""


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def fmt(v: Any, nd: int = 2) -> str:
    """Format a number; None / NaN / non-numeric -> em dash."""
    if not _is_num(v):
        return DASH
    return f"{v:.{nd}f}"


def fmt_int(v: Any) -> str:
    if not _is_num(v):
        return DASH
    return str(int(round(v)))


def fmt_pct(v: Any, nd: int = 1, signed: bool = False) -> str:
    """Turkish percent style: %12.3"""
    if not _is_num(v):
        return DASH
    if signed:
        sign = "+" if v > 0 else ("−" if v < 0 else "")
        return f"{sign}%{abs(v):.{nd}f}"
    return f"%{v:.{nd}f}"


def fmt_signed(v: Any, nd: int = 2) -> str:
    if not _is_num(v):
        return DASH
    if v > 0:
        return f"+{v:.{nd}f}"
    if v < 0:
        return f"−{abs(v):.{nd}f}"
    return f"{v:.{nd}f}"


def md_cell(v: Any) -> str:
    """Make arbitrary text safe for a Markdown table cell."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return DASH
    if isinstance(v, float) and not math.isfinite(v):
        return DASH
    if isinstance(v, (list, tuple)):
        if not v:
            return DASH
        v = " × ".join(str(x) for x in v)
    s = str(v).replace("|", "\\|").replace("\n", " ").strip()
    return s or DASH


def md_link_path(target: Path, base_dir: Path) -> str:
    """Relative, URL-encoded, forward-slash link from base_dir to target."""
    try:
        rel = os.path.relpath(target, base_dir)
    except ValueError:  # different drives on Windows
        return target.resolve().as_uri()
    rel = rel.replace(os.sep, "/").replace("\\", "/")
    return quote(rel, safe="/._-~")


def slugify(s: str) -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("._")
    return s or "makine"


def pass_sort_key(pid: str, appearance: dict[str, int]) -> tuple[int, int]:
    order = list(KNOWN_PASSES)
    if pid in KNOWN_PASSES:
        return (0, order.index(pid))
    return (1, appearance.get(pid, 0))


def pass_color(pid: str, all_passes: list[str]) -> str:
    if pid in PASS_COLORS:
        return PASS_COLORS[pid]
    unknown = [p for p in all_passes if p not in PASS_COLORS]
    idx = unknown.index(pid) if pid in unknown else 0
    return EXTRA_COLORS[idx % len(EXTRA_COLORS)]


def pass_label(pid: str) -> str:
    return KNOWN_PASSES.get(pid, "Bilinmeyen geçiş")


def _get(d: Any, *keys: str) -> Any:
    for k in keys:
        if not isinstance(d, dict):
            return None
        d = d.get(k)
    return d


# --------------------------------------------------------------------------
# Statistics
# --------------------------------------------------------------------------

def compute_stats(frame_ms: np.ndarray, gpu_ms: np.ndarray | None = None,
                  refresh_hz: float | None = None) -> dict[str, Any]:
    """Compute the per-pass statistics defined in BENCHMARK_FORMAT.md.

    Returned dict mirrors the summary.json pass object (flat keys).
    """
    ft = np.asarray(frame_ms, dtype=float)
    ft = ft[np.isfinite(ft)]
    n = int(ft.size)
    out: dict[str, Any] = {
        "frames": n, "avg_fps": None, "mean": None, "median": None, "p95": None,
        "p99": None, "max": None, "low_1pct_fps": None, "gpu_ms_mean": None,
        "missed_frames": None, "missed_pct": None,
    }
    if n == 0:
        return out
    total = float(ft.sum())
    out["avg_fps"] = 1000.0 * n / total if total > 0 else None
    out["mean"] = float(ft.mean())
    out["median"] = float(np.median(ft))
    out["p95"] = float(np.percentile(ft, 95))
    out["p99"] = float(np.percentile(ft, 99))
    out["max"] = float(ft.max())
    k = max(1, int(math.ceil(n * 0.01)))
    worst = np.sort(ft)[-k:]
    wm = float(worst.mean())
    out["low_1pct_fps"] = 1000.0 / wm if wm > 0 else None
    if gpu_ms is not None:
        g = np.asarray(gpu_ms, dtype=float)
        g = g[np.isfinite(g)]
        if g.size:
            out["gpu_ms_mean"] = float(g.mean())
    if _is_num(refresh_hz) and refresh_hz > 0:
        limit = 1.5 * (1000.0 / refresh_hz)
        missed = int(np.count_nonzero(ft > limit))
        out["missed_frames"] = missed
        out["missed_pct"] = 100.0 * missed / n
    return out


def stats_from_summary(p: dict[str, Any]) -> dict[str, Any]:
    fm = p.get("frame_ms") if isinstance(p.get("frame_ms"), dict) else {}
    return {
        "frames": p.get("frames"), "avg_fps": p.get("avg_fps"),
        "mean": fm.get("mean"), "median": fm.get("median"), "p95": fm.get("p95"),
        "p99": fm.get("p99"), "max": fm.get("max"),
        "low_1pct_fps": p.get("low_1pct_fps"), "gpu_ms_mean": p.get("gpu_ms_mean"),
        "missed_frames": p.get("missed_frames"), "missed_pct": p.get("missed_pct"),
    }


# field -> (Turkish label, absolute tolerance)
CHECK_FIELDS: dict[str, tuple[str, float]] = {
    "frames": ("kare sayısı", 1.0),
    "avg_fps": ("ort. FPS", 0.05),
    "mean": ("ortalama ms", 0.005),
    "median": ("medyan ms", 0.005),
    "p95": ("p95 ms", 0.005),
    "p99": ("p99 ms", 0.005),
    "max": ("maks ms", 0.005),
    "low_1pct_fps": ("%1 low FPS", 0.05),
    "gpu_ms_mean": ("GPU ms", 0.005),
    "missed_frames": ("kaçan kare", 1.0),
    "missed_pct": ("kaçan kare %", 0.02),
}


@dataclass
class Mismatch:
    pass_id: str
    field: str
    summary_value: Any
    computed_value: Any
    rel_diff: float | None  # None when one side is null


def cross_check(pass_id: str, summary: dict[str, Any], computed: dict[str, Any],
                rel_tol: float = MISMATCH_REL_TOL) -> list[Mismatch]:
    """Compare summary.json values with values recomputed from frames.csv."""
    out: list[Mismatch] = []
    for key, (_label, abs_tol) in CHECK_FIELDS.items():
        s, c = summary.get(key), computed.get(key)
        s_ok, c_ok = _is_num(s), _is_num(c)
        if not s_ok and not c_ok:
            continue
        if s_ok != c_ok:
            out.append(Mismatch(pass_id, key, s, c, None))
            continue
        diff = abs(float(s) - float(c))
        scale = max(abs(float(s)), abs(float(c)))
        rel = diff / scale if scale > 0 else 0.0
        if diff > max(rel_tol * scale, abs_tol):
            out.append(Mismatch(pass_id, key, s, c, rel))
    return out


# --------------------------------------------------------------------------
# Loading
# --------------------------------------------------------------------------

@dataclass
class PassFrames:
    t_s: np.ndarray
    frame_ms: np.ndarray
    cpu_ms: np.ndarray
    gpu_ms: np.ndarray
    calm: np.ndarray
    # Optional GC diagnostics (format v1, optional columns; NaN when absent in older recordings).
    gc0: np.ndarray | None = None
    gc1: np.ndarray | None = None
    gc2: np.ndarray | None = None
    gc_pause_ms: np.ndarray | None = None
    alloc_kb: np.ndarray | None = None


@dataclass
class PassResult:
    id: str
    stats: dict[str, Any]
    source: str  # "frames.csv" or "summary.json"
    frames: PassFrames | None
    summary: dict[str, Any] | None


@dataclass
class Benchmark:
    path: Path
    summary: dict[str, Any]
    passes: list[PassResult]
    warnings: list[str] = field(default_factory=list)
    mismatches: list[Mismatch] = field(default_factory=list)
    presentmon: "PresentMonData | None" = None

    @property
    def machine(self) -> str:
        m = self.summary.get("machine")
        return str(m) if m else self.path.name

    @property
    def system(self) -> dict[str, Any]:
        s = self.summary.get("system")
        return s if isinstance(s, dict) else {}

    @property
    def refresh_hz(self) -> float | None:
        r = self.system.get("refresh_hz")
        return float(r) if _is_num(r) and r > 0 else None

    @property
    def budget_ms(self) -> float | None:
        r = self.refresh_hz
        return 1000.0 / r if r else None

    def get(self, pid: str) -> PassResult | None:
        for p in self.passes:
            if p.id == pid:
                return p
        return None


def resolve_benchmark_dir(path: str | Path) -> Path:
    """Validate a benchmark folder; accept a parent with exactly one benchmark."""
    p = Path(path).expanduser()
    if not p.exists():
        raise BenchmarkError(f"Klasör bulunamadı: {p}")
    if p.is_file():
        if p.name.lower() in ("summary.json", "frames.csv"):
            p = p.parent
        else:
            raise BenchmarkError(
                f"Bu bir dosya, benchmark klasörü değil: {p}\n"
                "  summary.json ve frames.csv içeren klasörün yolunu verin.")
    has_summary = (p / "summary.json").is_file()
    has_frames = (p / "frames.csv").is_file()
    if has_summary and has_frames:
        return p
    if has_summary or has_frames:
        missing = "frames.csv" if has_summary else "summary.json"
        raise BenchmarkError(
            f"Eksik benchmark klasörü: {p}\n  '{missing}' bulunamadı "
            "(bkz. docs/BENCHMARK_FORMAT.md). Oyun yarıda kapanmış olabilir.")
    candidates = sorted(d for d in p.iterdir()
                        if d.is_dir() and (d / "summary.json").is_file()
                        and (d / "frames.csv").is_file())
    if len(candidates) == 1:
        return candidates[0]
    if candidates:
        names = "\n".join(f"    {c}" for c in candidates)
        raise BenchmarkError(
            f"{p} içinde birden fazla benchmark var; hangisini istediğinizi belirtin "
            f"(hepsini ayrı argüman olarak verebilirsiniz):\n{names}")
    raise BenchmarkError(
        f"Benchmark klasörü değil: {p}\n  İçinde summary.json ve frames.csv yok. "
        "Oyun bitince konsola yazdığı 'benchmark_<makine>_<tarih>' klasörünü verin.")


def load_summary(path: Path) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        raise BenchmarkError(f"summary.json okunamadı ({path}): satır {e.lineno}: {e.msg}") from e
    if not isinstance(data, dict):
        raise BenchmarkError(f"summary.json beklenen biçimde değil (nesne olmalı): {path}")
    return data


def _to_float(s: str | None) -> float:
    if s is None:
        return math.nan
    s = s.strip()
    if not s or s.lower() in ("null", "nan", "na", "none", "n/a"):
        return math.nan
    try:
        return float(s)
    except ValueError:
        return math.nan


def load_frames(path: Path) -> tuple[dict[str, PassFrames], list[str], list[str]]:
    """Parse frames.csv. Returns (passes, appearance order, warnings)."""
    warnings: list[str] = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        header_line = f.readline()
        if not header_line.strip():
            raise BenchmarkError(f"frames.csv boş: {path}")
        if ";" in header_line and "," not in header_line:
            raise BenchmarkError(
                f"frames.csv noktalı virgülle ayrılmış görünüyor: {path}\n"
                "  Sözleşmeye göre ayırıcı virgül, ondalık ayırıcı nokta olmalı "
                "(oyun tarafında bölgesel ayar hatası olabilir).")
        f.seek(0)
        reader = csv.DictReader(f)
        cols = [c.strip() for c in (reader.fieldnames or [])]
        reader.fieldnames = cols
        for req in ("pass", "frame_ms"):
            if req not in cols:
                raise BenchmarkError(
                    f"frames.csv içinde zorunlu '{req}' sütunu yok: {path}\n"
                    f"  Bulunan sütunlar: {', '.join(cols) or '(yok)'}")
        for opt in ("frame", "t_s", "cpu_process_ms", "gpu_ms", "calm"):
            if opt not in cols:
                warnings.append(f"frames.csv içinde '{opt}' sütunu yok.")
        raw: dict[str, dict[str, list[float]]] = {}
        order: list[str] = []
        bad = 0
        for row in reader:
            pid = (row.get("pass") or "").strip()
            ft = _to_float(row.get("frame_ms"))
            if not pid or not math.isfinite(ft):
                bad += 1
                continue
            if pid not in raw:
                raw[pid] = {"t_s": [], "frame_ms": [], "cpu": [], "gpu": [], "calm": [],
                            "gc0": [], "gc1": [], "gc2": [], "gc_pause_ms": [], "alloc_kb": []}
                order.append(pid)
            d = raw[pid]
            d["t_s"].append(_to_float(row.get("t_s")))
            d["frame_ms"].append(ft)
            d["cpu"].append(_to_float(row.get("cpu_process_ms")))
            d["gpu"].append(_to_float(row.get("gpu_ms")))
            d["calm"].append(_to_float(row.get("calm")))
            for gk in GC_COLUMNS:
                d[gk].append(_to_float(row.get(gk)))
    if bad:
        warnings.append(f"frames.csv içinde {bad} satır geçersiz (boş geçiş adı veya frame_ms) ve atlandı.")
    out: dict[str, PassFrames] = {}
    for pid, d in raw.items():
        fm = np.array(d["frame_ms"], dtype=float)
        t = np.array(d["t_s"], dtype=float)
        if not np.all(np.isfinite(t)):
            t = np.cumsum(fm) / 1000.0
        gc = {gk: np.array(d[gk], dtype=float) for gk in GC_COLUMNS}
        gc = {gk: (a if np.any(np.isfinite(a)) else None) for gk, a in gc.items()}
        out[pid] = PassFrames(t, fm, np.array(d["cpu"]), np.array(d["gpu"]), np.array(d["calm"]), **gc)
    return out, order, warnings


def load_benchmark(path: str | Path, rel_tol: float = MISMATCH_REL_TOL) -> Benchmark:
    bdir = resolve_benchmark_dir(path)
    summary = load_summary(bdir / "summary.json")
    warnings: list[str] = []
    fv = summary.get("format_version")
    if fv != SUPPORTED_FORMAT_VERSION:
        warnings.append(f"format_version = {fv!r}; bu araç v{SUPPORTED_FORMAT_VERSION} için yazıldı. "
                        "Sonuçlar yanlış olabilir.")
    frames, order, fw = load_frames(bdir / "frames.csv")
    warnings += fw

    sum_passes: dict[str, dict[str, Any]] = {}
    raw_passes = summary.get("passes")
    if not isinstance(raw_passes, list):
        warnings.append("summary.json içinde 'passes' listesi yok; yalnızca frames.csv kullanıldı.")
        raw_passes = []
    for p in raw_passes:
        if isinstance(p, dict) and p.get("id"):
            sum_passes[str(p["id"])] = p
            if p["id"] not in order:
                order.append(str(p["id"]))

    appearance = {pid: i for i, pid in enumerate(order)}
    refresh = summary.get("system", {}).get("refresh_hz") if isinstance(summary.get("system"), dict) else None
    refresh = float(refresh) if _is_num(refresh) and refresh > 0 else None

    results: list[PassResult] = []
    mismatches: list[Mismatch] = []
    for pid in sorted(order, key=lambda x: pass_sort_key(x, appearance)):
        sp = sum_passes.get(pid)
        fr = frames.get(pid)
        if fr is not None:
            st = compute_stats(fr.frame_ms, fr.gpu_ms, refresh)
            if sp is not None:
                mismatches += cross_check(pid, stats_from_summary(sp), st, rel_tol)
            else:
                warnings.append(f"'{pid}' geçişi frames.csv'de var ama summary.json'da yok.")
            results.append(PassResult(pid, st, "frames.csv", fr, sp))
            if len(fr.frame_ms) < MIN_RELIABLE_FRAMES:
                warnings.append(f"'{pid}' geçişinde yalnızca {len(fr.frame_ms)} kare ölçüldü "
                                f"(güvenilir sonuç için en az {MIN_RELIABLE_FRAMES}); bu geçişin "
                                "istatistikleri ve efekt maliyetleri yorumlanmamalı. "
                                "Daha uzun --bench-duration ile ya da gerçek bir GPU'da tekrar çalıştırın.")
        else:
            warnings.append(f"'{pid}' geçişi summary.json'da var ama frames.csv'de kare yok; "
                            "tablodaki değerler summary.json'dan alındı.")
            results.append(PassResult(pid, stats_from_summary(sp or {}), "summary.json", None, sp))
        if pid not in KNOWN_PASSES:
            warnings.append(f"'{pid}' sözleşmede tanımlı olmayan bir geçiş; rapora yine de eklendi.")
    if not results:
        raise BenchmarkError(f"Hiç geçiş verisi bulunamadı: {bdir}")
    return Benchmark(bdir, summary, results, warnings, mismatches)


# --------------------------------------------------------------------------
# PresentMon
# --------------------------------------------------------------------------

# Logical name -> candidate column names (matched case-insensitively, first wins).
PM_COLUMNS: dict[str, list[str]] = {
    "app": ["Application", "ProcessName"],
    "frame": ["MsBetweenPresents", "FrameTime"],
    "displayed": ["MsBetweenDisplayChange", "DisplayedTime"],
    "dropped": ["Dropped"],
    "gpu": ["MsGPUActive", "MsGPUBusy", "GPUBusy", "GPUTime"],
    "time": ["TimeInSeconds", "CPUStartTime"],
}
PM_NEW_MARKERS = {"frametime", "displayedtime", "gpubusy", "cpustarttime", "cpubusy"}


@dataclass
class PresentMonData:
    path: Path
    schema: str  # Turkish description
    columns_used: dict[str, str]
    application: str | None
    frame_ms: np.ndarray
    displayed_ms: np.ndarray | None  # NaN = not displayed
    dropped: int | None
    gpu_ms: np.ndarray | None
    warnings: list[str] = field(default_factory=list)

    def displayed_stats(self) -> dict[str, Any] | None:
        if self.displayed_ms is None:
            return None
        d = self.displayed_ms[np.isfinite(self.displayed_ms) & (self.displayed_ms > 0)]
        if d.size == 0:
            return None
        return compute_stats(d)


def parse_presentmon(path: str | Path, process_hints: Iterable[str] = ("lumen", "godot")) -> PresentMonData:
    p = Path(path)
    if not p.is_file():
        raise BenchmarkError(f"PresentMon CSV bulunamadı: {p}")
    warnings: list[str] = []
    with open(p, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        cols = [c.strip() for c in (reader.fieldnames or [])]
        reader.fieldnames = cols
        rows = list(reader)
    lower = {c.lower(): c for c in cols}
    used: dict[str, str] = {}
    for logical, cands in PM_COLUMNS.items():
        for c in cands:
            if c.lower() in lower:
                used[logical] = lower[c.lower()]
                break
    if "frame" not in used:
        raise BenchmarkError(
            f"PresentMon CSV'sinde kare süresi sütunu yok: {p}\n"
            f"  Beklenen: {' / '.join(PM_COLUMNS['frame'])}. Bulunan: {', '.join(cols[:12])}...")
    is_new = any(c.lower() in PM_NEW_MARKERS for c in cols)
    schema = ("yeni şema (PresentMon 2.x: FrameTime/DisplayedTime)" if is_new
              else "eski şema (PresentMon 1.x: MsBetweenPresents/MsBetweenDisplayChange)")

    app = None
    if "app" in used and rows:
        counts: dict[str, int] = {}
        for r in rows:
            a = (r.get(used["app"]) or "").strip()
            counts[a] = counts.get(a, 0) + 1
        if len(counts) > 1:
            hinted = [a for a in counts if any(h in a.lower() for h in process_hints)]
            if hinted:
                app = max(hinted, key=lambda a: counts[a])
            else:
                app = max(counts, key=lambda a: counts[a])
                warnings.append(f"PresentMon CSV'sinde birden fazla süreç var; Lumen/Godot bulunamadı, "
                                f"en çok kareye sahip '{app}' kullanıldı.")
            rows = [r for r in rows if (r.get(used["app"]) or "").strip() == app]
        else:
            app = next(iter(counts)) or None

    def col(logical: str) -> np.ndarray | None:
        if logical not in used:
            return None
        return np.array([_to_float(r.get(used[logical])) for r in rows], dtype=float)

    frame = col("frame")
    assert frame is not None
    valid = np.isfinite(frame) & (frame > 0)
    if not valid.any():
        raise BenchmarkError(f"PresentMon CSV'sinde geçerli kare süresi yok: {p}")
    displayed = col("displayed")
    gpu = col("gpu")
    dropped_arr = col("dropped")
    dropped: int | None = None
    if dropped_arr is not None:
        dropped = int(np.nansum(dropped_arr[valid] > 0))
    elif displayed is not None:
        # New schema: a frame that never reached the screen has NA / 0 DisplayedTime.
        d = displayed[valid]
        dropped = int(np.count_nonzero(~np.isfinite(d) | (d <= 0)))
    if displayed is None:
        warnings.append("PresentMon CSV'sinde ekrana yansıma sütunu yok "
                        "(MsBetweenDisplayChange / DisplayedTime); yalnızca present aralıkları raporlandı.")
    return PresentMonData(
        path=p, schema=schema, columns_used=used, application=app,
        frame_ms=frame[valid],
        displayed_ms=displayed[valid] if displayed is not None else None,
        dropped=dropped,
        gpu_ms=gpu[valid] if gpu is not None else None,
        warnings=warnings,
    )


def find_presentmon_in_dir(bdir: Path) -> Path | None:
    cands = sorted(c for c in bdir.iterdir()
                   if c.is_file() and c.suffix.lower() == ".csv" and c.name.lower().startswith("presentmon"))
    return cands[0] if cands else None


# --------------------------------------------------------------------------
# Effect cost & verdict
# --------------------------------------------------------------------------

@dataclass
class EffectCost:
    effect: str  # e.g. "ssao"
    pass_id: str  # e.g. "no_ssao"
    cost_ms: float | None
    cost_pct: float | None
    gpu_cost_ms: float | None


def effect_costs(b: Benchmark, baseline: str = "all_on") -> list[EffectCost]:
    """baseline mean frame ms minus no_<x> mean frame ms, sorted descending."""
    base = b.get(baseline)
    if base is None:
        return []
    bm = base.stats.get("mean")
    bg = base.stats.get("gpu_ms_mean")
    out: list[EffectCost] = []
    for p in b.passes:
        if not p.id.startswith("no_") or p.id == baseline:
            continue
        m = p.stats.get("mean")
        g = p.stats.get("gpu_ms_mean")
        cost = bm - m if _is_num(bm) and _is_num(m) else None
        pct = 100.0 * cost / bm if cost is not None and bm else None
        gcost = bg - g if _is_num(bg) and _is_num(g) else None
        out.append(EffectCost(p.id[3:], p.id, cost, pct, gcost))
    out.sort(key=lambda e: (e.cost_ms is not None, e.cost_ms if e.cost_ms is not None else 0), reverse=True)
    return out


def effect_name(e: str) -> str:
    return EFFECT_NAMES.get(e, e)


def is_vsync_capped(b: Benchmark, baseline: str = "all_on") -> bool:
    """True if vsync is on and frame times sit at the refresh interval."""
    vs = str(b.system.get("vsync") or "").lower()
    if vs in ("disabled", "off", "false", "0") or b.budget_ms is None:
        return False
    base = b.get(baseline)
    if base is None or not _is_num(base.stats.get("median")):
        return False
    return abs(base.stats["median"] - b.budget_ms) / b.budget_ms < 0.03


@dataclass
class Verdict:
    ok: bool | None
    headline: str
    detail: str


def budget_verdict(b: Benchmark, baseline: str = "all_on") -> Verdict:
    base = b.get(baseline)
    budget = b.budget_ms
    if base is None:
        return Verdict(None, "Değerlendirilemedi", f"'{baseline}' geçişi bu benchmark'ta yok.")
    p99 = base.stats.get("p99")
    if budget is None:
        return Verdict(None, "Değerlendirilemedi",
                       "Ekran yenileme hızı (refresh_hz) bilinmiyor; kare bütçesi hesaplanamadı.")
    if not _is_num(p99):
        return Verdict(None, "Değerlendirilemedi", f"'{baseline}' geçişinin p99 değeri yok.")
    hz = b.refresh_hz
    vs = str(b.system.get("vsync") or "").lower()
    if vs and vs not in ("disabled", "off", "false", "0"):
        # With vsync on, frame times are locked to the refresh interval, so roughly half of the frames
        # land a few hundred µs above the budget and p99 is meaningless. Judge by missed vsyncs instead.
        missed = base.stats.get("missed_pct")
        n_missed = base.stats.get("missed_frames")
        if not _is_num(missed):
            return Verdict(None, "Değerlendirilemedi", "VSync açık ama kaçan kare oranı hesaplanamadı.")
        if missed <= MAX_MISSED_PCT_VSYNC:
            return Verdict(True, "Hedef karşılandı",
                           f"VSync açık: `{baseline}` geçişinde kaçan kare {fmt_int(n_missed)} "
                           f"(%{missed:.2f} ≤ %{MAX_MISSED_PCT_VSYNC:g}). p99 ({p99:.2f} ms) VSync açıkken "
                           "ölçüt olarak kullanılmaz.")
        return Verdict(False, "Hedef karşılanmadı",
                       f"VSync açık: `{baseline}` geçişinde kaçan kare {fmt_int(n_missed)} "
                       f"(%{missed:.2f} > %{MAX_MISSED_PCT_VSYNC:g}).")
    ratio = 100.0 * p99 / budget
    if p99 <= budget:
        return Verdict(True, "Hedef karşılandı",
                       f"`{baseline}` geçişinde karelerin %99'u {hz:g} Hz için {budget:.2f} ms "
                       f"kare bütçesinin içinde (p99 = {p99:.2f} ms, bütçe kullanımı %{ratio:.0f}).")
    return Verdict(False, "Hedef karşılanmadı",
                   f"`{baseline}` geçişinde p99 = {p99:.2f} ms; {hz:g} Hz için {budget:.2f} ms "
                   f"kare bütçesini %{ratio - 100:.0f} aşıyor. Karelerin %1'inden fazlası bütçeyi aşıyor.")


# --------------------------------------------------------------------------
# Charts
# --------------------------------------------------------------------------

def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "font.size": 9.5,
        "axes.edgecolor": INK_MUTED,
        "axes.labelcolor": INK_2,
        "axes.titlecolor": INK,
        "axes.titlesize": 11,
        "axes.titleweight": "bold",
        "axes.titlelocation": "left",
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "grid.color": GRID,
        "grid.linewidth": 0.8,
        "xtick.color": INK_2,
        "ytick.color": INK_2,
        "legend.frameon": False,
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "savefig.facecolor": "white",
    })
    return plt


def _budget_line(ax, budget: float | None, horizontal: bool = True, label: bool = True) -> None:
    if budget is None:
        return
    if horizontal:
        ax.axhline(budget, color=BUDGET_COLOR, lw=1, ls=(0, (4, 3)), zorder=3)
        if label:
            ax.annotate(f"bütçe {budget:.2f} ms", xy=(1, budget), xycoords=("axes fraction", "data"),
                        xytext=(-2, 3), textcoords="offset points", ha="right", va="bottom",
                        fontsize=8, color=BUDGET_COLOR)
    else:
        ax.axvline(budget, color=BUDGET_COLOR, lw=1, ls=(0, (4, 3)), zorder=3)
        if label:
            ax.annotate(f"bütçe {budget:.2f} ms", xy=(budget, 0.02), xycoords=("data", "axes fraction"),
                        xytext=(4, 0), textcoords="offset points", ha="left", va="bottom",
                        fontsize=8, color=BUDGET_COLOR)


def chart_frametime(b: Benchmark, out: Path) -> Path | None:
    plt = _plt()
    passes = [p for p in b.passes if p.frames is not None]
    if not passes:
        return None
    ids = [p.id for p in b.passes]
    budget = b.budget_ms
    hi = max(float(np.percentile(p.frames.frame_ms, 99.9)) for p in passes)
    top = max(hi * 1.25, (budget or 0) * 1.6)
    lo = min(float(np.percentile(p.frames.frame_ms, 0.1)) for p in passes)
    bottom = max(0.0, min(lo * 0.85, (budget or lo) * 0.85))
    n = len(passes)
    fig, axes = plt.subplots(n, 1, figsize=(10, 0.4 + 1.25 * n), sharex=True, sharey=True, squeeze=False)
    axes = axes[:, 0]
    for ax, p in zip(axes, passes):
        t, ft = p.frames.t_s, p.frames.frame_ms
        c = pass_color(p.id, ids)
        ax.plot(t, np.minimum(ft, top), color=c, lw=0.6)
        clipped = ft > top
        side = f"{p.id}\nort. {fmt(p.stats.get('mean'))} ms\np99 {fmt(p.stats.get('p99'))} ms"
        if clipped.any():
            ax.plot(t[clipped], np.full(clipped.sum(), top), ls="none", marker="v", ms=4,
                    color=INK_2, clip_on=False)
            side += f"\n▼ {int(clipped.sum())} kare > {top:.0f} ms"
        _budget_line(ax, budget, label=False)
        ax.set_ylim(bottom, top)
        ax.text(1.008, 0.5, side, transform=ax.transAxes, fontsize=8, color=INK,
                va="center", ha="left", linespacing=1.3)
        ax.grid(axis="x", visible=False)
        ax.margins(x=0)
    axes[-1].set_xlabel("Geçiş içi süre (sn)")
    if budget is not None:
        axes[0].annotate(f"- - -  kare bütçesi {budget:.2f} ms ({b.refresh_hz:g} Hz)", xy=(1, 1),
                         xycoords="axes fraction", xytext=(0, 4), textcoords="offset points",
                         ha="right", va="bottom", fontsize=8, color=BUDGET_COLOR)
    fig.supylabel("Kare süresi (ms)", color=INK_2, fontsize=9.5, x=0.01)
    fig.suptitle(f"Zaman içinde kare süresi — {b.machine}", x=0.06, ha="left",
                 fontsize=12, fontweight="bold", color=INK)
    fig.tight_layout(rect=(0.02, 0, 0.88, 0.98))
    fig.savefig(out, dpi=DPI)
    plt.close(fig)
    return out


def chart_cdf(b: Benchmark, out: Path) -> Path | None:
    plt = _plt()
    passes = [p for p in b.passes if p.frames is not None]
    if not passes:
        return None
    ids = [p.id for p in b.passes]
    fig, ax = plt.subplots(figsize=(10, 4.8))
    lo = min(float(np.percentile(p.frames.frame_ms, 0.5)) for p in passes)
    hi = max(float(np.percentile(p.frames.frame_ms, 99.5)) for p in passes)
    if b.budget_ms:
        hi = max(hi, b.budget_ms * 1.1)
        lo = min(lo, b.budget_ms * 0.9)
    span = hi - lo
    for p in passes:
        ft = np.sort(p.frames.frame_ms)
        y = np.arange(1, ft.size + 1) / ft.size * 100
        ax.plot(ft, y, color=pass_color(p.id, ids), lw=2 if p.id == "all_on" else 1.5,
                label=f"{p.id} (p99 {fmt(p.stats.get('p99'))} ms)")
    _budget_line(ax, b.budget_ms, horizontal=False)
    ax.axhline(99, color=INK_MUTED, lw=0.8, ls=":")
    ax.annotate("p99", xy=(0, 99), xycoords=("axes fraction", "data"), xytext=(2, -10),
                textcoords="offset points", fontsize=8, color=INK_MUTED)
    ax.set_xlim(lo - 0.03 * span, hi + 0.03 * span)
    ax.set_ylim(0, 100.5)
    ax.set_xlabel("Kare süresi (ms)")
    ax.set_ylabel("Bu süre veya daha kısa kareler (%)")
    ax.set_title(f"Kare süresi dağılımı (birikimli) — {b.machine}")
    ax.legend(loc="center left", bbox_to_anchor=(1.01, 0.5), fontsize=8.5, labelcolor=INK)
    fig.tight_layout()
    fig.savefig(out, dpi=DPI)
    plt.close(fig)
    return out


def chart_effect_cost(b: Benchmark, costs: list[EffectCost], baseline: str, out: Path) -> Path | None:
    costs = [c for c in costs if c.cost_ms is not None]
    if not costs:
        return None
    plt = _plt()
    ids = [p.id for p in b.passes]
    fig, ax = plt.subplots(figsize=(8.5, 0.9 + 0.55 * len(costs)))
    names = [effect_name(c.effect) for c in costs][::-1]
    vals = [c.cost_ms for c in costs][::-1]
    pcts = [c.cost_pct for c in costs][::-1]
    colors = [pass_color(c.pass_id, ids) if c.cost_ms > 0 else "#c9c8c2" for c in costs][::-1]
    ax.barh(names, vals, color=colors, height=0.6, zorder=2)
    vmax = max(max(vals), 0)
    vmin = min(min(vals), 0)
    pad = (vmax - vmin) * 0.02 or 0.05
    for i, (v, pc) in enumerate(zip(vals, pcts)):
        txt = f"{fmt_signed(v)} ms ({fmt_pct(pc)})"
        ax.text(v + (pad if v >= 0 else -pad), i, txt, va="center",
                ha="left" if v >= 0 else "right", fontsize=8.5, color=INK)
    ax.axvline(0, color=INK_MUTED, lw=0.8)
    ax.set_xlim(vmin - (vmax - vmin) * (0.35 if vmin < 0 else 0.02), vmax + (vmax - vmin) * 0.35 + 0.01)
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    ax.set_xlabel(f"Ek kare süresi (ms) — `{baseline}` ile efekt kapalı geçiş arası fark".replace("`", ""))
    ax.set_title(f"Efektlerin kare süresi maliyeti — {b.machine}")
    fig.tight_layout()
    fig.savefig(out, dpi=DPI)
    plt.close(fig)
    return out


def chart_presentmon(b: Benchmark, out: Path) -> Path | None:
    pm = b.presentmon
    game = [p.frames.frame_ms for p in b.passes if p.frames is not None]
    if pm is None or not game:
        return None
    plt = _plt()
    fig, ax = plt.subplots(figsize=(10, 4.2))
    # (label, data, color, linewidth, linestyle): wide line underneath so overlapping curves stay visible
    series = [("Oyun (frames.csv, tüm geçişler)", np.concatenate(game), "#86b6ef", 4.5, "-"),
              ("PresentMon — present aralığı", pm.frame_ms, "#eb6834", 1.6, "-")]
    if pm.displayed_ms is not None:
        d = pm.displayed_ms[np.isfinite(pm.displayed_ms) & (pm.displayed_ms > 0)]
        if d.size:
            series.append(("PresentMon — ekrana yansıyan", d, "#008300", 1.4, (0, (5, 3))))
    lo = min(float(np.percentile(sr[1], 0.5)) for sr in series)
    hi = max(float(np.percentile(sr[1], 99.5)) for sr in series)
    if b.budget_ms:
        hi = max(hi, b.budget_ms * 1.1)
    for name, s, c, lw, ls in series:
        s = np.sort(s)
        ax.plot(s, np.arange(1, s.size + 1) / s.size * 100, color=c, lw=lw, ls=ls, label=name)
    _budget_line(ax, b.budget_ms, horizontal=False)
    span = hi - lo
    ax.set_xlim(lo - 0.03 * span, hi + 0.03 * span)
    ax.set_ylim(0, 100.5)
    ax.set_xlabel("Kare süresi (ms)")
    ax.set_ylabel("Bu süre veya daha kısa kareler (%)")
    ax.set_title(f"Oyun ölçümü ve PresentMon karşılaştırması — {b.machine}")
    ax.legend(loc="upper left", fontsize=8.5, labelcolor=INK)
    fig.tight_layout()
    fig.savefig(out, dpi=DPI)
    plt.close(fig)
    return out


def chart_machines(benches: list[Benchmark], baseline: str, out: Path) -> Path | None:
    rows = []
    for b in benches:
        p = b.get(baseline)
        if p is not None and _is_num(p.stats.get("p99")):
            rows.append((b, p))
    if not rows:
        return None
    plt = _plt()
    labels = _unique_labels(benches)
    fig, ax = plt.subplots(figsize=(9, 1.0 + 0.6 * len(rows)))
    names = [labels[id(b)] for b, _ in rows][::-1]
    p99 = [p.stats["p99"] for _, p in rows][::-1]
    budgets = [b.budget_ms for b, _ in rows][::-1]
    colors = []
    for v, bud in zip(p99, budgets):
        colors.append("#2a78d6" if bud is None or v <= bud else "#e34948")
    ax.barh(names, p99, color=colors, height=0.55, zorder=2)
    xmax = max(p99 + [bb for bb in budgets if bb]) * 1.3
    for i, (v, bud) in enumerate(zip(p99, budgets)):
        if bud:
            ax.plot([bud, bud], [i - 0.38, i + 0.38], color=BUDGET_COLOR, lw=1.6, zorder=3)
        tag = "" if bud is None else (" — hedefte" if v <= bud else " — hedef aşıldı")
        ax.text(max(v, bud or 0) + xmax * 0.015, i, f"{v:.2f} ms{tag}", va="center", fontsize=8.5, color=INK)
    ax.set_xlim(0, xmax)
    ax.grid(axis="y", visible=False)
    ax.tick_params(axis="y", length=0)
    ax.set_xlabel(f"{baseline} p99 kare süresi (ms) — dikey çizgi: makinenin kare bütçesi")
    ax.set_title("Makineler arası p99 kare süresi")
    fig.tight_layout()
    fig.savefig(out, dpi=DPI)
    plt.close(fig)
    return out


def _unique_labels(benches: list[Benchmark]) -> dict[int, str]:
    names = [b.machine for b in benches]
    out = {}
    for b in benches:
        out[id(b)] = b.machine if names.count(b.machine) == 1 else f"{b.machine} ({b.path.name})"
    return out


# --------------------------------------------------------------------------
# Markdown
# --------------------------------------------------------------------------

def _table(headers: list[str], rows: list[list[str]], align: list[str] | None = None) -> str:
    align = align or ["l"] + ["r"] * (len(headers) - 1)
    sep = ["---:" if a == "r" else (":---:" if a == "c" else "---") for a in align]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(sep) + " |"]
    lines += ["| " + " | ".join(r) + " |" for r in rows]
    return "\n".join(lines)


def _system_table(b: Benchmark) -> str:
    s = b.system
    st = b.summary.get("settings") if isinstance(b.summary.get("settings"), dict) else {}
    res = s.get("resolution")
    res_s = f"{res[0]} × {res[1]}" if isinstance(res, list) and len(res) == 2 else md_cell(res)
    hz = s.get("refresh_hz")
    rows = [
        ("Makine", b.summary.get("machine")),
        ("İşletim sistemi", s.get("os")),
        ("CPU", s.get("cpu")),
        ("CPU çekirdek", s.get("cpu_cores")),
        ("RAM (GB)", fmt(s.get("ram_gb"), 1) if s.get("ram_gb") is not None else None),
        ("GPU", s.get("gpu")),
        ("GPU üreticisi", s.get("gpu_vendor")),
        ("GPU sürücüsü", s.get("gpu_driver")),
        ("Render yöntemi", s.get("rendering_method")),
        ("Render sürücüsü", s.get("rendering_driver")),
        ("Çözünürlük", res_s),
        ("Pencere modu", s.get("window_mode")),
        ("Yenileme hızı", f"{hz:g} Hz" if _is_num(hz) else None),
        ("Kare bütçesi", f"{b.budget_ms:.2f} ms" if b.budget_ms else None),
        ("VSync", s.get("vsync")),
        ("Oyun sürümü", b.summary.get("game_version")),
        ("Oluşturulma (UTC)", b.summary.get("created_utc")),
        ("Geçiş süresi / ısınma", f"{md_cell(st.get('duration_s'))} sn / {md_cell(st.get('warmup_s'))} sn"
         if st else None),
        ("Tohum (seed)", st.get("seed")),
        ("Format sürümü", b.summary.get("format_version")),
    ]
    return _table(["Alan", "Değer"], [[k, md_cell(v)] for k, v in rows], ["l", "l"])


def _pass_table(b: Benchmark) -> str:
    budget = b.budget_ms
    headers = ["Geçiş", "Açıklama", "Kare", "Ort. FPS", "Ort. ms", "Medyan ms", "p95 ms", "p99 ms",
               "Maks ms", "%1 low FPS", "GPU ms", "Kaçan kare", "Kaçan %", "p99 ≤ bütçe"]
    rows = []
    for p in b.passes:
        s = p.stats
        ok = DASH
        if budget and _is_num(s.get("p99")):
            ok = "Evet" if s["p99"] <= budget else "Hayır"
        pid = f"`{p.id}`" + (" ¹" if p.source == "summary.json" else "")
        rows.append([pid, pass_label(p.id), fmt_int(s.get("frames")), fmt(s.get("avg_fps"), 1),
                     fmt(s.get("mean")), fmt(s.get("median")), fmt(s.get("p95")), fmt(s.get("p99")),
                     fmt(s.get("max")), fmt(s.get("low_1pct_fps"), 1), fmt(s.get("gpu_ms_mean")),
                     fmt_int(s.get("missed_frames")), fmt_pct(s.get("missed_pct"), 2), ok])
    t = _table(headers, rows, ["l", "l"] + ["r"] * 11 + ["c"])
    notes = ["Değerler frames.csv'den yeniden hesaplandı."]
    if any(p.source == "summary.json" for p in b.passes):
        notes.append("¹ Bu geçişin karesi frames.csv'de yok; değerler summary.json'dan.")
    notes.append("Kaçan kare: kare süresi > 1.5 × bütçe (yaklaşık kaçırılan vsync). "
                 "%1 low: en yavaş %1 karenin ortalama süresinden FPS.")
    return t + "\n\n" + " ".join(f"_{n}_" for n in notes)


def _effect_section(b: Benchmark, baseline: str, costs: list[EffectCost]) -> list[str]:
    out = []
    if b.get(baseline) is None:
        return [f"_`{baseline}` geçişi olmadığı için efekt maliyeti hesaplanamadı._"]
    if not costs:
        return ["_Efekt kapalı (`no_*`) geçiş bulunamadı._"]
    base = b.get(baseline)
    rows = []
    for c in costs:
        rows.append([effect_name(c.effect), f"`{c.pass_id}`", fmt_signed(c.cost_ms), fmt_pct(c.cost_pct),
                     fmt_signed(c.gpu_cost_ms)])
    mini = b.get("minimal")
    if mini is not None and mini.id != baseline:
        bm, mm = base.stats.get("mean"), mini.stats.get("mean")
        bg, mg = base.stats.get("gpu_ms_mean"), mini.stats.get("gpu_ms_mean")
        tot = bm - mm if _is_num(bm) and _is_num(mm) else None
        rows.append(["_Tüm efektler birlikte_", "`minimal`", fmt_signed(tot),
                     fmt_pct(100 * tot / bm if tot is not None and bm else None),
                     fmt_signed(bg - mg if _is_num(bg) and _is_num(mg) else None)])
    out.append(_table(["Efekt", "Karşılaştırılan geçiş", "Maliyet (ms)", "Kare süresinin payı",
                       "GPU maliyeti (ms)"], rows, ["l", "l", "r", "r", "r"]))
    out.append("")
    out.append(f"_Maliyet = `{baseline}` ortalama kare süresi − efekt kapalı geçişin ortalama kare süresi. "
               "Negatif değer ölçüm gürültüsüdür (efekt ölçülebilir bir maliyet getirmiyor)._")
    out.append("")
    top = next((c for c in costs if c.cost_ms is not None), None)
    if top is not None:
        if top.cost_ms > 0:
            line = (f"**En pahalı efekt: {effect_name(top.effect)}** — kare başına {top.cost_ms:.2f} ms "
                    f"(kare süresinin {fmt_pct(top.cost_pct)} kadarı)")
            bm = base.stats.get("mean")
            nm = b.get(top.pass_id).stats.get("mean")
            if _is_num(bm) and _is_num(nm) and nm > 0:
                line += f"; kapatılırsa ortalama FPS ≈ {1000 / bm:.0f} → {1000 / nm:.0f}."
            else:
                line += "."
            out.append(line)
        else:
            out.append("**Hiçbir efektin ölçülebilir bir kare süresi maliyeti yok.**")
    if is_vsync_capped(b, baseline):
        out.append("")
        gpu_sorted = sorted((c for c in costs if c.gpu_cost_ms is not None),
                            key=lambda c: c.gpu_cost_ms, reverse=True)
        msg = ("> **Not:** VSync açık ve kare süreleri yenileme aralığına kilitli görünüyor; "
               "bu durumda kare süresi farkları efektlerin gerçek maliyetini göstermez.")
        if gpu_sorted:
            msg += (f" GPU süresine göre en pahalı efekt: **{effect_name(gpu_sorted[0].effect)}** "
                    f"({fmt_signed(gpu_sorted[0].gpu_cost_ms)} ms).")
        msg += " Doğru ölçüm için benchmark'ı VSync kapalıyken tekrarlayın."
        out.append(msg)
    return out


def _shots_section(b: Benchmark, baseline: str, report_dir: Path) -> list[str]:
    shots_dir = b.path / "shots"
    if not shots_dir.is_dir():
        return ["_shots/ klasörü yok._"]

    def tkey(p: Path) -> float:
        m = re.search(r"_([0-9]+(?:\.[0-9]+)?)s$", p.stem)
        return float(m.group(1)) if m else math.inf

    shots = sorted((s for s in shots_dir.glob(f"{baseline}_*.png")
                    if re.fullmatch(re.escape(baseline) + r"_[0-9]+(?:\.[0-9]+)?s", s.stem)), key=tkey)
    if not shots:
        return [f"_shots/ içinde `{baseline}` için ekran görüntüsü yok._"]
    cells = []
    for s in shots:
        t = tkey(s)
        cap = f"t = {t:g} sn" if math.isfinite(t) else s.name
        link = md_link_path(s, report_dir)
        cells.append((cap, f"[![{cap}]({link})]({link})"))
    rows = [[c for _, c in cells]]
    return [_table([cap for cap, _ in cells], rows, ["c"] * len(cells))]


def _presentmon_section(b: Benchmark, report_dir: Path, chart: Path | None) -> list[str]:
    pm = b.presentmon
    if pm is None:
        return []
    out = ["### PresentMon karşılaştırması", ""]
    out.append(f"Kaynak: `{pm.path.name}` — {pm.schema}"
               + (f", süreç: `{pm.application}`" if pm.application else "") + ".")
    out.append("Kullanılan sütunlar: " + ", ".join(f"`{v}`" for v in pm.columns_used.values()) + ".")
    out.append("")
    game_all = [p.frames for p in b.passes if p.frames is not None]
    game_stats = None
    if game_all:
        game_stats = compute_stats(np.concatenate([g.frame_ms for g in game_all]),
                                   np.concatenate([g.gpu_ms for g in game_all]), b.refresh_hz)
    pm_stats = compute_stats(pm.frame_ms, pm.gpu_ms, b.refresh_hz)
    disp = pm.displayed_stats()
    rows = []

    def row(name, s, dropped=DASH):
        rows.append([name, fmt_int(s.get("frames")), fmt(s.get("avg_fps"), 1), fmt(s.get("mean")),
                     fmt(s.get("median")), fmt(s.get("p95")), fmt(s.get("p99")), fmt(s.get("max")),
                     fmt(s.get("low_1pct_fps"), 1), fmt(s.get("gpu_ms_mean")), dropped])
    if game_stats:
        row("Oyun (frames.csv, tüm geçişler)", game_stats)
    drop_s = DASH
    if pm.dropped is not None and pm.frame_ms.size:
        drop_s = f"{pm.dropped} ({fmt_pct(100 * pm.dropped / pm.frame_ms.size, 2)})"
    row("PresentMon — present aralığı", pm_stats, drop_s)
    if disp:
        row("PresentMon — ekrana yansıyan kareler", disp)
    out.append(_table(["Kaynak", "Kare", "Ort. FPS", "Ort. ms", "Medyan ms", "p95 ms", "p99 ms",
                       "Maks ms", "%1 low FPS", "GPU ms", "Ekrana yansımayan"], rows))
    out.append("")
    notes = ["PresentMon kaydı geçişlere bölünmez; ısınma ve geçişler arası anları da içerebilir. "
             "Bu yüzden oyunun tüm geçişlerinin birleşimiyle karşılaştırılır."]
    if game_stats and _is_num(game_stats.get("mean")) and _is_num(pm_stats.get("mean")):
        d = round(100 * (pm_stats["mean"] - game_stats["mean"]) / game_stats["mean"], 1) + 0.0
        notes.append(f"Ortalama kare süresi farkı (PresentMon − oyun): {fmt_pct(d, 1, signed=True)}.")
        if abs(d) > 5:
            notes.append("**%5'ten büyük fark**: kayıt aralığı farklı olabilir veya oyunun zamanlaması "
                         "present'lerle uyuşmuyor olabilir.")
    if disp is None and pm.displayed_ms is not None:
        notes.append("Ekrana yansıma sütunu var ama geçerli değer yok.")
    out.append(" ".join(notes))
    for w in pm.warnings:
        out.append("")
        out.append(f"> **Uyarı:** {w}")
    if chart:
        out += ["", f"![PresentMon karşılaştırması]({md_link_path(chart, report_dir)})"]
    out.append("")
    return out


def _mismatch_section(b: Benchmark) -> list[str]:
    out = []
    if b.mismatches:
        out.append(f"> **Uyarı — summary.json ile frames.csv tutarsız** (>%{MISMATCH_REL_TOL * 100:.0f} fark, "
                   f"{len(b.mismatches)} alan). Oyun tarafındaki istatistik hesabında hata olabilir; "
                   "bu rapordaki tablolar frames.csv'den yeniden hesaplanan değerleri kullanır.")
        out.append("")
        rows = []
        for m in b.mismatches:
            label = CHECK_FIELDS[m.field][0]
            rel = fmt_pct(100 * m.rel_diff, 1) if m.rel_diff is not None else "biri boş (null)"
            nd = 0 if m.field in ("frames", "missed_frames") else 3
            rows.append([f"`{m.pass_id}`", label, fmt(m.summary_value, nd), fmt(m.computed_value, nd), rel])
        out.append(_table(["Geçiş", "Alan", "summary.json", "frames.csv (yeniden hesap)", "Fark"], rows,
                          ["l", "l", "r", "r", "r"]))
        out.append("")
    for w in b.warnings:
        out.append(f"> **Uyarı:** {w}")
        out.append("")
    return out


@dataclass
class HitchReport:
    has_gc: bool
    hitches: int = 0              # excluding screenshot frames
    screenshot_hitches: int = 0
    gc_hitches: int = 0           # hitches whose frame (or the next) contains a GC
    measured_s: float = 0.0
    median_hitch_ms: float | None = None
    max_hitch_ms: float | None = None
    median_interval_s: float | None = None
    gc0: int | None = None        # collections during measurement (all passes)
    gc1: int | None = None
    gc2: int | None = None
    gc_pause_total_ms: float | None = None
    alloc_kb_per_s: float | None = None
    worst: list[tuple[str, float, float, bool]] = field(default_factory=list)  # (pass, t_s, frame_ms, gc)

    @property
    def per_min(self) -> float | None:
        return 60.0 * self.hitches / self.measured_s if self.measured_s > 0 else None

    @property
    def gc_share(self) -> float | None:
        return 100.0 * self.gc_hitches / self.hitches if self.hitches and self.has_gc else None


def _gc_events(pf: PassFrames) -> np.ndarray | None:
    """Boolean per frame: a GC happened in the interval this row covers."""
    if pf.gc0 is None:
        return None
    n = len(pf.frame_ms)
    ev = np.zeros(n, dtype=bool)
    for arr in (pf.gc0, pf.gc1, pf.gc2):
        if arr is not None:
            d = np.diff(np.nan_to_num(arr, nan=0.0), prepend=np.nan_to_num(arr[:1], nan=0.0))
            ev |= d > 0
    if pf.gc_pause_ms is not None:
        ev |= np.nan_to_num(pf.gc_pause_ms, nan=0.0) > 0.5
    return ev


def hitch_analysis(b: Benchmark) -> HitchReport:
    """Find isolated slow frames, separate the benchmark's own screenshot hitches, and check GC coincidence."""
    dur = _get(b.summary, "settings", "duration_s")
    shot_times = [f * float(dur) for f in (0.25, 0.5, 0.75)] if _is_num(dur) else []
    rep = HitchReport(has_gc=any(r.frames is not None and r.frames.gc0 is not None for r in b.passes))
    times: list[float] = []
    sizes: list[float] = []
    cnt = {"gc0": 0, "gc1": 0, "gc2": 0}
    pause = 0.0
    alloc = 0.0
    for r in b.passes:
        pf = r.frames
        if pf is None or len(pf.frame_ms) < 3:
            continue
        fm = pf.frame_ms
        rep.measured_s += float(np.nansum(fm)) / 1000.0
        med = float(np.nanmedian(fm))
        is_hitch = (fm > HITCH_FACTOR * med) & (fm - med > HITCH_MIN_EXTRA_MS)
        ev = _gc_events(pf)
        if ev is not None:
            for k in cnt:
                a = getattr(pf, k)
                if a is not None and np.any(np.isfinite(a)):
                    cnt[k] += int(np.nanmax(a) - np.nanmin(a))
            if pf.gc_pause_ms is not None:
                pause += float(np.nansum(pf.gc_pause_ms))
            if pf.alloc_kb is not None:
                alloc += float(np.nansum(pf.alloc_kb))
        pass_times = []
        for i in np.flatnonzero(is_hitch):
            t = float(pf.t_s[i])
            if any(0.0 <= t - st <= SHOT_WINDOW_S for st in shot_times):
                rep.screenshot_hitches += 1
                continue
            gc = bool(ev is not None and (ev[i] or (i + 1 < len(ev) and ev[i + 1])))
            rep.hitches += 1
            rep.gc_hitches += int(gc)
            sizes.append(float(fm[i]))
            pass_times.append(t)
            rep.worst.append((r.id, t, float(fm[i]), gc))
        times += list(np.diff(pass_times)) if len(pass_times) > 1 else []
    if sizes:
        rep.median_hitch_ms = float(np.median(sizes))
        rep.max_hitch_ms = float(np.max(sizes))
    if times:
        rep.median_interval_s = float(np.median(times))
    if rep.has_gc:
        rep.gc0, rep.gc1, rep.gc2 = cnt["gc0"], cnt["gc1"], cnt["gc2"]
        rep.gc_pause_total_ms = pause
        rep.alloc_kb_per_s = alloc / rep.measured_s if rep.measured_s > 0 else None
    rep.worst = sorted(rep.worst, key=lambda w: -w[2])[:8]
    return rep


def _hitch_section(b: Benchmark) -> list[str]:
    h = hitch_analysis(b)
    out = [f"_Takılma: geçişin medyan kare süresinin {HITCH_FACTOR:g} katından ve medyanın en az "
           f"{HITCH_MIN_EXTRA_MS:g} ms üstünden uzun kare. Benchmark'ın kendi ekran görüntüsünden sonraki "
           f"{SHOT_WINDOW_S:g} sn içindeki kareler ayrı sayılır._", ""]
    rows = [
        ["Takılma (ekran görüntüleri hariç)", fmt_int(h.hitches)],
        ["Dakikada", fmt(h.per_min, 1)],
        ["Medyan aralık (sn)", fmt(h.median_interval_s, 1)],
        ["Medyan / en büyük takılma (ms)", f"{fmt(h.median_hitch_ms, 1)} / {fmt(h.max_hitch_ms, 1)}"],
        ["Ekran görüntüsü kaynaklı", fmt_int(h.screenshot_hitches)],
    ]
    if h.has_gc:
        rows += [
            ["GC ile çakışan takılma", f"{fmt_int(h.gc_hitches)} ({fmt_pct(h.gc_share, 0)})"],
            ["GC sayısı (gen0 / gen1 / gen2)", f"{fmt_int(h.gc0)} / {fmt_int(h.gc1)} / {fmt_int(h.gc2)}"],
            ["Toplam GC duraklaması (ms)", fmt(h.gc_pause_total_ms, 1)],
            ["Yönetilen bellek ayırma (KB/sn)", fmt(h.alloc_kb_per_s, 0)],
        ]
    out.append(_table(["Ölçüt", "Değer"], rows, ["l", "r"]))
    out.append("")
    if not h.has_gc:
        out.append("_Bu kayıtta GC sütunları yok (eski oyun sürümü); takılmaların GC ile ilişkisi "
                   "değerlendirilemedi. Yeni sürümle tekrar ölçün._")
    elif h.hitches == 0:
        out.append("**Yorum:** Ekran görüntüleri dışında takılma yok.")
    else:
        share = h.gc_share or 0.0
        if share >= 70:
            out.append(f"**Yorum:** Takılmaların %{share:.0f}'i .NET çöp toplayıcısıyla (GC) aynı karede. "
                       "Neden büyük olasılıkla oyunun kare başına ürettiği bellek çöpü; ayırma hızını düşürmek "
                       "takılma aralığını uzatır.")
        elif share <= 20:
            out.append(f"**Yorum:** Takılmaların yalnızca %{share:.0f}'i GC ile çakışıyor; neden büyük olasılıkla "
                       "oyunun dışında (arka plan uygulamaları, işletim sistemi, sürücü). Tepsi uygulamaları "
                       "kapalıyken tekrar ölçülmeli.")
        else:
            out.append(f"**Yorum:** Takılmaların %{share:.0f}'i GC ile çakışıyor — karışık neden; "
                       "hem bellek ayırmayı azaltmak hem de arka plan uygulamalarını elemek gerekli.")
    if h.worst:
        out += ["", "En büyük takılmalar:", ""]
        out.append(_table(["Geçiş", "t (sn)", "Kare (ms)", "GC"],
                          [[f"`{p}`", fmt(t, 2), fmt(ms, 1), ("evet" if g else "hayır") if h.has_gc else DASH]
                           for p, t, ms, g in h.worst], ["l", "r", "r", "c"]))
    return out


def machine_section(b: Benchmark, baseline: str, report_dir: Path, img_dir: Path, slug: str,
                    heading_level: int = 2) -> list[str]:
    h = "#" * heading_level
    hh = "#" * (heading_level + 1)
    out = [f"{h} {b.machine}", "", f"Klasör: `{md_link_path(b.path, report_dir)}`", ""]
    v = budget_verdict(b, baseline)
    word = {True: "BAŞARILI", False: "BAŞARISIZ", None: "BELİRSİZ"}[v.ok]
    out += [f"> **Sonuç: {v.headline} ({word})** — {v.detail}", ""]
    out += _mismatch_section(b)
    out += [f"{hh} Sistem bilgisi", "", _system_table(b), ""]
    out += [f"{hh} Geçişler", "", _pass_table(b), ""]
    costs = effect_costs(b, baseline)
    out += [f"{hh} Efektlerin maliyeti", ""] + _effect_section(b, baseline, costs) + [""]
    out += [f"{hh} Takılma analizi", ""] + _hitch_section(b) + [""]

    charts = []
    c1 = chart_frametime(b, img_dir / f"{slug}_kare_suresi.png")
    c2 = chart_cdf(b, img_dir / f"{slug}_dagilim.png")
    c3 = chart_effect_cost(b, costs, baseline, img_dir / f"{slug}_efekt_maliyeti.png")
    for c, alt in ((c3, "Efekt maliyeti"), (c2, "Kare süresi dağılımı"), (c1, "Zaman içinde kare süresi")):
        if c:
            charts.append(f"![{alt}]({md_link_path(c, report_dir)})")
    if charts:
        out += [f"{hh} Grafikler", ""]
        for c in charts:
            out += [c, ""]
    out += [f"{hh} Ekran görüntüleri (`{baseline}`)", ""] + _shots_section(b, baseline, report_dir) + [""]
    if b.presentmon is not None:
        c4 = chart_presentmon(b, img_dir / f"{slug}_presentmon.png")
        sec = _presentmon_section(b, report_dir, c4)
        sec[0] = f"{hh} PresentMon karşılaştırması"
        out += sec
    return out


def comparison_section(benches: list[Benchmark], baseline: str, report_dir: Path, img_dir: Path) -> list[str]:
    labels = _unique_labels(benches)
    out = ["## Makineler arası karşılaştırma", ""]
    rows = []
    for b in benches:
        p = b.get(baseline)
        s = p.stats if p else {}
        v = budget_verdict(b, baseline)
        costs = effect_costs(b, baseline)
        top = next((c for c in costs if c.cost_ms is not None and c.cost_ms > 0), None)
        res = b.system.get("resolution")
        res_s = f"{res[0]}×{res[1]}" if isinstance(res, list) and len(res) == 2 else DASH
        hz = b.refresh_hz
        rows.append([md_cell(labels[id(b)]), md_cell(b.system.get("gpu")), md_cell(b.system.get("cpu")),
                     res_s, f"{hz:g}" if hz else DASH, fmt(b.budget_ms), fmt(s.get("avg_fps"), 1),
                     fmt(s.get("p99")), fmt(s.get("low_1pct_fps"), 1),
                     f"**{v.headline}**",
                     f"{effect_name(top.effect)} ({fmt_signed(top.cost_ms)} ms)" if top else DASH])
    out.append(f"Ölçütler `{baseline}` geçişine göredir.")
    out.append("")
    out.append(_table(["Makine", "GPU", "CPU", "Çözünürlük", "Hz", "Bütçe ms", "Ort. FPS", "p99 ms",
                       "%1 low FPS", "Sonuç", "En pahalı efekt"], rows,
                      ["l", "l", "l", "r", "r", "r", "r", "r", "r", "l", "l"]))
    out.append("")
    # Pass x machine matrix of avg FPS.
    all_ids: list[str] = []
    for b in benches:
        for p in b.passes:
            if p.id not in all_ids:
                all_ids.append(p.id)
    appearance = {pid: i for i, pid in enumerate(all_ids)}
    all_ids.sort(key=lambda x: pass_sort_key(x, appearance))
    mrows = []
    for pid in all_ids:
        r = [f"`{pid}`"]
        for b in benches:
            p = b.get(pid)
            r.append(f"{fmt(p.stats.get('avg_fps'), 1)} / {fmt(p.stats.get('p99'))}" if p else DASH)
        mrows.append(r)
    out.append("Geçiş bazında **ort. FPS / p99 ms**:")
    out.append("")
    out.append(_table(["Geçiş"] + [md_cell(labels[id(b)]) for b in benches], mrows))
    out.append("")
    c = chart_machines(benches, baseline, img_dir / "makineler_p99.png")
    if c:
        out += [f"![Makineler arası p99]({md_link_path(c, report_dir)})", ""]
    return out


def build_report(benches: list[Benchmark], out_path: Path, baseline: str = "all_on") -> str:
    out_path = Path(out_path)
    report_dir = out_path.parent.resolve()
    report_dir.mkdir(parents=True, exist_ok=True)
    img_dir = report_dir / f"{out_path.stem}_grafikler"
    img_dir.mkdir(parents=True, exist_ok=True)
    for old in img_dir.glob("*.png"):  # stale charts from a previous run
        old.unlink()

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = ["# Lumen Performans Raporu", ""]
    lines.append(f"_Oluşturulma: {now} · `tools/perf_report.py` · {len(benches)} benchmark · "
                 f"referans geçiş: `{baseline}`_")
    lines.append("")
    lines.append("**Başarı ölçütü:** VSync **kapalı** ölçümde referans geçişte p99 kare süresi ≤ kare bütçesi "
                 "(1000 / ekran yenileme hızı), yani karelerin en az %99'u ekranın yenileme aralığında hazır. "
                 f"VSync **açık** ölçümde kare süreleri bütçeye kilitlendiği için p99 anlamsızdır; orada ölçüt "
                 f"kaçan kare oranı ≤ %{MAX_MISSED_PCT_VSYNC:g}.")
    lines.append("")
    if len(benches) > 1:
        lines.append("**Özet:**")
        lines.append("")
        labels = _unique_labels(benches)
        for b in benches:
            v = budget_verdict(b, baseline)
            lines.append(f"- **{labels[id(b)]}**: {v.headline}")
        lines.append("")
        lines += comparison_section(benches, baseline, report_dir, img_dir)

    used_slugs: set[str] = set()
    for b in benches:
        slug = slugify(b.path.name)
        base_slug, i = slug, 2
        while slug in used_slugs:
            slug, i = f"{base_slug}_{i}", i + 1
        used_slugs.add(slug)
        lines += machine_section(b, baseline, report_dir, img_dir, slug)
    text = "\n".join(lines).rstrip() + "\n"
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    if not any(img_dir.iterdir()):
        img_dir.rmdir()
    return text


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------

def parse_args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="perf_report.py",
        description="Lumen benchmark klasörlerinden Markdown performans raporu üretir.")
    ap.add_argument("benchmark_dirs", nargs="+", metavar="benchmark_dir",
                    help="summary.json ve frames.csv içeren benchmark klasörü (birden fazla verilebilir)")
    ap.add_argument("--out", default=os.path.join("docs", "perf", "perf_raporu.md"),
                    help="rapor dosyası (varsayılan: docs/perf/perf_raporu.md)")
    ap.add_argument("--presentmon", action="append", default=[], metavar="CSV",
                    help="PresentMon CSV'si. Birden fazla klasörde her klasör için sırayla bir tane verin. "
                         "Verilmezse klasördeki presentmon*.csv otomatik kullanılır.")
    ap.add_argument("--baseline-pass", default="all_on",
                    help="referans geçiş (varsayılan: all_on)")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles may not be UTF-8
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    args = parse_args(argv)
    try:
        if args.presentmon and len(args.presentmon) != len(args.benchmark_dirs):
            raise BenchmarkError(
                f"{len(args.benchmark_dirs)} klasör ama {len(args.presentmon)} --presentmon verildi. "
                "Her klasör için sırayla bir CSV verin ya da CSV'yi ilgili benchmark klasörüne "
                "'presentmon.csv' adıyla koyun.")
        benches = []
        for i, d in enumerate(args.benchmark_dirs):
            b = load_benchmark(d)
            pm_path = Path(args.presentmon[i]) if args.presentmon else find_presentmon_in_dir(b.path)
            if pm_path is not None:
                b.presentmon = parse_presentmon(pm_path)
            if b.get(args.baseline_pass) is None:
                b.warnings.append(f"Referans geçiş '{args.baseline_pass}' bu benchmark'ta yok.")
            benches.append(b)
        out = Path(args.out)
        build_report(benches, out, args.baseline_pass)
    except BenchmarkError as e:
        print(f"HATA: {e}", file=sys.stderr)
        return 2
    for b in benches:
        v = budget_verdict(b, args.baseline_pass)
        extra = f", {len(b.mismatches)} tutarsızlık" if b.mismatches else ""
        print(f"{b.machine}: {v.headline}{extra}")
    print(f"Rapor yazıldı: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
