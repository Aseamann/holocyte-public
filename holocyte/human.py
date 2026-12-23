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

UNIPROT_FIELDS = ("accession,id,gene_primary,protein_name,length,mass,sequence,cc_subcellular_location,"
                  "ft_transmem,ft_topo_dom,ft_signal,ft_lipid,ft_carbohyd,ft_transit,keyword,xref_string,"
                  "xref_pdb,reviewed")
REGION_COMPARTMENTS = ("extracellular", "plasma_membrane", "cortex", "cytosol", "er_membrane", "er_lumen",
                       "mito_outer_membrane", "mito_ims", "mito_inner_membrane", "mito_matrix", "nucleus",
                       "granule", "golgi")
MEMBRANES = ("plasma_membrane", "er_membrane", "mito_outer_membrane", "mito_inner_membrane")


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
    locs = re.findall(r"(?:SUBCELLULAR LOCATION: |\. )([A-Z][^.;{]*)", loc_text)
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
    if "endoplasmic reticulum" in t:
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
    ecm, ecm_hdr = ({}, None)
    if cfg["abundance"].get("ecm_dataset"):  # matrix proteins: tissue proteomics, not cultured cells
        ecm, ecm_hdr = paxdb.fetch_dataset(client, 9606, cfg["abundance"]["ecm_dataset"])
        log(f"PaxDb {cfg['abundance']['ecm_dataset']} (extracellular matrix): {len(ecm)} proteins")

    sel = cfg["selection"]
    rows_by_comp = collections.defaultdict(list)
    info = {}
    by_gene = {}
    for p in prots:
        by_gene.setdefault(p["gene"], p)
    for p in prots:
        ppm = next((pax[s]["ppm"] for s in p["string"] if s in pax), None)
        ppm_ecm = next((ecm[s]["ppm"] for s in p["string"] if s in ecm), None)
        if (ppm is None or ppm < sel["min_ppm"]) and (ppm_ecm is None or ppm_ecm < sel["min_ppm"]):
            continue
        if p["gene"] in sel.get("exclude_genes", []) or \
                any(p["gene"].startswith(x) for x in sel.get("exclude_gene_prefixes", [])):
            continue  # common proteomics contaminants (keratins, serum proteins)
        dist, src, conf = compartment_distribution(p, hpa.get(p["gene"]))
        gcfg = (cfg.get("templates") or {}).get("granule") or {}
        if p["gene"] in gcfg.get("genes", []):  # known granule cargo (literature), e.g. granulysin, whose
            dist, src, conf = {"granule": 1.0}, "config templates.granule.genes", 0.9  # UniProt note is free text
        info[p["accession"]] = (p, ppm or ppm_ecm, dist, src, conf)
        for c, f in dist.items():
            base = (ppm_ecm if (ecm and c == "extracellular") else ppm) or 0.0
            # a protein joins a compartment only if a real share of it lives there, so very
            # abundant proteins with a minor annotation (e.g. "secreted") do not crowd it
            if c in REGION_COMPARTMENTS and f >= sel.get("min_fraction", {}).get(c, sel.get("min_fraction_default", 0.2)):
                if base > 0:
                    rows_by_comp[c].append((base * f, p["accession"]))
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
                                  "note": pc.get("note", ""), "confidence": conf, "scale": scale}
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
        shared, absorbed = assemblies.select(client, detected, skip=taken, log=log)
        lattice = {a for c in shared for a in c["lattice"]}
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
            if n >= cap or acc_sum >= sel["coverage"] * total:
                break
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
                                 "n_tm": len(p["transmembrane"])},
                "abundance": ({"ppm": None, "ppm_in_compartment": None,
                               "copies_per_cell": forced[acc]["copies"],
                               "source": f"copies per cell: {forced[acc]['source']}",
                               "method": "published copies per cell; region counts from the region's share of cell volume or membrane area",
                               "note": forced[acc]["note"], "confidence": forced[acc]["confidence"],
                               "scale": forced[acc]["scale"]}
                              if acc in forced else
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
            "members": mem, "components": complex_parts(client, cx, by_gene), "membrane_chains": mchains, "bulk_side": cx.get("bulk_side", "inner"),
            "abundance": ({"ppm_in_compartment": None, "copies_per_cell": float(cx["copies"]),
                           "source": f"copies per cell: {cx.get('copies_source', 'literature')}",
                           "method": "published copies per cell; region counts from the region's share of cell volume or membrane area",
                           "scale": cx.get("scale", "volume"), "note": cx.get("note", ""),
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
    return [{"accession": u, "n": k, "gene": genes.get(u, "")} for u, k in sorted(n.items(), key=lambda x: -x[1]) if u != "?"]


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
