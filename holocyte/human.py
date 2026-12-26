"""Human region manifest (first case: a CD8 T cell edge).

Sources: UniProt reviewed human proteome (TSV with features), Human Protein Atlas subcellular
locations, PaxDb CD8 T-cell abundance, AlphaFold DB models, PDB complexes. Each protein's
locations become a distribution over the region's compartments; proteins that live elsewhere
(nucleus, Golgi, vesicles...) keep that share as "elsewhere" and are not placed. The most abundant
proteins per compartment are kept; the scene step turns relative abundance into counts from each
compartment's protein density (volumes) or area occupancy (membranes).
"""
from __future__ import annotations

import collections
import io
import re
import time
import zipfile
from pathlib import Path

from . import assemblies
from . import manifest as BM
from . import predict
from .http import CachedClient
from .sources import alphafold, paxdb, pdb


def read_copies_table(path: Path) -> tuple[dict, dict]:
    """Copies per cell measured for one cell state, keyed by every accession a row names.

    The file is written by scripts/measure_colon_proteome.py: gene, accessions, share of protein
    mass in ppm, copies per cell. Its gene names are the source's own and may be old aliases, so
    only the accessions are used to match; the build takes the gene name from UniProt.
    """
    rows, head = {}, {"source": "", "method": "", "file": path.name, "order": []}
    for line in path.read_text().splitlines():
        if line.startswith("#"):
            k, _, v = line[1:].partition(":")
            head[k.strip()] = v.strip()
            continue
        f = line.split("\t")
        if len(f) < 4 or f[0] == "gene":
            continue
        accs = [a.strip() for a in f[1].split(";") if a.strip()]
        rec = {"ppm": float(f[2]), "copies": float(f[3]), "gene": f[0], "accessions": accs}
        head["order"].append(accs)
        for acc in accs:
            rows.setdefault(acc, rec)
    return rows, head

UNIPROT_FIELDS = ("accession,id,gene_primary,protein_name,length,mass,sequence,cc_subcellular_location,"
                  "ft_transmem,ft_topo_dom,ft_signal,ft_lipid,ft_carbohyd,ft_transit,keyword,xref_string,"
                  "xref_pdb,reviewed")
BODIES = ("lysosome", "endosome", "peroxisome", "coated_vesicle", "caveola", "joint", "dyad")       # drawn by the viewer, holocyte/macro.py
REGION_COMPARTMENTS = ("extracellular", "plasma_membrane", "cortex", "cytosol", "er_membrane", "er_lumen",
                       "mito_outer_membrane", "mito_ims", "mito_inner_membrane", "mito_matrix", "nucleus",
                       "granule", "golgi", "dense", "z_disk", "m_band", "granule_membrane", *BODIES)
MEMBRANES = ("plasma_membrane", "er_membrane", "mito_outer_membrane", "mito_inner_membrane", "dense", "granule_membrane", *BODIES)


# ---------------------------------------------------------------- UniProt TSV
def fetch_uniprot_tsv(client: CachedClient) -> tuple[list[dict], dict]:
    t = client.get_text("https://rest.uniprot.org/uniprotkb/stream",
                        params={"query": "organism_id:9606 AND reviewed:true", "format": "tsv",
                                "fields": UNIPROT_FIELDS}, timeout=600)
    meta = client.last_meta
    lines = t.splitlines()
    head = lines[0].split("\t")
    rows = [dict(zip(head, ln.split("\t"))) for ln in lines[1:] if ln]
    return rows, {"source": "UniProtKB reviewed, organism 9606 (TSV stream)",
                  "release": meta.get("headers", {}).get("X-UniProt-Release", ""),
                  "retrieved": meta.get("fetched", "")}


def _spans(text: str, tag: str) -> list[list]:
    out = []
    for m in re.finditer(tag + r' (\d+)(?:\.\.(\d+))?;?\s*(?:/note="([^"]*)")?', text or ""):
        lo = int(m.group(1))
        hi = int(m.group(2) or lo)
        out.append([lo, hi, m.group(3) or ""])
    return out


