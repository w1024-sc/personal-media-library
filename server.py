#!/usr/bin/env python3
"""Personal media library WebDAV server (stdlib only, Infuse-compatible).

Serves ./media over WebDAV: PROPFIND / GET / HEAD / OPTIONS, HTTP Range
(for seek/resume), optional Basic auth via MEDIA_USER / MEDIA_PASS env vars.
.strm files are served as-is; Infuse follows the URL inside them.
"""
import base64, html, mimetypes, os, re, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, quote

ROOT = Path(os.environ.get("MEDIA_ROOT", Path(__file__).parent / "media")).resolve()
PORT = int(os.environ.get("PORT", "8080"))
USER, PASS = os.environ.get("MEDIA_USER", ""), os.environ.get("MEDIA_PASS", "")

def dav_date(p: Path) -> str:
    from email.utils import formatdate
    return formatdate(p.stat().st_mtime, usegmt=True)

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass

    def drain_body(self):
        # Infuse sends a PROPFIND XML body; leaving it unread corrupts the
        # next request on a keep-alive connection (HTTP 400).
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        while n > 0:
            chunk = self.rfile.read(min(65536, n))
            if not chunk: break
            n -= len(chunk)

    def authed(self) -> bool:
        if not USER: return True
        h = self.headers.get("Authorization", "")
        if h.startswith("Basic "):
            try:
                u, _, pw = base64.b64decode(h[6:]).decode().partition(":")
                return u == USER and pw == PASS
            except Exception: return False
        return False

    def target(self) -> Path | None:
        rel = unquote(self.path.split("?")[0]).lstrip("/")
        p = (ROOT / rel).resolve()
        return p if str(p).startswith(str(ROOT)) else None

    def deny(self, code=401):
        body = b"Unauthorized" if code == 401 else b"Not Found"
        self.send_response(code)
        if code == 401: self.send_header("WWW-Authenticate", 'Basic realm="media"')
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.drain_body()
        self.send_response(200)
        self.send_header("DAV", "1, 2")
        self.send_header("Allow", "OPTIONS, GET, HEAD, PROPFIND")
        self.send_header("Content-Length", "0"); self.end_headers()

    def do_PROPFIND(self):
        self.drain_body()
        if not self.authed(): return self.deny()
        p = self.target()
        if p is None or not p.exists(): return self.deny(404)
        depth = self.headers.get("Depth", "1")
        items = [p]
        if p.is_dir() and depth != "0":
            items += sorted(p.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))
        out = ['<?xml version="1.0" encoding="utf-8"?>',
               '<D:multistatus xmlns:D="DAV:">']
        for it in items:
            rel = "/" + quote(str(it.relative_to(ROOT))) if it != ROOT else "/"
            if it.is_dir() and not rel.endswith("/"): rel += "/"
            out.append("<D:response><D:href>%s</D:href><D:propstat><D:prop>"
                       % html.escape(rel))
            out.append("<D:displayname>%s</D:displayname>" % html.escape(it.name or "media"))
            out.append("<D:getlastmodified>%s</D:getlastmodified>" % dav_date(it))
            if it.is_dir():
                out.append("<D:resourcetype><D:collection/></D:resourcetype>")
            else:
                out.append("<D:resourcetype/>")
                out.append("<D:getcontentlength>%d</D:getcontentlength>" % it.stat().st_size)
                out.append("<D:getcontenttype>%s</D:getcontenttype>" %
                           (mimetypes.guess_type(it.name)[0] or "application/octet-stream"))
            out.append("</D:prop><D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>")
        out.append("</D:multistatus>")
        body = "".join(out).encode()
        self.send_response(207)
        self.send_header("Content-Type", "application/xml; charset=utf-8")
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)

    def do_GET(self): self.serve(head=False)
    def do_HEAD(self): self.serve(head=True)

    def serve(self, head: bool):
        if not self.authed(): return self.deny()
        p = self.target()
        if p is None or not p.exists(): return self.deny(404)
        if p.is_dir():
            rows = "".join('<li><a href="%s">%s</a></li>' % (
                quote(c.name) + ("/" if c.is_dir() else ""), html.escape(c.name))
                for c in sorted(p.iterdir(), key=lambda x: x.name.lower()))
            body = ("<h1>Personal Media Library</h1><ul>%s</ul>" % rows).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body))); self.end_headers()
            if not head: self.wfile.write(body)
            return
        size = p.stat().st_size
        start, end = 0, size - 1
        rng = self.headers.get("Range", "")
        m = re.match(r"bytes=(\d*)-(\d*)", rng)
        partial = bool(m)
        if m:
            if m.group(1): start = int(m.group(1))
            if m.group(2): end = min(int(m.group(2)), size - 1)
            if not m.group(1) and m.group(2): start = max(0, size - int(m.group(2)))
        length = end - start + 1
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", mimetypes.guess_type(p.name)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        if partial: self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(length)); self.end_headers()
        if head: return
        with p.open("rb") as f:
            f.seek(start); remaining = length
            while remaining > 0:
                chunk = f.read(min(1 << 20, remaining))
                if not chunk: break
                self.wfile.write(chunk); remaining -= len(chunk)

def materialize_library():
    """Write .strm files from library.json (lets the repo stay 4 flat files)."""
    import json
    lib = Path(__file__).parent / "library.json"
    if not lib.exists(): return
    dest = ROOT / "Movies" / "Public Domain"
    dest.mkdir(parents=True, exist_ok=True)
    for name, url in json.loads(lib.read_text(encoding="utf-8")).items():
        f = dest / name
        f.parent.mkdir(parents=True, exist_ok=True)
        if not f.exists(): f.write_text(url + "\n", encoding="utf-8")

if __name__ == "__main__":
    ROOT.mkdir(parents=True, exist_ok=True)
    materialize_library()
    print(f"Serving {ROOT} on http://0.0.0.0:{PORT}/  (Infuse: add WebDAV share)")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
