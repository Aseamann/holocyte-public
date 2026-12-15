"""AlphaFold DB: predicted models with per-residue pLDDT."""
from __future__ import annotations

from ..http import CachedClient

API = "https://alphafold.ebi.ac.uk/api/prediction/"


def prediction(client: CachedClient, accession: str) -> dict | None:
    data = client.get_json(API + accession, allow_404=True)
    if not data:
        return None
    # Prefer the canonical full-length model (AF-<acc>-F1), never an isoform model when it exists.
    canon = f"AF-{accession}-F1"
    data = sorted(data, key=lambda d: (d.get("modelEntityId") != canon, bool(d.get("isIsoform")),
                                       d.get("modelEntityId", "")))
    return data[0]


def homo_oligomer(client: CachedClient, accession: str, min_iptm: float = 0.75) -> dict | None:
    """Best predicted homo-oligomer for a protein in AlphaFold DB (complex models), or None.
    Returns the complex record plus the model's prediction record (with cifUrl)."""
    data = client.get_json(f"https://alphafold.ebi.ac.uk/api/complex/{accession}", allow_404=True) or []
    if isinstance(data, dict):
        data = [data] if data else []
    # ipTM alone cannot identify a homomer or supply a missing chain count.
    # Require a single explicit UniProt species before charging its copy budget.
    def matches(d):
        parts = d.get("complexComposition") or []
        return (len(parts) == 1 and parts[0].get("identifier") == accession
                and parts[0].get("identifierType") == "uniprotAccession"
                and isinstance(parts[0].get("stoichiometry"), int)
                and parts[0]["stoichiometry"] >= 2)

    homo = [d for d in data if d.get("assemblyType") == "Homo" and matches(d)
            and (d.get("complexPredictionAccuracy_ipTM") or 0) >= min_iptm]
    if not homo:
        return None
    best = max(homo, key=lambda d: (d.get("complexPredictionAccuracy_ipTM") or 0))
    pred = client.get_json(API + best["modelEntityId"], allow_404=True)
    if not pred:
        return None
    pred = pred[0] if isinstance(pred, list) else pred
    n = best["complexComposition"][0]["stoichiometry"]
    return {"complex": best, "prediction": pred, "n": n}


def model_cif(client: CachedClient, pred: dict) -> str:
    return client.get_text(pred["cifUrl"])
