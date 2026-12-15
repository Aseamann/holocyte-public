# Holocyte

**The whole cell, molecule by molecule.** Holocyte assembles a cell from real structural data (proteins, complexes, membranes, DNA and, soon, glycans and matrix) and renders it in an illustration style, in real time in the browser or path-traced in Blender.

The first organism is *Mycoplasma pneumoniae* M129. Its scene has about 148,000 molecules of 624 kinds in a 700 nm cell. Each is modeled from AlphaFold DB or the PDB, counted from PaxDb proteomics and placed by its known or predicted location. The browser viewer draws 3.6 million spheres at about 57 fps on an RTX 3070.

The illustration style is inspired by David S. Goodsell's molecular paintings, familiar from the [PDB-101 Molecule of the Month](https://pdb101.rcsb.org/motm/motm-by-date).


## About this repository

This is the public release of Holocyte, published as a snapshot of the working tree rather than a
mirror of day to day history. Development happens in a private repository that also holds
deployment and operational notes; those are not part of this release and nothing here depends on
them. Releases here are refreshed snapshots, so clone or fork from the latest commit.

Holocyte is built on open data and open tools, and is free for anyone to use under the MIT license.
Issues and suggestions are welcome.

## What it does

| Layer | What | Where |
| --- | --- | --- |
| Data | Cached, rate-limited fetchers for UniProt, PaxDb, AlphaFold DB, RCSB PDB, OPM and GlyGen | `holocyte/http.py`, `holocyte/sources/` |
| Manifest | One record per protein with localization, copy number, structure, membrane orientation and glycan sites, each with its source and confidence | `holocyte/manifest.py` |
| Localization | UniProt first; otherwise sequence rules (signal peptides, lipoboxes, TM hydropathy, mitochondrial presequences, KDEL, SKL, NLS) | `holocyte/predict.py` |
| Shapes | Coarse sphere models per structure; membrane proteins oriented in the bilayer; low-confidence regions shown as soft blobs | `holocyte/shapes.py`, `holocyte/structure.py` |
| Packing | Offline packing into the cell: DNA nucleoid, membrane at measured protein density, cytoplasm | `holocyte/pack.py`, `holocyte/scene.py` |
| Scene format | Renderer-independent: instance buffer (32 bytes per molecule) plus shape library | `docs/SCENE_FORMAT.md` |
| Viewer | WebGL2 sphere impostors, ambient occlusion, outlines, smooth level of detail, cutaways, picking with provenance | `viewer/` |
| Stills | Headless Blender Cycles renders as point clouds | `scripts/blender_render.py` |

The roadmap (human T-cell surface, glycocalyx, extracellular matrix, flagella and other assemblies, dynamic labels, membrane flow, art styles, PC/HPC rendering) is in `docs/STATUS.md`.

## Quick start

```bash
uv venv .venv && uv pip install --python .venv numpy scipy
.venv/bin/python scripts/build_manifest.py config/mpneumoniae.toml   # downloads are cached in data/cache
.venv/bin/python scripts/build_scene.py config/mpneumoniae.toml
cp -r data/build/mpneumoniae/scene viewer/scene
cd viewer && python3 -m http.server 8765                            # open http://localhost:8765
```

Blender stills (Blender 4.2 or later):

```bash
blender -b --factory-startup -P scripts/blender_render.py -- \
  --scene data/build/mpneumoniae/scene --out renders/section.png --view section --gpu
```

## License and open science

Holocyte's code is released under the **MIT License** (see `LICENSE`).

Holocyte exists because of open science. It is built on public structures, predictions, proteomics and annotations shared freely by thousands of researchers. **Please share what you make with it the same way:** release images, animations and scenes under **CC0** or **CC BY 4.0** wherever you can. If you publish one, a mention of Holocyte is appreciated but not required.

The underlying data keep their own terms. Credit them when you publish, and check each source's current license:

| Source | Used for | License (check the source for current terms) |
| --- | --- | --- |
| [RCSB PDB](https://www.rcsb.org) | Experimental structures | CC0 1.0 |
| [AlphaFold DB](https://alphafold.ebi.ac.uk) | Predicted structures | CC BY 4.0 (attribution required) |
| [UniProt](https://www.uniprot.org) | Sequences, localization, features | CC BY 4.0 (attribution required) |
| [PaxDb](https://pax-db.org) | Protein abundance | See the PaxDb site |
| [Human Protein Atlas](https://www.proteinatlas.org) | Human subcellular localization | CC BY-SA 4.0 per the HPA site; check before use |
| [OPM](https://opm.phar.umich.edu) | Membrane orientation | See the OPM site |
| [GlyGen](https://www.glygen.org) | Glycosylation sites | See the GlyGen site |

A suggested credit line for renders: *"Made with Holocyte. Structures: PDB and AlphaFold DB (Jumper et al. 2021; Varadi et al. 2024); abundance: PaxDb; annotation: UniProt."*

### Pathways
Pathway membership comes from [Reactome](https://reactome.org) (CC BY 4.0; cite Milacic et al. 2024,
Nucleic Acids Research 52:D672). Reactome was chosen over KEGG because its license allows redistributing
the derived per-scene pathway files. Build them with `scripts/build_pathways.py <config> --viewer <scene folder>`.
