# Large structures: what each cell has and what is missing

Audit of December 25, 2026, read from the scenes and the viewer, not from memory. Nothing here is built yet.

## What is there

| Structure | Where it is | Where it should be and is not |
| --- | --- | --- |
| Microtubules | One straight one in the detailed region of the T cell, skin cell, heart and beta cell. The platelet's coil. Two 120 nm stubs at the neuron's synapse. | Colon, both states: about 1,900 to 2,200 loose tubulins and no microtubule. Lung. The neuron's axon and dendrites. No cell but the platelet shows any at whole-cell scale. |
| Intermediate filaments | Vimentin in the skin cell (577 segments), desmin in the heart (137) | T cell: 1,911 loose vimentin molecules. Colon: about 1,700 to 2,300 loose keratin 18 molecules. Lung: 1,646 loose vimentin molecules. Neuron: no neurofilaments. |
| Centrosome | Nowhere | T cell, skin cell, beta cell, colon. The T cell's own scan has it labeled. |
| Lysosomes, endosomes | Killing granules in the T cell. Drawn balls in the large neighbor cell. | Every nucleated cell |
| Peroxisomes | Nowhere | Every nucleated cell and the leaf |
| Calcium stores at the T-tubules | Nowhere. Ryanodine receptors are not placed. | Heart |
| Cell ends and joints | Loose junction proteins | Heart (ends), colon (tight junctions, desmosomes) |
| Actin bundles | Cortex mesh everywhere, thin filaments in the heart | Stress fibers in the skin cell, cores of the colon's microvilli |
| Folds in the detailed mitochondrion | Whole-cell and close-up illustrations only | T cell, skin cell, heart, beta cell, colon, platelet. The packing code (`holocyte/region.py`) has no folds. |
| Pits and caves in the membrane | Loose clathrin and caveolin | Skin cell, heart (caveolae). T cell, colon, neuron (clathrin). |
| Nuclear lamina | Lamin counts in the nuclear tile, no mesh | Every nucleus |
| Bacterial skeleton | Attachment organelle proteins without their core rod | Mycoplasma (core rod), E. coli (MreB, FtsZ), Thermotoga (MreB) |

## Data to build from

- Jurkat, a human T cell line, dataset `jrc_jurkat-1` at Janelia OpenOrganelle: microtubules, endosomes, lysosomes, centrioles and
  contacts between organelles labeled in the whole cell. `jrc_hela-2` and `jrc_macrophage-2` have the same labels.
- The T cell already traced, `jrc_ctl-id8-2`: centrosome (`cent_seg`) and lysosomes (`lyso_seg`).
- Beta cells: Müller et al. 2020, doi 10.1083/jcb.202010039. 291 to 1,101 microtubules per mouse cell, not radial, with centrioles.
- Vimentin filaments inside fibroblasts: Eibauer et al. 2021, preprint, doi 10.1101/2021.07.15.452584.
- Still to find: spacing of microtubules and neurofilaments in a brain axon, clusters of ryanodine receptors in human heart,
  keratin network in colon cells, counts of peroxisomes per cell type. Check license and species before use.

## Order

1. Tracks through whole cells: microtubules from the centrosome out, continuous with the molecular one in the detailed region.
   T cell and beta cell first, because their layout is measured. Then colon, skin cell, heart, lung.
2. The neuron's axon: microtubules and neurofilaments along it, vesicles and motors on them.
3. Heart: calcium stores with ryanodine receptors at the T-tubules, then the ends of the cell.
4. Intermediate filaments built from the molecules that now lie loose: keratin in colon, vimentin in T cell and lung.
5. Lysosomes, endosomes and peroxisomes, with their proteins inside.
6. Membrane pits, stress fibers, microvillus cores, lamina, bacterial skeletons.

Colon keratin matters most for honesty: the count of loose vimentin there probably comes from other cells in the tissue.

## Rules a structure has to meet

- Molecules used in a filament come out of the loose pool, so the count stays the measured one.
- It is the same object at every scale: what is seen in the whole cell is what is found on zooming in.
- It passes through no nucleus, organelle or membrane, and leaves the cell only where a real one would.
- It has a compartment button or a featured view, a plain caption, and a line on the evidence page saying what is measured and drawn.
