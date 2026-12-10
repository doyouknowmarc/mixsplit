"""Parse hand-written tracklists ("0:00 Song", "[00:02:29] - 02 Song", "[2:21](https://…) Song")."""
from __future__ import annotations

import re
from dataclasses import dataclass

_TS = re.compile(r"(?<![\d:])((?:\d{1,2}:)?\d{1,2}:\d{2})(?![\d:])")
_MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")          # [text](url) -> text
_URL = re.compile(r"https?://\S+")
_NOTE = re.compile(r"\s*\((?:<-|←|note:)[^)]*\)\s*$", re.I)  # "(<- sounds like …)"
_LEAD_NUM = re.compile(r"^(?:#?\d{1,3}[.)]?\s+)(?=\S)")     # "02 Song", "2. Song"
_SEP = " \t-–—:|.·•»>"


@dataclass
class Entry:
    start: float
    title: str


def to_seconds(ts: str) -> float:
    total = 0
    for part in ts.split(":"):
        total = total * 60 + int(part)
    return float(total)


def fmt_time(sec: float) -> str:
    s = int(round(sec))
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def parse_line(line: str) -> Entry | None:
    line = _MD_LINK.sub(r"\1", line.strip())
    m = _TS.search(line)
    if not m or m.start() > 12:          # the timestamp has to lead the line
        return None
    before = line[: m.start()].strip(" [(#.)")
    if before and not before.isdigit():   # allow "1. 0:00 Song", nothing else
        return None
    title = _URL.sub("", line[m.end():]).lstrip(" ])" + _SEP)
    title = _NOTE.sub("", title).rstrip(_SEP.replace(".", ""))
    title = _LEAD_NUM.sub("", title).lstrip(_SEP)
    title = re.sub(r"\s{2,}", " ", title)
    if not title:
        return None
    return Entry(to_seconds(m.group(1)), title)


def parse(text: str) -> list[Entry]:
    """Every line that starts with a timestamp becomes an entry, sorted by time."""
    out = [e for e in (parse_line(l) for l in (text or "").splitlines()) if e]
    out.sort(key=lambda e: e.start)
    return out


def looks_like_tracklist(entries: list[Entry]) -> bool:
    return len(entries) >= 3 and entries[0].start < 30


def from_chapters(chapters: list[dict]) -> str:
    return "\n".join(f"{fmt_time(c['start_time'])} {c['title']}" for c in chapters or [])
