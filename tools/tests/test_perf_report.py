import json
import math

import numpy as np
import pytest

import perf_report as pr
from benchfixture import make_benchmark, write_presentmon


# ------------------------------------------------------------------ stats

def test_compute_stats_known_values():
    ft = np.array([10.0] * 98 + [20.0, 40.0])
    s = pr.compute_stats(ft, np.array([5.0] * 50 + [math.nan] * 50), refresh_hz=100.0)
    assert s["frames"] == 100
    assert s["mean"] == pytest.approx(10.4)
    assert s["avg_fps"] == pytest.approx(1000 * 100 / 1040)
    assert s["median"] == 10.0
    assert s["max"] == 40.0
    assert s["low_1pct_fps"] == pytest.approx(25.0)  # worst 1 frame = 40 ms
    assert s["gpu_ms_mean"] == pytest.approx(5.0)  # NaN (empty) cells ignored
    assert s["missed_frames"] == 2  # > 15 ms
    assert s["missed_pct"] == pytest.approx(2.0)


def test_compute_stats_unknown_refresh_and_no_gpu():
    s = pr.compute_stats(np.array([5.0, 6.0]), np.array([math.nan, math.nan]), None)
    assert s["missed_frames"] is None and s["missed_pct"] is None
    assert s["gpu_ms_mean"] is None


def test_compute_stats_empty():
    s = pr.compute_stats(np.array([]))
    assert s["frames"] == 0 and s["mean"] is None


def test_load_benchmark_matches_summary(tmp_path):
    d = make_benchmark(tmp_path, duration_s=8)
    b = pr.load_benchmark(d)
    assert [p.id for p in b.passes] == list(pr.KNOWN_PASSES)
    assert b.mismatches == []
    summ = json.loads((d / "summary.json").read_text())
    for sp in summ["passes"]:
        p = b.get(sp["id"])
        assert p.stats["frames"] == sp["frames"]
        assert p.stats["p99"] == pytest.approx(sp["frame_ms"]["p99"], rel=1e-3)


def test_accepts_parent_folder_and_file(tmp_path):
    d = make_benchmark(tmp_path / "perf", duration_s=3)
    assert pr.resolve_benchmark_dir(tmp_path / "perf") == d
    assert pr.resolve_benchmark_dir(d / "summary.json") == d


# ------------------------------------------------------------------ effect cost

def test_effect_cost_order_and_values(tmp_path):
    costs = {"ssao": 1.0, "ssr": 0.5, "volfog": 2.0, "dof": 0.25, "glow": 0.0}
    d = make_benchmark(tmp_path, duration_s=10, costs=costs, spike_rate=0)
    b = pr.load_benchmark(d)
    ec = pr.effect_costs(b, "all_on")
    assert [e.effect for e in ec][:4] == ["volfog", "ssao", "ssr", "dof"]
    by = {e.effect: e for e in ec}
    # volfog cost scales with calm by up to 35 % -> mean multiplier ~1.175
    assert by["volfog"].cost_ms == pytest.approx(2.0 * 1.175, abs=0.15)
    assert by["ssao"].cost_ms == pytest.approx(1.0, abs=0.1)
    assert by["ssao"].cost_pct == pytest.approx(100 * by["ssao"].cost_ms / b.get("all_on").stats["mean"])
    assert abs(by["glow"].cost_ms) < 0.1
    assert by["ssao"].gpu_cost_ms == pytest.approx(1.0, abs=0.1)


def test_effect_cost_section_verdict_and_baseline(tmp_path):
    d = make_benchmark(tmp_path, duration_s=5)
    b = pr.load_benchmark(d)
    text = "\n".join(pr._effect_section(b, "all_on", pr.effect_costs(b)))
    assert "En pahalı efekt: Volumetrik sis" in text
    assert pr.effect_costs(b, "nonexistent") == []
    assert "hesaplanamadı" in "\n".join(pr._effect_section(b, "nonexistent", []))


