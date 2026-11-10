# Lumen fragmanı — üretim sözleşmesi (v1)

Üç parça bu dosyaya göre çalışır: **(A) oyun görüntüsü** (Godot fragman modu), **(B) ses** (kodla üretilen müzik/efekt), **(C) kurgu** (yazılar, sentetik EEG paneli, kesimler, kodlama). Zamanlar **saniye**, ana kurgu ekseninde (0–60).

## Format
- **9:16 dikey, 1080×1920, 30 fps**, 60.0 sn = 1800 kare.
- Sosyal medya güvenli alanı: üst 220 px ve alt 380 px'e önemli yazı/öğe koyma; yatay kenarlardan 90 px.
- Teslim: H.264 (yuv420p, `-crf 18 -preset veryfast`), AAC 192 kb/sn 48 kHz stereo, `+faststart`.

## Işığa duyarlılık kuralı (zorunlu)
Gerçek oyundaki 8–15 Hz SSVEP titreşimi fragmanda **gösterilmez**. Fragman modunda titreşen kristaller **≤ 2 Hz yumuşak bir parıltı** (sinüs, parlaklık farkı orta düzey) olarak çizilir. Hiçbir karede geniş alanlı ani parlaklık değişimi > 3/sn olmaz (Harding / ITU-R BT.1702 ruhu). Uyanma patlaması tek seferlik ve yumuşak kenarlı olmalı.

## Zaman çizelgesi (ana kurgu, 60 sn)

| Bölüm | t (sn) | Görüntü (A) | Olaylar | Ses (B) | Metin (C) TR / EN |
|---|---|---|---|---|---|
| 1 Uyanış | 0.0–6.0 | Siyah → yakın, alçak kamera; ışık (wisp) tutuşur | `restart` t=0.0 (tutuşma 3.5 sn); calm 0.15 | Derin, alçak drone girer; tutuşmada yumuşak "nefes" | 1.0–5.5: **Karanlıkta bir ışık.** / *In the dark, a light.* |
| 2 Sakinlik | 6.0–16.0 | Kamera yavaşça yükselir/geriler; ışık büyür, sis açılır | calm 0.15 → 0.9 (smoothstep, 6–14), sonra 0.9 | Pad akorları açılır, parlaklık calm ile artar | 7.0–15.0: **Sakinliğin onu büyütür.** / *Your calm makes it grow.* |
| 3 Dalga | 16.0–21.0 | Orta plan, ışığın arkasından | `blink` t=17.0 (zeminde halka) | Halka için kısa, parlak "whoosh + shimmer" t=17.0 | 16.5–20.5: **Bir göz kırpışı, bir dalga.** / *A blink, a wave.* |
| 4 Bakış | 21.0–36.0 | Işık bir kristal kümesine yaklaşır; 3 kristal parıldar (≤2 Hz); biri uyanır; ikinci pencere, ikinci uyanış | `window` t=22.0 hedefler W1=[A,B,C]; `select` A t=25.5; `window` t=29.0 W2=[D,E,F]; `select` E t=31.5 | Pencere boyunca ince "kristal" tını katmanı; `select` anlarında parlak çan/akor (25.5, 31.5) | 22.0–28.5: **Bakışınla uyandır.** / *Wake it with your gaze.* — Alt panel: sentetik EEG (21.5–36.0) |
| 5 Teknoloji | 36.0–46.0 | Aynı bölgede yavaş yörünge; uyanmış kristaller | — | Ritimsiz ama ileri giden nabız | 36.5–45.5 üç satır sırayla (her biri ~3 sn): **Gerçek zamanlı EEG** / *Real-time EEG* · **Kalibrasyon gerektirmez** / *No calibration* · **8 ve 32 kanal** / *8 & 32 channels* — panel sürer |
| 6 Dünya | 46.0–55.0 | Yüksek, geniş vinç çekimi; çok sayıda uyanmış kristalle aydınlanan dünya | t=46.0'da (kesmeyle) 6 kristal uyanmış hâlde; calm 0.95 | Tam açılmış crescendo | — |
| 7 Kapanış | 55.0–60.0 | Görüntü 55.0–56.0 siyaha iner | — | Logo vuruşu t=55.3, uzun kuyruk, 59.5'te sessizlik | 55.5–60: **LUMEN** · **Zihninle oyna.** / *Play with your mind.* · küçük: TR **V-Able Bilişsel Bilimler Laboratuvarı** / EN **V-Able Cognitive Science Lab** · **Recep Tayyip Erdoğan Üniversitesi** · **vable.erdogan.edu.tr** (logo onaylanırsa: `trailer/assets/vable-logo-white.png`, beyaz PNG 450×90, metin satırının yerine) |

