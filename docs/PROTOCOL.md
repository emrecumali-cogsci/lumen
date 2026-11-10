# Lumen Niyet Protokolü (v0.1)

Oyun (Godot) EEG'yi doğrudan görmez. Python **köprü** servisi (`bridge/`) cihaz arka ucundan
(simülatör, Unicorn, MAXI, IDUN) gelen soyut **niyetleri** WebSocket üzerinden oyuna iletir.

- Adres: `ws://127.0.0.1:8765` (köprü = sunucu, oyun = istemci)
- Kodlama: UTF-8 JSON, her WebSocket text mesajı tek bir nesne
- Her mesajda: `"v": 1`, `"type": "<tür>"`, `"t": <float, köprünün monotonik saati, saniye>`
- Oyun bağlantı koparsa 1 sn aralıkla yeniden bağlanır. Köprü yokken oyun klavye yedeğiyle çalışır.

## Köprü → Oyun

| type | alanlar | açıklama |
|---|---|---|
| `hello` | `backend: str`, `capabilities: [str]` | Bağlantı açılınca bir kez. capabilities ⊆ `state`, `select`, `move`, `trigger` |
| `state` | `calm: float 0..1`, `focus: float 0..1`, `quality: float 0..1` | ~10 Hz sürekli durum. quality = sinyal kalitesi |
| `select` | `target: str`, `confidence: float 0..1` | Kullanıcı bir hedefi (kristal) seçti |
| `move` | `dir: "left"\|"right"\|"none"`, `confidence: float 0..1` | Motor imgeleme yön komutu |
| `trigger` | `kind: "blink"\|"jaw"` | Anlık tetik |
| `quality` | `channels: {name: float 0..1}` | ~1 Hz kanal bazında temas kalitesi (arayüz için) |

## Oyun → Köprü

| type | alanlar | açıklama |
|---|---|---|
| `hello` | `game: "lumen"`, `version: str` | Bağlanınca bir kez |
| `targets` | `targets: [{id: str, code: str}]` | Ekrandaki seçilebilir hedefler ve uyaran kodları (örn. `"ssvep:12.0"`, `"cvep:m0"`). Değişince yeniden gönderilir |
| `marker` | `name: str`, `frame: int`, `extra: {}` | Oyun olayı (seviye başı, uyaran başlangıcı vb.). Köprü bunu LSL marker akışı `LumenMarkers`'a yazar |
| `mode` | `mode: "fair"\|"investor"\|"academic"` | Sunum modu |

## Kurallar
- Bilinmeyen `type` ve alanlar sessizce yok sayılır (ileri uyumluluk).
- `v` farklıysa alıcı uyarı loglar ama mesajı işlemeye çalışır.
- Uyaran (titreşim) zamanlaması oyunda **kare sayacına** bağlıdır, zamana değil. LSL marker zaman damgası köprüde alınır; sabit gecikme ileride fotodiyotla ölçülüp düzeltilecek.
