"""Measured protein abundances of Thermotoga maritima, as shares in parts per million.

    python3 -I scripts/measure_tmaritima_proteome.py <folder>

Source: Latif et al. 2013, PLoS Genetics 9:e1003485, doi 10.1371/journal.pgen.1003485 (CC BY). Table S9 gives,
for proteins seen in cells growing in log phase, spectral counts divided by the number of peptides trypsin can
make from the protein. That is proportional to the number of copies, so the values only have to be scaled to
add up to one million. Table S1 links the study's gene names to the original TM numbers, which UniProt uses.

The folder holds the two supplementary files as downloaded, journal.pgen.1003485.s005 (Table S1) and
journal.pgen.1003485.s013 (Table S9). Spreadsheets are untrusted input: run with -I, as above.
Writes config/abundance/tmaritima_ppm.csv.
"""
import csv
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
OUT = Path(__file__).resolve().parents[1] / "config/abundance/tmaritima_ppm.csv"


def rows(path):
    z = zipfile.ZipFile(path)
    shared = ["".join(t.text or "" for t in si.iter(NS + "t")) for si in ET.fromstring(z.read("xl/sharedStrings.xml"))]
    for r in ET.fromstring(z.read("xl/worksheets/sheet1.xml")).iter(NS + "row"):
        row = {}
        for c in r.iter(NS + "c"):
            v = c.find(NS + "v")
            if v is not None:
                row[re.match("[A-Z]+", c.get("r")).group()] = shared[int(v.text)] if c.get("t") == "s" else v.text
        yield row


def main():
    src = Path(sys.argv[1])
    find = lambda tag: next(p for p in sorted(src.iterdir()) if p.name.split(".")[0].endswith(tag) or p.name.endswith(tag))
    locus = {}
    for r in rows(find("s005")):
        old = r.get("B", "")
        if r.get("A", "").startswith("Tmari_") and re.match(r"TM_?\d+", old):
            locus[r["A"]] = "TM_" + re.sub(r"\D", "", old.split(",")[0].split("/")[0]).zfill(4)
    value, unknown = {}, 0
    for r in rows(find("s013")):
        g = r.get("A", "")
        if not g.startswith("Tmari_"):
            continue
        if g not in locus:
            unknown += 1
            continue
        value[locus[g]] = max(value.get(locus[g], 0.0), float(r["B"]))      # a few genes are listed twice
    total = sum(value.values())
    with OUT.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["locus", "ppm"])
        for k, v in sorted(value.items(), key=lambda q: -q[1]):
            w.writerow([k, round(v / total * 1e6, 2)])
    print(f"{len(value)} proteins, {unknown} without a TM number, written to {OUT.name}")


if __name__ == "__main__":
    main()
