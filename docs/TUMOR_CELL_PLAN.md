# Colon cell, healthy and cancerous (December 23, 2026)

Status: first build done, local only. This file is the record of what the scene is made of, what it
asserts, and what it deliberately does not.

## What it is

One cell of the colon lining, built twice from the same measurements: healthy mucosa and the primary
carcinoma growing beside it, taken from the same eight patients. The viewer holds both as states of
one cell, so a switch at the top left swaps them without moving the camera. Whatever moves on screen
is what the measurements say moved.

Build it with:

    python3 scripts/measure_colon_proteome.py                       # writes config/abundance/colon_*.tsv
    python3 scripts/measure_colon_em.py                             # writes config/shapes/colon_tumor.json
    .venv/bin/python scripts/shape_tumor_cell.py                    # writes config/shapes/colon_tumor_cell.json
    python3 scripts/build_manifest.py config/human_colon.toml --state normal
    python3 scripts/build_scene.py    config/human_colon.toml --state normal --workers 10
    # then the same two with --state tumor, and copy each scene to viewer/scene_colon_<state>/

## Where the numbers come from

| What | Source |
|---|---|
| Copies per cell of 7,383 proteins, both states | Wisniewski et al. 2012, Mol Syst Biol 8:611, [doi 10.1038/msb.2012.44](https://doi.org/10.1038/msb.2012.44), Supplementary Table 7 |
| Nucleus size, healthy against cancer | Lim et al. 2015, Sci Rep 5:18521, [doi 10.1038/srep18521](https://doi.org/10.1038/srep18521) |
| Nucleus and mitochondrion shape, cancer | EMPIAR-11380, D'Imprima et al. 2023, [doi 10.1016/j.devcel.2023.03.001](https://doi.org/10.1016/j.devcel.2023.03.001) |
| Cell height and width | Wang et al. 2018, [doi 10.1016/j.jcmgh.2017.10.007](https://doi.org/10.1016/j.jcmgh.2017.10.007) |
| Structures, places in the cell, everything else | the same sources as the other human cells |

The proteomics is a median over the eight patients. The authors measured copies per cell with their
Total Protein Approach, assuming one cell volume (1400 um3) and one protein content (20%) for both
states. Their totals, about 4.8 billion protein molecules per cell, come out of this build as 4.4 and
4.2 billion.

The two scenes are built from one config, one packing seed and one type list, so a protein sits in
the same compartment in both and only its count differs.

## What the measurements say

Of 7,383 proteins measured in both, 62% change by less than twofold. The ones that at least double or
halve hold about a third of the cell's molecules. Cancer here is not a cell rebuilt from scratch; it
is a cell with a few things turned up hard and a few turned off.

| Story | Protein | Healthy | Cancer |
|---|---|---|---|
| Sugar comes in faster | GLUT1 (SLC2A1) | 45,000 | 685,000 |
| Building blocks come in faster | LAT1 (SLC7A5) | 1,100 | 17,000 |
| Fat made on site | Fatty acid synthase | 339,000 | 1,066,000 |
| Breathing with oxygen thins out | Complex I (NDUFS1) | 1,596,000 | 296,000 |
| DNA copying rises | PCNA | 742,000 | 2,069,000 |
| Fewer samples shown to immune cells | Beta-2 microglobulin | 10,642,000 | 2,575,000 |
| The day job stops | Mucin 2 | 2,415,000 | 109,000 |
| The nucleus grows | widest slice | 33 um2 | 59 um2 |

## What it does not claim

- **The cells are the same size here.** The source assumed one volume for both, so the counts inside
  would not match a cell drawn larger. The scanned tumor tissue holds about 1,900 to 2,200 um3 for each
  nucleus, so its cells are nearer 1.5 times 1400 um3.
- **The samples are tissue, not single cells.** Normal colon epithelium also holds goblet and
  hormone-making cells. Part of the fall in mucin and chromogranin is those cells being absent from
  the tumor sample, not one cell changing its mind.
- **Two measurements disagree about mitochondria.** The two-photon study saw more mitochondrial stain
  in cancer; this proteomics saw fewer respiratory-chain proteins. Amount and composition are not the
  same thing. The scene follows the proteomics and says so.
- **No blood vessel, no immune cell, no mutation yet.** VEGF, HIF-1 alpha and PD-L1 were not detected
  in this proteomics, so nothing about blood supply or immune checkpoints is drawn from it.
- **Neither cell outline was traced.** The healthy cell is a drawn column with a brush border on the top
  fifth. The cancer cell is the share of the scanned block its own nucleus claims, by the rule that draws
  its neighbors (`scripts/shape_tumor_cell.py`). It is nucleus 12 of 44: the whole nucleus nearest the
  middle whose share is within a fifth of 1400 um3 and holds a nucleus of the size measured in patients.
  Its share, 1,621 um3, is drawn at 95% so it holds exactly 1400. Its neighbors are drawn at full size,
  which leaves a gap of about half a micrometer around it.
- **How many microvilli the cancer cell keeps is unknown here.** None are drawn. Villin, espin and
  myosin-1a were not detected in either state, so the counts cannot settle it.
- **Protein groups.** Mass spectrometry cannot always tell family members apart. A measured group's
  copies go to one protein, with the rest named beside it: 7,092 groups, 390 further members.

## The neighborhood, the mutation and treatment

**Where the cell is.** Two neighborhoods, picked in the Views panel and visited by the tour. Switching
state carries the neighborhood across as the one that state belongs in, so one click changes both what
the cell is full of and the shape of the tissue around it.

`tumor` is placed from a scan. The 44 nuclei labeled in a 49 by 45 by 54 um block of a patient's colorectal
cancer organoid give every neighbor its position, size and lean (`scripts/measure_colon_em.py`,
EMPIAR-11380), after one rotation that stands a level part of this cell's own surface under the molecular
region. That scan labeled nuclei and not
cell outlines, so the outlines are inferred: the space is divided among the nuclei, each taking what is
nearest to it for its size, which gives the flat shared faces cells have when packed. Nuclei fill 19.9% of
the tissue that was really imaged. The front of the block is cut open so the cell being studied can be
seen, and cells stop where the vessel runs. Closer than a view of the whole cell, the tissue steps aside.
The vessel, its sprouts and the lymphocytes are drawn, not measured: organoids
grow in gel and have no blood supply. Its average width, 9.5 um, is the one measured in human colorectal
cancer, against 7.6 um in healthy mucosa (Ciocalteu et al. 2014,
[doi 10.1371/journal.pone.0091084](https://doi.org/10.1371/journal.pone.0091084)). How the width changes
along it is drawn. Tumor vessels are leaky, with openings between their lining cells averaging 1.7 um in
mouse mammary tumors (Hashizume et al. 2000,
[doi 10.1016/s0002-9440(10)65006-7](https://doi.org/10.1016/S0002-9440(10)65006-7)).

`mucosa` is drawn: columns of this cell's height and taper on a hexagonal grid of the 9 um width
measured for human colonocytes, standing on a basement membrane with a capillary below. A human colon
crypt is about 74 um across and 433 um deep.

The evidence for all of this, with the raw scan slices, is the page at
https://claude.ai/artifact/MCBCgCN93kHNqXbnnkVAaS

**The mutation.** KRAS is in the scene, and a tour stop explains that about four in ten colon tumors
change one letter of it, most often at position 12. The protein drawn is the ordinary one: this scene
counts proteins, it does not read their sequence, and the stop says that rather than implying otherwise.

**Treatment.** A panel in Inspect lists five treatments with what each is aimed at, who it suits, and
the structure that shows it, and takes you to that protein in the cell. No drug is drawn: nothing about
a drug was measured in these patients and a treated cell was never sampled. Each row is marked with
whether its target is in this patch, measured but too scarce to appear here, or not detected at all.
VEGF-A and PD-L1 fall in the last group, which is itself worth saying. Sotorasib with panitumumab was
approved for KRAS G12C colorectal cancer in January 2025, and G12C is only 3 to 4 in 100 of these
tumors; pembrolizumab was approved first-line for mismatch-repair-deficient colorectal cancer in June
2020; cetuximab and panitumumab need a test showing KRAS and NRAS are unmutated.

**Featured Views, coloring and animations.** The cell's tour stops are also its Featured Views. A color
mode, on by default here, paints every protein by how much of it the measurements found in one state
against the other: red for more in the cancer cell, blue for less, gray where the change is under 1.5
times either way, and a plain neutral where nothing was measured. Three camera journeys and three shots
are set up for both states.

**Proteins the story needs.** `selection.always` in the config keeps them whatever the filters say.
Without it a protein that lives in four places at once, as beta-catenin and EGFR do, falls below the
threshold in all of them and is dropped from the cell entirely.

## What is worth adding next

1. **The adenoma in between.** Wisniewski et al. 2015 ([doi 10.1021/acs.jproteome.5b00523](https://doi.org/10.1021/acs.jproteome.5b00523))
   measured normal, adenoma and cancer with 10,000 proteins. That would make the switch a three-step
   progression. Its tables are behind the publisher, so they need another route.
2. **The changed amino acid itself.** The viewer draws residues but cannot yet color one. Showing
   position 12 of KRAS, and the drug bound beside it, would make the mutation visible rather than told.
3. **Measured outlines.** The healthy lining is drawn, and the tumor cells have inferred outlines. The organoid scans in
   EMPIAR-11380 hold real cell junctions and microvilli that could replace the guesswork.
4. **The drug molecules.** Each treatment names a solved structure of the drug on its target. Drawing
   them would need a way to show a molecule that is not part of the cell without implying it is.
