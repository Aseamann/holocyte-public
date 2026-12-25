#!/usr/bin/env python3
"""Relative protein amounts for a human pancreatic beta cell, from two open data sets.

    python3 scripts/measure_beta_proteome.py [--islets unproc_prot.csv --donors donor.csv]

Writes config/abundance/beta_cell.tsv, which the beta cell scene build reads.

1. Beta cells. Mardamshina et al. 2026 (Nat Commun, doi 10.1038/s41467-026-77890-6, CC BY 4.0) cut
   beta cells, picked by their stains, out of pancreas sections with a laser: pools of about 100
   cells from two human donors. Supplementary Data 3 lists what mass spectrometry found in each pool.
   This script downloads it and uses the seven pools of plain beta cells.
2. Whole islets. Kolic et al. 2024 (Cell Metab, doi 10.1016/j.cmet.2024.06.001, CC BY) measured islets
   of 134 donors. The table is served by HumanIslets.com (Ewald et al. 2025, doi
   10.1016/j.cmet.2024.09.001), which has no fixed address for it: choose Data Download, all donors,
   and pass the two files. The 95 donors without diabetes or prediabetes are used.

A protein must be in both. Its amount is the middle of the two on a log scale. The first set is the
right cell but only two donors and very little material, the second has many donors but is about half
beta cells, so each covers the other's weak side.

What the numbers are not. They are shares, not counted copies: signal divided by the number of
peptides a protein can give (iBAQ). Copies per cell use one assumed total. Insulin is read far too
low, because it is tiny, crosslinked and gives three usable peptides, so the scene takes insulin from
the size of its crystals and not from this table (docs/BETA_CELL_PLAN.md).
"""
import argparse
import csv
import math
import re
import statistics as st
import sys
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from holocyte import human  # noqa: E402
from holocyte.http import CachedClient  # noqa: E402

