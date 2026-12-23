"""Cached, rate-limited HTTP client (standard library only).

Every response body is stored on disk under the cache root, keyed by a hash of the
method, URL and body. A sidecar .meta.json records the URL, status and fetch time so
provenance can cite when data was retrieved. Each host gets its own minimum interval
between requests.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

USER_AGENT = "holocyte/0.1 (structural cell visualization research pipeline)"

# Minimum seconds between requests, per host. Conservative defaults.
DEFAULT_INTERVALS = {
    "rest.uniprot.org": 0.2,
    "alphafold.ebi.ac.uk": 1.0,   # file downloads return 429 when faster
    "files.rcsb.org": 0.1,
    "data.rcsb.org": 0.1,
    "search.rcsb.org": 0.3,
    "pax-db.org": 0.5,
    "opm-back.cc.lehigh.edu": 0.5,
    "api.glygen.org": 0.5,
    "reactome.org": 0.12,
}


def _gunzip(data: bytes) -> bytes:
    """Undo gzip layers, whether or not the server's headers said so (some double-encode)."""
    while data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    return data


class HttpError(RuntimeError):
    def __init__(self, url: str, status: int, msg: str = ""):
        super().__init__(f"HTTP {status} for {url} {msg}")
        self.url, self.status = url, status


class CachedClient:
    def __init__(self, cache_dir: str | Path, intervals: dict | None = None,
                 default_interval: float = 0.5, retries: int = 4, offline: bool = False):
        self.root = Path(cache_dir)
        self.root.mkdir(parents=True, exist_ok=True)
        self.intervals = dict(DEFAULT_INTERVALS, **(intervals or {}))
        self.default_interval = default_interval
        self.retries = retries
        self.offline = offline
        self._last: dict[str, float] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._glock = threading.Lock()
        self.stats = {"hits": 0, "fetches": 0, "errors": 0}
        self.last_meta: dict = {}  # meta of the most recent get (thread-unsafe; use from one thread)

    # ---- cache paths -------------------------------------------------
    def _key(self, method: str, url: str, body: bytes | None) -> Path:
        h = hashlib.sha256(f"{method} {url}".encode() + (body or b"")).hexdigest()
        host = urllib.parse.urlsplit(url).netloc.replace(":", "_")
        return self.root / host / h[:2] / h

    def meta(self, url: str, method: str = "GET", body: bytes | None = None) -> dict | None:
        p = self._key(method, url, body).with_suffix(".meta.json")
        return json.loads(p.read_text()) if p.exists() else None

    # ---- rate limit --------------------------------------------------
    def _wait(self, host: str):
        with self._glock:
            lock = self._locks.setdefault(host, threading.Lock())
        with lock:
            gap = self.intervals.get(host, self.default_interval)
            dt = time.monotonic() - self._last.get(host, 0.0)
            if dt < gap:
                time.sleep(gap - dt)
            self._last[host] = time.monotonic()

    # ---- fetch -------------------------------------------------------
    def get_bytes(self, url: str, params: dict | None = None, method: str = "GET",
                  body: bytes | None = None, headers: dict | None = None,
                  allow_404: bool = False, timeout: float = 60.0,
                  retries: int | None = None) -> bytes | None:
        if params:
            url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        path = self._key(method, url, body)
        miss = path.with_suffix(".404")
        mp = path.with_suffix(".meta.json")
        if path.exists():
            self.last_meta = json.loads(mp.read_text()) if mp.exists() else {"url": url}
            self.stats["hits"] += 1
            data = path.read_bytes()
            return _gunzip(data)
        if miss.exists():
            self.stats["hits"] += 1
            if allow_404:
                return None
            raise HttpError(url, 404, "(cached)")
        if self.offline:
            raise HttpError(url, 0, "offline mode and not cached")

        host = urllib.parse.urlsplit(url).netloc
        hdrs = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
        hdrs.update(headers or {})
        delay = 2.0
        retries = self.retries if retries is None else retries
        for attempt in range(retries + 1):
            self._wait(host)
            req = urllib.request.Request(url, data=body, method=method, headers=hdrs)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as r:
                    data = r.read()
                    data = _gunzip(data)
                    status = r.status
                    release = {k: v for k, v in r.headers.items()
                               if k.lower().startswith("x-") and "release" in k.lower()}
                break
            except urllib.error.HTTPError as e:
                if e.code == 404 or e.code == 400 and allow_404:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    miss.write_text(json.dumps({"url": url, "status": e.code,
                                                "fetched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}))
                    if allow_404:
                        return None
                    raise HttpError(url, e.code)
                if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                    ra = e.headers.get("Retry-After")
                    time.sleep(float(ra) if ra and ra.isdigit() else delay)
                    delay *= 2
                    continue
                self.stats["errors"] += 1
                raise HttpError(url, e.code)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                if attempt < retries:
                    time.sleep(delay)
                    delay *= 2
                    continue
                self.stats["errors"] += 1
                raise HttpError(url, 0, str(e))
        self.stats["fetches"] += 1
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)  # stored decompressed
        tmp.replace(path)
        self.last_meta = {
            "url": url, "method": method, "status": status, "bytes": len(data),
            "fetched": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "headers": release}
        mp.write_text(json.dumps(self.last_meta))
        return data

    def get_text(self, url: str, **kw) -> str | None:
        b = self.get_bytes(url, **kw)
        return None if b is None else b.decode("utf-8", errors="replace")

    def get_json(self, url: str, **kw):
        b = self.get_bytes(url, **kw)
        return None if b is None else json.loads(b)

    def post_json(self, url: str, payload, **kw):
        body = json.dumps(payload, sort_keys=True).encode()
        hdrs = {"Content-Type": "application/json", "Accept": "application/json"}
        return self.get_json(url, method="POST", body=body, headers=hdrs, **kw)
