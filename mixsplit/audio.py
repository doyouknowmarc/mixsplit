"""ffmpeg helpers: convert, find quiet gaps, plan cut points, cut."""
from __future__ import annotations

import re
import statistics
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .tracklist import Entry

SNAP_WINDOW = 5.0     # move a cut to a quiet gap at most this far away (seconds)
MIN_TRACK = 20.0      # shorter pieces are glued to the previous track
REST = "(rest of the mix)"   # title of the looping tail after the last listed song
MAX_SILENCE = 0.4     # a "song" that is more than 40 % silence is broken (muted, chopped up)


@dataclass
class Track:
    n: int
    title: str
    start: float
    end: float
    duplicate_of: str | None = None
    silent: float = 0.0          # share of the track that is silence
    include: bool = True
    notes: list[str] = field(default_factory=list)

    @property
    def length(self) -> float:
        return self.end - self.start


def duration(path: str | Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", str(path)], capture_output=True, text=True, check=True)
    return float(r.stdout.strip())


def to_mp3(src: str | Path, dst: str | Path, title: str,
           progress: Callable[[float], None] | None = None) -> None:
    """Video/audio -> MP3 (LAME VBR V0, ~245 kbps, ID3v2.3 for older car radios)."""
    total = duration(src)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-vn",
           "-codec:a", "libmp3lame", "-q:a", "0", "-id3v2_version", "3",
           "-metadata", f"title={title}", "-progress", "pipe:1", "-nostats", str(dst)]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True) as p:
        for line in p.stdout:
            if progress and line.startswith("out_time_us="):
                try:
                    progress(min(1.0, int(line.split("=")[1]) / 1e6 / total))
                except ValueError:
                    pass
    if p.returncode:
        raise RuntimeError(f"ffmpeg failed converting {src}")


def peaks(path: str | Path, buckets: int) -> list[int]:
    """Loudest sample per bucket (0-100), from a 1 kHz mono decode — enough for a waveform."""
    import array
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path),
                        "-ac", "1", "-ar", "1000", "-f", "s16le", "-"], capture_output=True, check=True)
    a = array.array("h"); a.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    n = len(a)
    if not n:
        return [0] * buckets
    out = []
    for i in range(buckets):
        sl = a[i * n // buckets: max(i * n // buckets + 1, (i + 1) * n // buckets)]
        out.append(min(100, round(max(max(sl), -min(sl)) / 327.67)))
    return out


def silences(path: str | Path, noise_db: int = -40, min_len: float = 0.5) -> list[tuple[float, float]]:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af",
                        f"silencedetect=noise={noise_db}dB:d={min_len}", "-f", "null", "-"],
                       capture_output=True, text=True)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    return list(zip(starts, ends))


def plan(entries: list[Entry], total: float, gaps: list[tuple[float, float]]) -> list[Track]:
    """Turn tracklist entries into cut points.

    - entries at/after the end of the audio are dropped (noted on the result)
    - each start is nudged to the middle of the nearest quiet gap within SNAP_WINDOW
    - very short pieces are glued to the previous track
    - a last track that runs far longer than the others (many mixes loop the
      playlist after the last song) is ended at the first quiet gap after it
    """
    mids = [(a + b) / 2 for a, b in gaps]
    dropped = [e for e in entries if e.start >= total - 1]
    entries = [e for e in entries if e.start < total - 1]

    starts = []
    for e in entries:
        t = e.start
        near = [m for m in mids if abs(m - t) <= SNAP_WINDOW]
        if t > 0 and near:
            t = min(near, key=lambda m: abs(m - t))
        starts.append(t)

    tracks: list[Track] = []
    for i, e in enumerate(entries):
        end = starts[i + 1] if i + 1 < len(entries) else total
        if end - starts[i] < MIN_TRACK and tracks:
            tracks[-1].end = end
            tracks[-1].notes.append(f"'{e.title}' was only {end - starts[i]:.0f}s, kept with this track")
            continue
        tracks.append(Track(len(tracks) + 1, e.title, starts[i], end))

    if len(tracks) >= 3:
        typical = statistics.median(t.length for t in tracks[:-1])
        last = tracks[-1]
        if last.length > max(3 * typical, 10 * 60):
            # the song's own end: a real pause (>= 1 s), not a quiet bar in the middle
            earliest = last.start + max(60.0, 0.5 * typical)
            after = [(a + b) / 2 for a, b in gaps if b - a >= 1.0 and (a + b) / 2 > earliest]
            if after:
                cut = after[0]
                last.notes.append(f"the audio runs {fmt(last.length)} past this song's start; "
                                  f"ended at the first pause ({fmt(cut - last.start)})")
            else:
                cut = last.start + 1.2 * typical
                last.notes.append(f"the audio runs {fmt(last.length)} past this song's start and "
                                  f"there is no pause: ended at a guess ({fmt(cut - last.start)}), check it")
            tracks.append(Track(len(tracks) + 1, REST, cut, last.end,
                                notes=["the mix repeats or continues here; left out"]))
            last.end = cut
    for t in tracks:
        quiet = sum(max(0.0, min(b, t.end) - max(a, t.start)) for a, b in gaps)
        t.silent = round(quiet / t.length, 3) if t.length else 0.0
        if t.silent > MAX_SILENCE:
            t.notes.append(f"{t.silent:.0%} silence: the audio is muted or chopped up here, left out")
        t.start, t.end = round(t.start, 3), round(t.end, 3)
    if dropped and tracks:
        tracks[-1].notes.append("after the end of the audio, skipped: "
                                + ", ".join(e.title for e in dropped))
    return tracks


def cut(src: str | Path, dst: str | Path, start: float, end: float, tags: dict[str, str]) -> None:
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
           "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", str(src),
           "-c", "copy", "-map_metadata", "-1", "-id3v2_version", "3"]
    for k, v in tags.items():
        cmd += ["-metadata", f"{k}={v}"]
    subprocess.run(cmd + [str(dst)], check=True)


def fmt(sec: float) -> str:
    s = int(round(sec))
    return f"{s // 60}:{s % 60:02d}"
