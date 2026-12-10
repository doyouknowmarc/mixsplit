"""Command line: python3 -m mixsplit {serve,add,list,usb}."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import audio, usb, youtube
from .library import DEFAULT_ROOT, Library


def _bar(step: str, p: float) -> None:
    sys.stderr.write(f"\r  {step:<9} {'#' * int(p * 30):<30} {p:4.0%}")
    if p >= 1:
        sys.stderr.write("\n")


def cmd_add(a, lib: Library) -> None:
    meta = youtube.info(a.url, comments=not a.tracklist)
    if a.tracklist:
        text = sys.stdin.read() if a.tracklist == "-" else Path(a.tracklist).read_text()
        source = a.tracklist
    else:
        text, source = youtube.find_tracklist(meta)
    if not text:
        sys.exit("No tracklist found (no chapters, none in the description or top comments). "
                 "Pass one with --tracklist FILE.")
    album = a.album or youtube.album_name(meta.get("title", ""))
    print(f"“{meta.get('title')}” → album “{album}”, tracklist from {source}")
    lib.add(a.url, album, text, keep_video=not a.no_video, meta=meta, progress=_bar)
    if a.usb:
        n = usb.copy_albums([(album, lib.songs_dir / album)], a.usb)
        print(f"Copied {n} new file(s) to {a.usb}")


def cmd_list(a, lib: Library) -> None:
    for al in lib.albums():
        kept = [t for t in al["tracks"] if t["include"]]
        print(f"{al['name']}  ({len(kept)} songs, {len(al['tracks']) - len(kept)} duplicates left out)")
        if a.verbose:
            for t in al["tracks"]:
                mark = " " if t["include"] else "×"
                dup = f"   = {t['duplicate_of']}" if t["duplicate_of"] and not t["include"] else ""
                print(f"   {mark} {audio.fmt(t['start']):>7}  {t['title']}{dup}")


def cmd_usb(a, lib: Library) -> None:
    vols = usb.volumes()
    if not a.mount:
        for v in vols:
            ok = "Windows OK" if v["windows_ok"] else "NOT readable on Windows"
            print(f"{v['mount']}  {v['filesystem']}  {v['free'] / 1e9:.1f} GB free  ({ok})")
        return
    names = a.albums or [al["name"] for al in lib.albums()]
    n = usb.copy_albums([(n, lib.songs_dir / n) for n in names], a.mount,
                        lambda p, f: _bar("copy", p))
    print(f"Copied {n} new file(s) to {a.mount}")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="mixsplit", description=__doc__)
    p.add_argument("--library", default=str(DEFAULT_ROOT), help="library folder (default %(default)s)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="start the web interface")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--no-browser", action="store_true")

    s = sub.add_parser("add", help="download a mix and split it into songs")
    s.add_argument("url")
    s.add_argument("--album", help="folder name (default: cleaned-up video title)")
    s.add_argument("--tracklist", help="file with 'm:ss Title' lines, or - for stdin "
                   "(default: chapters, description, or a top comment)")
    s.add_argument("--no-video", action="store_true", help="delete the MP4 after converting")
    s.add_argument("--usb", metavar="MOUNT", help="copy the songs to this stick afterwards")

    s = sub.add_parser("list", help="show the library")
    s.add_argument("-v", "--verbose", action="store_true")

    s = sub.add_parser("usb", help="list sticks, or copy albums to one")
    s.add_argument("mount", nargs="?")
    s.add_argument("albums", nargs="*")

    a = p.parse_args(argv)
    lib = Library(Path(a.library))
    if a.cmd == "serve":
        from .server import serve
        serve(lib, a.port, open_browser=not a.no_browser)
    else:
        {"add": cmd_add, "list": cmd_list, "usb": cmd_usb}[a.cmd](a, lib)
