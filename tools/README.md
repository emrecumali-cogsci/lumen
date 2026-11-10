# tools/

## perf_report.py — benchmark raporu

`Lumen.exe --bench` çıktısından (biçim: `docs/BENCHMARK_FORMAT.md`) Markdown rapor ve PNG grafikler üretir.

### Kurulum

```
pip install numpy matplotlib
```

### Kullanım

```
python tools/perf_report.py docs/perf/FUAR-PC_20261108 [docs/perf/LAPTOP_20261107 ...] ^
    [--out docs/perf/perf_raporu.md] [--presentmon presentmon.csv] [--baseline-pass all_on]
```

- Tek klasör → tek makine raporu; birden fazla klasör → ek olarak makineler arası karşılaştırma.
- Klasörde `summary.json` ve `frames.csv` olmalı. İçinde tek benchmark olan üst klasör de verilebilir.
- Grafikler raporun yanındaki `<rapor_adı>_grafikler/` klasörüne yazılır (150 dpi).
- `--presentmon`: Intel PresentMon CSV'si (1.x ve 2.x sütun adları desteklenir). Birden fazla klasörde
  her klasör için sırayla bir tane verin. Verilmezse benchmark klasöründeki `presentmon*.csv` otomatik kullanılır.
- `--baseline-pass`: efekt maliyeti ve başarı ölçütü için referans geçiş (varsayılan `all_on`).

### Rapor neyi gösterir

- **Sonuç:** referans geçişte p99 kare süresi ≤ `1000 / refresh_hz` ise "Hedef karşılandı".
- Geçiş tablosu, efekt maliyeti (`all_on` − `no_<efekt>` ortalama kare süresi), grafikler, `all_on` ekran görüntüleri.
- İstatistikler `frames.csv`'den yeniden hesaplanır; `summary.json` ile %2'den fazla fark varsa uyarı verilir
  (oyun tarafındaki hata işareti).
- VSync açıkken kare süresi yenileme hızına kilitlenir; efekt maliyeti için VSync kapalı ölçüm önerilir.

### Testler

```
python -m pytest tools/tests
```

Sentetik benchmark klasörü üretmek için: `python tools/tests/benchfixture.py <hedef_klasör> --machine TEST-PC`
