# Güncelleme — Oturum açılışı: Yıldızlar + Uyanış (2026-11-10)

`docs/OYUN_TASARIMI_v1.md` → "Uygulama sırası" 1. maddesi. Henüz gerçek EEG ile denenmedi;
MAXI ilk denemesinde (`docs/MAXI_ILK_DENEME.md`) doğrudan bu akış kullanılacak.

`PROTOCOL.md`, `STIMULUS.md`, `TRAILER.md` **değiştirilmedi**. Yeni iletişimin tamamı
protokolde zaten var olan `marker` mesajıyla taşınıyor (bkz. "Açık sorular").

## 1. Köprü — kişiye göre sakinlik

**Yeni:** `bridge/lumen_bridge/eeg/baseline.py`

- `BaselineRecorder`, `baseline_start` ile `baseline_end` arasında adlandırılmış
  öznitelikleri toplar; pencere kapanınca her birinin dağılımını (p10 / medyan / p90)
  `BaselineScale` olarak donduruyor.
- `BaselineScale`: **p10 → 0,25 · medyan → 0,50 · p90 → 0,75**, arada ve dışında doğrusal,
  0–1'e kırpılmış. Yani dinlenme hâli ortada duruyor ve iki yöne de pay kalıyor; 0 ve 1,
  medyanın iki yarım-yayılım altında ve üstünde. Düz (yayılımı sıfır) bir taban çizgisi
  ölçeği patlatmıyor; sonlu olmayan değer 0,5 (nötr) okunuyor — bozuk bir öznitelik
  "çok sakin" diye okunmasın.
- Örnek sayısı yetersizse (< 20, yani ~2 sn) hiçbir şey dondurulmuyor: köprü önceki
  ölçeğini koruyor ve nedenini logluyor. Operatör Uyanış'ı yarıda keserse oyun bozulmuyor.
- `baseline_start` iki kez gelirse ilk deneme atılıyor (operatör baştan başlattı).

**Değişen:** `bridge/lumen_bridge/backends/lsl_eeg.py`

- `_update_calm_focus`: **öznitelikler aynı** (sakinlik = ense alfa göreli gücü,
  odak = beta/(teta+alfa)); değişen şey **normalizasyon**. Taban çizgisi dondurulduktan
  sonra `state.calm`/`state.focus` kişinin kendi dağılımına göre ölçekleniyor.
  Taban çizgisi yoksa eski oturum-içi kayan min/maks (`RunningRange`) devrede kalıyor —
  Uyanış atlanırsa oyun yine çalışıyor. Özniteliklerin kendisi hâlâ doğrulanmamış
  sezgisel ölçüler; iddia üretmeden önce kalibre edilmiş bir modelle değiştirilecek.
- `signal_check_end` marker'ı: `extra["excluded"]` içindeki kanallar hem SSVEP çözümünden
  hem de sakinlik/odak özniteliğinden çıkarılıyor. SSVEP oturumu kanal sayısına göre
  boyutlandığı için yeniden kuruluyor (aşamalar arası, pencere açık değilken).
  **Tüm** çözüm kanallarını dışlamak reddediliyor: eski seçim korunup uyarı loglanıyor.
- Akış düşerse açık taban çizgisi penceresi iptal ediliyor (`baseline.abort()`).

**Testler:** `bridge/tests/test_baseline.py` — 19 yeni test. Toplam **63 geçti, 2 atlandı**
(atlananlar pylsl gerektiriyor; bu makinede kurulu değil).

## 2. Oyun — iki aşama ve operatör paneli

**Yeni dosyalar**

| Dosya | İş |
|---|---|
| `game/Scripts/Session/ChannelCheck.cs` | Kanal başına kalite/kararlılık kitabı. Yıldız, kalite **≥ 0,6** olup **3 sn** korununca yanar; **< 0,5**'e düşmeden sönmez (histerezis, yıldız titremesin). 5 sn rapor gelmezse kanal "yok" sayılır. Godot tipi kullanmıyor — kurallar tek başına okunur. |
| `game/Scripts/Session/SessionDirector.cs` | Aşama makinesi: SignalCheck → Awakening → Play. Marker'ları gönderir, dünyayı ve uyaran motorunu kapılar. Main'in **son** çocuğu (Godot çocukları ağaç sırasıyla hazırlar). |
| `game/Scripts/UI/StarField.cs` | Gökyüzü: elektrot başına bir yıldız. Yanmamışken ilerleme yayı, yanınca sıcak ve hafifçe nefes alan bir ışık. Konumlar bir kez yerleşir ve sabit kalır (operatör hangi yıldızın hangi elektrot olduğunu öğrenebilsin). |
| `game/Scripts/UI/OperatorPanel.cs` | **F3**. Kanal adı, kalite çubuğu + eşik işareti, yüzde ve ne yapılacağını söyleyen kısa ipucu ("elektrotu bastır / saçı ayır"). |
| `game/Scripts/UI/SessionOverlay.cs` + `game/Scenes/SessionOverlay.tscn` | Oyuncu tarafı: başlık, iki satır sade metin, Uyanış'ta dolan ince yay. Oyun başlayınca 1,4 sn'de siliniyor. CanvasLayer 5 (PostFx 1 ile HUD 10 arasında). |

