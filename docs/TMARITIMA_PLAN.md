# Thermotoga maritima: what the model is built from

A bacterium that grows best near 80 degrees C, found in geothermally heated sea floor off Vulcano, Italy, and the
usual source of heat-proof proteins for protein engineering. The scene is one whole cell: inner membrane, a thin
cell wall, the space above it, and the loose outer sheath called the toga, which balloons out over both ends.

Build it with:

    .venv/bin/python scripts/build_manifest.py config/tmaritima.toml
    .venv/bin/python scripts/build_scene.py config/tmaritima.toml --workers 7 --out viewer/scene_tmaritima
    .venv/bin/python scripts/build_pathways.py config/tmaritima.toml --viewer viewer/scene_tmaritima
    .venv/bin/python scripts/build_backbones.py scene_tmaritima
    .venv/bin/python scripts/build_protein_notes.py

Every number below says where it comes from and whether it was measured in this species, measured in a relative,
or drawn. "Drawn" means a person or a script chose it so that the picture reads clearly. It is not a measurement.

## The cell and its sizes

| What | Value in the model | Where it comes from |
| --- | --- | --- |
| Cell length | 1.5 um inside the sheath | Measured range. Cells are 1.5 to 11 um long, 5 um on average (Huber et al. 1986). The model takes the shortest, so a whole cell fits on a screen. |
| Sheath length | 2.4 um | Follows from the cell and the measured pole gap. **Shorter than any sheath Huber et al. report** (3.5 to 14 um, 7.5 um on average): their sheaths outreach their cells by about 2 um, and the gap in Sexton et al.'s tomograms is 0.45 um at each end. The model follows the tomograms. |
| Cell width | 0.6 um over the sheath | Measured (Huber et al. 1986), who give the sheath as about 0.6 um in diameter. |
| Gap between membrane and sheath, sides | 70 nm | Measured, 70 +- 10 nm over 35 tomograms (Sexton et al. 2023). |
| Gap at the poles | 450 nm | Measured, 450 +- 100 nm (Sexton et al. 2023). |
| Inner membrane | one 4 nm layer | Measured (Sexton et al. 2023). The lipids span it, so it reads as a monolayer in tomograms. The viewer still draws two rows of heads, which is a simplification. |
| Sheath (toga) protein layer | 4 nm | Measured (Sexton et al. 2023). |
| Barrel threes in the sheath | hexagonal lattice, 9.8 nm between neighbors | Measured by subtomogram averaging and Fourier transform (Sexton et al. 2023). Older work gave other numbers: 12.4 nm between centers (Huber et al. 1986) and an 11 nm p3 lattice by freeze etching (Rachel et al. 1990, quoted by Petrus et al. 2012). |
| Lipid patches in the sheath | 40 patches, 100 to 200 nm across, three quarters of them at the poles | Measured: patches about 200 nm wide in tomograms, and 25 to 50 bright spots per cell by light microscopy, at the poles (Sexton et al. 2023). The exact number, where each sits, and the hexagonal tiles they are drawn from are drawn. |
| Toga anchors (Ompalpha) | about 50 nm long | Measured. Fibers of about 50 nm in tomograms, and coiled coils predicted at about the same length (Sexton et al. 2023); the earlier estimate of the spacing they hold is also about 50 nm (Petrus et al. 2012). The model's own anchors come out 47 to 52 nm from the predicted structures. |
| Cell wall | a thin layer 18 nm above the membrane | Measured that there is a thin peptidoglycan layer under the anchors (Sexton et al. 2023); murein was found chemically long before, though no such layer showed in thin sections (Huber et al. 1986). Its height here is what the 50 nm anchors leave of the 70 nm gap, so it is inferred, and every strand is drawn. |
| Tubes across the gap | 40 tubes, 80 nm long and 10 nm wide | Measured, "many" such tubes of that size (Sexton et al. 2023), where they are proposed to be a type 4 pilus, a secretion system or a competence machine. Which proteins make them is unknown, so the model draws a plain hollow tube, and 40 is a drawn number. |
| Flagellum | one, from near a pole, 17 nm wide | Measured: a single subpolar flagellum about 17 nm wide and up to 8 um long (Huber et al. 1986). The model's filament comes out 15 nm wide and is cut off at about 1.1 um so the cell stays in view. |
| Genome | 1,860,725 bp | The genome of the sequenced strain, AE000512 (Nelson et al. 1999), as UniProt reference proteome UP000008183 holds it. The ATCC and DSMZ stock is about 9 kb longer (Latif et al. 2013). |
| Protein copies per cell | about 715,000 chains | Not measured. Cell volume times an assumed 200 g/L of protein divided by the mean protein mass of this proteome (36.5 kDa) weighted by the abundance table. The density is the same assumption the Mycoplasma model uses. Treat every copy number as proportional, not absolute. |

