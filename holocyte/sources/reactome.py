"""Reactome (CC BY 4.0): human pathways and their UniProt participants, at every level of the hierarchy.
Chosen over KEGG because its license allows redistributing the derived per-scene pathway files."""
from __future__ import annotations

import json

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


def reactions(client: CachedClient, species: str = "Homo sapiens") -> tuple[dict, dict]:
    """({reaction_id: {accession, ...}}, {reaction_id: name}) from UniProt2ReactomeReactions."""
    text = client.get_text(f"{BASE}/UniProt2ReactomeReactions.txt", timeout=900)
    accs: dict[str, set] = {}
    names: dict[str, str] = {}
    for line in text.splitlines():
        f = line.split("\t")
        if len(f) < 6 or f[5] != species:
            continue
        accs.setdefault(f[1], set()).add(f[0].split("-")[0])
        names[f[1]] = f[3]
    return accs, names


def ordered_events(client: CachedClient, pid: str) -> list:
    """Reaction IDs directly inside one pathway, in the order Reactome's curators list them.
    Side pathways are left out. The order reads as a sequence but is not a kinetic model."""
    text = client.get_text(f"https://reactome.org/ContentService/data/query/{pid}", timeout=60)
    return [e["stId"] for e in json.loads(text).get("hasEvent", [])
            if isinstance(e, dict) and e.get("schemaClass") != "Pathway"]
