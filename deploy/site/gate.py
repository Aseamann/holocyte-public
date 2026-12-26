"""Holocyte public site: a password gate in front of the static viewer (Python stdlib only).

- GET /            landing page with a password form, or the viewer once signed in
- POST /login      checks the password (scrypt hash, constant-time compare)
- GET /logout      clears the session
- everything else  static files from PUBLIC_DIR, only with a valid session cookie

Brute-force protection (a shared password is weak, so the limits do the work):
- per client IP: 5 failures per 15 minutes, then a lockout that doubles each time (15 min .. 24 h)
- global: more than GLOBAL_FAILS_PER_HOUR failures from all IPs together locks every login attempt
  for the rest of the hour (stops distributed guessing)
- every failure waits 1 s before answering; scrypt makes each guess costly too
Client IPs come from a header set by the reverse proxy (TRUSTED_IP_HEADER) when one is configured.

Set HOLOCYTE_OPEN=1 to drop the gate and serve the viewer to everyone. The suggestion inbox stays
rate limited either way (6 per IP per hour, 300 a day, plus a honeypot field).

Environment:
  HOLOCYTE_OPEN           1 to serve with no password at all (no hash needed)
  HOLOCYTE_PASSWORD_HASH  scrypt:N:r:p:salt_hex:hash_hex   (make one: python3 gate.py hash)
  HOLOCYTE_SECRET         random string for signing session cookies (python3 gate.py secret)
  PUBLIC_DIR              folder with index.html, viewer.js, scene/ (default ./public)
  PORT                    default 8790
  TRUSTED_IP_HEADER       e.g. CF-Connecting-IP or X-Forwarded-For (leave empty without a proxy)
  SESSION_DAYS            default 30
  GLOBAL_FAILS_PER_HOUR   default 60
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import mimetypes
import os
import re
import secrets
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from board import Board  # noqa: E402

PUBLIC = Path(os.environ.get("PUBLIC_DIR", Path(__file__).with_name("public"))).resolve()
PORT = int(os.environ.get("PORT", "8790"))
IP_HEADER = os.environ.get("TRUSTED_IP_HEADER", "").strip()
SESSION_DAYS = float(os.environ.get("SESSION_DAYS", "30"))
GLOBAL_LIMIT = int(os.environ.get("GLOBAL_FAILS_PER_HOUR", "60"))
PER_IP_FAILS, PER_IP_WINDOW = 5, 15 * 60
LOCK_MIN, LOCK_MAX = 15 * 60, 24 * 3600
COOKIE = "holocyte_session"
# Open mode serves everything without a password. The rate limits on the suggestion
# inbox still apply, since they are what stops spam rather than the gate.
OPEN = os.environ.get("HOLOCYTE_OPEN", "").strip().lower() in ("1", "true", "yes", "on")

mimetypes.add_type("application/octet-stream", ".bin")
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("image/webp", ".webp")   # not in the standard table before Python 3.13


# ---------------------------------------------------------------- password and sessions
def make_hash(password: str, n: int = 2 ** 15, r: int = 8, p: int = 1) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=2 ** 26, dklen=32)
    return f"scrypt:{n}:{r}:{p}:{salt.hex()}:{h.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, want = stored.replace("$", ":").split(":")
        got = hashlib.scrypt(password.encode()[:256], salt=bytes.fromhex(salt), n=int(n), r=int(r),
                             p=int(p), maxmem=2 ** 26, dklen=32)
        return hmac.compare_digest(got.hex(), want)
    except Exception:
        return False


def _secret() -> bytes:
    s = os.environ.get("HOLOCYTE_SECRET", "")
    if len(s) < 32:
        sys.exit("HOLOCYTE_SECRET must be at least 32 characters (python3 gate.py secret)")
    return s.encode()


def make_session() -> str:
    exp = int(time.time() + SESSION_DAYS * 86400)
    nonce = secrets.token_hex(8)
    msg = f"{exp}.{nonce}"
    sig = hmac.new(_secret(), msg.encode(), hashlib.sha256).hexdigest()
    return f"{msg}.{sig}"


def valid_session(token: str | None) -> bool:
    if not token or token.count(".") != 2:
        return False
    exp, nonce, sig = token.split(".")
    want = hmac.new(_secret(), f"{exp}.{nonce}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, want) and exp.isdigit() and int(exp) > time.time()


# ---------------------------------------------------------------- rate limiting
class Limiter:
    def __init__(self):
        self.lock = threading.Lock()
        self.fails: dict[str, list[float]] = {}    # ip -> failure times in window
        self.locked: dict[str, tuple[float, int]] = {}  # ip -> (until, strikes)
        self.global_fails: list[float] = []

    def blocked(self, ip: str) -> float:
        """Seconds until this IP may try again (0 = allowed)."""
        now = time.time()
        with self.lock:
            self.global_fails = [t for t in self.global_fails if now - t < 3600]
            if len(self.global_fails) >= GLOBAL_LIMIT:
                return 3600 - (now - self.global_fails[0])
            until, _ = self.locked.get(ip, (0, 0))
            return max(0.0, until - now)

    def fail(self, ip: str):
        now = time.time()
        with self.lock:
            self.global_fails.append(now)
            lst = [t for t in self.fails.get(ip, []) if now - t < PER_IP_WINDOW] + [now]
            self.fails[ip] = lst
            if len(lst) >= PER_IP_FAILS:
                _, strikes = self.locked.get(ip, (0, 0))
                dur = min(LOCK_MAX, LOCK_MIN * 2 ** strikes)
                self.locked[ip] = (now + dur, strikes + 1)
                self.fails[ip] = []
            if len(self.fails) > 10000:  # bound memory
                self.fails = {k: v for k, v in self.fails.items() if v and now - v[-1] < PER_IP_WINDOW}

    def success(self, ip: str):
        with self.lock:
            self.fails.pop(ip, None)


LIMITER = Limiter()

LANDING = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta name="robots" content="noindex">
<title>Holocyte</title><link rel="icon" href="/favicon.svg">
<style>
:root{color-scheme:dark}*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#070b16;color:#e8ecf6;
 font:16px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;padding:24px}
main{width:min(420px,100%);text-align:center}
img{width:96px;height:96px}
h1{font:700 40px/1.05 system-ui,sans-serif;margin:14px 0 6px}
p{color:#9aa6c0;margin:0 0 22px}
form{display:flex;gap:8px}
input{flex:1;min-width:0;font-size:16px;padding:12px 14px;border-radius:10px;border:1px solid #2a3557;background:#0d1324;color:#e8ecf6}
button{font-size:16px;font-weight:600;padding:0 18px;border:0;border-radius:10px;background:#f2c94c;color:#111;min-height:46px;cursor:pointer}
input:focus,button:focus{outline:2px solid #f2c94c;outline-offset:2px}
.msg{min-height:24px;margin-top:12px;color:#ff8f7a}
small{display:block;margin-top:28px;color:#6f7b98}
small a{color:inherit}
</style></head><body><main>
<img src="/favicon.svg" alt="">
<h1>Holocyte</h1>
<p>A whole cell, molecule by molecule. Private preview: enter the password you were given.</p>
<form method="post" action="/login"><input type="password" name="password" autocomplete="current-password"
 placeholder="Password" aria-label="Password" required autofocus><button type="submit">Enter</button></form>
<div class="msg" role="alert">{msg}</div>
<small>Illustration style inspired by David S. Goodsell's molecular paintings.
Built on open data from the PDB, AlphaFold DB, UniProt and PaxDb.</small>
</main></body></html>"""

