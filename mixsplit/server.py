"""Local web interface (standard library only). Binds to 127.0.0.1."""
from __future__ import annotations

import json
import mimetypes
import re
import threading
import traceback
import uuid
import webbrowser
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from . import tracklist, usb, youtube
from .library import Library

WEB = Path(__file__).resolve().parent.parent / "web"
STEPS = ["download", "convert", "analyse", "split"]


class Jobs:
    def __init__(self):
        self.items: dict[str, dict] = {}
        self.lock = threading.Lock()

    def start(self, kind: str, title: str, fn) -> str:
        jid = uuid.uuid4().hex[:8]
        job = {"id": jid, "kind": kind, "title": title, "state": "running",
               "step": "", "progress": 0.0, "log": [], "result": None, "error": None}
        with self.lock:
            self.items[jid] = job

        def progress(step, p):
            job["step"] = step
            if step in STEPS:
                job["progress"] = (STEPS.index(step) + p) / len(STEPS)
            else:
                job["progress"] = p

        def log(line):
            job["log"].append(line)

        def run():
            try:
                job["result"] = fn(progress, log)
                job["state"], job["progress"] = "done", 1.0
            except Exception as e:                       # noqa: BLE001 - reported to the UI
                job["state"], job["error"] = "error", str(e)
                log(traceback.format_exc(limit=1).strip().splitlines()[-1])
        threading.Thread(target=run, daemon=True).start()
        return jid


def make_handler(lib: Library, jobs: Jobs):
    class H(BaseHTTPRequestHandler):
        server_version = "MixSplit"

        def log_message(self, *a):           # keep the terminal quiet
            pass

        # ---- plumbing --------------------------------------------------
        def _json(self, data, code=200):
            body = json.dumps(data, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def _local_host(self) -> bool:
            # refuse other host names pointing at us (DNS rebinding)
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            return host in ("127.0.0.1", "localhost")

        def _same_origin(self) -> bool:
            # only our own page may call the API (blocks other sites in the browser)
            origin = self.headers.get("Origin")
            return self._local_host() and (origin is None or origin == f"http://{self.headers.get('Host')}")

        def _file(self, path: Path):
            size = path.stat().st_size
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            start, end = 0, size - 1
            rng = re.match(r"bytes=(\d*)-(\d*)", self.headers.get("Range") or "")
            if rng and (rng.group(1) or rng.group(2)):
                if rng.group(1):
                    start = int(rng.group(1))
                    end = int(rng.group(2)) if rng.group(2) else end
                else:
                    start = size - int(rng.group(2))
                end = min(end, size - 1)
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            self.end_headers()
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 16, left))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        return
                    left -= len(chunk)

        # ---- routes ----------------------------------------------------
        def do_GET(self):
            if not self._local_host():
                return self._json({"error": "unknown host"}, 403)
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/api/library":
                return self._json({"root": str(lib.root), "albums": lib.albums()})
            if u.path == "/api/usb":
                return self._json(usb.volumes())
            if u.path.startswith("/api/jobs/"):
                job = jobs.items.get(u.path.rsplit("/", 1)[1])
                return self._json(job or {"error": "no such job"}, 200 if job else 404)
            if u.path == "/api/jobs":
                return self._json([{k: v for k, v in j.items() if k != "log"}
                                   for j in jobs.items.values()])
            if u.path == "/api/analysis":
                album = q.get("album", [""])[0]
                if lib.album(album) is None:
                    return self._json({"error": "no such album"}, 404)
                return self._json(lib.analysis(album))
            if u.path == "/api/mix":
                album = q.get("album", [""])[0]
                p = (lib.audio_dir / f"{album}.mp3").resolve()
                if lib.audio_dir.resolve() in p.parents and p.is_file():
                    return self._file(p)
                return self._json({"error": "not found"}, 404)
            if u.path == "/api/song":
                album, name = q.get("album", [""])[0], q.get("file", [""])[0]
                p = (lib.songs_dir / album / name).resolve()
                if lib.songs_dir.resolve() in p.parents and p.is_file():
                    return self._file(p)
                return self._json({"error": "not found"}, 404)
            # static files
            rel = unquote(u.path).lstrip("/") or "index.html"
            p = (WEB / rel).resolve()
            if WEB in p.parents and p.is_file():
                return self._file(p)
            self._json({"error": "not found"}, 404)

        def do_POST(self):
            if not self._same_origin():
                return self._json({"error": "cross-origin request refused"}, 403)
            u = urlparse(self.path)
            try:
                b = self._body()
                if u.path == "/api/inspect":
                    meta = youtube.info(b["url"], comments=True)
                    text, source = youtube.find_tracklist(meta)
                    return self._json({
                        "id": meta.get("id"), "title": meta.get("title"),
                        "duration": meta.get("duration"), "thumbnail": meta.get("thumbnail"),
                        "uploader": meta.get("uploader"),
                        "album": youtube.album_name(meta.get("title", "")),
                        "tracklist": text, "source": source})
                if u.path == "/api/preview":
                    album = youtube.safe_name(b.get("album") or "") or "Untitled mix"
                    overrides = {int(k): v for k, v in (b.get("overrides") or {}).items()}
                    tracks = lib.preview(b.get("tracklist", ""), b.get("duration"), album,
                                         overrides=overrides)
                    entries = tracklist.parse(b.get("tracklist", ""))
                    beyond = [e.title for e in entries
                              if b.get("duration") and e.start >= b["duration"] - 1]
                    return self._json({"album": album, "tracks": [asdict(t) for t in tracks],
                                       "beyond_end": beyond,
                                       "exists": lib.album(album) is not None})
                if u.path == "/api/add":
                    overrides = {int(k): v for k, v in (b.get("overrides") or {}).items()}
                    album = youtube.safe_name(b.get("album") or "") or "Untitled mix"
                    jid = jobs.start("add", album, lambda prog, log: lib.add(
                        b["url"], album, b["tracklist"], keep_video=b.get("keep_video", True),
                        overrides=overrides, progress=prog, log=log)["name"])
                    return self._json({"job": jid})
                if u.path == "/api/usb/copy":
                    names = b.get("albums") or [a["name"] for a in lib.albums()]
                    mount = b["mount"]
                    if mount not in [v["mount"] for v in usb.volumes()]:
                        return self._json({"error": "that stick is not connected"}, 400)

                    def copy(prog, log):
                        n = usb.copy_albums([(n, lib.songs_dir / n) for n in names], mount,
                                            lambda p, f: (prog("copy", p), log(f)))
                        log(f"Copied {n} new file(s) to {mount}")
                        return n
                    return self._json({"job": jobs.start("usb", Path(mount).name, copy)})
                if u.path == "/api/cuts":
                    log: list[str] = []
                    rec = lib.save_cuts(b["album"], b["cuts"], log=log.append)
                    return self._json({"album": rec, "log": log})
                if u.path == "/api/dupes":
                    return self._json(lib.duplicates(b["album"], b["titles"]))
                if u.path == "/api/remove":
                    lib.remove(b["album"], files=True)
                    return self._json({"ok": True})
            except KeyError as e:
                return self._json({"error": f"missing field {e}"}, 400)
            except Exception as e:                       # noqa: BLE001
                return self._json({"error": str(e)}, 500)
            self._json({"error": "not found"}, 404)
    return H


def serve(lib: Library, port: int = 8765, open_browser: bool = True) -> None:
    httpd = ThreadingHTTPServer(("127.0.0.1", port), make_handler(lib, Jobs()))
    url = f"http://127.0.0.1:{port}/"
    print(f"MixSplit running at {url}  (library: {lib.root})  — Ctrl+C to stop")
    if open_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
