"""Reactome (CC BY 4.0): human pathways and their UniProt participants, at every level of the hierarchy.
Chosen over KEGG because its license allows redistributing the derived per-scene pathway files."""
from __future__ import annotations

from ..http import CachedClient

BASE = "https://reactome.org/download/current"


def uniprot_pathways(client: CachedClient, species: str = "Homo sapiens") -> tuple[dict, dict]:
    """({accession: {pathway_id, ...}}, {pathway_id: name}) from UniProt2Reactome_All_Levels."""
    text = client.get_text(f"{BASE}/UniProt2Reactome_All_Levels.txt", timeout=600)
    by_acc: dict[str, set] = {}
    names: dict[str, str] = {}
    for line in text.splitlines():
        f = line.split("\t")
        if len(f) < 6 or f[5] != species:
            continue
        acc = f[0].split("-")[0]
        by_acc.setdefault(acc, set()).add(f[1])
        names[f[1]] = f[3]
    return by_acc, names


def hierarchy(client: CachedClient) -> dict:
    """{child_id: parent_id} for pathway nesting (first parent when several)."""
    text = client.get_text(f"{BASE}/ReactomePathwaysRelation.txt", timeout=300)
    parent: dict[str, str] = {}
    for line in text.splitlines():
        f = line.split("\t")
        if len(f) == 2 and f[1] not in parent:
            parent[f[1]] = f[0]
    return parent
