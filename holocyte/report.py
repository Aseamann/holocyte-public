"""Coverage report: what share of the proteome (by type and by copy number) has a structure,
an orientation and a copy number, and which entries need attention."""
from __future__ import annotations

import collections
import json
from pathlib import Path


def _pct(a, b):
    return f"{100.0 * a / b:.0f}%" if b else "n/a"


def source(m: dict) -> str:
    """What the copy numbers came from: the dataset's own name where it has one, else PaxDb."""
    src = (m.get("sources") or {}).get("paxdb") or {}
    if str(src.get("file", "")).endswith(".csv"):      # a published table the config pointed at
        return (src.get("name") or "the published table").split(",")[0]
    return "PaxDb"


def summarize(m: dict) -> dict:
    E = m["entries"]
    n = len(E)
    copies = lambda e: e["abundance"]["copies_per_cell"] or 0  # noqa: E731
    tot_copies = sum(copies(e) for e in E)
    has_copy = [e for e in E if e["abundance"]["ppm"] is not None]
    has_struct = [e for e in E if e["structure"]["source"] != "none"]
    pdb_ = [e for e in E if e["structure"]["source"] == "PDB"]
    af_ = [e for e in E if e["structure"]["source"] == "AlphaFold DB"]
    conf = [e for e in has_struct if not e["structure"]["needs_attention"]]
    mem = [e for e in E if e["membrane"]]
    mem_or = [e for e in mem if e["membrane"].get("orientation")]
    opm_ = [e for e in mem if (e["membrane"].get("orientation") or {}).get("source") == "OPM"]
    comp = collections.Counter(e["localization"]["compartment"] for e in E)
    comp_copies = collections.Counter()
    for e in E:
        comp_copies[e["localization"]["compartment"]] += copies(e)
    loc_src = collections.Counter(e["localization"]["source"].split(" (")[0].split(":")[0] for e in E)
    attention = sorted((e for e in E if e["structure"]["needs_attention"]),
                       key=lambda e: -copies(e))
    return {
        "n": n, "tot_copies": tot_copies,
        "rows": [
            (f"Copy number (detected in {source(m)})", len(has_copy), sum(copies(e) for e in has_copy)),
            ("Any structure", len(has_struct), sum(copies(e) for e in has_struct)),
            ("  experimental (PDB)", len(pdb_), sum(copies(e) for e in pdb_)),
            ("  AlphaFold DB", len(af_), sum(copies(e) for e in af_)),
            ("Structure confidence >= threshold", len(conf), sum(copies(e) for e in conf)),
            ("Membrane-associated", len(mem), sum(copies(e) for e in mem)),
            ("  with an orientation", len(mem_or), sum(copies(e) for e in mem_or)),
            ("  oriented by OPM", len(opm_), sum(copies(e) for e in opm_)),
        ],
        "compartments": [(c, comp[c], comp_copies[c]) for c, _ in comp.most_common()],
        "loc_sources": loc_src.most_common(),
        "attention": attention,
    }