def test_budget_verdict(tmp_path):
    fast = pr.load_benchmark(make_benchmark(tmp_path / "a", duration_s=5, refresh_hz=60))
    slow = pr.load_benchmark(make_benchmark(tmp_path / "b", duration_s=5, refresh_hz=240))
    assert pr.budget_verdict(fast).ok is True
    assert pr.budget_verdict(fast).headline == "Hedef karşılandı"
    assert pr.budget_verdict(slow).ok is False
    assert pr.budget_verdict(slow).headline == "Hedef karşılanmadı"
    unk = pr.load_benchmark(make_benchmark(tmp_path / "c", duration_s=3, refresh_hz=None))
    assert pr.budget_verdict(unk).ok is None


def test_vsync_capped_note(tmp_path):
    d = make_benchmark(tmp_path, duration_s=5, refresh_hz=60, vsync=True, spike_rate=0)
    b = pr.load_benchmark(d)
    assert pr.is_vsync_capped(b)
    text = "\n".join(pr._effect_section(b, "all_on", pr.effect_costs(b)))
    assert "VSync açık" in text and "GPU süresine göre en pahalı efekt" in text


# ------------------------------------------------------------------ mismatch

def test_mismatch_warning(tmp_path):
    d = make_benchmark(tmp_path, duration_s=5,
                       tamper={"no_ssr": {"frame_ms.p99": 50.0, "avg_fps": 1.0},
                               "all_on": {"gpu_ms_mean": None}})
    b = pr.load_benchmark(d)
    got = {(m.pass_id, m.field) for m in b.mismatches}
    assert got == {("no_ssr", "p99"), ("no_ssr", "avg_fps"), ("all_on", "gpu_ms_mean")}
    out = tmp_path / "r" / "rapor.md"
    text = pr.build_report([b], out)
    assert "summary.json ile frames.csv tutarsız" in text
    assert "biri boş (null)" in text


def test_small_differences_not_flagged():
    s = {"mean": 10.0, "p99": 12.0, "frames": 1000, "missed_frames": 0}
    c = {"mean": 10.15, "p99": 12.2, "frames": 1001, "missed_frames": 1}
    assert pr.cross_check("x", s, c) == []
    assert pr.cross_check("x", s, {**c, "mean": 10.3})[0].field == "mean"


# ------------------------------------------------------------------ multi-dir

def test_multi_dir_comparison(tmp_path):
    a = make_benchmark(tmp_path, machine="FUAR-PC", duration_s=5, refresh_hz=60)
    b = make_benchmark(tmp_path, machine="LAPTOP", duration_s=5, refresh_hz=144, base_ms=9.0,
                       gpu_name="Intel(R) Iris(R) Xe Graphics", gpu_available=False)
    out = tmp_path / "docs" / "perf" / "perf_raporu.md"
    rc = pr.main([str(a), str(b), "--out", str(out)])
    assert rc == 0
    text = out.read_text(encoding="utf-8")
    assert "## Makineler arası karşılaştırma" in text
    assert "| FUAR-PC |" in text and "| LAPTOP |" in text
    assert "- **FUAR-PC**: Hedef karşılandı" in text
    assert "- **LAPTOP**: Hedef karşılanmadı" in text
    img = out.parent / "perf_raporu_grafikler"
    assert (img / "makineler_p99.png").is_file()
    for d in (a, b):
        for kind in ("kare_suresi", "dagilim", "efekt_maliyeti"):
            assert (img / f"{d.name}_{kind}.png").is_file()
    # links are relative, forward slashes
    assert "](perf_raporu_grafikler/makineler_p99.png)" in text
    assert "\\" not in "".join(l for l in text.splitlines() if "](" in l)


