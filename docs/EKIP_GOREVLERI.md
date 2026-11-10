# Lumen — Yeni Ekip Üyesi İçin Başlangıç ve Görevler

Hoş geldin! Bu doküman projeyi hızlıca anlaman ve devralacağın işlere başlaman için yazıldı. Belirsiz bir kararla karşılaşırsan tahmin yürütmek yerine proje sahibine sor.

**Senin işlerin:** G1 (Windows doğrulama ve derleme hattı) ve G2 (fuar modu oturum akışı). İkisi de **EEG cihazı gerektirmez** — her şey simülatör ve klavyeyle yapılır.

---

## 1. Proje bir paragrafta

**Lumen**, EEG ile oynanan bir oyun. Oyuncu karanlık bir dünyada bir ışığı yönlendirir: sakinlik ışığı büyütür, göz kırpma ışık darbesi gönderir; ileride titreşen kristallere bakarak seçim (cVEP/SSVEP) ve sol/sağ el hayal ederek yönlendirme (motor imgeleme) gelecek. Oyun **fuar standı, yatırımcı sunumu ve akademik konferansta** gösterilecek — bu yüzden "çalışıyor" yetmez; **güvenilir ve profesyonel görünmeli**.

## 2. Mimari

```
[EEG cihazı / Simülatör] --> [Python köprü: bridge/] --WebSocket JSON--> [Godot oyun: game/]
                              backends/<cihaz>.py     ws://127.0.0.1:8765   IntentClient.cs
                                                   <-- marker/targets/mode --
```

- Oyun EEG'yi **hiç görmez**. Köprü ona yalnızca soyut niyetler yollar: `state` (calm/focus/quality), `select`, `move`, `trigger`, `quality`.
- **Sözleşme:** `docs/PROTOCOL.md`. Değiştirmek gerekirse önce proje sahibiyle konuş — iki taraf da ona bağlı.
- Senin için önemli olan: **simülatör gerçek cihazla aynı mesajları üretir.** Simülatörle çalışan her şey, cihaz takıldığında da çalışır.

## 3. Kurulum (Windows)

1. **Python 3.10+** (python.org sürümü — tkinter dahil gelir; kurulumda "Add to PATH" işaretli), **Git**.
2. **Köprü:** `bridge/README.md` → venv, `pip install -e .`, `python -m pytest -q` (hepsi geçmeli).
3. **Oyun:** `game/README.md` → **Godot 4.7 .NET** sürümü (normal sürüm değil!) + **.NET 8 SDK**. `game/project.godot`'u aç, F5.
4. **Dene:**
   - `python -m lumen_bridge --backend simulator` → kaydırıcılı kontrol penceresi açılır.
   - Oyunu çalıştır; sol üstte "Simulator" yazmalı. Calm kaydırıcısıyla ışık büyüyüp küçülmeli, Blink butonu ışık halkası çıkarmalı.
   - Köprü kapalıyken oyun klavyeyle çalışır: ↑/↓ sakinlik, B göz kırpma, ←/→ yön, F1 debug paneli, F2 klavye her zaman açık.

## 4. Çalışma kuralları

- **Branch + PR.** `main`'e doğrudan push yok. Branch adı: `feat/fair-mode`, `fix/...` gibi.
- C#: mevcut stile uy (İngilizce isimler, `Scripts/` altındaki klasör yapısı).
- Godot sahneleri **metin olarak** (`.tscn`) tutuluyor; editörde değişiklik yaparsan diff'i kontrol et, `.uid` dosyalarını commit'le.
- **Dokunmadan önce sor:** `docs/PROTOCOL.md`, `bridge/` içindeki sinyal kodu, `Shaders/` ve dünya görseli (`Scripts/World/`). Bunlar proje sahibinde.

---

## 5. Görevler

### G1 — Windows doğrulama ve derleme hattı  *(~3–5 gün, ilk iş)*

Proje şimdiye kadar yalnızca Linux'ta, **ekran kartı olmadan** (yazılımsal render, ~1 FPS) test edildi. Gerçek performansı ilk sen göreceksin.

