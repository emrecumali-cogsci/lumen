# BrainAccess MAXI ile ilk deneme

Hedef: MAXI'den gelen sinyalin sağlam olduğunu doğrulamak, sonra oyunda bir kristali bakarak uyandırmak. Süre: ~30 dk.

## 0. Hazırlık
- Köprü kurulu ve güncel: `bridge\.venv\Scripts\pip install -e .[lsl]` (scipy + pylsl).
- Oyun bu sürümle derlenmiş (`docs/GUNCELLEME_SSVEP.md`).
- Ortam: monitörden ~60–70 cm, oda ışığı loş ama karanlık değil, telefon/şarj aleti başlıktan uzak.

## 1. Başlık
- Başlığı tak; **ense elektrotları (O1, Oz, O2, PO3, PO4, Pz)** öncelikli. Kuru elektrotlarda saçı elektrot altından ayır, başlığı enseye doğru hafifçe çek; birkaç dakika otursun (kuru elektrot temasının oturması zaman alır).
- BrainAccess Board'da cihazı bağla, sinyal kalitesi ekranında ense kanallarını kontrol et, **LSL yayınını aç**.

## 2. Sinyal kontrolü (en önemli adım)
```
bridge\.venv\Scripts\python -m lumen_bridge.check --alpha-test --json maxi_check.json
```
Araç şunları söyler:
- Hangi LSL akışları var, hangisini seçti, **kanal etiketleri akıştan geliyor mu**. Gelmiyorsa etiketleri BrainAccess Board'daki sırayla `--channels Fp1,Fp2,...` ile vermek gerekir (çıktıdaki uyarıya bak).
- **Birim:** volt ise köprü otomatik çevirir; sadece not et.
- **Kanal kalitesi** (◆ = SSVEP kanalı). Ense kanallarının çoğu "iyi" olmalı; zayıfsa ipucunu uygula, tekrar ölç.
- **Alfa testi:** 15 sn gözler açık, 15 sn kapalı. Ense kanallarından en az birinde oran **≥ 1,5** → elektrotlar gerçek EEG alıyor. Hiçbirinde yoksa oyuna geçme; temas/konumu düzelt, tekrar dene.

`maxi_check.json` dosyasını sakla (bana gönder).

## 3. Oyun
```
bridge\.venv\Scripts\python -m lumen_bridge --backend maxi --lsl-stream "<araçtaki ad>" --log-level INFO
```
Logda `maxi: decoding on [...]` (hangi kanallar) ve `EEG unit scale` satırlarını gör. Sonra oyunu aç; ışık bir kristale yaklaşınca kristal titreşir ("Bir kristale odaklan"). **Titreşen kristale doğrudan bak**, göz kırpmamaya çalış, çeneni gevşet.

## 4. Denemeler (not al)
| Deneme | Ne yap | Not et |
|---|---|---|
| A — bak | 10 pencere, her birinde titreşen kristale bak | kaç tanesi seçildi, kaç sn'de, yanlış seçim var mı |
| B — bakma | 5 pencere, bilerek başka yere (ekranın boş köşesine) bak | seçim oldu mu (olmamalı) |

- A'da çok az seçim varsa: köprüyü `--ssvep-margin 1.25` ile yeniden başlat, A'yı tekrarla.
- B'de seçim oluyorsa: `--ssvep-margin 1.5`.
- Köprü logundaki `SSVEP select ... (ratio ..., ... s data)` satırları ve `maxi_check.json` bana yeterli; buna göre eşiği ve gerekirse frekans tablosunu ayarlarız.

## Sık sorunlar
- **"no LSL EEG stream found"**: BrainAccess Board'da LSL yayını açık mı? Güvenlik duvarı LSL'i (UDP/TCP 16571–16604) engelliyor olabilir.
- **"has none of the SSVEP channels"**: etiketler gelmiyor → `--channels` ver.
- **Hep "timeout", hiç seçim yok**: önce alfa testinin iyi olduğundan emin ol; sonra margin'i düşür; titreşen kristale yeterince yakından (ekranda büyük) baktığından emin ol.