def parse_row(r: dict) -> dict:
    g = lambda k: r.get(k, "")  # noqa: E731
    loc_text = g("Subcellular location [CC]")
    # Free-text notes name places a protein only visits, and "[Isoform 2]: " may stand before a place.
    places = re.sub(r"Note=.*?(?=SUBCELLULAR LOCATION: |$)", "", loc_text, flags=re.S)
    locs = re.findall(r"(?:SUBCELLULAR LOCATION: |\. )(?:\[[^\]]*\]: )?([A-Z][^.;{]*)", places)
    return {
        "accession": g("Entry"), "entry_name": g("Entry Name"), "gene": g("Gene Names (primary)").split(";")[0].strip(),
        "name": g("Protein names").split(" (")[0], "length": int(g("Length") or 0), "mass_da": int(g("Mass") or 0),
        "sequence": g("Sequence"), "loc_text": loc_text, "locations": [l.strip() for l in locs],
        "transmembrane": _spans(g("Transmembrane"), "TRANSMEM"), "topo_domains": _spans(g("Topological domain"), "TOPO_DOM"),
        "signal": _spans(g("Signal peptide"), "SIGNAL"), "lipidation": _spans(g("Lipidation"), "LIPID"),
        "glycosylation": _spans(g("Glycosylation"), "CARBOHYD"), "transit": _spans(g("Transit peptide"), "TRANSIT"),
        "keywords": [k.strip() for k in g("Keywords").split(";") if k.strip()],
        "string": [s for s in g("STRING").split(";") if s], "pdb_ids": [s for s in g("PDB").split(";") if s],
        "reviewed": True, "pdb": [],
    }


# ---------------------------------------------------------------- HPA
def fetch_hpa(client: CachedClient) -> tuple[dict, dict]:
    b = client.get_bytes("https://www.proteinatlas.org/download/tsv/subcellular_location.tsv.zip", timeout=600)
    meta = client.last_meta
    z = zipfile.ZipFile(io.BytesIO(b))
    lines = z.read(z.namelist()[0]).decode().splitlines()
    head = lines[0].split("\t")
    out = {}
    for ln in lines[1:]:
        r = dict(zip(head, ln.split("\t")))
        out[r["Gene name"]] = {"main": [x for x in r.get("Main location", "").split(";") if x],
                               "additional": [x for x in r.get("Additional location", "").split(";") if x],
                               "reliability": r.get("Reliability", ""),
                               "extracellular": r.get("Extracellular location", "")}
    return out, {"source": "Human Protein Atlas subcellular_location.tsv", "retrieved": meta.get("fetched", "")}


# ---------------------------------------------------------------- locations -> compartments
def location_to_compartment(text: str, has_tm: bool) -> str:
    t = text.lower()
    if "mitochondri" in t:
        if "inner membrane" in t:
            return "mito_inner_membrane"
        if "outer membrane" in t:
            return "mito_outer_membrane"
        if "intermembrane" in t:
            return "mito_ims"
        return "mito_inner_membrane" if has_tm else "mito_matrix"
    if "endoplasmic reticulum" in t or "sarcoplasmic reticulum" in t:
        if "lumen" in t:
            return "er_lumen"
        return "er_membrane" if has_tm or "membrane" in t else "er_lumen"
    if "nucle" in t or "chromosome" in t or "kinetochore" in t:
        return "nucleus"
    if "golgi" in t:
        return "golgi"
    # secretory granules and lysosomes (lumen): the cytotoxic granules of T and NK cells
    if ("cytolytic granule" in t or "cytoplasmic granule" in t or "lysosome" in t) and "membrane" not in t:
        return "granule"
    if any(k in t for k in ("vesicle", "endosome", "lysosome", "peroxisome", "centrosome", "centriolar", "cilium",
                            "cilia", "midbody", "basal body", "lipid droplet", "cytoplasmic bodies",
                            "rods & rings", "aggresome", "mitotic", "spindle", "secretory granule", "melanosome")):
        return "elsewhere"
    if any(k in t for k in ("cell cortex", "actin filament", "focal adhesion", "cell junction", "stress fiber",
                            "lamellipodium", "filopodium", "ruffle", "microvillus", "uropod")):
        return "plasma_membrane" if has_tm else "cortex"
    if any(k in t for k in ("cell membrane", "plasma membrane", "cell surface", "cell projection")):
        return "plasma_membrane" if has_tm or "membrane" in t else "cortex"
    if "secreted" in t or "extracellular" in t:
        return "extracellular"
    if "microtubule" in t or "cytoskeleton" in t or "intermediate filament" in t:
        return "cytosol"
    if "cytoplasm" in t or "cytosol" in t:
        return "cytosol"
    if "membrane" in t:
        return "plasma_membrane" if has_tm else "cytosol"
    return "elsewhere"


