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


RATE = 1000          # Hz of the mono decode used for the waveform and cut suggestions


def decode(path: str | Path):
    """The whole file as 16-bit mono samples at RATE Hz: small (7 MB for 2 h) and fast."""
    import array
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path),
                        "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"], capture_output=True, check=True)
    a = array.array("h"); a.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
    return a


def peaks(samples, buckets: int) -> list[int]:
    """Loudest sample per bucket, 0-100: enough to draw a waveform."""
    n = len(samples)
    if not n:
        return [0] * buckets
    out = []
    for i in range(buckets):
        sl = samples[i * n // buckets: max(i * n // buckets + 1, (i + 1) * n // buckets)]
        out.append(min(100, round(max(max(sl), -min(sl)) / 327.67)))
    return out


def suggest_cuts(samples, spacing: float = 30.0, context: int = 15) -> list[dict]:
    """Likely song boundaries: places where the audio drops well below the loudness
    around it (a fade, a breath, a real pause). Best first, each with a 0-1 score.

    Mixes are often crossfaded, so there is no true silence to find; instead every local
    dip is scored by how deep it is under the median level of the ±`context` seconds
    around it and by how long it stays at least 10 dB down. Pauses inside a song score
    too, so these are suggestions to listen to, not answers."""
    import math
    step = RATE // 10                                            # 0.1 s frames
    db = []
    for i in range(0, len(samples) - step + 1, step):
        fr = samples[i:i + step]
        db.append(10 * math.log10(max(1.0, sum(x * x for x in fr) / step)))
    n = len(db)
    if n < 600:
        return []
    sm = [sum(db[max(0, i - 2):i + 3]) / len(db[max(0, i - 2):i + 3]) for i in range(n)]
    blocks = [statistics.median(db[i:i + 10]) for i in range(0, n, 10)]
    level = [statistics.median(blocks[max(0, j - context):j + context + 1]) for j in range(len(blocks))]
    lvl = lambda i: level[min(i // 10, len(level) - 1)]
    found = []
    for i in range(2, n - 2):
        if not (sm[i] <= sm[i - 1] and sm[i] < sm[i + 1]):
            continue
        dip = lvl(i) - sm[i]
        if dip < 6:
            continue
        a = b = i
        while a > 0 and i - a < 100 and sm[a - 1] < lvl(i) - 10:
            a -= 1
        while b < n - 1 and b - i < 100 and sm[b + 1] < lvl(i) - 10:
            b += 1
        score = (min(dip, 40) / 40 + min((b - a + 1) / 10, 3) / 3) / 2
        found.append((score, i / 10))
    found.sort(reverse=True)
    out: list[tuple[float, float]] = []
    for score, t in found:
        if 20 <= t <= n / 10 - 20 and all(abs(t - u) >= spacing for _, u in out):
            out.append((score, t))
    return [{"t": round(t, 1), "score": round(sc, 3)} for sc, t in out]


def _levels(samples, frame: int) -> list[float]:
    import math
    return [10 * math.log10(max(1.0, sum(x * x for x in samples[i:i + frame]) / frame))
            for i in range(0, len(samples) - frame + 1, frame)]


def _corr(a: list[float], b: list[float]) -> float:
    ma, mb = statistics.fmean(a), statistics.fmean(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = (sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b)) ** 0.5
    return num / den if den else 0.0


def find_loop(samples, min_at: float = 600.0) -> float | None:
    """Where the mix starts over, in seconds, or None.

    Many compilations play their playlist two or three times to reach a round length.
    Five two-minute stretches of the loudness curve (from 0:30 on) are each compared with
    every later position. Each stretch votes for the time shifts where it matches with a
    correlation of 0.85 or more; the smallest shift that at least three stretches agree
    on is where the mix starts over. Voting copes with a first song that was swapped or
    crossfaded differently the second time round. The result is refined to 0.1 s."""
    sec = _levels(samples, RATE)
    starts = [30, 150, 270, 390, 510]
    if len(sec) < min_at + starts[-1] + 240:
        return None
    votes: list[list[int]] = []
    for st in starts:
        pat = sec[st:st + 120]
        cs = {o: _corr(pat, sec[st + o:st + o + 120]) for o in range(int(min_at), len(sec) - st - 120)}
        votes.append([o for o, c in cs.items() if c >= 0.85
                      and c >= cs.get(o - 1, -1) and c >= cs.get(o + 1, -1)])
    shifts = sorted({o for v in votes for o in v})
    agreed = [o for o in shifts if sum(any(abs(o - x) <= 2 for x in v) for v in votes) >= 3]
    if not agreed:
        return None
    at = agreed[0]
    fine = _levels(samples, RATE // 10)
    ok = [st for st, v in zip(starts, votes) if any(abs(at - x) <= 2 for x in v)]
    p2 = fine[ok[0] * 10: ok[0] * 10 + 600]
    off = max(range(at * 10 - 20, at * 10 + 21),
              key=lambda o: _corr(p2, fine[ok[0] * 10 + o: ok[0] * 10 + o + 600]))
    return round(off / 10, 1)


def silences(path: str | Path, noise_db: int = -40, min_len: float = 0.5) -> list[tuple[float, float]]:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-af",
                        f"silencedetect=noise={noise_db}dB:d={min_len}", "-f", "null", "-"],
                       capture_output=True, text=True)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", r.stderr)]
    return list(zip(starts, ends))


def plan(entries: list[Entry], total: float, gaps: list[tuple[float, float]],
         loop: float | None = None) -> list[Track]:
    """Turn tracklist entries into cut points.

    - entries at/after the end of the audio are dropped (noted on the result)
    - each start is nudged to the middle of the nearest quiet gap within SNAP_WINDOW
    - very short pieces are glued to the previous track
    - if the mix starts over at `loop` (see find_loop), the last song ends there;
      otherwise a last track that runs far longer than the others is ended at the
      first real pause after it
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

    if loop and tracks and tracks[-1].start + MIN_TRACK < loop < tracks[-1].end:
        last = tracks[-1]
        last.notes.append(f"the mix starts over at {fmt(loop)}: this song ends there")
        tracks.append(Track(len(tracks) + 1, REST, loop, last.end,
                            notes=["the same mix again from the top; left out"]))
        last.end = loop
    elif len(tracks) >= 3:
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
