#!/usr/bin/env python3
"""Check cells against docs/QUALITY.md. Fast, no browser.

    .venv/bin/python scripts/check_quality.py [cell ...] [--citations] [--strict]
    .venv/bin/python scripts/check_quality.py --scene data/build/<slug>/scene      a build, before it is copied

A rule tagged [auto] has a function here named after its id. The two are compared on every run, so a rule
cannot lose its check and a check cannot outlive its rule. --strict also fails on unsigned eye rules.
"""
import array
import itertools
import json
import math
import re
import statistics
import subprocess
import sys
import time
import tomllib
import urllib.error
import urllib.request
from pathlib import Path

import build_pages

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/QUALITY.md"
SIGNED = ROOT / "config/quality_signoff.json"
load = lambda p: json.loads(Path(p).read_text())  # noqa: E731
CHECKS = {}


def rule(name, per_cell=True):
    def wrap(f):
        CHECKS[name] = (f, per_cell)
        return f
    return wrap


class Cell:
    def __init__(self, entry):
        self.entry, self.id = entry, entry["id"]
        self.paths = [ROOT / "viewer" / st["path"] for st in entry.get("states", [])] or [ROOT / "viewer" / entry["path"]]
        self.scenes = [load(p / "scene.json") for p in self.paths]
        self.packed = not self.scenes[0].get("illustration") and not self.scenes[0].get("environment")

    @classmethod
    def built(cls, folder):
        """A fresh build that has not been copied to the viewer yet."""
        folder = Path(folder).resolve()
        slug = folder.parent.name.removeprefix("human_")
        for e in load(ROOT / "viewer/scenes.json")["scenes"]:
            if slug == e["id"] or slug in [Path(s["path"]).name.removeprefix("scene_") for s in [e, *e.get("states", [])]]:
                break
        else:
            e = dict(id=slug, name=slug, local=True)
        c = cls.__new__(cls)
        c.entry, c.id, c.paths, c.scenes = e, e["id"], [folder], [load(folder / "scene.json")]
        c.packed = not c.scenes[0].get("illustration") and not c.scenes[0].get("environment")
        return c

    def drawn(self, sc):
        return [t for t in sc["types"] if t.get("placed") or t.get("copies")]


def rules():
    return re.findall(r"^- \*\*([A-Z]\d+)\*\* \[([^\]]+)\] (.+)$", DOC.read_text(), re.M)


# ---------------------------------------------------------------- data
@rule("D2")
def d2(c):
    for sc in c.scenes:
        bad = [t["name"] for t in sc["types"] if not (t.get("structure") or {}).get("source")]
        if bad:
            yield f"{len(bad)} types name no structure source, such as {bad[0]}"


@rule("D3")
def d3(c):
    for sc, p in zip(c.scenes, c.paths):
        slug = (p.parent if p.name == "scene" and "build" in p.parts else p).name.replace("scene_", "").removeprefix("human_")
        f = next((ROOT / "data/build" / s / "manifest.json" for s in (slug, "human_" + slug) if (ROOT / "data/build" / s / "manifest.json").is_file()), None)
        if not c.packed or not f:
            continue
        v = sorted(e["abundance"]["ppm"] for e in load(f)["entries"] if (e.get("abundance") or {}).get("ppm"))
        if len(v) > 50 and v[-1] < 20 * statistics.median(v):
            yield f"abundances are nearly flat: top {v[-1]:.0f}, median {statistics.median(v):.0f}"


def in_er(f):
    """Gene -> how it gets inside the ER, for the proteins a manifest puts there."""
    return {e["gene"]: e["localization"].get("way_in") for e in load(f)["entries"] if e["localization"]["region_compartment"] == "er_lumen"}


@rule("D15")
def d15(c):
    """Hand-built cells borrow the T cell's proteins, so what is inside their ER has to be inside the T cell's."""
    lent = in_er(ROOT / "data/build/human_tcell/manifest.json")
    for sc, p in zip(c.scenes, c.paths):
        if c.packed:
            slug = (p.parent if p.name == "scene" and "build" in p.parts else p).name.replace("scene_", "").removeprefix("human_")
            f = next((ROOT / "data/build" / s / "manifest.json" for s in (slug, "human_" + slug) if (ROOT / "data/build" / s / "manifest.json").is_file()), None)
            bad = [g for g, how in in_er(f).items() if not how] if f and slug not in ("tmaritima", "mpneumoniae") else []
        else:
            bad = [t["gene"] for t in sc["types"] if t.get("compartment") == "er_lumen" and t.get("gene") and not lent.get(t["gene"])]
        if bad:
            yield f"{len(bad)} proteins float inside the ER with no way in: {', '.join(sorted(bad)[:8])}"


