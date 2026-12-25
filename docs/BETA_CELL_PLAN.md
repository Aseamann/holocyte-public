# Human pancreatic beta cell (December 24, 2026)

Status: built, on the local viewer only. This file records what the cell is made of and where every number
comes from, and what is drawn and not measured. Built by `config/human_beta_cell.toml` and `holocyte/beta_cell.py`.

## Why this cell

It stores its product as a crystal. A beta cell keeps thousands of granules, each with a core of insulin
packed in rows, and the way from sugar to release passes through proteins people take medicine for.

**The main limit.** The proteins, the insulin and the channels are human. The shape of the whole cell is a
mouse's: no open 3D scan of a complete human beta cell was found.

## The whole cell

| What | Drawn here | Published |
|---|---|---|
| Volume | 889 um3, 824 of it inside the scan | mouse, seven whole cells, 793 to 1,010 um3 (Müller 2021); mouse, 930 +/- 140 (Pfeifer 2015); rat, 763 (Fava 2012) |
| Nucleus | 114 um3 | mouse, 102 to 150 um3 (Müller 2021) |
| Mitochondria | 78.4 um3, 9.5% | mouse, 4.9 to 12.4% (Müller 2021); 7.7% (Pfeifer 2015) |
| Insulin granules | 7,712 drawn, 7,424 counted in the scan | mouse, 4,073 to 13,812 (Müller 2021); 11,700 in one cell (Pfeifer 2015); about 10,000 (Rorsman 2018); rat, 5,000 to 6,000 (Fava 2012) |
| Granule share | 21% | mouse, 11.6 to 28.3% (Müller 2021) |
| Granule diameter | 353 nm on average | mouse, 355 to 384 nm in high glucose (Müller 2021); human, 300 to 400 nm (Rorsman 2018), 305 nm by capacitance (Fava 2012) |
| Dense core | 202 +/- 43 nm | mouse, 240 nm (Pfeifer 2015), 198 +/- 41 (Asai 2022); rat, 222 and 204 nm (Fava 2012) |
| Golgi | place measured by eye, stack drawn | mouse, 0.8 to 2.2% (Müller 2021) |
| ER | drawn | no volume share was found; less prominent than in alpha cells (Pfeifer 2015) |
| Microtubules | one, in the detailed region | mouse, 291 to 1,101 per cell, not radial; 27 to 39% of granules touch one (Müller 2021) |
| Granules docked at the membrane | one, in the detailed region | about 600 per cell in mouse, 0.7 per um2 in human by live imaging (Rorsman 2018) |