**Değişen**

- `game/Scripts/World/LumenWorld.cs`: `HoldIntro` (girişi başında dondur → dünya karanlık,
  yalnız gökyüzü görünür) ve `CalmOverride` (sakinliği sabitle, gelen `state.calm`'ı yok
  say; sinyal kalitesi yine güncellenir).
- `game/Scenes/Main.tscn`: `SessionOverlay` ve `Session` düğümleri, Stimulus'tan **sonra**.

**Hangi kanallar aşamayı kapatıyor:** yalnız SSVEP/ense elektrotları
(O1, Oz, O2, POz, PO3, PO4, PO7, PO8, Pz — Unicorn ve MAXI montajlarını kapsıyor).
Gevşek bir Fz oturumu bekletmiyor; panelde görünüyor, o kadar. Hiçbir ad tanınmazsa
(alışılmadık montaj) **hepsi** gerekli sayılıyor — hiçbiri değil.

**Uyanış = yavaş tutuşma.** Ayrı bir animasyon yok: `IntroDuration` 60 sn'ye alınıp giriş
yeniden başlatılıyor, sakinlik de aynı eğriyle 0 → 0,55 yükseltiliyor. Böylece ışık, sis ve
ortam ışığı tek bir tutuşma gibi okunuyor, biten bir sayaç gibi değil. Oyun başlayınca
`IntroDuration` sahnenin kendi değerine döndürülüyor (fuar modundaki `RestartIntro` yine
kısa giriş olsun).

**Tuşlar:** `Enter` = operatör "devam" · `F3` = operatör paneli.
(`F1` hata ayıklama, `F2` klavye, `F11` tam ekran, `Space`/`B` göz kırpma, `1`–`9` kristal
olduğu gibi kaldı.)

**Çıkış koşulları (Yıldızlar):** tüm gerekli yıldızlar yandı → 1,2 sn bekleyip ilerle
(operatör olup bittiğini görsün) · operatör `Enter` · 2,5 dk sonra "yine de devam"
(`reason: "timeout"`) · hiç kanal kalitesi gelmiyorsa 10 sn sonra geç
(`reason: "no_bridge"`) — klavyeyle oynayan biri burada mahsur kalmasın.

**Atlama:** benchmark, fragman ve `--no-session` açılış aşamalarını tamamen atlıyor;
kaplama tek kare bile görünmüyor ve sahneye dokunulmuyor.

**Yeni komut satırı anahtarları:** `--no-session`, `--awakening-seconds=N`,
`--signal-check-seconds=N` (deneme için kısaltmak üzere).

## 3. Gönderilen marker'lar

Hepsi mevcut `marker` mesajının içinde (`PROTOCOL.md` değişmedi):

| name | extra | köprüde etkisi |
|---|---|---|
| `signal_check_start` | — | yalnız LSL marker akışına yazılır |
| `signal_check_end` | `excluded: [ad]`, `lit`, `required`, `reason` | kanalları SSVEP ve sakinlik özniteliğinden çıkarır |
| `baseline_start` | `duration_s` | taban çizgisi penceresini açar |
| `baseline_end` | `duration_s` (gerçekleşen) | dağılımı dondurur |
| `session_stage` | `stage: "play"` | yalnız marker akışına yazılır |

## 4. Sırada

1. **Derle ve çalıştır** (bu makinede .NET yok, derlenmedi):
   `cd game && dotnet build`, sonra simülatörle
   `python -m lumen_bridge --simulator --auto` + oyunu `--awakening-seconds=10` ile aç.
   Bakılacak: 8 yıldız ~3 sn'de yanıyor mu, F3 paneli doğru mu, Uyanış sonunda ışık
   oturuyor mu, köprü logunda `baseline calm: median …` satırı çıkıyor mu.
2. Fragman ve benchmark'ın etkilenmediğini doğrula (`--trailer`, `--bench` ile tek koşu).
3. Tasarım dokümanı sırası 2: bölge yapısı + nefes molaları + sonuç kartı.
4. MAXI ilk denemesi → `--ssvep-margin` ve yıldız eşiği (0,6) kuru elektrotla gerçekten
   makul mü, orada ayarlanacak.

## 5. Açık sorular (karar bekliyor)

- **`PROTOCOL.md`'ye marker adları eki.** Şu an marker adları yalnız kodda ve bu
  dokümanda. Protokol sözleşme olduğu için dokunmadım; eklenmesi doğru yer olur gibi.
- **Taban çizgisi oyuna geri bildirilsin mi?** Operatörün "ölçüm tuttu / tutmadı"yı
  ekranda görmesi için köprü → oyun yönünde bir mesaj gerekiyor (ör. `baseline` türü ya da
  `state`'e bir alan). İkisi de protokol değişikliği; şimdilik yalnızca köprü logunda.
- **Sakinlik ölçeğinin bağlanma noktaları** (p10 → 0,25 / p90 → 0,75) ilk denemede
  oynanabilirliğe göre gözden geçirilmeli: oyuncu ışığı büyütmek için dinlenme hâlinin
  belirgin şekilde üstüne çıkmak zorunda, bu kasıtlı ama sahada fazla zor gelebilir.