def test_single_dir_no_comparison_and_shots(tmp_path):
    d = make_benchmark(tmp_path / "bench", duration_s=8)
    out = tmp_path / "out" / "r.md"
    assert pr.main([str(d), "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "Makineler arası" not in text
    # all_on screenshots linked in time order, relative to report
    i2, i4, i6 = (text.index(f"all_on_{t}s.png") for t in ("2", "4", "6"))
    assert i2 < i4 < i6
    assert "../bench/" in text
    assert "no_ssao_2s.png" not in text


def test_duplicate_machine_names(tmp_path):
    a = make_benchmark(tmp_path, machine="PC", date="20261101-100000", duration_s=3)
    b = make_benchmark(tmp_path, machine="PC", date="20261102-100000", duration_s=3)
    out = tmp_path / "r.md"
    assert pr.main([str(a), str(b), "--out", str(out)]) == 0
    assert f"PC ({a.name})" in out.read_text(encoding="utf-8")


# ------------------------------------------------------------------ presentmon

@pytest.mark.parametrize("schema", ["new", "old", "legacy"])
def test_presentmon_parsing(tmp_path, schema):
    ft = np.full(1000, 7.0)
    p = write_presentmon(tmp_path / "pm.csv", ft, schema=schema, dropped_every=100)
    pm = pr.parse_presentmon(p)
    assert pm.application == "Lumen.exe"  # dwm.exe filtered out
    assert pm.frame_ms.size == 1000
    assert pm.frame_ms.mean() == pytest.approx(7.0, abs=0.05)
    assert pm.dropped == 10
    ds = pm.displayed_stats()
    assert ds["frames"] == 990
    assert ds["mean"] == pytest.approx(7.0, abs=0.05)
    assert pm.gpu_ms is not None
    assert ("yeni" in pm.schema) == (schema == "new")
    expected_frame_col = {"new": "FrameTime", "old": "MsBetweenPresents", "legacy": "msBetweenPresents"}[schema]
    assert pm.columns_used["frame"] == expected_frame_col


def test_presentmon_missing_columns(tmp_path):
    p = tmp_path / "pm.csv"
    p.write_text("Application,MsBetweenPresents\nLumen.exe,7.0\nLumen.exe,NA\nLumen.exe,8.0\n")
    pm = pr.parse_presentmon(p)
    assert pm.frame_ms.tolist() == [7.0, 8.0]
    assert pm.displayed_ms is None and pm.dropped is None and pm.gpu_ms is None
    assert pm.displayed_stats() is None
    assert any("ekrana yansıma" in w for w in pm.warnings)
    bad = tmp_path / "bad.csv"
    bad.write_text("Application,Foo\nx,1\n")
    with pytest.raises(pr.BenchmarkError, match="kare süresi sütunu yok"):
        pr.parse_presentmon(bad)


def test_presentmon_in_report_autodetect(tmp_path):
    d = make_benchmark(tmp_path, duration_s=5)
    b = pr.load_benchmark(d)
    ft = np.concatenate([p.frames.frame_ms for p in b.passes])
    write_presentmon(d / "presentmon_lumen.csv", ft, schema="new", dropped_every=50)
    out = tmp_path / "r.md"
    assert pr.main([str(d), "--out", str(out)]) == 0
    text = out.read_text(encoding="utf-8")
    assert "### PresentMon karşılaştırması" in text
    assert "PresentMon — ekrana yansıyan kareler" in text
    assert (tmp_path / "r_grafikler" / f"{d.name}_presentmon.png").is_file()


def test_presentmon_count_mismatch_error(tmp_path, capsys):
    a = make_benchmark(tmp_path, machine="A", duration_s=2)
    b = make_benchmark(tmp_path, machine="B", duration_s=2)
    pm = write_presentmon(tmp_path / "pm.csv", np.full(10, 7.0))
    assert pr.main([str(a), str(b), "--presentmon", str(pm), "--out", str(tmp_path / "r.md")]) == 2
    assert "--presentmon" in capsys.readouterr().err


# ------------------------------------------------------------------ robustness

def test_missing_values_shown_as_dash(tmp_path):
    d = make_benchmark(tmp_path, duration_s=4, gpu_available=False, refresh_hz=None,
                       null_fields=["system.gpu_driver", "system.cpu_cores", "system.resolution",
                                    "game_version"])
    b = pr.load_benchmark(d)
    assert b.mismatches == []  # gpu null on both sides, missed null on both sides
    out = tmp_path / "r.md"
    text = pr.build_report([b], out)
    assert "| GPU sürücüsü | — |" in text
    assert "| Çözünürlük | — |" in text
    assert "| Yenileme hızı | — |" in text
    assert "Değerlendirilemedi" in text
    row = next(l for l in text.splitlines() if l.startswith("| `all_on`"))
    cells = [c.strip() for c in row.strip("|").split("|")]
    assert cells[10] == "—"  # GPU ms
    assert cells[11] == "—" and cells[12] == "—"  # missed
    assert cells[13] == "—"  # budget check


def test_partial_gpu_cells(tmp_path):
    d = make_benchmark(tmp_path, duration_s=4, gpu_missing_fraction=0.3)
    b = pr.load_benchmark(d)
    assert b.mismatches == []
    assert pr._is_num(b.get("all_on").stats["gpu_ms_mean"])


def test_unknown_pass_and_summary_only_pass(tmp_path):
    d = make_benchmark(tmp_path, duration_s=3, passes=["all_on", "no_ssao", "no_shadows", "ultra_test"])
    summ = json.loads((d / "summary.json").read_text())
    summ["passes"].append({"id": "no_glow", "frames": 100, "avg_fps": 120.0,
                           "frame_ms": {"mean": 8.3, "median": None, "p95": None, "p99": 9.0, "max": None},
                           "low_1pct_fps": None, "gpu_ms_mean": None, "missed_frames": None, "missed_pct": None})
    (d / "summary.json").write_text(json.dumps(summ))
    b = pr.load_benchmark(d)
    ids = [p.id for p in b.passes]
    assert ids == ["all_on", "no_ssao", "no_glow", "no_shadows", "ultra_test"]
    assert b.get("no_glow").source == "summary.json"
    assert any("ultra_test" in w for w in b.warnings)
    text = pr.build_report([b], tmp_path / "r.md")
    assert "`ultra_test`" in text and "Bilinmeyen geçiş" in text
    assert "`no_glow` ¹" in text
    assert "no_shadows" in "\n".join(pr._effect_section(b, "all_on", pr.effect_costs(b)))


@pytest.mark.parametrize("setup,msg", [
    (lambda p: None, "Klasör bulunamadı"),
    (lambda p: p.mkdir(), "Benchmark klasörü değil"),
    (lambda p: (p.mkdir(), (p / "summary.json").write_text("{}")), "'frames.csv' bulunamadı"),
    (lambda p: (p.mkdir(), (p / "summary.json").write_text("{bad"), (p / "frames.csv").write_text("pass,frame_ms\n")),
     "summary.json okunamadı"),
    (lambda p: (p.mkdir(), (p / "summary.json").write_text("{}"), (p / "frames.csv").write_text("pass;frame_ms\n")),
     "noktalı virgül"),
    (lambda p: (p.mkdir(), (p / "summary.json").write_text("{}"), (p / "frames.csv").write_text("pass,t_s\n")),
     "zorunlu 'frame_ms'"),
])
def test_wrong_folder_errors(tmp_path, setup, msg, capsys):
    p = tmp_path / "x"
    setup(p)
    assert pr.main([str(p), "--out", str(tmp_path / "r.md")]) == 2
    err = capsys.readouterr().err
    assert err.startswith("HATA:") and msg in err


def test_multiple_benchmarks_in_parent_is_error(tmp_path):
    make_benchmark(tmp_path, machine="A", duration_s=1)
    make_benchmark(tmp_path, machine="B", duration_s=1)
    with pytest.raises(pr.BenchmarkError, match="birden fazla benchmark"):
        pr.resolve_benchmark_dir(tmp_path)


def test_windows_style_crlf_and_bom(tmp_path):
    d = make_benchmark(tmp_path, duration_s=2)
    raw = (d / "frames.csv").read_text(encoding="utf-8").replace("\n", "\r\n")
    (d / "frames.csv").write_bytes(b"\xef\xbb\xbf" + raw.encode())
    b = pr.load_benchmark(d)
    assert b.mismatches == [] and len(b.passes) == 7


def test_md_link_path_encodes_spaces(tmp_path):
    t = tmp_path / "a b" / "ş.png"
    assert pr.md_link_path(t, tmp_path) == "a%20b/%C5%9F.png"


def _set_vsync_on(bdir, frame_ms_value_list):
    """Overwrite a benchmark's all_on frames with given frame times and mark vsync enabled."""
    import csv
    summ = json.loads((bdir / "summary.json").read_text(encoding="utf-8"))
    summ["system"]["vsync"] = "enabled"
    summ["passes"] = []  # force recomputation from frames.csv (no cross-check noise)
    (bdir / "summary.json").write_text(json.dumps(summ), encoding="utf-8")
    with open(bdir / "frames.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["pass", "frame", "t_s", "frame_ms", "cpu_process_ms", "gpu_ms", "calm"])
        t = 0.0
        for i, ms in enumerate(frame_ms_value_list):
            t += ms / 1000.0
            w.writerow(["all_on", i, f"{t:.6f}", f"{ms:.4f}", "1.0", "3.0", "0.5"])


def test_vsync_on_verdict_uses_missed_frames_not_p99(tmp_path):
    # Mirrors the real ARTHURO vsync-on run: 180 Hz, ~half the frames slightly over budget
    # (p99 > budget) but only 5 of 10 800 frames missed a vsync -> must pass.
    budget = 1000 / 180.0
    rng = np.random.default_rng(1)
    ms = budget + rng.normal(0, 0.35, 10800)
    ms[[100, 2000, 4000, 6000, 8000]] = [9.8, 19.7, 12.0, 11.0, 10.5]
    bdir = make_benchmark(tmp_path / "on", refresh_hz=180.0, duration_s=5)
    _set_vsync_on(bdir, ms)
    b = pr.load_benchmark(bdir)
    assert b.get("all_on").stats["p99"] > budget
    v = pr.budget_verdict(b)
    assert v.ok is True and "VSync açık" in v.detail

    # Many missed vsyncs -> fail.
    ms2 = ms.copy()
    ms2[::200] = 12.0  # 0.5 %
    bdir2 = make_benchmark(tmp_path / "on2", refresh_hz=180.0, duration_s=5)
    _set_vsync_on(bdir2, ms2)
    assert pr.budget_verdict(pr.load_benchmark(bdir2)).ok is False


def _write_frames_with_gc(bdir, rows):
    """rows: list of (pass, t_s, frame_ms, gc0, gc_pause_ms, alloc_kb)."""
    import csv
    summ = json.loads((bdir / "summary.json").read_text(encoding="utf-8"))
    summ["passes"] = []
    summ["settings"]["duration_s"] = 60
    (bdir / "summary.json").write_text(json.dumps(summ), encoding="utf-8")
    with open(bdir / "frames.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["pass", "frame", "t_s", "frame_ms", "cpu_process_ms", "gpu_ms", "calm",
                    "gc0", "gc1", "gc2", "gc_pause_ms", "alloc_kb"])
        for i, (p, t, ms, g0, pause, alloc) in enumerate(rows):
            w.writerow([p, i, f"{t:.4f}", f"{ms:.4f}", "1.0", "3.0", "0.5", g0, 0, 0, f"{pause:.3f}", f"{alloc:.2f}"])


def test_hitch_analysis_separates_gc_and_screenshot_hitches(tmp_path):
    # 60 s at ~290 FPS (3.45 ms). Hitches: a GC every ~34 s (t≈10, 44) -> GC-coincident;
    # one hitch right after the 15 s screenshot -> screenshot; one unexplained hitch at t≈50.
    rows, t, gc = [], 0.0, 0
    special = {10.0: ("gc", 24.0), 44.0: ("gc", 30.0), 15.05: ("shot", 18.0), 50.0: ("other", 22.0)}
    pending = sorted(special.items())
    while t < 60.0:
        ms, pause = 3.45, 0.0
        if pending and t >= pending[0][0]:
            kind, ms = pending.pop(0)[1]
            if kind == "gc":
                gc += 1
                pause = ms - 3.0
        t += ms / 1000.0
        rows.append(("all_on", t, ms, gc, pause, 1.5))
    bdir = make_benchmark(tmp_path / "gc", refresh_hz=180.0, duration_s=5)
    _write_frames_with_gc(bdir, rows)
    b = pr.load_benchmark(bdir)
    h = pr.hitch_analysis(b)
    assert h.has_gc
    assert h.screenshot_hitches == 1
    assert h.hitches == 3 and h.gc_hitches == 2
    assert h.gc0 == 2
    assert 400 < h.alloc_kb_per_s < 500  # 1.5 KB/frame at ~290 FPS
    md = "\n".join(pr._hitch_section(b))
    assert "GC ile çakışan" in md and "karışık" in md


def test_hitch_analysis_without_gc_columns(tmp_path):
    bdir = make_benchmark(tmp_path / "old", refresh_hz=144.0, duration_s=5)
    b = pr.load_benchmark(bdir)
    h = pr.hitch_analysis(b)
    assert h.has_gc is False and h.gc_share is None
    assert "GC sütunları yok" in "\n".join(pr._hitch_section(b))
