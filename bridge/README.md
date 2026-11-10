# Lumen Köprüsü (`lumen_bridge`)

EEG arka ucundan (simülatör, g.tec Unicorn Hybrid Black, BrainAccess MAXI) gelen soyut
**niyetleri** WebSocket üzerinden Godot oyununa ileten Python servisi.
Mesaj sözleşmesi: [`../docs/PROTOCOL.md`](../docs/PROTOCOL.md); titreşimli hedef seçimi
(SSVEP) sözleşmesi: [`../docs/STIMULUS.md`](../docs/STIMULUS.md).

- Varsayılan adres: `ws://127.0.0.1:8765`
- `state` ~10 Hz, `quality` ~1 Hz; `select` / `move` / `trigger` olay bazlı
- Oyundan gelen `marker` mesajları LSL akışı `LumenMarkers`'a yazılır (pylsl kuruluysa;
  değilse yalnızca loglanır) ve aynı anda etkin arka uca iletilir (`stim_start`/`stim_end`
  SSVEP penceresini açar/kapatır)

## Kurulum (Windows)

Python 3.10 veya üstü gerekir ([python.org](https://www.python.org/downloads/) kurulumunda
"tcl/tk" seçeneğinin açık olduğundan emin olun — simülatör penceresi için gereklidir).

```powershell
cd lumen\bridge
py -3 -m venv .venv
.venv\Scripts\Activate.ps1          # cmd.exe için: .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -e .[lsl]               # LSL desteğiyle (Unicorn/MAXI için gerekli)
pip install -e .[lsl,dev]           # testleri de çalıştıracaksanız (pytest)
```

> PowerShell betik çalıştırmayı engellerse:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

LSL olmadan da çalışır: `pip install -e .` yeterlidir; marker'lar o zaman sadece loglanır
(yalnızca simülatör kullanılabilir).

## Simülatörü çalıştırma

**Kontrol penceresiyle (varsayılan):**

```powershell
python -m lumen_bridge --backend simulator
```

Koyu temalı küçük bir pencere açılır:

- **Calm / Focus / Signal quality** kaydırıcıları → `state` ve `quality` mesajları
- **Blink / Jaw** → `trigger`, **Left / Right** → `move`
- **Select target** bölümünde oyunun gönderdiği her hedef için bir düğme → `select`

Pencereyi kapatmak veya konsolda `Ctrl+C` köprüyü düzgünce durdurur.

**Başsız (headless) otomatik mod** — demo ve testler için:

```powershell
python -m lumen_bridge --backend simulator --auto
```

Sakinlik/odak değerleri yumuşakça dalgalanır, periyodik göz kırpma ve sol/sağ hareket
üretilir, oyunun bildirdiği hedeflerden ara sıra biri seçilir; kalite ~0.9 civarındadır.
Oyun bir uyaran penceresi açtığında (`stim_start`), 1.5–2.5 sn sonra o penceredeki
hedeflerden rastgele biri seçilir (pencere daha önce kapanırsa seçim yapılmaz).
tkinter bulunamazsa köprü uyarı verip otomatik moda geçer.

**Seçenekler:**

| Seçenek | Varsayılan | Açıklama |
|---|---|---|
| `--backend` | `simulator` | `simulator`, `unicorn`, `maxi` |
| `--auto` | kapalı | Simülatörü pencere yerine sentetik veriyle sürer |
| `--display-latency-ms` | `0` | Sabit ekran gecikmesi (aşağıya bakın) |
| `--lsl-stream` | — | EEG LSL akışının adı (verilmezse türü `EEG` ya da `Data` olan ilk akış) |
| `--lsl-type` | — | Akışı ad yerine türüne göre bul |
| `--channels` | — | Akış kanal adı içermiyorsa kanal listesi, ör. `Fz,C3,Cz,C4,Pz,PO7,Oz,PO8` |
| `--line-freq` | `50` | Şebeke frekansı (çentik filtresi); `0` kapatır |
| `--lsl-timeout` | `5` | Akış arama denemesi süresi (sn); bulunana kadar tekrar denenir |
| `--host` | `127.0.0.1` | Dinlenecek adres |
| `--port` | `8765` | Dinlenecek port |
| `--log-level` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |

Kurulumdan sonra `lumen-bridge` komutu da aynı işi görür.

## EEG cihazları: Unicorn ve MAXI

Her iki arka uç da EEG'yi **Lab Streaming Layer (LSL)** üzerinden okur; önce cihazın kendi
yazılımıyla bir LSL akışı başlatılır, sonra köprü bu akışa bağlanır. Köprü akışı bulamazsa
uyarı loglar ve bulana kadar tekrar dener (bu sırada `state.quality = 0` gönderir).

Arka uç şunları yapar:

- `select`: SSVEP (FBCCA, eğitimsiz) — `STIMULUS.md` §3'teki karar kuralı: pencere
  açıldıktan sonra her 0.25 sn'de `[t0 + display_latency + 0.14 sn, şimdi]` verisiyle skor,
  en az 1.0 sn veri, en iyi/ikinci oranı ≥ 1.15 ve aynı hedef ardışık 2 kez birinci.
  Hedeflerin frekans/fazı oyunun gönderdiği `code` alanından okunur (`ssvep:f=..;ph=..`).
- `quality` (~1 Hz): kanal başına basit temas tahmini (düz çizgi, genlik, 50 Hz oranı → 0..1).
- `state` (~10 Hz): `quality` = SSVEP kanallarının ortalaması. `calm`/`focus` şimdilik
  **yer tutucudur** (oksipital alfa göreli gücü ve beta/(teta+alfa), oturum içi min/max ile
  normalize) — doğrulanmış bir ölçüm değildir.
- Sinyal birimi µV varsayılır (kalite eşikleri buna göre).

**g.tec Unicorn Hybrid Black**

1. Unicorn'u Bluetooth ile eşleyin, **Unicorn Suite** içinden **Unicorn LSL** uygulamasını
   açın, cihazı seçip *Open* ve *Start* deyin (akış adı uygulamada görünür).
2. Köprüyü başlatın:

   ```powershell
   python -m lumen_bridge --backend unicorn
   python -m lumen_bridge --backend unicorn --lsl-stream "<akış adı>"   # birden çok akış varsa
   ```

   Kanal adları akışta yoksa varsayılan `Fz,C3,Cz,C4,Pz,PO7,Oz,PO8` kullanılır; akış ek
   kanallar (ivmeölçer, jiroskop, batarya, sayaç…) içeriyorsa ilk 8 kanal EEG kabul edilir.
   SSVEP kanalları: `PO7, Oz, PO8, Pz`.

**BrainAccess MAXI**

1. **BrainAccess Board** ile cihaza bağlanın ve LSL yayınını açın.
2. `python -m lumen_bridge --backend maxi [--lsl-stream "<akış adı>"]`

   Kanal adları akıştan okunur (yoksa `--channels O1,Oz,O2,...` ile verin). SSVEP için
   `O1, Oz, O2, PO3, POz, PO4, PO7, PO8` kanallarından mevcut olanlar kullanılır; hiçbiri
   yoksa köprü açık bir hata mesajıyla durur.

Kontrol: köprü açılışta `LSL inlet '<ad>': N ch @ 250 Hz, labels [...]` ve
`decoding on [...]` satırlarını loglar.

## `display_latency_ms` (ekran gecikmesi)

Köprü `stim_start` marker'ını aldığı anı `pylsl.local_clock()` ile damgalar (EEG zaman
damgalarıyla aynı saat). Ekranın o kareyi gerçekten göstermesi (oyun → GPU → monitör) birkaç
on ms sürer; bu sabit gecikme `--display-latency-ms` ile girilir ve SSVEP veri penceresi o
kadar kaydırılır. Değer `--photodiode` modunda fotodiyotla ölçülmelidir (STIMULUS.md §4);
ölçülene kadar `0` bırakılabilir — 0.14 sn'lik görsel yanıt gecikmesi ve 1 sn'lik minimum
veri, küçük hatalara karşı tolerans sağlar.

