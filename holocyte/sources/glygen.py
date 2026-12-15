"""GlyGen: glycosylation sites (mainly eukaryotes; most bacteria return nothing)."""
from __future__ import annotations

from ..http import CachedClient


def glycosylation(client: CachedClient, accession: str, timeout: float = 20.0) -> dict:
    """{"sites": [...], "status": "found" | "not_in_glygen"}."""
    data = client.post_json(f"https://api.glygen.org/protein/detail/{accession}/", {}, allow_404=True,
                              timeout=timeout, retries=0)
    if not data or "error_list" in data:
        return {"sites": [], "status": "not_in_glygen"}
    sites = []
    for g in data.get("glycosylation", []) or []:
        sites.append({"position": g.get("start_pos"), "residue": g.get("residue"),
                      "type": g.get("type"), "glytoucan": g.get("glytoucan_ac")})
    return {"sites": sites, "status": "found"}