PUBLIC_ASSETS = {"/favicon.svg"}  # served before sign-in (the landing page uses it)


# ---------------------------------------------------------------- requests ("suggest a cell")
REQ_KINDS = {"organism", "cell type", "tissue", "structure", "feature", "other"}
REQ_LOG: dict[str, list] = {}


def store_request(path, ip: str, raw: bytes, board=None):
    """Validate one suggestion and append it to a JSONL file. Returns (status, message)."""
    now = time.time()
    hits = [t for t in REQ_LOG.get(ip, []) if now - t < 3600]
    day = sum(1 for v in REQ_LOG.values() for t in v if now - t < 86400)
    if len(hits) >= 6 or day >= 300:
        return 429, "Thanks! That is plenty for now; try again later."
    try:
        d = json.loads(raw.decode("utf-8"))
        assert isinstance(d, dict)
    except Exception:
        return 400, "Could not read the request."
    if d.get("website"):  # honeypot field, invisible to people
        return 200, "Thanks!"
    kind = str(d.get("kind", "other")).strip().lower()
    name = " ".join(str(d.get("name", "")).split())[:120]
    if kind not in REQ_KINDS or len(name) < 2:
        return 400, "Please name what you would like to see."
    rec = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)), "kind": kind, "name": name,
           "details": str(d.get("details", ""))[:2000], "use": str(d.get("use", ""))[:600],
           "contact": str(d.get("contact", ""))[:200], "scene": str(d.get("scene", ""))[:80],
           "viewer": str(d.get("viewer", ""))[:20], **({"by": board.key(ip)} if board else {})}
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and path.stat().st_size > 5_000_000:
        return 507, "The suggestion box is full; please tell Austin directly."
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    REQ_LOG.setdefault(ip, []).append(now)
    return 200, board.said(name, kind) if board else "Thanks! Your suggestion was saved."

