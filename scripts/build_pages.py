#!/usr/bin/env python3
"""Everything a search engine or a shared link needs to know about each cell.

    python3 scripts/build_pages.py                 say what is missing, write nothing
    python3 scripts/build_pages.py --public OUT    write the pages of public cells into OUT (scripts/build_site.sh)

The text of a cell is config/pages/<cell>.toml, its picture viewer/cards/<cell>.jpg (scripts/build_cards.py).
Counts are filled in from the built scene, and "What you can see" comes from the guided tour, so neither can
drift. OUT/pages.json is what deploy/site/gate.py serves from. See docs/PAGES.md. Standard library only.
"""
import argparse
import html
import json
import re
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_evidence import CSS, size  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
CONFIG, CARDS = ROOT / "config/pages", ROOT / "viewer/cards"
SITE = "https://holocyte.austinseamann.com"
CARD = (1200, 630)
esc = lambda s: html.escape(str(s), quote=True)  # noqa: E731
plain = lambda s: re.sub(r"<[^>]+>", "", s)      # noqa: E731

HOME = {
    "title": "Holocyte: 3D cell models you can explore in your browser",
    "desc": "Explore whole cells in 3D, down to single proteins: neuron, T cell, platelet, heart muscle, E. coli and more. "
            "Built from real structures and measurements. Free.",
    "about": [
        "<b>Holocyte</b> is a collection of 3D cells you can fly through in your browser, from the whole cell down to "
        "single proteins. It is free, and there is nothing to install.",
        "The proteins are measured or predicted structures from the <a href=\"https://www.rcsb.org/\">PDB</a> and "
        "<a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a>, mostly in amounts that were measured. "
        "Each cell has a page that shows real microscopy beside the model and says which parts are drawn.",
    ],
}
SOURCES = ('Protein shapes come from the <a href="https://www.rcsb.org/">PDB</a> and '
           '<a href="https://alphafold.ebi.ac.uk/">AlphaFold DB</a>.')


def scenes_of(entry):
    paths = [s["path"] for s in entry.get("states", [])] or [entry["path"]]
    return [json.loads((ROOT / "viewer" / p / "scene.json").read_text()) for p in paths]


def fill(text, scenes):
    """Numbers in the text, from the scene that is built now."""
    sc = scenes[0]
    text = text.replace("{molecules}", f"{round(sc['counts']['instances'], -3):,}").replace("{kinds}", f"{len(sc['types']):,}")

    def named(m):
        n = sum(t.get("placed") or 0 for t in sc["types"] if t["name"] == m[1])
        if not n:
            raise ValueError(f"no molecule called {m[1]} in the scene")
        return f"{round(n, -3):,}"
    return re.sub(r"\{n:([^}]+)\}", named, text)


def sights(cell):
    """The guided tour in everyday words. Stops that only say what to press are left out."""
    tours = json.loads((ROOT / "viewer/plain.json").read_text())["tours"]
    return [(a, b) for a, b in tours.get(cell, {}).values()
            if "{" not in b and not re.search(r"[Dd]ouble-(?:click|tap)|two buttons", b)]


def dated(*paths):
    """The day any of these last changed. Uncommitted work counts as today."""
    names = [str(p.relative_to(ROOT)) for p in paths if p.exists()]
    today = time.strftime("%Y-%m-%d", time.gmtime())
    if subprocess.run(["git", "status", "--porcelain", "--", *names], cwd=ROOT, capture_output=True, text=True).stdout.strip():
        return today
    return subprocess.run(["git", "log", "-1", "--format=%cs", "--", *names], cwd=ROOT, capture_output=True, text=True).stdout.strip() or today


def read(entry):
    """One cell's page: its text with the numbers filled in."""
    d = tomllib.loads((CONFIG / f"{entry['id']}.toml").read_text())
    scenes = scenes_of(entry)
    d["desc"] = fill(d["desc"], scenes)
    body = "".join(f"<p>{fill(t, scenes)}</p>" for t in d["about"]) + f"<p>{SOURCES}</p>"
    body += "<h2>Questions</h2>" + "".join(f"<h3>{esc(x['q'])}</h3><p>{esc(fill(x['a'], scenes))}</p>" for x in d.get("ask", []))
    seen = sights(entry["id"])
    if seen:
        body += "<h2>What you can see</h2><ul>" + "".join(f"<li><b>{esc(a)}.</b> {esc(b)}</li>" for a, b in seen) + "</ul>"
    return d | {"scene": entry["id"], "full": entry["name"], "body": body}