def compartment_distribution(p: dict, hpa: dict | None) -> tuple[dict, str, float]:
    """{compartment: weight} normalized, with a source label and a confidence."""
    has_tm = bool(p["transmembrane"])
    w = collections.Counter()
    srcs = []
    for l in p["locations"]:
        w[location_to_compartment(l, has_tm)] += 1.0
    if p["locations"]:
        srcs.append("UniProt")
    if hpa:
        scale = 0.3 if hpa["reliability"] == "Uncertain" else 1.0
        for l in hpa["main"]:
            w[location_to_compartment(l, has_tm)] += 1.0 * scale
        for l in hpa["additional"]:
            w[location_to_compartment(l, has_tm)] += 0.5 * scale
        if hpa["main"] or hpa["additional"]:
            srcs.append(f"HPA ({hpa['reliability']})")
    if not w:
        pr = predict.predict(p["sequence"], "eukaryote")
        lab = {"plasma_membrane": "plasma_membrane", "extracellular": "extracellular", "er_lumen": "er_lumen",
               "er_membrane": "er_membrane", "mito_matrix": "mito_matrix", "mito_inner_membrane": "mito_inner_membrane",
               "cytosol": "cytosol", "nucleus": "nucleus", "peroxisome": "elsewhere"}.get(pr["label"], "cytosol")
        return {lab: 1.0}, "predicted from sequence: " + "; ".join(pr["evidence"]), pr["confidence"]
    # "Mitochondria" alone does not say which membrane. A named one decides, and a protein that UniProt
    # puts in another membrane (the ER calcium channels sit beside mitochondria) stays there.
    if has_tm:
        said = p["locations"] + (hpa["main"] + hpa["additional"] if hpa else [])
        vague = [l for l in said if "mitochondri" in l.lower() and not re.search("inner|outer|inter", l.lower())]
        named = {location_to_compartment(l, True) for l in p["locations"] if l not in vague}
        side = [c for c in ("mito_inner_membrane", "mito_outer_membrane") if c in named]
        if vague and "mito_inner_membrane" not in named and (side or named & {"er_membrane", "plasma_membrane", "golgi"}):
            moved = w.pop("mito_inner_membrane", 0.0)
            if side:
                w[side[0]] += moved
    # A soluble protein needs a signal peptide to get inside the ER. Without one, "endoplasmic reticulum" means its outer
    # face or a passing visit, so that share goes to the protein's other homes, or to the cytosol if it has none.
    if w.get("er_lumen") and not has_tm and not p["signal"] and not any("lumen" in l.lower() for l in p["locations"]):
        moved, homes = w.pop("er_lumen"), {k: w[k] for k in ("nucleus", "cytosol", "mito_matrix", "cortex") if w.get(k)}
        for k, v in (homes or {"cytosol": 1.0}).items():
            w[k] += moved * v / (sum(homes.values()) or 1.0)
    tot = sum(w.values())
    conf = 0.8 if "UniProt" in srcs and len(srcs) > 1 else 0.7
    return {k: v / tot for k, v in w.items()}, " + ".join(srcs), conf


def membrane_mode(p: dict, comp: str) -> str:
    """How a plasma-membrane protein sits: integral, gpi (outer leaflet), inner_lipid, peripheral."""
    lip = " ".join(x[2] for x in p["lipidation"]).lower()
    if comp != "plasma_membrane" or p["transmembrane"]:
        return "integral" if p["transmembrane"] else "peripheral"
    if "gpi" in lip:
        return "gpi"
    if "palmitoyl" in lip or "myristoyl" in lip or "farnesyl" in lip or "geranylgeranyl" in lip:
        return "inner_lipid"
    return "peripheral"


