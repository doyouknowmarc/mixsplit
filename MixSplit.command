#!/bin/bash
# Double-click to start MixSplit (opens the browser).
cd "$(dirname "$0")"
for c in yt-dlp ffmpeg; do
  command -v $c >/dev/null || { echo "Please install $c first:  brew install yt-dlp ffmpeg"; read -n1; exit 1; }
done
exec python3 -m mixsplit serve
