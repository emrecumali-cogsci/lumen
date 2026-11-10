# Ekip notu — Oturum açılışı geldi: Yıldızlar + Uyanış (2026-11-10)

Selam! Oyuna iki yeni açılış aşaması ve köprüye kişiye göre sakinlik ölçeklemesi girdi.
Seni iki yerden ilgilendiriyor: **G1'i hiç etkilememesi gerekiyor** (bunu bir koşuyla
doğrulamanı istiyorum) ve **G2'nin kalibrasyon ekranıyla doğrudan çakışıyor** (burada bir
karar vermemiz lazım, aşağıda §3).

Teknik ayrıntının tamamı: `docs/GUNCELLEME_OTURUM_ADIM1.md`. Bu not senin bakış açından.

---

## 1. Ne geldi

Oturum artık şöyle açılıyor:

```
Yıldızlar (sinyal kontrolü)  →  Uyanış (60 sn taban çizgisi)  →  Oyun
```

**Yıldızlar.** Gökyüzünde her elektrot bir yıldız. Kalite ≥ 0,6 olup 3 sn korununca yıldız
yanıyor; 0,5'in altına düşmeden sönmüyor (yıldız titremesin diye histerezis). Aşamayı
yalnızca SSVEP/ense kanalları kapatıyor — gevşek bir Fz oturumu bekletmiyor, panelde
görünüyor o kadar. Tüm gerekli yıldızlar yanınca 1,2 sn sonra kendiliğinden ilerliyor.

**Uyanış.** 60 sn boyunca ışık yavaşça tutuşuyor, oyuncu ışığa sakince bakıyor. Bu arada
köprü ense alfa/beta dağılımını ölçüyor ve **sakinliği bundan sonra o kişinin kendi
dağılımına göre** 0–1'e ölçekliyor. Önceden oturum-içi kayan min/maks kullanılıyordu;
asıl yer tutucu olan kısım buydu.

Ayrı bir animasyon yazmadım: `IntroDuration` 60 sn'ye alınıp giriş yeniden başlatılıyor ve
sakinlik aynı eğriyle yükseltiliyor. Yani ışık, sis ve ortam ışığı tek bir tutuşma gibi
okunuyor. Oyun başlayınca `IntroDuration` sahnenin kendi değerine geri dönüyor.

**Yeni dosyalar**

| Dosya | Ne yapıyor |
|---|---|
| `game/Scripts/Session/SessionDirector.cs` | Aşama makinesi. `Main`'in **son** çocuğu (Godot çocukları ağaç sırasıyla hazırlıyor; uyaran motoru ve kaplama ondan önce hazır olsun diye). |
| `game/Scripts/Session/ChannelCheck.cs` | Kanal kalite/kararlılık kuralları. Godot tipi kullanmıyor, tek başına okunur. |
| `game/Scripts/UI/SessionOverlay.cs` + `game/Scenes/SessionOverlay.tscn` | Oyuncu tarafı ekran. CanvasLayer **5** (PostFx 1 ile HUD 10 arasında). |
| `game/Scripts/UI/StarField.cs` | Yıldızlar. |
| `game/Scripts/UI/OperatorPanel.cs` | Operatör paneli (**F3**). |

**Değişenler:** `game/Scenes/Main.tscn` (iki yeni düğüm), `game/Scripts/World/LumenWorld.cs`
(`HoldIntro`, `CalmOverride`), `bridge/lumen_bridge/backends/lsl_eeg.py`.
`PROTOCOL.md`, `STIMULUS.md`, `TRAILER.md` **değişmedi** — yeni iletişimin tamamı zaten var
olan `marker` mesajıyla taşınıyor.

**Testler:** köprüde 63 geçti, 2 atlandı (atlananlar pylsl istiyor). Oyun tarafı **derlenmedi**
— benim ortamımda .NET yok. İlk derleyen sen olabilirsin; bir şey tutmazsa bana yaz.

## 2. G1 — değişmemesi gerekenler

Benchmark, fragman ve `--no-session` açılış aşamalarını **tamamen** atlıyor: kaplama tek kare
bile görünmüyor, sahneye de dokunulmuyor (sakinlik ve giriş olduğu gibi kalıyor). Yani
ölçüm protokolünün hiçbir adımı değişmemeli.

Yine de senden **tek bir doğrulama koşusu** istiyorum, çünkü bunu kendim test edemedim:

```
<Godot.exe> --path game --fullscreen -- --bench --bench-passes=all_on --bench-out=C:\lumen_bench
```

Bakılacak: oyun açılışta "Yıldızlar" yazısını **hiç göstermemeli**, 7 geçiş normal süresinde
bitmeli, `summary.json` eskisiyle karşılaştırılabilir olmalı. Fragman tarafı için de tek
koşu yeter (`--trailer`), ilk karelerde kaplama görünmemeli.

Bir de **README işi sende**: yeni tuşlar ve anahtarlar belgelenmeli.

- Tuşlar: `Enter` = operatör "devam" · `F3` = operatör paneli
  (`F1` debug, `F2` klavye, `F11` tam ekran, `Space`/`B` göz kırpma, `1`–`9` kristal aynı kaldı)