def problems(entry):
    """What a cell's page still lacks. Rules S1 and S2 in docs/QUALITY.md."""
    f = CONFIG / f"{entry['id']}.toml"
    if not f.is_file():
        yield "S1", f"no {f.relative_to(ROOT)}"
        return
    d = tomllib.loads(f.read_text())
    lost = [k for k in ("slug", "name", "title", "desc", "data_title", "same", "about") if not d.get(k)]
    if lost:
        yield "S1", "its page has no " + ", ".join(lost)
        return
    try:
        p = read(entry)
    except (ValueError, OSError) as e:
        yield "S1", str(e)
        return
    raw = f.read_text()
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", d["slug"]):
        yield "S1", f"address {d['slug']} should be lower case words with hyphens"
    for key, low, high in (("title", 25, 60), ("data_title", 25, 65), ("desc", 110, 165)):
        if not low <= len(p[key]) <= high:
            yield "S1", f"{key} is {len(p[key])} characters, wanted {low} to {high}"
    if "3D" not in d["title"] or d["name"].split()[0].lower() not in d["title"].lower() + d["desc"].lower():
        yield "S1", "the title does not say the cell and 3D"
    if len(d.get("ask", [])) < 3 or any(not x["q"].endswith("?") for x in d.get("ask", [])):
        yield "S1", "fewer than three questions people ask about this cell"
    words = len(plain(p["body"]).split())
    if words < 250:
        yield "S1", f"only {words} words about the cell, wanted 250"
    if not d["same"].startswith("https://en.wikipedia.org/wiki/"):
        yield "S1", "no encyclopedia link that says which cell this is"
    if re.search(r"\d,?\d* (?:molecules|kinds)\b", re.sub(r"more than [\d,]+ molecules", "", raw)):
        yield "S1", "counts are typed in, use {molecules}, {kinds} or {n:Name}"
    if "—" in raw or re.search(r"\bI (?:am|was|have|made|used|built|found|think)\b", plain(raw)):
        yield "S1", "has an em-dash or speaks as one person"
    if "{" in plain(p["body"]) + p["desc"]:
        yield "S1", "a number was not filled in"
    card = CARDS / f"{entry['id']}.jpg"
    if not card.is_file():
        yield "S2", f"no picture for shared links, {card.relative_to(ROOT)} (scripts/build_cards.py)"
    elif size(card) != CARD or card.stat().st_size > 400_000:
        yield "S2", f"its share picture is {size(card)} and {card.stat().st_size // 1000} kB, wanted {CARD} under 400 kB"