# ---------------------------------------------------------------- indexable pages
# Each scene gets a real URL a crawler can follow, with its own title, description, canonical link,
# picture and visible text. The viewer is still one page; these pages serve the same HTML with the
# scene preselected, a <base> so relative assets still resolve, and the SEO block rewritten.
# All of the text is in pages.json, written by scripts/build_pages.py from config/pages/.
SITE_URL = os.environ.get("SITE_URL", "https://holocyte.austinseamann.com")
try:
    PAGES = json.loads((PUBLIC / "pages.json").read_text(encoding="utf-8"))
except (OSError, ValueError):       # the gate alone, without a packaged site
    PAGES = {"home": None, "cells": [], "sitemap": []}
CELL_BY_SLUG = {c["slug"]: c for c in PAGES["cells"]}
# One address for each page. The others lead to it, so links are not split between two.
MOVED = {"/index.html": "/", "/cells": "/cells/", "/cells/index.html": "/cells/",
         "/evidence": "/evidence/", "/evidence/index.html": "/evidence/", "/cell": "/cells/", "/cell/": "/cells/"}
AUTHOR = {"@type": "Person", "name": "Austin Seamann", "url": "https://www.austinseamann.com"}
SITE_NODE = {"@type": "WebSite", "@id": SITE_URL + "/#site", "name": "Holocyte", "url": SITE_URL + "/"}
ABOUT_SLOT = '<details id="aboutCell" hidden><summary>About this cell</summary><div id="aboutCellText"></div></details>'
BRAND = '<h1 class="brand">Holocyte</h1>'


def cell_nav(current: str = "") -> str:
    """Ordinary links between the cell pages, so they are reachable without running JavaScript."""
    items = "".join(
        f'<li><a href="/cell/{c["slug"]}">{html.escape(c["name"])}</a></li>'
        for c in PAGES["cells"] if c["slug"] != current)
    title = "Other cells" if current else "The cells"
    return (f'<nav class="cell-nav"><h2>{title}</h2><ul>{items}</ul>'
            '<p><a href="/cells/">All cells with pictures</a> · <a href="/evidence/">The data behind them</a></p></nav>')


def _esc(s: str) -> str:
    return html.escape(s, quote=True)


def seo_block(title: str, desc: str, url: str, image: str, alt: str, graph: list) -> str:
    return (
        f"<title>{_esc(title)}</title>\n"
        f'<meta name="description" content="{_esc(desc)}">\n'
        f'<link rel="canonical" href="{url}">\n'
        '<meta name="robots" content="max-image-preview:large">\n'
        '<meta property="og:site_name" content="Holocyte">\n'
        f'<meta property="og:title" content="{_esc(title)}">\n'
        f'<meta property="og:description" content="{_esc(desc)}">\n'
        f'<meta property="og:url" content="{url}">\n'
        '<meta property="og:type" content="website">\n'
        f'<meta property="og:image" content="{SITE_URL}{image}">\n'
        '<meta property="og:image:width" content="1200">\n'
        '<meta property="og:image:height" content="630">\n'
        f'<meta property="og:image:alt" content="{_esc(alt)}">\n'
        '<meta name="twitter:card" content="summary_large_image">\n'
        '<script type="application/ld+json">'
        + json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False).replace("</", "<\\/")
        + "</script>"
    )


