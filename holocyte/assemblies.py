"""Multi-chain assemblies: the shared registry and pinned experimental homomers.

config/assemblies.toml lists hetero-complexes. config/homomers.json (written by
scripts/build_protein_notes.py) lists, per UniProt accession, an experimental assembly whose
chain count agrees with the native state UniProt records. Both hold real PDB assemblies. A
complex is used only when the cell's own proteomics detects its subunits.
"""
from __future__ import annotations

import json
import tomllib
from collections import Counter
from functools import lru_cache
from pathlib import Path
from statistics import median

import numpy as np

from .http import CachedClient

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = ROOT / "config/assemblies.toml"
LOCAL = ROOT / "config/assemblies_local.toml"
HOMOMERS = ROOT / "config/homomers.json"
URL = "https://files.rcsb.org/download/{}-assembly1.cif.gz"

ENTITIES = """query($id:String!){entry(entry_id:$id){struct{title} rcsb_entry_info{resolution_combined experimental_method}
polymer_entities{rcsb_polymer_entity{pdbx_description} entity_poly{rcsb_entity_polymer_type}
rcsb_polymer_entity_container_identifiers{auth_asym_ids uniprot_ids}}}}"""


@lru_cache(None)
def registry() -> tuple:
    return tuple(tomllib.loads(REGISTRY.read_text())["assembly"])


@lru_cache(None)
def grafts() -> dict:
    return {g: x for x in tomllib.loads(REGISTRY.read_text()).get("graft", []) for g in x["genes"]}


def add_partners(client: CachedClient, atoms: list[dict], g: dict) -> list[dict]:
    """Host atoms plus the partner chains of a crystal structure, superposed on the shared chain."""
    from . import structure as S
    src = [a for a in S.parse_mmcif_atoms(client.get_text(URL.format(g["pdb"]))) if not a["het"]]
    host = {int(a["resi"]): (a["x"], a["y"], a["z"]) for a in atoms if a["atom"] == "CA"}
    pairs = [((a["x"], a["y"], a["z"]), host[int(a["resi"]) + g["host_offset"]]) for a in src
             if a["chain"] == g["host_chain"] and a["atom"] == "CA" and int(a["resi"]) + g["host_offset"] in host]
    r, t, rmsd = superpose(*(np.array(x) for x in zip(*pairs)))
    if len(pairs) < 100 or rmsd > g["max_rmsd_A"]:
        raise ValueError(f"{g['pdb']} does not fit the host: {len(pairs)} residues, {rmsd:.1f} A")
    out = list(atoms)
    for a in src:
        if a["chain"] in g["add_chains"]:
            x, y, z = r @ np.array([a["x"], a["y"], a["z"]]) + t
            # predicted confidence does not apply to these; mark them as certain
            out.append(dict(a, x=float(x), y=float(y), z=float(z), b=95.0, chain="partner-" + a["chain"]))
    return out


@lru_cache(None)
def local(cell: str) -> tuple:
    """Assemblies of a non-human cell. Its registry has no compartment: everything is cytosolic."""
    return tuple(dict(a, compartment="cytosol") for a in tomllib.loads(LOCAL.read_text()).get(cell, []))


@lru_cache(None)
def homomers() -> dict:
    return json.loads(HOMOMERS.read_text())["proteins"] if HOMOMERS.exists() else {}


def base_chain(chain: str) -> str:
    """Generated copies in an assembly file are named A-2, A-3 and so on."""
    return chain.split("-")[0]


