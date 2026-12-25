"""Manifest builder: one record per protein (or complex) with provenance on every field.

Milestone 1 of docs/HANDOFF.md. Output: data/build/<organism>/manifest.json plus
coverage.md. Run through scripts/build_manifest.py.
"""
from __future__ import annotations

import csv
import json
import math
import re
import statistics
import time
from pathlib import Path

from . import assemblies
from .http import CachedClient
from . import predict
from . import toga
from .sources import alphafold, glygen, opm, paxdb, pdb, uniprot

SCHEMA_VERSION = 1
AVOGADRO = 6.02214076e23


# ---------------------------------------------------------------- localization
def classify_localization(p: dict) -> dict:
    """Compartment for packing, with source and confidence.

    UniProt subcellular location wins when present. Otherwise topology features decide
    (TM helices -> membrane, lipidation -> surface lipoprotein), else cytoplasm by default.
    """
    locs = [l for l in p["locations"] if not l.startswith("topology:")]
    topo = [l[9:] for l in p["locations"] if l.startswith("topology:")]
    kw = set(p["keywords"])
    n_tm = len(p["transmembrane"])
    lipid = bool(p["lipidation"]) or "Lipoprotein" in kw
    ev = p["location_evidence"]
    # UniProt evidence codes: ECO:0000269 = experimental; ECO:0000255/0000256 = sequence analysis
    exp = any(e in ("ECO:0000269", "ECO:0000314") for e in ev)

    if "Ribosomal protein" in kw:
        comp, src, conf = "ribosome", "UniProt keyword 'Ribosomal protein'", 0.95
    elif any("attachment organelle" in l for l in locs):
        comp = "attachment_organelle_membrane" if n_tm or "membrane" in " ".join(locs).lower() \
            else "attachment_organelle"
        src, conf = "UniProt subcellular location", 0.85 if exp else 0.7
    elif lipid and (n_tm == 0 or "Lipid-anchor" in " ".join(topo)):
        comp, src, conf = "lipoprotein", "UniProt lipidation / Lipid-anchor topology", 0.8
    elif n_tm > 0:
        comp, src, conf = "membrane", f"UniProt transmembrane features ({n_tm} spans)", 0.85
    elif any("membrane" in l.lower() for l in locs):
        peripheral = any("Peripheral" in t for t in topo)
        comp = "membrane_peripheral" if peripheral or n_tm == 0 else "membrane"
        src, conf = "UniProt subcellular location", 0.8 if exp else 0.65
    elif "Cell surface" in locs or "Secreted" in locs:
        comp, src, conf = "surface", "UniProt subcellular location", 0.6
    elif kw & {"DNA-binding", "DNA replication", "DNA repair", "Chromosome partition",
               "DNA recombination"} or "nucleoid" in " ".join(locs).lower():
        comp, src, conf = "nucleoid", "UniProt keywords (DNA-associated)", 0.6
    elif locs:
        comp = "cytoplasm"
        src, conf = "UniProt subcellular location", 0.8 if exp else 0.65
    else:
        # No database annotation: fall back to sequence rules (holocyte.predict). Confidences
        # follow the validation on UniProt-annotated M. pneumoniae proteins (docs/STATUS.md).
        pr = predict.predict(p["sequence"], "bacterium")
        comp = pr["label"]
        src = "predicted from sequence: " + ("; ".join(pr["evidence"]) or "no signal")
        conf = {"cytoplasm": 0.55, "membrane": 0.6, "lipoprotein": 0.55, "surface": 0.4}[comp]
        if comp == "membrane":
            n_tm = len(pr["tm"])
            p["transmembrane"] = [[a, b, "predicted (KD hydropathy)"] for a, b in pr["tm"]]
        if comp == "lipoprotein":
            lipid = True
    return {"compartment": comp, "source": src, "confidence": conf,
            "uniprot_locations": locs, "uniprot_topology": topo,
            "evidence_codes": ev, "n_tm": n_tm, "lipidated": lipid}


# ---------------------------------------------------------------- abundance
def cell_volume_nm3(cell: dict) -> float:
    r, L = cell["radius"], cell["length"]
    return math.pi * r * r * L + 4 / 3 * math.pi * r ** 3