A–F: `crystal_*` kimlikleri; (A) oyun parçası hangi kristallerin kadrajda iyi göründüğüne göre seçer ve `events.json`'a yazar.

## Kısa kesimler (kaynak = ana kurgu zaman aralıkları, art arda)
- **30 sn:** [4.0–12.0] + [16.0–20.0] + [22.0–32.0] + [46.0–50.0] + kapanış kartı 4.0 sn (kaynak 55.0–59.0) = 30.0
- **15 sn:** [8.0–12.0] + [22.0–27.0] + [47.0–50.0] + kapanış kartı 3.0 sn (kaynak 55.0–58.0) = 15.0
Kesim geçişleri: 8 karelik siyaha-düşmeyen çapraz geçiş (crossfade). Metinler kesimin içinde kalan kısımlarıyla görünür; kesimde en az 1.5 sn kalmayan metin gösterilmez.
- **Fuar döngüsü:** ana kurgunun **sessiz** sürümü (ses kanalı yok), TR ve EN.

## Dosyalar
```
trailer/
  render/frames/00000.png ... 01799.png   (A) 1080×1920 oyun görüntüsü (HUD yok, metin yok)
  render/events.json                       (A) gerçekleşen olaylar (aşağıda)
  audio/lumen_60.wav, lumen_30.wav, lumen_15.wav   (B) 48 kHz stereo, tam uzunlukta
  out/lumen_trailer_{60,30,15}_{tr,en}.mp4, lumen_trailer_fair_{tr,en}.mp4   (C)
```
`events.json`:
```json
{"fps": 30, "frames": 1800,
 "events": [{"t": 0.0, "type": "restart"}, {"t": 17.0, "type": "blink"},
            {"t": 22.0, "type": "window", "targets": ["crystal_3","crystal_4","crystal_5"]},
            {"t": 25.5, "type": "select", "target": "crystal_4"}, ...],
 "calm": [[0.0, 0.15], [6.0, 0.15], [14.0, 0.9], ...]}
```

## Sentetik EEG paneli (C)
- Alt bölgede (güvenli alanın üstünde), yarı saydam koyu zemin. Sol: 4 kanal kayan EEG izi (MAXI etiketleri **O1, Oz, O2, POz**), sağ: penceredeki 3 kristalin **FBCCA skor çubukları** (kristal rengiyle), kazanan seçim anında vurgulanır.
- Veri **gerçek araçlardan**: `bridge/lumen_bridge/eeg/synthetic.py` (`SyntheticEeg`) ile pencerede bakılan kristalin kodu (`docs/STIMULUS.md` tablosu) enjekte edilir; skorlar `SsvepSession`/`fbcca_scores` ile hesaplanır. Seçilen kristal, `events.json`'daki `select` zamanında skorlarda açıkça önde olmalı (gerekirse tohum seç).
- Panelde sabit etiket: **SENTETİK VERİ** / *SYNTHETIC DATA* (küçük ama okunur).

## Görsel dil
- Yazı tipi: **Inter** (sistemde kurulu; başlıklar Inter Display), geniş harf aralığı, ince ağırlıklar; ana metinler beyaz %90, ikincil metinler sıcak gri.
- Renkler oyundan: sıcak amber ışık (#FFD9AD civarı), kristal cyan (#47D6FF) / mor (#9E70FF), lacivert-siyah zemin.
- Metin giriş/çıkış: 0.6 sn opaklık + 12 px dikey kayma, yumuşak eğri. Asla sert kesme.