def entities(client: CachedClient, pdb_id: str) -> dict:
    d = client.post_json("https://data.rcsb.org/graphql", {"query": ENTITIES, "variables": {"id": pdb_id.upper()}})
    e = (d.get("data") or {}).get("entry") or {}
    chains = {}
    for p in e.get("polymer_entities") or []:
        ci = p["rcsb_polymer_entity_container_identifiers"]
        for ch in ci["auth_asym_ids"] or []:
            chains[ch] = {"uniprot": (ci["uniprot_ids"] or [None])[0],
                          "protein": p["entity_poly"]["rcsb_entity_polymer_type"] == "Protein",
                          "description": (p["rcsb_polymer_entity"] or {}).get("pdbx_description") or ""}
    info = e.get("rcsb_entry_info") or {}
    return {"chains": chains, "title": (e.get("struct") or {}).get("title", ""),
            "method": info.get("experimental_method") or "",
            "resolution_A": (info.get("resolution_combined") or [None])[0]}


def homomer_structure(acc: str, minimum: int = 2) -> dict | None:
    """Pinned experimental homomer for an accession as a manifest structure record."""
    h = homomers().get(acc)
    if not h or h["n"] < minimum:
        return None
    return {"source": "PDB", "id": h["pdb"], "chain": "*", "assembly": 1, "oligomer": h["n"],
            "resolution_A": h["resolution_A"], "coverage": h["coverage"], "url": URL.format(h["pdb"]),
            "state_source": h["state_source"], "confidence": 0.9, "needs_attention": False}


def matches(a: dict, gene: str) -> bool:
    if gene in a.get("members_exclude", []):
        return False
    return (gene in a["genes"] or gene in a.get("members_genes", [])
            or any(gene.startswith(p) for p in a.get("members_gene_prefix", [])))


