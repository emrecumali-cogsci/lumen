# Lumen — EEG ile oynanan oyun

Karanlık bir dünyada bir ışığı zihninizle yönlendirirsiniz. Sakinlik ışığı büyütür, göz kırpma ışık darbesi gönderir; ileride titreşen kristallere bakarak seçim (cVEP/SSVEP) ve sol/sağ el hayal ederek yönlendirme (motor imgeleme) eklenecek.

## Yapı

```
lumen/
├── docs/PROTOCOL.md   Oyun ↔ köprü mesaj formatı (iki tarafın sözleşmesi)
├── bridge/            Python köprü servisi + cihaz arka uçları (şimdilik simülatör)
└── game/              Godot 4.7 C# oyun projesi
```

Oyun EEG'yi doğrudan görmez; köprü ona yalnızca soyut niyetler gönderir: `state` (calm/focus), `select`, `move`, `trigger`. Yeni bir cihaz eklemek = `bridge/lumen_bridge/backends/` altına yeni bir arka uç yazmak. Oyunda değişiklik gerekmez.

## Hızlı başlangıç (Windows)

1. **Köprü:** `bridge/README.md` → `python -m lumen_bridge --backend simulator`
   (kaydırıcılı kontrol penceresi açılır)
2. **Oyun:** `game/README.md` → Godot 4.7 .NET ile `game/project.godot`'u açıp F5
3. Köprü çalışmıyorsa oyun klavyeyle çalışır: ↑/↓ sakinlik, B göz kırpma, ←/→ yön, F1 debug paneli.

## Durum (v0.1)

- [x] Niyet protokolü, köprü, simülatör (testler geçiyor)
- [x] İlk sahne: sakinlikle büyüyen ışık, göz kırpma darbesi, prosedürel dünya, HUD
- [x] Uçtan uca bağlantı doğrulandı (oyun → köprü marker'ları kare numarasıyla)
- [ ] Kristallerin `targets` olarak gönderilmesi + titreşim motoru (kare sayacına kilitli)
- [ ] Fotodiyot ile zamanlama testi (120/144 Hz)
- [ ] Unicorn arka ucu (LSL + cVEP sınıflandırıcı)
- [ ] MAXI arka ucu (cVEP + motor imgeleme)
