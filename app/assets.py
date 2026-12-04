"""Static files with content-hashed names, so browsers can cache them for a year and never revalidate.

/static/app.js is served as /static/app.3f2a9c1e0b.js with `Cache-Control: public, max-age=31536000, immutable`.
index.html (and styles.css, for the font URLs) are rewritten to the hashed names. index.html itself is `no-cache`
with an ETag, so a reload costs one 304 and a changed file is picked up at once. Files are rebuilt when their
modification time changes, so editing CSS needs no restart. Compression is done by GZipMiddleware in main.py.
"""
from __future__ import annotations

import hashlib
import mimetypes
import re
import threading
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static"
IMMUTABLE = "public, max-age=31536000, immutable"
TYPES = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
         ".woff2": "font/woff2", ".html": "text/html; charset=utf-8", ".txt": "text/plain; charset=utf-8"}


class Assets:
    def __init__(self, root: Path = STATIC):
        self.root = root
        self.lock = threading.Lock()
        self.stamp = None
        self.by_hashed: dict[str, tuple[bytes, str]] = {}
        self.url_of: dict[str, str] = {}
        self.index: bytes = b""
        self.index_etag = ""

    def _stamp(self):
        return tuple((p.name, p.stat().st_mtime_ns) for p in sorted(self.root.rglob("*")) if p.is_file())

    def refresh(self):
        stamp = self._stamp()
        if stamp == self.stamp:
            return
        with self.lock:
            files = {"/static/" + p.relative_to(self.root).as_posix(): p
                     for p in self.root.rglob("*") if p.is_file() and p.name != "index.html"}
            by_hashed, url_of = {}, {}
            # fonts and images first, then CSS (which names the fonts), then JS
            order = sorted(files, key=lambda u: (u.endswith(".css"), u.endswith(".js")))
            for url in order:
                data = files[url].read_bytes()
                if url.endswith(".css"):
                    data = self._rewrite(data.decode("utf-8"), url_of).encode("utf-8")
                h = hashlib.sha256(data).hexdigest()[:10]
                stem, dot, ext = url.rpartition(".")
                hashed = f"{stem}.{h}.{ext}" if dot else f"{url}.{h}"
                url_of[url] = hashed
                by_hashed[hashed] = (data, TYPES.get("." + ext, mimetypes.guess_type(url)[0] or "application/octet-stream"))
            index = self._rewrite((self.root / "index.html").read_text(encoding="utf-8"), url_of).encode("utf-8")
            self.by_hashed, self.url_of, self.index = by_hashed, url_of, index
            self.index_etag = 'W/"' + hashlib.sha256(index).hexdigest()[:16] + '"'
            self.stamp = stamp

    @staticmethod
    def _rewrite(text: str, url_of: dict[str, str]) -> str:
        return re.sub(r"/static/[\w./-]+", lambda m: url_of.get(m.group(0), m.group(0)), text)

    def lookup(self, path: str) -> tuple[bytes, str] | None:
        self.refresh()
        return self.by_hashed.get(path)


assets = Assets()
