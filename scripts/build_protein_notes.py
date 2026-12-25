#!/usr/bin/env python3
"""Pin experimental homomers and write the plain-language function notes the viewer shows.

    .venv/bin/python scripts/build_protein_notes.py            # viewer/functions.json only
    .venv/bin/python scripts/build_protein_notes.py --homomers # also refresh config/homomers.json

Functions and native states come from UniProt (CC BY 4.0). Homomers come from RCSB biological
assembly 1, accepted only when the chain count agrees with the state UniProt records, or, where
UniProt is silent, when most author-defined assemblies of that protein agree with each other.
"""
import argparse
import json
import re
import sys
import tomllib
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from holocyte import assemblies  # noqa: E402
from holocyte.http import CachedClient  # noqa: E402

FIELDS = "accession,gene_names,protein_name,organism_id,cc_function,cc_subunit,cc_catalytic_activity,go_f,go_p,length,xref_pdb,cc_similarity"
STATES = dict(di=2, tri=3, tetra=4, penta=5, hexa=6, hepta=7, octa=8, deca=10, dodeca=12, tetradeca=14)
# Filaments, processed fragments and crystal contacts that pass the automatic test.
REJECT = set("ACTA1 ACTB ACTC1 ACTG1 ACTG2 SUMO1 SUMO2 CASP1 HTRA1 ECI2 GLUD2 UBC UBB UBA52 RPS27A HSPD1 CCT5 GZMA VDAC1 recA dnaK".split())
MIN_COVERAGE = 0.7
# Rings UniProt describes in a sentence rather than with a "homo-n-mer" term.
STATED = {"P32119": (10, "1QMV"), "Q13162": (10, "8EKW"), "P30048": (12, "5UCX")}

Q = """query($ids:[String!]!){entries(entry_ids:$ids){rcsb_id rcsb_entry_info{resolution_combined}
polymer_entities{entity_poly{rcsb_entity_polymer_type rcsb_sample_sequence_length}
rcsb_polymer_entity_container_identifiers{asym_ids uniprot_ids} rcsb_polymer_entity_align{aligned_regions{length}}}
assemblies{rcsb_id pdbx_struct_assembly{details} pdbx_struct_assembly_gen{asym_id_list oper_expression}}}}"""


def comment(e, kind):
    return " ".join(t["value"] for c in e.get("comments", []) if c["commentType"] == kind for t in c.get("texts", []))


def gene_of(e):
    return ((e.get("genes") or [{}])[0].get("geneName") or {}).get("value", "")


CITE = re.compile(r"\s*\((?:PubMed:[^)]*|By similarity|Probable|Ref\.[^)]*|Microbial infection)\)")


def clean(text):
    text = CITE.sub("", re.sub(r"^\s*\[[^\]]*\]:?\s*", "", text))
    return re.sub(r"\s+", " ", text).strip()


def sentences(text):
    """Split without breaking at abbreviations, initials or decimals."""
    return re.split(r"(?<=[a-z0-9)\]][.])\s+(?=[A-Z])", re.sub(r"\b(e\.g|i\.e|sp|vs|cf|etc|approx)\.", lambda m: m[0].replace(".", "․"), text))


def shorten(text, limit=260):
    """One or two whole sentences. A long first sentence is cut at a clause, never mid-phrase."""
    parts = [s.replace("․", ".").strip() for s in sentences(clean(text)) if s.strip()]
    if not parts:
        return ""
    out = parts[0]
    if len(out) > limit:
        cut = max(out.rfind(c, 0, limit) for c in (", ", "; ", ": "))
        out = (out[:cut] if cut > 90 else out[:out.rfind(" ", 0, limit)] + " ...").rstrip(",;:")
    elif len(parts) > 1 and len(out) + len(parts[1]) < limit:
        out += (" " if out.endswith(".") else ". ") + parts[1]
    return out if out.endswith((".", "...")) else out + "."


def native(e):
    """Homomeric states named by UniProt, largest last, plus the sentence they came from."""
    text = clean(comment(e, "SUBUNIT"))[:400]
    n = [STATES[m.lower()] for m in re.findall(r"\b[Hh]omo(di|tri|tetra|penta|hexa|hepta|octa|deca|dodeca|tetradeca)mer", text)]
    first = sentences(text)[0].replace("․", ".") if text else ""
    return sorted(set(n)), first


