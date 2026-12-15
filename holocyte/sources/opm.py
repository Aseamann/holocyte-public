"""OPM (Orientations of Proteins in Membranes): membrane-oriented PDB entries."""
from __future__ import annotations

from ..http import CachedClient

API = "https://opm-back.cc.lehigh.edu/opm-backend/primary_structures"
ASSETS = "https://opm-assets.storage.googleapis.com/pdb/{}.pdb"


def lookup(client: CachedClient, pdb_id: str) -> dict | None:
    """OPM record (thickness, tilt, membrane type) for a PDB id, or None."""
    res = client.get_json(API, params={"search": pdb_id.lower()}, allow_404=True)
    for o in (res or {}).get("objects", []):
        if o.get("pdbid", "").lower() == pdb_id.lower():
            return o
    return None


def oriented_pdb(client: CachedClient, pdb_id: str) -> str | None:
    """PDB-format coordinates already in the OPM membrane frame (z = membrane normal)."""
    return client.get_text(ASSETS.format(pdb_id.lower()), allow_404=True)
