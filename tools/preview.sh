#!/bin/bash
# Render every panel state offscreen to docs/previews/*.png.
#   tools/preview.sh [outdir]
# Needs quickshell and ImageMagick. The pictures are drawn here (plasma + an F, so a wrongly
# rotated thumbnail is obvious); no real photo is involved. Does not touch the running shell.
set -euo pipefail

plugin=$(cd "$(dirname "$0")/.." && pwd)
out=${1:-$plugin/docs/previews}
mkdir -p "$out"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p "$work/config" "$work/thumbs" "$work/run"
chmod 700 "$work/run"

# t1..t6: 160x120 scenes with an F, so a wrongly turned thumbnail is obvious. Slots 2, 4 and 5 are
# stored the way a camera writes them and need EXIF orientation 6, 3 and 8 to read upright.
font=$(fc-match -f '%{file}' 'monospace:bold')
scene() {  # size seed out [pointsize]
  magick -size "$1" -seed "$2" plasma:fractal -blur 0x1 \
    -gravity center -font "$font" -pointsize "${4:-90}" -fill white -stroke '#00000088' -strokewidth 3 -annotate 0 F "$3"
}
scene 160x120 1 "$work/thumbs/t1.jpg"
scene 120x160 2 "$work/thumbs/t2.jpg"; magick "$work/thumbs/t2.jpg" -rotate 270 "$work/thumbs/t2.jpg"
scene 160x120 3 "$work/thumbs/t3.jpg"
scene 160x120 4 "$work/thumbs/t4.jpg"; magick "$work/thumbs/t4.jpg" -rotate 180 "$work/thumbs/t4.jpg"
scene 120x160 5 "$work/thumbs/t5.jpg"; magick "$work/thumbs/t5.jpg" -rotate 90 "$work/thumbs/t5.jpg"
scene 160x120 6 "$work/thumbs/t6.jpg"
# a large one for the Space preview, stored turned like a camera writes a portrait (EXIF 6)
scene 1067x1600 7 "$work/thumbs/preview-r6.jpg" 700; magick "$work/thumbs/preview-r6.jpg" -rotate 270 "$work/thumbs/preview-r6.jpg"
magick -size 1200x800 -seed 9 plasma:fractal "$work/thumbs/original.jpg"

for item in "${OMARCHY_PATH:-/usr/share/omarchy}"/shell/*; do
  [[ $(basename "$item") == shell.qml ]] || ln -s "$item" "$work/config/$(basename "$item")"
done
cp "$plugin/tools/harness.qml" "$work/config/shell.qml"
cp "$plugin/tools/scenarios.js" "$work/config/scenarios.js"

DD_PLUGIN=$plugin DD_THUMBS=$work/thumbs DD_OUT=$out \
  env -u WAYLAND_DISPLAY -u HYPRLAND_INSTANCE_SIGNATURE QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software \
  XDG_RUNTIME_DIR=$work/run QT_QPA_PLATFORMTHEME= QT_STYLE_OVERRIDE= \
  timeout 120 quickshell --no-color -p "$work/config/shell.qml" >"$work/log" 2>&1 </dev/null || true

grep -E "PREVIEW_(SAVED|ERROR|DONE)" "$work/log" | sed "s|$out/||"
grep -E "WARN|ERROR" "$work/log" | grep -v PREVIEW | sort -u | head -20 || true