Growth: 55 to 90 degrees C, best near 80, pH about 6.5, in sea water of about 2.7% salt; strictly without oxygen,
fermenting sugars to lactate, acetate, carbon dioxide and hydrogen (Huber et al. 1986).

## Where the numbers come from

- Huber et al. 1986, Arch Microbiol 144:324, [doi 10.1007/BF00409880](https://doi.org/10.1007/BF00409880). The paper
  that named the species: sizes by light and electron microscopy, growth range, products.
- Sexton et al. 2023, PNAS 120:e2303275120, [doi 10.1073/pnas.2303275120](https://doi.org/10.1073/pnas.2303275120),
  [PMC10160955](https://pmc.ncbi.nlm.nih.gov/articles/PMC10160955). Cryo-electron tomography of 35 cells grown at 80
  degrees C, plus lipid and protein analysis of the separated inner membrane and toga. Licensed CC BY-NC-ND, so its
  figures are not reused here; the numbers are quoted and linked. Its Dataset S2, the protein content of the toga, is
  what the sheath is filled from.
- Petrus et al. 2012, PLoS ONE 7:e40236, [doi 10.1371/journal.pone.0040236](https://doi.org/10.1371/journal.pone.0040236),
  [PMC3387000](https://pmc.ncbi.nlm.nih.gov/articles/PMC3387000), CC BY. Identified Ompbeta as TM_0476 and Ompalpha as
  TM_0477 and TM_1729, by mass spectrometry of an enriched toga fraction.
- Latif et al. 2013, PLoS Genetics 9:e1003485, [doi 10.1371/journal.pgen.1003485](https://doi.org/10.1371/journal.pgen.1003485),
  [PMC3636130](https://pmc.ncbi.nlm.nih.gov/articles/PMC3636130), CC BY. The abundance table (below).
- Liebl et al. 2008, J Bacteriol 190:1350, [doi 10.1128/jb.01149-07](https://doi.org/10.1128/jb.01149-07),
  [PMC2238225](https://pmc.ncbi.nlm.nih.gov/articles/PMC2238225). Gold labeling of thin sections: xylanase A sits in the
  sheath, held at the cell surface by a leftover piece of its signal peptide.
- Nelson et al. 1999, Nature 399:323, [doi 10.1038/20601](https://doi.org/10.1038/20601). The genome.
- UniProt reference proteome [UP000008183](https://www.uniprot.org/proteomes/UP000008183), 1,852 proteins, release
  2026_04; structures from the [RCSB PDB](https://www.rcsb.org/) and [AlphaFold DB](https://alphafold.ebi.ac.uk/).

## How much of each protein

`scripts/measure_tmaritima_proteome.py` turns Table S9 of Latif et al. 2013 into
`config/abundance/tmaritima_ppm.csv`: 1,057 proteins with a share in parts per million. The study grew cells in log
phase at 80 degrees C on maltose and counted peptides; Table S9 divides each protein's spectral counts by the number
of peptides trypsin could make from it, which is proportional to the number of copies. The script scales those values
to add up to a million, takes the larger value where a gene is listed twice, and maps the study's gene names to the
TM numbers UniProt uses through Table S1.

Why this table and not PaxDb: PaxDb's only dataset for this species covers 340 proteins (18% of the proteome) and its
most abundant entries look like artifacts. This one covers 57%, and peptides were seen for 74% of all annotated
proteins. The most abundant protein is 162 times the median, which is what a real proteome looks like (rule D3).

The 795 proteins the study did not detect are each given 2 copies, so they are present but rare, as in the other
packed cells. Proteins of the sheath are counted differently: see below.

## The sheath, drawn and measured

`holocyte/toga.py` builds everything outside the inner membrane.

- **Which barrels.** Sexton et al. report eight predicted beta-barrel proteins in the toga. Six are used to fill the
  lattice: Ompbeta (TM_0476) and five uncharacterized proteins, matched to this proteome's accessions by sequence
  (`G4FDI2` to TM_0642, `R4NP97` to TM_0639, `R4NSJ1` to TM_1843, `R4P195` to TM_1562, `R4P2U7` to TM_1274). BamA
  (TM_0448), which inserts the others, and the envelope-spanning permease (TM_1735) are left in the membrane, as the
  paper treats them separately. **How many of each** follows their shares in the isolated toga, which the paper
  measured; **which one sits at a given spot** is drawn at random with those weights. The paper could not say.
- **Threes.** The tomograms show the sheet is made of barrel trimers. No trimer has been solved. The model takes the
  AlphaFold DB model of each chain, puts three copies around an axis, and picks the turn and spacing that make the
  most contacts without a clash. The paper reports the same kind of prediction (AlphaFold2 Multimer) and says the
  predicted trimers match the subtomogram average. **The copies are measured to exist; how they touch is drawn.**
- **Anchors.** Ompalpha1 (TM_0477), Ompalpha2 (TM_1729) and Ompalpha3 (TM_0711) hang under the sheet, with the
  S-layer homology domain at the bottom, near the wall. Their number comes from the whole-cell proteome, like any
  other protein. The paper predicts that they
  form threes (AlphaFold2 Multimer), so the model draws each as three chains side by side.
- **Enzymes on the sheet.** Xylanase A (TM_0061), the most abundant protein in the isolated toga, is held
  in the sheath at the cell surface (measured, Liebl et al. 2008), so it is drawn on the outside. So is the amylase AmyA
  (TM_1840), tied to the toga by earlier work (Petrus et al. 2012). Four others the
  paper found enriched (TM_0568, TM_0062, TM_1652, TM_0354) sit under the sheet. Which face those five
  are on is drawn. Copies come from the whole-cell proteome, which is why the model has about 27 xylanases and not
  thousands: the toga fraction was measured on cells fed xylose, the proteome on maltose.
- **Lipid patches** are hexagonal tiles of bilayer, 10 nm across, laid inside each measured patch. Their lipids are
  drawn as plain beads; the real ones include membrane-spanning diabolic acid lipids, which the drawing does not show.
- **Where a protein goes.** Having a signal peptide but no membrane span puts a protein in the space above the
  membrane; a lipid anchor puts it on the outer face of the membrane; a membrane span keeps it in the membrane. This
  is a rule applied to UniProt's own annotations, not an experiment. The envelope proteins named above are placed by
  the config instead, from the two papers.

## Structures

Experimental structures first, where one covers at least 70% of the sequence; AlphaFold DB for the rest. Real
coverage is reported in the handoff after the build (the manifest's `coverage.md`). Of the 1,852 proteins, 425 have
at least one PDB entry and 394 have one covering 70% or more, which is unusually high: this species was a target of
the Joint Center for Structural Genomics, so hundreds of its proteins were solved for their own sake.

Assemblies of more than one kind of protein come from `config/assemblies_local.toml`, table `tmaritima`, and are only
used when the proteome detected their subunits. Where a structure is from a relative, it says so in the viewer and
here: the ribosome (4Y4P, Thermus thermophilus, with three tRNAs and messenger RNA), RNA polymerase (1IW7, Thermus
thermophilus), GroEL-GroES (4V4O, Thermus thermophilus) and ATP synthase (6N2Y, Bacillus PS3). No ribosome or RNA
polymerase of T. maritima has been solved. Everything else in that table is this species.

## Why protein engineers use this cell

Proteins from a cell that lives at 80 degrees C hold their shape at temperatures that unfold most proteins. That
buys two things. A reaction can be run hotter, which is faster and less prone to contamination, and a protein with
spare stability survives mutations that would otherwise unfold it, so it can be pushed further toward a new job
before it falls apart (Bloom et al. 2006, [doi 10.1073/pnas.0510098103](https://doi.org/10.1073/pnas.0510098103)).

The tour and the featured views name only proteins whose use is documented:

- **HisF and HisH (TM_1036, TM_1038), imidazole glycerol phosphate synthase.** HisF is a (beta/alpha)8 barrel, the
  common enzyme fold. Seitz et al. 2007 ([doi 10.1016/j.jmb.2007.06.036](https://doi.org/10.1016/j.jmb.2007.06.036))
  rebuilt a barrel from two copies of one half of it. Its relative HisA was evolved to do the job of TrpF, an enzyme of
  another pathway (Jürgens et al. 2000, [doi 10.1073/pnas.160255397](https://doi.org/10.1073/pnas.160255397)). Its partner frees ammonia, which travels through the barrel to the active site.
  Neither subunit is in the abundance table, so both are drawn at the default 2 copies: they are present but scarce.
- **Tryptophan synthase beta subunit (TrpB, TM_0138).** Evolved in the laboratory to make tryptophan analogues, which
  are building blocks for medicinal chemistry (Romney et al. 2017, [doi 10.1021/jacs.7b05007](https://doi.org/10.1021/jacs.7b05007);
  Rix et al. 2020, [doi 10.1038/s41467-020-19539-6](https://doi.org/10.1038/s41467-020-19539-6), who evolved this exact
  protein through many independent lineages).
- **Encapsulin (TM_0785).** Sixty copies of one protein form a hollow shell (PDB 7KQ5). The scene holds 72 whole shells, without their cargo. It has been turned into a
  nanoreactor: silver nanoparticles grown inside it (Giessen and Silver 2016,
  [doi 10.1021/acssynbio.6b00117](https://doi.org/10.1021/acssynbio.6b00117)) and its pores widened to let substrates
  through (Williams et al. 2018, [doi 10.1021/acssynbio.8b00295](https://doi.org/10.1021/acssynbio.8b00295)).
- **Maltose-binding protein (TM_1839) and the related sugar-binding proteins.** Used as the recognition part of
  fluorescent sugar sensors, chosen for this species because they stay folded (Tian et al. 2007,
  [doi 10.1110/ps.072969407](https://doi.org/10.1110/ps.072969407), on the glucose-binding protein).
- **Xylanase A (TM_0061) and the glycosidases.** Engineered for industry: xylanase B, a relative of the one
  on the sheath, for activity (Yang et al. 2020, [doi 10.1016/j.enzmictec.2020.109579](https://doi.org/10.1016/j.enzmictec.2020.109579)),
  the beta-glucosidase for making alkyl glycosides, which are detergents (Xue et al. 2021,
  [doi 10.1093/jimb/kuab031](https://doi.org/10.1093/jimb/kuab031)).
- **Reverse gyrase (TM_0173).** Winds positive turns into DNA. It introduces positive supercoils
  (Latif et al. 2013). Rare: 41 ppm.
- **CheY and CheA (TM_0700, TM_0702).** Two parts of the chemotaxis switch, both with structures from this species.

## Known gaps

- No tomogram of a Thermotoga cell was found in EMDB or the CryoET Data Portal (searched 2026-12-24; the EMPIAR search
  and the Caltech tomogram database could not be reached). The page of real data (`config/evidence/tmaritima.toml`)
  shows a relative's scanning electron micrograph and the density map of this species' encapsulin instead.
  The tomogram images are inside Sexton et al., under CC BY-NC-ND. What can be reused is listed under "Real images".
- Glutamine synthetase stands as single chains. UniProt gives twelve, and no structure of this species' ring was found
  in the pinned list. The same goes for a few others UniProt describes in a sentence, such as ClpP.
- The wall is drawn as separate strands, further apart than in a real sacculus, so the layer can be seen through.
- The tubes across the gap have no identified proteins and are drawn as hollow cylinders.
- Cells grow 1.5 to 11 um long and divide; the model is one short cell, not dividing. FtsZ filaments about 16 nm
  under the membrane at the division site (Sexton et al. 2023) are not drawn as filaments.
- Five proteins have no model at all and are drawn as plain spheres: IF-1 (P56866), Q9WXU3, Q9WYV2, Q9WZ87, Q9X087.
- When proteins are used up in an assembly, its count is the median of its subunits, so copies beyond that are not drawn.
- TM_1843 and TM_0476 come out 11.2 and 12.8 nm wide as threes, wider than the 9.8 nm lattice, so their loops overlap
  the neighbors.
- About one in eight membrane proteins found no free place (20,043 of 22,679 placed in the first build).
- The Pathways panel is empty: Reactome does not cover this species.
- The flagellum is cut short at 1.1 um instead of up to 8 um, and its filament is built from another bacterium's
  (6T17, Kurthia sp.).
- Lipids are drawn as ordinary bilayer beads, with no membrane-spanning species.
- The growth medium differs between the two proteome sources: maltose for the abundance table, xylose for the toga
  fraction. That is why xylanase is the most abundant protein in the toga and rare in the whole-cell table.

## Real images

| Image | What it shows | License | Pixel size |
| --- | --- | --- | --- |
| Xu et al. 2017, Fig. 2, [doi 10.1186/s40793-017-0271-1](https://doi.org/10.1186/s40793-017-0271-1), [PMC5637354](https://pmc.ncbi.nlm.nih.gov/articles/PMC5637354) | Scanning electron micrograph of whole cells of a close relative, Thermotoga sp. RQ7, after 12 h of growth | CC BY 4.0 | About 12.8 nm, measured here: the 500 nm bar is 39 pixels of the 358 x 297 web figure |
| [EMD-2815](https://www.ebi.ac.uk/emdb/EMD-2815), from "Architecture of the ring formed by the tubulin homologue FtsZ in bacterial cell division" | Tomogram of this species' FtsZ and FtsA squeezing a liposome. Not a cell, and the ring is not in the model. | EMDB entry | 1.798 nm |
| [EMD-72682](https://www.ebi.ac.uk/emdb/EMD-72682) | Averaged map of this species' encapsulin shell, 3.8 A. A single particle, not a cell. | EMDB entry | see entry |
| Sexton et al. 2023, Fig. 1 and Movies S1 and S2 | The tomograms the model's sizes come from | CC BY-NC-ND 4.0, link only | Not stated in the main text |
| Huber et al. 1986, Figs. 3 to 9 | Light and electron micrographs of the original isolate, MSB8 | Publisher's copyright, link only | 1 um bars |

RQ7 cells are 0.5 to 2 um long and 0.4 to 0.5 um wide (Xu et al. 2017), close to the short cell drawn here.
