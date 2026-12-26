#!/usr/bin/env python3
"""Build the evidence page of every cell: the real data beside the model, and what is not measured.

    python3 scripts/build_evidence.py                      viewer/evidence/<cell>.html and index.html
    python3 scripts/build_evidence.py --check              say what is missing or out of date, write nothing
    python3 scripts/build_evidence.py --public OUT         only cells approved for the public site, into OUT/evidence

A page is written in config/evidence/<cell>.toml. Its pictures are in viewer/evidence/<cell>/, made by
scripts/evidence_scans.py (the real scan) and scripts/evidence_views.py (the model at the same width).
See docs/EVIDENCE.md. Python standard library only.
"""
import argparse
import html
import json
import re
import shutil
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG, OUT = ROOT / "config/evidence", ROOT / "viewer/evidence"
SITE = "https://holocyte.austinseamann.com"

CSS = """
:root { color-scheme:dark; --ink:#eef2fb; --dim:#a7b1c4; --line:rgba(255,255,255,.13); --warm:#f2c94c; --cool:#84d6b8; --bg:#0b0f18; }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:16px/1.6 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; }
main { max-width:1040px; margin:0 auto; padding:22px 20px 80px; }
nav { display:flex; gap:10px 18px; flex-wrap:wrap; font-size:14.5px; margin-bottom:30px; }
nav a { display:inline-block; padding:8px 0; }
nav a.go { background:var(--warm); color:#171300; font-weight:650; text-decoration:none; padding:8px 14px; border-radius:10px; }
h1 { font-size:clamp(26px,5vw,34px); line-height:1.18; margin:0 0 10px; letter-spacing:-.01em; }
h2 { font-size:21px; line-height:1.3; margin:48px 0 8px; }
p { margin:10px 0; max-width:72ch; }
.lede { color:var(--dim); font-size:18px; }
.note, figcaption { color:var(--dim); font-size:14px; }
figure { margin:0; }
figure img { width:100%; height:auto; border-radius:10px; border:1px solid var(--line); display:block; background:#000; }
figcaption { margin-top:8px; }
.pair { display:grid; gap:18px; margin:18px 0; }
@media (min-width:700px) { .pair { grid-template-columns:1fr 1fr; } }
.tag { display:inline-block; font-size:12px; font-weight:700; border-radius:6px; padding:1px 8px; margin-right:6px; color:#0b0f18; background:#dfe6f3; }
.tag.model { background:var(--cool); }
.stats { display:flex; gap:18px 34px; flex-wrap:wrap; margin:18px 0; }
.stats div { max-width:280px; }
.stats b { display:block; font-size:27px; line-height:1.25; font-weight:650; font-variant-numeric:tabular-nums; }
.stats span { color:var(--dim); font-size:14px; line-height:1.4; display:block; }
.scroll { overflow-x:auto; }
table { border-collapse:collapse; width:100%; margin:14px 0; font-size:14.5px; }
th,td { text-align:left; vertical-align:top; padding:8px 12px 8px 0; border-bottom:1px solid var(--line); }
th { color:var(--dim); font-weight:600; font-size:13.5px; }
.differ { border:1px solid var(--line); border-radius:12px; padding:4px 18px 10px; margin:20px 0; background:rgba(255,255,255,.035); }
.differ h3 { font-size:15.5px; margin:12px 0 0; }
li { margin:7px 0; max-width:72ch; }
a { color:var(--warm); }
a:focus-visible { outline:2px solid var(--warm); outline-offset:3px; }
.cells { display:grid; gap:20px; grid-template-columns:repeat(auto-fill,minmax(min(300px,100%),1fr)); padding:0; list-style:none; margin:26px 0; }
.cells li { margin:0; }
.cells a { display:block; color:inherit; text-decoration:none; border:1px solid var(--line); border-radius:12px; overflow:hidden; background:rgba(255,255,255,.035); }
.cells a:hover { border-color:var(--warm); }
.cells .two { display:grid; grid-template-columns:1fr 1fr; gap:2px; background:#000; }
.cells img { width:100%; aspect-ratio:1; object-fit:cover; display:block; }
.cells b { display:block; padding:12px 14px 0; font-size:17px; }
.cells span { display:block; padding:2px 14px 14px; color:var(--dim); font-size:14px; line-height:1.45; }
""".strip()

HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
{more}<link rel="icon" href="../favicon.svg">
<style>
{css}
</style>
</head>
<body>
<main>
"""
esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731
plain = lambda s: re.sub(r"<[^>]+>", "", s)      # noqa: E731


def found(path, title, desc, image, trail, extra=None):
    """Head tags the public pages need to be found and shared: one address, a picture, and where the page belongs."""
    url = SITE + path
    crumbs = [{"@type": "ListItem", "position": i, "name": n, "item": SITE + p} for i, (n, p) in enumerate(trail, 1)]
    graph = [{"@type": "WebPage", "@id": url, "url": url, "name": title, "description": desc, "inLanguage": "en",
              "isPartOf": {"@type": "WebSite", "@id": SITE + "/#site", "name": "Holocyte", "url": SITE + "/"},
              "primaryImageOfPage": SITE + image, **(extra or {})},
             {"@type": "BreadcrumbList", "itemListElement": crumbs}]
    tags = {"og:url": url, "og:type": "article", "og:site_name": "Holocyte", "og:image": SITE + image,
            "og:image:width": 1200, "og:image:height": 630}
    return (f'<link rel="canonical" href="{url}">\n<meta name="robots" content="max-image-preview:large">\n'
            + "".join(f'<meta property="{k}" content="{esc(v)}">\n' for k, v in tags.items())
            + '<meta name="twitter:card" content="summary_large_image">\n<script type="application/ld+json">'
            + json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False) + "</script>\n")


def size(path):
    """Width and height of a JPEG, so the page does not jump while pictures load."""
    b, i = path.read_bytes(), 2
    while i < len(b):
        if b[i] != 0xFF:
            i += 1
            continue
        if 0xC0 <= b[i + 1] <= 0xCF and b[i + 1] not in (0xC4, 0xC8, 0xCC):
            return int.from_bytes(b[i + 7:i + 9], "big"), int.from_bytes(b[i + 5:i + 7], "big")
        i += 2 + int.from_bytes(b[i + 2:i + 4], "big")
    raise ValueError(f"{path} is not a JPEG")


def figure(cell, name, alt, text, kind=None):
    w, h = size(OUT / cell / name)
    tag = {"real": '<span class="tag">Real</span>', "model": '<span class="tag model">Model</span>'}.get(kind, "")
    return (f'<figure><img src="{cell}/{name}" width="{w}" height="{h}" loading="lazy" alt="{esc(alt)}">'
            f"<figcaption>{tag}{text}</figcaption></figure>\n")


def table(rows, head):
    out = "".join(f"<th>{c}</th>" for c in head)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>\n" for r in rows)
    return f'<div class="scroll"><table>\n<thead><tr>{out}</tr></thead>\n<tbody>\n{body}</tbody></table></div>\n'


def page(cell, name, d, about=None):
    """`about` is the cell's config/pages file, given for the public site, where every cell has its own address."""
    title, desc = (about or {}).get("data_title") or f"The data behind the {name}: Holocyte", plain(d["lede"])
    more, open3d, every = "", f"../index.html#{cell}", "index.html"
    if about:
        open3d, every = f"/cell/{about['slug']}", "/evidence/"
        more = found(f"/evidence/{cell}.html", title, desc, f"/cards/{cell}.jpg",
                     [("Holocyte", "/"), (about["name"], open3d), ("The data behind it", f"/evidence/{cell}.html")],
                     {"about": {"@type": "Thing", "name": about["name"], "sameAs": about["same"]}})
    out = [HEAD.format(title=esc(title), desc=esc(desc), css=CSS, more=more)]
    out.append(f'<nav><a class="go" href="{open3d}">Open this cell in 3D</a><a href="{every}">Data behind every cell</a>'
               + ('<a href="/cells/">All cells</a>' if about else "") + "</nav>\n")
    out.append(f'<h1>{d["title"]}</h1>\n<p class="lede">{d["lede"]}</p>\n')
    for s in d["section"]:
        out.append(f'\n<h2>{s["heading"]}</h2>\n')
        out += [f"<p>{t}</p>\n" for t in s.get("text", [])]
        for p in s.get("pair", []):
            out.append('<div class="pair">\n' + figure(cell, p["real"], p["real_alt"], p["real_text"], "real")
                       + figure(cell, p["model"], p["model_alt"], p["model_text"], "model") + "</div>\n")
        figs = [figure(cell, f["image"], f["alt"], f["text"], f.get("kind")) for f in s.get("figure", [])]
        if figs:
            out.append(f'<div{"" if len(figs) == 1 else " class=" + chr(34) + "pair" + chr(34)}>\n' + "".join(figs) + "</div>\n")
        notes = [f'<p class="note">{t}</p>\n' for t in s.get("note", [])]
        if "rows" not in s:                   # about the pictures, so right under them
            out += notes
        if "stats" in s:
            out.append('<div class="stats">\n' + "".join(f"<div><b>{a}</b><span>{b}</span></div>\n" for a, b in s["stats"]) + "</div>\n")
        if "rows" in s:
            out.append(table(s["rows"], s["head"]))
            out += notes
        if "differ" in s:
            out.append('<div class="differ"><h3>Where they differ</h3>' + "".join(f"<p>{t}</p>" for t in s["differ"]) + "</div>\n")
    out.append("\n<h2>What is drawn, not measured</h2>\n<ul>\n" + "".join(f"<li><strong>{a}</strong> {b}</li>\n" for a, b in d["not_measured"]) + "</ul>\n")
    out.append("\n<h2>Sources</h2>\n<ul>\n")
    for s in d["source"]:
        out.append(f'<li>{s["text"]} <a href="{esc(s["url"])}">{esc(s["name"])}</a>. {s["license"]}.</li>\n')
    out.append(f'</ul>\n<p class="note">Pictures were cropped and adjusted in contrast. Some were averaged over a few slices. Last checked {d["checked"]}.</p>\n')
    return "".join(out) + "</main>\n</body>\n</html>\n"