def select(client: CachedClient, by_gene: dict, skip=(), log=print, source=None, macro=()) -> tuple[list[dict], set]:
    """by_gene: gene -> (accession, ppm, mass_da) of what this cell's proteomics detected.
    Returns complex records for the manifest and the accessions they absorb."""
    out, absorbed = [], set()
    for a in registry() if source is None else source:
        if a["id"] in skip or (a.get("macro") and a["macro"] not in macro):
            continue
        pinned = a.get("accessions")  # for gene symbols that two proteins share
        ok = lambda g: not pinned or by_gene[g][0] in pinned  # noqa: E731
        found = [g for g in a["genes"] if g in by_gene and ok(g)]
        if not found or len(found) / len(a["genes"]) < a.get("min_detected", 0.6):
            continue
        ent = entities(client, a["pdb"])
        given = a.get("stoich", {})
        members = {g: v for g, v in by_gene.items() if matches(a, g) and ok(g)}
        accs = {v[0]: g for g, v in members.items()}
        # chain counts from the deposited assembly; a gene absent from the model keeps 1
        st = {"source": "PDB", "id": a["pdb"], "chain": "*", "assembly": 1, "url": URL.format(a["pdb"]),
              "method": ent["method"], "resolution_A": ent["resolution_A"], "title": ent["title"],
              "confidence": 0.9, "needs_attention": False}
        if a.get("deposited"):       # the entry itself, not the assembly built from its symmetry
            st.pop("assembly")
            st["url"] = f"https://files.rcsb.org/download/{a['pdb']}.cif.gz"
        if a.get("flip"):            # OPM drew this one with the inside of the cell up
            st["flip"] = True
        n = chain_counts(client, st, ent)
        if a.get("chains"):
            st["keep_chains"] = a["chains"]
            n = Counter(ent["chains"][c]["uniprot"] or "?" for c in a["chains"])
        if a.get("only"):
            # Reference isoforms in the deposited model may not be the ones this cell uses.
            keep = [c for c, v in ent["chains"].items() if v["uniprot"] in wanted(client, a)]
            if not keep:
                raise ValueError(f"{a['id']}: no chain of {a['pdb']} maps to its genes")
            st["keep_chains"] = sorted(keep)
            n = {u: k for u, k in n.items() if u in {ent["chains"][c]["uniprot"] for c in keep}}
        st["oligomer_chains"] = sum(n.values())
        if given or a.get("stoich_all"):
            n = Counter({members[g][0]: given.get(g, a.get("stoich_all", 1)) for g in members})
        if a.get("proxy_species"):
            st["proxy_species"] = a["proxy_species"]
        prefix = tuple(a.get("count_prefix", []))
        counting = [g for g in members if g in a.get("count_genes", []) or (prefix and g.startswith(prefix))] \
            or found
        # Isoforms fill the same slot, so their abundances add up before the median is taken.
        slots, group = {}, {}
        for g in counting:
            slot = next((i for i, iso in enumerate(a.get("isoforms", []))
                         if any(g == x or (x.endswith("*") and g.startswith(x[:-1])) for x in iso)), g)
            total, k = slots.get(slot, (0.0, 1))
            group.setdefault(str(slot), []).append(members[g][0])
            slots[slot] = (total + members[g][1], max(k, n.get(members[g][0], 1)))
        ppm = median(total / k for total, k in slots.values())
        # Proteomics sees the most abundant subunits of a large, scarce machine first. Taking the
        # median of only those would overstate it, so scale by the share of subunits detected.
        distinct = [u for u in n if u != "?"]
        if len(distinct) >= 10:
            ppm *= min(1.0, len(accs) / len(distinct))
        wall = [next((g for g in ([x] if isinstance(x, str) else x) if g in members), None) for x in a.get("lattice_genes", [])]
        absorbed |= {acc for acc, g in accs.items() if g not in wall}
        out.append({
            "id": a["id"], "name": a["name"], "kind": "complex", "compartment": a["compartment"],
            "localization": {"compartment": a["compartment"], "region_compartment": a["compartment"],
                             "source": "config/assemblies.toml", "confidence": 0.9},
            "members": sorted(accs), "lattice": [members[g][0] for g in wall if g],
            "slots": group,
            "components": [{"accession": u, "n": k, "gene": accs.get(u, "")} for u, k in sorted(n.items(), key=lambda x: (-x[1], accs.get(x[0], ""), x[0])) if u != "?"],
            "membrane_chains": [], "bulk_side": "inner",
            "abundance": {"ppm": round(ppm, 3), "ppm_in_compartment": round(ppm, 3), "copies_per_cell": None,
                          "source": f"PaxDb, median of {len(slots)} subunits divided by chains per assembly",
                          "confidence": 0.6},
            "structure": st,
            "membrane": {"type": "integral", "orientation": {"source": "OPM" if a.get("opm") else "TM spans"}}
            if "membrane" in a["compartment"] or a.get("opm") else None,
            "function": a["function"], "note": a.get("note", ""), "detected": f"{len(found)} of {len(a['genes'])}",
            "provenance": {"definition": "config/assemblies.toml"},
        })
        log(f"  assembly {a['id']:14s} {a['pdb']} {st['oligomer_chains']:3d} chains, "
            f"{len(found)}/{len(a['genes'])} subunits detected, {ppm:.1f} ppm")
    return out, absorbed


def wanted(client: CachedClient, a: dict) -> set:
    """Reviewed human accessions of every gene the assembly names."""
    out = set()
    genes = a["genes"] + a.get("members_genes", [])
    q = " OR ".join(f"gene_exact:{g}" for g in genes)
    d = client.get_json("https://rest.uniprot.org/uniprotkb/search",
                        params={"query": f"(organism_id:9606) AND (reviewed:true) AND ({q})",
                                "fields": "accession,gene_names", "format": "json", "size": "500"})
    for r in d["results"]:
        out.add(r["primaryAccession"])
    return out


def chain_counts(client: CachedClient, st: dict, ent: dict) -> Counter:
    from . import structure as S
    atoms = S.parse_mmcif_atoms(client.get_text(st["url"], timeout=300))
    n = Counter()
    for ch in {a["chain"] for a in atoms if a["atom"] in ("CA", "P")}:
        e = ent["chains"].get(base_chain(ch))
        if e and e["protein"]:
            n[e["uniprot"] or "?"] += 1
    return n