- Anahtarlar: `--no-session`, `--awakening-seconds=N`, `--signal-check-seconds=N`

## 3. G2 — kalibrasyon ekranı çakışıyor (karar lazım)

`docs/EKIP_GOREVLERI.md` → G2, 3. adım şöyle diyor: *60 sn "gözlerini rahatlat, ışığa
odaklan" + geri sayım + sinyal kalitesi göstergesi, `calibration_start` / `calibration_end`
gönder.* **Uyanış aşaması tam olarak bu.** Artık içi de dolu: köprü o 60 sn'de gerçekten
ölçüm yapıyor ve sakinlik ölçeğini oradan kuruyor.

Yani o ekranı sıfırdan yazmana gerek yok ve yazmamalısın — iki tane 60 sn'lik kalibrasyon
olmasın. Bunun yerine fuar akışının Uyanış'ı **kullanması** gerekiyor:

```
Bekleme → Takma ad → [Yıldızlar + Uyanış]  →  Oyun (3 dk) → Sonuç kartı → Bekleme
                      SessionDirector        senin akışın
```

Elinde olan API:

- `SessionDirector.Instance.RestartSession()` — oturumu Yıldızlar'dan başlatır
  (fuarda sıradaki oyuncu için tam bunu istiyorsun; sahne yeniden yüklemekten ucuz).
- `SessionDirector.Instance.StageChanged` — `SignalCheck` / `Awakening` / `Play`.
  `Play`'e geçişi fuar akışının "oyun 3 dk başladı" anı olarak kullanabilirsin.
- `Stage`, `StageElapsed`, `AwakeningProgress`, `Check` (kanal durumu) okunabilir.
- Süreler `[Export]`: `AwakeningSeconds`, `SignalCheckMaxSeconds`, `SettleSeconds`.

**Karar vermemiz gerekenler — bunları yapmadan G2'nin bu adımına başlama:**

1. **Marker adları.** Ben `baseline_start` / `baseline_end` kullandım (köprü bunlara bakıyor).
   G2 dokümanında `calibration_start` / `calibration_end` yazıyor. Tek ad kalsın; bence
   `baseline_*`, çünkü "kalibrasyon" ileride SSVEP eşiği gibi başka şeyleri de kapsayacak.
   Senin fuar akışı `session_start` / `session_end` göndermeye devam etsin — onlar ayrı şey.
2. **Yıldızlar fuarda da olsun mu?** Ziyaretçi başına 2,5 dk'ya kadar sinyal kontrolü fuar
   kuyruğu için uzun olabilir. Alternatif: fuarda `SignalCheckMaxSeconds` çok kısa (ör. 20 sn)
   ve operatör `Enter` ile hızlı geçsin. Proje sahibinin kararı.
3. **Fuarda 60 sn Uyanış fazla mı?** Ölçümün anlamlı olması için uzunluk lazım, ama
   ziyaretçi sırası var. 30 sn'de ne kadar kaybediyoruz, MAXI ilk denemesinden sonra
   bakacağız. Şimdilik `--awakening-seconds=` ile deneyebilirsin.
4. **Kaplama kimin?** Şu an `SessionOverlay` oyuncu ekranını kendi çiziyor (başlık, iki satır
   metin, dolan yay). Fuar akışının görsel dili başkaysa ya kaplamayı gizleyip kendi
   ekranını çizersin ya da bu kaplamayı geliştirirsin. İkincisi daha az kod ama stil
   kararını proje sahibine göstermen gerekir.

## 4. Nasıl alıp denersin

Zip'i depo köküne aç (yollar `lumen/...` olarak yerine oturuyor) ya da yamayı uygula:

```
git apply -p2 adim1.patch
```

Sonra simülatörle, kısa Uyanış ile:

```
# 1. terminal
cd bridge && python -m pytest -q          # 63 geçti, 2 atlandı
python -m lumen_bridge --backend simulator --auto

# 2. terminal
<Godot.exe> --path game -- --awakening-seconds=10
```

Beklenen: 8 yıldız ~3 sn'de yanıyor → 1,2 sn sonra Uyanış → ışık 10 sn'de tutuşuyor → oyun.
`F3` ile panelde kanal adları, kalite çubukları ve eşik işareti görünüyor.

Köprüyü hiç açmadan denersen: kaplama "Köprü bekleniyor… · ENTER ile geç" yazıyor ve 10 sn
sonra kendiliğinden geçiyor — klavyeyle oynayan biri orada mahsur kalmasın diye.

## 5. Senden istediklerim

- [ ] `dotnet build` tutuyor mu (ilk derleyen sensin)
- [ ] Benchmark koşusu değişmemiş mi (§2)
- [ ] Fragman ilk karelerinde kaplama görünmüyor mu
- [ ] Simülatörle akış baştan sona takılmadan geçiyor mu; `F3` paneli okunaklı mı
- [ ] §3'teki 4 soruya kendi görüşün — özellikle 2 ve 4, fuar deneyimi sende
- [ ] Yeni tuşlar/anahtarlar README'ye

Bir şey beklediğinden kötü çıkarsa erken söyle; planı ona göre değiştiririz.