def total_protein_copies(cfg: dict) -> tuple[float, str]:
    """Total protein molecules per cell from volume x protein density / mean mass."""
    vol_l = cell_volume_nm3(cfg["cell"]) * 1e-24
    a = cfg["abundance"]
    if a.get("total_proteins_per_cell"):
        return float(a["total_proteins_per_cell"]), "config total_proteins_per_cell"
    grams = a["protein_g_per_l"] * vol_l
    n = grams / (a["mean_protein_mass_da"] / AVOGADRO)
    return n, (f"cell volume {cell_volume_nm3(cfg['cell']):.3g} nm^3 x {a['protein_g_per_l']} g/L "
               f"protein / {a['mean_protein_mass_da']} Da mean mass")


# ---------------------------------------------------------------- structures
def _pdb_coverage(chains: str, length: int) -> tuple[float, str]:
    """UniProt PDB xref 'A/B=1-269' -> (fraction of sequence covered, first chain)."""
    best, best_chain = 0.0, ""
    for part in chains.split(","):
        if "=" not in part:
            continue
        ch, rng = part.split("=", 1)
        m = re.match(r"\s*(\d+)-(\d+)", rng)
        if not m:
            continue
        cov = (int(m.group(2)) - int(m.group(1)) + 1) / max(1, length)
        if cov > best:
            best, best_chain = cov, ch.strip().split("/")[0]
    return min(best, 1.0), best_chain


def pick_pdb(p: dict, min_cov: float) -> dict | None:
    """Best experimental structure: coverage first, then resolution."""
    best = None
    for x in p["pdb"]:
        cov, chain = _pdb_coverage(x["chains"], p["length"])
        if cov < min_cov or not chain:
            continue
        try:
            res = float(x["resolution"].split()[0])
        except (ValueError, IndexError):
            res = 9.9
        score = cov * 10 - res
        if best is None or score > best["score"]:
            best = {"id": x["id"], "chain": chain, "coverage": round(cov, 3),
                    "resolution_A": res, "method": x["method"], "score": score}
    return best


def structure_record(client: CachedClient, p: dict, cfg: dict) -> dict:
    """Experimental PDB first (if it covers enough of the sequence), else AlphaFold DB."""
    s = cfg["structures"]
    chosen = pick_pdb(p, s["min_pdb_coverage"]) if s.get("prefer_experimental", True) else None
    af = alphafold.prediction(client, p["accession"])
    af_meta = client.last_meta
    rec: dict = {"candidates": {"pdb": [x["id"] for x in p["pdb"]],
                                "alphafold": af["modelEntityId"] if af else None}}
    if chosen:
        ent = pdb.entry(client, chosen["id"]) or {}
        rec.update({
            "source": "PDB", "id": chosen["id"], "chain": chosen["chain"],
            "method": chosen["method"], "resolution_A": chosen["resolution_A"],
            "coverage": chosen["coverage"],
            "release_date": (ent.get("rcsb_accession_info") or {}).get("initial_release_date", ""),
            "url": f"https://files.rcsb.org/download/{chosen['id']}.cif.gz",
            "confidence": round(min(1.0, chosen["coverage"]) * (0.95 if chosen["resolution_A"] <= 3.5 else 0.8), 3),
        })
        if af:
            rec["alphafold_plddt"] = af.get("globalMetricValue")
    elif af:
        g = af.get("globalMetricValue") or 0.0
        rec.update({
            "source": "AlphaFold DB", "id": af["modelEntityId"], "chain": af.get("chainId", "A"),
            "version": f"v{af.get('latestVersion', '')}", "model_date": af.get("modelCreatedDate", ""),
            "tool": af.get("toolUsed", ""), "mean_plddt": g,
            "fraction_plddt_low_or_very_low": round((af.get("fractionPlddtLow") or 0) +
                                                    (af.get("fractionPlddtVeryLow") or 0), 3),
            "coverage": round((af["sequenceEnd"] - af["sequenceStart"] + 1) / max(1, p["length"]), 3),
            "url": af["cifUrl"], "retrieved": af_meta.get("fetched", ""),
            "confidence": round(g / 100.0, 3),
        })
    else:
        rec.update({"source": "none", "confidence": 0.0,
                    "note": "no PDB or AlphaFold DB model; needs prediction (AF3/Boltz/Chai) on cluster"})
    rec["needs_attention"] = rec["confidence"] < s["low_confidence"]
    return rec