def note(e):
    f = comment(e, "FUNCTION")
    if f:
        return shorten(f), "UniProt"
    rx = next((c["reaction"]["name"] for c in e.get("comments", []) if c["commentType"] == "CATALYTIC ACTIVITY" and c.get("reaction")), "")
    if rx:
        return shorten("Catalyzes the reaction " + rx), "UniProt"
    go = {k: [p["value"][2:] for x in e.get("uniProtKBCrossReferences", []) if x["database"] == "GO"
              for p in x["properties"] if p["key"] == "GoTerm" and p["value"].startswith(k + ":")] for k in "FP"}
    # binding terms alone say little about what a protein does
    terms = [t for t in go["P"][:2]] or [t for t in go["F"] if t not in ("protein binding", "identical protein binding")][:2]
    if terms:
        return "Annotated role: " + " and ".join(terms) + ".", "Gene Ontology"
    kin = re.search(r"[Bb]elongs to the (.+? (?:super)?family)", comment(e, "SIMILARITY"))
    if kin and "UPF" not in kin[1]:
        return f"Its sequence places it in the {kin[1]}. What it does in this cell is not recorded.", "UniProt"
    return "", ""


def copies(expr):
    n = 1
    for g in re.findall(r"\(([^)]*)\)", expr or "1") or [expr or "1"]:
        n *= sum((int(m[2]) - int(m[1]) + 1) if (m := re.match(r"^(\d+)-(\d+)$", p.strip())) else 1 for p in g.split(","))
    return n