@rule("D11")
def d11(c):
    for sc in c.scenes:
        x = sc.get("context") or {}
        a, s = x.get("arrangement"), x.get("shape") or {}
        if not a:
            continue
        # either every outline divides the space between nuclei, or this one was traced in the same scan
        traced = s.get("kind") == "measured" and s["source"].get("dataset") == a["source"].get("dataset")
        if "own" not in a or not a["nuclei"][a["own"]]["whole"] or not (traced or s.get("kind") == "divided"):
            yield "stands among scanned cells but is not one of them"
            continue
        rows = s["surface"]
        w = [math.cos(((i + .5) / len(rows) - .5) * math.pi) for i in range(len(rows))]
        um3 = sum(k * sum(r ** 3 for r in row) / len(row) for k, row in zip(w, rows)) / sum(w) * 4 / 3 * math.pi / 1e9
        want = 1400
        if traced:
            want = next(cfg["abundance"]["cell_volume_fl"] for cfg in (tomllib.loads(f.read_text()) for f in ROOT.glob("config/*.toml"))
                        if cfg.get("organism", {}).get("name") == sc["organism"]["name"])
        if abs(um3 / want - 1) > .03:
            yield f"holds {um3:.0f} um3, but its counts assume {want:.0f}"


@rule("D12")
def d12(c):
    """What a config leaves out as blood, another tissue or another cell must be gone from the built scene."""
    for sc in c.scenes:
        for f in ROOT.glob("config/*.toml"):
            cfg = tomllib.loads(f.read_text())
            if cfg.get("organism", {}).get("name") != sc["organism"]["name"]:
                continue
            sel = cfg.get("selection", {})
            out, pre = set(sel.get("exclude_genes", [])), tuple(sel.get("exclude_gene_prefixes", []))
            left = sorted({t["gene"] for t in sc["types"] if t.get("gene") and (t["gene"] in out or pre and t["gene"].startswith(pre)) and t.get("kind") not in ("complex", "filament")})
            if left:
                yield f"{f.name} leaves out {', '.join(left[:6])}, and the scene still has {'it' if len(left) == 1 else 'them'}"


@rule("D13")
def d13(c):
    """An envelope built by holocyte/toga.py against the numbers its config and plan quote."""
    for sc in c.scenes:
        e = sc.get("envelope")
        if not e:
            continue
        cfg = next((tomllib.loads(f.read_text()) for f in ROOT.glob("config/*.toml")
                    if tomllib.loads(f.read_text()).get("organism", {}).get("name") == sc["organism"]["name"]), None)
        if not cfg or not cfg.get("toga"):
            yield "has an envelope and no config that builds one"
            continue
        t = cfg["toga"]
        if abs(e["lattice_nm"] - e["lattice_measured_nm"]) > 0.3:
            yield f"the sheath lattice came out {e['lattice_nm']} nm, measured {e['lattice_measured_nm']}"
        want = round(cfg["cell"]["radius"] + t["side_gap"] + t["thickness"] / 2, 1)
        if abs(e["radius"] - want) > 0.1:
            yield f"the sheath sits {e['radius']} nm from the axis, {want} expected from the measured gap"
        want = round(cfg["cell"]["length"] / 2 + cfg["cell"]["radius"] + t["pole_gap"] + t["thickness"] / 2, 1)
        if abs(e["half_length"] - want) > 0.1:
            yield f"the sheath reaches {e['half_length']} nm along the axis, {want} expected from the measured gap"
        if e["thickness"] != t["thickness"]:
            yield f"the sheet is {e['thickness']} nm thick, {t['thickness']} measured"
        plan = ROOT / f"docs/{cfg['organism']['slug'].upper()}_PLAN.md"
        if not plan.is_file():
            yield f"no plan at {plan.name}"
            continue
        text = plan.read_text()
        for part in ("drawn", "Drawn"):
            if part in text:
                break
        else:
            yield f"{plan.name} never says which parts are drawn"
        for x in sc["types"]:
            if x["compartment"] in t["places"] and not (x.get("note") or x.get("provenance", {}).get("copies")):
                yield f"{x['name']} is part of the envelope and says nothing about where it comes from"