def viewer_page(head: str, about: str) -> str | None:
    """The viewer's HTML with another head and a filled About panel. The panel is shown to everyone."""
    try:
        page = (PUBLIC / "index.html").read_text(encoding="utf-8")
    except OSError:
        return None
    start, end = page.find("<!--SEO-->"), page.find("<!--/SEO-->")
    if start < 0 or end < 0 or ABOUT_SLOT not in page:
        return None
    page = page[:start] + '<base href="/">\n' + head + page[end + len("<!--/SEO-->"):]
    return page.replace(ABOUT_SLOT, about, 1)


def scene_page(slug: str) -> bytes | None:
    """The viewer, with one scene preselected and its own head tags and description."""
    c = CELL_BY_SLUG.get(slug)
    if not c:
        return None
    url, card = f"{SITE_URL}/cell/{slug}", f"/cards/{c['scene']}.jpg"
    graph = [
        {"@type": ["WebPage", "LearningResource"], "@id": url, "url": url, "name": c["title"], "description": c["desc"],
         "isPartOf": SITE_NODE, "author": AUTHOR, "inLanguage": "en", "isAccessibleForFree": True,
         "learningResourceType": "Interactive 3D model",
         "about": {"@type": "Thing", "name": c["name"], "sameAs": c["same"]},
         "primaryImageOfPage": {"@type": "ImageObject", "url": SITE_URL + card, "width": 1200, "height": 630}},
        {"@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Holocyte", "item": SITE_URL + "/"},
            {"@type": "ListItem", "position": 2, "name": "Cells", "item": SITE_URL + "/cells/"},
            {"@type": "ListItem", "position": 3, "name": c["name"], "item": url}]}]
    head = (seo_block(c["title"], c["desc"], url, card, f"{c['full']} in 3D", graph)
            + f'\n<script>window.HOLOCYTE_SCENE={json.dumps(c["scene"])};</script>')
    data = (f'<p><a href="/evidence/{c["scene"]}.html">{html.escape(c["full"])}: real microscopy beside this model</a></p>'
            if (PUBLIC / f'evidence/{c["scene"]}.html').is_file() else "")
    page = viewer_page(head, '<details id="aboutCell"><summary>About this cell</summary><div id="aboutCellText">'
                       f'<h1>{html.escape(c["full"])} in 3D</h1>{c["body"]}{data}{cell_nav(slug)}</div></details>')
    # One heading for the page: the cell. The name of the site above it is then a plain line.
    return page and page.replace(BRAND, '<p class="brand">Holocyte</p>', 1).encode("utf-8")