def membrane_record(client: CachedClient, p: dict, loc: dict, st: dict) -> dict | None:
    """Orientation provenance. OPM when the chosen PDB entry is in OPM; otherwise flagged
    for TM-span orientation at shape-building time (PPM stand-in)."""
    comp = loc["compartment"]
    if comp not in ("membrane", "attachment_organelle_membrane", "lipoprotein", "membrane_peripheral"):
        return None
    rec = {"type": {"membrane": "integral", "attachment_organelle_membrane": "integral",
                    "lipoprotein": "lipid-anchored (outer leaflet)",
                    "membrane_peripheral": "peripheral (inner leaflet face)"}[comp]}
    if st.get("source") == "PDB":
        o = opm.lookup(client, st["id"])
        if o:
            rec["orientation"] = {"source": "OPM", "pdb": st["id"], "thickness_A": o.get("thickness"),
                                  "tilt_deg": o.get("tilt"), "membrane": o.get("membrane_name_cache"),
                                  "retrieved": client.last_meta.get("fetched", "")}
            return rec
    if comp in ("membrane", "attachment_organelle_membrane") and loc["n_tm"]:
        rec["orientation"] = {"source": "computed", "method": "TM-span helix axes + topology "
                              "(PPM stand-in; replace with PPM 3.0 batch on the cluster)"}
    elif comp == "lipoprotein":
        rec["orientation"] = {"source": "rule", "method": "N-terminal lipidated Cys at outer "
                              "leaflet, body outside, random azimuth"}
    else:
        rec["orientation"] = {"source": "rule", "method": "peripheral: random orientation, "
                              "touching inner leaflet"}
    return rec


# ---------------------------------------------------------------- complexes
def build_complexes(client: CachedClient, cfg: dict, entries: list[dict]) -> list[dict]:
    out = []
    for c in cfg.get("complexes", []):
        members = [e for e in entries if e["localization"]["compartment"] == c["member_compartment"]]
        copies = [e["abundance"]["copies_per_cell"] for e in members
                  if e["abundance"].get("copies_per_cell")]
        n = round(statistics.median(copies)) if copies else c.get("fallback_copies", 0)
        ent = pdb.entry(client, c["pdb"]) or {}
        out.append({
            "id": c["id"], "name": c["name"], "kind": "complex", "compartment": c["compartment"],
            "members": [e["accession"] for e in members],
            "abundance": {"copies_per_cell": n,
                          "source": f"median of {len(copies)} member copy numbers ({'PaxDb' if not cfg['abundance'].get('table') else 'same proteome'})",
                          "confidence": 0.6},
            "structure": {"source": "PDB", "id": c["pdb"], "chain": "*", **({"assembly": 1} if c.get("assembly") else {}), "method":
                          ((ent.get("exptl") or [{}])[0]).get("method", ""),
                          "resolution_A": ((ent.get("rcsb_entry_info") or {}).get("resolution_combined") or [None])[0],
                          "title": (ent.get("struct") or {}).get("title", ""),
                          "url": assemblies.URL.format(c["pdb"]) if c.get("assembly") else f"https://files.rcsb.org/download/{c['pdb']}.cif.gz",
                          "confidence": 0.9, "needs_attention": False},
            "provenance": {"definition": "config complexes[]", "note": c.get("note", "")},
        })
    return out