@rule("V12")
def v12(c):
    """Filaments of a sarcomere tile sit at the measured spacing and leave no gap along their length."""
    for sc, p in zip(c.scenes, c.paths):
        tpl = (sc.get("templates") or {}).get("sarcomere")
        if not tpl:
            continue
        raw = array.array("f", (p / tpl["file"]).read_bytes())
        rows = [raw[i:i + 8] for i in range(0, len(raw), 8)]
        ids = {t["id"]: t["name"] for t in sc["types"] if t["compartment"] == "myofibril"}
        lines = {}
        for r in rows:
            n = ids.get(round(r[7]), "")
            if n.startswith(("Thick", "Thin")):
                lines.setdefault((n.split()[0], round(r[1], 1), round(r[2], 1)), []).append(r[0])
        W, H = tpl["size_nm"][2], tpl["size_nm"][1]
        sizes = sorted(tpl["size_nm"][1:])
        thick, thin = ([k[1:] for k in lines if k[0] == w] for w in ("Thick", "Thin"))
        def near(a, others):
            return min(math.hypot(*(d - s * round(d / s) for d, s in zip((a[0] - b[0], a[1] - b[1]), (H, W)))) for b in others if b != a)
        if not thick or len(thin) != 2 * len(thick):
            yield f"{len(thick)} thick and {len(thin)} thin filaments in a tile of {sizes}, expected two thin for each thick"
            continue
        for a in thick:
            if abs(near(a, thick) - 45.1) > .5:
                yield f"thick filaments {near(a, thick):.1f} nm apart, measured 45.1"
                break
        for a in thin:
            if abs(near(a, thick) - 26.0) > .5:
                yield f"a thin filament {near(a, thick):.1f} nm from a thick one, measured 26.0"
                break
        for k, xs in lines.items():
            if k[0] == "Thick" and max(b - a for a, b in zip(sorted(xs), sorted(xs)[1:])) > 44:
                yield "a gap along a thick filament"
                break


@rule("V12")
def v12_insulin(c):
    """Insulin hexamers of a granule sit on the lattice of the crystal they were taken from, with no holes."""
    for sc, p in zip(c.scenes, c.paths):
        tpl = (sc.get("templates") or {}).get("insulin")
        if not tpl:
            continue
        raw = array.array("f", (p / sc["files"]["instances"]).read_bytes())
        rows = {tuple(round(v, 2) for v in raw[i:i + 3]) for i in range(0, len(raw), 8) if round(raw[i + 7]) == tpl["type"]}
        if len(rows) < 1000:
            yield f"only {len(rows)} insulin hexamers in the detailed region"
            continue
        a, h = tpl["cell_a_nm"], tpl["cell_c_nm"]
        side, near = math.hypot(a / math.sqrt(3), h / 3), []
        mid = [sum(v) / len(rows) for v in zip(*rows)]
        for q in sorted(rows, key=lambda r: math.dist(r, mid))[:40]:
            near.append(sorted(math.dist(q, r) for r in rows if r != q)[:8])
        want = [h, h] + [side] * 6
        if max(abs(x - y) for n in near for x, y in zip(n, want)) > .05:
            yield f"insulin hexamers are not on their lattice: nearest {near[0][0]:.2f} nm, expected {h:.2f} along the stack and {side:.2f} beside it"