def homomers(client, up):
    ids = set()
    for e in up.values():
        for x in e.get("uniProtKBCrossReferences", []):
            if x["database"] == "PDB":
                m = re.search(r"=(\d+)-(\d+)", next((p["value"] for p in x["properties"] if p["key"] == "Chains"), ""))
                if m and int(m[2]) - int(m[1]) + 1 >= .55 * e["sequence"]["length"]:
                    ids.add(x["id"])
    ids = sorted(ids)
    seen = defaultdict(list)
    for i in range(0, len(ids), 60):
        r = client.post_json("https://data.rcsb.org/graphql", {"query": Q, "variables": {"ids": ids[i:i + 60]}})
        for e in (r.get("data") or {}).get("entries") or []:
            a = next((a for a in (e or {}).get("assemblies") or [] if a["rcsb_id"].endswith("-1")), None)
            if not a:
                continue
            n = Counter()
            for g in a["pdbx_struct_assembly_gen"] or []:
                for c in g["asym_id_list"]:
                    n[c] += copies(g["oper_expression"])
            here, pure = {}, True
            for p in e["polymer_entities"] or []:
                ci = p["rcsb_polymer_entity_container_identifiers"]
                k = sum(n[c] for c in ci["asym_ids"] or [])
                if not k:
                    continue
                u = ci["uniprot_ids"] or []
                if len(u) != 1 or p["entity_poly"]["rcsb_entity_polymer_type"] != "Protein":
                    pure = False
                    continue
                cov = sum(r["length"] for al in p["rcsb_polymer_entity_align"] or [] for r in al["aligned_regions"])
                here[u[0]] = [here.get(u[0], [0])[0] + k, cov]
            if pure and len(here) == 1:
                (acc, (k, cov)), = here.items()
                if acc in up and k > 1:
                    seen[acc].append((k, min(1, cov / up[acc]["sequence"]["length"]),
                                      (e["rcsb_entry_info"]["resolution_combined"] or [9])[0], e["rcsb_id"],
                                      "author" in ((a.get("pdbx_struct_assembly") or {}).get("details") or "")))
    out = {}
    for acc, rows in sorted(seen.items()):
        if gene_of(up[acc]) in REJECT:
            continue
        states, _ = native(up[acc])
        if acc in STATED:
            states = [STATED[acc][0]]
            rows = [r for r in rows if r[3] == STATED[acc][1]]
        votes = Counter(r[0] for r in rows if r[4])
        if states:
            n, why = states[-1], "UniProt"
        # Crystal contacts look like dimers often enough that agreement alone proves nothing at two.
        elif votes and votes.most_common(1)[0][0] > 2 and votes.most_common(1)[0][1] >= 2 and votes.most_common(1)[0][1] * 2 >= sum(votes.values()):
            n, why = votes.most_common(1)[0][0], "PDB consensus"
        else:
            continue
        good = [r for r in rows if r[0] == n and r[1] >= MIN_COVERAGE and r[2] <= 4.5]
        if good:
            b = max(good, key=lambda r: (round(r[1], 1), -r[2]))
            out[acc] = dict(gene=gene_of(up[acc]), n=n, pdb=b[3], coverage=round(b[1], 3), resolution_A=b[2], state_source=why)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--homomers", action="store_true")
    a = ap.parse_args()
    client = CachedClient(ROOT / "data/cache")
    accs, shown = set(), set()
    for f in ROOT.glob("viewer/*/scene.json"):
        for t in json.loads(f.read_text())["types"]:
            shown |= {t["uniprot"]} if t.get("uniprot") else set()
            shown |= {p["accession"] for p in t.get("components") or []}
    for f in ROOT.glob("data/build/*/manifest.json"):
        m = json.loads(f.read_text())
        accs |= {e.get("uniprot") or e["accession"] for e in m.get("entries", [])}
        accs |= {x.split("@")[0] for c in m.get("complexes") or [] for x in c.get("members", [])}
    for f in ROOT.glob("config/cytosol/*.json"):
        accs |= {p["uniprot"] for p in json.loads(f.read_text())["proteins"]}
    accs = sorted(x for x in accs | shown if x and re.fullmatch(r"[A-Z0-9]{6,10}", x))
    up = {}
    for i in range(0, len(accs), 100):
        r = client.get_json("https://rest.uniprot.org/uniprotkb/accessions",
                            params=dict(accessions=",".join(accs[i:i + 100]), fields=FIELDS, format="json", size="500"))
        up.update({e["primaryAccession"]: e for e in r["results"]})
    print(f"{len(up)} of {len(accs)} proteins from UniProt")
    if a.homomers:
        h = homomers(client, up)
        assemblies.HOMOMERS.write_text(json.dumps(dict(
            about="Experimental homo-oligomers, written by scripts/build_protein_notes.py --homomers",
            proteins=h), indent=1) + "\n")
        print(len(h), "experimental homomers", sorted(Counter(v["n"] for v in h.values()).items()))
    cur = tomllib.loads((ROOT / "config/functions.toml").read_text()) if (ROOT / "config/functions.toml").exists() else {}
    notes, sources = {}, Counter()
    for acc, e in up.items():
        if acc not in shown:
            continue
        text, src = note(e)
        if acc in cur.get("protein", {}):
            text, src = cur["protein"][acc], "Holocyte"
        sources[src or "none"] += 1
        states, first = native(e)
        rec = [text, src]
        if re.match(r"(Homo|Hetero|Monomer|Component|Part|Forms)", first) and len(first) < 170:
            rec.append(first.rstrip(".") + ".")
        if text or len(rec) > 2:
            notes[acc] = rec
    models = {x["pdb"]: [x["function"], "Holocyte"] for x in assemblies.registry()}
    for cell in tomllib.loads(assemblies.LOCAL.read_text()).values():
        models.update({x["pdb"]: [x["function"], "Holocyte"] for x in cell if x["pdb"] not in models})
    models.update({k: [v, "Holocyte"] for k, v in cur.get("model", {}).items()})
    names = {k: [v, "Holocyte"] for k, v in cur.get("name", {}).items()}
    out = ROOT / "viewer/functions.json"
    out.write_text(json.dumps(dict(source="UniProt function and subunit annotations (CC BY 4.0), first one or two sentences. "
                                          "Assemblies and drawn objects described by Holocyte.",
                                   proteins=notes, models=models, names=names), ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"{len(notes)} notes {dict(sources)}, {len(models)} models, {len(names)} named objects, {out.stat().st_size / 1e3:.0f} kB")


if __name__ == "__main__":
    main()