def superpose(mobile: np.ndarray, target: np.ndarray) -> tuple[np.ndarray, np.ndarray, float]:
    """Kabsch fit. Returns R, t, rmsd with target ~ mobile @ R.T + t."""
    a, b = mobile.mean(0), target.mean(0)
    u, _, vt = np.linalg.svd((mobile - a).T @ (target - b))
    d = np.sign(np.linalg.det(vt.T @ u.T))
    r = vt.T @ np.diag([1, 1, d]) @ u.T
    t = b - r @ a
    return r, t, float(np.sqrt((((mobile @ r.T + t) - target) ** 2).sum(1).mean()))


def _match_chains(atoms: list[dict], oriented: list[dict]) -> dict:
    """OPM renames chains in entries too large for one-letter names. Pair chains by the residues
    they contain and keep only those with a single candidate on both sides."""
    def group(rows, plain):
        # OPM also reuses one letter for several chains, so a falling residue number starts a new one.
        out, block, last = {}, 0, (None, 0)
        for a in rows:
            if a["atom"] != "CA" or (plain and "-" in a["chain"]):
                continue
            i = int("".join(c for c in a["resi"] if c.isdigit() or c == "-") or 0)
            if last[0] is not None and a["chain"] == last[0] and i < last[1]:
                block += 1
            last = (a["chain"], i)
            out.setdefault(a["chain"] if plain else (a["chain"], block), {})[a["resi"]] = a
        return out

    def key(c):
        return frozenset((r, a["resn"]) for r, a in c.items())

    here, there = group(atoms, True), group(oriented, False)
    a, b = Counter(key(c) for c in here.values()), Counter(key(c) for c in there.values())
    names = {key(c): name for name, c in here.items()}
    return {(names[key(c)], r): (x["x"], x["y"], x["z"]) for c in there.values()
            if a.get(key(c)) == 1 and b[key(c)] == 1 for r, x in c.items()}


def membrane_plane(text: str, z: float) -> float:
    """Height of the bilayer nearest the protein. OPM draws two for envelope-spanning entries,
    and only one of them is at zero. Read from its dummy atoms, in Angstrom."""
    d = sorted(float(row[46:54]) for row in text.splitlines()
               if row.startswith("HETATM") and row[17:20] == "DUM")
    if not d:
        return 0.0
    # leaflets of one bilayer are about 25-32 A apart, separate membranes much further
    groups = [[d[0]]]
    for v in d[1:]:
        if v - groups[-1][-1] > 45:
            groups.append([])
        groups[-1].append(v)
    mids = [(g[0] + g[-1]) / 2 for g in groups]
    return min(mids, key=lambda m: abs(m - z))


def opm_transform(atoms: list[dict], oriented: list[dict], limit_A: float = 1.5, text: str = ""):
    """Rigid move of a deposited model into OPM's membrane frame, matched on Calpha atoms.
    Works when OPM keeps only part of the entry. Returns None when the two do not agree."""
    ref = {(base_chain(a["chain"]), a["resi"]): (a["x"], a["y"], a["z"]) for a in oriented if a["atom"] == "CA"}
    for names in (ref, None):
        table = names if names is not None else _match_chains(atoms, oriented)
        pairs, seen = [], set()
        for a in atoms:
            k = (base_chain(a["chain"]), a["resi"])
            if a["atom"] == "CA" and "-" not in a["chain"] and k in table and k not in seen:
                seen.add(k)
                pairs.append(((a["x"], a["y"], a["z"]), table[k]))
        if len(pairs) < 80:
            continue
        m, t = (np.array(x) for x in zip(*pairs))
        r, shift, rmsd = superpose(m, t)
        if rmsd < limit_A:
            break
    else:
        return None
    if text:
        plane = membrane_plane(text, float((m @ r.T + shift)[:, 2].mean()))
        if abs(plane) > 3:
            shift = shift - np.array([0, 0, plane])
    return r, shift, rmsd, len(pairs)
