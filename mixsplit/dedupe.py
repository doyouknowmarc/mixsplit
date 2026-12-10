"""Decide when two song titles are the same song.

Same language only: "Stille Nacht" and "Silent Night" are different tracks on purpose.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

# Titles that mean the same song but don't look alike. Left side is matched
# after normalisation (lower case, no punctuation, umlauts folded).
ALIASES = {
    "let it snow let it snow let it snow": "let it snow",
    "let it snow let it snow": "let it snow",
    "its beginning to look like christmas": "its beginning to look a lot like christmas",
    "dreaming of a white christmas": "white christmas",
    "im dreaming of a white christmas": "white christmas",
    "rudolph the red nosed reindeer": "rudolph the rednosed reindeer",
    "the christmas song chestnuts roasting on an open fire": "the christmas song",
    "chestnuts roasting on an open fire": "the christmas song",
    "santa clause is coming to town": "santa claus is coming to town",
    "here comes santa clause": "here comes santa claus",
    "happy xmas war is over": "happy xmas",
    "rockin around the christmas tree": "rocking around the christmas tree",
    "joseph lieber joseph mein": "josef lieber josef mein",
    "herbei o ihr glaubgen": "herbei o ihr glaubigen",
}
THRESHOLD = 0.9


def normalize(title: str) -> str:
    t = title.lower().replace("ß", "ss").replace("’", "'")
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"\((?:live|remaster(?:ed)?|\d{4}[^)]*|feat[^)]*|official[^)]*)\)", " ", t)
    t = t.replace("'", "")
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    return t


def key(title: str) -> str:
    n = normalize(title)
    return ALIASES.get(n, n)


def same_song(a: str, b: str) -> bool:
    ka, kb = key(a), key(b)
    if ka == kb:
        return True
    if ka.replace(" ", "") == kb.replace(" ", ""):      # "boychild" / "boy child"
        return True
    return SequenceMatcher(None, ka, kb).ratio() >= THRESHOLD


def find_duplicate(title: str, known: list[tuple[str, str]]) -> str | None:
    """known: [(title, where)]. Returns `where` of the first match, else None."""
    for other, where in known:
        if same_song(title, other):
            return where
    return None
