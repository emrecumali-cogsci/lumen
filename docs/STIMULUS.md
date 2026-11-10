# Uyaran (titreşim) ve seçim sözleşmesi (v0.1)

Oyun (Godot) ile köprü (Python) arasında titreşimli hedef seçimi. Temel mesajlar `PROTOCOL.md`'de; bu doküman `targets`, `marker` ve `select` mesajlarının uyaran için nasıl kullanıldığını tanımlar.

## 1. Paradigma: SSVEP, JFPM (frekans + faz)

Bu sürümde **eğitimsiz SSVEP** (FBCCA) kullanılır — fuar için kalibrasyon gerekmez. cVEP sonraki sürümde aynı yapıya eklenecek (`code` öneki `cvep:`).

- **Örneklenmiş sinüs yöntemi** (Chen ve ark. 2014): hedef `k` için kare `i`'deki parlaklık
  `L_k(i) = 0.5 · (1 + sin(2π · f_k · i / R + φ_k))`, `R` = ölçülen ekran yenileme hızı (Hz).
  Böylece her frekans her yenileme hızında (60/120/144/180) gösterilebilir; zaman değil **kare sayacı** kullanılır.
- `i`, uyaran penceresinin ilk karesinde 0'dır (pencere içi kare sayacı).
- **Hedef tablosu (9 kristal, `crystal_0..8`):**

| id | f (Hz) | φ (π rad) |
|---|---|---|
| crystal_0 | 8.0 | 0.0 |
| crystal_1 | 9.0 | 0.5 |
| crystal_2 | 10.0 | 1.0 |
| crystal_3 | 11.0 | 1.5 |
| crystal_4 | 12.0 | 0.0 |
| crystal_5 | 13.0 | 0.5 |
| crystal_6 | 14.0 | 1.0 |
| crystal_7 | 15.0 | 1.5 |
| crystal_8 | 8.5 | 1.0 |

  (Komşu frekanslar arasında ≥ 0.5 Hz; 10/12 Hz alfa bandına yakın olduğu için ileride değiştirilebilir — tablo yalnızca bu dosyada ve `code` alanında yaşar, iki taraf `code`'u okur.)
- `code` formatı: `"ssvep:f=<Hz>;ph=<π cinsinden>"`, ör. `"ssvep:f=8.0;ph=0.5"`. Köprü frekansı ve fazı buradan alır; tabloyu sabit kodlamaz.

## 2. Akış

```
oyun:  targets ──► (ekrandaki seçilebilir hedefler + code'ları; değişince yeniden)
oyun:  marker "stim_start" {targets:[id...], refresh_hz, window_s}   ← pencerenin ilk karesinin çizildiği kare
           ... window_s boyunca yalnızca bu hedefler titreşir ...
köprü: select {target, confidence}           ← karar verilirse (pencere bitmeden de olabilir)
oyun:  marker "stim_end" {reason: "selected"|"timeout"|"cancelled", frames}
```

- Oyun bir anda **yalnızca bir** uyaran penceresi açar. `stim_start.extra.targets` o pencerede titreşen hedeflerin alt kümesidir (genelde oyuncunun yakınındaki 2–4 kristal).
- `window_s` varsayılan 4.0. Oyun `select` gelince ya da süre dolunca pencereyi kapatır.
- **Zaman damgası:** köprü `stim_start` marker'ını aldığı an `pylsl.local_clock()` ile damgalar ve bu değeri EEG akışıyla hizalamada kullanır. Sabit ekran gecikmesi (`display_latency_ms`, varsayılan 0) köprü ayarıdır; fotodiyot testiyle ölçülüp girilecek.
- `select` yalnızca açık penceredeki hedeflerden biri için gönderilir; pencere dışındaki `select` oyun tarafından yok sayılır (simülatörün elle seçimi hariç: pencere yokken de kabul edilir, debug için).

## 3. Köprü karar kuralı (FBCCA)

- EEG kanalları: Unicorn `PO7, Oz, PO8` (+`Pz`); MAXI'de mevcut olan `O1, Oz, O2, PO3, POz, PO4, PO7, PO8`.
- Kayan karar: pencere başlangıcından sonra her 0.25 sn'de, `[t0 + display_latency + 0.14 sn, şimdi]` aralığındaki veriyle skor; en az 1.0 sn veri.
- **Yarışanlar:** penceredeki hedefler + bilinen **tüm** diğer kodlar + hiçbir hedefe ait olmayan **tuzak frekanslar** (8.25, 9.5, 10.5, 11.5, 12.5, 13.5, 14.5, 15.5 Hz; gerçek bir hedefe 0.2 Hz'den yakın olan atlanır). Yalnızca penceredeki hedefler seçilebilir. Kullanıcı hiçbir hedefe bakmıyorsa birinciliği genelde bir tuzak ya da pencere dışı kod alır → seçim olmaz.
- Karar: birinci penceredeki bir hedef **ve** birincinin ikinciye oranı ≥ `margin` (varsayılan **1.35**, `--ssvep-margin`) **ve** aynı hedef ardışık 2 değerlendirmede birinci (`--ssvep-consecutive`) → `select`. `confidence` = normalize edilmiş marj (0..1).
- Sentetik veride ölçülen (60 pencere, 3 hedef): bakılırken doğru seçim %100 (medyan 2.0 sn); **bakılmıyorken yanlış seçim %5** (tuzaklar ve 1.35 eşiği olmadan %100). Zayıf sinyalde kural seçim yapmamayı yanlış seçime tercih eder (pencere sonunda seçim yok → oyuncu tekrar dener). Gerçek EEG ile `margin` yeniden ayarlanacak.
- Pencere sonunda karar yoksa `select` gönderilmez.

## 4. Oyun davranışı

- Titreşim kristalin kendi parlaklığını modüle eder (tam kontrast: L=0 sönük, L=1 parlak); dünyanın geri kalanı etkilenmez.
- Pencere yalnızca ışık (wisp) bir kristal kümesine yakınken açılır; oyuncu "uyanmış" kristalleri seçer → kristal kalıcı olarak uyanır (ışık patlaması, yakın çevreyi aydınlatır).
- Debug/test: `--photodiode` modunda ekranın sol üst köşesinde `crystal_0`'ın parlaklığını birebir izleyen beyaz kare (fotodiyot için) ve sürekli açık pencere.
