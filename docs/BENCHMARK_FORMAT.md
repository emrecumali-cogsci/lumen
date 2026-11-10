# Benchmark Çıktı Formatı (v1)

Oyunun `--bench` modu ile `tools/perf_report.py` arasındaki sözleşme. Değiştirirken `format_version`'ı artır ve iki tarafı birlikte güncelle.

## Çalıştırma

```
Lumen.exe --bench [--bench-duration=60] [--bench-out=<klasör>] [--bench-passes=all,no_ssao,...]
```
(Godot editörden: `godot --path game -- --bench ...` — kullanıcı argümanları `--` sonrası; oyun hem `OS.GetCmdlineUserArgs()` hem `OS.GetCmdlineArgs()` içinde arar.)

- `--bench-duration`: her geçişin ölçüm süresi, saniye (varsayılan 60). Her geçişten önce ölçülmeyen 3 sn ısınma.
- `--bench-out`: çıktı kök klasörü. Varsayılan: `user://benchmark/` (Windows: `%APPDATA%\Godot\app_userdata\Lumen\benchmark\`). Oyun bitince tam yolu konsola ve ekrana yazar.
- `--bench-passes`: virgüllü geçiş listesi (varsayılan hepsi, aşağıdaki sırayla).
- `--bench-vsync=on|off`: varsayılan **off**. VSync açıkken kare süresi yenileme hızına kilitlenir ve efekt maliyetleri ölçülemez. `on` yalnızca "fuar koşullarında gerçekte ne görülür" ölçümü için kullanılır. Geçerli mod `system.vsync` alanına yazılır.
- Bitince oyun kendiliğinden kapanır (çıkış kodu 0; hata olursa 1).

## Geçişler (passes)

| id | açıklama |
|---|---|
| `all_on` | Tüm efektler açık (varsayılan görünüm) |
| `no_ssao` | SSAO kapalı |
| `no_ssr` | SSR kapalı |
| `no_volfog` | Volumetrik sis kapalı |
| `no_dof` | Alan derinliği (DOF) kapalı |
| `no_glow` | Glow kapalı |
| `minimal` | Yukarıdakilerin hepsi kapalı |

Her geçişte dünya aynı tohumla (`seed`) kurulur, kamera aynı deterministik rotayı izler, calm aynı senaryoyu izler (aşağıda), köprü bağlantısı ve klavye girişi devre dışıdır.

**Calm senaryosu** (geçiş içi zaman `s`, süre `D`): `calm = 0.5 - 0.5*cos(2π s / D)` → 0'dan 1'e çıkıp 0'a iner. Her 5 sn'de bir `blink` darbesi.

## Klasör yapısı

```
benchmark_<makine>_<YYYYMMDD-HHMMSS>/
├── summary.json
├── frames.csv
└── shots/<pass_id>_<t>s.png     (her geçişte s = 0.25D, 0.5D, 0.75D anlarında)
```
`<makine>`: bilgisayar adı (`OS.GetEnvironment("COMPUTERNAME")` / `HOSTNAME`), dosya adına uygun hâle getirilmiş.

## frames.csv

Başlık satırı zorunlu, virgülle ayrılmış, ondalık ayırıcı nokta.

| sütun | tür | açıklama |
|---|---|---|
| `pass` | str | geçiş id |
| `frame` | int | `Engine.GetProcessFrames()` |
| `t_s` | float | geçiş başından beri süre (sn) |
| `frame_ms` | float | önceki kareden bu yana geçen gerçek süre (ms, `Time.GetTicksUsec` farkı) |
| `cpu_process_ms` | float | `Performance.TimeProcess` × 1000 |
| `gpu_ms` | float | `RenderingServer.ViewportGetMeasuredRenderTimeGpu` (ms; ölçüm yoksa boş) |
| `calm` | float | o anki calm |

| `gc0`, `gc1`, `gc2` | int | *(isteğe bağlı; GC tanılamalı sürümden itibaren)* karenin başındaki toplam .NET GC sayısı (`GC.CollectionCount(n)`) |
| `gc_pause_ms` | float | *(isteğe bağlı)* önceki kareden bu yana GC duraklaması (`GC.GetTotalPauseDuration` farkı) |
| `alloc_kb` | float | *(isteğe bağlı)* önceki kareden bu yana yönetilen bellek ayırma (KB; ~8 KB'lık adımlarla güncellenir, ortalaması anlamlıdır) |

Yalnızca ısınma sonrası kareler yazılır. İsteğe bağlı sütunlar eski kayıtlarda yoktur; `perf_report.py` o durumda takılma analizinde GC değerlendirmesini atlar. `format_version` 1 olarak kalır (yalnızca sütun eklendi).

## summary.json

```json
{
  "format_version": 1,
  "game_version": "0.1.0",
  "created_utc": "2026-11-08T10:00:00Z",
  "machine": "FUAR-PC",
  "system": {
    "os": "Windows 11 ...", "cpu": "...", "cpu_cores": 16, "ram_gb": 32.0,
    "gpu": "...", "gpu_vendor": "...", "gpu_driver": "...", "rendering_method": "forward_plus",
    "rendering_driver": "vulkan", "resolution": [1920, 1080], "window_mode": "exclusive_fullscreen",
    "refresh_hz": 144.0, "vsync": "enabled"
  },
  "settings": { "duration_s": 60, "warmup_s": 3, "seed": 20261108 },
  "passes": [
    {
      "id": "all_on",
      "frames": 8640,
      "avg_fps": 143.9,
      "frame_ms": { "mean": 6.95, "median": 6.94, "p95": 7.2, "p99": 7.6, "max": 18.3 },
      "low_1pct_fps": 131.6,
      "gpu_ms_mean": 4.1,
      "missed_frames": 3,
      "missed_pct": 0.03
    }
  ]
}
```

- **missed_frames:** `refresh_hz` biliniyorsa, `frame_ms > 1.5 × (1000/refresh_hz)` olan kare sayısı (yaklaşık kaçan vsync). Bilinmiyorsa `null`.
- **low_1pct_fps:** en yavaş %1 karenin ortalama süresinden hesaplanan FPS.
- Ölçülemeyen alanlar `null` olur, alan atlanmaz.
