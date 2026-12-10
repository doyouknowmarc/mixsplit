"""yt-dlp wrapper: metadata, tracklist discovery, download."""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Callable

from . import tracklist

AUDIO = "(ba[ext=m4a][format_note*=default][format_note!*=original]/ba[ext=m4a])"
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍⭐⬆↔-⇿]+")


def info(url: str, comments: bool = False) -> dict:
    """Metadata for a single video (a YouTube Mix/playlist parameter in the URL is ignored)."""
    cmd = ["yt-dlp", "--no-playlist", "-J"]
    if comments:
        cmd += ["--write-comments", "--extractor-args",
                "youtube:max_comments=60,all,0,0;comment_sort=top"]
    r = subprocess.run(cmd + [url], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError((r.stderr.strip().splitlines() or ["yt-dlp failed"])[-1])
    return json.loads(r.stdout)


def find_tracklist(meta: dict) -> tuple[str, str]:
    """Best tracklist we can find: chapters, then description, then a top comment."""
    if meta.get("chapters"):
        return tracklist.from_chapters(meta["chapters"]), "YouTube chapters"
    desc = meta.get("description") or ""
    if tracklist.looks_like_tracklist(tracklist.parse(desc)):
        return _tracklist_lines(desc), "video description"
    for c in meta.get("comments") or []:
        text = c.get("text") or ""
        if tracklist.looks_like_tracklist(tracklist.parse(text)):
            return _tracklist_lines(text), f"comment by {c.get('author') or 'a viewer'}"
    return "", ""


def _tracklist_lines(text: str) -> str:
    return "\n".join(l.strip() for l in text.splitlines() if tracklist.parse_line(l))


def album_name(title: str) -> str:
    """'🎄 Alte deutsche Weihnachtslieder 🎶 30 Klassiker…' -> 'Alte deutsche Weihnachtslieder'."""
    t = _EMOJI.sub("\0", title).strip("\0 ").split("\0")[0]
    t = re.split(r"\s[|｜]\s", t)[0]
    return safe_name(t) or "Untitled mix"


def safe_name(name: str, limit: int = 80) -> str:
    """Legal on FAT32/exFAT/NTFS: no <>:"/\\|?* or control chars, no trailing dot/space."""
    name = name.replace("’", "'")
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name)
    name = re.sub(r"\s{2,}", " ", name).strip(" .")
    return name[:limit].rstrip(" .")


def download(url: str, dest_dir: Path, name: str,
             progress: Callable[[float], None] | None = None) -> Path:
    """Download the video as MP4 to dest_dir/name.mp4 (reuses an existing file)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / f"{name}.mp4"
    if target.exists():
        return target
    cmd = ["yt-dlp", "--no-playlist", "--newline", "--no-part",
           # 1080p is plenty to keep a video of a music mix; 4K mixes are 3+ GB.
           # Audio: some uploads carry dozens of language tracks, and the one tagged
           # "original" can be chopped up (3 s music, 7 s silence) to dodge
           # matching. Prefer the track YouTube plays by default that isn't that one.
           "-f", "bv*[height<=1080][ext=mp4]+" + AUDIO + "/b[height<=1080][ext=mp4]/b",
           "--merge-output-format", "mp4",
           "--progress-template", "download:PCT %(progress._percent_str)s",
           "-o", str(dest_dir / f"{name}.%(ext)s"), url]
    # video and audio come down as two streams; report them as 0-50 % and 50-100 %
    part, last = 0, 0.0
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as p:
        tail = []
        for line in p.stdout:
            tail = (tail + [line.strip()])[-5:]
            if line.startswith("PCT"):
                try:
                    pct = float(line.split()[1].rstrip("%")) / 100
                except (IndexError, ValueError):
                    continue
                if pct < last - 0.5:
                    part = min(part + 1, 1)
                last = pct
                if progress:
                    progress((part + pct) / 2)
    if p.returncode or not target.exists():
        raise RuntimeError("download failed: " + " / ".join(tail))
    return target
