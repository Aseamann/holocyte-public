"""RCSB PDB: entry metadata and coordinates."""
from __future__ import annotations

from ..http import CachedClient


def entry(client: CachedClient, pdb_id: str) -> dict | None:
    return client.get_json(f"https://data.rcsb.org/rest/v1/core/entry/{pdb_id.upper()}", allow_404=True)


def coordinates_cif(client: CachedClient, pdb_id: str) -> str | None:
    return client.get_text(f"https://files.rcsb.org/download/{pdb_id.upper()}.cif.gz", allow_404=True)


def search(client: CachedClient, query: dict) -> list[str]:
    res = client.post_json("https://search.rcsb.org/rcsbsearch/v2/query", query, allow_404=True)
    return [r["identifier"] for r in (res or {}).get("result_set", [])]


def search_text_organism(client: CachedClient, text: str, taxid: int, rows: int = 25) -> list[str]:
    q = {"query": {"type": "group", "logical_operator": "and", "nodes": [
        {"type": "terminal", "service": "full_text", "parameters": {"value": text}},
        {"type": "terminal", "service": "text", "parameters": {
            "attribute": "rcsb_entity_source_organism.taxonomy_lineage.id",
            "operator": "exact_match", "value": str(taxid)}}]},
        "return_type": "entry", "request_options": {"paginate": {"start": 0, "rows": rows},
                                                    "results_content_type": ["experimental"]}}
    return search(client, q)
