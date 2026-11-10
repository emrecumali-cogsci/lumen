"""Synthetic, contract-valid benchmark folder generator (docs/BENCHMARK_FORMAT.md v1).

Summary statistics are computed here independently of perf_report.py, the way
the game is expected to compute them.

Run as a script to create a sample folder:
    python tools/tests/benchfixture.py <out_root> [--machine NAME] [--refresh 144] ...
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import struct
import zlib
from pathlib import Path

import numpy as np

PASSES = ["all_on", "no_ssao", "no_ssr", "no_volfog", "no_dof", "no_glow", "minimal"]

# Per-effect GPU cost in ms (on a mid-range desktop GPU at 1080p).
DEFAULT_COSTS = {"ssao": 1.1, "ssr": 0.7, "volfog": 1.6, "dof": 0.35, "glow": 0.2}


def _tiny_png(path: Path, rgb=(40, 60, 90), w=8, h=8) -> None:
    raw = b"".join(b"\x00" + bytes(rgb) * w for _ in range(h))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    path.write_bytes(png)


def game_stats(frame_ms: np.ndarray, gpu_ms: np.ndarray, refresh_hz: float | None) -> dict:
    """Reference implementation of the contract's per-pass statistics."""
    n = len(frame_ms)
    srt = np.sort(frame_ms)
    k = max(1, int(math.ceil(n / 100)))
    g = gpu_ms[np.isfinite(gpu_ms)]
    missed = None
    missed_pct = None
    if refresh_hz:
        missed = int(np.sum(frame_ms > 1.5 * 1000.0 / refresh_hz))
        missed_pct = round(100.0 * missed / n, 3)
    return {
        "frames": n,
        "avg_fps": round(1000.0 * n / frame_ms.sum(), 2),
        "frame_ms": {
            "mean": round(float(frame_ms.mean()), 3),
            "median": round(float(np.median(frame_ms)), 3),
            "p95": round(float(np.percentile(frame_ms, 95)), 3),
            "p99": round(float(np.percentile(frame_ms, 99)), 3),
            "max": round(float(frame_ms.max()), 3),
        },
        "low_1pct_fps": round(1000.0 / float(srt[-k:].mean()), 2),
        "gpu_ms_mean": round(float(g.mean()), 3) if g.size else None,
        "missed_frames": missed,
        "missed_pct": missed_pct,
    }


def simulate_pass(pass_id: str, duration_s: float, rng: np.random.Generator, base_ms: float,
                  costs: dict[str, float], refresh_hz: float | None, vsync: bool, spike_rate: float,
                  cpu_ms: float = 2.2):
    off = set()
    if pass_id == "minimal":
        off = set(costs)
    elif pass_id.startswith("no_"):
        off = {pass_id[3:]}
    t, rows = 0.0, []
    budget = 1000.0 / refresh_hz if refresh_hz else None
    while t < duration_s:
        calm = 0.5 - 0.5 * math.cos(2 * math.pi * t / duration_s)
        gpu = base_ms
        for eff, c in costs.items():
            if eff in off:
                continue
            # volumetric fog and glow get heavier as calm rises (denser visuals)
            mult = 1.0 + (0.35 * calm if eff in ("volfog", "glow") else 0.0)
            gpu += c * mult
        gpu += 0.4 * math.sin(2 * math.pi * t / 17.0) + rng.normal(0, 0.12)
        cpu = cpu_ms + rng.normal(0, 0.15)
        work = max(gpu, cpu) + abs(rng.normal(0, 0.05))
        if (t % 5.0) < 0.05:  # blink pulse every 5 s
            work += 0.8
        if rng.random() < spike_rate:
            work += rng.lognormal(1.6, 0.6)
        if vsync and budget:
            ft = math.ceil(work / budget - 0.02) * budget + rng.normal(0, 0.05)
        else:
            ft = work
        ft = max(ft, 0.5)
        t += ft / 1000.0
        rows.append((t, ft, max(cpu, 0.1), max(gpu, 0.1), calm))
    return rows


