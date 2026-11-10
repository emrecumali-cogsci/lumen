# Güncelleme: SSVEP kristal seçimi + Unicorn/MAXI köprüsü (2026-11-09)

Önceki güncelleme (`GUNCELLEME_GC_RESTART.md`) uygulandıktan sonra uygulanır. Sözleşme: `docs/STIMULUS.md`.

## Ne geldi

- **Oyun:** 9 kristal kare sayacına kilitli SSVEP ile titreşir (her yenileme hızında çalışır). Işık bir kristal kümesine yaklaşınca 4 sn'lik pencere açılır; seçilen kristal kalıcı olarak "uyanır". Köprü yokken `1`–`9` tuşları seçer. `--photodiode` (sol üstte fotodiyot karesi) ve `--stim-off` argümanları. Benchmark modunda titreşim kapalı.
- **Köprü:** `--backend unicorn` / `--backend maxi` (LSL'den EEG okur), eğitimsiz SSVEP sınıflandırıcı (FBCCA), sentetik EEG oynatıcı (`python -m lumen_bridge.replay`).
- **Doğrulandı (bu ortamda):** oyun + köprü (unicorn modülü) + sentetik EEG birlikte: bakılan kristal ~1,6 sn'de seçildi; bakılmayan 5 pencerenin hiçbirinde seçim olmadı. Testler: köprü 45/45.

## Dosyalar — üzerine kopyala

| Dosya / klasör | Not |
|---|---|
| `game/Scripts/Stimulus/` (yeni klasör, `.uid`'ler dahil) | |
| `game/Scripts/World/WorldGenerator.cs`, `game/Scripts/World/LumenWorld.cs` | Senin dokunmadığın dosyalar |
| `game/Shaders/crystal.gdshader` | |
| `game/Scenes/Main.tscn` | `Stimulus` düğümü eklendi |
| `bridge/lumen_bridge/` (tümü), `bridge/tests/`, `bridge/pyproject.toml` | Köprü kodunu değiştirmediysen tümüyle üzerine yaz |
| `docs/STIMULUS.md` | Yeni |

**Elle birleştir (ikimiz de değiştirdik):** `game/README.md` → "Kristaller ve titreşim" bölümü; `bridge/README.md` → Unicorn/MAXI, oynatıcı ve `display_latency_ms` bölümleri. Bu zip'teki README'lerden ilgili bölümleri kendi README'ne ekle.

Kopyaladıktan sonra: `bridge\.venv\Scripts\pip install -e .[lsl]` (yeni bağımlılık: `scipy`), `pytest` (45 geçmeli), `dotnet build`.

## Senden istenenler (G1/G2 ile ilgili)

1. **Paket:** `build_windows.ps1` köprüyü paketlerken `scipy` ve `pylsl` (liblsl DLL'i dahil) pakete girmeli. Paketli köprüyle `--backend unicorn --help` çalışıyor mu kontrol et.
2. **Fuar modu:** Fuar oturumunda `StimulusEngine` açık kalacak. `FairSession` kalibrasyon/sonuç ekranlarında pencere açılmasın — oyun aşaması dışında `StimulusEngine.Instance.Enabled = false`, oyun başlarken `true` (false yapmak açık pencereyi de kapatır). Skor için `StimulusEngine.AwakenedCount` hazır; sonuç kartına "uyandırılan kristal" eklemek isteyebilirsin (önce proje sahibine sor).
3. **Performans:** Bu sürümle benchmark'ı bir kez daha al (titreşim benchmark'ta kapalı, sonuçlar karşılaştırılabilir). Normal modda 2–3 dk oyna ve titreşen kristalleri gözle kontrol et: titreşim düzgün mü, ekran yırtılması var mı, kristal uyanma efekti gerçek ekranda fazla mı soluk?

## Cihaz geldiğinde

İlk cihaz **BrainAccess MAXI**: adım adım `docs/MAXI_ILK_DENEME.md`. Önce `python -m lumen_bridge.check --alpha-test` ile sinyal doğrulanır, sonra oyun.
