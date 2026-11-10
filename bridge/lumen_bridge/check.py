"""EEG stream check: run this first when a device is connected.

    python -m lumen_bridge.check [--lsl-stream NAME] [--seconds 10] [--alpha-test] [--json out.json]

1. Lists every LSL stream on the network.
2. Opens the EEG stream (same lookup as the bridge) and reports labels, rate and unit scale.
3. Records a few seconds and prints per-channel signal quality, marking the SSVEP channels.
4. --alpha-test: eyes open vs. eyes closed. Closing the eyes raises occipital alpha (8-12 Hz) power
   clearly (typically ×2 or more). If it does, the occipital electrodes record real EEG.
5. Prints the bridge command to use.
Messages are Turkish (the operator reads them); code is English.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any

import numpy as np

from lumen_bridge.eeg.lsl_inlet import LslEegReader, _pylsl, resolve_stream
from lumen_bridge.eeg.preprocessing import band_power, bandpass, channel_quality

SSVEP_CHANNELS = ["O1", "Oz", "O2", "PO3", "POz", "PO4", "PO7", "PO8", "Pz"]
OCCIPITAL = ["O1", "Oz", "O2", "PO7", "PO8", "POz", "PO3", "PO4"]
VOLT_STD_LIMIT = 1e-3  # same rule as the bridge: median std below this means a volt-scaled stream


def detect_scale(x: np.ndarray) -> tuple[float, float]:
    """(multiplier to µV, median channel std in stream units)."""
    std = float(np.median(np.std(x - x.mean(axis=0), axis=0))) if x.size else 0.0
    return (1e6 if 0.0 < std < VOLT_STD_LIMIT else 1.0), std


def alpha_ratio(eyes_open: np.ndarray, eyes_closed: np.ndarray, srate: float) -> np.ndarray:
    """Per channel: alpha (8-12 Hz) power eyes-closed / eyes-open, each relative to 2-30 Hz power."""
    def rel_alpha(x: np.ndarray) -> np.ndarray:
        p = band_power(x, srate, [(8.0, 12.0), (2.0, 30.0)])
        return p[0] / np.maximum(p[1], 1e-12)
    return rel_alpha(eyes_closed) / np.maximum(rel_alpha(eyes_open), 1e-12)


def alpha_verdict(ratio: float) -> str:
    if ratio >= 1.5:
        return "iyi (gerçek EEG)"
    if ratio >= 1.15:
        return "zayıf"
    return "yok — temas/konum kontrol"


def record(reader: LslEegReader, seconds: float) -> np.ndarray:
    chunks: list[np.ndarray] = []
    n_needed = int(seconds * reader.srate)
    got = 0
    deadline = time.monotonic() + seconds + 5.0
    while got < n_needed and time.monotonic() < deadline:
        x, t = reader.pull(timeout=0.2)
        if t.size:
            chunks.append(x)
            got += t.size
    if not chunks:
        raise RuntimeError("akıştan veri gelmedi (cihaz yayın yapıyor mu?)")
    return np.concatenate(chunks)[:n_needed]


def _bar(q: float) -> str:
    n = int(round(q * 10))
    return "█" * n + "·" * (10 - n)


def _prompt(text: str, seconds: float) -> None:
    print(f"\n\a>>> {text} ({seconds:g} sn) — başlamak için Enter'a bas", end="", flush=True)
    try:
        input()
    except EOFError:
        print()
    print("    kaydediliyor...", flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m lumen_bridge.check", description=__doc__.splitlines()[0])
    ap.add_argument("--lsl-stream", default=None, help="EEG stream name (default: first EEG/Data stream)")
    ap.add_argument("--lsl-type", default=None)
    ap.add_argument("--channels", default=None, help="comma-separated labels if the stream has none")
    ap.add_argument("--seconds", type=float, default=10.0, help="recording length for the quality check")
    ap.add_argument("--alpha-test", action="store_true", help="eyes open / closed test (15 s each)")
    ap.add_argument("--alpha-seconds", type=float, default=15.0)
    ap.add_argument("--line-freq", type=float, default=50.0)
    ap.add_argument("--backend", default="maxi", choices=["maxi", "unicorn"],
                    help="for the suggested bridge command")
    ap.add_argument("--json", default=None, help="also write the results to this JSON file")
    args = ap.parse_args(argv)
    report: dict[str, Any] = {}

    pylsl = _pylsl()
    print("LSL akışları aranıyor (3 sn)...")
    streams = pylsl.resolve_streams(3.0)
    report["streams"] = [{"name": s.name(), "type": s.type(), "channels": s.channel_count(),
                          "srate": s.nominal_srate(), "host": s.hostname()} for s in streams]
    if not streams:
        print("Hiç LSL akışı yok. BrainAccess Board'da cihazı bağla ve LSL yayınını aç; "
              "aynı bilgisayarda ya da aynı ağda olmalı.")
        return 1
    for s in report["streams"]:
        print(f"  - {s['name']!r:28} tür={s['type']!r:10} {s['channels']:3d} kanal  "
              f"{s['srate']:g} Hz  ({s['host']})")

    info = resolve_stream(args.lsl_stream, args.lsl_type, 5.0)
    if info is None:
        print("\nEEG akışı bulunamadı. Yukarıdaki listeden adı --lsl-stream ile ver.")
        return 1
    labels = [c.strip() for c in args.channels.split(",")] if args.channels else None
    reader = LslEegReader(info, labels)
    print(f"\nSeçilen akış: {reader.name!r}, {reader.n_channels} kanal, {reader.srate:g} Hz")
    if reader.labels_from_stream:
        print(f"Kanal etiketleri akıştan geldi: {', '.join(reader.labels)}")
    else:
        print("UYARI: akışta kanal etiketi yok. Etiketler --channels ile, cihazdaki sırayla verilmeli "
              f"(şu an: {', '.join(reader.labels)}).")
    eeg_idx = [i for i, ok in enumerate(reader.eeg_mask) if ok]
    eeg_labels = [reader.labels[i] for i in eeg_idx]
    report["stream"] = {"name": reader.name, "channels": reader.n_channels, "srate": reader.srate,
                        "labels": reader.labels, "labels_from_stream": reader.labels_from_stream}

    try:
        print(f"\nSinyal kalitesi için {args.seconds:g} sn kayıt (rahat otur, ekrana bak, çeneni gevşet)...")
        x = record(reader, args.seconds)[:, eeg_idx]
        scale, raw_std = detect_scale(x)
        x = x * scale
        unit = "volt (köprü otomatik ×1e6 yapacak)" if scale != 1.0 else "mikrovolt"
        print(f"Birim: {unit} — kanal std medyanı {raw_std:.3g} (akış birimi)")
        report["scale"] = scale

        q = channel_quality(x, reader.srate, args.line_freq)
        std = bandpass(x - x.mean(axis=0), reader.srate, 1.0, 40.0).std(axis=0)
        ssvep_set = {c.lower() for c in SSVEP_CHANNELS}
        print(f"\n{'kanal':6} {'kalite':10}  {'1-40 Hz std':>11}   SSVEP")
        rows = []
        for i, lab in enumerate(eeg_labels):
            mark = "◆" if lab.lower() in ssvep_set else ""
            print(f"{lab:6} {_bar(q[i])} {std[i]:9.1f} µV   {mark}")
            rows.append({"label": lab, "quality": round(float(q[i]), 3), "std_uv": round(float(std[i]), 2),
                         "ssvep": bool(mark)})
        report["channels"] = rows
        ssvep_rows = [r for r in rows if r["ssvep"]]
        good = [r["label"] for r in ssvep_rows if r["quality"] >= 0.6]
        bad = [r["label"] for r in ssvep_rows if r["quality"] < 0.6]
        print(f"\nSSVEP kanalları: {len(ssvep_rows)} bulundu; iyi: {', '.join(good) or '—'}; "
              f"zayıf: {', '.join(bad) or '—'}")
        if not ssvep_rows:
            print("UYARI: ense (O/PO) kanalı yok. Etiketleri kontrol et ya da --channels ver.")
        elif bad:
            print("İpucu: zayıf kanallarda saçı elektrot altından ayır, başlığı enseye doğru hafifçe çek, "
                  "birkaç saniye bekle ve tekrar ölç.")

        if args.alpha_test:
            occ = [i for i, lab in enumerate(eeg_labels) if lab.lower() in {c.lower() for c in OCCIPITAL}]
            if not occ:
                print("\nAlfa testi atlandı: ense kanalı yok.")
            else:
                _prompt("Gözler AÇIK, ekranda bir noktaya bak", args.alpha_seconds)
                xo = record(reader, args.alpha_seconds)[:, eeg_idx][:, occ] * scale
                _prompt("Gözleri KAPAT ve rahatla — süre dolunca bip sesi gelir, o zaman aç", args.alpha_seconds)
                xc = record(reader, args.alpha_seconds)[:, eeg_idx][:, occ] * scale
                print("\a")
                ratios = alpha_ratio(xo, xc, reader.srate)
                print(f"\n{'kanal':6} {'alfa kapalı/açık':>16}")
                arows = []
                for j, i in enumerate(occ):
                    print(f"{eeg_labels[i]:6} {ratios[j]:16.2f}   {alpha_verdict(float(ratios[j]))}")
                    arows.append({"label": eeg_labels[i], "ratio": round(float(ratios[j]), 2)})
                best = float(np.max(ratios))
                print(f"\nSonuç: {alpha_verdict(best)} (en iyi oran {best:.2f}).")
                report["alpha"] = arows
    finally:
        reader.close()

    cmd = f"python -m lumen_bridge --backend {args.backend} --lsl-stream \"{reader.name}\""
    if not reader.labels_from_stream and args.channels:
        cmd += f" --channels {args.channels}"
    print(f"\nKöprüyü başlatmak için:\n  {cmd}")
    report["bridge_command"] = cmd
    if args.json:
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        print(f"Sonuçlar yazıldı: {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