def index(cells, public=False):
    desc = "Real scans of cells beside the Holocyte models at the same scale, with what is measured and what is drawn."
    title = "Real microscopy beside 3D cell models: the data behind Holocyte" if public else "The data behind every cell: Holocyte"
    more = found("/evidence/", title, desc, "/og.png", [("Holocyte", "/"), ("The data behind every cell", "/evidence/")]) if public else ""
    out = [HEAD.format(title=title, desc=desc, css=CSS, more=more)]
    out.append(('<nav><a class="go" href="/">Open Holocyte</a><a href="/cells/">All cells</a></nav>' if public else
                '<nav><a class="go" href="../index.html">Open Holocyte</a></nav>') + '\n<h1>The data behind every cell</h1>\n')
    out.append('<p class="lede">Each cell has a page with real microscopy beside the model at the same scale. '
               "It says which parts were measured, where the model differs and what is drawn.</p>\n<ul class=\"cells\">\n")
    for cell, name, d in cells:
        a, b = d["cover"]
        out.append(f'<li><a href="{cell}.html"><div class="two"><img src="{cell}/{a}" alt="" loading="lazy"><img src="{cell}/{b}" alt="" loading="lazy"></div>'
                   f'<b>{esc(name)}</b><span>{d["short"]}</span></a></li>\n')
    return "".join(out) + "</ul>\n</main>\n</body>\n</html>\n"


def problems(entry, d):
    """What a page still lacks. Used by rule F14 in docs/QUALITY.md."""
    cell = entry["id"]
    text = json.dumps({k: v for k, v in d.items() if k not in ("scan", "view")}, ensure_ascii=False)
    pairs = [p for s in d.get("section", []) for p in s.get("pair", [])]
    if not pairs:
        yield "no side by side of the real cell and the model"
    used = {p[k] for p in pairs for k in ("real", "model")} | {f["image"] for s in d.get("section", []) for f in s.get("figure", [])} | set(d.get("cover", []))
    for name in sorted(used):
        f = OUT / cell / name
        if not f.is_file():
            yield f"picture {name} is missing"
        elif f.stat().st_size > 600_000:
            yield f"picture {name} is over 600 kB"
    if len(d.get("not_measured", [])) < 3:
        yield "fewer than three entries on what is drawn"
    if not any("differ" in s for s in d.get("section", [])):
        yield "does not say where the model differs"
    if not d.get("source"):
        yield "names no sources"
    for s in d.get("source", []):
        if not (s.get("license") and s.get("url", "").startswith("https://")):
            yield f"source {s.get('name')} needs a license and a link"
    if d.get("hold") and not entry.get("local"):
        yield "is on hold for the public site: " + d["hold"]
    if "—" in text or re.search(r"\bI (?:am|was|have|had|do|did|only|think|made|used|built|found|measured|can|could)\b|\bI'(?:m|ve|d|ll)\b|\b[Mm]y\b", plain(text)):
        yield "has an em-dash or speaks as one person"
    if "claude.ai" in text or "localhost" in text:
        yield "links to a private page"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--public", metavar="OUT")
    a = ap.parse_args()
    entries = json.loads((ROOT / "viewer/scenes.json").read_text())["scenes"]
    if a.public:
        entries = [e for e in entries if not e.get("local")]
    cells, bad = [], []
    for e in entries:
        f = CONFIG / f"{e['id']}.toml"
        if not f.is_file():
            bad.append(f"{e['id']}: no {f.relative_to(ROOT)}")
            continue
        d = tomllib.loads(f.read_text())
        bad += [f"{e['id']}: {p}" for p in problems(e, d)]
        cells.append((e["id"], e["name"], d))
    if bad:
        sys.exit("\n".join(bad))
    out = Path(a.public) / "evidence" if a.public else OUT
    about = {c: tomllib.loads((ROOT / f"config/pages/{c}.toml").read_text()) if a.public else None for c, _, _ in cells}
    files = {f"{c}.html": page(c, n, d, about[c]) for c, n, d in cells} | {"index.html": index(cells, bool(a.public))}
    if a.check:
        old = [n for n, t in files.items() if not (out / n).is_file() or (out / n).read_text() != t]
        sys.exit("run scripts/build_evidence.py, these are out of date: " + ", ".join(old) if old else 0)
    out.mkdir(parents=True, exist_ok=True)
    for n, t in files.items():
        (out / n).write_text(t)
    if a.public:
        for c, _, d in cells:
            used = set(re.findall(rf'src="{c}/([^"]+)"', files[f"{c}.html"] + files["index.html"]))
            (out / c).mkdir(exist_ok=True)
            for name in used:
                shutil.copy(OUT / c / name, out / c / name)
    print(f"{len(cells)} evidence pages in {out}")


if __name__ == "__main__":
    main()
