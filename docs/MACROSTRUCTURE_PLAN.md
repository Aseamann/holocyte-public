# Large structures: what each cell has

Everything in this list was built for viewer 5.3.0 (December 25, 2026). It started as an audit of what was missing.
Go through the table when making a new cell: rule V18 in [QUALITY.md](QUALITY.md) fails one that lacks what its
kind has in life and gives no reason.

What was measured and what is drawn, with sources, is on each cell's page of real data (`config/evidence/<cell>.toml`,
section "The large structures").

| Structure | Where it is |
| --- | --- |
| Microtubules | Whole-cell tracks in the T cell, beta cell, heart, skin cell, both colon states and lung. The platelet's coil. The neuron's axon and dendrites. |
| Intermediate filaments | Vimentin in the T cell, skin cell and platelet, desmin in the heart, keratin in the colon and lung, neurofilaments in the neuron. |
| Centrosome | T cell (where its scan has it), beta cell, skin cell, colon. |
| Lysosomes, endosomes, peroxisomes | Every packed cell with a nucleus. Peroxisomes in the leaf. |
| Calcium stores at the T-tubules | Heart, with ryanodine receptors in the gap. |
| Cell ends and joints | Heart (gap junctions, desmosomes, adherens junctions), colon and lung (tight and adherens belts, desmosomes). |
| Actin bundles | Stress fibers in the skin cell, cores of the colon's microvilli. |
| Folds in the mitochondria | Every packed cell that has mitochondria, in the detailed region too. |
| Pits and caves in the membrane | Clathrin coats in the T cell, beta cell, colon, skin cell, lung and neuron. Caveolae in the skin cell and heart. |
| Nuclear lamina | Every packed cell with a nucleus. |
| Bacterial skeleton | Core rod in Mycoplasma, MreB in E. coli and Thermotoga, FtsZ ring in E. coli. |

## Left out, and known

- **Lung cilia** are plain surfaces. The nine pairs of microtubules inside are not drawn.
- **Nuclear pores** are large plain balls up close, not the real ring of proteins.
- **Beta cell keratin** is missing. Keratin from skin hides its amount in the protein data.
- **Heart centrosome**: an adult heart muscle cell has no single one, so none is drawn.
- **Lung centrosome**: a ciliated cell keeps its centrioles at the feet of the cilia, and those are not drawn yet.
- **Leaf cell**: one microtubule under the wall, beside the cellulose machines. The rest of the array is not drawn.
- **The other half of every joint** belongs to the next cell and is left out.

## How it is made

- `config/<cell>.toml`, section `[macro]`: what the cell has, with the source of each number in a comment.
- `config/bodies.toml`: which proteins live in lysosomes, endosomes and peroxisomes.
- `holocyte/macro.py` builds the models and the molecules of the detailed region. `holocyte/lung_macro.py` does the same for
  the lung, with models borrowed from the colon cell. `holocyte/strands.py` and `holocyte/bacterial.py` serve the hand-built
  cells and the bacteria.
- `layMacro` in `viewer/viewer.js` lays everything out once. The picture of the whole cell and the molecules seen on
  zooming in both read that layout, so they cannot disagree. Buttons come from `MACRO_VIEWS`, tour stops from `macroStops`.
- `scripts/measure_tracks.py` measures microtubules and small bodies in the labeled scans of Janelia OpenOrganelle and
  writes `config/shapes/tracks.json`. Those labels miss some microtubules, so lengths are lower bounds.
- `scripts/check_macro.py` checks the layout in a real page (rule V19).

## Rules a structure has to meet

- Molecules used in a filament come out of the loose pool, so the count stays the measured one.
- It is the same object at every scale: what is seen in the whole cell is what is found on zooming in.
- It passes through no nucleus, organelle or membrane, and leaves the cell only where a real one would.
- It has a compartment button or a featured view, a plain caption, and a line on the evidence page saying what is measured and drawn.
