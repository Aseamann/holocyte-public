# Holocyte viewer

Interactive WebGL2 viewer for Holocyte scenes (`docs/SCENE_FORMAT.md`, version 1). Every molecule is
drawn as ray-cast sphere impostors, with screen-space ambient occlusion, molecule outlines and depth fog
for an illustration-style look. No dependencies and no build step: `index.html`, `viewer.js`, `style.css`.

## Viewer 4.13.0

Open **Animate**, select a journey and press **Play** or **P**. Each cell has
three journeys with three or four named stops. Pick a stop or drag the slider to
preview it. **Seconds per leg** includes the pause at the landmarks. **Loop**
retraces the journey. Dragging or zooming the canvas returns control to you.

| Try a journey on the PC | Camera path |
| --- | --- |
| [CD8 T cell](http://localhost:8765/?notour=1&journey=1#tcell) | Both cells → receptor contacts → TCR–CD3 and peptide–MHC I |
| [Fibroblast](http://localhost:8765/?notour=1&journey=2#fibroblast) | Nuclear envelope → rough ER → Golgi |
| [Red blood cell](http://localhost:8765/?notour=1&journey=1#rbc) | Disc → membrane → cortex → hemoglobin |
| [Lung epithelium](http://localhost:8765/?notour=1&journey=1#lung) | Airway cell → infection site → surface spikes → Spike and ACE2 |
| [Mycoplasma](http://localhost:8765/?notour=1&journey=2#mpneumoniae) | Cutaway → cytoplasm → ribosome |
| [E. coli](http://localhost:8765/?notour=1&journey=2#ecoli) | Bacterium → cell envelope → porin |
| [Neuron](http://localhost:8765/?notour=1&journey=1#neuron) | Both cells → axon and spine → synaptic cleft → glutamate receptor |
| [Plant cell](http://localhost:8765/?notour=1&journey=1#plant) | Cell → chloroplast section → molecular view of carbon fixation |

The camera connects modeled locations. Its timing and trajectory do not trace
a single molecule or represent measured biological rates.

**Record** captures one pass of the WebGL canvas, including Brownian motion
and visible surroundings. The panel and labels stay out of the video. On a
desktop connected to the local render server, **Record at 2× resolution**
increases the browser's render dimensions up to 3840 pixels on the long side
and 8.3 megapixels. This uses the viewing device's GPU. Playback speed and
frame rate depend on that device. Try a short pass before using Cinema.
Use **K** for custom keyframes and **Save or load keys** before changing
cells. Saved journeys reopen by name in the original cell.

For an offline MP4, choose **Single close-ups** or custom keys with one
fixed target and cut. Set resolution, samples and style under **Animate →
Render on PC**. Let the molecules load, click **Render MP4 on PC**, then
download from **Renders on PC**. Each frame uses Blender Cycles. Try Draft
first. The maximum duration is 15 s. Blender uses one molecular snapshot
and omits live motion, overlays, imported proteins and surrounding cells.

The panel groups views, surroundings and cutaways under **Views**. **Inspect**
opens on molecule selection or **/** and contains search, compartments,
structures and pathways. **Style** holds color, labels, quality and
performance. **Animate** also holds camera motion and membrane dynamics.
Brownian motion starts on. Press **M** to toggle it or open the viewer with
`?motion=0` for a still scene.

## Viewer 4.12.0

Press **M** to toggle Brownian motion. In [lung Translation](http://localhost:8765/?notour=1&motion=1&view=5#lung)
and [E. coli Three readers, one message](http://localhost:8765/?notour=1&motion=1&view=3#ecoli),
the RNA, ribosomes and growing chains now drift together.

Featured Views follow nearby locations while older numbered links keep their destinations.
The E. coli [plasmid view](http://localhost:8765/?notour=1&view=2#ecoli) clears a path only
around the loop and insert. Drag or zoom to restore foreground molecules. ER and Golgi are
available on both sides of the neuron pair. Each stack follows its own nuclear envelope.
The orientation is informed by [Golgi polarization in neurons](https://pubmed.ncbi.nlm.nih.gov/16337914/).
Both somata are illustrations. Chromatin domains in neuron and plant are schematic paths
inside the envelope with clearance around the nucleolus. Mitochondria occupy varied depths.

- [Immune synapse · both cells](http://localhost:8765/?notour=1&view=7#tcell), [receptor contacts](http://localhost:8765/?notour=1&view=8#tcell) and [infected target](http://localhost:8765/?notour=1&view=9#tcell)
- [E. coli](http://localhost:8765/#ecoli), [neuron](http://localhost:8765/#neuron) and [plant wall](http://localhost:8765/#plant) are teaching illustrations. The [plant section](http://localhost:8765/?notour=1&view=5#plant) locates the wall patch.
- [Realistic lighting](http://localhost:8765/?notour=1&style=realistic&view=1#lung) includes screen-space scattering. Cinema increases GPU load above Ultra. Start with a smaller window and switch to Low if needed.
- Personal protein placement accepts a local PDB file up to 16 MB and 100,000 heavy atoms from first-model ATOM records. Set offsets in nm, yaw, pitch, roll and color. Reset pose keeps the current origin. Use Move to center to set a new origin. Placement is visual and may overlap other molecules. It stays in the browser.
- PC renders accept a focus box up to 480 nm and optional automatic detail in close sections. A drawn box takes priority. Browser additions such as contact landmarks and personal proteins are absent from the packed PC scene.

The [classical synapse](https://www.sciencedirect.com/science/article/pii/S0014579310008100)
guides the size of the contact between the CD8 cell and the illustrative target. [Cytotoxic contacts vary](https://pmc.ncbi.nlm.nih.gov/articles/PMC4546685/).
Receptor contacts shows five examples of [7PHR](https://www.rcsb.org/structure/7PHR), which contains a tumor antigen.
Zoom back out or select Whole cell to see both cells. The membrane positions illustrate the
[different molecular spans](https://pubmed.ncbi.nlm.nih.gov/12110130/). The contact uses an
[experimental LFA-1 and ICAM-1 interface](https://www.rcsb.org/structure/1MQ8), schematic
connectors, and separately placed CD28 and CD80 domains. The target borrows the CD8 protein
mixture at the contact. Its cell-scale interior is illustrative.

### Multiscale illustrations

[Flagellar core](http://localhost:8765/?notour=1&view=9#ecoli), [vesicle pool](http://localhost:8765/?notour=1&view=2#neuron),
[cleft](http://localhost:8765/?notour=1&view=3#neuron) and [chloroplast](http://localhost:8765/?notour=1&view=6#plant)
are part of their parent cells. The first four landmark indices stay compatible with 4.5 links.
Use Whole cell to see the full exterior, including both neuronal arbors. Surroundings can be removed with Cell alone.
Close zoom loads residue detail where available. Cinema scales the particle budget and streaming
radius with the viewport, subject to caps. Off-center cuts, very wide windows, memory limits and
compartment boundaries can still leave lower-detail areas. PC close-ups can include the current local protein and membrane buffers.
External surroundings and browser overlays remain excluded. Each cell has its own compartment shortcuts in View.

### Abundance and assembly evidence

Open the [GroEL and GroES chamber](http://localhost:8765/?notour=1&view=10#ecoli),
[14-3-3 pair](http://localhost:8765/?notour=1&view=10#neuron) or
[GSTF9 dimer](http://localhost:8765/?notour=1&view=9#plant). Select a molecule for its source,
per-subunit ppm and assembly count per 160 nm cube. Filter complexes under Structures.

| PaxDb sample | Selected proteins | Eligible ppm covered | Particles per cube | Estimated g/L |
| --- | ---: | ---: | ---: | ---: |
| E. coli K-12 | 219 | 92.1% | 11,421 | 199.94 |
| Human cerebral cortex | 320 | 68.9% | 8,259 | 199.72 |
| Arabidopsis leaf | 201 | 92.0% | 10,244 | 199.84 |

The last two are mixed tissue proxies. Coverage is relative to eligible soluble proteins after
UniProt location and sequence filters. We reuse the T-cell selection cap and **assume** 200 g/L
in the tile. Compartments, cutaways and exclusion zones change the local density. These are
illustrations of spatial organization. The illustrated cell, branches, flagella and organelles
are schematic. Their counts and positions are not inferred from PaxDb.

Experimental overrides take priority over predicted homomers. Cached AlphaFold DB homomers
require ipTM ≥ 0.75 and explicit matching stoichiometry. Other accessions can have a single-chain
reference with native state unassigned. The two different-subunit examples use a quarter of the
limiting subunit budget rounded down to whole assemblies. This is a visualization choice.
For the neuronal pair the model is AF-0000000211014854. Deposited structures include
[1AON](https://www.rcsb.org/structure/1AON) and [6EZY](https://www.rcsb.org/structure/6EZY).
The older human packs have not been regenerated with these overrides.

[Held et al., Fig. 2](https://atbweb.stanford.edu/atb_publications/held_liang_PNAS_2024.pdf) guide
the cleft, vesicle diameters and distribution. [Tang et al.](https://pmc.ncbi.nlm.nih.gov/articles/PMC5002394/)
guide the alignment of release and receptor clusters. Each scene is an illustration synthesized
from multiple observations. View the source links under Info.

### Local molecular neighborhoods

Double-click an off-center membrane or cut surface to fly to that location. A second click pair
on a lipid moves closer. The ER and Golgi buttons open molecular sections. Zoom out for context.
The browser draws local neighborhoods on demand and includes the loaded molecules in PC snapshots.
E. coli, plant and neuron sample the same periodic cytosol at a Featured View as anywhere
else in the cell. Their survey views have no permanent high-detail cytosol rectangles.

The two E. coli membranes have 19,545 permanent protein anchors and locally filled gaps.
[Live-cell AFM](https://pmc.ncbi.nlm.nih.gov/articles/PMC8612244/) inspires the irregular porin distribution.
Only nearby pores refine with the membrane. The [OmpF close-up](http://localhost:8765/?notour=1&view=7#ecoli)
uses 2OMF heavy atoms. Every placement rotates the native OPM membrane frame once.
Positions, wall mesh and sampling weights are illustrative.
The lipid-rich gaps lack explicit LPS sugar chains.
The [plant cell surface](http://localhost:8765/?notour=1&view=10#plant) mixes an aquaporin
(1Z98), AHA2 (5KSD), NRT1.1 (5A2N) and STP10 (7AAQ) near and away from the rosettes.
The tonoplast uses 4A01, 5I32 and 5E1J. The mixtures illustrate the diversity reported for
[plant plasma membranes](https://pubmed.ncbi.nlm.nih.gov/21413151/) and the
[tonoplast](https://pmc.ncbi.nlm.nih.gov/articles/PMC2634231/). Positions, ratios and
wall fiber spacing are illustrative. The [green algal TOC-TIC complex](https://www.rcsb.org/structure/7XZI)
spans both envelope membranes as a proxy. Grana use 1RWT, 3JCU and 6RQF.
Other chloroplast models include
[plastocyanin](https://www.rcsb.org/structure/1AG6), [ferredoxin](https://www.rcsb.org/structure/1A70) and envelope
models [7BGH](https://www.rcsb.org/structure/7BGH) and [5Y78](https://www.rcsb.org/structure/5Y78).
Membrane coordinates come from [OPM](https://opm.phar.umich.edu/). See
[the compartment models](../holocyte/pack_compartments.py) for the model list.
Shared secretory, mitochondrial and nuclear proteins and the neuronal surface subset use
human T-cell models. For 171 neuron and 111 lung entries, relative weights within selected
roles use PaxDb [cerebral cortex](https://pax-db.org/downloads/latest/datasets/9606/9606-CEREBRAL_CORTEX-integrated.txt)
and [lung](https://pax-db.org/downloads/latest/datasets/9606/9606-LUNG-integrated.txt) values.
These mixed tissues give context for individual proteins. The subset of available structures,
membrane density, local concentrations and placement remain illustrative. The plant keeps
its proxy weights. To refresh config/host_abundance.json, run scripts/host_abundance.py with
cached reviewed human UniProt annotations, both PaxDb datasets and the T-cell scene present.

### Refinement notes

Open **View → Refinement notes** to see where to treat geometry or packing as illustrative.
Performance starts on for the local viewer and off in the public package. Long jumps pull
back before moving across the cell. The bar tracks the flight and preparation of local detail.
Zooming close or using a focus box requests the residue file for that scene. Wide views of
the three illustrations omit selected featured layers even after that file is cached.
The base shapes and the cytosol tile still load with the scene.

| Scene | What remains approximate |
| --- | --- |
| [E. coli nucleoid](http://localhost:8765/?notour=1&organ=nucleoid#ecoli) | A thin cytosol slice surrounds a compressed chromosome. [DNA detail](http://localhost:8765/?notour=1&organ=chromosome#ecoli) shows schematic strands and illustrative placements of [HU](https://www.rcsb.org/structure/2O97). Plasmid, expression, envelope density, flagellar motors and most filaments are illustrative. |
| [Plant](http://localhost:8765/?notour=1&organ=grana#plant) | [Electron tomography](https://pmc.ncbi.nlm.nih.gov/articles/PMC1197436/) guides the stacks. Spacing is exaggerated. [Cell sap](http://localhost:8765/?notour=1&organ=sap#plant) samples [vacuolar water and solutes](https://pmc.ncbi.nlm.nih.gov/articles/PMC3243370/) with illustrative ratios. ER, Golgi, nuclear and mitochondrial proteins use human proxies. |
| [Neuron](http://localhost:8765/?notour=1&organ=mito_matrix#neuron) | Shared human membrane models and mixed tissue abundances. Simplified branches, synapse, vesicles and [cristae](http://localhost:8765/?notour=1&organ=cristae#neuron). The small terminal mitochondrion has less detail. |
| T cell | Repeated local packing, simplified organelles, borrowed composition for the target cell and illustrative receptor spacing. |
| [Lung](http://localhost:8765/?notour=1&view=6#lung) | Shared host proteins and illustrative RNA, entry and budding geometry. Brownian motion near the bud keeps membranes anchored and gently displaces free molecules. It is a visual effect. |
| Fibroblast | Repeated local packing and approximate cell outline, organelles and extracellular matrix. |
| Red blood cell | Representative lipid and spectrin placement. Surrounding cells and vessels are schematic. |
| Mycoplasma | Modeled chromosome path, molecule positions and membrane packing. |

[From fiber to fuel](http://localhost:8765/?notour=1&view=4#plant) pairs the
[Cel5A catalytic domain](https://www.rcsb.org/structure/3QR3) with a
[Cel7A CBM1](https://www.rcsb.org/structure/2MWK) as a proxy for the missing module of
[Cel5A](https://www.uniprot.org/uniprotkb/P07982/entry). The wall, linker and relative domain
positions are illustrative. The close-up uses Cα coordinates from the first model of chain A.

### Rebuild and verify

Use Python 3.11+, NumPy and SciPy. The checked-in files under config/cytosol record the exact
selected rows and structure URLs. Use --fetch to restore the structure cache. The separate
--refresh option recomputes those files from the local PaxDb, reviewed UniProt and AFDB caches,
so use it only when intentionally replacing a panel. Build from the repository root.
Put 1MQ8.pdb, 1YJD.pdb and 1I8L.pdb from the PDB next to 7phr.opm.pdb.
Put [2omf.opm.pdb](https://opm-assets.storage.googleapis.com/pdb/2omf.pdb) in the assembly directory.
The second argument to the
illustration builder is a directory containing RCSB biological assembly 1 mmCIF files.
Save each `https://files.rcsb.org/download/ID-assembly1.cif.gz` as `ID.cif.gz` for
`8CXM 4YBB 1EMA 3KG2 1TUB 1RCX`. Use uppercase IDs. The compartment fetch step also downloads 2O97, 3QR3 and 2MWK
as lowercase `*.ref.pdb` files into that directory.

```sh
.venv/bin/python scripts/pack_cytosol.py --fetch
.venv/bin/python scripts/build_contact.py /path/to/7phr.opm.pdb /path/to/6jxr.opm.pdb
.venv/bin/python scripts/pack_compartments.py /path/to/assemblies
.venv/bin/python scripts/build_illustrations.py /path/to/6wlb.opm.pdb /path/to/assemblies
.venv/bin/python scripts/check_cytosol.py
python3 scripts/check_view_transitions.py /tmp/holocyte-transitions
python3 scripts/check_motion.py
python3 scripts/check_animations.py /tmp/holocyte-animation
python3 scripts/check_tour_routes.py
python3 scripts/check_render_snapshot.py
python3 scripts/check_compartment_views.py /tmp/holocyte-views
python3 scripts/check_scene_review.py /tmp/holocyte-review
python3 scripts/check_molecular_clicks.py /tmp/holocyte-clicks
```

The lung pack uses a common cutaway anchor for both ACE2 chains and the bound spike trimer.
Hard clipping can still slice through them. To verify the whole-molecule mode, follow
[the WebGL visibility check](../scripts/check_lung_visibility.js) at phone and desktop widths.

### Local links

The full PC viewer serves the working tree directly on port 8765. The public edition is
packaged separately. To open a specific local view, use these links.

- [Lung ER](http://localhost:8765/?notour=1&organ=er_membrane#lung) and [Golgi](http://localhost:8765/?notour=1&organ=golgi#lung)
- [Receiving nucleus](http://localhost:8765/?notour=1&organ=receiver#neuron), [ER](http://localhost:8765/?notour=1&organ=receiver_er_membrane#neuron) and [Golgi](http://localhost:8765/?notour=1&organ=receiver_golgi#neuron)
- [Lung overview with surroundings](http://localhost:8765/?notour=1&context=epithelium#lung)
- [Labeled infection site](http://localhost:8765/?notour=1&preset=region&labels=infection#lung)
- [Inside the virus](http://localhost:8765/?notour=1&view=2&labels=infection#lung)
- [Spike and ACE2 dimer](http://localhost:8765/?notour=1&view=1#lung)
- [Fusion and RNA release](http://localhost:8765/?notour=1&labels=infection&view=4#lung)
- [Translation with mint green ribosomes](http://localhost:8765/?notour=1&view=5#lung)
- [Budding at the ERGIC](http://localhost:8765/?notour=1&labels=infection&view=6#lung)
- [TCR–CD3 with peptide–MHC I](http://localhost:8765/?notour=1&view=1#tcell)
- [TCR–CD3 in its predicted membrane frame](http://localhost:8765/?notour=1&view=6#tcell)
- [6JXR with CD8α](http://localhost:8765/?notour=1&view=2#tcell)
- [Neuronal ER](http://localhost:8765/?notour=1&organ=er_membrane#neuron)
- [Plant Golgi](http://localhost:8765/?notour=1&organ=golgi#plant)
- [E. coli inner membrane](http://localhost:8765/?notour=1&organ=inner#ecoli)
- [T-cell nucleus overview](http://localhost:8765/?notour=1&organ=nucleus#tcell)
- [Lung cell nucleus overview](http://localhost:8765/?notour=1&organ=nucleus#lung)
- [T-cell staining](http://localhost:8765/?notour=1&style=staining#tcell)
- [Fibroblast with fibrils](http://localhost:8765/?notour=1&preset=whole#fibroblast)
- [Red blood cell in a capillary](http://localhost:8765/?notour=1&context=1#rbc)
- [Artery cutaway](http://localhost:8765/?notour=1&context=artery#rbc)
- [T cell in a lymph node](http://localhost:8765/?notour=1&context=node#tcell)
- [Mycoplasma membrane](http://localhost:8765/?notour=1&preset=membrane#mpneumoniae)

The `view` parameter selects a scene-specific button by its one-based position. The
**Performance** checkbox shows drawing statistics. Expand **Renders on PC** to see
completed jobs.

The four human cells open in **Split Cell**. Mycoplasma starts intact. **Nucleus overview**
frames the central section in the T cell, lung cell and fibroblast. Its fine band of
chromatin domains, winding paths, nuclear envelope and nucleoli is procedural. Off-center
cuts use coarser detail. **Chromatin close-up** moves into the streamed nuclear interior. **Rock**
oscillates left and right from the current angle and is mutually exclusive with Turntable.

Choose **Whole cell** for the exterior, **Split Cell** to open one side or **Cross-section**
to examine a central slice. Adjust slab thickness in the panel. **Save view** stores a named
camera, clip settings, compartment visibility, lipid visibility, surroundings, labels and style
for the current scene in this browser. Choose the name and press **Load** to return. Selection,
focus boxes, dynamics and animation state are separate.

**3D surroundings** defaults to **Cell alone**. The meshes share camera and depth with the cell
and are excluded from molecular picking. The URL parameter `context=1` selects the first option.

| Scene | Values for `context` |
| --- | --- |
| Red cell | `capillary`, `venule`, `artery` |
| T cell | `node`, `venule`, `artery` |
| Lung | `epithelium` |
| Fibroblast | `dermis` |
| Mycoplasma | `airway`, `colony` |

Use **Fit vessel** and **Return to cell** to switch scales. The 8 µm capillary depicts
[single-file passage](https://pmc.ncbi.nlm.nih.gov/articles/PMC4117233/). The 30 µm venule
and 1 mm artery show static samples. The artery has a viewing window through its
[three wall layers](https://www.ncbi.nlm.nih.gov/books/NBK547743/). Cell counts, flow and
deformation are illustrative. The red cell is tiny at artery scale.

**Style → Staining** displays simulated fluorescence with separate channel checkboxes and
exposure. The legend lists active targets. Saved views retain channels and exposure. Surroundings
are suppressed during staining. Availability depends on the scene. Use a molecular close-up for
individual proteins. To distinguish the two styles, **Fluorescence** uses the ordinary palette
and **Staining** filters for targets.

- DAPI approximates chromatin or bacterial DNA. The nuclear signal uses compartment geometry
  at low zoom, with nucleoli excluded. Mature red cells have no nuclear channel.
- Green marks lipid membranes. Red approximates mitochondrial distribution. Additional channels
  mark collagen, CD3, spike or viral RNA where modeled. The CD3 channel uses the whole 6JXR
  complex on the T cell and individual CD3 chains in both receptor references.
- These are display proxies. Exposure, projected membrane outlines, signal spread and colors
  are artistic. No probe binding, optical resolution or measured intensity is inferred.

Use **Membrane** on Mycoplasma for an angled lipid section. **Compartments** controls isolation.
Try membrane dynamics on the T cell, fibroblast or red cell. The patch stays fixed while
active. Turning dynamics off restores protein positions and streaming.

### Receptor and infection views

Use **6JXR + CD8α** or **TCR–CD3 + peptide–MHC I** in the T-cell panel. Both buttons
move the camera in the same cell. Each structure has its own interface and membrane views.
The initial links `#tcr` and `#tcr6` still open their respective landmarks on the T cell.
**Whole cell** and **Split Cell** return to the overview and preserve the chosen surroundings.

At load time, WebGL replaces two existing receptor sites with the resolved
[6JXR](https://www.rcsb.org/structure/6JXR) and [7PHR](https://www.rcsb.org/structure/7PHR)
chains. It clears a small space around each and keeps the assemblies fixed during membrane
dynamics. 7PHR includes the MHC I heavy chain, β2-microglobulin and peptide. Accessory protein
positions are illustrative. Missing tails are omitted. The integrated landmarks require
the tcr/, tcr6/ and contact/ asset directories alongside the served viewer. A dropped T-cell pack alone
retains its original packed receptors. The separate PC renderer uses the original pack.

[OPM](https://opm.phar.umich.edu/) provides predicted membrane positions for these structures.
The predicted hydrophobic thicknesses are 3.18 nm for 6JXR and 3.10 nm for 7PHR inside the
4 nm illustrated bilayer. The predictions do not measure the membrane of an individual T cell.
The existing T-cell 2.6 pack receives a rigid correction for 6JXR in WebGL. To update a separate
offline renderer, regenerate the manifest, shapes and scene with the T-cell config. Other
integral proteins retain their annotated spans and topology or positive-inside estimates. See
[TRain](https://link.springer.com/article/10.1186/s12859-025-06074-8) for the requested
TCR–pMHC context. The viewer uses the deposited assembly directly.

At `#lung`, select **Inside virus** and use **Focus virus** to frame the entire particle.
For a smaller area, click **Focus box** or press **B**, then drag on the canvas. The box uses
the particle depth when it encloses the center. **Focus virus** chooses the nearest particle
in the binding, fusion or assembly views. The first use loads an extra geometry file.
Spike and ACE2 gain side-chain centers alongside their alpha-carbon traces. Illustrated
RNA, membranes and cargo gain finer surface texture. These groups remain schematic.
**Clear box** removes the overlay. Split Cell keeps the cilia on the visible side of the cut.

The binding and fusion landmarks are 174 nm apart on a shared plasma membrane. The assembly
view draws the cell's Golgi stack and nearby cytosol around a curved ERGIC sac. Its two
leaflets fold into the illustrated budding particle. Translation cuts away foreground
material to reveal three mint green ribosomes. Old lung links to view 7 open Spike and
ACE2, where Auto and Infection labels identify the dimer on a visible chain. The
spacing and arrangement serve the illustration. Zoom out from either surface view to
see the two illustrated events side by side. **Infection labels** uses visible samples from the rendered object IDs. Binding,
fusion, cytosolic translation and ERGIC budding are different illustrated events. A double-click
away from these landmarks streams generic cytosol, membrane, mitochondrial or nuclear material.
The host templates borrow human T-cell structures and selected whole-lung weights.
The local densities are illustrative. The four template files exclude every featured viral structure.

### Rebuilding the landmark assets

The files in `viewer/lung/`, `viewer/tcr/` and `viewer/tcr6/` are ready to serve. To regenerate them use
NumPy, the existing `data/build/human_tcell/scene/` library and the RCSB mmCIF files
[6XR8](https://files.rcsb.org/download/6XR8.cif), [7A94](https://files.rcsb.org/download/7A94.cif),
and [6M17](https://files.rcsb.org/download/6M17.cif). For the receptor views download the
OPM-oriented PDB files for [6JXR](https://opm-assets.storage.googleapis.com/pdb/6jxr.pdb)
and [7PHR](https://opm-assets.storage.googleapis.com/pdb/7phr.pdb).

```sh
python scripts/build_lung.py /path/to/6XR8.cif /path/to/7A94.cif /path/to/6M17.cif
python scripts/build_tcr.py /path/to/6jxr.pdb
python scripts/build_tcr.py /path/to/7phr.pdb
```

[7A94](https://www.rcsb.org/structure/7A94) supplies the trimer. Both ACE2 chains come from
[6M17](https://www.rcsb.org/structure/6M17). The same dimer appears near fusion and under
the trimer. Their relative placement is an illustration. The combined interface has no
experimental fit, and the illustration makes no estimate of airway dimer prevalence.
The surface trimers use 3,321 resolved alpha carbons from [6XR8](https://www.rcsb.org/structure/6XR8).
Stalks, anchors, glycan branches, M and E proteins, and RNA packing are schematic. The
[CHARMM-GUI archive](https://charmm-gui.org/?doc=archive&lib=covid19) informed the illustration.
No CHARMM simulation or fitted full-length model is included. See the
[particle microscopy](https://pmc.ncbi.nlm.nih.gov/articles/PMC7876034/),
[ERGIC observations](https://pmc.ncbi.nlm.nih.gov/articles/PMC8013410/) and
[T-cell surface microscopy](https://pubmed.ncbi.nlm.nih.gov/6611175/) for visual context.
Visual references include [David Goodsell’s Blood](https://pdb101.rcsb.org/sci-art/goodsell-gallery/blood),
[Janet Iwasa’s visualization](https://discovery.med.utah.edu/2020/visualizing-the-sars-cov-2-life-cycle/)
and [WEHI’s Neutrophil](https://www.wehi.edu.au/wehi-tv/neutrophil/).

## Run locally

```bash
python3 scripts/make_test_scene.py      # optional: writes a synthetic scene to viewer/scene/
cd viewer
python3 -m http.server 8000
# open http://localhost:8000/
```

The page loads `./scene/scene.json`, `shapes.bin` and `instances.bin`, and shows byte progress while it
loads. To view another scene, drop its folder (or the three files) onto the page, or use
**Open files** / **Open folder**. `?scene=other_dir` loads `./other_dir/scene.json` instead.

Browsers block `fetch` from `file://` pages, so serve the folder over HTTP. Dropping files works either way.

## Controls

| Action | Mouse | Touch | Keys |
| --- | --- | --- | --- |
| Orbit | left drag | one finger | arrow keys |
| Pan | right drag, middle drag, Shift + drag | two-finger drag | Shift + arrows |
| Zoom | wheel | pinch | `+` `-` (or `W` `S`, PageUp, PageDown) |
| Pick a molecule | click | tap | |
| Focus on the selection | **Focus** button | | `F` |
| Clear the selection | **Clear** button | | Esc |
| Presets: whole cell, cross-section, membrane, split cell | buttons | | `1` `2` `3` `4` (`R` resets) |
| Turntable, Brownian motion, clip on or off | checkboxes | | `T`, `M`, `C` |
| Hide the UI for recording | **Hide UI** | tap the top-left corner to restore | `H` |
| Play or stop a journey | **Animate → Play** | | `P` |
| Add a custom key | **Animate → Add custom key** | | `K` |
| Search | **Inspect** | | `/` |

The panel collapses with the **Panel** button. On narrow screens it is a bottom sheet.

### Panel

- **Find a molecule**: matches type name, gene and UniProt accession. Choosing a result selects the
  instance of that type nearest the view center, flies to it and highlights the type.
- **Selection**: name, gene, UniProt link, kind, compartment, functional class, copies, structure
  source and ID, confidence, shape size, provenance and instance position. **Focus** flies to the
  instance, dims every other type, raises the level of detail around it, and opens a view tunnel
  (molecules between the camera and the focused one are hidden). **Highlight type** toggles the dimming.
- **Color**: by type (`types[].color`), by compartment, by structure confidence (AlphaFold pLDDT
  palette; low confidence fades toward the background), by functional class (`types[].category`, if
  the scene has it). RNA spheres (flag 3) get a pink tint and glycan shells (flag 2) a pale tint in all
  modes except confidence. Low-confidence spheres (flag 1) dissolve toward their rim as soft blobs.
- **Cutaway**: a clipping plane normal to X, Y or Z with a position slider, or a thin slab (Goodsell
  cross-section) of adjustable thickness. Cut spheres get a flat cap in the sphere color.
- **Membrane and quality**: the lipid bilayer is generated in the viewer from `cell`. Density: auto
  (from the quality level), 5%, 15%, 35% or full (0.65 nm2 per lipid per leaflet, about 1.7 M heads for
  the 150 x 300 nm capsule). At lower densities heads are drawn larger so the sheet stays closed.
  Tail spheres are only drawn while a cut is active. Lipids are omitted under membrane-protein
  footprints. Quality sets the sphere budget, AO samples, lipid density and pixel ratio
  (low 150 k spheres, medium 600 k, high 1.6 M, ultra 4 M). Phones and tablets start on low.

The HUD shows frame rate, render size, LOD build time, molecule count, molecules and spheres drawn at
full detail, single-sphere proxies and lipids.

## Rendering

1. **G-buffer pass** (color, normal, instance ID as R32UI, 32-bit float depth). Three draw kinds share
   one ray-casting fragment shader that writes exact sphere depth through `gl_FragDepth`:
   - *Proxies*: one sphere per instance (radius: the volume-equivalent radius of the type's spheres,
     capped at `types[].radius`), drawn with one instanced call for all instances.
   - *Detail*: the type's shape spheres, expanded in the vertex shader. The instance buffer lives in an
     RGBA32F texture (2 texels per instance), the shape library in another (2 texels per sphere), and
     per-type data (color, proxy radius, sphere offset and count) in a third. One instanced draw per type
     reads instance indices from a per-frame "near list". GPU memory is about 32 B per instance plus
     32 B per shape sphere; nothing is expanded on the CPU.
   - *Lipids*: positions computed from `gl_InstanceID` on the capsule (jittered rings on the cylinder,
     Fibonacci spirals on the caps), with a footprint texture of membrane proteins.
2. **SSAO**: normal-oriented, three radii (1.6, 5 and 14 nm) so both contacts and crowding read, then a
   depth-aware separable blur.
3. **Composite**: hemispherical fill plus a soft wrapped key light, AO, outlines where the instance ID
   changes or depth jumps (fading out when molecules get smaller than a few pixels), depth fog and
   desaturation toward the back, dimming for highlight and confidence, and a ring around the picked
   molecule.

### Level of detail

Each time the view changes, the CPU computes a priority distance for every instance that passes
frustum and clip culling: the distance to the camera, or, with a focus, the smaller of that and the
distance outside the focus radius. A histogram weighted by sphere count gives the cutoff distance `D`
at which the detail spheres fit the sphere budget; `D` is eased over time and the near list holds
instances closer than `D`. In the shaders a weight `w = 1 - smoothstep(0.7 D, D, m)` morphs the two
levels: detail spheres grow out of the centroid (scale 0.55 to 1) while the proxy sphere shrinks
(radius `R (1 - w^2)`), so instances never pop. The LOD build takes about 1 to 3 ms for 100 k instances.

### Motion

The proxy, detail and focus shaders use the same illustrative motion. Free proteins drift and
turn less as their radius increases. Unbound membrane proteins drift in the local tangent plane.
Structural anchors stay fixed. Members of a motion group share a small translation without
rotating about separate centers. Streaming preserves the group and marks rough ER ribosomes
as attached. This effect illustrates crowd movement and does not simulate diffusion rates or
the progression of translation. See the [scene format](../docs/SCENE_FORMAT.md) for authoring.

## Scene format notes

- `instances.bin` is expected sorted by type ID (as the format says); unsorted files and unknown type
  IDs are handled at load time (sorted, or skipped with a note).
- The capsule is assumed centered at the origin (or at `cell.center` if present) with its axis along
  `cell.axis`. `cell.shape` of `"sphere"` (or a capsule with `length` 0) also works.
- Type IDs may differ from array positions; they are mapped by `types[].id`.

## Limitations

- Transparency of soft and low-confidence spheres is screen-door dithering in an opaque G-buffer, not
  true blending.
- Outline and AO quality depend on resolution; the low quality level renders at 1x device pixels.
- The CPU LOD pass is linear in instance count (fine at 150 k; a multi-million-instance scene would want
  a spatial grid or a GPU compaction pass).
- Lipids do not jitter, and the footprint map is a 1024 x 1024 texture (about 1 nm per texel).
- The `window.cellviewer` object exposes internals for scripted captures; it is not a stable API.

## v2 work: status and plan (December 11, 2026)

**Status: not implemented yet.** The viewer is still v1 (`viewer.js` unchanged). It loads the
*M. pneumoniae* scene in `viewer/scene/` with no console errors (Edge headless, ultra, 1400x900:
56 fps, 3.33 M detail spheres, 1.99 M lipids). v1 ignores the v2 keys (`membranes`, `compartments`,
`labels`, `region`), so a v2 scene loads, but it gets no lipids from `membranes` and no region framing.
`scripts/make_test_scene.py --v2` does not exist yet.

### To do (requested, in priority order)

1. **Format v2**: `membranes` (plane, capsule, sphere, ellipsoid, cylinder), region box clipping and
   framing, `compartments` colors and legend, lipid carving under membrane-protein footprints on every
   membrane. Plus the `--v2` synthetic human-region test scene (700 nm cube: plasma membrane with a
   glycocalyx, actin cortex, a microtubule, a double-membrane mitochondrion, an ER tube).
2. **Dynamic labels**: HTML overlay with leader lines, greedy priority declutter with fades,
   level-of-detail aware, visibility verified against the ID buffer, and modes Off, Auto, Compartments,
   Molecules, Function, Structure provenance, and Abundance. Clicking a label selects that type.
3. **Pop-out cross-sections**: keep or drop whole molecules by instance center. Only DNA, filaments and
   objects over about 15 nm are still cut. Add a "Cut molecules" / "Whole molecules" toggle.
4. **Focus box**: drag a screen rectangle and unproject it with the depth buffer. Frame the camera on it,
   give it full detail, and show a wireframe with handles. Esc clears it. Allow multiple saved boxes.
5. **Residue level of detail**: `lods` / `types[].lod.residue` (format v2), loaded lazily with progress
   and rendered inside the focus box with a crossfade. The test scene fakes it by subdividing spheres.
6. **Membrane dynamics**: lipid rafts and Saffman-Delbrück lateral diffusion with hop diffusion in actin
   corrals, dimerization and directed transport, with a time-scale slider.
7. **Art styles**: Goodsell, watercolor, cel, realistic, cryo-ET, blueprint and X-ray/ghost.
8. **Glycans**: soft shells in a glycocalyx palette, with a show/hide toggle.
9. **Animation**: camera keyframes, JSON save/load, and WebM recording via MediaRecorder.
10. **Render on PC**: the `/api/ping` / `/api/render` client described by the main agent.
11. **Membrane flow demo** (Milestone 6).
12. Feature comparison with cellPACK, cellVIEW, Mesoscale Explorer and Molecular Nodes.

### Design notes worked out for the implementation

- **One lipid path for every membrane shape.** A plane uses rows. A surface of revolution (sphere,
  ellipsoid, capsule, cylinder) uses a per-leaflet ring table texture: start id, count, axial x, radius,
  normal and midsurface arc fraction. A coarse id-to-ring lookup (one entry per 64 lipids) avoids a
  binary search in the vertex shader. The v1 capsule would become one such membrane. Draw ranges come
  from ring chunks of about 16 k lipids, culled against the frustum, the region box and the clip plane.
- **Per-membrane UV map** (RG8). R holds the footprints, which the GPU rasterizes as instanced quads
  in UV space, so moving proteins carve lipids. G holds the raft field. Plane UV is in-plane
  coordinates. Revolution UV is (azimuth, midsurface arc length).
- **Flow field** for a disk of radius a moving at U in a 2D membrane with cutoff L (the
  Saffman-Delbrück length, mu_m / 2 mu): a Stokeslet plus a potential doublet chosen so the velocity
  equals U on the disk edge. With A = 1 / (ln(L/a) + 1/2), the field is
  u = A [ (ln(L/r) + a^2 / (2 r^2)) U + (1 - a^2/r^2) (r_hat . U) r_hat ].
  It is divergence-free and exact for 2D Stokes. Beyond L, ln(L/r) would be regularized as
  0.5 ln(1 + L^2/r^2), and the r_hat r_hat term damped by L^2/(L^2 + r^2). Patch lipids (256 x 256 per
  leaflet) would be advected on the GPU in a ping-pong RGBA32F texture, with thermal noise and slow
  relaxation. Procedural lipids inside the patch disk would be culled so the patch blends in.
- **Labels**: one small GPU pass would test up to 64 candidate anchors (9 samples each) against the ID
  buffer. The result would be read back asynchronously (PBO plus fence), so the pipeline never stalls.

## Render API (full edition, served by `scripts/render_server.py`)

When the page is served by the PC server, `GET /api/ping` answers and the panel shows **Render on PC**.
It is never shown in the public edition (`window.HOLOCYTE_EDITION = "public"`) or in the claude.ai artifact.

**Render this view** and **Render MP4 on PC** close the panel before capturing
the camera and visible molecules. Both use the full canvas, centered on the target.
Auto detail follows that center. A drawn focus box keeps its world coordinates.
The panel stays closed while the tray shows progress and reopens if submission fails.

When the response includes `movies: true`, the same POST accepts an optional `frames`
array of 2 to 360 camera poses with world-space `position` and `target`. The viewer
samples its spline at 24 fps with a fixed target and cut. Use even dimensions and
at most 256 samples. Completed jobs return `video` pointing to an H.264 MP4.

`POST /api/render` with the current view:

```json
{"scene": "scene",
 "camera": {"position": [x,y,z], "target": [x,y,z], "up": [x,y,z], "fov_deg": 38, "shift_x": 0, "shift_y": 0},
 "width": 1920, "height": 1234, "samples": 96, "style": "realistic" | "goodsell", "lipids": true,
 "clip": {"enabled": true, "normal": [0,0,1], "range": [lo, hi], "whole_molecules": true},
 "focus_box": {"center": [x,y,z], "axes": [[right],[up],[forward]], "half": [hx,hy,hz], "detail": "atom"} | null}
```

The red cell also sends `hidden`, the ids of the types that are switched off, so the render shows the chosen
blood type.

World units are nm. The camera looks from `position` to `target` with `up` (the viewer
is y-up). `fov_deg` is the vertical field of view. The API accepts horizontal and vertical
lens shifts in NDC units. The viewer sends zero for both. Then poll `GET /api/render/<job>`
until `status` is `done` and load `image`. Blender matches the camera, applies the same
whole-molecule cutaway rules, and draws molecules inside the focus box at atom detail (residue
detail if the scene has no atom level).

When the full server advertises `snapshot: true`, loaded molecular neighborhoods at camera
distances of 480 nm or less can supply an optional `snapshot`. Finish loading the view and
stop membrane dynamics before rendering. The snapshot replaces packed transforms for that
job. It contains base64 little-endian float32 `instances` (eight floats per scene transform)
and `heads` (x, y, z, RGB24 as a float), the patch center and radius, coarse layer IDs
to cut and the loop flag. The PC server checks bounds and quaternions against local types.
Limits are 12 MiB per request, 90,000 transforms, 400,000 heads, 10 million base spheres
and 12 million expanded spheres. Use a tighter view or reduce detail if necessary.

The snapshot includes enabled local molecules and carved lipid heads. It omits browser-only
contact models, imported proteins, surroundings, lipid tails, motion, staining and labels.
Outside supported neighborhoods, the renderer still uses the scene files. Jobs stay on
the PC in renders/jobs until deleted from the tray.

## Membrane dynamics (v2.6, Milestone 6 prototype)

Panel > Membrane dynamics > "Simulate a membrane patch" (scenes with a flat membrane, such as `#tcell`).
A 140 nm patch around the view center is simulated in real time on the CPU (about 60k lipids, all
plasma-membrane proteins in the patch); outside the patch the membrane stays static.

- **Diffusion:** Saffman-Delbrück, D = kT / (4 pi mu_m) (ln(L / a) - gamma), with the membrane
  viscosity mu_m = 2 eta_water L set by the Saffman-Delbrück length L (slider, default ~300 nm),
  a = protein footprint radius (0.5 nm for lipids). Rotational diffusion is applied about the normal.
- **Time scale:** slider in microseconds of membrane time per real second; the panel shows the
  simulated time.
- **Hop diffusion:** an actin picket-fence grid (70 nm corrals); crossings succeed with p = 0.03 for
  proteins and 0.3 for lipids per attempt.
- **Rafts:** a few ordered domains (warm, slightly taller heads, outer leaflet) that drift with their
  own D, breathe and merge when they overlap; GPI-anchored and some other proteins drift toward them.
- **Flow:** a driven protein (the selected one, else the largest) moves on a loop. Lipids and other
  proteins are advected by the 2D Stokes flow around a translating disk of radius a, a Stokeslet plus
  a potential doublet normalized so u = U on the disk:
  u(r) = A [(ln(L/r) - 1/2 + a^2/2r^2) U + (1 - a^2/r^2)(r_hat . U) r_hat], A = 1 / ln(L/a),
  faded to zero at r = L. Lipids are excluded from protein footprints, so they flow around them and
  leave a wake.
- Limits: one flat patch at a time; periodic patch edges; no hydrodynamic coupling between
  non-driven proteins; raft physics is phenomenological (moving soft domains, not a phase-field model).

### Rebuilding the eight scenes

Run these commands from the repository root with the project virtual environment.
To keep the shipped packs intact, the example writes to a separate output directory.
The measured builds below reuse their checked-in manifests. To regenerate one, run
`scripts/build_manifest.py` with its config and `--offline` against the matching cache.
The separate pathway annotations and viewer-specific additions are outside the packing step.

```sh
for key in mpneumoniae human_tcell human_rbc human_fibroblast; do
  .venv/bin/python scripts/build_scene.py config/$key.toml --out /tmp/holocyte-build/$key
done
for key in neuron plant ecoli lung; do
  .venv/bin/python scripts/build_manifest.py config/$key.toml --offline
  .venv/bin/python scripts/build_scene.py config/$key.toml --out /tmp/holocyte-build/$key
  diff -qr /tmp/holocyte-build/$key viewer/$key
done
```

The four newer recipes read the original checked-in CD8 pack under
`data/build/human_tcell/scene`. Keep it in place for reproducible comparisons.
Use the coordinate directory described above as `data/cache/anatomy`, or pass
`--assets /path/to/assemblies` to both commands. Put `6wlb.opm.pdb` and
`2omf.opm.pdb` there too. Lung uses the three uncompressed PDB mmCIF files
`6xr8.cif`, `7a94.cif` and `6m17.cif`. Each checked-in manifest lists the filenames
and SHA-256 digests. Review any differences when regenerating it. The scene builder
rejects changed local inputs until a new manifest is written. A fresh checkout still
needs the original structure and abundance caches. These commands work offline on
the PC with those caches populated.

The default build output is `data/build/<slug>/scene`. The four authored scenes
served from `viewer/<slug>` are separate copies. The three new context blocks and
the test procedure are described in [the format notes](../docs/SCENE_FORMAT.md#authored-cell-context-30).

### Reproducing the December 13 packing pass

Use the repository virtual environment and the existing reviewed UniProt and PaxDb
cache in `data/cache`. These builds also read the original human T-cell reference
in `data/build/human_tcell/scene` and the locked panels in `config/cytosol`.
The two builders above now perform metadata assignment, budgeting and packing.
If changing the soluble panel or its density, rebuild from the original structures.
For an existing build with the same panels, run the following from the repository root.

```sh
.venv/bin/python scripts/refine_scenes.py lung neuron plant ecoli
.venv/bin/python scripts/check_scene_budgets.py
.venv/bin/python scripts/check_cytosol.py
python3 scripts/check_scene_review.py /tmp/compartments --compartments
python3 scripts/check_refinement.py /tmp/phone
python3 scripts/check_scale_seams.py /tmp/scales neuron plant ecoli tcell rbc
python3 scripts/check_scale_seams.py /tmp/scales/flight --flight neuron plant ecoli
python3 scripts/check_refinement.py /tmp/journeys --journeys
```

Browser checks use Playwright Chromium and the local viewer on port 8765.
Open **Views → Refinement notes** for coverage, limitations and the data link.
Use **Inspect** on a drawn shape to see how it was constructed. See the
[format notes](../docs/SCENE_FORMAT.md#local-packing-in-lung-111-and-the-27-plates)
and [paired frames](../docs/review/refinement/README.md).