def cells_page(pages):
    """/cells/: every cell with its picture, as plain links."""
    title = "All 3D cells: human, plant and bacterial cells to explore"
    desc = f"{len(pages)} cells to explore in 3D, free: " + ", ".join(p["name"] for p in pages[:5]) + " and more. Each with real microscopy beside the model."
    graph = {"@context": "https://schema.org", "@graph": [
        {"@type": "CollectionPage", "@id": SITE + "/cells/", "url": SITE + "/cells/", "name": title, "description": desc,
         "isPartOf": {"@type": "WebSite", "@id": SITE + "/#site", "name": "Holocyte", "url": SITE + "/"}},
        {"@type": "ItemList", "itemListElement": [
            {"@type": "ListItem", "position": i, "name": p["full"], "url": f"{SITE}/cell/{p['slug']}"} for i, p in enumerate(pages, 1)]}]}
    out = [f'<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n<meta name="viewport" content="width=device-width, initial-scale=1">\n'
           f'<title>{esc(title)}</title>\n<meta name="description" content="{esc(desc)}">\n<link rel="canonical" href="{SITE}/cells/">\n'
           f'<meta name="robots" content="max-image-preview:large">\n<meta property="og:site_name" content="Holocyte">\n'
           f'<meta property="og:type" content="website">\n<meta property="og:title" content="{esc(title)}">\n<meta property="og:description" content="{esc(desc)}">\n'
           f'<meta property="og:url" content="{SITE}/cells/">\n<meta property="og:image" content="{SITE}/og.png">\n'
           f'<meta property="og:image:width" content="{CARD[0]}">\n<meta property="og:image:height" content="{CARD[1]}">\n<meta name="twitter:card" content="summary_large_image">\n'
           f'<script type="application/ld+json">{json.dumps(graph)}</script>\n<link rel="icon" href="/favicon.svg">\n<style>\n{CSS}\n'
           '.cells li { border:1px solid var(--line); border-radius:12px; overflow:hidden; background:rgba(255,255,255,.035); padding-bottom:12px; }\n'
           '.cells li img { aspect-ratio:1200/630; height:auto; }\n.cells h2 { font-size:18px; margin:12px 14px 0; }\n.cells li p { margin:4px 14px 10px; font-size:14.5px; color:var(--dim); }\n'
           '.cells li a { display:inline; border:0; border-radius:0; background:none; color:var(--warm); }\n.cells li p a { display:inline-block; padding:6px 0; margin-right:18px; text-decoration:underline; }\n'
           '.cells h2 a { text-decoration:none; }\n</style>\n</head>\n<body>\n<main>\n'
           '<nav><a class="go" href="/">Open Holocyte</a><a href="/evidence/">Data behind every cell</a></nav>\n'
           f'<h1>Every cell you can explore in 3D</h1>\n<p class="lede">Each one opens in your browser, from the whole cell down to single molecules. '
           'It is free, with nothing to install.</p>\n<ul class="cells">\n']
    w, h = CARD
    for i, p in enumerate(pages):
        lazy = ' loading="lazy"' if i > 2 else ""
        out.append(f'<li><a href="/cell/{p["slug"]}"><img src="/cards/{p["scene"]}.jpg" width="{w}" height="{h}"{lazy} alt="{esc(p["full"])} in 3D"></a>'
                   f'<h2><a href="/cell/{p["slug"]}">{esc(p["full"])}</a></h2><p>{esc(p["sub"])}.</p>'
                   f'<p><a href="/cell/{p["slug"]}">Open in 3D</a><a href="/evidence/{p["scene"]}.html">See its data</a></p></li>\n')
    return "".join(out) + "</ul>\n</main>\n</body>\n</html>\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--public", metavar="OUT")
    a = ap.parse_args()
    entries = json.loads((ROOT / "viewer/scenes.json").read_text())["scenes"]
    if a.public:
        entries = [e for e in entries if not e.get("local")]
    bad = [f"{e['id']}: {x}" for e in entries for _, x in problems(e)]
    if bad:
        sys.exit("\n".join(bad))
    pages = [read(e) | {"sub": e.get("sub", "")} for e in entries]
    for key in ("slug", "title", "desc", "data_title"):
        if len({p[key] for p in pages}) != len(pages):
            sys.exit(f"two cells share the same {key}")
    if not a.public:
        print(f"{len(pages)} pages are complete")
        return
    out = Path(a.public)
    (out / "cards").mkdir(exist_ok=True)
    (out / "cells").mkdir(exist_ok=True)
    (out / "cells/index.html").write_text(cells_page(pages))
    everything = dated(CONFIG, CARDS, ROOT / "viewer/scenes.json")
    listed = [{"path": "/", "date": everything, "images": ["/og.png"]},
              {"path": "/cells/", "date": everything, "images": []},
              {"path": "/evidence/", "date": dated(ROOT / "config/evidence"), "images": []}]
    for p in pages:
        c = p["scene"]
        shutil.copy(CARDS / f"{c}.jpg", out / "cards")
        listed.append({"path": f"/cell/{p['slug']}", "date": dated(CONFIG / f"{c}.toml", CARDS / f"{c}.jpg"), "images": [f"/cards/{c}.jpg"]})
        shown = sorted(set(re.findall(rf'src="({c}/[^"]+)"', (out / f"evidence/{c}.html").read_text())))
        listed.append({"path": f"/evidence/{c}.html", "date": dated(ROOT / f"config/evidence/{c}.toml", ROOT / f"viewer/evidence/{c}"),
                       "images": ["/evidence/" + x for x in shown]})
    keep = ("slug", "scene", "name", "full", "title", "desc", "same", "body")
    home = HOME | {"body": "".join(f"<p>{t}</p>" for t in HOME["about"])}
    (out / "pages.json").write_text(json.dumps({"home": home, "cells": [{k: p[k] for k in keep} for p in pages], "sitemap": listed}, ensure_ascii=False))
    # The viewer reads the address of each cell from the catalog, so switching cells changes it too.
    f = out / "scenes.json"
    cat = json.loads(f.read_text())
    slugs = {p["scene"]: p["slug"] for p in pages}
    for s in cat["scenes"]:
        s["slug"] = slugs[s["id"]]
    f.write_text(json.dumps(cat, indent=2))
    print(f"{len(pages)} cell pages, {len(listed)} addresses in the sitemap")


if __name__ == "__main__":
    main()