"Drawn here" for the first six rows is measured by `scripts/measure_beta_em.py` in one cell of the open scan
[jrc_mus-pancreas-1](https://openorganelle.janelia.org/datasets/jrc_mus-pancreas-1) (FIB-SEM, 4 x 4 x 3.4 nm, mouse
islet, high-pressure frozen in 16.7 mM glucose). Its record, [doi 10.25378/janelia.13114499](https://doi.org/10.25378/janelia.13114499),
states CC BY 4.0. Only the nuclei are labeled there, so:

- The outline was traced by eye on 12 sections. It covers 95.8% of the tracing.
- One end of the cell lies outside the scan. It is closed with a drawn cap, and 730 granules are mirrored into it.
- Insulin cores and mitochondria were found by brightness and width, and checked by eye on one section. A few dim
  mitochondria are missed and one or two long ones were taken for cores.
- 579 granules were moved by up to 350 nm to stop overlaps, and 226 found no room and were left out.
- The rim is read from the darkest ring around the cores. Granules without a clear rim got the average thickness.

The segmentations of Müller et al. 2021 would be better. Their servers could not be reached on the day.

**The halo.** The pale rim is partly an effect of preparation in rat cells: only 18% of frozen granules show it
(Fava 2012). The scan used here was high-pressure frozen and does show one. The tour says that it may be too wide.

## The insulin crystal

- Lattice: human insulin, [PDB 1MSO](https://www.rcsb.org/structure/1MSO), 1.0 A, space group H3, a = 8.129 nm, c = 3.371 nm
  ([doi 10.1107/S0907444902023685](https://doi.org/10.1107/S0907444902023685)). Hexamers placed on it touch at 2.7 to 2.9 A and do not overlap.
- In granules: 19 of 20 cores from a mouse cell line fit a rhombohedral cell of about 9.65 nm and one fits
  a = 8.40, c = 3.52 nm (Asai et al. 2022, CC BY 4.0). The lattice drawn is the second kind.
- A core of 101 nm radius holds about 67,000 hexamers, or 400,000 insulins. Published: 300,000 to 400,000 in rat (Fava 2012),
  about 600,000 in mouse (Asai 2022). Insulin content of human donor islets, spread over the granules drawn here, gives
  about 220,000 to 290,000. The solid, round core drawn is therefore toward the upper end.
- Mouse and rat granules hold one crystal. Human and pig granules often hold several (Müller et al. 2026). One is drawn.

## How many of each protein

`scripts/measure_beta_proteome.py` writes `config/abundance/beta_cell.tsv` from two human sets:

- Laser-cut human beta cells: Mardamshina et al. 2026, [doi 10.1038/s41467-026-77890-6](https://doi.org/10.1038/s41467-026-77890-6), CC BY 4.0, PXD062166.
- Whole islets of donors without diabetes: Kolic et al. 2024, [doi 10.1016/j.cmet.2024.06.001](https://doi.org/10.1016/j.cmet.2024.06.001), CC BY, PXD045422,
  through HumanIslets.com (Ewald et al. 2025, [doi 10.1016/j.cmet.2024.09.001](https://doi.org/10.1016/j.cmet.2024.09.001)), downloaded December 24, 2026.

A protein has to be in both. Its share is the geometric mean of the two, and copies assume 2.6 billion protein molecules
per cell. The two sets agree with a rank correlation of 0.83.

**What these numbers cannot do.** They are shares of signal and not counted copies. Insulin is far too low (81 million
copies, against about 2 billion from insulin content), so it is taken from the crystal instead. IAPP is probably too low as well.
CACNA1D, GLP1R, GIPR and SLC2A3 were not detected. Alpha tubulin 1A and 1B share
almost every peptide and are listed as 1B, the form the drawn microtubule is built from. Hormones of other islet cells, digestive enzymes, blood, skin and
connective tissue are left out by name in the config.

**A dataset that was rejected.** PaxDb's `9606-PANCREAS-integrated.txt` is enzyme-making tissue and blood: albumin, hemoglobin,
CPB1, REG1A, PLA2G1B, PRSS1 and CPA1 lead it, and insulin has 259 parts per million against 1,471 for glucagon.

| Protein | Source of its number |
|---|---|
| KATP channel, 12,000 per cell | conductance, uncertain, mostly mouse (Rorsman 2018). [PDB 6C3O](https://www.rcsb.org/structure/6C3O) |
| Cav1.3, 770 per cell, one drawn | about one calcium channel per um2 (Rorsman 2018). [PDB 7UHG](https://www.rcsb.org/structure/7UHG) |
| GLP-1 receptor, one drawn | assumption, not detected |
| V-ATPase, 10 per granule | drawn, no count found. [PDB 9CF8](https://www.rcsb.org/structure/9CF8) |
| C-peptide, 1 for every 20 insulins | drawn. Life has one for each. [PDB 1T0C](https://www.rcsb.org/structure/1T0C) |
| PCSK1, PCSK2, CPE, IAPP, chromogranins, SLC30A8, VAMP2 and other granule proteins | the table above, with every copy placed on a granule |

## The islet around it

Human islets have beta cells in the middle and alpha cells in a mantle and along the vessels (Bosco et al. 2010). The cells
nearest to this one stand on 26 nuclei labeled in the scan. 79 more are drawn farther out. The scan does not outline or name
those cells, so their shapes, which one is alpha, beta or delta, and the capillary are drawn. Capillaries in mouse islets are
5 to 10 um wide and every cell touches the space around one (Pfeifer 2015).

## Drawn, not measured

- Where the docked granule sits and its 10 nm gap to the membrane.
- The microtubule beside the granule. About a third of granules touch one in mouse cells (Müller 2021).
- Which way the crystal points, its round edge, and one crystal for each granule.
- ER, the Golgi stack, the end cap, the capillary and the kinds of the neighbors.
- SNARE proteins are present and not wound together. The drawing shows the moment before release.
- Microtubules, away from the detailed region, are missing.

## Sources

- Müller et al. 2021, J Cell Biol, [doi 10.1083/jcb.202010039](https://doi.org/10.1083/jcb.202010039), CC BY 4.0. Mouse.
- Xu et al. 2021, Nature, [doi 10.1038/s41586-021-03992-4](https://doi.org/10.1038/s41586-021-03992-4). The scan.
- Pfeifer et al. 2015, J Struct Biol, [doi 10.1016/j.jsb.2014.10.013](https://doi.org/10.1016/j.jsb.2014.10.013). Mouse. Numbers only.
- Fava et al. 2012, Diabetologia, [doi 10.1007/s00125-011-2438-4](https://doi.org/10.1007/s00125-011-2438-4), CC BY-NC. Rat. Numbers only.
- Rorsman and Ashcroft 2018, Physiol Rev, [doi 10.1152/physrev.00008.2017](https://doi.org/10.1152/physrev.00008.2017). Review, human and rodent.
- Müller et al. 2026, Diabetologia, [doi 10.1007/s00125-026-06782-7](https://doi.org/10.1007/s00125-026-06782-7), CC BY 4.0. Review.
- Asai et al. 2022, Open Biol, [doi 10.1098/rsob.220322](https://doi.org/10.1098/rsob.220322), CC BY 4.0. Mouse cell line.
- Bosco et al. 2010, Diabetes, [doi 10.2337/db09-1177](https://doi.org/10.2337/db09-1177), CC BY-NC-ND. Human. Numbers only.

HumanIslets.com asks for this text: "This work includes data and/or analyses from HumanIslets.com funded by the Canadian
Institutes of Health Research, JDRF Canada, and Diabetes Canada (5-SRA-2021-1149-S-B/TG 179092) with data from islets isolated
by the Alberta Diabetes Institute IsletCore with the support of the Human Organ Procurement and Exchange program, Trillium
Gift of Life Network, BC Transplant, Quebec Transplant, and other Canadian organ procurement organizations with written
informed donor consent as approved by the Human Research Ethics Board at the University of Alberta (Pro00013094)."

## Next

- Swap in the segmentations of Müller et al. 2021 when their server answers, for microtubules and docked granules.
- Several small crystals in a granule, once their sizes are published for human cells.
- Microtubules across the whole cell.
