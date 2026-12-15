"""UniProt: proteome entries, localization, topology features, cross-references."""
from __future__ import annotations

from ..http import CachedClient

BASE = "https://rest.uniprot.org/uniprotkb"


def fetch_proteome(client: CachedClient, proteome_id: str) -> tuple[list[dict], dict]:
    """All UniProtKB entries for a reference proteome, plus retrieval provenance."""
    url = f"{BASE}/stream"
    params = {"query": f"proteome:{proteome_id}", "format": "json"}
    data = client.get_json(url, params=params)
    meta = client.last_meta
    return data["results"], {"source": "UniProtKB", "query": params["query"],
                             "release": meta.get("headers", {}).get("X-UniProt-Release", ""),
                             "retrieved": meta.get("fetched", "")}


def _texts(lst):
    return [x.get("value", "") for x in lst or []]


def parse_entry(e: dict) -> dict:
    """Flatten the fields the manifest needs."""
    genes = e.get("genes") or [{}]
    g = genes[0]
    gene = (g.get("geneName") or {}).get("value", "")
    loci = _texts(g.get("orderedLocusNames"))
    desc = e.get("proteinDescription", {})
    rec = desc.get("recommendedName") or (desc.get("submissionNames") or [{}])[0]
    name = (rec.get("fullName") or {}).get("value", e["primaryAccession"])

    locs, loc_evidence = [], []
    for c in e.get("comments", []):
        if c.get("commentType") == "SUBCELLULAR LOCATION":
            for sl in c.get("subcellularLocations", []):
                v = sl.get("location", {}).get("value")
                if v:
                    locs.append(v)
                    ev = [x.get("evidenceCode") for x in sl["location"].get("evidences", [])]
                    loc_evidence += ev
                t = (sl.get("topology") or {}).get("value")
                if t:
                    locs.append("topology:" + t)

    feats = e.get("features", [])

    def spans(kind):
        out = []
        for f in feats:
            if f.get("type") == kind:
                lo = f["location"]["start"].get("value")
                hi = f["location"]["end"].get("value")
                out.append([lo, hi, f.get("description", "")])
        return out

    xrefs = {}
    for x in e.get("uniProtKBCrossReferences", []):
        xrefs.setdefault(x["database"], []).append(x)
    pdb = []
    for x in xrefs.get("PDB", []):
        props = {p["key"]: p["value"] for p in x.get("properties", [])}
        pdb.append({"id": x["id"], "method": props.get("Method", ""),
                    "resolution": props.get("Resolution", ""), "chains": props.get("Chains", "")})
    kws = [k["name"] for k in e.get("keywords", [])]
    seq = e.get("sequence", {})
    return {
        "accession": e["primaryAccession"],
        "entry_name": e.get("uniProtkbId", ""),
        "reviewed": e.get("entryType", "").startswith("UniProtKB reviewed"),
        "gene": gene,
        "locus": loci[0] if loci else "",
        "name": name,
        "length": seq.get("length", 0),
        "mass_da": seq.get("molWeight", 0),
        "sequence": seq.get("value", ""),
        "locations": locs,
        "location_evidence": sorted(set(x for x in loc_evidence if x)),
        "transmembrane": spans("Transmembrane"),
        "intramembrane": spans("Intramembrane"),
        "signal": spans("Signal"),
        "lipidation": spans("Lipidation"),
        "glycosylation": spans("Glycosylation"),
        "disordered": [r for r in spans("Region") if "isorder" in r[2]],
        "topo_domains": spans("Topological domain"),
        "keywords": kws,
        "pdb": pdb,
        "string": [x["id"] for x in xrefs.get("STRING", [])],
        "alphafold": [x["id"] for x in xrefs.get("AlphaFoldDB", [])],
        "entry_version": e.get("entryAudit", {}).get("entryVersion"),
        "last_update": e.get("entryAudit", {}).get("lastAnnotationUpdateDate"),
    }
