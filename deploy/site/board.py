"""The list of cells people want next: suggestions, backing, and a check before anything new appears.

Shared by the public gate (deploy/site/gate.py) and the PC server (scripts/render_server.py).
Everything is replayed from small files in one data folder, so nothing can drift:

  requests.jsonl  every suggestion, as it was typed (written by store_request)
  backs.jsonl     one line each time somebody backs a cell or takes it back
  review.json     decisions by the owner: names approved, names hidden, status of a cell
  salt            random bytes that turn an address into a key, so no address is ever stored

What a visitor types is never shown to others. A name that matches a cell in KNOWN goes on the list
at once under the name written here. Anything else waits until the owner approves it:

  python3 board.py list
  python3 board.py approve "text they typed" --name "Name to show" --why "One sentence"
  python3 board.py hide <id or text>
  python3 board.py status <id> building
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path

# id: (name shown, what makes it worth building, other names)
KNOWN = {
    "platelet": ("Human platelet", "No nucleus, a ring of microtubules, and granules it empties to plug a leak.", "thrombocyte"),
    "cardiomyocyte": ("Heart muscle cell (cardiomyocyte)", "Sarcomeres as a repeating lattice, and a third of the volume mitochondria.", "heart muscle,cardiac muscle,cardiac myocyte,heart"),
    "skeletal-muscle": ("Skeletal muscle fiber", "Long bundles of actin and myosin, wrapped in calcium stores.", "muscle,myocyte,muscle fiber,myofiber,skeletal muscle"),
    "smooth-muscle": ("Smooth muscle cell", "Contracts without the stripes of heart and skeletal muscle.", "vascular smooth muscle"),
    "hepatocyte": ("Liver cell (hepatocyte)", "Packed with enzymes, glycogen and peroxisomes.", "liver"),
    "neutrophil": ("Neutrophil", "A lobed nucleus and several kinds of granule.", "granulocyte,polymorphonuclear leukocyte"),
    "macrophage": ("Macrophage", "Swallows bacteria and digests them in phagosomes.", "monocyte"),
    "b-cell": ("B cell", "Carries antibodies on its surface.", "b lymphocyte"),
    "plasma-cell": ("Plasma cell", "Stacks of rough ER that make thousands of antibodies a second.", "antibody secreting"),
    "nk-cell": ("Natural killer cell", "Carries killing granules like a T cell, but needs no instructions.", "nk,natural killer"),
    "dendritic-cell": ("Dendritic cell", "Shows pieces of what it has eaten to T cells.", "dendritic"),
    "mast-cell": ("Mast cell", "Full of histamine granules.", "mast"),
    "eosinophil": ("Eosinophil", "Granules with protein crystals inside.", ""),
    "stem-cell": ("Stem cell", "A large nucleus with open chromatin and little cytoplasm.", "embryonic stem,ipsc,induced pluripotent stem,pluripotent stem,hesc"),
    "egg-cell": ("Egg cell (oocyte)", "The largest human cell, with a coat of glycoprotein.", "egg,oocyte,ovum"),
    "sperm-cell": ("Sperm cell", "A flagellum driven by a sheath of mitochondria.", "sperm,spermatozoon,spermatozoa"),
    "rod-cell": ("Rod cell of the eye", "A stack of about a thousand rhodopsin discs.", "rod,photoreceptor,rod photoreceptor,cone,retina"),
    "hair-cell": ("Hair cell of the ear", "Bundles of actin that turn sound into signal.", "hair,cochlear hair,inner ear"),
    "astrocyte": ("Astrocyte", "Wraps synapses and blood vessels in the brain.", "glia,glial"),
    "oligodendrocyte": ("Oligodendrocyte", "Wraps nerve fibers in layers of myelin.", "schwann,myelin"),
    "microglia": ("Microglia", "The brain's resident immune cell.", "microglial"),
    "osteoblast": ("Bone-building cell (osteoblast)", "Secretes the collagen that becomes bone.", "bone,osteocyte"),
    "osteoclast": ("Osteoclast", "Dissolves bone under a sealed, acid pocket.", ""),
    "chondrocyte": ("Cartilage cell (chondrocyte)", "Lives in the gel of collagen and aggrecan it makes.", "cartilage"),
    "adipocyte": ("Fat cell (adipocyte)", "One lipid droplet with a thin rim of cell around it.", "fat,adipose"),
    "enterocyte": ("Gut lining cell (enterocyte)", "A dense brush of microvilli covered in enzymes.", "intestinal epithelial,intestinal,gut,intestine"),
    "goblet-cell": ("Goblet cell", "Swollen with mucin on its way out.", "goblet,mucus"),
    "podocyte": ("Kidney podocyte", "Interlocking feet that filter the blood.", "kidney,kidney podocyte"),
    "keratinocyte": ("Keratinocyte", "Keratin cables anchored at junctions between skin cells.", "skin epithelial"),
    "melanocyte": ("Melanocyte", "Makes pigment granules and hands them to its neighbors.", ""),
    "endothelial-cell": ("Blood vessel lining cell", "Thin enough for gas to pass, and lined with small pits.", "endothelial,endothelium"),
    "cancer-cell": ("HeLa cell", "The most measured human cell there is.", "hela,cancer,tumor,tumour"),
    "hek293": ("HEK293 cell", "The workhorse of protein production.", "hek,hek 293"),
    "yeast": ("Baker's yeast", "A small eukaryote with a thick wall and a large vacuole.", "saccharomyces cerevisiae,saccharomyces,budding yeast,s cerevisiae"),
    "fission-yeast": ("Fission yeast", "A rod that grows at its tips and splits in the middle.", "schizosaccharomyces pombe,pombe,s pombe"),
    "chlamydomonas": ("Green alga (Chlamydomonas)", "Two cilia, one cup-shaped chloroplast.", "chlamydomonas reinhardtii,alga,algae,green alga"),
    "diatom": ("Diatom", "An alga in a glass shell.", ""),
    "cyanobacterium": ("Cyanobacterium", "Photosynthetic membranes and carboxysomes.", "synechocystis,synechococcus,cyanobacteria,prochlorococcus"),
    "bacillus": ("Bacillus subtilis", "A thick wall, and spores inside the mother cell.", "b subtilis,bacillus subtilis,bacillus"),
    "staph": ("Staphylococcus aureus", "A sphere with a thick wall.", "staphylococcus,s aureus,mrsa,staphylococcus aureus"),
    "tuberculosis": ("Mycobacterium tuberculosis", "A waxy outer membrane few drugs can cross.", "tb,m tuberculosis,mycobacterium,mycobacterium tuberculosis"),
    "vibrio": ("Vibrio cholerae", "A curved rod with a sheathed flagellum.", "cholera,vibrio,v cholerae"),
    "salmonella": ("Salmonella", "Injects proteins into its host through needles.", "salmonella enterica,salmonella typhimurium"),
    "archaeon": ("Archaeon", "A protein coat and lipids unlike any bacterium's.", "archaea,sulfolobus,haloferax,halobacterium"),
    "malaria": ("Malaria parasite in a red blood cell", "A parasite that rebuilds the cell it hides in.", "plasmodium,plasmodium falciparum"),
    "trypanosome": ("Trypanosome", "A coat of one protein that it keeps changing.", "trypanosoma,trypanosoma brucei"),
    "toxoplasma": ("Toxoplasma", "Organelles built for breaking into other cells.", "toxoplasma gondii"),
    "paramecium": ("Paramecium", "Thousands of cilia beating in waves.", ""),
    "amoeba": ("Amoeba", "Crawls by pushing out actin.", "dictyostelium,ameba,dictyostelium discoideum"),
    "phage": ("Bacteriophage T4", "A virus that lands on bacteria and injects its DNA.", "t4,t4 phage,bacteriophage"),
    "hiv": ("HIV particle", "A cone of capsid inside a lipid envelope.", "hiv 1,human immunodeficiency virus"),
    "influenza": ("Influenza virus", "Two kinds of spike around eight pieces of RNA.", "flu,influenza a,flu virus"),
    "root-cell": ("Plant root cell", "A large vacuole and channels that take up water.", "root,root hair"),
    "guard-cell": ("Guard cell of a leaf", "Opens and closes a pore by pumping ions.", "guard,stomata"),
}
STATUSES = ("queued", "building")
LOCK = threading.RLock()


def norm(text: str) -> str:
    """Lower case, without punctuation, plurals and the words that do not tell cells apart."""
    words = re.sub(r"[^a-z0-9 ]+", " ", text.lower().replace("β", "beta")).split()
    words = [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith(("us", "ss", "is")) else w for w in words]
    keep = [w for w in words if w not in ("a", "an", "the", "human", "cell", "please", "mammalian", "of", "from")]
    return " ".join(keep or words)


ALIAS = {norm(a): k for k, (name, _, other) in KNOWN.items()
         for a in [k.replace("-", " "), re.sub(r"\(.*?\)", "", name), *re.findall(r"\((.*?)\)", name), *other.split(",")] if norm(a)}

# Cells the site already has, so somebody asking for one can be pointed to it.
ALIAS.update({norm(a): k for k, names in {
    "tcell": "t cell,t lymphocyte,cd8 t cell,lymphocyte", "rbc": "red blood cell,red blood,erythrocyte,blood cell",
    "fibroblast": "fibroblast,skin cell,skin", "lung": "lung cell,lung epithelial,lung,airway cell",
    "neuron": "neuron,nerve cell,brain cell", "ecoli": "e coli,escherichia coli,e coli k 12",
    "plant": "plant cell,leaf cell,plant leaf cell,plant", "mpneumoniae": "mycoplasma,mycoplasma pneumoniae,m pneumoniae",
    "beta_cell": "beta cell,pancreatic beta,islet beta,islet,insulin,pancreatic,pancreas",
    "colon": "colon,colon cell,colon cancer,colorectal cancer,bowel cancer,bowel,colonocyte",
    "tmaritima": "thermotoga,thermotoga maritima,t maritima,hyperthermophile",
}.items() for a in names.split(",")})


class Board:
    def __init__(self, folder, scenes_json):
        self.dir, self.scenes = Path(folder), Path(scenes_json)
        self.recent: dict[str, list] = {}

    # ---- files
    def _lines(self, name):
        try:
            with (self.dir / name).open(encoding="utf-8") as f:
                for ln in f:
                    try:
                        d = json.loads(ln)
                    except ValueError:
                        continue
                    if isinstance(d, dict):
                        yield d
        except OSError:
            return

    def review(self) -> dict:
        try:
            d = json.loads((self.dir / "review.json").read_text())
        except (OSError, ValueError):
            d = {}
        return {"names": {}, "hide": [], "status": {}, **d}

    def save_review(self, d: dict):
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / "review.json.tmp"
        tmp.write_text(json.dumps(d, indent=2, ensure_ascii=False))
        tmp.replace(self.dir / "review.json")

    def key(self, ip: str) -> str:
        """The same visitor gives the same key. The address cannot be read back from it."""
        with LOCK:
            f = self.dir / "salt"
            if not f.exists():
                self.dir.mkdir(parents=True, exist_ok=True)
                f.write_text(secrets.token_hex(32))
            return hmac.new(f.read_text().encode(), ip.encode(), hashlib.sha256).hexdigest()[:20]

    def catalog(self) -> tuple[set, dict]:
        """Cells already in this edition, and the ones the owner has queued."""
        try:
            d = json.loads(self.scenes.read_text())
        except (OSError, ValueError):
            d = {}
        d = {"scenes": d} if isinstance(d, list) else d
        built = {str(s.get("id")) for s in d.get("scenes") or []}
        return built, {r["id"]: r for r in d.get("roadmap") or [] if r.get("id")}

    # ---- what the list says
    def match(self, name: str, review: dict | None = None) -> str | None:
        n, r = norm(name), review or self.review()
        if n in r["names"]:
            return r["names"][n].get("id") if r["names"][n] else None
        return ALIAS.get(n)

    def state(self, ip: str | None = None) -> dict:
        r = self.review()
        built, road = self.catalog()
        backers: dict[str, dict] = {}
        first: dict[str, str] = {}
        waiting = []
        for i, q in enumerate(self._lines("requests.jsonl")):
            if q.get("kind") == "feature":
                continue
            cid = self.match(str(q.get("name", "")), r)
            if cid:
                backers.setdefault(cid, {})[q.get("by") or f"line{i}"] = True
                first.setdefault(cid, str(q.get("time", ""))[:10])
            elif norm(str(q.get("name", ""))) not in r["names"]:
                waiting.append(q)
        for b in self._lines("backs.jsonl"):
            backers.setdefault(str(b.get("id")), {})[str(b.get("by"))] = b.get("on", True) is True
        names = {k: {"name": v[0], "why": v[1]} for k, v in KNOWN.items()}
        names.update({v["id"]: v for v in r["names"].values() if v})
        me = self.key(ip) if ip else None
        out = []
        for cid in dict.fromkeys([*road, *backers]):
            n = sum(1 for on in backers.get(cid, {}).values() if on)
            if cid in built or cid in r["hide"] or (cid not in road and (cid not in names or not (n or cid in first))):
                continue
            info = {**names.get(cid, {}), **road.get(cid, {})}
            out.append({"id": cid, "name": info.get("name", cid), "why": info.get("why", ""), "count": n,
                        "status": r["status"].get(cid) or info.get("status") or "queued",
                        "visitor": cid in first, "since": first.get(cid, ""),
                        "mine": bool(me and backers.get(cid, {}).get(me))})
        out.sort(key=lambda c: (c["status"] != "building", -c["count"], c["name"]))
        return {"cells": out, "waiting": waiting}

    def public(self, ip: str) -> dict:
        s = self.state(ip)
        return {"cells": s["cells"], "waiting": len(s["waiting"])}

    # ---- what visitors can do
    def back(self, ip: str, raw: bytes) -> tuple[int, dict]:
        now = time.time()
        try:
            d = json.loads(raw.decode("utf-8"))
            cid, on = str(d["id"])[:60], d.get("on", True) is True
        except Exception:
            return 400, {"message": "Could not read that."}
        with LOCK:
            hits = [t for t in self.recent.get(ip, []) if now - t < 3600]
            if len(hits) >= 40:
                return 429, {"message": "That is plenty for now. Try again later."}
            if cid not in {c["id"] for c in self.state()["cells"]}:
                return 404, {"message": "That cell is not on the list."}
            f = self.dir / "backs.jsonl"
            if f.exists() and f.stat().st_size > 5_000_000:
                return 507, {"message": "The list is full."}
            with f.open("a", encoding="utf-8") as out:
                out.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now)),
                                      "id": cid, "by": self.key(ip), "on": on}) + "\n")
            self.recent[ip] = [*hits, now]
        return 200, {"message": "Thanks, counted." if on else "Taken back.", **self.public(ip)}

    def said(self, name: str, kind: str) -> str:
        """What to tell somebody who has just suggested this."""
        if kind == "feature":
            return "Thanks! Your idea was saved."
        cid = self.match(name)
        built, _ = self.catalog()
        if cid in built:
            return "Good news: that cell is already here. Look under Change cell."
        on = next((c for c in self.state()["cells"] if c["id"] == cid), None)
        if on:
            others = on["count"] - 1
            return f"Thanks! {on['name']} is on the list" + (f", with {others} other{'s' if others > 1 else ''} behind it." if others > 0 else ".")
        return "Thanks, saved. New names are read by a person before they join the list."

    def metrics(self) -> list[str]:
        s = self.state()
        out = ["# HELP holocyte_suggestions_waiting Suggestions no one has reviewed yet.",
               "# TYPE holocyte_suggestions_waiting gauge", f"holocyte_suggestions_waiting {len(s['waiting'])}",
               "# HELP holocyte_cell_backers People behind each cell on the list.", "# TYPE holocyte_cell_backers gauge"]
        return out + [f'holocyte_cell_backers{{cell="{re.sub(chr(34), "", c["id"])}"}} {c["count"]}' for c in s["cells"]]


def main():
    ap = argparse.ArgumentParser(description="Read and approve suggestions")
    ap.add_argument("--data", default=str(Path(os.environ.get("REQUESTS_FILE", "/data/requests.jsonl")).parent))
    ap.add_argument("--scenes", default=str(Path(os.environ.get("PUBLIC_DIR", "/app/public")) / "scenes.json"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    a = sub.add_parser("approve")
    a.add_argument("text")
    a.add_argument("--name", help="name to show (default: the known cell, or the text itself)")
    a.add_argument("--why", default="")
    a.add_argument("--id")
    h = sub.add_parser("hide")
    h.add_argument("text")
    s = sub.add_parser("status")
    s.add_argument("id")
    s.add_argument("status", choices=STATUSES)
    o = ap.parse_args()
    b = Board(o.data, o.scenes)
    r = b.review()
    if o.cmd == "approve":
        n = norm(o.text)
        cid = o.id or re.sub(r"[^a-z0-9]+", "-", (o.name or o.text).lower()).strip("-")[:50]
        r["names"][n] = {"id": cid, "name": o.name or (KNOWN[cid][0] if cid in KNOWN else o.text), "why": o.why or (KNOWN[cid][1] if cid in KNOWN else "")}
        r["hide"] = [x for x in r["hide"] if x != cid]
    elif o.cmd == "hide":
        if o.text in {c["id"] for c in b.state()["cells"]}:
            r["hide"] = sorted({*r["hide"], o.text})
        else:
            r["names"][norm(o.text)] = None
    elif o.cmd == "status":
        r["status"][o.id] = o.status
    if o.cmd != "list":
        b.save_review(r)
    st = b.state()
    print("On the list:")
    for c in st["cells"]:
        print(f"  {c['count']:3d}  {c['id']:20s} {c['name']}  [{c['status']}]" + (f"  suggested {c['since']}" if c["visitor"] else ""))
    print("Waiting for you:" if st["waiting"] else "Nothing is waiting for you.")
    for q in st["waiting"]:
        print(f"  {q.get('time', '')[:16]}  {q.get('kind')}: {q.get('name')!r}" + (f"  ({q['use'][:120]})" if q.get("use") else ""))


if __name__ == "__main__":
    sys.exit(main())