@rule("V14")
def v14(c):
    """T-tubules and droplets of a heart cell hold their measured share and run into nothing."""
    for sc in c.scenes:
        rod = ((sc.get("context") or {}).get("rod")) or {}
        if not rod:
            continue
        T, R = rod.get("tubules", {}).get("items", []), rod.get("tubules", {}).get("radius", 0)
        if not T or not rod.get("droplets"):
            yield "a heart muscle cell without T-tubules or lipid droplets"
            continue
        got = rod["drawn"]
        for key, want in (("t_tubule_share", .018), ("lipid_droplet_share", .019)):
            if abs(got[key] / want - 1) > .1:
                yield f"{key.replace('_', ' ')} {got[key]}, measured {want}"
        if abs(2 * R - 317) > 24:
            yield f"T-tubules {2 * R:.0f} nm wide, measured 317 +/- 24"
        if abs(got["t_tubule_midpoint_um"] / 1.25 - 1) > .2:
            yield f"T-tubules {got['t_tubule_midpoint_um']} um from the middle of a gap, measured 1.25"
        G = 1000
        grid = {}
        for q in rod["mitochondria"]:          # as spheres along each one
            x, y, z, L, r = q
            half, n = max(0, L / 2 - r), max(1, round((L - 2 * r) / 150))
            for i in range(n + 1):
                a = (x - half + 2 * half * i / n, y, z, r)
                grid.setdefault(tuple(int(v // G) for v in a[:3]), []).append((*a, "a mitochondrion"))
        for x, y, z, r in rod["droplets"]:
            grid.setdefault((x // G, y // G, z // G), []).append((x, y, z, r, "a lipid droplet"))
        for y, z, a, b in rod["sr"]:
            for i in range(int((b - a) // 100) + 1):
                p = (a + 100 * i, y, z, 25)
                grid.setdefault(tuple(int(v // G) for v in p[:3]), []).append((*p, "reticulum"))
        hits = {}
        mid, rad = sc["context"]["cell"]["center"], sc["context"]["cell"]["radii"]
        for t in T:
            q = t["path"]
            if t["mouth"]:                     # the last stretch, out to the opening
                u = [0, *((q[0][k] - mid[k]) / rad[k] ** 2 for k in (1, 2))]
                q = [[v + 450 * w / math.hypot(*u) for v, w in zip(q[0], u)], *q]
            for j in range(len(q) - 1):        # the drawn line is smooth, so its corners are left out
                a, b, c_, d = q[max(0, j - 1)], q[j], q[j + 1], q[min(len(q) - 1, j + 2)]
                if j == 0:
                    a = [2 * u - v for u, v in zip(b, c_)]
                if j == len(q) - 2:
                    d = [2 * u - v for u, v in zip(c_, b)]
                n = max(1, round(math.dist(b, c_) / 80))
                for i in range(n + 1):
                    u = i / n
                    p = [.5 * (2 * B + (C - A) * u + (2 * A - 5 * B + 4 * C - D) * u * u + (3 * B - A - 3 * C + D) * u ** 3) for A, B, C, D in zip(a, b, c_, d)]
                    k = [int(v // G) for v in p]
                    for dx in (-1, 0, 1):
                        for dy in (-1, 0, 1):
                            for dz in (-1, 0, 1):
                                for o in grid.get((k[0] + dx, k[1] + dy, k[2] + dz), ()):
                                    deep = R + o[3] - math.dist(p, o[:3])
                                    if deep > 2:
                                        hits[o[4]] = max(hits.get(o[4], 0), deep)
        for what, deep in hits.items():
            yield f"a T-tubule runs {deep:.0f} nm into {what}"


@rule("D6")
def d6(c):
    need = 5 if c.id == "rbc" else 20
    for sc in c.scenes:
        n = sum(t.get("kind") == "complex" or (t["structure"].get("oligomer") or 1) > 1 for t in sc["types"])
        if n < need:
            yield f"{n} complexes, expected at least {need}"


@rule("D4", per_cell=False)
def d4():
    if "--citations" not in sys.argv:
        return
    files = [*ROOT.glob("config/*.toml"), *ROOT.glob("docs/*_PLAN.md"), *ROOT.glob("holocyte/*.py"), *ROOT.glob("scripts/measure*.py")]
    pair = re.compile(r"([A-Z][\w'’-]+)(?: and [A-Z][\w'’-]+)? et al\.?,? \(?(\d{4})[^;]{0,110}?(10\.\d{4,}/[^\s\]\"',;]+)")
    seen = {}
    for f in files:
        text = re.sub(r"\s*\n\s*#?\s*", " ", f.read_text())
        for who, year, doi in pair.findall(text):
            doi = doi.rstrip(").,")
            doi += ")" * (doi.count("(") - doi.count(")"))
            seen.setdefault((who, year, doi.lower()), f)
    # evidence pages: a linked "Name et al. 2020" and the license line of a source
    for f in ROOT.glob("config/evidence/*.toml"):
        text = f.read_text()
        for doi, who, year in re.findall(r'doi\.org/([^"]+)\\?">([A-Z][^<\d]*?) et al\. (\d{4})', text) + [
                (d, w, y) for d, w, y in re.findall(r'url = "https://doi\.org/([^"]+)"\nlicense = "[^"\n]*?([A-Z][\w-]+) et al\. (\d{4})', text)]:
            seen.setdefault((who, year, doi.lower().rstrip("\\")), f)
    plain = lambda t: re.sub(r"[^a-z]", "", __import__("unicodedata").normalize("NFKD", t).encode("ascii", "ignore").decode().lower())  # noqa: E731
    for (who, year, doi), f in sorted(seen.items()):
        try:
            req = urllib.request.Request("https://api.crossref.org/works/" + doi, headers={"User-Agent": "holocyte-build"})
            for wait in (1, 5, 20, 0):          # Crossref asks fast callers to slow down
                try:
                    m = json.loads(urllib.request.urlopen(req, timeout=40).read())["message"]
                    break
                except urllib.error.HTTPError as err:
                    if err.code != 429 or not wait:
                        raise
                    time.sleep(wait)
        except Exception as err:
            yield f"{f.name}: {doi} did not resolve ({err})"
            continue
        names = [plain(a.get("family", "")) for a in m.get("author", [])]
        years = {str(m[k]["date-parts"][0][0]) for k in ("issued", "published-print", "published-online") if m.get(k)}
        if not names or plain(who) not in names[0] and names[0] not in plain(who):
            yield f"{f.name}: {doi} is by {m.get('author', [{}])[0].get('family')}, cited as {who}"
        if year not in years:
            yield f"{f.name}: {doi} is from {'/'.join(sorted(years))}, cited as {year}"
    print(f"  looked up {len(seen)} citations")


def config_of(sc):
    """The config a scene was built from, by the name of its organism."""
    for f in ROOT.glob("config/*.toml"):
        cfg = tomllib.loads(f.read_text())
        if cfg.get("organism", {}).get("name") == sc["organism"]["name"]:
            return cfg
    return {}


FILAMENT = re.compile(r"(VIM|DES|GFAP|INA|PRPH|NEF[LMH]|KRT\d+[A-Z]*|LMNA|LMNB[12])$")


@rule("D14")
def d14(c):
    for sc in c.scenes:
        loose = sorted({t["gene"] for t in sc["types"] if FILAMENT.match(t.get("gene") or "") and t.get("kind") != "filament" and (t.get("placed") or t.get("copies"))})
        if loose:
            yield f"{', '.join(loose)} float{'s' if len(loose) == 1 else ''} loose instead of standing in filaments"


@rule("V18")
def v18(c):
    """Large structures by kind of cell. Hand-built cells are asked for by name."""
    hand = dict(neuron=["Microtubule", "Neurofilament", "Clathrin triskelion"], plant=["Peroxisomes"], ecoli=["MreB double filament", "FtsZ filament"])
    more = dict(cardiomyocyte=["dyads", "joints"], colon=["joints", "microvillus_core", "centrosome"], lung=["joints"], fibroblast=["bundles", "centrosome"],
                tcell=["centrosome"], beta_cell=["centrosome"])
    for sc in c.scenes:
        x = sc.get("context") or {}
        if c.id in hand:
            names = [t["name"] for t in sc["types"]]
            for n in hand[c.id]:
                if not any(k.startswith(n) for k in names):
                    yield f"has no {n}"
            continue
        if not x:
            if not sc.get("skeleton"):
                yield "has no skeleton"
            continue
        nucleated = max((x.get("nucleus") or {}).get("radii") or [0]) > 0
        if (x.get("shape") or {}).get("kind") == "biconcave":
            continue                    # a red cell has neither, and its net of spectrin is its skeleton
        m, out = x.get("macro") or {}, (config_of(sc).get("macro") or {}).get("left_out", {})
        want = ["cristae", "yarn"] + (["microtubules", "lamina", "pits", *more.get(c.id, [])] if nucleated else [])
        words = dict(yarn="filaments")
        lost = [words.get(k, k) for k in want if not m.get(k) and words.get(k, k) not in out]
        if nucleated:
            lost += [k for k in ("lysosome", "endosome", "peroxisome") if k not in [b["kind"] for b in m.get("bodies") or []] and k not in out]
        elif not any("Microtubule" in t["name"] or t.get("gene") == "TUBB" and t["placed"] for t in sc["types"]):
            lost.append("microtubules")
        if lost:
            yield f"has no {', '.join(lost)}, and its config gives no reason"


@rule("V20")
def v20(c):
    for sc in c.scenes:
        k = sc.get("skeleton") or {}
        if c.id == "ecoli":
            pieces = {}
            for s in sc.get("strands", []):
                pieces.setdefault(s["piece"], []).append(s)
            line = lambda s: sum(math.dist(a, b) for a, b in zip(s["path"], s["path"][1:]))  # noqa: E731
            rods = [line(s) for s in pieces.get("MREB2", [])]
            if len(rods) != 7 or any(abs(v - 500) > 40 for v in rods):
                yield f"MreB threads measure {[round(v) for v in rods]} nm, not seven of 500"
            # the inner membrane's cytosolic face is 348 nm from the axis, and the ring lies 16 nm inside it
            r = [math.hypot(p[1], p[2]) for s in pieces.get("FTSZ1", []) for p in s["path"]]
            if not r or max(abs(v - 332) for v in r) > 1.5:
                yield "the FtsZ ring is not 16 nm under the inner membrane"
        if k.get("mreb"):
            n = sum(t["placed"] for t in sc["types"] if "MreB" in t["name"])
            if abs(n - k["mreb"]["copies"]) > 2:
                yield f"{k['mreb']['copies']} MreB in threads, {n} in the cell"
        if k.get("core"):
            for key, n in k["core"].items():
                if key.startswith("MPN_"):
                    have = sum(t["placed"] for t in sc["types"] if key in (t.get("locus"), t.get("gene"), t.get("locus_tag")) or key in json.dumps([t.get("id"), t.get("name"), t.get("genes")]))
                    if not .9 * have <= n <= have:          # the plate has a fixed number of places
                        yield f"{key}: {n} copies in the rod, {have} in the cell"


@rule("F18")
def f18(c):
    f = ROOT / f"config/evidence/{c.id}.toml"
    big = any((sc.get("context") or {}).get("macro") or sc.get("skeleton") or sc.get("strands") for sc in c.scenes) or c.id == "plant"
    if not big or not f.is_file():
        return
    s = next((s for s in tomllib.loads(f.read_text())["section"] if s["heading"] == "The large structures"), None)
    if not s:
        yield "the page of real data says nothing about the large structures"
    elif len(s["rows"]) < 2 or any(len(r) != 3 or not all(r) for r in s["rows"]):
        yield "a large structure on the page of real data lacks what was measured or what is drawn"


@rule("M3")
def m3(c):
    f = ROOT / f"config/evidence/{c.id}.toml"
    for sc in c.scenes:
        p = sc.get("process")
        if not p:
            continue
        if not (p.get("rate", 0) > 0 and p.get("slow", 0) > 0):
            yield "a process has no measured rate or no time scale"
        rows = [r for s in tomllib.loads(f.read_text())["section"] if (s.get("head") or [""])[0] == "What moves" for r in s["rows"]] if f.is_file() else []
        if len(rows) < 3 or any(len(r) != 3 or not all(r) for r in rows):
            yield "the page of real data does not say what was measured about the motion and what is drawn"
        elif not any("doi.org" in r[1] for r in rows):
            yield "the motion names no source"


# ---------------------------------------------------------------- features
@rule("F1")
def f1(c):
    if not (ROOT / f"viewer/thumbs/{c.id}.webp").is_file():
        yield "no thumbnail"
    if not c.entry.get("sub"):
        yield "no one-line description"
    if "(" in c.entry["name"]:
        yield f"name carries a tag: {c.entry['name']}"


@rule("F7")
def f7(c):
    notes = load(ROOT / "viewer/functions.json")
    for sc in c.scenes:
        ts = [t for t in c.drawn(sc) if t.get("uniprot") or t.get("kind") == "complex"]
        def known(t):
            parts = t.get("components") or []
            acc = t.get("uniprot") or (parts[0]["accession"] if len(parts) == 1 else None)
            return t["name"] in notes["names"] or t["structure"].get("id") in notes["models"] or acc in notes["proteins"]
        miss = [t["name"] for t in ts if not known(t) and not re.search(r"(?i)uncharacteri[sz]ed|MPN_\d|\b(DUF|UPF|TIGR)\d|domain-containing protein$", t["name"])]
        if ts and len(miss) > .1 * len(ts):
            yield f"{len(miss)} of {len(ts)} proteins have no summary, such as {miss[0]}"


@rule("F8")
def f8(c):
    for p in c.paths:
        if not (p / "backbone.json").is_file():
            yield f"{p.name} has no backbone data"


@rule("F9")
def f9(c):
    routes = load(ROOT / "viewer/routes.json")
    routes = routes["routes"] if isinstance(routes, dict) else routes
    for sc in c.scenes:
        genes = {(t.get("gene") or "").upper() for t in sc["types"]} | {(q.get("gene") or "").upper() for t in sc["types"] for q in t.get("components") or []}
        names = [t["name"] for t in sc["types"]]
        def hit(st):
            return any(g.upper() in genes for g in st.get("g", [])) or bool(st.get("n") and any(re.search(st["n"], n) for n in names))
        best = max((sum(map(hit, rt["steps"])) for rt in routes), default=0)
        if best < 3:
            yield f"no pathway has three steps here (best {best})"


@rule("V16")
def v16(c):
    """The fat that fills a cut droplet: density of the liquid, sound bonds, nothing touching across the repeat."""
    import base64
    import struct
    if not any((((sc.get("context") or {}).get("rod")) or {}).get("droplets") for sc in c.scenes):
        return
    f = json.loads((ROOT / "viewer/triolein.json").read_text())
    if "triolein.json" not in (ROOT / "scripts/build_site.sh").read_text():
        yield "the site build leaves out triolein.json"
    n, m, box = f["atoms"], f["molecules"], f["box_nm"]
    if n != 63 or len(f["oxygen"]) != 6:
        yield f"a molecule has {n} heavy atoms and {len(f['oxygen'])} oxygens, not 63 and 6"
    density = m * 885.432 / 6.02214e23 / (box * 1e-7) ** 3
    if abs(density / .9078 - 1) > .01:
        yield f"the fat has a density of {density:.3f} g/mL, liquid triolein 0.908"

    def read(key):
        raw = base64.b64decode(f[key])
        v = [x * f["unit"] for x in struct.unpack(f"<{len(raw) // 2}h", raw)]
        return [v[i:i + 3] for i in range(0, len(v), 3)]
    mid, off = read("centers"), read("offsets")
    k = int(box / .3)
    grid, close = {}, 0
    P = [[(mid[i // n][a] + o[a]) % box for a in range(3)] for i, o in enumerate(off)]
    for i, p in enumerate(P):
        grid.setdefault(tuple(int(x / box * k) % k for x in p), []).append(i)
    for (x, y, z), here in grid.items():
        for dx, dy, dz in itertools.product((-1, 0, 1), repeat=3):
            for j in grid.get(((x + dx) % k, (y + dy) % k, (z + dz) % k), ()):
                for i in here:
                    if i < j and i // n != j // n and sum((abs(a - b) if abs(a - b) < box / 2 else box - abs(a - b)) ** 2 for a, b in zip(P[i], P[j])) < .09:
                        close += 1
    if close:
        yield f"{close} pairs of atoms of two fat molecules are under 0.3 nm apart"


@rule("F12")
def f12(c):
    if len(c.scenes) < 2:
        return
    key = lambda sc: sorted((t.get("uniprot") or "", t["name"], t["compartment"]) for t in sc["types"])  # noqa: E731
    if any(key(sc) != key(c.scenes[0]) for sc in c.scenes[1:]):
        yield "states do not hold the same proteins"
    for sc in c.scenes:
        if not any(len((t.get("measured") or {}).get("by_state", {})) > 1 for t in sc["types"]):
            yield "no protein carries a count for each state"


@rule("F14")
def f14(c):
    import build_evidence as ev
    f = ev.CONFIG / f"{c.id}.toml"
    if not f.is_file():
        yield f"no page of real data, write config/evidence/{c.id}.toml"
        return
    d = tomllib.loads(f.read_text())
    todo = list(ev.problems(c.entry, d))
    yield from todo
    page = ev.OUT / f"{c.id}.html"
    if not todo and (not page.is_file() or page.read_text() != ev.page(c.id, c.entry["name"], d)):
        yield "the page of real data is out of date, run scripts/build_evidence.py"


@rule("F15")
def f15(c):
    if c.id != "rbc":
        return
    sc = c.scenes[0]
    b = sc.get("bloodtypes")
    if not b:
        yield "the red cell has no blood type sugars, run scripts/build_bloodtypes.py after build_scene.py"
        return
    if b["touching"]:
        yield f"{b['touching']} sugar chains touch a neighbor"
    count = {}
    for t in sc["types"]:
        if t.get("bloodtype"):
            count[t["bloodtype"]["part"]] = count.get(t["bloodtype"]["part"], 0) + t["placed"]
    chains = count.get("chain", 0)
    hosts = sum(t.get("placed") or 0 for t in sc["types"] if t.get("gene") == "SLC4A1")
    if not chains or chains < hosts:
        yield f"{chains} sugar chains on {hosts} copies of band 3"
    if not count.get("H") == count.get("A") == count.get("B") == 3 * chains:
        yield f"the ends do not match the chains: {count}"


@rule("V9")
def v9(c):
    js = (ROOT / "viewer/viewer.js").read_text()
    if "C.er_tubules ?? (nucleated" not in js:
        yield "the viewer gives cells without a nucleus an ER again"


# ---------------------------------------------------------------- working rules
@rule("R1")
def r1(c):
    if not c.entry.get("local") and c.id not in load(SIGNED)["approved_public"]:
        yield "not approved for the public site and not marked local"


@rule("R3", per_cell=False)
def r3():
    out = subprocess.run(["git", "grep", "-nIE", r"/home/[a-z]+/|/Users/[A-Za-z]+/|[a-z0-9-]+\.ts\.net|192\.168\.[0-9]+\.[0-9]+|\b100\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.[0-9]+\.[0-9]+"],
                         cwd=ROOT, capture_output=True, text=True).stdout.splitlines()
    for ln in out:
        if not ln.startswith(("scripts/check_quality.py", "docs/QUALITY.md")):
            yield ln[:110]


@rule("R5", per_cell=False)
def r5():
    cat = load(ROOT / "viewer/scenes.json")
    there = {s["id"] for s in cat["scenes"]}
    for x in cat["roadmap"]:
        if x["id"] in there:
            yield f"{x['id']} is on the list of cells to come and is already there"


@rule("R7")
def r7(c):
    if c.entry.get("local"):
        return
    site = str(ROOT / "deploy/site")
    if site not in sys.path:
        sys.path.insert(0, site)
    import board
    if c.id not in board.KNOWN and c.id not in board.ALIAS.values():
        yield "the suggestion list does not know this cell is built (deploy/site/board.py)"


@rule("S1")
def s1(c):
    yield from (x for r, x in build_pages.problems(c.entry) if r == "S1")


@rule("S2")
def s2(c):
    yield from (x for r, x in build_pages.problems(c.entry) if r == "S2")


def register():
    """The register in the doc against the controls the viewer really has."""
    listed = set(re.findall(r"`([A-Za-z][\w-]*)`", DOC.read_text().split("## Feature register")[1]))
    html = (ROOT / "viewer/index.html").read_text()
    have = set(re.findall(r"<(?:button|select|input|section|dialog)\b[^>]*?\bid=\"([\w-]+)\"", html)) | set(re.findall(r"id=\"(\w+)\" role=\"(?:group|slider)\"", html))
    for x in sorted(have - listed):
        yield f"control {x} is in the viewer and not in the feature register"
    for x in sorted(listed - have):
        yield f"{x} is registered and no longer in the viewer"


def main():
    want = [a for a in sys.argv[1:] if not a.startswith("-")]
    if "--scene" in sys.argv:
        c = Cell.built(want[0])
        todo = [f"{name}: {x}" for name, (f, per_cell) in CHECKS.items() if per_cell and name != "R1" for x in f(c)]
        left = [i for i, how, _ in rules() if how == "eye" and i[0] != "R" and i not in load(SIGNED)["cells"].get(c.id, {})]
        print(f"docs/QUALITY.md for {c.id}: " + (f"{len(todo)} still to do" if todo else "the automatic rules pass"))
        print("\n".join("  " + x for x in todo))
        print(f"  to look at and sign off: {' '.join(left) or 'none'}")
        print("  then copy it to the viewer and run scripts/check_features.py and the browser checks")
        return
    table, failed, signed = rules(), 0, load(SIGNED)

    def report(where, name, problems):
        nonlocal failed
        for x in problems:
            failed += 1
            print(f"  FAIL {name} {where}: {x}")

    ids = [i for i, _, _ in table]
    report("list", "doc", [f"{i} is used twice" for i in {i for i in ids if ids.count(i) > 1}])
    auto = {i for i, how, _ in table if how == "auto"}
    report("list", "doc", [f"{i} says auto and has no check" for i in auto - set(CHECKS)] + [f"{i} has a check and no rule" for i in set(CHECKS) - auto])
    report("list", "doc", [f"{i} names {how}, which does not exist" for i, how, _ in table if how.endswith(".py") and not (ROOT / "scripts" / how).is_file()])
    report("list", "register", register())
    cells = [Cell(e) for e in load(ROOT / "viewer/scenes.json")["scenes"] if (not want or e["id"] in want)
             and all((ROOT / "viewer" / p / "scene.json").is_file() for p in [s["path"] for s in e.get("states", [])] or [e["path"]])]
    if want and len(cells) != len(set(want)):
        sys.exit(f"not in viewer/scenes.json, or not built: {sorted(set(want) - {c.id for c in cells})}")
    for name, (f, per_cell) in CHECKS.items():
        for c in cells if per_cell else [None]:
            report(c.id if c else "project", name, f(c) if c else f())
    eye = [i for i, how, _ in table if how == "eye"]
    for c in cells:
        got = signed["cells"].get(c.id, {})
        left = [i for i in eye if i[0] != "R" and i not in got]
        print(f"{c.id:13s} looked at {len(got):2d} of {len([i for i in eye if i[0] != 'R'])}" + (f", open: {' '.join(left)}" if left else ""))
        if "--strict" in sys.argv:
            report(c.id, "eye", [f"{i} has not been looked at" for i in left])
    print(f"{len(cells)} cells, {len(CHECKS)} automatic rules, {failed} failures")
    print("In the browser: " + ", ".join(sorted({how for _, how, _ in table if how.endswith('.py')})))
    sys.exit(bool(failed))


if __name__ == "__main__":
    main()