**Yapılacaklar**
1. **Kurulum denetimi:** Projeyi temiz kur; takıldığın, eksik ya da yanlış olan her adımı ilgili README'ye düzeltme olarak işle.
2. **Performans ölçümü:** Oyunun yerleşik benchmark modu ve rapor aracıyla — adımlar aşağıda, **"G1 ölçüm protokolü"**. Elle FPS okumana gerek yok.
3. **Grafik kalite ön ayarları:** Ölçüme göre `Yüksek / Orta` iki ön ayar öner (fuar bilgisayarı zayıf olabilir). Uygulamadan önce proje sahibine göster — görsel dil onda.
4. **Tek komutla derleme:**
   - Godot'da Windows Desktop export preset'i (`export_presets.cfg`, repoya girecek).
   - `tools/build_windows.ps1`: oyunu export eder + köprüyü paketler (venv'li ya da PyInstaller ile tek `.exe` — hangisinin daha sağlam olduğunu dene, gerekçesini yaz).
   - `Lumen.bat` başlatıcı: önce köprüyü, sonra oyunu açar; oyun kapanınca köprüyü de kapatır.
   - Hedef: **fuarda çift tıkla açılan tek bir klasör**; Python/Godot kurulu olmayan bir makinede de çalışmalı.

#### G1 ölçüm protokolü

**Hazırlık (her ölçümden önce)**
- Dizüstüyse **prize takılı**. Windows güç planı: **Yüksek performans**.
- Tarayıcı, Discord, oyun başlatıcıları vb. kapalı. Windows Update çalışmıyor olsun.
- Oyun **tam ekran**, monitörün **doğal çözünürlüğünde**. Ölçüm sırasında fareye/klavyeye dokunma, pencerenin üstünü örtme.
- Hangi monitörde ölçtüğünü not et (model + yenileme hızı). 120/144 Hz monitör varsa Windows'ta yenileme hızının gerçekten o değerde olduğunu kontrol et (Ayarlar → Ekran → Gelişmiş ekran).

**Adım 1 — Ana ölçüm (VSync kapalı, efekt maliyetleri için)**
```
cd lumen
<Godot.exe> --path game --fullscreen -- --bench --bench-out=C:\lumen_bench
```
(Dışa aktarılmış sürüm varsa: `Lumen.exe --fullscreen --bench --bench-out=C:\lumen_bench`)

7 geçiş × (60 sn + 3 sn ısınma) ≈ **8 dakika** sürer; bitince oyun kendiliğinden kapanır ve çıktı klasörünü yazar: `C:\lumen_bench\benchmark_<makine>_<tarih>\`.

**Adım 2 — PresentMon ile çapraz kontrol (Adım 1 ile aynı anda)**
- [PresentMon](https://github.com/GameTechDev/PresentMon/releases) konsol sürümünü indir.
- Adım 1'i başlattıktan hemen sonra, yönetici olarak açılmış ikinci bir terminalde:
  ```
  PresentMon.exe --process_name Godot_v4.7.2-stable_mono_win64.exe --output_file presentmon.csv --timed 500 --terminate_after_timed
  ```
  (Exe adı sende farklıysa Görev Yöneticisi'ndeki adı kullan; dışa aktarılmış sürümde `Lumen.exe`. PresentMon sürümünde parametre adları farklıysa `PresentMon.exe --help` ile kontrol et.)
- Çıkan `presentmon.csv` dosyasını **benchmark klasörünün içine** kopyala — rapor aracı onu otomatik bulur.

**Adım 3 — Fuar koşulu ölçümü (VSync açık, isteğe bağlı ama önerilir)**
```
<Godot.exe> --path game --fullscreen -- --bench --bench-vsync=on --bench-passes=all_on --bench-out=C:\lumen_bench
```
Bu, fuarda ekranda gerçekte ne görüleceğini gösterir (kaçan kare sayısı burada anlamlı).

**Adım 4 — Görsel kontrol (sayıya dökülemeyen kısım)**
- Oyunu normal modda (simülatörle) 2 dk oyna, [OBS](https://obsproject.com/) ile **60 FPS** kaydet.
- Kontrol listesi — her biri için evet/hayır + kısa not:
  - [ ] Wisp'in parçacık izi akıcı mı (kesik kesik değil)?
  - [ ] Sis veya glow titriyor / "yüzüyor" mu?
  - [ ] Calm düşükken ekran fazla mı karanlık (bir şey görünmüyor mu)?
  - [ ] Göz kırpma halkası düzgün yayılıyor mu?
  - [ ] Takılma (stutter) hissedilen an var mı? Varsa videodaki zamanını yaz.
  - [ ] HUD yazıları okunaklı mı (2–3 metreden bakınca da)?

**Adım 5 — Raporu üret**
```
python tools/perf_report.py C:\lumen_bench\benchmark_<makine>_<tarih> --out docs\perf\perf_raporu.md
```
Birden fazla makine/ölçüm varsa hepsini aynı komuta ver — rapor karşılaştırma tablosu da çıkarır. Raporun başındaki **Uyarı** satırlarını oku: "az kare", "summary.json ile frames.csv uyuşmuyor" gibi uyarılar varsa ölçümü tekrarla ya da bize bildir (bu sonuncusu oyun tarafında bir hataya işaret eder).

**Adım 6 — Paylaş**
- Benchmark klasör(ler)ini (`presentmon.csv` dahil) `docs/perf/` altına kopyala, klasör adını `<makine>_<tarih>_<vsync-off|on>` yap.
- Raporu yeniden üret (`docs/perf/` içindeki klasörlerle), `perf_raporu.md` ve `perf_raporu_grafikler/` ile birlikte commit'le.
- **PR aç** (`perf/g1-<makine>`). PR açıklamasına ekle:
  - Monitör modeli ve yenileme hızı
  - Adım 4 kontrol listesi (doldurulmuş)
  - OBS videosunun paylaşılan sürücüdeki bağlantısı (video repoya girmez)
  - Senin yorumun: en pahalı efekt, hedef karşılandı mı, gözüne çarpan şey
- En az **2 farklı makinede** ölç (biri olabildiğince fuar bilgisayarına yakın / orta seviye).

**Bitti sayılır**
- README'lerle temiz bir makinede 30 dk içinde kurulum.
- En az 2 makinede ölçüm; `docs/perf/perf_raporu.md` (araçla üretilmiş) + PR açıklamasında doldurulmuş görsel kontrol listesi ve video bağlantısı.
- `tools/build_windows.ps1` tek komutla çalışan bir paket üretiyor; Python/Godot kurulu olmayan ikinci bir Windows makinede (ya da temiz bir kullanıcı hesabında) test edilmiş.

---

### G2 — Fuar modu oturum akışı  *(~1–2 hafta, G1'den sonra)*

Fuarda bir ziyaretçinin baştan sona deneyimi. Simülatörle geliştirilir.

**Akış**
```
Bekleme ekranı → İsim/takma ad → Kalibrasyon → Oyun (3 dk) → Sonuç kartı → Bekleme ekranı
```

1. **Bekleme (attract) ekranı:** Kimse oynamıyorken dünya kendi kendine süzülsün (kamera yavaş dolaşsın), ortada "LUMEN" ve kısa bir davet yazısı. Operatör bir tuşla oturum başlatır.
2. **Takma ad girişi:** Ekran klavyesi gerekmez, operatör klavyeden yazar. Boş bırakılırsa otomatik isim (örn. "Gezgin 042").
3. **Kalibrasyon ekranı:** Şimdilik **görsel kabuk** — 60 sn "gözlerini rahatlat, ışığa odaklan" yönlendirmesi + geri sayım + sinyal kalitesi göstergesi (`state.quality`). Kalibrasyonun içeriği (hangi veri toplanacak) daha sonra proje sahibi tarafından doldurulacak; sen sadece akışı ve ekranı yap, `marker` ile `calibration_start` / `calibration_end` gönder.
4. **Oyun (3 dk):** Mevcut sahne + köşede kalan süre. Skor = oturum boyunca ortalama calm ve "en uzun sakin seri" (calm > 0.7 kaldığı en uzun süre). Oturum başı/sonu için `mode` (`fair`) ve `marker` (`session_start`, `session_end`) gönder.
5. **Sonuç kartı:** Takma ad, skor, kısa bir zaman çizgisi grafiği (oturum boyunca calm), skor tablosundaki sıra. 15 sn sonra ya da tuşla bekleme ekranına döner.
6. **Skor tablosu:** Yerel JSON dosyası (`user://leaderboard.json`), "bugünün en sakin zihinleri" ilk 10. Operatör için gizli bir tuşla sıfırlama.
7. **Operatör kısayolları:** Oturumu iptal et, skor tablosunu sıfırla, debug paneli. Hepsi `README`'de listelensin.

**Tasarım kuralları**
- Mevcut HUD stilini takip et: `Scripts/UI/HudStyle.cs` (renkler, yazı boyutları, boşluklar). Sakin, minimal, geniş harf aralıklı başlıklar.
- Geçişler sert kesme olmasın — yumuşak fade.
- **Ekranları kodlamadan önce kaba bir taslak (kâğıt, Figma, ekran görüntüsü üstüne çizim — fark etmez) proje sahibine göster.**

**Bitti sayılır**
- Simülatörle (ve köprü kapalıyken klavyeyle) akış baştan sona, arka arkaya 10 oturum boyunca takılmadan çalışıyor.
- Köprü oturum ortasında kapanırsa oyun çökmüyor; "sinyal kayboldu" durumunu zarif gösteriyor ve köprü geri gelince devam ediyor.
- Skor tablosu oyun yeniden başlatılınca korunuyor.

---

## 6. İletişim

- Haftalık kısa not: ne bitti, ne takıldı, hangi kararı bekliyorsun.
- Ekran görüntüsü / kısa video çok değerli — özellikle G1 performans ve G2 ekranları için.
- Bir şey beklediğinden kötü çıktıysa (ör. FPS düşük) **erken söyle** — planı ona göre değiştiririz.