def hetero_complexes(client: CachedClient, key: str, entries: list[dict], total: float, src: str, log) -> tuple[list, dict]:
    """Machines made of several different proteins (config/assemblies_local.toml). Their subunits are
    drawn in the assembly and not again as single proteins."""
    seen = {}
    for e in entries:
        if e["abundance"].get("ppm"):
            seen[e["locus"]] = (e["accession"], e["abundance"]["ppm"], e["mass_da"])
    rules = {a["id"]: a for a in assemblies.local(key)}
    kept = {g for a in rules.values() if a.get("undetected") for g in a["genes"]}
    for e in entries:                # too rare for the proteome to see, drawn at the default count
        if e["locus"] in kept and e["locus"] not in seen:
            seen[e["locus"]] = (e["accession"], e["abundance"]["copies_per_cell"] / total * 1e6, e["mass_da"])
    out, _ = assemblies.select(client, seen, log=log, source=tuple(rules.values()))
    absorbed = {}
    for c in out:
        a = rules[c["id"]]
        place = a.get("place", "cytoplasm")
        c["compartment"] = place
        c["localization"].update(compartment=place, region_compartment=place, source="config/assemblies_local.toml")
        c["abundance"].update(copies_per_cell=round(c["abundance"]["ppm"] * 1e-6 * total, 1),
                              source=f"{src}; " + c["abundance"]["source"].replace("PaxDb, ", ""))
        if a.get("undetected"):
            c["abundance"].update(source="default (not detected in the proteome)", confidence=0.1)
        c["provenance"]["definition"] = "config/assemblies_local.toml"
        if place == "membrane":
            c["membrane_chains"] = a.get("membrane_chains", [])
            c["membrane"] = {"type": "integral", "orientation": {"source": "OPM" if a.get("opm") else "TM spans"}}
        names = {e["accession"]: e["gene"] or e["locus"] for e in entries}
        for x in c["components"]:
            x["gene"] = names.get(x["accession"], x["gene"])
        absorbed.update({m: c["id"] for m in c["members"]})
    return out, absorbed


