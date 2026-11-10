#!/usr/bin/env bash
# Lumen trailer render (docs/TRAILER.md): game footage → trailer/render/frames/00000.png … 01799.png, events.json,
# preview.mp4. Software rendering under Xvfb is slow (~2 s/frame at 1080×1920); run in the background.
#
#   game/Scripts/Trailer/render_trailer.sh                 full render (Movie Maker, 1800 frames)
#   game/Scripts/Trailer/render_trailer.sh stills 3,10,24  key stills only → $STILLS_OUT/stills/still_<t>.png
#                                                          (default /tmp/lumen_trailer_stills)
#   FRAMES=60 game/Scripts/Trailer/render_trailer.sh       first N frames only (test)
#
# Movie Maker always records at the project's viewport size (display/window/size/viewport_*, 1920×1080 in
# project.godot, which must not change). The render therefore runs from a temporary copy of the project with an
# override.cfg that sets a 1080×1920 viewport; the real project is never modified.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GAME="$(cd "$HERE/../.." && pwd)"
ROOT="$(cd "$GAME/.." && pwd)"
GODOT="${GODOT:-/tmp/godot_full/Godot_v4.7.2-stable_mono_linux_x86_64/Godot_v4.7.2-stable_mono_linux.x86_64}"
OUT="${OUT:-$ROOT/trailer/render}"
WORK="${WORK:-/tmp/lumen_trailer_project}"
FRAMES="${FRAMES:-1800}"
MODE="${1:-movie}"

(cd "$GAME" && dotnet build -nologo -v q 2>&1 | tail -n 3)
rm -rf "$WORK"
cp -a "$GAME" "$WORK"
printf '[display]\n\nwindow/size/viewport_width=1080\nwindow/size/viewport_height=1920\n' > "$WORK/override.cfg"
mkdir -p "$OUT"

run_godot() {
  xvfb-run -a -s "-screen 0 1080x1920x24" "$GODOT" --path "$WORK" --resolution 1080x1920 --fixed-fps 30 "$@"
}

if [ "$MODE" = "stills" ]; then
  run_godot -- --trailer --trailer-out="${STILLS_OUT:-/tmp/lumen_trailer_stills}" --trailer-stills="${2:?times}"
  exit 0
fi

RAW="$OUT/raw"
rm -rf "$RAW" && mkdir -p "$RAW"
start=$(date +%s)
run_godot --write-movie "$RAW/m.png" -- --trailer --trailer-out="$OUT" --trailer-frames="$FRAMES"
echo "render: $(( $(date +%s) - start )) s"

# Movie Maker numbers frames m00000000.png, m00000001.png, … (8 digits, from 0) and adds m.wav (silence: unused).
# Raw frame i is director frame i (t = i/30); it writes one extra frame on the quit iteration, which is dropped.
rm -rf "$OUT/frames" && mkdir -p "$OUT/frames"
for ((i = 0; i < FRAMES; i++)); do
  src=$(printf '%s/m%08d.png' "$RAW" "$i")
  [ -f "$src" ] || { echo "missing $src" >&2; exit 1; }
  mv "$src" "$(printf '%s/frames/%05d.png' "$OUT" "$i")"
done
rm -rf "$RAW"
echo "frames: $(ls "$OUT/frames" | wc -l)"

ffmpeg -y -loglevel error -framerate 30 -i "$OUT/frames/%05d.png" -vf "scale=540:960:flags=lanczos,format=yuv420p" \
  -c:v libx264 -crf 20 -preset veryfast -movflags +faststart "$OUT/preview.mp4"
echo "preview: $OUT/preview.mp4"