def make_benchmark(root: str | Path, machine: str = "FUAR-PC", date: str = "20261108-101500",
                   refresh_hz: float | None = 144.0, vsync: bool = False, duration_s: float = 20.0,
                   passes: list[str] | None = None, base_ms: float = 3.1,
                   costs: dict[str, float] | None = None, gpu_available: bool = True,
                   gpu_missing_fraction: float = 0.0, spike_rate: float = 0.003, seed: int = 20261108,
                   gpu_name: str = "NVIDIA GeForce RTX 3060", cpu_name: str = "AMD Ryzen 7 5800X 8-Core Processor",
                   resolution=(1920, 1080), tamper: dict | None = None, null_fields: list[str] | None = None,
                   shots: bool = True, cpu_ms: float = 2.2) -> Path:
    """Create benchmark_<machine>_<date>/ under root; returns its path.

    tamper: {pass_id: {"frame_ms.p99": 99.0, "avg_fps": 1.0, ...}} overrides summary values.
    null_fields: dotted paths under "system" / top level set to null (e.g. "system.gpu_driver").
    """
    passes = passes or PASSES
    costs = DEFAULT_COSTS if costs is None else costs
    rng = np.random.default_rng(seed)
    d = Path(root) / f"benchmark_{machine}_{date}"
    (d / "shots").mkdir(parents=True, exist_ok=True)
    summary_passes = []
    frame_no = 1000
    with open(d / "frames.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["pass", "frame", "t_s", "frame_ms", "cpu_process_ms", "gpu_ms", "calm"])
        for pid in passes:
            rows = simulate_pass(pid, duration_s, rng, base_ms, costs, refresh_hz, vsync, spike_rate, cpu_ms)
            fms, gms = [], []
            for (t, ft, cpu, gpu, calm) in rows:
                frame_no += 1
                has_gpu = gpu_available and rng.random() >= gpu_missing_fraction
                w.writerow([pid, frame_no, f"{t:.6f}", f"{ft:.4f}", f"{cpu:.4f}",
                            f"{gpu:.4f}" if has_gpu else "", f"{calm:.4f}"])
                fms.append(round(ft, 4))
                gms.append(round(gpu, 4) if has_gpu else math.nan)
            frame_no += int(3 * 144)  # warm-up frames are not written
            st = game_stats(np.array(fms), np.array(gms), refresh_hz)
            st = {"id": pid, **st}
            summary_passes.append(st)
            if shots:
                for frac in (0.25, 0.5, 0.75):
                    _tiny_png(d / "shots" / f"{pid}_{frac * duration_s:g}s.png")
    for pid, changes in (tamper or {}).items():
        for sp in summary_passes:
            if sp["id"] == pid:
                for key, val in changes.items():
                    tgt = sp
                    parts = key.split(".")
                    for part in parts[:-1]:
                        tgt = tgt[part]
                    tgt[parts[-1]] = val
    summary = {
        "format_version": 1,
        "game_version": "0.1.0",
        "created_utc": f"{date[:4]}-{date[4:6]}-{date[6:8]}T{date[9:11]}:{date[11:13]}:{date[13:15]}Z",
        "machine": machine,
        "system": {
            "os": "Windows 11 Pro 23H2 (build 22631)", "cpu": cpu_name, "cpu_cores": 16, "ram_gb": 32.0,
            "gpu": gpu_name, "gpu_vendor": gpu_name.split()[0], "gpu_driver": "566.36",
            "rendering_method": "forward_plus", "rendering_driver": "vulkan",
            "resolution": list(resolution), "window_mode": "exclusive_fullscreen",
            "refresh_hz": refresh_hz, "vsync": "enabled" if vsync else "disabled",
        },
        "settings": {"duration_s": duration_s, "warmup_s": 3, "seed": seed},
        "passes": summary_passes,
    }
    for path in null_fields or []:
        tgt = summary
        parts = path.split(".")
        for part in parts[:-1]:
            tgt = tgt[part]
        tgt[parts[-1]] = None
    with open(d / "summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False)
    return d


# ---------------------------------------------------------------- PresentMon

def write_presentmon(path: str | Path, frame_ms: np.ndarray, schema: str = "new",
                     dropped_every: int = 0, extra_process: bool = True, seed: int = 1) -> Path:
    """Write a PresentMon-like CSV. schema: 'new' (2.x), 'old' (1.6+), 'legacy' (lowercase 1.x)."""
    rng = np.random.default_rng(seed)
    path = Path(path)
    rows = []
    t = 0.0
    for i, ft in enumerate(frame_ms):
        pm_ft = max(0.3, ft + rng.normal(0, 0.08))
        t += pm_ft / 1000
        dropped = dropped_every and i % dropped_every == dropped_every - 1
        rows.append(("Lumen.exe", t, pm_ft, None if dropped else pm_ft + rng.normal(0, 0.03),
                     pm_ft * 0.7, dropped))
    if extra_process:
        for i in range(50):
            rows.append(("dwm.exe", i * 0.016, 16.6, 16.6, 0.5, False))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if schema == "new":
            w.writerow(["Application", "ProcessID", "SwapChainAddress", "PresentRuntime", "SyncInterval",
                        "PresentFlags", "AllowsTearing", "PresentMode", "FrameType", "CPUStartTime",
                        "FrameTime", "CPUBusy", "CPUWait", "GPULatency", "GPUTime", "GPUBusy", "GPUWait",
                        "DisplayLatency", "DisplayedTime", "AnimationError"])
            for app, t, ft, disp, gpu, _ in rows:
                w.writerow([app, 1234, "0x1", "DXGI", 0, 0, 1, "Hardware: Independent Flip", "Application",
                            f"{t * 1000:.4f}", f"{ft:.4f}", f"{ft * 0.6:.4f}", f"{ft * 0.4:.4f}", "0.5",
                            f"{gpu:.4f}", f"{gpu:.4f}", "0.1", "8.0",
                            "NA" if disp is None else f"{disp:.4f}", "0.0"])
        else:
            names = (["Application", "ProcessID", "SwapChainAddress", "Runtime", "SyncInterval",
                      "PresentFlags", "Dropped", "TimeInSeconds", "MsInPresentAPI", "MsBetweenPresents",
                      "AllowsTearing", "PresentMode", "MsUntilRenderComplete", "MsUntilDisplayed",
                      "MsBetweenDisplayChange", "MsGPUActive"])
            if schema == "legacy":
                names = [n[0].lower() + n[1:] if n.startswith("Ms") else n for n in names]
            w.writerow(names)
            for app, t, ft, disp, gpu, dropped in rows:
                w.writerow([app, 1234, "0x1", "DXGI", 0, 0, 1 if dropped else 0, f"{t:.6f}", "0.1",
                            f"{ft:.4f}", 1, "Hardware: Independent Flip", "3.0", "8.0",
                            "0.0" if disp is None else f"{disp:.4f}", f"{gpu:.4f}"])
    return path


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Sentetik Lumen benchmark klasörü üretir.")
    ap.add_argument("root")
    ap.add_argument("--machine", default="FUAR-PC")
    ap.add_argument("--refresh", type=float, default=144.0)
    ap.add_argument("--duration", type=float, default=60.0)
    ap.add_argument("--vsync", action="store_true")
    a = ap.parse_args()
    print(make_benchmark(a.root, machine=a.machine, refresh_hz=a.refresh, duration_s=a.duration, vsync=a.vsync))
