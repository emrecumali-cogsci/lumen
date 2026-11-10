# Lumen — Aktarım notu (2026-11-09)

Yeni bir Claude oturumu ya da ekip üyesi buradan devam eder. Önceki notlar: `docs/AKTARIM.md` (ekip üyesinin G1/G2 notu), `docs/GUNCELLEME_GC_RESTART.md`, `docs/GUNCELLEME_SSVEP.md`, `docs/MAXI_ILK_DENEME.md`.

## 1. Proje durumu (tek bakış)

| Parça | Durum |
|---|---|
| Oyun (Godot 4.7 C#) | Sakinlik → ışık, göz kırpma → dalga, **SSVEP kristal seçimi** (kare kilitli, her yenileme hızı), fuar modu (ekip üyesi), benchmark, fragman modu |
| Köprü (Python) | Simülatör, **MAXI/Unicorn LSL modülleri**, eğitimsiz FBCCA + tuzak frekanslar (bakılmıyorken yanlış seçim ~%5, sentetik), sinyal kontrol aracı `python -m lumen_bridge.check --alpha-test`; testler 47/47 |
| Gerçek EEG | **Henüz denenmedi.** İlk cihaz MAXI → `docs/MAXI_ILK_DENEME.md` |
| Fragman | Ses ✅, kurgu hattı ✅, kapanış kartı + V-Able logosu ✅. **Son render + son kurgu yapılmadı** (aşağıda) |
| Ekip üyesinin bekleyen işi | `GUNCELLEME_GC_RESTART.md` ve `GUNCELLEME_SSVEP.md` birleştirmeleri, ikinci makine ölçümü |

## 2. Fragman — kalan iş (Windows, ekran kartlı makinede ~15 dk)

Burada (ekran kartsız) render 1,5–2 saat sürdüğü için durduruldu. Sözleşme: `docs/TRAILER.md` (9:16, 1080×1920, 30 fps, 60 sn; TR/EN; 60/30/15 + sessiz fuar).

**Son düzeltme (render'a dahil, kodda hazır):** dikey kadrajda üst kısımda görünen sert çizgi = volumetrik sisin gökyüzünü kapsamaması. Fragman modunda `VolumetricFogSkyAffect = 1` yapıldı (`Scripts/Trailer/TrailerDirector.cs`); test karelerinde çizgi kayboldu. Oyunun kendi görünümü değişmedi. (`trailer/render/` altındaki eski kareler bu düzeltmeden **önce**; kullanma.)

**Adımlar:**
1. Render (Godot 4.7.2 **.NET**, konsol exe):
   ```
   powershell -ExecutionPolicy Bypass -File game\Scripts\Trailer\render_trailer.ps1 -Godot "C:\...\Godot_v4.7.2-stable_mono_win64_console.exe"
   ```
   Çıktı: `trailer\render\frames\00000–01799.png` + `trailer\render\events.json`. Önce hızlı kontrol: `-Stills "10,30,50"` (kareler `%TEMP%\lumen_trailer_stills`).
   Kontrol: `events.json` → blink 17.0, window 22.0/29.0, select 25.5/31.5 (ses bunlara hizalı).
2. Kurgu (Python + ffmpeg PATH'te):
   ```
   pip install pillow numpy scipy pycairo
   python trailer\compose\compose.py
   ```
   ~10 dk; çıktı `trailer\out\lumen_trailer_{60,30,15,fair}_{tr,en}.mp4`. İnceleme kareleri: `--lang tr --stills 3,10,17.3,24,26,33,40,50,57.5`.
3. Kontrol: süreler (60/30/15), fuar sürümlerinde ses yok, metinler güvenli alanda, çizgi artefaktı yok, göz kırpma anında (17 sn) parlama rahatsız edici değil.

Yazı tipleri `trailer/assets/fonts/` içinde (Inter, SIL OFL lisansı). Logo `trailer/assets/vable-logo-white.png` (sitedekinin kırpılmış hâli). Ses: `trailer/audio/` (yeniden üretmek: `python trailer/audio/make_audio.py`; hiç dinlenmedi — dinleyip geri bildirim verin).

## 3. Açık kararlar (proje sahibi)
- Fuar modu 8 karar (ekip üyesinin sayfası) — onay bekliyor.
- `docs/perf/` ekran görüntüleri repoya girsin mi (~100 MB)?
- Fuar monitörü (120/144 Hz önerilir; motor her hızda çalışıyor).
- Uygulama simgesi (`.ico`).
- Fragmanın yatay (16:9) sürümü istenirse aynı fragman moduyla yeni kamera kurgusu gerekir.

## 4. Sıradaki teknik adımlar (öncelik sırasıyla)
1. **MAXI ilk deneme** → `maxi_check.json` + köprü logu → `--ssvep-margin` ayarı.
2. Fotodiyot zamanlama testi (`--photodiode` modu hazır) → `--display-latency-ms`.
3. Kristal uyanma parlaklığını gerçek ekranda ayarla; ses tasarımını oyuna taşı (fragman sesleri başlangıç).
4. cVEP (sözleşmede yer ayrıldı), motor imgeleme (MAXI), IDUN.

## 5. Yeni Claude oturumu için başlangıç istemi
> `docs/AKTARIM_FRAGMAN_VE_DURUM.md` dosyasını oku; Türkçe yanıtla. Token bütçesi sınırlı: alt ajanları yalnızca büyük ve paralel işlerde kullan, doğrulamaları kısa tut, uzun render/ölçümleri kullanıcının ekran kartlı makinesine bırak. `PROTOCOL.md`, `STIMULUS.md`, `TRAILER.md` sözleşmedir; değiştirmeden önce sor.
