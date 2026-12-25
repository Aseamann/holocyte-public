# Heart muscle cell (December 24, 2026)

Status: built, on the local viewer only. This file records what the cell is made of and where every number
comes from, and what is drawn and not measured.

## Why this cell

Every Holocyte cell so far packs its molecules at random, because that is what cytoplasm is. The heart
muscle cell is the one place in the body where they form a lattice, and that lattice has been measured
inside unbroken cells. It is the first scene that has to draw order.

## The lattice, measured

Cryo-electron tomography of sarcomeres inside intact cardiomyocytes (Burbaum et al. 2021, Nat Commun 12:4086,
[doi 10.1038/s41467-021-24049-0](https://doi.org/10.1038/s41467-021-24049-0)). The cells are neonatal rat, not
adult human, and the scene says so; the authors note their spacings agree with X-ray diffraction of adult
mammalian heart.

| What | Measured |
|---|---|
| Thick filaments | hexagonal lattice, 45.1 +/- 3.8 nm apart, 17.4 +/- 3.0 nm across |
| Thin filaments | at the trigonal positions, 26.0 +/- 2.4 nm from a thick filament, 8.4 +/- 0.9 nm across |
| Nearest thin to thin | 15.5 +/- 1.4 nm, so some sit outside the trigonal positions |
| Sarcomere length | 1.8 +/- 0.2 um in these cells |
| Z-disk width | 100 to 140 nm |
| I-band | 240 to 300 nm, 12 to 19% of the sarcomere (10 to 35% reported in adult heart) |
| Bare zone at the M-line | about 140 nm in mammalian cardiac muscle |
| Myofibril diameter | 470 +/- 60 nm here; adult cardiac myofibrils exceed 2 um |
| Actin helix | 35.9 nm repeat, 2.76 nm rise per subunit, -167.0 degrees of twist |
| Glycogen granules | 34.4 +/- 4.3 nm across, inside and between myofibrils |

**Measured again here.** `scripts/measure_heart_em.py` finds the thick filaments in the raw tomogram (EMD-12572) and
gives 44.0 +/- 0.5 nm (error of the mean) from 119 neighbor pairs, against 45.1 in the paper and the model. Averaging 54
triangles shows density in the middle of three thick filaments, where the model has its thin filament. Results:
`config/shapes/heart_em.json`. It is the same data the paper used, so this checks the reading, not the biology.

The same work found mitochondria, sarcoplasmic reticulum and ribosomes only outside the myofibrils, never
within them. The packing follows that rule.

## The cell, measured

| What | Human heart |
|---|---|
| Myofibrils, mitochondria, everything else | 59%, 23% and 18% of the cell's volume, biopsies (Schaper et al. 1985, [doi 10.1161/01.res.56.3.377](https://doi.org/10.1161/01.res.56.3.377)) |
| Mitochondria | 27.9% in one cell imaged in 3D (Sulkin et al. 2014, [doi 10.1016/j.jsb.2014.08.005](https://doi.org/10.1016/j.jsb.2014.08.005)) |
| Lipid droplets | 1.9%, same cell. Those away from the surface lie near T-tubules |
| T-tubules | 1.8%, 317 +/- 24 nm wide, about 2.5 um from one to the next, nearly straight, same cell |

The 3D cell is one cell from one donor heart that was not failing (55 years, with high blood pressure), a block of
about 15 by 15 by 2.2 um. That paper gives a T-tubule cross-section of 8,640 nm2, which does not fit its own
317 nm width, so the width is the number to use.

The outline, 100 um long with a cross-section of 188 um2, is a typical size and is still without a pinned source.

## What it is full of

PaxDb `9606-HEART-integrated.txt`, 13,500 proteins, weighted over the human heart studies PaxDb holds. The
top of it is this cell: myosin light chains, beta myosin heavy chain, creatine kinase, tropomyosin, troponin,
desmin, alpha-actinin, myoglobin.

**A dataset that had to be rejected.** PaxDb also carries the Doll et al. 2017 human ventricle proteome,
which is the obvious first choice. Its abundance column runs from 126 to 256 across all 5,961 proteins and
sums to a million, while every other PaxDb set spans four orders of magnitude. Whatever that column is, it
is not parts per million, and building from it would have made every protein in the heart equally common.

## Structures

| Part | Structure |
|---|---|
| Thick filament | 8G4L, human cardiac, cut to one 43 nm repeat: 18 myosin heavy chains, light chains, titin, MyBP-C |
| Thin filament | 6KN7, human cardiac, without calcium, one 38 nm repeat: 14 actins, tropomyosin, two troponins |
| Z-disk crosslink | 4D1E, human alpha-actinin-2 dimer |
| Titin's spring | 3B43, six Ig domains, rabbit |
| Calcium release channel RyR2 | 7U9Q |
| Calcium channel Cav1.2 | 8WE6 |

Cav1.2 is nearly invisible to proteomics (0.2 ppm). Its number comes from drug binding on rabbit heart cells, 14.8
sites per square micrometer (Lew et al. 1991, [doi 10.1161/01.res.69.4.1139](https://doi.org/10.1161/01.res.69.4.1139)).

## What was left out of the proteome

PaxDb's heart set is whole tissue. The config leaves out proteins of plasma, blood, vessels, connective tissue,
fat, nerve, skin and tears, and of testis. It also leaves out myosins, troponins and actinins of other muscles, of
the embryo and of the atria: they share peptides with this cell's own, so proteomics reports them here. Rule D12 in
`docs/QUALITY.md` checks the built scene against that list.

## The scene

- **Region, at the cell surface.** 600 by 600 by 450 nm. The sarcolemma, the outermost myofibril below it with a
  Z-disk crossing the box, reticulum beside it, and a mitochondrion.
- **Sarcomere tile.** One sarcomere, 1800 by 135 by 156 nm with 12 thick and 24 thin filaments, repeats through
  every myofibril in the cell. Rule V12 checks its spacing.
- **Cell scale.** Rows of myofibrils, each filling its own ground, with mitochondria in the corners between them and
  one nucleus. The rows come to 50% of the volume against 59% measured, and mitochondria to 20% against 23 to 28%. Both
  gave up room to the parts below.
- **T-tubules.** A net at each Z-disk, grown toward the farthest place until it holds the measured share: 1.8% of the
  cell, 317 nm wide, 623 openings, 4.1 mm in all. The distance from the middle of a gap to the nearest tubule was not
  set and comes to 1.35 um, against 1.25 measured. They run a little too straight, 1.01 against 1.04.
- **Lipid droplets.** 1,669 of them, 1.9% of the cell, in places a mitochondrion would hold. 29% near the surface and 59% of
  the rest near a T-tubule, both set to the scan, which counted 31 droplets. Rule V14 checks shares, sizes and overlaps.
- **Fat inside the droplets.** A cut opens a droplet onto real molecules: triolein, C57H104O6, packed at the density of the
  liquid (0.9078 g/mL, one molecule in 1.62 nm3). `scripts/build_triglyceride.py` packs 343 of them in a box that repeats,
  `viewer/triolein.json`, and the viewer fills the droplet with it just under the cut: every atom up close, then beads,
  then one ball for each molecule, then the smooth body. Rule V16 checks the packing and the picture.
- **Golgi.** At a pole of the nucleus, square to the envelope. Rule V15 keeps it out of the nucleus.
- **Two cuts.** Small beads line the cut along the cell, in step with the sarcomeres, and one cut across it. The
  Cross-section button shows the second, where myofibrils and mitochondria pack like the end of a rope.
- **Around it.** Parallel heart cells joined end to end, with capillaries. The arrangement is drawn.

## What is drawn and not measured

- The lattice spacings are from neonatal rat cells, not adult human heart.
- One relaxed state. Contraction is not animated, and the calcium-bound thin filament (6KN8) is not used.
- Every thin filament sits at the trigonal position. The tomograms found some outside it.
- How filaments weave inside the Z-disk. The scene has 216 alpha-actinin dimers in each tile where the proteome,
  counted against myosin, gives 939.
- The middle of the thick filament, where tails from both halves meet, and thin filaments, which stop at the M-line
  and in life pass it in a sarcomere this short.
- The protein between the filaments: which kinds comes from the proteome, how much (120 g/L) is assumed.
- Which row of myofibrils or mitochondria goes where, the path of each T-tubule, its openings, and where each droplet sits.
- The fat is all triolein. Real droplets mix many triglycerides and hold some cholesteryl esters, and no measured mix was
  found for a human heart cell. How the tails bend and where each molecule lies is modeled. Of the coat proteins only
  perilipin 4 is drawn.
- Real bundles vary in size and run together, and real mitochondria are squeezed and crowd in groups (compare
  EMPIAR-10150, guinea pig). The model has even bundles and round mitochondria.

## Not in the scene yet

- The reticulum sacs that face the T-tubules, where most RyR2 sits, and the T-tubules that run lengthwise.
- Folds (cristae) in the mitochondrion of the molecular region. The ones outside it have them.
- The junctions at the cell's ends, so their proteins are left out too.
- A second nucleus. Some adult human heart cells have two.

Evidence page, private: https://claude.ai/artifact/BhCeZEMEYjJVa3fEcN91HD