def home_page() -> bytes | None:
    """The landing page, with the same visible description and links the cell pages carry."""
    h = PAGES["home"]
    if not h:
        return None
    url = SITE_URL + "/"
    graph = [SITE_NODE | {"description": h["desc"], "author": AUTHOR, "inLanguage": "en"},
             {"@type": "SoftwareApplication", "name": "Holocyte", "url": url, "description": h["desc"],
              "applicationCategory": "EducationalApplication", "operatingSystem": "Web browser",
              "image": SITE_URL + "/og.png", "author": AUTHOR,
              "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}}]
    page = viewer_page(seo_block(h["title"], h["desc"], url, "/og.png", "A whole bacterial cell in 3D, cut open", graph),
                       '<details id="aboutCell"><summary>About Holocyte</summary>'
                       f'<div id="aboutCellText">{h["body"]}{cell_nav()}</div></details>')
    return page and page.encode("utf-8")


def robots_txt() -> bytes:
    return (f"User-agent: *\nAllow: /\nDisallow: /api/\n\nSitemap: {SITE_URL}/sitemap.xml\n").encode()


def sitemap_xml() -> bytes:
    """Every page with the day its content last changed and its pictures (written by scripts/build_pages.py)."""
    body = "".join(
        f"  <url><loc>{SITE_URL}{_esc(u['path'])}</loc><lastmod>{u['date']}</lastmod>"
        + "".join(f"<image:image><image:loc>{SITE_URL}{_esc(i)}</image:loc></image:image>" for i in u["images"])
        + "</url>\n" for u in PAGES["sitemap"])
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
            'xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">\n'
            f"{body}</urlset>\n").encode()


# ---------------------------------------------------------------- visit tracking
# Cookieless and IP-free. A visitor is counted as a salted hash of address and user agent;
# the salt is random per process and rotates daily, so yesterday's hashes cannot be matched
# to today's and nothing here identifies a person. Raw addresses are never written.
STATS_FILE = os.environ.get("STATS_FILE", "/data/analytics.jsonl")
# Googlebot and Bingbot render JavaScript, so once the site is indexed they would fire the same
# beacons a person does and inflate every number. Count them separately instead.
BOT_RE = re.compile(r"bot|crawl|spider|slurp|googlebot|bingbot|duckduckbot|yandexbot|"
                    r"baiduspider|facebookexternalhit|twitterbot|slackbot|linkedinbot", re.I)
STATS_EVENTS = {"view", "scene", "panel", "tour", "compartment", "pathway", "animate", "suggest"}
STATS_LOCK = threading.Lock()
STATS = {"salt": secrets.token_bytes(16), "day": "", "seen": set(),
         "events": {}, "scenes": {}, "visits": 0, "bots": 0, "started": time.time()}


def _stats_day(now: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(now))


def visitor_key(ip: str, ua: str, now: float) -> str:
    day = _stats_day(now)
    if STATS["day"] != day:  # new UTC day: fresh salt, so hashes never span days
        STATS.update(day=day, salt=secrets.token_bytes(16), seen=set())
    return hashlib.sha256(STATS["salt"] + f"{ip}|{ua}".encode()).hexdigest()[:16]


def record_hit(ip: str, ua: str, raw: bytes):
    """Count one event. Returns (status, message). Unknown events are dropped, not stored."""
    now = time.time()
    try:
        d = json.loads(raw.decode("utf-8"))
        assert isinstance(d, dict)
    except Exception:
        return 400, "bad"
    event = str(d.get("event", "")).strip().lower()[:20]
    if event not in STATS_EVENTS:
        return 400, "bad"
    if BOT_RE.search(ua or ""):
        with STATS_LOCK:
            STATS["bots"] += 1
        return 204, ""   # counted as a bot, kept out of visitors, events, scenes and the log
    scene = " ".join(str(d.get("scene", "")).split())[:40]
    detail = " ".join(str(d.get("detail", "")).split())[:60]
    with STATS_LOCK:
        key = visitor_key(ip, ua, now)
        fresh = key not in STATS["seen"]
        if fresh:
            STATS["seen"].add(key)
            STATS["visits"] += 1
        STATS["events"][event] = STATS["events"].get(event, 0) + 1
        if scene:
            STATS["scenes"][scene] = STATS["scenes"].get(scene, 0) + 1
        rec = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)), "event": event,
               "scene": scene, "detail": detail, "visitor": key, "new": fresh}
        try:
            f = Path(STATS_FILE)
            f.parent.mkdir(parents=True, exist_ok=True)
            if not f.exists() or f.stat().st_size < 50_000_000:
                with f.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(rec) + "\n")
        except OSError:
            pass  # counters still serve /metrics even if the disk is full
    return 204, ""


