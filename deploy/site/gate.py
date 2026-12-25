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
# Each scene gets a real URL a crawler can follow, with its own title, description, canonical
# link and a visible paragraph. The viewer is still one page; these pages serve the same HTML
# with the scene preselected, a <base> so relative assets still resolve, and the SEO block
# rewritten. Text is written from the built scenes, not invented: counts come from
# scene.json "counts.instances".
SITE_URL = os.environ.get("SITE_URL", "https://holocyte.austinseamann.com")

SCENE_PAGES = [
    {"slug": "mycoplasma-pneumoniae", "scene": "mpneumoniae", "name": "Mycoplasma pneumoniae",
     "title": "Mycoplasma pneumoniae in 3D: a whole bacterial cell, molecule by molecule",
     "desc": "A complete 3D model of a Mycoplasma pneumoniae cell: about 127,000 molecules of 624 kinds, "
             "built from PDB and AlphaFold structures at abundances measured by proteomics. Free in your browser.",
     "about": "<p><b>Mycoplasma pneumoniae</b> is one of the smallest free-living bacteria, and small enough "
              "that a whole cell can be modeled molecule by molecule. This scene holds about 127,000 molecules "
              "of 624 kinds inside a cell roughly 700 nm across. Every protein is a real structure from the "
              "<a href=\"https://www.rcsb.org/\">PDB</a> or <a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a>, "
              "present in the numbers that proteomics (<a href=\"https://pax-db.org/\">PaxDb</a>) measured, and "
              "placed in the compartment where it is known or predicted to sit. Because it lacks a cell wall and "
              "carries one of the smallest genomes of any culturable organism, it is a long-standing model for "
              "asking what a cell minimally needs. Cut through it to see the ribosomes and the folded chromosome.</p>"},
    {"slug": "e-coli", "scene": "ecoli", "name": "E. coli",
     "title": "E. coli in 3D: ribosomes, chromosome and plasmid",
     "desc": "An interactive 3D E. coli cell: ribosomes crowding the chromosome, a plasmid loop, and a cytosol "
             "populated from measured protein abundances. Free, in your browser, no sign-up.",
     "about": "<p><b>Escherichia coli</b> is the workhorse of molecular biology, and this scene shows why its "
              "inside is so crowded. The cytosol is populated from measured protein abundances "
              "(<a href=\"https://pax-db.org/\">PaxDb</a>) using structures from the "
              "<a href=\"https://www.rcsb.org/\">PDB</a> and <a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a>, "
              "across 271 kinds of molecule. Follow the coral ribosomes along the edge of the violet chromosome: "
              "in a growing cell, transcription and translation happen at the same time, so ribosomes work on "
              "messenger RNA while it is still being made. The smaller gold loop is a plasmid, the circle of DNA "
              "that carries the genes used in cloning and antibiotic resistance.</p>"},
    {"slug": "neuron", "scene": "neuron", "name": "Neuron",
     "title": "Neuron in 3D: inside a chemical synapse",
     "desc": "Explore a chemical synapse in 3D: synaptic vesicles, the cleft and the postsynaptic density, "
             "built from real protein structures. Free in your browser.",
     "about": "<p>A <b>chemical synapse</b> is where one neuron passes a signal to the next, and almost all of it "
              "happens within a gap about 20 nm wide. This scene enlarges that junction: orange synaptic vesicles "
              "wait above the cleft, each holding thousands of neurotransmitter molecules, and the pink layer "
              "below is the postsynaptic density, the protein mat that holds receptors in place opposite the "
              "release site. Cryo-electron tomography shows vesicles tethered in a loose mesh rather than floating "
              "free, and the scene follows that. Proteins come from the "
              "<a href=\"https://www.rcsb.org/\">PDB</a> and <a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a>, "
              "with the surrounding cytosol populated from measured abundances.</p>"},
    {"slug": "t-cell", "scene": "tcell", "name": "T cell",
     "title": "T cell in 3D: receptors at the cell surface",
     "desc": "A 3D model of the edge of a human CD8 T cell: about 167,000 molecules of 1,153 kinds, including the "
             "T cell receptor, built from real structures at measured abundances. Free in your browser.",
     "about": "<p>A <b>cytotoxic (CD8) T cell</b> is the cell that recognizes and kills infected cells, and it does "
              "so through contact. This scene models the edge of one: about 167,000 molecules of 1,153 kinds, "
              "including the T cell receptor itself and the coreceptors and adhesion proteins around it. Structures "
              "come from the <a href=\"https://www.rcsb.org/\">PDB</a> and "
              "<a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a>, identified through "
              "<a href=\"https://www.uniprot.org/\">UniProt</a>, and each protein appears in the numbers "
              "proteomics measured rather than a number chosen to look right. Zoom to the membrane to see how "
              "densely packed the surface is, and how short the receptor gap is compared with the adhesion proteins "
              "beside it.</p>"},
    {"slug": "lung-epithelium", "scene": "lung", "name": "Lung cell and SARS-CoV-2",
     "title": "SARS-CoV-2 infecting a lung cell, in 3D",
     "desc": "Watch SARS-CoV-2 meet a human lung epithelial cell in 3D: spike, ACE2, the viral envelope and the "
             "crowded cell surface, built from real structures. Free in your browser.",
     "about": "<p>This scene shows a <b>human lung epithelial cell</b> at the moment <b>SARS-CoV-2</b> arrives. "
              "The virion's spike trimers reach toward ACE2, the receptor the virus uses to get in, through a dense "
              "forest of glycocalyx sugars that coats every cell surface and is usually left out of diagrams. "
              "Inside the virion are its RNA genome and the nucleoproteins that package it. Structures come from "
              "the <a href=\"https://www.rcsb.org/\">PDB</a> and "
              "<a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a>. The cell is an illustration: the "
              "placement and timing of the infection steps are schematic, while the molecules themselves are real "
              "structures at realistic sizes.</p>"},
    {"slug": "fibroblast", "scene": "fibroblast", "name": "Fibroblast",
     "title": "Fibroblast in 3D: a cell in its extracellular matrix",
     "desc": "A 3D model of a human dermal fibroblast at its edge, in the collagen matrix it builds: about 251,000 "
             "molecules of 1,131 kinds from real structures. Free in your browser.",
     "about": "<p>A <b>fibroblast</b> is the cell that builds and maintains connective tissue, which means much of "
              "the interesting material is outside it. This scene models the edge of a human dermal fibroblast "
              "together with the <b>extracellular matrix</b> it secretes: about 251,000 molecules of 1,131 kinds. "
              "Structures come from the <a href=\"https://www.rcsb.org/\">PDB</a> and "
              "<a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a> at abundances measured by proteomics. "
              "Fibroblasts are also the usual starting cell for reprogramming into stem cells, and the cell type "
              "most often grown in culture, so this crowded boundary is one of the most studied in biology.</p>"},
    {"slug": "red-blood-cell", "scene": "rbc", "name": "Red blood cell",
     "title": "Red blood cell in 3D: hemoglobin and the membrane skeleton",
     "desc": "A 3D red blood cell at its edge: hemoglobin packed at its real concentration, with band 3 and the "
             "spectrin skeleton. Built from real structures, free in your browser.",
     "about": "<p>The <b>red blood cell</b> is the simplest human cell to model and the most extreme: it has no "
              "nucleus and no mitochondria, and roughly a third of its weight is a single protein. This scene "
              "models its edge with about 264,000 molecules of just 61 kinds, dominated by "
              "<b>hemoglobin</b> at the concentration it genuinely reaches inside the cell, which is why the "
              "interior looks solid rather than sparse. At the membrane sit band 3, the transporter that lets "
              "carbon dioxide be carried as bicarbonate, and the spectrin skeleton that lets the cell fold through "
              "capillaries narrower than itself and spring back. Structures come from the "
              "<a href=\"https://www.rcsb.org/\">PDB</a> and "
              "<a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a>.</p>"},
    {"slug": "plant-cell", "scene": "plant", "name": "Plant cell",
     "title": "Plant cell in 3D: inside the cellulose wall",
     "desc": "Explore a plant cell wall in 3D: cellulose bundles, the enzymes that cut them, and the cytosol "
             "behind. Built from real protein structures, free in your browser.",
     "about": "<p>A <b>plant cell</b> is defined by the wall around it, and this scene enlarges that edge to compare "
              "how the wall is built and how it is broken down. Cellulose bundles give the wall its strength: they "
              "are the most abundant organic polymer on Earth, and the reason plants can stand up without a "
              "skeleton. Alongside them are the enzymes that cut cellulose into sugars, the same chemistry used "
              "industrially to turn plant material into fuel. Behind the wall, the cytosol is populated from "
              "measured protein abundances using structures from the "
              "<a href=\"https://www.rcsb.org/\">PDB</a> and "
              "<a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a>, across 445 kinds of molecule.</p>"},
    {"slug": "heart-muscle-cell", "scene": "cardiomyocyte", "name": "Heart muscle cell",
     "title": "Heart muscle cell in 3D: the filaments behind every heartbeat",
     "desc": "A 3D model of a human heart muscle cell: thick and thin filaments at their measured spacing, "
             "mitochondria, and about 308,000 molecules of 1,191 kinds. Free in your browser.",
     "about": "<p>A <b>heart muscle cell</b> (cardiomyocyte) shortens and relaxes with every beat. Inside, thick "
              "filaments of myosin stand in a honeycomb with thin filaments of actin between them, and the two "
              "slide past each other. About half of the cell is this machinery and a fifth is mitochondria, which "
              "supply the energy. The scene holds about 308,000 molecules of 1,191 kinds, with structures from the "
              "<a href=\"https://www.rcsb.org/\">PDB</a> and "
              "<a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a>, and filament spacing measured by electron microscopy. Small tunnels called T-tubules carry the "
              "signal to contract deep into the cell, and droplets hold fat to burn, drawn molecule by molecule "
              "when you zoom in. The outline of the cell and the path of each part are drawn.</p>"},
    {"slug": "beta-cell", "scene": "beta_cell", "name": "Beta cell",
     "title": "Beta cell in 3D: thousands of insulin granules in one cell",
     "desc": "A 3D model of an insulin-making beta cell with 7,712 granules, placed from an electron microscopy "
             "scan. About 239,000 molecules of 1,163 kinds. Free in your browser.",
     "about": "<p>A <b>beta cell</b> of the pancreas makes insulin, stores it and releases it when sugar in the "
              "blood rises. The outline, nucleus, mitochondria and insulin granules of this one come from a real "
              "beta cell, scanned in 3D inside a mouse islet, because no open scan of a whole human one was found. "
              "The proteins are human, in amounts measured in human beta cells and islets. The scene holds 7,712 "
              "granules, each with a solid core of insulin crystal, and about 239,000 molecules of 1,163 kinds "
              "with structures from the <a href=\"https://www.rcsb.org/\">PDB</a> and "
              "<a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a>. Follow the path from sugar coming in to a granule opening at the "
              "surface.</p>"},
    {"slug": "colon-cancer-cell", "scene": "colon", "name": "Colon cell, healthy and cancerous",
     "title": "Healthy and cancerous colon cell in 3D, side by side",
     "desc": "Switch a human colon cell between healthy and cancerous in 3D. Protein amounts come from both "
             "tissues of the same eight patients. Free in your browser.",
     "about": "<p>This scene shows one <b>colon cell</b> in two states: healthy lining, and cancer. The protein "
              "amounts were measured in both tissues, cut out of the same eight patients, so switching between them "
              "shows what cancer really changes. Color the cell by change to see which proteins go up and which go "
              "down. Around the healthy cell stands the lining of the gut. Around the cancer cell stands a solid "
              "tumor, with cells placed on nuclei from a 3D scan of a patient's tumor grown in gel. Each state "
              "holds more than 130,000 molecules of 1,221 kinds, with structures from the "
              "<a href=\"https://www.rcsb.org/\">PDB</a> and "
              "<a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a>. The blood vessel and immune cells are drawn.</p>"},
    {"slug": "thermotoga-maritima", "scene": "tmaritima", "name": "Thermotoga maritima",
     "title": "Thermotoga maritima in 3D: a microbe that thrives at 80 degrees C",
     "desc": "A whole Thermotoga maritima cell in 3D, a heat-loving bacterium in a loose coat: about 572,000 "
             "molecules of 1,772 kinds. Free in your browser.",
     "about": "<p><b>Thermotoga maritima</b> grows best at about 80 degrees C, and its proteins keep their shape at "
              "heat that would ruin most others. It is named for its toga, a loose outer coat that balloons out at "
              "both ends. This scene is a whole cell with about 572,000 molecules of 1,772 kinds. The size of the "
              "cell and its coat come from cells frozen whole and scanned in 3D, and the protein amounts from cells "
              "growing at 80 degrees C. Structures come from the <a href=\"https://www.rcsb.org/\">PDB</a> and "
              "<a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a>. The curve of the flagellum and the tubes "
              "between the cell and its coat are drawn.</p>"},
    {"slug": "platelet", "scene": "platelet", "name": "Platelet",
     "title": "Platelet in 3D: the cell that plugs a leaking blood vessel",
     "desc": "A 3D model of a resting human platelet with its granules, canals and microtubule coil: about 285,000 "
             "molecules of 869 kinds. Free in your browser.",
     "about": "<p>A <b>platelet</b> is a small disc without a nucleus that drifts through the blood until a vessel "
              "leaks. Then it sticks, empties its granules and helps plug the gap. This scene shows one at rest, "
              "with about 285,000 molecules of 869 kinds and structures from the "
              "<a href=\"https://www.rcsb.org/\">PDB</a> and "
              "<a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a>. Alpha granules hold proteins for repair, and dense granules hold a packed core of ADP, ATP, "
              "calcium, serotonin and polyphosphate. Canals open to the outside, and one long microtubule wound "
              "around the rim keeps the disc flat. The number and size of the parts were measured in 30 real "
              "platelets. Where each one sits is drawn.</p>"},
]
SCENE_BY_SLUG = {s["slug"]: s for s in SCENE_PAGES}


