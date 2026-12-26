#!/usr/bin/env python3
"""Can people find every page of the public site? Rule S3 in docs/QUALITY.md.

    python3 scripts/check_site.py                    the package in deploy/site/public, served by the real gate
    python3 scripts/check_site.py https://host       a site that is already running

Walks the sitemap and every link on those pages. Standard library only.
"""
import html.parser
import json
import os
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://holocyte.austinseamann.com"
NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9", "i": "http://www.google.com/schemas/sitemap-image/1.1"}
bad = []


class Page(html.parser.HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.h1 = self.words = 0
        self.title, self.meta, self.canon, self.links, self.ld, self.at = "", {}, [], [], [], None
        self.noalt = 0
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.at = "ld" if a.get("type") == "application/ld+json" else tag
        if tag == "h1":
            self.h1 += 1
        elif tag == "meta" and (a.get("name") or a.get("property")):
            self.meta[a.get("name") or a["property"]] = a.get("content", "")
        elif tag == "link" and a.get("rel") == "canonical":
            self.canon.append(a["href"])
        elif tag == "a" and a.get("href"):
            self.links.append(a["href"])
        elif tag == "img" and "alt" not in a:
            self.noalt += 1

    def handle_data(self, data):
        if self.at == "title":
            self.title += data
        elif self.at == "ld":
            self.ld.append(data)
        elif self.at not in ("script", "style"):
            self.words += len(data.split())

    def handle_endtag(self, tag):
        self.at = None


class Stay(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a):
        return None


OPENER = urllib.request.build_opener(Stay)


def get(url, method="GET"):
    try:
        r = OPENER.open(urllib.request.Request(url, method=method, headers={"User-Agent": "generic-client"}), timeout=60)
        return r.status, r.headers, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, b""


def check(base):
    def say(where, what):
        bad.append(f"{where}: {what}")

    def local(url):
        return base + url[len(SITE):] if url.startswith(SITE) else url

    code, _, body = get(base + "/robots.txt")
    robots = body.decode()
    if code != 200 or f"Sitemap: {SITE}/sitemap.xml" not in robots or re.search(r"^Disallow: /\s*$", robots, re.M):
        say("/robots.txt", "does not name the sitemap, or shuts search engines out")
    code, _, body = get(base + "/sitemap.xml")
    if code != 200:
        return say("/sitemap.xml", f"answers {code}")
    rows = ET.fromstring(body).findall("s:url", NS)
    listed = {r.find("s:loc", NS).text: r for r in rows}
    scenes = json.loads(get(base + "/scenes.json")[2])["scenes"]
    for want in ["/", "/cells/", "/evidence/"] + [f"/cell/{s.get('slug')}" for s in scenes] + [f"/evidence/{s['id']}.html" for s in scenes]:
        if SITE + want not in listed:
            say("/sitemap.xml", f"does not list {want}")
    seen, links, pictures = {"title": {}, "description": {}}, {}, set()
    for url, row in listed.items():
        path = url[len(SITE):]
        code, head, body = get(local(url))
        if code != 200:
            say(path, f"answers {code}")
            continue
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", row.findtext("s:lastmod", "", NS)):
            say(path, "has no date in the sitemap")
        pictures |= {x.text for x in row.findall("i:image/i:loc", NS)}
        text = body.decode()
        p = Page(text)
        if "noindex" in p.meta.get("robots", "") + (head.get("X-Robots-Tag") or ""):
            say(path, "tells search engines to stay away")
        if p.h1 != 1:
            say(path, f"has {p.h1} main headings, wanted one")
        if p.canon != [url]:
            say(path, f"gives its address as {p.canon}")
        desc = p.meta.get("description", "")
        for key, value, low, high in (("title", p.title, 25, 65), ("description", desc, 70, 230)):
            if not low <= len(value) <= high:
                say(path, f"{key} is {len(value)} characters")
            if value in seen[key]:
                say(path, f"has the same {key} as {seen[key][value]}")
            seen[key][value] = path
        if p.meta.get("og:url") != url or p.meta.get("og:title") != p.title or not p.meta.get("og:description"):
            say(path, "share tags do not match the page")
        pictures.add(p.meta.get("og:image", ""))
        if path.startswith("/cell/") and p.meta.get("og:image", "").endswith("og.png"):
            say(path, "has no share picture of its own")
        if path.startswith("/cell/") and p.words < 250:
            say(path, f"has {p.words} words")
        if p.noalt:
            say(path, f"{p.noalt} pictures have no alt text")
        if not p.ld:
            say(path, "has no structured data")
        for block in p.ld:
            try:
                json.loads(block)
            except ValueError as e:
                say(path, f"structured data does not parse: {e}")
        at = local(url)
        if '<base href="/">' in text:
            at = base + "/"
        for h in p.links:
            full = urllib.parse.urldefrag(urllib.parse.urljoin(at, h))[0]
            if full.startswith((base, SITE)):
                links.setdefault(local(full), path)
    for url, where in links.items():
        code = get(url)[0]
        if code != 200:
            say(where, f"links to {url[len(base):]}, which answers {code}")
    reached = {u[len(base):] for u in links}
    for url in listed:
        if url[len(SITE):] not in reached | {"/"}:
            say(url[len(SITE):], "is in the sitemap and no page links to it")
    for url in pictures:
        code, _, body = get(local(url)) if url else (0, None, b"")
        if code != 200:
            say(url or "a page", f"share or sitemap picture answers {code}")
    for path, to in (("/index.html", "/"), ("/evidence", "/evidence/"), ("/evidence/index.html", "/evidence/"), ("/cells", "/cells/")):
        code, head, _ = get(base + path)
        if code != 301 or urllib.parse.urlsplit(head.get("Location", "")).path != to:
            say(path, f"should lead to {to}, answers {code}")
    for path in ("/cell/no-such-cell", "/no-such-page"):
        if get(base + path)[0] != 404:
            say(path, "should not be found")
    return len(listed), len(links), len(pictures)


def main():
    if len(sys.argv) > 1:
        n = check(sys.argv[1].rstrip("/"))
    else:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ | {"HOLOCYTE_OPEN": "1", "HOLOCYTE_SECRET": secrets.token_urlsafe(48), "PORT": str(port), "SITE_URL": SITE,
                                "PUBLIC_DIR": str(ROOT / "deploy/site/public"), "REQUESTS_FILE": tmp + "/r.jsonl", "STATS_FILE": tmp + "/s.jsonl"}
            gate = subprocess.Popen([sys.executable, str(ROOT / "deploy/site/gate.py")], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                for _ in range(50):
                    try:
                        if get(f"http://127.0.0.1:{port}/healthz")[0] == 200:
                            break
                    except OSError:
                        time.sleep(.1)
                n = check(f"http://127.0.0.1:{port}")
            finally:
                gate.terminate()
                gate.wait()
    for x in bad:
        print("  FAIL", x)
    print("docs/QUALITY.md S3: " + (f"{len(bad)} failures" if bad else f"{n[0]} pages, {n[1]} links and {n[2]} pictures, all in order"))
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