def metrics_text() -> bytes:
    """Prometheus exposition. Scraped over the tailnet; SWAG blocks this path publicly."""
    with STATS_LOCK:
        out = [
            "# HELP holocyte_visitors_today Distinct visitors seen today (salted hash, resets daily).",
            "# TYPE holocyte_visitors_today gauge",
            f"holocyte_visitors_today {STATS['visits']}",
            "# HELP holocyte_bot_hits_total Beacons from crawlers, excluded from every count above.",
            "# TYPE holocyte_bot_hits_total counter",
            f"holocyte_bot_hits_total {STATS['bots']}",
            "# HELP holocyte_uptime_seconds Seconds since this gate started.",
            "# TYPE holocyte_uptime_seconds gauge",
            f"holocyte_uptime_seconds {int(time.time() - STATS['started'])}",
            "# HELP holocyte_events_total Interactions by kind since start.",
            "# TYPE holocyte_events_total counter",
        ]
        for k, v in sorted(STATS["events"].items()):
            out.append(f'holocyte_events_total{{event="{k}"}} {v}')
        out.append("# HELP holocyte_scene_views_total Scene opens since start.")
        out.append("# TYPE holocyte_scene_views_total counter")
        for k, v in sorted(STATS["scenes"].items()):
            safe = k.replace('"', "")
            out.append(f'holocyte_scene_views_total{{scene="{safe}"}} {v}')
    out += BOARD.metrics()
    return ("\n".join(out) + "\n").encode()


REQUESTS_FILE = os.environ.get("REQUESTS_FILE", "/data/requests.jsonl")
BOARD = Board(Path(REQUESTS_FILE).parent, PUBLIC / "scenes.json")


