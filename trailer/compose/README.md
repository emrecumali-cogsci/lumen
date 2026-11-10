# Fragman kurgusu (C)

`compose.py`, `docs/TRAILER.md` sözleşmesine göre oyun karelerinin üstüne yazıları, sentetik EEG panelini ve kapanış kartını ekler, ardından tüm kesimleri ffmpeg ile kodlar.

## Gereksinimler
Python 3, numpy, scipy, Pillow (raqm ile), **pycairo** (`pip install --break-system-packages pycairo`), ffmpeg, Inter fontları (`/usr/share/fonts/opentype/inter/`). Köprü kodu `bridge/` klasöründen doğrudan içe aktarılır.

## Kullanım
```
python compose.py                      # gerçek girdilerle: render/frames, render/events.json, audio/*.wav
python compose.py --placeholder        # yer tutucu kare/olay/sessiz ses ile (_placeholder/)
python compose.py --lang tr --cut 30   # tek dil / tek kesim (60|30|15|fair|all)
python compose.py --stills 3,10,24,57  # kontrol için PNG (out/stills/), zamanlar seçilen kesimin ekseninde
```
Çıktılar `trailer/out/lumen_trailer_{60,30,15,fair}_{tr,en}.mp4` dosyalarına yazılır. Fuar sürümü, 60 sn videonun sessiz kopyasıdır (`-c copy -an`).

## Notlar
- EEG paneli: `SyntheticEeg` ile 8 kanal üretilir (O1, Oz, O2, POz, PO3, PO4, PO7, PO8). Pencerede bakılan (seçilen) kristalin kodu `STIMULUS.md` tablosundan okunur. Skorlar `SsvepSession` ile her 0,25 sn'de hesaplanır. Betik, seçim anında seçilen kristalin açıkça önde olmasını ve gerçek karar kuralının yalnızca o kristal için tetiklenmesini **assert** eder. Bu koşulu sağlayan ilk tohum otomatik olarak seçilir.
- Kesimlerde birleşim noktalarına 8 karelik çapraz geçiş konur. Kesimde 1,5 sn'den kısa kalan yazılar gösterilmez. Kırpılan yazıların giriş ve çıkışı kesim sınırına göre yumuşatılır.
- Kristal renkleri `events.json` içindeki `"colors": {"crystal_4": "#47D6FF", ...}` alanından alınır. Bu alan yoksa çift numaralı kristaller cyan, tek numaralılar mor olur.