# ---------------------------------------------------------------- build
def build(cfg: dict, root: Path, log=print) -> dict:
    client = CachedClient(root / cfg["paths"]["cache"], offline=cfg.get("offline", False))
    rows, up_prov = fetch_uniprot_tsv(client)
    prots = [parse_row(r) for r in rows]
    log(f"UniProt: {len(prots)} reviewed human proteins")
    hpa, hpa_prov = fetch_hpa(client)
    log(f"HPA: {len(hpa)} genes with subcellular data")
    pax, pax_hdr = ({}, None)
    if cfg["abundance"].get("paxdb_dataset"):  # a cell may instead give copies per cell (config [[proteins]])
        pax, pax_hdr = paxdb.fetch_dataset(client, 9606, cfg["abundance"]["paxdb_dataset"])
        log(f"PaxDb {cfg['abundance']['paxdb_dataset']}: {len(pax)} proteins")
    states, state_hdr = {}, {}
    for name, fn in (cfg["abundance"].get("copies_table") or {}).items():
        states[name], state_hdr[name] = read_copies_table(root / fn)
        log(f"copies per cell, {name}: {len(states[name])} accessions from {fn}")
    state = cfg["abundance"].get("state")
    if states and state not in states:
        raise ValueError(f"abundance.state must be one of {sorted(states)}")
    # A measured row is one protein group: its peptides could belong to any member, so the copies are
    # one protein's, not each member's. The first member this proteome has takes them and the rest are
    # named beside it. Without this, an actin row would be counted once as ACTB and again as ACTA1.
    owner = {}
    if states:
        known = {p["accession"] for p in prots}
        for accs in state_hdr[state].get("order", []):
            first = next((a for a in accs if a in known), None)
            if first:
                owner[first] = [a for a in accs if a in known and a != first]
        log(f"copies per cell: {len(owner)} protein groups, "
            f"{sum(len(v) for v in owner.values())} further members named but not counted")
    ecm, ecm_hdr = ({}, None)
    if cfg["abundance"].get("ecm_dataset"):  # matrix proteins: tissue proteomics, not cultured cells
        ecm, ecm_hdr = paxdb.fetch_dataset(client, 9606, cfg["abundance"]["ecm_dataset"])
        log(f"PaxDb {cfg['abundance']['ecm_dataset']} (extracellular matrix): {len(ecm)} proteins")

    sel = cfg["selection"]
    # Proteins the cell's story needs. The filters below are written to keep a compartment from being
    # crowded by proteins that only visit it; these are kept anyway, in the one place most of each is.
    # Without this a protein that lives in four places at once, as beta-catenin and EGFR do, is thrown
    # out of all of them, and so is any protein too scarce to clear the abundance floor.
    always = set(sel.get("always", []))
    mcopies: dict[str, dict] = {}
    from . import macro
    in_bodies, in_joints = macro.bodies(cfg), macro.joint_genes(cfg)
    rows_by_comp = collections.defaultdict(list)
    info = {}
    by_gene = {}
    for p in prots:
        by_gene.setdefault(p["gene"], p)
    for p in prots:
        ppm = next((pax[s]["ppm"] for s in p["string"] if s in pax), None)
        measured = states.get(state, {}).get(p["accession"]) if p["accession"] in owner else None
        if states:
            # Selection ranks proteins by this state's own share, so a protein that matters in one
            # state is not dropped because the other state is quiet. Both states are carried along.
            other = max((states[k][p["accession"]]["ppm"] for k in states if p["accession"] in states[k]),
                        default=0.0) if measured else 0.0
            ppm = max(measured["ppm"] if measured else 0.0, other) or None
            if measured:
                # Counts come from this state's copies per cell; selection above used the larger of
                # the states, so both builds hold the same proteins and can be compared copy for copy.
                mcopies[p["accession"]] = measured
        ppm_ecm = next((ecm[s]["ppm"] for s in p["string"] if s in ecm), None)
        if (ppm is None or ppm < sel["min_ppm"]) and (ppm_ecm is None or ppm_ecm < sel["min_ppm"]) \
                and p["gene"] not in always:
            continue
        if p["gene"] in sel.get("exclude_genes", []) or \
                any(p["gene"].startswith(x) for x in sel.get("exclude_gene_prefixes", [])):
            continue  # common proteomics contaminants (keratins, serum proteins)
        dist, src, conf = compartment_distribution(p, hpa.get(p["gene"]))
        gcfg = (cfg.get("templates") or {}).get("granule") or {}
        if p["gene"] in gcfg.get("genes", []):  # known granule cargo (literature), e.g. granulysin, whose
            dist, src, conf = {"granule": 1.0}, "config templates.granule.genes", 0.9  # UniProt note is free text
        if p["gene"] in ((cfg.get("templates") or {}).get("dense") or {}).get("genes", []):
            dist, src, conf = {"dense": 1.0}, "config templates.dense.genes", 0.8
        body = next((b for b in in_bodies if p["gene"] in in_bodies[b]["genes"]), None)
        if body and "config" not in src:
            dist, src, conf = {body: 1.0}, "config/bodies.toml", 0.8
        if p["gene"] in in_joints:
            dist, src, conf = {"joint": 1.0}, "config macro.joints", 0.8
        for part, comp in (("lumen", "granule"), ("membrane", "granule_membrane")):     # a beta cell's insulin granule
            if p["gene"] in ((cfg.get("templates") or {}).get("insulin") or {}).get(part, []):
                dist, src, conf = {comp: 1.0}, f"config templates.insulin.{part}", 0.8
        if (cfg.get("templates") or {}).get("insulin") and "granule" in dist and "config" not in src:
            dist = dict(dist)                   # lysosomes and other granules are not insulin granules
            dist["elsewhere"] = dist.get("elsewhere", 0.0) + dist.pop("granule")
        for part in ("z_disk", "m_band"):       # structural proteins of the sarcomere, built into its lattice
            if p["gene"] in ((cfg.get("templates") or {}).get("sarcomere") or {}).get(part, []):
                dist, src, conf = {part: 1.0}, f"config templates.sarcomere.{part}", 0.8
        if p["gene"] in sel.get("places", {}):   # one known place, where the annotations spread it over several
            dist, src, conf = {sel["places"][p["gene"]]: 1.0}, "config selection.places", 0.8
        info[p["accession"]] = (p, ppm or ppm_ecm, dist, src, conf)
        put = []
        for c, f in dist.items():
            base = (ppm_ecm if (ecm and c == "extracellular") else ppm) or 0.0
            # a protein joins a compartment only if a real share of it lives there, so very
            # abundant proteins with a minor annotation (e.g. "secreted") do not crowd it
            if c in REGION_COMPARTMENTS and f >= sel.get("min_fraction", {}).get(c, sel.get("min_fraction_default", 0.2)):
                if base > 0:
                    rows_by_comp[c].append((base * f, p["accession"]))
                    put.append(c)
        if p["gene"] in always and not put:
            here = [c for c in dist if c in REGION_COMPARTMENTS]
            if here and (ppm or 0) > 0:
                c = max(here, key=lambda k: dist[k])
                rows_by_comp[c].append((ppm * dist[c], p["accession"]))
    # Explicit copies per cell (config [[proteins]]). Some cells have no proteomics dataset but a
    # composition published as copies per cell; the red cell is the clearest case. These entries bypass
    # the PaxDb filters entirely and carry their own citation.
    forced = {}
    for pc in cfg.get("proteins", []):
        g = pc["gene"]
        p = by_gene.get(g)
        if p is None:
            log(f"  config protein {g}: no reviewed UniProt entry, skipped")
            continue
        comp = pc["compartment"]
        conf = float(pc.get("confidence", 0.7))
        info[p["accession"]] = (p, None, {comp: 1.0}, f"config proteins[] ({pc.get('source', 'literature')})", conf)
        # a count scales with membrane area for anything in or on the bilayer, with volume otherwise
        scale = pc.get("scale") or ("area" if comp in MEMBRANES or comp in ("cortex", "gpi_anchored", "pm_inner") else "volume")
        forced[p["accession"]] = {"comp": comp, "copies": float(pc["copies"]), "source": pc.get("source", "literature"),
                                  "note": pc.get("note", ""), "confidence": conf, "scale": scale, "region_min": pc.get("region_min", 0)}
    if forced:
        log(f"copies per cell from config: {len(forced)} proteins")
    # A published complex uses up part of each member's published copies.
    for cx in cfg.get("complexes", []):
        if cx.get("debit_members") and cx.get("copies"):
            ent = assemblies.entities(client, cx["pdb"])
            for acc, n in assemblies.chain_counts(client, {"url": assemblies.URL.format(cx["pdb"])}, ent).items():
                if acc in forced:
                    forced[acc]["copies"] = max(0.0, forced[acc]["copies"] - n * float(cx["copies"]))
                    forced[acc]["note"] += f" {n * int(cx['copies']):,} more copies sit in the {cx['name'].lower()}."
    # complex members are represented by their complexes
    members = {}
    for cx in cfg.get("complexes", []):
        for acc, (p, *_rest) in info.items():
            locs = " ".join(p["locations"])
            hit = (("members_keyword" in cx and cx["members_keyword"] in p["keywords"]
                    and cx.get("members_exclude_location", "@@") not in locs)
                   or any(p["gene"].startswith(g) for g in cx.get("members_gene_prefix", []))
                   or p["gene"] in cx.get("members_genes", []))
            if hit:
                members.setdefault(cx["id"], []).append(acc)
    member_set = {a for v in members.values() for a in v}
    # The shared assembly registry, limited to what this cell's own proteomics detected.
    shared = []
    lattice = set()
    if cfg.get("assemblies", {}).get("shared", not forced):
        detected = {p["gene"]: (acc, ppm, p["mass_da"]) for acc, (p, ppm, *_rest) in info.items()
                    if ppm and p["gene"] and acc not in member_set and acc not in forced}
        taken = {c["id"] for c in cfg.get("complexes", [])}
        shared, absorbed = assemblies.select(client, detected, skip=taken, log=log, macro=macro.parts(cfg))
        lattice = {a for c in shared for a in c["lattice"]}
        for c in shared:
            mem = [states[k].get(a) for k in states for a in c.get("members", [])]
            if not any(mem) or len(states) < 2:
                continue
            # the smallest member sets the count: a complex needs one of each
            # (genes that can stand in for each other are added up first)
            per = {k: min((sum(states[k][a]["copies"] for a in g if a in states[k] and a in owner) for g in c["slots"].values()
                           if any(a in states[k] and a in owner for a in g)), default=0.0) for k in states}
            if not all(per.values()):
                continue
            c["abundance"] = dict(c["abundance"], copies_by_state=per, state=state,
                                  measured_copies_per_cell=per[state],
                                  measured_with=[a for a in c["members"]],
                                  source=state_hdr[state].get("source", ""),
                                  method="smallest measured subunit, which sets how many complexes there can be")
        member_set |= absorbed
        log(f"shared assemblies: {len(shared)} complexes stand in for {len(absorbed)} single chains")

    comp_ppm = {(a, c): x for c, lst in rows_by_comp.items() for x, a in lst}
    keep = {}
    coverage = {}
    for c, lst in rows_by_comp.items():
        lst.sort(reverse=True)
        total = sum(x for x, _ in lst)
        cap = sel["max_per_compartment"].get(c, 100)
        acc_sum, n = 0.0, 0
        for x, a in lst:
            if a in member_set:
                continue
            if n >= cap or acc_sum >= sel.get("coverage_by", {}).get(c, sel["coverage"]) * total:
                break
            keep.setdefault(a, set()).add(c)
            acc_sum += x
            n += 1
        for x, a in lst[n:]:  # known players the cell is explained with, kept at their measured abundance
            if info[a][0]["gene"] in sel.get("always", []) and a not in member_set and c not in keep.get(a, ()):
                keep.setdefault(a, set()).add(c)
                acc_sum += x
                n += 1
        coverage[c] = {"kept": n, "candidates": len(lst), "abundance_share": round(acc_sum / total, 3) if total else 0}
        log(f"  {c:20s} kept {n:4d} of {len(lst):5d} ({coverage[c]['abundance_share']:.0%} of its abundance)")

    for acc, f in forced.items():
        keep.setdefault(acc, set()).add(f["comp"])
    log(f"structures for {len(keep)} proteins (AlphaFold DB) ...")
    entries = []
    t0 = time.time()
    for i, (acc, comps) in enumerate(sorted(keep.items())):
        p, ppm, dist, src, conf = info[acc]
        st = BM.structure_record(client, p, cfg)
        soluble = not (set(comps) & set(MEMBRANES))
        # An experimental homomer in the native state beats a predicted dimer. AlphaFold DB's
        # complex set stops at two chains, so tetramers and larger rings only exist here.
        exp = assemblies.homomer_structure(acc, 3) if acc not in lattice else None
        if exp:
            st = dict(exp, monomer_alternative=st.get("id"))
        elif acc in lattice:
            pass
        elif cfg["structures"].get("afdb_homo_oligomers") and soluble:
            ho = alphafold.homo_oligomer(client, acc, cfg["structures"].get("min_iptm", 0.75))
            if ho:
                c, pr = ho["complex"], ho["prediction"]
                st = {"source": "AlphaFold DB (complex)", "id": c["modelEntityId"], "chain": "*",
                      "version": f"v{c.get('latestVersion', '')}", "tool": pr.get("toolUsed", ""),
                      "provider": c.get("providerId", ""), "oligomer": ho["n"],
                      "oligomeric_state": c.get("oligomericState", ""), "iptm": c.get("complexPredictionAccuracy_ipTM"),
                      "pdockq": c.get("complexPredictionAccuracy_pDockQ"), "mean_plddt": c.get("globalMetricValue"),
                      "url": pr["cifUrl"], "coverage": 1.0, "monomer_alternative": st.get("id"),
                      "confidence": round(min(1.0, (c.get("globalMetricValue") or 0) / 100 * 0.5 +
                                              (c.get("complexPredictionAccuracy_ipTM") or 0) * 0.5), 3),
                      "needs_attention": False}
            else:
                exp = assemblies.homomer_structure(acc)
                if exp:
                    st = dict(exp, monomer_alternative=st.get("id"))
        elif not soluble:
            exp = assemblies.homomer_structure(acc)
            if exp:
                st = dict(exp, monomer_alternative=st.get("id"))
        if p["gene"] in assemblies.grafts() and st["source"] == "AlphaFold DB" and not soluble:
            st = dict(st, graft=assemblies.grafts()[p["gene"]])
        for c in sorted(comps):
            sid = f"{acc}" if len(comps) == 1 else f"{acc}@{c}"
            mode = membrane_mode(p, c) if c in MEMBRANES else None
            loc_comp = {"gpi": "gpi_anchored", "inner_lipid": "pm_inner", "peripheral": "pm_inner"}.get(mode, c) \
                if c == "plasma_membrane" else c
            entries.append({
                "accession": sid, "uniprot": acc, "entry_name": p["entry_name"], "gene": p["gene"], "locus": "",
                "name": p["name"], "kind": "protein", "length": p["length"], "mass_da": p["mass_da"],
                "localization": {"compartment": loc_comp, "region_compartment": c, "fraction": round(dist[c], 3),
                                 "distribution": {k: round(v, 3) for k, v in dist.items()},
                                 "source": src, "confidence": conf, "membrane_mode": mode,
                                 "n_tm": len(p["transmembrane"]),
                                 **({"way_in": "signal peptide" if p["signal"] else "transmembrane" if p["transmembrane"] else
                                     "UniProt names the lumen" if any("lumen" in l.lower() for l in p["locations"]) else
                                     src if not p["locations"] or "config" in src else None} if c == "er_lumen" else {})},
                "abundance": ({"ppm": None, "ppm_in_compartment": None,
                               "copies_per_cell": forced[acc]["copies"],
                               "source": f"copies per cell: {forced[acc]['source']}",
                               "method": "published copies per cell; region counts from the region's share of cell volume or membrane area",
                               "note": forced[acc]["note"], "confidence": forced[acc]["confidence"],
                               "scale": forced[acc]["scale"], "region_min": forced[acc]["region_min"]}
                              if acc in forced else
                              {"ppm": round(mcopies[acc]["ppm"], 3), "ppm_in_compartment": round(mcopies[acc]["ppm"] * dist[c], 3),
                               # Counts follow this state's share of its compartment, as in any other cell. The
                               # measured copies per cell ride along for the panel and the comparison; the source
                               # assumed one cell volume for both states, so they compare composition, not size.
                               "copies_per_cell": None, "measured_copies_per_cell": mcopies[acc]["copies"],
                               "state": state,
                               **({"copies_by_state": {k: states[k][acc]["copies"] for k in states if acc in states[k]}} if len(states) > 1 else {}),
                               "measured_with": owner.get(acc, []),
                               "ppm_by_state": {k: states[k][acc]["ppm"] for k in states if acc in states[k]},
                               "source": state_hdr[state].get("source", ""),
                               "method": state_hdr[state].get("method", "") + "; region counts from this state's share of the compartment",
                               "confidence": 0.7}
                              if acc in mcopies else
                              {"ppm": ppm, "ppm_in_compartment": 0.0 if acc in lattice else round(comp_ppm[(acc, c)], 3),
                              "copies_per_cell": None,
                              "source": f"PaxDb {cfg['abundance']['ecm_dataset'] if (ecm and c == 'extracellular') else cfg['abundance']['paxdb_dataset']}",
                              "method": "relative abundance in compartment; counts from compartment density at scene time",
                              "confidence": 0.6}),
                "structure": st,
                "membrane": ({"type": mode, "orientation": {"source": "computed", "method":
                              "TM-span axes + UniProt topology"}} if mode == "integral" else
                             {"type": mode} if mode else None),
                "glycans": {"sites": [{"position": s[0], "type": s[2]} for s in p["glycosylation"]],
                            "source": "UniProt CARBOHYD features", "mode": cfg["glycans"]["mode"]},
                "features": {"transmembrane": p["transmembrane"], "topological_domains": p["topo_domains"],
                             "signal": p["signal"], "lipidation": p["lipidation"], "transit": p["transit"]},
                "keywords": p["keywords"],
                **({"wall_part": True} if acc in lattice else {}),
            })
        if (i + 1) % 100 == 0:
            log(f"  {i + 1}/{len(keep)} ({time.time() - t0:.0f}s, fetched {client.stats['fetches']})")

    complexes = []
    for cx in cfg.get("complexes", []):
        mem = members.get(cx["id"], [])
        ppms = sorted(info[a][1] for a in mem)
        med = ppms[len(ppms) // 2] if ppms else 0.0
        ent = pdb.entry(client, cx["pdb"]) or {}
        mchains = membrane_chains(client, cx) if cx.get("membrane_entity_terms") else []
        membrane = {"type": "integral"} if cx["compartment"] in MEMBRANES else None
        if membrane and cx.get("membrane_orientation"):
            membrane["orientation"] = {"source": cx["membrane_orientation"]}
        complexes.append({
            "id": cx["id"], "name": cx["name"], "kind": "complex", "compartment": cx["compartment"],
            "localization": {"compartment": cx["compartment"], "region_compartment": cx["compartment"],
                             "source": "config complexes[]", "confidence": 0.9},
            "members": mem, **({"member_ppm": {info[a][0]["gene"]: info[a][1] for a in mem}} if cx["compartment"] == "myofibril" else {}),
            "components": complex_parts(client, cx, by_gene), "membrane_chains": mchains, "bulk_side": cx.get("bulk_side", "inner"),
            "abundance": ({"ppm_in_compartment": None, "copies_per_cell": float(cx["copies"]),
                           "source": f"copies per cell: {cx.get('copies_source', 'literature')}",
                           "method": "published copies per cell; region counts from the region's share of cell volume or membrane area",
                           "scale": cx.get("scale", "volume"), "note": cx.get("note", ""), "region_min": cx.get("region_min", 0),
                           "confidence": float(cx.get("confidence", 0.7))} if cx.get("copies") else
                          {"ppm_in_compartment": med, "copies_per_cell": None,
                           "source": f"median of {len(ppms)} member ppm (PaxDb)", "confidence": 0.6}),
            "structure": {"source": "PDB", "id": cx["pdb"], "chain": "*", **({"assembly": 1} if cx.get("assembly") else {}),
                          "method": ((ent.get("exptl") or [{}])[0]).get("method", ""),
                          "resolution_A": ((ent.get("rcsb_entry_info") or {}).get("resolution_combined") or [None])[0],
                          "title": (ent.get("struct") or {}).get("title", ""),
                          "url": assemblies.URL.format(cx["pdb"]) if cx.get("assembly") else
                          f"https://files.rcsb.org/download/{cx['pdb']}.cif.gz", "confidence": 0.9,
                          "needs_attention": False},
            "membrane": membrane,
            "provenance": {"definition": "config complexes[]"},
        })
        log(f"  complex {cx['id']}: {len(mem)} members, median ppm {med:.1f}, membrane chains {mchains}")
    complexes += shared
    return {
        "schema": "holocyte-manifest", "schema_version": BM.SCHEMA_VERSION, "kind": "region",
        "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "organism": cfg["organism"], "region": cfg["region"],
        "sources": {"uniprot": up_prov, "hpa": hpa_prov, **({"paxdb": pax_hdr} if pax_hdr else {}), **({"paxdb_ecm": ecm_hdr} if ecm_hdr else {}),
                    "alphafold": "AlphaFold DB API", "pdb": "RCSB"},
        "selection": coverage, "entries": entries, "complexes": complexes,
    }


def complex_parts(client: CachedClient, cx: dict, by_gene: dict) -> list[dict]:
    """Subunits of a configured complex, for the molecule panel. Ribosomes and nucleosomes are
    described as a whole instead."""
    if cx["compartment"] == "chromatin" or cx.get("members_keyword"):
        return []
    genes = {p["accession"]: g for g, p in by_gene.items()}
    ent = assemblies.entities(client, cx["pdb"])
    n = assemblies.chain_counts(client, {"url": f"https://files.rcsb.org/download/{cx['pdb']}.cif.gz"}, ent)
    return [{"accession": u, "n": k, "gene": genes.get(u, "")} for u, k in sorted(n.items(), key=lambda x: (-x[1], x[0])) if u != "?"]


def membrane_chains(client: CachedClient, cx: dict) -> list[str]:
    """Author chain ids of a complex's membrane-spanning entities, matched by description terms."""
    ent = pdb.entry(client, cx["pdb"]) or {}
    ids = (ent.get("rcsb_entry_container_identifiers") or {}).get("polymer_entity_ids", [])
    out = []
    for eid in ids:
        pe = client.get_json(f"https://data.rcsb.org/rest/v1/core/polymer_entity/{cx['pdb']}/{eid}", allow_404=True) or {}
        desc = ((pe.get("rcsb_polymer_entity") or {}).get("pdbx_description") or "")
        if any(t.lower() in desc.lower() for t in cx["membrane_entity_terms"]):
            out += (pe.get("rcsb_polymer_entity_container_identifiers") or {}).get("auth_asym_ids", [])
    return out