URL = "https://pmc-oa-opendata.s3.amazonaws.com/PMC13710848.1/41467_2026_77890_MOESM6_ESM.xlsx"
CACHE = ROOT / "data/cache/beta"
OUT = ROOT / "config/abundance/beta_cell.tsv"
PLAIN_BETA = re.compile(r"_(CHGA\.CPEP|CPEP\.RBP4|CPEP\.NPDC1\.RBP4(small)?)_cl")
MOLECULES = 2.6e9        # assumed: about 2.7 million protein molecules per um3 of cytoplasm, 950 um3 cell
NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def sheet_rows(path):
    """Rows of the first sheet of an .xlsx file."""
    z = zipfile.ZipFile(path)
    text = ["".join(t.text or "" for t in si.iter(NS + "t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(NS + "si")]
    for row in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(NS + "row"):
        out = []
        for c in row.iter(NS + "c"):
            k = 0
            for ch in re.match("[A-Z]+", c.get("r"))[0]:
                k = k * 26 + ord(ch) - 64
            out += [""] * (k - len(out))
            v = c.find(NS + "v")
            out[k - 1] = "" if v is None else text[int(v.text)] if c.get("t") == "s" else v.text
        yield out


def peptides(p):
    """Tryptic peptides of 7 to 30 residues in the mature chain."""
    s = p["sequence"][p["signal"][0][1] if p["signal"] else 0:]
    return max(1, sum(7 <= len(x) <= 30 for x in re.split(r"(?<=[KR])(?!P)", s)))


def beta_cells(P):
    f = CACHE / URL.rsplit("/", 1)[1]
    if not f.is_file():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(urllib.request.urlopen(URL, timeout=300).read())
    rows = list(sheet_rows(f))
    head = rows[1]
    cols = [i for i, h in enumerate(head) if PLAIN_BETA.search(h)]
    print(f"{len(cols)} beta cell pools: " + ", ".join(head[i] for i in cols))
    acc = head.index("ProteinGroups")
    out = {}
    for r in rows[2:]:
        v = [float(r[i]) for i in cols if i < len(r) and r[i] not in ("", "NaN")]
        p = next((P[a.split("-")[0]] for a in r[acc].split(";") if a.split("-")[0] in P), None)
        if p and len(v) > len(cols) / 2:
            out[p["accession"]] = out.get(p["accession"], 0) + 2 ** st.median(v) / peptides(p)
    return out


def islets(P, table, donors):
    plain = {r["record_id"] for r in csv.DictReader(open(donors, newline="")) if r["diagnosis_computed"] == "None"}
    rows = csv.reader(open(table, newline=""))
    head = next(rows)
    cols = [i for i, h in enumerate(head) if h in plain]
    print(f"{len(cols)} islet donors without diabetes")
    out = {}
    for r in rows:
        v = [float(r[i]) for i in cols if r[i] not in ("", "NA")]
        if r[0] in P and len(v) > len(cols) / 2:
            out[r[0]] = st.median(v) / peptides(P[r[0]])
    return out


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--islets", default=CACHE / "unproc_prot.csv")
    a.add_argument("--donors", default=CACHE / "donor.csv")
    a = a.parse_args()
    up, _ = human.fetch_uniprot_tsv(CachedClient(ROOT / "data/cache"))
    P = {r["Entry"]: human.parse_row(r) for r in up}
    # Both insulin entries are read from the same peptides. The plain one is used.
    P.pop("F8WCM5", None)
    A, B = beta_cells(P), islets(P, a.islets, a.donors)
    both = sorted(set(A) & set(B))
    x, y = [A[k] for k in both], [B[k] for k in both]
    print(f"{len(A)} proteins in beta cells, {len(B)} in islets, {len(both)} in both")
    rank = lambda v: {k: i for i, k in enumerate(sorted(range(len(v)), key=v.__getitem__))}  # noqa: E731
    rx, ry, n = rank(x), rank(y), len(both)
    rho = 1 - 6 * sum((rx[i] - ry[i]) ** 2 for i in range(n)) / (n * (n * n - 1))
    print(f"the two sets agree with a rank correlation of {rho:.2f}")
    sx, sy = sum(x), sum(y)
    share = {k: math.sqrt(A[k] / sx * B[k] / sy) for k in both}
    total = sum(share.values())
    mass = sum(share[k] * P[k]["mass_da"] for k in both)
    # Alpha tubulin 1A and 1B differ by two amino acids, so both sets file their shared peptides under one name.
    # 1B is the form most tissues make, and the one the microtubule here is built from.
    name = {k: (P[k]["gene"], k) for k in both}
    if "Q71U36" in name and "P68363" not in name:
        name["Q71U36"] = ("TUBA1B", "P68363")
    lines = ["#source: Mardamshina et al. 2026 Nat Commun (doi 10.1038/s41467-026-77890-6, CC BY 4.0), laser-cut human beta cells, "
             "and Kolic et al. 2024 Cell Metab (doi 10.1016/j.cmet.2024.06.001) through HumanIslets.com, human islets, 95 donors without diabetes",
             "#method: share of molecules (intensity per possible peptide), middle of the two sets on a log scale",
             f"#note: shares, not counted copies. Copies assume {MOLECULES:.2g} protein molecules per cell. Insulin is read far too low here and is not taken from this table",
             "#note: TUBA1A and TUBA1B cannot be told apart by most peptides and are listed as TUBA1B",
             "gene\tuniprot\tppm_mass\tcopies_per_cell"]
    for k in sorted(both, key=lambda k: -share[k]):
        lines.append(f"{name[k][0]}\t{name[k][1]}\t{share[k] * P[k]['mass_da'] / mass * 1e6:.4f}\t{share[k] / total * MOLECULES:.0f}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n")
    print(f"{OUT.relative_to(ROOT)}: {len(both)} proteins")


if __name__ == "__main__":
    main()
