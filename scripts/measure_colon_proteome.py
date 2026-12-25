#!/usr/bin/env python3
"""Copies per cell for a healthy colon cell and a colon cancer cell from the same patients.

    python3 scripts/measure_colon_proteome.py

Writes config/abundance/colon_normal.tsv, colon_tumor.tsv and colon_change.json, which the colon
scene builds read. Needs xlrd for the published spreadsheet.

Wisniewski et al. 2012 (Mol Syst Biol 8:611, doi 10.1038/msb.2012.44) microdissected normal mucosa
and primary carcinoma from the same eight patients and published copies per cell for both, measured
by their Total Protein Approach. Supplementary Table 7 holds those numbers; this script reads the
median over the eight patients, which is steadier than the mean on tissue this variable.

What the numbers assume. The authors used one cell volume, 1400 um3, and one protein content, 20% of
the cell, for both states, so a difference here is a difference in composition, not in cell size. Real
colon cancer cells are not the same size as enterocytes. Their own total, about 4.8 billion protein
molecules per cell, is the same in both states within error.
"""
import json
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
URL = "https://pmc-oa-opendata.s3.amazonaws.com/PMC3472694.1/msb201244-s8.xls"
SHEET = "CRC Norm & Cancer"
OUT = ROOT / "config/abundance"
def sheet():
    import xlrd
    f = ROOT / "data/cache/colon" / URL.rsplit("/", 1)[1]
    if not f.is_file():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(urllib.request.urlopen(URL, timeout=300).read())
    return xlrd.open_workbook(str(f)).sheet_by_name(SHEET)


def rows():
    s = sheet()
    head = [a or b for a, b in zip(s.row_values(0), s.row_values(1))]
    # two header rows: "Normal enterocyte" and "Adenocarcinoma cells", each Average/St.dev/Median
    med = [i for i, h in enumerate(head) if h == "Median"]
    assert len(med) == 2, head
    out = []
    for r in range(2, s.nrows):
        v = s.row_values(r)
        gene = str(v[2]).split(";")[0].strip()
        acc = [a.split("-")[0] for a in str(v[3]).split(";") if a.strip()]
        try:
            kda, n, t = float(v[4]), float(v[med[0]] or 0), float(v[med[1]] or 0)
        except ValueError:
            continue
        if not acc or not gene or kda <= 0 or max(n, t) <= 0:
            continue
        out.append({"gene": gene, "acc": acc, "kda": kda, "normal": n, "tumor": t})
    return out


def main():
    data = rows()
    print(f"{len(data)} proteins with copies per cell in at least one state")
    # Everything the paper measured is written out. Which proteins belong to this cell is decided
    # at build time, where each accession is matched to its current UniProt entry and the config's
    # exclusion lists apply; the gene names here are 2012 aliases and cannot carry that decision.
    kept = data
    OUT.mkdir(parents=True, exist_ok=True)
    for state in ("normal", "tumor"):
        total = sum(d[state] for d in kept)
        mass = sum(d[state] * d["kda"] for d in kept)
        lines = [f"#source: Wisniewski et al. 2012 Mol Syst Biol 8:611 (doi 10.1038/msb.2012.44), "
                 f"Supplementary Table 7, median of 8 patients, {'normal mucosa' if state == 'normal' else 'primary carcinoma'}",
                 "#method: the authors' Total Protein Approach, one cell volume (1400 um3) and protein "
                 "content (20%) for both states",
                 "#note: ppm_mass is this protein's share of the protein mass the paper measured, "
                 "contaminants included; the build decides what belongs to the cell",
                 "gene\tuniprot\tppm_mass\tcopies_per_cell"]
        for d in sorted(kept, key=lambda x: -x[state]):
            if d[state] <= 0:
                continue
            # The gene names are 2012 aliases, so every accession is written and the build matches on those.
            lines.append(f"{d['gene']}\t{';'.join(d['acc'])}\t{d[state] * d['kda'] / mass * 1e6:.4f}\t{d[state]:.0f}")
        (OUT / f"colon_{state}.tsv").write_text("\n".join(lines) + "\n")
        print(f"  {state}: {total:.3g} protein molecules per cell, {len(lines) - 4} proteins")
    # What changed, for the scene's own text. Both states must have measured the protein.
    change = []
    for d in kept:
        if min(d["normal"], d["tumor"]) <= 0:
            continue
        change.append({"gene": d["gene"], "uniprot": d["acc"][0], "accessions": d["acc"], "normal": round(d["normal"]),
                       "tumor": round(d["tumor"]), "ratio": round(d["tumor"] / d["normal"], 3)})
    change.sort(key=lambda x: -x["ratio"])
    (OUT / "colon_change.json").write_text(json.dumps({
        "source": "doi 10.1038/msb.2012.44 Supplementary Table 7",
        "cells": "8 patients, matched normal mucosa and primary carcinoma, laser microdissected",
        "method": "median copies per cell over the patients; the authors assumed the same 1400 um3 cell "
                  "and 20% protein content for both states, so these are differences in composition",
        "proteins": change}, indent=1) + "\n")
    print(f"  colon_change.json: {len(change)} proteins measured in both states")
    for d in change[:10]:
        print(f"   up   {d['gene']:9s} {d['normal']:>12,} -> {d['tumor']:>12,}  x{d['ratio']}")
    for d in change[-6:]:
        print(f"   down {d['gene']:9s} {d['normal']:>12,} -> {d['tumor']:>12,}  x{d['ratio']}")


if __name__ == "__main__":
    main()