HOME_ABOUT = (
    "<p><b>Holocyte</b> builds whole cells from real structural data and draws them in your browser. "
    "Every protein, ribosome and DNA segment is a measured or predicted structure from the "
    "<a href=\"https://www.rcsb.org/\">PDB</a> and <a href=\"https://alphafold.ebi.ac.uk/\">AlphaFold DB</a>, "
    "identified through <a href=\"https://www.uniprot.org/\">UniProt</a> and present in the numbers that "
    "proteomics (<a href=\"https://pax-db.org/\">PaxDb</a>) measured, so the crowding you see is the "
    "crowding that is there. Free to use, and open source.</p>"
)


def cell_nav(current: str = "") -> str:
    """Ordinary links between the cell pages, so they are reachable without running JavaScript."""
    items = "".join(
        f'<li><a href="/cell/{s["slug"]}">{html.escape(s["name"])}</a></li>'
        for s in SCENE_PAGES if s["slug"] != current)
    return f'<nav class="cell-nav"><p>Other cells</p><ul>{items}</ul></nav>'


def _esc(s: str) -> str:
    return html.escape(s, quote=True)


def seo_block(title: str, desc: str, url: str) -> str:
    return (
        f"<title>{_esc(title)}</title>\n"
        f'<meta name="description" content="{_esc(desc)}">\n'
        f'<link rel="canonical" href="{url}">\n'
        f'<meta property="og:title" content="{_esc(title)}">\n'
        f'<meta property="og:description" content="{_esc(desc)}">\n'
        f'<meta property="og:url" content="{url}">\n'
        f'<meta property="og:type" content="website">\n'
        f'<meta property="og:image" content="{SITE_URL}/og.png">\n'
        f'<meta property="og:image:width" content="1200">\n'
        f'<meta property="og:image:height" content="630">\n'
        f'<meta name="twitter:card" content="summary_large_image">\n'
        '<script type="application/ld+json">\n'
        + json.dumps({
            "@context": "https://schema.org", "@type": "SoftwareApplication", "name": "Holocyte",
            "description": desc, "url": url, "applicationCategory": "EducationalApplication",
            "operatingSystem": "Web browser",
            "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"},
            "author": {"@type": "Person", "name": "Austin Seamann", "url": "https://www.austinseamann.com"},
        }, indent=2)
        + "\n</script>"
    )


