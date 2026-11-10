# Lumen — Oyun (Godot 4.7 .NET)

Karanlık bir dünyada bir ışığa (wisp) rehberlik edilen EEG oyunu. Sakinlik (calm) arttıkça ışık
genişler ve dünya görünür olur; sakinlik düşünce karanlık ve sis geri gelir. Göz kırpma bir ışık
dalgası (pulse) gönderir. Oyun EEG'yi doğrudan görmez: `bridge/` içindeki Python köprüsü
niyetleri WebSocket üzerinden yollar (bkz. `../docs/PROTOCOL.md`). Köprü yoksa oyun klavyeyle çalışır.

## Gereksinimler (Windows)

1. **Godot 4.7.x — .NET sürümü** (adında "mono"/".NET" geçen indirme; standart sürüm C# açmaz).
   https://godotengine.org/download/windows/ → *Godot Engine - .NET*. Zip'i bir klasöre açmak yeterli.
2. **.NET 8 SDK** (Runtime değil, SDK): https://dotnet.microsoft.com/download/dotnet/8.0
   Kurulumdan sonra yeni bir terminalde `dotnet --version` → `8.0.x` görmelisiniz.
3. İlk derlemede NuGet, `Godot.NET.Sdk 4.7.2` paketini internetten indirir (bir kez).

## Projeyi açma

1. `Godot_v4.7.x-stable_mono_win64.exe`'yi çalıştırın → **Import** → `game/project.godot` dosyasını seçin.
2. Editör açılınca sağ üstteki **Build** (çekiç) düğmesine basın ya da terminalde:
   ```
   cd game
   dotnet build
   ```
3. **F5** (Run Project) ile oyunu başlatın. Ana sahne `Scenes/Main.tscn`.

Editörsüz çalıştırmak için (proje bir kez editörde açılıp import edildikten sonra):
```
Godot_v4.7.x-stable_mono_win64.exe --path game
Godot_v4.7.x-stable_mono_win64.exe --path game --fullscreen      # fuar/sunum için tam ekran
```

Her şey metin olarak yazılmıştır (`.tscn`, `.tres`, `.gdshader`, `.cs`); editörde değişiklik
yapmak gerekmez. Dünya `WorldGenerator` tarafından kodla, sabit bir **Seed** ile üretilir
(Main sahnesindeki `World` düğümünde değiştirilebilir; editörde de görünür).

## Köprüyle çalıştırma

Önce köprüyü başlatın (`bridge/` README'sine bakın), sonra oyunu. Oyun `ws://127.0.0.1:8765`
adresine bağlanır, bağlantı koparsa saniyede bir yeniden dener. Sol üstte bağlantı durumu
(arka uç adı ya da "Keyboard") ve sinyal kalitesi noktası görünür.

Farklı adres: `... --path game -- --bridge-url=ws://192.168.1.20:8765`

## Klavye kontrolleri

| Tuş | İşlev |
|---|---|
| ↑ / W | Sakinliği artır (basılı tut) |
| ↓ / S | Sakinliği azalt (basılı tut) |
| B / Space | Göz kırpma → ışık dalgası |
| ← / A, → / D | Sola / sağa yönlendirme (motor imgeleme yerine) |
| F1 | Hata ayıklama paneli (FPS, kare no, bağlantı, son mesajlar) |
| F2 | Klavyeyi köprü bağlıyken de etkin tut (aç/kapat) |
| F11 | Tam ekran aç/kapat (Esc tam ekrandan çıkar) |

Klavye yalnızca köprü bağlı değilken (ya da F2 ile zorlandığında) etkindir.

## Kristaller ve titreşim

Dünyadaki 9 kristal kümesi (`crystal_0..8`) SSVEP hedefleridir (sözleşme: `../docs/STIMULUS.md`).
Işık (wisp) uykudaki bir kümeye ~9 m yaklaşınca bir **uyaran penceresi** açılır: yakındaki ve ekranda
görünen en fazla 4 uykudaki küme 4 sn boyunca kendi frekans/fazlarıyla titreşir (altta "BİR KRİSTALE
ODAKLAN" yazısı ve ince bir ilerleme çizgisi). Köprü bir hedef seçerse (`select`) kristal kalıcı olarak
**uyanır** (ışık patlaması, kıvılcımlar, çevresini aydınlatır); süre dolarsa pencere kapanır ve ~2 sn
sonra yeniden açılabilir. Parlaklık zamana değil kare sayacına bağlıdır:
`L = 0.5·(1 + sin(2π·f·i/R + φ))`, `R` açılışta ölçülen ekran yenileme hızı (okunamazsa 60).
Doğru frekanslar için V-Sync açık olmalıdır (proje varsayılanı). Oyun köprüye hedef listesini
(`targets`) ve her pencere için `stim_start` / `stim_end` marker'larını gönderir.

| Tuş / argüman | İşlev |
|---|---|
| 1 – 9 | Klavye yedeği etkinken açık penceredeki `crystal_0..8`'i seç (pencere dışı tuşlar yok sayılır) |
| `--photodiode` | Sol üstte 120×120 px beyaz kare `crystal_0`'ın parlaklığını kare kare izler; `crystal_0` için pencere sürekli açıktır (her 4 sn'de yeniden başlar, marker'lar gönderilir) |
| `--stim-off` | Uyaran pencerelerini tamamen kapatır |
| `--stim-log` | Pencere içindeki her karenin parlaklık değerlerini konsola yazar (test) |
| `--stim-selftest=N` | Açılışta 0..N kareleri için formül değerlerini ve `code`'ları yazar (test) |

Pencere dışındaki `select` yalnızca köprünün arka ucu `simulator` ise kabul edilir (debug). `--bench`
modunda uyaran tamamen kapalıdır (ölçümler karşılaştırılabilir kalsın diye).

## Benchmark

Performans ölçümü için oyun, sabit tohumlu dünyada deterministik bir kamera rotası, betikli calm
(0 → 1 → 0) ve 5 sn'de bir blink ile kendi kendini oynatır. Her geçişte (`all_on`, `no_ssao`, `no_ssr`,
`no_volfog`, `no_dof`, `no_glow`, `minimal`) bir efekt kapatılır; her geçişten önce 3 sn ölçülmeyen
ısınma vardır. Köprü bağlantısı ve klavye bu modda kapalıdır. Çıktı formatı: `../docs/BENCHMARK_FORMAT.md`.

```
# Editörden / proje klasöründen (kullanıcı argümanları "--" sonrası)
Godot_v4.7.x-stable_mono_win64.exe --path game -- --bench
Godot_v4.7.x-stable_mono_win64.exe --path game -- --bench --bench-duration=30 --bench-passes=all_on,minimal

# Dışa aktarılmış oyun
Lumen.exe --bench --bench-out=C:\lumen_bench
```

| Argüman | Varsayılan | Açıklama |
|---|---|---|
| `--bench-duration=60` | 60 | Geçiş başına ölçüm süresi (sn, ondalık ayırıcı nokta) |
| `--bench-passes=...` | hepsi | Virgüllü geçiş listesi (`all` = hepsi) |
| `--bench-out=<klasör>` | `user://benchmark/` | Çıktı kök klasörü |
| `--bench-vsync=on\|off` | `off` | Kapalıyken kare süreleri ekran tazelemesine bağlanmaz (efekt maliyeti görünür) |

Çıktı `<kök>/benchmark_<makine>_<YYYYMMDD-HHMMSS>/` altına yazılır: `summary.json`, `frames.csv`,
`shots/*.png`. Varsayılan kök Windows'ta `%APPDATA%\Godot\app_userdata\Lumen\benchmark\`. Bitince tam
yol konsola ve ekrana yazılır, oyun kendiliğinden kapanır (çıkış kodu 0; hata olursa 1). Rapor için
`tools/perf_report.py`'yi kullanın. Ekranda "Benchmark" yazarken pencereyi küçültmeyin ya da üstünü
örtmeyin; sonuçlar bozulur.

## Klasörler

```
project.godot, Lumen.csproj, Lumen.sln
Scenes/   Main.tscn (dünya, kamera, ışık, post-efekt), Wisp.tscn (oyuncu ışığı), Hud.tscn
Scripts/  Net/IntentClient.cs   – WebSocket istemcisi (autoload), protokol v1
          Input/KeyboardFallback.cs – klavye yedeği (autoload)
          World/  LumenWorld (calm → ışık/sis/açığa çıkma), Wisp, CameraRig, WorldGenerator
          UI/     Hud, CalmMeter, StatusDot
          Stimulus/ StimulusEngine (SSVEP pencereleri, seçim, uyanış), StimulusTargets (tablo/formül),
                    StimulusOverlay (ipucu, fotodiyot karesi), CrystalAwakening (uyanış efekti)
          Benchmark/ BenchmarkRunner, BenchmarkRecorder, BenchmarkOptions/Pass, SystemInfo (--bench)
Shaders/  zemin, taş/bazalt sütun, kristal, wisp çekirdeği, hale, parçacık, dalga halkası, post-efekt
Materials/ rock.tres, column.tres, crystal.tres
```

## Kod içinden kullanım

```csharp
var c = Lumen.Net.IntentClient.Instance!;
c.StateReceived   += (calm, focus, quality) => { ... };
c.TriggerReceived += kind => { if (kind == "blink") ... };
c.SendMarker("level_start", new() { ["level"] = 1 });       // kare numarası otomatik eklenir
c.SendTargets(new[] { new Lumen.Net.IntentTarget("crystal_0", "ssvep:12.0") });
c.SendMode("fair");                                           // fair | investor | academic
```
Marker'lar yalnızca bağlıyken gönderilir (zaman damgası köprüde alındığı için kuyruklanmaz).

## Geliştirici komut satırı seçenekleri (`--` sonrasına)

- `--intent-log` — gelen/giden tüm protokol mesajlarını konsola yazar
- `--quit-after-seconds=8` — N saniye sonra çıkar (otomatik test)
- `--screenshot=shots/lumen.png --screenshot-at=5,9` — belirtilen saniyelerde PNG kaydeder
  (sunum görselleri için; `--headless` ile çalışmaz)

Örnek: `godot --path game -- --intent-log --quit-after-seconds=10`
