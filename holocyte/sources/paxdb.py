"""PaxDb: whole-organism protein abundance (ppm)."""
from __future__ import annotations

from ..http import CachedClient

BASE = "https://pax-db.org/downloads/latest/datasets"


def list_datasets(client: CachedClient, taxid: int) -> list[str]:
    html = client.get_text(f"{BASE}/{taxid}/")
    import re
    return sorted(set(re.findall(r'href="(%d-[^"]+\.txt)"' % taxid, html)))


def fetch_dataset(client: CachedClient, taxid: int, filename: str) -> tuple[dict, dict]:
    """Returns ({string_id: {"ppm": float, "gene": str}}, header metadata)."""
    text = client.get_text(f"{BASE}/{taxid}/{filename}")
    header, rows = {}, {}
    for line in text.splitlines():
        if line.startswith("#"):
            if ":" in line:
                k, v = line[1:].split(":", 1)
                header[k.strip()] = v.strip()
            continue
        parts = line.split("\t")
        if len(parts) >= 3:
            try:
                rows[parts[1]] = {"ppm": float(parts[2]), "gene": parts[0]}
            except ValueError:
                pass
    header["retrieved"] = client.last_meta.get("fetched", "")
    header["url"] = client.last_meta.get("url", "")
    return rows, header