def scene_page(slug: str) -> bytes | None:
    """The viewer, with one scene preselected and its own head tags and description."""
    s = SCENE_BY_SLUG.get(slug)
    if not s:
        return None
    try:
        page = (PUBLIC / "index.html").read_text(encoding="utf-8")
    except OSError:
        return None
    url = f"{SITE_URL}/cell/{slug}"
    start, end = page.find("<!--SEO-->"), page.find("<!--/SEO-->")
    if start < 0 or end < 0:
        return None
    head = (
        '<base href="/">\n'
        + seo_block(s["title"], s["desc"], url)
        + f'\n<script>window.HOLOCYTE_SCENE={json.dumps(s["scene"])};</script>'
    )
    page = page[:start] + head + page[end + len("<!--/SEO-->"):]
    # Fill the visible panel. It is ordinary markup, shown to everyone, not crawler-only text.
    data = f'evidence/{s["scene"]}.html'
    data = f'<p><a href="/{data}">See the real data behind this cell</a></p>' if (PUBLIC / data).is_file() else ""
    page = page.replace(
        '<details id="aboutCell" hidden><summary>About this cell</summary><div id="aboutCellText"></div></details>',
        f'<details id="aboutCell"><summary>About this cell</summary><div id="aboutCellText">{s["about"]}{data}{cell_nav(slug)}</div></details>',
        1)
    return page.encode("utf-8")


