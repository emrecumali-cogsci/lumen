# Güncelleme: GC tanılama, takılma düzeltmesi ve `RestartIntro()` (2026-11-08)

Bu paket, `AKTARIM.md` 5. bölümdeki iki açık konuyu ele alıyor: **~34 sn'de bir görülen takılmalar** ve **fuar modunda oturumlar arası sahne yeniden yükleme**. Yalnızca senin dokunmadığın dosyaları değiştiriyor; üzerine kopyalaman güvenli.

## Paketteki dosyalar (aynı yollara kopyala, üzerine yaz)

| Dosya | Değişiklik |
|---|---|
| `game/Scripts/World/LumenWorld.cs` | `RestartIntro(float calm = 0.3f)` eklendi; shader parametre isimleri önbellekte; geliştirici argümanı `--restart-intro-at=T` |
| `game/Scripts/World/Wisp.cs` | `ResetToStart()` eklendi; shader parametre isimleri önbellekte |
| `game/Scripts/World/CameraRig.cs` | `Snap(calm)` eklendi (ışık başa dönünce kamera süzülmeden atlar) |
| `game/Scripts/Benchmark/BenchmarkRecorder.cs` | `frames.csv`'ye GC sütunları: `gc0, gc1, gc2, gc_pause_ms, alloc_kb` |
| `game/Scripts/Benchmark/BenchmarkRunner.cs` | GC sayaçlarını her kare okur; ekrandaki yazıyı her kare yeniden oluşturmaz |
| `tools/perf_report.py` | **VSync açık** ölçümde başarı ölçütü artık kaçan kare oranı (≤ %0,1) — senin bulduğun hata. Yeni **"Takılma analizi"** bölümü |
| `tools/tests/test_perf_report.py` | Yeni testler (toplam 35) |
| `docs/BENCHMARK_FORMAT.md` | Yeni isteğe bağlı sütunlar |

## 1. Takılmalar — bulgu ve düzeltme

**Bulgu:** Oyun kare başına ortalama **~1,5 KB** bellek çöpü üretiyordu. Büyük kısmı `SetShaderParameter("isim", …)` / `GlobalShaderParameterSet("isim", …)` çağrılarından: C#'ta düz metin her çağrıda yeni bir `StringName` nesnesi oluşturur (11 çağrı/kare). ARTHURO'da 289 FPS × 1,5 KB ≈ 440 KB/sn → ~34 sn'de ~15 MB; bu, .NET'in gen0 temizlik eşiğiyle uyumlu. Yani gördüğün periyodik takılma büyük olasılıkla bu.

**Düzeltme:** İsimler `static readonly StringName` olarak bir kez oluşturuluyor. Ölçüm (aynı benchmark, bu ortamda): **1,51 → 0,41 KB/kare (−%73)**. Kalan kısmın önemli bölümü benchmark'ın kendi sahte girdisinden.

> **Senin kodun için ipucu:** `FairUi`, `Hud`, `ScoreTracker` vb. içinde her karede çalışan yerlerde de aynı kalıp varsa (`SetShaderParameter("…")`, `GetNode("…")`, her kare `$"…"` ile `Label.Text` yazmak) aynı şekilde önbelleğe al / yalnızca değer değişince yaz.

**Doğrulama için (ARTHURO'da, tepsi uygulamaları mümkünse kapalı):**
```
Lumen.exe --fullscreen --bench --bench-out=C:\lumen_bench
bridge\.venv\Scripts\python.exe tools\perf_report.py C:\lumen_bench\benchmark_<...> --out docs\perf\perf_raporu.md
```
Raporun **"Takılma analizi"** bölümü artık şunları otomatik veriyor: takılma sayısı ve aralığı, ekran görüntüsü kaynaklı olanlar (ayrı sayılır), **GC ile çakışan takılma oranı**, GC sayıları, toplam GC duraklaması, bellek ayırma hızı. Yorum satırı nedeni sınıflandırır:
- GC ile çakışma ≥ %70 → kalan bellek ayırmalarını azalt.
- ≤ %20 → neden oyun dışı (tepsi uygulamaları, işletim sistemi, sürücü).

Eski ölçümlerde (GC sütunu yok) bu bölüm "değerlendirilemedi" der; sorun değil.

## 2. `RestartIntro()` — fuar modunda sahne yeniden yükleme yerine

`LumenWorld.RestartIntro(calm)` sahneyi yeniden yüklemeden açılışı tekrarlar: ışık yolun başına döner ve 3,5 sn'de yeniden tutuşur, karanlık ve sis geri gelir, post-efekt siyahtan açılır, çalışan darbe temizlenir, kamera süzülmeden başa atlar. Dünya (tohum) aynı kalır. Köprüye `intro_restart` marker'ı gönderir. Bu ortamda ekran görüntüleriyle doğrulandı.

**Yapman gereken (G2, `FairSession`):** Oturumlar arasındaki sahne yeniden yüklemesini şununla değiştir:
```csharp
// siyah geçişin (ScreenFader) en karanlık anında:
var world = GetTree().CurrentScene as Lumen.World.LumenWorld;
world?.RestartIntro(0.3f);
```
Notlar:
- `RestartIntro` post-efekt `fade`'ini de 0'dan başlatır (2,2 sn). `ScreenFader` ile çakışıyorsa (çift kararma), `ScreenFader`'ı biraz daha kısa tut ya da açılışı yalnızca birine bırak — gözle karar ver, ekran görüntüsü at.
- `FairSession` autoload olarak kalabilir; yeniden yükleme kalktığı için oturum değişiminde sinyal aboneliklerinin yeniden bağlanması gerekmez — varsa o kodu temizle.
- Kontrol: 10 oturumluk öz-test yine geçmeli; ayrıca bir oturumdan diğerine geçişi elle izle (takılma, sıçrama, çift kararma var mı?).
- Elle denemek için: `Lumen.exe -- --restart-intro-at=6` (6. saniyede bir kez çağırır).

## 3. Sonraki ölçüm için protokol notu

ARTHURO ölçümünü bu sürümle **bir kez daha** al (VSync kapalı, tüm geçişler) ve önceki raporla karşılaştır: takılma sayısı/aralığı ve "Takılma analizi" yorumu, PR açıklamasına eklensin. Orta seviye ikinci makine ölçümü de bu sürümle yapılmalı.
