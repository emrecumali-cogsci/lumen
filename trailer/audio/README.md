# Lumen fragmanı — ses (B)

Tüm müzik ve efektler `make_audio.py` ile kodla üretilir (numpy + scipy; dış örnek/ses dosyası yok).
Zamanlar `docs/TRAILER.md` sözleşmesine göredir.

## Yeniden üretme
```bash
pip install --break-system-packages numpy scipy matplotlib   # gerekirse
python3 trailer/audio/make_audio.py          # üret + doğrula + spektrogram + mp3
python3 trailer/audio/make_audio.py --no-verify   # yalnızca WAV üret
```
Gereken: Python 3, numpy, scipy, matplotlib, ffmpeg (ölçüm ve mp3 için). Süre ≈ 1,5 dk.

## Çıktılar
| Dosya | Açıklama |
|---|---|
| `lumen_60.wav` | Ana kurgu, 60,000 sn |
| `lumen_30.wav` | 30 sn kesim (ayrı düzenleme, ana dosyadan kesilmez) |
| `lumen_15.wav` | 15 sn kesim (ayrı düzenleme) |
| `lumen_60_preview.mp3` | Hızlı dinleme için 192 kb/sn mp3 |
| `lumen_60_spectrogram.png` | 60 sn spektrogram + kısa süreli loudness eğrisi |

Biçim: 48 kHz, 24-bit, stereo. Hedef: −16 LUFS (entegre), gerçek tepe ≤ −1,3 dBTP.

## Olaylar
- Varsayılan zamanlar sözleşmeden: blink 17,0 · pencereler 22,0 / 29,0 · seçimler 25,5 / 31,5 · logo vuruşu 55,3 · 59,5'te sessizlik.
- `trailer/render/events.json` varsa betik blink/window/select zamanlarını (ve seçilen kristalin pencere içindeki sırasını) oradan okur; sözleşmeden farkı ekrana yazar. Görüntü yeniden render edildiyse sesi de yeniden üretin.
- Kesimler `VERSIONS` tablosundaki parça eşlemesiyle (kesim zamanı → kaynak zamanı) kurulur; akorlar, çanlar, nabız notaları ve efektler kaynak zamanda üretilip kesime yeniden zamanlanır. Logo vuruşu: 30 sn'de 26,3, 15 sn'de 12,3.

## Yapı (kısaca)
D majör / lidyen renk; drone (D1/D2), dedüne additif pad akorları (bölüm sınırlarında değişir), filtreli gürültü dokuları, cam/çan tınıları, sentetik IR'li konvolüsyon reverb, yumuşak kompresör, BS.1770 loudness ölçümü, 4× örneklemeli true-peak limitleyici.
Ayar noktaları: `CHORDS` (armoni), `PARAMS` (bölüm dinamikleri), `VERSIONS` (kesimler), `CONTRACT` (olay zamanları).