def to_markdown(m: dict) -> str:
    s = summarize(m)
    n, tc = s["n"], s["tot_copies"]
    org = m["organism"]
    L = [f"# Coverage report: {org['name']}", "",
         f"Built {m['built']}. {n} proteins from UniProt proteome {org['proteome']}; "
         f"about {tc:,.0f} protein copies per cell "
         f"({m['sources']['total_proteins_per_cell']['method']}).", "",
         "| Item | Proteins | Share of types | Share of copies |", "| --- | ---: | ---: | ---: |"]
    for name, k, c in s["rows"]:
        L.append(f"| {name} | {k} | {_pct(k, n)} | {_pct(c, tc)} |")
    L += ["", "## Compartments", "", "| Compartment | Proteins | Copies per cell |", "| --- | ---: | ---: |"]
    for c, k, cp in s["compartments"]:
        L.append(f"| {c} | {k} | {cp:,.0f} |")
    L += ["", "## Where localization came from", ""]
    for src, k in s["loc_sources"]:
        L.append(f"- {src}: {k}")
    L += ["", "## Complexes", ""]
    for c in m.get("complexes", []):
        L.append(f"- {c['name']}: PDB {c['structure']['id']} ({c['structure'].get('title', '')}), "
                 f"{c['abundance']['copies_per_cell']} copies ({c['abundance']['source']})")
    L += ["", "## Needs attention (low structure confidence), most abundant first", "",
          "| Gene | Accession | Name | Copies | Source | Confidence |", "| --- | --- | --- | ---: | --- | ---: |"]
    for e in s["attention"][:40]:
        st = e["structure"]
        L.append(f"| {e['gene'] or e['locus']} | {e['accession']} | {e['name'][:48]} | "
                 f"{e['abundance']['copies_per_cell']:,.0f} | {st['source']} | {st['confidence']:.2f} |")
    if len(s["attention"]) > 40:
        L.append(f"\n{len(s['attention']) - 40} more in manifest.json (structure.needs_attention).")
    L += ["", "## Gaps and caveats", "",
          f"- Abundance is the weak spot: {source(m)} gives relative ppm; absolute copies assume a total "
          "from cell volume and protein density.",
          "- Membrane orientation uses OPM only where the chosen PDB entry is in OPM; others are "
          "oriented from UniProt TM spans and topology (a PPM stand-in).",
          "- Oligomeric states are not modeled yet (monomers except configured complexes).",
          f"- Glycans: {collections.Counter(e['glycans']['glygen_status'] for e in m['entries']).most_common()}."]
    return "\n".join(L) + "\n"


def write(m: dict, out_dir: Path) -> Path:
    p = out_dir / "coverage.md"
    p.write_text(to_markdown(m))
    (out_dir / "coverage.json").write_text(json.dumps(
        {k: v for k, v in summarize(m).items() if k != "attention"}, indent=1))
    return p


def write_region(m: dict, out_dir: Path) -> Path:
    """Coverage report for a region manifest (human)."""
    E = m["entries"]
    by = collections.defaultdict(list)
    for e in E:
        by[e["localization"]["region_compartment"]].append(e)
    L = [f"# Coverage report: {m['organism']['name']}", "", f"Built {m['built']}. {len(E)} protein entries "
         f"({len({e['uniprot'] for e in E})} distinct proteins) and {len(m['complexes'])} complexes.", "",
         "| Compartment | Proteins kept | Candidates | Share of compartment abundance | AlphaFold mean confidence |",
         "| --- | ---: | ---: | ---: | ---: |"]
    for c, v in sorted(m["selection"].items(), key=lambda kv: -kv[1]["kept"]):
        es = by.get(c, [])
        conf = sum(e["structure"]["confidence"] for e in es) / len(es) if es else 0
        L.append(f"| {c} | {v['kept']} | {v['candidates']} | {v['abundance_share']:.0%} | {conf:.2f} |")
    src = collections.Counter(e["localization"]["source"].split(":")[0] for e in E)
    L += ["", "## Where localization came from", ""] + [f"- {k}: {n}" for k, n in src.most_common()]
    modes = collections.Counter(e["localization"]["membrane_mode"] for e in E if e["localization"]["membrane_mode"])
    L += ["", "## Plasma membrane attachment", ""] + [f"- {k}: {n}" for k, n in modes.most_common()]
    gly = sum(len(e["glycans"]["sites"]) for e in E)
    L += ["", f"Glycosylation sites on kept proteins: {gly} (UniProt CARBOHYD).", "", "## Complexes", ""]
    for c in m["complexes"]:
        L.append(f"- {c['name']}: PDB {c['structure']['id']} ({c['structure'].get('title', '')}); "
                 f"{len(c['members'])} member proteins; membrane chains {c['membrane_chains'] or 'n/a'}")
    p = out_dir / "coverage.md"
    p.write_text("\n".join(L) + "\n")
    return p