def home_page() -> bytes | None:
    """The landing page, with the same visible description and links the cell pages carry."""
    try:
        page = (PUBLIC / "index.html").read_text(encoding="utf-8")
    except OSError:
        return None
    return page.replace(
        '<details id="aboutCell" hidden><summary>About this cell</summary><div id="aboutCellText"></div></details>',
        f'<details id="aboutCell"><summary>About Holocyte</summary>'
        f'<div id="aboutCellText">{HOME_ABOUT}{cell_nav()}</div></details>',
        1).encode("utf-8")


def robots_txt() -> bytes:
    return (f"User-agent: *\nAllow: /\nDisallow: /api/\n\nSitemap: {SITE_URL}/sitemap.xml\n").encode()


def sitemap_xml() -> bytes:
    try:
        stamp = time.strftime("%Y-%m-%d", time.gmtime((PUBLIC / "index.html").stat().st_mtime))
    except OSError:
        stamp = time.strftime("%Y-%m-%d", time.gmtime())
    urls = [(SITE_URL + "/", "1.0")] + [(f"{SITE_URL}/cell/{s['slug']}", "0.8") for s in SCENE_PAGES]
    urls += [(f"{SITE_URL}/evidence/{f.name}", "0.6") for f in sorted((PUBLIC / "evidence").glob("*.html"))]
    body = "".join(
        f"  <url><loc>{u}</loc><lastmod>{stamp}</lastmod><priority>{pr}</priority></url>\n"
        for u, pr in urls)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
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
        if path.startswith("/cell/"):
            body = scene_page(path[len("/cell/"):].strip("/"))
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
        if path in ("/", "/index.html"):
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