class Handler(BaseHTTPRequestHandler):
    server_version = "holocyte"
    sys_version = ""

    def client_ip(self) -> str:
        if IP_HEADER:
            v = self.headers.get(IP_HEADER, "")
            if v:
                return v.split(",")[0].strip()[:64]
        return self.client_address[0]

    def cookie(self) -> str | None:
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE:
                return v
        return None

    def send(self, code: int, body: bytes, ctype: str = "text/html; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        if urllib.parse.urlsplit(self.path).path.startswith(("/api/", "/login", "/logout", "/metrics")):
            self.send_header("X-Robots-Tag", "noindex, nofollow")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def landing(self, msg: str = "", code: int = 200):
        self.send(code, LANDING.replace("{msg}", html.escape(msg)).encode(),
                  extra={"Cache-Control": "no-store"})

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == "/logout":
            return self.send(303, b"", extra={"Location": "/", "Set-Cookie":
                             f"{COOKIE}=; Max-Age=0; Path=/; HttpOnly; Secure; SameSite=Lax"})
        if path == "/healthz":
            return self.send(200, b"ok", "text/plain")
        if path == "/robots.txt":
            return self.send(200, robots_txt(), "text/plain; charset=utf-8")
        if path == "/sitemap.xml":
            return self.send(200, sitemap_xml(), "application/xml; charset=utf-8")
        to = MOVED.get(path) or (path.rstrip("/") if path.startswith("/cell/") and path.endswith("/") else None)
        if to:
            return self.send(301, b"", extra={"Location": to})
        if path.startswith("/cell/"):
            body = scene_page(path[len("/cell/"):])
            if body is None:
                return self.send(404, b"not found", "text/plain")
            return self.send(200, body)
        if path == "/metrics":  # SWAG blocks this from the internet; scraped over the tailnet
            return self.send(200, metrics_text(), "text/plain; version=0.0.4")
        if not OPEN and path not in PUBLIC_ASSETS and not valid_session(self.cookie()):
            return self.landing()
        if path == "/api/board":    # cells people want next, with how many are behind each
            return self.send(200, json.dumps(BOARD.public(self.client_ip())).encode(), "application/json",
                             extra={"Cache-Control": "no-store"})
        if path == "/":
            body = home_page()
            if body is not None:
                return self.send(200, body)
        self.static(path)

    def static(self, path: str):
        rel = urllib.parse.unquote(path).lstrip("/") or "index.html"
        f = (PUBLIC / rel).resolve()
        if PUBLIC not in f.parents and f != PUBLIC:
            return self.send(404, b"not found", "text/plain")
        if f.is_dir():
            f = f / "index.html"
        if not f.is_file():
            return self.send(404, b"not found", "text/plain")
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        st = f.stat()
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        # always revalidate (cheap with the ETag) so friends see a new build as soon as it is deployed
        hdr = {"Cache-Control": "private, no-cache", "ETag": etag}
        if self.headers.get("If-None-Match") == etag:
            return self.send(304, b"", ctype, extra=hdr)
        # one protein's backbone or residue model is a small slice of a large file
        hdr["Accept-Ranges"] = "bytes"
        part = re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range") or "")
        if part and int(part[1]) <= int(part[2]) and int(part[1]) < st.st_size:
            a, b = int(part[1]), min(int(part[2]), st.st_size - 1)
            with f.open("rb") as fh:
                fh.seek(a)
                body = fh.read(b - a + 1)
            return self.send(206, body, ctype, extra={**hdr, "Content-Range": f"bytes {a}-{b}/{st.st_size}"})
        self.send(200, f.read_bytes(), ctype, extra=hdr)

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/hit":  # visit tracking: no body stored beyond the allowlisted fields
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, b"", "text/plain")
            n = min(int(self.headers.get("Content-Length") or 0), 1024)
            code, _ = record_hit(self.client_ip(), self.headers.get("User-Agent", "")[:200], self.rfile.read(n))
            return self.send(code, b"", "text/plain")
        if path == "/api/requests":  # signed-in visitors only; JSON body (cross-site forms cannot send it)
            if not OPEN and not valid_session(self.cookie()):
                return self.send(401, b'{"message": "Please sign in again."}', "application/json")
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, b'{"message": "JSON only."}', "application/json")
            n = min(int(self.headers.get("Content-Length") or 0), 8192)
            ip = self.client_ip()
            code, msg = store_request(REQUESTS_FILE, ip, self.rfile.read(n), BOARD)
            return self.send(code, json.dumps({"message": msg, **BOARD.public(ip)}).encode(), "application/json")
        if path == "/api/back":     # one voice per visitor and cell, taken back with on: false
            if not OPEN and not valid_session(self.cookie()):
                return self.send(401, b'{"message": "Please sign in again."}', "application/json")
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self.send(415, b'{"message": "JSON only."}', "application/json")
            n = min(int(self.headers.get("Content-Length") or 0), 512)
            code, out = BOARD.back(self.client_ip(), self.rfile.read(n))
            return self.send(code, json.dumps(out).encode(), "application/json")
        if path != "/login":
            return self.send(404, b"not found", "text/plain")
        ip = self.client_ip()
        wait = LIMITER.blocked(ip)
        if wait > 0:
            mins = max(1, int(wait // 60))
            return self.landing(f"Too many attempts. Try again in about {mins} minute{'s' if mins > 1 else ''}.", 429)
        n = min(int(self.headers.get("Content-Length") or 0), 4096)
        form = urllib.parse.parse_qs(self.rfile.read(n).decode(errors="replace"))
        pw = (form.get("password") or [""])[0]
        if check_password(pw, os.environ.get("HOLOCYTE_PASSWORD_HASH", "")):
            LIMITER.success(ip)
            return self.send(303, b"", extra={"Location": "/", "Cache-Control": "no-store", "Set-Cookie":
                             f"{COOKIE}={make_session()}; Max-Age={int(SESSION_DAYS * 86400)}; Path=/; "
                             "HttpOnly; Secure; SameSite=Lax"})
        LIMITER.fail(ip)
        time.sleep(1.0)
        self.log_message("failed login from %s", ip)
        return self.landing("That password didn't work.", 401)

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), fmt % args))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "hash":
        pw = sys.stdin.readline().rstrip("\n") if not sys.stdin.isatty() else __import__("getpass").getpass("Password: ")
        print(make_hash(pw))
        return
    if len(sys.argv) > 1 and sys.argv[1] == "secret":
        print(secrets.token_urlsafe(48))
        return
    if not OPEN and not os.environ.get("HOLOCYTE_PASSWORD_HASH", "").startswith("scrypt:"):
        sys.exit("Set HOLOCYTE_PASSWORD_HASH (python3 gate.py hash), or HOLOCYTE_OPEN=1 to serve openly")
    _secret()
    if not (PUBLIC / "index.html").exists():
        sys.exit(f"No index.html in {PUBLIC}")
    print(f"Holocyte gate on :{PORT}, serving {PUBLIC}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