```powershell
python -m lumen_bridge --backend unicorn --display-latency-ms 35
```

## Replay aracı (donanımsız test)

`python -m lumen_bridge.replay`, Unicorn/MAXI yerine geçen bir EEG LSL akışı yayınlar.

**Sentetik mod:** pembe gürültü + alfa + 50 Hz + bakılan hedefin SSVEP yanıtı (verilen
frekans/faz ve harmonikler, ~0.14 sn gecikme, oksipital kanallarda, ~3 µV). Aracın oyunun
penceresini bilmesi için `LumenMarkers` akışını dinler: yanıt yalnızca `stim_start` ile
`stim_end` arasında ve bakılan hedef o pencerede titreşiyorsa eklenir.

```powershell
# 1. terminal: sahte EEG (crystal_3'e bakan kullanıcı)
python -m lumen_bridge.replay --synthetic --look-at crystal_3 --stream-name Unicorn
# 2. terminal: köprü
python -m lumen_bridge --backend unicorn --lsl-stream Unicorn
# 3. oyunu başlatın; crystal_3 içeren her pencerede ~1.5 sn sonra select gelmeli
```

| Seçenek | Varsayılan | Açıklama |
|---|---|---|
| `--synthetic` / `--csv DOSYA` | — | Kaynak (biri zorunlu) |
| `--look-at` | — | Bakılan hedef (`crystal_0..8`, STIMULUS.md tablosu) |
| `--code` | — | Tablo yerine açık kod, ör. `"ssvep:f=11;ph=1.5"` |
| `--always` | kapalı | Marker beklemeden SSVEP'i sürekli ekle |
| `--stream-name` | `LumenReplay` | Yayınlanan akışın adı |
| `--channels` | Unicorn kanalları | Kanal adları |
| `--srate` | `250` | Örnekleme hızı (CSV'de zaman damgalarından) |
| `--marker-stream` | `LumenMarkers` | Dinlenen marker akışı |
| `--display-latency-ms` | `0` | Simüle edilen ekran gecikmesi |
| `--ssvep-uv`, `--alpha-uv` | `3`, `3` | Genlikler (µV) |
| `--seed` | — | Tekrarlanabilir gürültü |
| `--loop` | kapalı | CSV'yi sonunda baştan oynat |

**CSV modu** (gerçek kayıtların tekrar oynatılması): ilk sütun zaman damgası (sn), sonra
kanal başına bir sütun; isteğe bağlı başlık satırı kanal adlarını verir
(`timestamp,Fz,C3,...`). Örnekler kayıttaki hızda, şimdiki LSL saatine kaydırılarak yayınlanır.

```powershell
python -m lumen_bridge.replay --csv kayit.csv --stream-name Unicorn --loop
```

Not: `--look-at` tablosu yalnızca bu test aracında bulunur; köprünün kendisi frekans/fazı her
zaman oyunun `targets` mesajındaki `code`'dan okur.

## Testler

```powershell
pip install -e .[dev]
python -m pytest -q
```

Testler (~20 sn) rastgele bir portta otomatik simülatörle köprüyü başlatır; `hello`/yetenekleri,
`state` değer aralıklarını, `targets` sonrası `select` üretimini, `marker` iletimini ve
simülatörün `stim_start`'a yanıtını doğrular. Ayrıca: kod ayrıştırıcı, halka tampon, kanal
kalitesi, FBCCA doğruluğu (sentetik veride 9 hedef: 1 sn ≈ %81, 2 sn ≈ %96, 3 sn = %100),
karar kuralı (marj, ardışıklık, minimum veri, gecikme kayması) ve gerçek LSL üzerinden uçtan
uca test (replay → unicorn arka ucu → `select`). Gerçek zamanlı LSL testi `slow` olarak
işaretlidir; atlamak için `python -m pytest -q -m "not slow"`.

## Proje yapısı

```
bridge/
├── pyproject.toml
├── lumen_bridge/
│   ├── cli.py            # komut satırı, tkinter (ana iş parçacığı) + asyncio (arka plan)
│   ├── server.py         # WebSocket sunucusu, yayın, oyun mesajlarının işlenmesi
│   ├── protocol.py       # mesaj oluşturma, monotonik saat
│   ├── markers.py        # LSL marker çıkışı (LumenMarkers), local_clock
│   ├── gui.py            # simülatör kontrol penceresi
│   ├── replay.py         # sentetik / CSV EEG LSL yayıncısı (test aracı)
│   ├── backends/
│   │   ├── __init__.py   # arka uç kayıt defteri
│   │   ├── base.py       # soyut Backend sınıfı (on_targets, on_marker)
│   │   ├── simulator.py  # SimulatorBackend
│   │   └── lsl_eeg.py    # LslEegBackend, UnicornBackend, MaxiBackend
│   ├── decoding/
│   │   └── ssvep.py      # kod ayrıştırıcı, FBCCA, karar kuralı, SsvepSession
│   └── eeg/
│       ├── ringbuffer.py     # zaman damgalı halka tampon
│       ├── lsl_inlet.py      # LSL akış bulma, kanal adları, okuma
│       ├── preprocessing.py  # çentik/bant geçiren filtre, kanal kalitesi
│       └── synthetic.py      # sentetik EEG + SSVEP üreteci
└── tests/
```

## Yeni arka uç ekleme

`Backend` sınıfından türetin (`name`, `capabilities`, `async run(emit)`, `on_targets(targets)`,
isteğe bağlı `on_marker(name, extra, t_local)`); LSL tabanlı bir cihaz için `LslEegBackend`'den
türetip `default_labels` ve `decode_channels` vermek yeterlidir. Ardından
`lumen_bridge/backends/__init__.py` içindeki `BACKENDS` sözlüğüne kaydedin.
`run` içinde `await emit("state", calm=..., focus=..., quality=...)` gibi çağrılar yapılır;
`v` ve `t` alanlarını sunucu ekler.