# ---------------------------------------------------------------- main build
def build(cfg: dict, root: Path, log=print) -> dict:
    client = CachedClient(root / cfg["paths"]["cache"], offline=cfg.get("offline", False))
    org = cfg["organism"]
    log(f"UniProt proteome {org['proteome']} ...")
    raw, up_prov = uniprot.fetch_proteome(client, org["proteome"])
    prots = [uniprot.parse_entry(e) for e in raw]
    log(f"  {len(prots)} entries (release {up_prov['release'] or 'n/a'})")

    table = cfg["abundance"].get("table")
    pax_file = "" if table else cfg["abundance"]["paxdb_dataset"] or paxdb.list_datasets(client, org["taxid"])[0]
    if table:       # a published proteome that PaxDb does not hold: locus and ppm, one row per protein
        with (root / table).open() as f:
            pax = {f"{org['taxid']}.{r['locus']}": {"ppm": float(r["ppm"])} for r in csv.DictReader(f)}
        pax_hdr = {"name": cfg["abundance"]["table_source"], "file": table}
    else:
        pax, pax_hdr = paxdb.fetch_dataset(client, org["taxid"], pax_file)
    pax_src = cfg["abundance"]["table_source"] if table else f"PaxDb {pax_file}"
    total, total_src = total_protein_copies(cfg)
    log(f"{pax_src}: {len(pax)} proteins; total proteins/cell ~ {total:,.0f}")

    # GlyGen covers a few (mostly eukaryotic) species and answers slowly: probe once with the
    # most abundant reviewed protein and skip per-protein queries if the organism is absent.
    glygen_on = cfg["glycans"]["query_glygen"]
    glygen_status = "organism not in GlyGen" if glygen_on else "skipped"
    if glygen_on:
        probe = next(p["accession"] for p in prots if p["reviewed"])
        try:
            glygen_on = glygen.glycosylation(client, probe)["status"] == "found"
        except Exception as e:  # network trouble should not stop the build
            log(f"  GlyGen probe failed: {e}")
            glygen_on = False
            glygen_status = "GlyGen unreachable at build time"
        log(f"GlyGen coverage for this organism: {'yes' if glygen_on else 'no (probe ' + probe + ')'}")

    entries = []
    t0 = time.time()
    for i, p in enumerate(prots):
        loc = classify_localization(p)
        if cfg.get("toga"):
            loc = toga.localize(p, loc, cfg["toga"])
        sid = f"{org['taxid']}.{p['locus']}"
        if not table:
            sid = next((s for s in p["string"]), sid)
        pr = pax.get(sid)
        if pr:
            copies = pr["ppm"] * 1e-6 * total
            ab = {"ppm": pr["ppm"], "copies_per_cell": round(copies, 1),
                  "source": pax_src, "dataset_name": pax_hdr.get("name", ""),
                  "method": f"ppm x total ({total_src})", "confidence": 0.7 if pr["ppm"] > 10 else 0.5}
        else:
            ab = {"ppm": None, "copies_per_cell": cfg["abundance"]["missing_copies"],
                  "source": "default (not detected in " + ("the proteome" if table else "PaxDb dataset") + ")", "confidence": 0.1}
        st = structure_record(client, p, cfg)
        if cfg["structures"].get("homo_oligomers"):
            exp = assemblies.homomer_structure(p["accession"])
            ho = None if exp or loc["compartment"] not in ("cytoplasm", "nucleoid") else \
                alphafold.homo_oligomer(client, p["accession"], cfg["structures"].get("min_iptm", 0.75))
            if exp:
                st = dict(exp, monomer_alternative=st.get("id"))
            elif ho:
                c, pr = ho["complex"], ho["prediction"]
                score, iptm = c.get("globalMetricValue") or 0, c.get("complexPredictionAccuracy_ipTM") or 0
                st = {"source": "AlphaFold DB (complex)", "id": c["modelEntityId"], "chain": "*",
                      "version": f"v{c.get('latestVersion', '')}", "oligomer": ho["n"],
                      "oligomeric_state": c.get("oligomericState", ""), "iptm": iptm, "mean_plddt": score,
                      "url": pr["cifUrl"], "coverage": 1.0, "monomer_alternative": st.get("id"),
                      "confidence": round(min(1.0, score / 200 + iptm * 0.5), 3), "needs_attention": False}
        mem = membrane_record(client, p, loc, st)
        gly = glygen.glycosylation(client, p["accession"]) if glygen_on else \
            {"sites": [], "status": glygen_status}
        gly_sites = gly["sites"] or [{"position": s[0], "description": s[2], "source": "UniProt"}
                                     for s in p["glycosylation"]]
        entries.append({
            "accession": p["accession"], "entry_name": p["entry_name"], "reviewed": p["reviewed"],
            "gene": p["gene"], "locus": p["locus"], "name": p["name"], "kind": "protein",
            "length": p["length"], "mass_da": p["mass_da"], "sequence": p["sequence"],
            "localization": loc, "abundance": ab, "structure": st, "membrane": mem,
            "glycans": {"sites": gly_sites, "glygen_status": gly["status"],
                        "source": "GlyGen + UniProt features"},
            "disorder": {"uniprot_regions": p["disordered"]},
            "features": {"transmembrane": p["transmembrane"], "topological_domains": p["topo_domains"],
                         "signal": p["signal"], "lipidation": p["lipidation"]},
            "keywords": p["keywords"],
            "provenance": {"uniprot_entry_version": p["entry_version"],
                           "uniprot_last_update": p["last_update"]},
        })
        if (i + 1) % 50 == 0:
            log(f"  {i + 1}/{len(prots)} proteins ({time.time() - t0:.0f}s, "
                f"cache hits {client.stats['hits']}, fetched {client.stats['fetches']})")
    complexes = build_complexes(client, cfg, entries)
    if cfg["structures"].get("assemblies"):
        found, absorbed = hetero_complexes(client, cfg["structures"]["assemblies"], entries, total, pax_src, log)
        complexes += found
        for e in entries:
            if e["accession"] in absorbed:
                e["abundance"]["in_complex"] = absorbed[e["accession"]]
    manifest = {
        "schema": "holocyte-manifest", "schema_version": SCHEMA_VERSION,
        "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "organism": org, "cell": cfg["cell"],
        "sources": {"uniprot": up_prov, "paxdb": pax_hdr,
                    "total_proteins_per_cell": {"value": round(total), "method": total_src},
                    "alphafold": "AlphaFold DB API (alphafold.ebi.ac.uk/api/prediction)",
                    "pdb": "RCSB data and file services", "opm": "OPM backend (opm-back.cc.lehigh.edu)",
                    "glygen": "api.glygen.org protein/detail"},
        "entries": entries, "complexes": complexes,
    }
    return manifest


def write(manifest: dict, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    p = out_dir / "manifest.json"
    p.write_text(json.dumps(manifest, indent=1))
    return p
