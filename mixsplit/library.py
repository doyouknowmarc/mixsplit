"""The music library on disk and the add-a-mix pipeline.

    <root>/Video/<album>.mp4          the downloaded video (optional)
    <root>/Audio/<album>.mp3          the whole mix as one MP3
    <root>/Songs/<album>/NN - X.mp3   one file per song, duplicates left out
    <root>/library.json               albums, cut points, duplicate decisions
"""
from __future__ import annotations

import json
import os
import shutil
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Callable

from . import audio, dedupe, tracklist, youtube

DEFAULT_ROOT = Path(os.environ.get("MIXSPLIT_LIBRARY", Path.home() / "Music" / "MixSplit"))
Progress = Callable[[str, float], None]          # (step, 0..1)


class Library:
    def __init__(self, root: Path = DEFAULT_ROOT):
        self.root = Path(root).expanduser()
        self.video_dir = self.root / "Video"
        self.audio_dir = self.root / "Audio"
        self.songs_dir = self.root / "Songs"
        self.index = self.root / "library.json"
        self._lock = threading.Lock()
        for d in (self.video_dir, self.audio_dir, self.songs_dir):
            d.mkdir(parents=True, exist_ok=True)

    # ---- index -------------------------------------------------------------
    def albums(self) -> list[dict]:
        if not self.index.exists():
            return []
        return json.loads(self.index.read_text())["albums"]

    def _save(self, albums: list[dict]) -> None:
        tmp = self.index.with_suffix(".tmp")
        tmp.write_text(json.dumps({"albums": albums}, indent=2, ensure_ascii=False))
        tmp.replace(self.index)

    def album(self, name: str) -> dict | None:
        return next((a for a in self.albums() if a["name"] == name), None)

    def known_titles(self, exclude_album: str | None = None) -> list[tuple[str, str]]:
        """(title, 'Album #n') of every song kept in the library, in the order added."""
        return [(t["title"], f"{a['name']} #{t['n']}")
                for a in self.albums() if a["name"] != exclude_album
                for t in a["tracks"] if t["include"]]

    # ---- planning ----------------------------------------------------------
    def preview(self, tracklist_text: str, total: float | None, album: str,
                gaps: list[tuple[float, float]] | None = None,
                overrides: dict[int, bool] | None = None) -> list[audio.Track]:
        """Cut plan with duplicate flags. Without audio yet (total/gaps unknown) the
        times are taken as written."""
        entries = tracklist.parse(tracklist_text)
        if total is None:
            total = (entries[-1].start + 600) if entries else 0
        tracks = audio.plan(entries, total, gaps or [])
        known = self.known_titles(exclude_album=album)
        for t in tracks:
            t.duplicate_of = dedupe.find_duplicate(t.title, known)
            t.include = t.duplicate_of is None and t.silent <= audio.MAX_SILENCE
            if overrides and t.n in overrides:
                t.include = overrides[t.n]
            if t.include:
                known.append((t.title, f"{album} #{t.n}"))
        return tracks

    # ---- pipeline ----------------------------------------------------------
    def add(self, url: str, album: str, tracklist_text: str, keep_video: bool = True,
            overrides: dict[int, bool] | None = None, meta: dict | None = None,
            progress: Progress = lambda s, p: None, log: Callable[[str], None] = print) -> dict:
        album = youtube.safe_name(album) or "Untitled mix"
        meta = meta or youtube.info(url)
        progress("download", 0)
        log(f"Downloading “{meta.get('title')}”")
        video = youtube.download(url, self.video_dir, album, lambda p: progress("download", p))
        progress("download", 1)

        mp3 = self.audio_dir / f"{album}.mp3"
        if not mp3.exists():
            log("Converting to MP3")
            audio.to_mp3(video, mp3, album, lambda p: progress("convert", p))
        progress("convert", 1)

        log("Looking for the quiet gaps between songs")
        progress("analyse", 0.1)
        total = audio.duration(mp3)
        gaps = audio.silences(mp3)
        progress("analyse", 1)

        with self._lock:
            tracks = self.preview(tracklist_text, total, album, gaps, overrides)
            out = self.songs_dir / album
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir(parents=True)
            keep = [t for t in tracks if t.include]
            for i, t in enumerate(keep, 1):
                name = f"{i:02d} - {youtube.safe_name(t.title)}.mp3"
                audio.cut(mp3, out / name, t.start, t.end, {
                    "title": t.title, "album": album, "track": f"{i}/{len(keep)}"})
                t.file = name                                   # type: ignore[attr-defined]
                progress("split", i / max(1, len(keep)))
                log(f"  {i:02d}  {audio.fmt(t.start):>7}  {t.title}")
            for t in tracks:
                if not t.include:
                    log(f"  skipped duplicate: {t.title}  (= {t.duplicate_of})")
                for note in t.notes:
                    log(f"  note on “{t.title}”: {note}")

            record = {
                "name": album, "url": url, "video_id": meta.get("id"),
                "source_title": meta.get("title"), "duration": total,
                "tracklist": tracklist_text, "added": time.strftime("%Y-%m-%d %H:%M"),
                "tracks": [{**asdict(t), "file": getattr(t, "file", None)} for t in tracks],
            }
            albums = [a for a in self.albums() if a["name"] != album] + [record]
            self._save(albums)
        if not keep_video:
            video.unlink(missing_ok=True)
        progress("split", 1)
        log(f"Done: {len(keep)} songs in {out}")
        return record

    def remove(self, name: str, files: bool = True) -> None:
        with self._lock:
            self._save([a for a in self.albums() if a["name"] != name])
        if files:
            shutil.rmtree(self.songs_dir / name, ignore_errors=True)
            for p in (self.audio_dir / f"{name}.mp3", self.video_dir / f"{name}.mp4"):
                p.unlink(missing_ok=True)
