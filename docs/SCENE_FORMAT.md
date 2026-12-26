# Scene format v1 (renderer-independent)

A scene is a folder with three files. All lengths are nanometers. Little-endian.

## scene.json

```json
{
  "format": "holocyte-scene",   // older scenes say "cellviz-scene"; readers accept both
  "version": 1,
  "organism": {"name": "Mycoplasma pneumoniae M129", "taxid": 272634},
  "units": "nm",
  "cell": {"shape": "capsule", "radius": 150.0, "length": 300.0, "membrane_thickness": 4.0,
           "axis": [1, 0, 0]},
  "bounds": [[-300, -160, -160], [300, 160, 160]],
  "files": {"shapes": "shapes.bin", "instances": "instances.bin"},
  "counts": {"types": 600, "instances": 150000, "shape_spheres": 20000},
  "types": [
    {
      "id": 0,
      "name": "Glyceraldehyde-3-phosphate dehydrogenase",
      "gene": "gap",
      "uniprot": "P75333",
      "kind": "protein",          // protein | complex | membrane_protein | lipoprotein | dna | lipid
      "compartment": "cytoplasm", // cytoplasm | membrane | nucleoid | surface
      "color": [0.85, 0.55, 0.35],// linear-ish sRGB 0..1
      "radius": 4.1,              // bounding radius of the shape, nm
      "sphere_offset": 0,         // first sphere of this type in shapes.bin (sphere index, not bytes)
      "sphere_count": 24,
      "copies": 2100,
      "confidence": 0.92,         // 0..1, structure confidence (mean pLDDT/100 or 1.0 for experimental)
      "structure": {"source": "AlphaFold DB", "id": "AF-P75333-F1", "version": "v4"},
      "provenance": {"copies": "PaxDb 272634-PXD007560_WT (ppm) x total", "localization": "UniProt ..."}
    }
  ]
}
```

## shapes.bin

Float32, stride 5 per sphere: `x, y, z, radius, flag`.
Coordinates are in the type's local frame (centered at its centroid; for membrane proteins
the local +Z axis is the membrane normal pointing out of the cell and z = 0 is the bilayer midplane).
`flag`: 0 = ordered, 1 = low confidence or disordered (render as soft blob), 2 = glycan shell, 3 = RNA, 4 = DNA.

### Optional mobile residue detail

The lung scene lists `mobile_residue` alongside `residue` in `lods`. Each type's
`lod.mobile_residue` pair gives its starting sphere and count in `shapes_mobile.bin`.
The file uses the same five floats per sphere as `shapes.bin`. Molecular ranges
are byte-identical to the full detail file. Schematic objects keep their base
shapes on mobile, including inside a focus box. Desktop uses the full file.
Scenes without the mobile entry use their usual detail on all devices.

The lung builder generates both files. To refresh the compact copy alone,
run `python3 scripts/build_mobile_detail.py` after changing the full file or its
ranges. With the local viewer running, `python3 scripts/check_mobile_golgi.py /tmp/golgi`
checks the ranges, mobile asset choice, panel taps and rendered molecular IDs.

## instances.bin

Float32, stride 8 per instance (32 bytes): `x, y, z, qx, qy, qz, qw, typeId`.
Rotation is a unit quaternion mapping local frame to world. `typeId` is a float holding an integer.
Instances are sorted by typeId.

## Lipids

Not stored. The viewer and the Blender importer generate bilayer head groups procedurally from
`cell` (capsule: cylinder of `length` along `axis` with hemispherical caps of `radius`).
Outer leaflet heads sit at radius r, inner at r - membrane_thickness.

# Scene format v2 additions (backward compatible; version = 2)

v1 viewers ignore these keys. A v2 viewer must still load v1 scenes (derive one capsule membrane from `cell`).

## region (optional)
`"region": {"box": [[xmin,ymin,zmin],[xmax,ymax,zmax]]}`: the scene is a cut-out of a larger cell
(for example a 700 nm cube at the human cell periphery). Procedural lipids are generated only inside
the box; the viewer frames the box instead of the cell.

## membranes (list)
Every bilayer the viewer should generate procedurally. Lengths in nm.
```json
{"id": "pm", "name": "Plasma membrane", "compartment": "plasma_membrane",
 "shape": "plane",            // plane | capsule | sphere | ellipsoid | cylinder
 "center": [0,0,300], "axis": [0,0,1],   // plane: normal (points outward, to the extracellular side)
 "size": [700,700],           // plane: extent along its two in-plane axes
 "radius": 150, "length": 400,          // capsule / cylinder / sphere
 "radii": [400,180,180],                // ellipsoid (axis-aligned in its frame; axis = long axis)
 "thickness": 4.0,
 "lipid_colors": [[0.93,0.87,0.74],[0.86,0.80,0.90]], "lipid_weights": [0.85,0.15],
 "outer_sign": 1}             // +1: the outer leaflet is on the +normal side
```
Membrane proteins in the instance buffer already sit in their bilayers; the viewer should keep carving
lipids under membrane-protein footprints (any type whose `kind` is membrane_protein or lipoprotein, or
whose `membrane` key names a membrane id).

## compartments (list)
`{"id": "mito_matrix", "name": "Mitochondrial matrix", "color": [r,g,b], "label_anchor": [x,y,z]}`
Types reference these via `types[].compartment`. Used for legends, color-by-compartment and labels.

## labels (list)
Curated labels in addition to the viewer's automatic ones:
`{"text": "Actin cortex", "position": [x,y,z], "kind": "compartment" | "structure" | "note",
  "priority": 0..1, "detail": "optional longer text"}`

## New type fields
- `kind` may also be `filament` (one segment of actin or a microtubule; local +Z along the filament),
  `glycoprotein` (has flag-2 glycan spheres), `lipid_cluster`.
- `membrane`: id of the membrane a membrane protein sits in.
- `glycans`: {"sites": n, "source": "..."} when flag-2 spheres were attached.
- `localization_method`: "UniProt" | "HPA" | "predicted: signal peptide" | ... (show in the info panel).
- `abundance_rank`: 1 = most abundant type in the scene (use for label priority).

## context (human region scenes, optional)
The whole cell around the region, generated procedurally in the viewer. Besides `cell`, `nucleus`,
`mitochondria`, `granules`, `golgi` and `ecm_fibrils`:
- `region`: `{box, pm_y}`; the cell surface is flattened into the plane `y = pm_y` over the region, so the
  region membrane and the cell surface meet without a step.
- `region_organelles`: the region's own mitochondrion (`center`, `radii`, `axis`, `ims`) and ER tubules
  (`center`, `axis`, `radius`, `extend`), which continue past the box at cell scale and when streamed.
- `shape`: irregular outline after electron micrographs: `seed`, `noise` (lobe amplitude, a fraction of
  the radius), `terms`, `microvilli` (count), `microvillus_length` [min, max] nm, `microvillus_radius`,
  `nucleus_noise`, `nucleus_indent` (kidney-like indentation depth).
- `nucleoli` (optional count, default 2).

## templates (optional)
Molecular tiles the viewer streams wherever the camera or a focus box goes, outside the region box.
`{"nucleus": {"file": "template_nucleus.bin", "tile_nm": 160, "count": N, "nucleosomes": n, "proteins": m,
"provenance": "..."}}`. The file holds `count` instances in the instances.bin layout (x, y, z, qx, qy, qz,
qw, type), with positions in [0, tile_nm) per axis. Types used only by templates carry `"template": "nucleus"`
and `placed: 0`; their `copies` are per-cell estimates (tile count times nucleus volume over tile volume).
Hosts that need base64 copies name them `template_nucleus.b64.txt`.

Shape sphere flag 4 marks DNA (tinted gold); flag 3 remains RNA.

## pathways.json (optional, next to scene.json)
Written by `scripts/build_pathways.py` from Reactome (CC BY 4.0): `{source, retrieved, species, method,
pathways: [{id, name, top, top_id, types: [type ids], proteins_in_pathway, url}]}`. Types map by UniProt
accession; complexes map through their member proteins. Pathways with fewer than three scene types are left out.

## More templates
- `templates.granule`: dense lumen tile; may include a procedural `Chondroitin sulfate chain on serglycin`
  type (10 nm segments, local +Z along the chain, glycan flag).
- `templates.golgi`: a library, not a tile: `{library: true, types, membrane_per_nm2, lumen_g_per_l}`.
  Each Golgi type carries `golgi_role` (`membrane`, `lumen` or `cytosolic`) and `golgi_share`.

## Context organelles (viewer-generated)
ER tubules (`er_tubules`, default 70), three rough-ER sheets parallel to the nucleus (`er_sheets: 0` turns
them off) and a six-cisterna Golgi stack with rim vesicles are generated from the context seed.

## Brownian motion

Optional fields on entries in `types` describe constraints for the viewer.

- Set `anchored: true` for a stationary component such as a receptor with a docked ligand.
  Include all partners, linkers and decorations. The viewer also recognizes explicit
  attachments, illustrations, DNA, filaments and several structural compartments.
- Assign the same `motionGroup` (integer 1 through 12 within a scene) to components
  that translate together. This overrides the ordinary mode, including anchoring.
- Use `motionRange: [first, count]` to apply that group only to selected copies of a type.
  Count from zero within the type in packed order. Record the first ordinal in the
  builder at placement time. Other copies retain their ordinary motion.

Streamed instances use the type's ordinary mode or an explicit attachment from the tile
builder. Keep runtime flags out of `instances.bin`. Test each new assembly with
`python3 scripts/check_motion.py` and inspect the close-up with motion on.

## Authored cell context 3.0

Neuron, plant and E. coli use `context_spec` with authored bodies. Their config
boxes are already in viewer coordinates (nm, Y up). The top-level `region.box` and
`context.region.box` are identical. The region identifies a local neighborhood and
a camera destination. Local packing continues across its edges on the host surfaces.
The legacy `plate` flag is absent. Scene version 3.0 keeps the existing binary strides.

| Subject | Envelope and local region | Full molecular scale ≤ | Cell scale ≥ | Sampling ceiling |
| --- | --- | ---: | ---: | ---: |
| Neuron | Sending bouton facing the spine, region across the cleft. Both somata and their processes remain connected. | 2,200 nm | 4,200 nm | 310,000 |
| Plant | Eighth-power rounded wall with a slab from cytoplasm into wall. The central vacuole, peripheral nucleus and five chloroplasts share the section. | 2,200 nm | 4,200 nm | 450,000 |
| E. coli | Rounded rod, region crossing the two membranes and the periplasm at OmpF. No nuclear membrane. | 500 nm | 2,200 nm | 200,000 |

`context.anatomy` declares the transition distances, actual organelle counts,
and a visual budget split among volume layers. Spacing comes from the bounding
volume and its share. Deterministic jitter, shell clearance and exclusion of nested
structures reduce the final count. Fixed geometry plus the sampling ceiling must
fit under one million spheres. These samples inherit picks, stain and visibility
from their layer and never enter the protein count. `molScale()` interpolates smoothly
with camera distance. Fixed spanning structures keep their world positions while
nearby molecular templates and leaflet detail take over. Looking up at the synthase
uses a temporary foreground section through the plant interior.

For paired evidence, run `scripts/check_scale_seams.py OUTPUT --baseline neuron plant ecoli`
against the old viewer, then the same command without `--baseline` against the new viewer
with a different output directory. See [the scale review](review/scale/README.md).
The older packing notes below describe the template and landmark fields still in use.

## Multiscale illustrations (plate scenes 2.6)

- Keep the original zero-based array indices in `views`. Link parameter `view` is one-based.
  `tour` is a permutation of the indices used for both playback and sidebar order.
  `cytosolView` indexes the selected assembly, which can precede newer stops.
  `loopView` requests a temporary sightline around the E. coli plasmid.
- ER and Golgi boxes store `normal`, a unit vector [nx, ny] in the section plane.
  The stack frame has local X = [ny, −nx, 0], Y = [nx, ny, 0], Z = [0, 0, 1].
  Use that frame for sheet positions, lumen assignment, attached proteins, picking
  and cameras. The box half-extents are already in world coordinates.
- Selected neuron and lung roles include `tissueAbundance` with the source URL,
  tissue, STRING identifier and ppm. Within that role, `weight` uses tissue ppm.
  These weights describe a selected subset. Neither membrane area density nor
  organelle occupancy is determined by the tissue measurements.

- `templates.cytosol` describes a periodic 160 nm tile in instance format. IDs refer to
  the scene type array. `tileCopies` counts particles per cube. `placed` counts base
  instances in the exported scene. `components` gives the measured ppm and multiplicity
  of each subunit. `structure.oligomer` counts modeled chains.
  The E. coli, neuron and plant scenes give all tile types zero permanent placements.
  The builder searches the tile for an assembly to frame. The viewer samples the same
  tile at the target, so no permanent rectangle of molecules identifies the close-up.
- `bodies` contains named sibling compartments, their centers and bounding half-extents
  in nm, including the surface bead radius. Box reservations cover the ER and Golgi stacks.
  Other envelopes use ellipsoids. Nested geometry remains part of its parent.
- `attachment` is the world point deciding whether to keep the complete appendage during
  a cut. The motor, filament, ridges and detailed insert use the same attachment.
- For the new packing models, the low three bits of the sphere flag keep the polymer and
  confidence codes. Bit 3 selects a second chain shade. Bit 4 marks a contrasting group,
  including the GroES cap. The 2OMF close-up stores heavy atoms in the fine-detail slot.

- Ellipsoidal bodies include `axes` for the actual membrane center surface. Keep the padded
  `half` extents for broad-phase exclusion. Neuronal `vesicles` are [x, y, z, radius] in nm.
- `localRole` assigns a model to a molecular neighborhood. `weight` is relative within a role.
  The static and dynamic copies share a type. The live count can exceed `placed`, including for
  roles with zero permanent instances. Membrane models use local +Z for the normal.
  The mesh is illustrative and has no residue level. The T-cell-derived roles keep the source
  orientation and structure IDs. Their weights describe a proxy mixture.
  Keep 2OMF in the original OPM frame in both levels of detail. The instance quaternion
  already turns +Z toward the exterior at the featured site and every other placement.
- Plant `envelopeGap` is the distance in nm between the membrane centers in a local
  parallel-plane approximation to 7XZI. One `chlBridge` spans both surfaces. Its OPM
  frame uses the bisector of the two membrane normals. Reserve a footprint on both
  membranes. Thylakoid +Z faces the lumen. The `wallFiber` repeat is schematic.

- Plant `grana` entries are `[hostX, x, y, z, halfWidth, slope]`. The host chloroplast's
  center X identifies the parent. The midplane of each disk follows y + slope × (X − x).
  Dimensions and coordinates are in nm. The close-up uses the same tilt and position as
  the shell. `kind: "solute"` with `localRole: "sap"` represents illustrative water, ions
  and sugars. The sampling weights are display choices. These types have no residue LOD.
- The E. coli Chromosome illustration has a fine layer with paired schematic strands.
  The residue slot describes rendering detail only. No sequence is encoded.

## Local packing in lung 1.11 and the 2.7 plates

- `compartment` references a declared `compartments[].id`. The original label lives in
  `display_group`. Inspect `provenance.localization` for the UniProt match or the
  reason for retaining a curated placement.
- `abundance.ppm` is a population measurement of a protein, including subunits of a
  modeled homomer. `ppm_in_compartment` applies the UniProt location fraction when
  available. An unknown fraction stays null. A measured subunit does not establish
  occupancy of a complex. The cytosol tiles use the locked soluble panels and debit
  each subunit before rounding the remaining assemblies.
- `budgets` is keyed by local role. Each record describes one repeat unit in nm³ or
  nm², with a target mass density or occupied area fraction. `budget` on a type
  identifies the unit for its `copies`. Counts use assembly mass or the membrane
  footprint through the bilayer. The optional `tcell_ratio` compares assemblies to
  the CD8 pipeline count over equal volume or area. The CD8 volume reference is in
  monomer equivalents, so this ratio is a scale check.
- Lung `region` records the host volume after exclusion, the number of pinned
  instances and the additional surface population. `regionCopies` counts the actual
  soluble copies in that region. `placed` always counts the base binary. The camera
  adds local samples from the template files, or from weighted libraries on curved
  membranes. The packed sample is the target before cutting, curvature, reserved
  structures and viewer budgets. Avoid summing the base and templates as a cell total.
- For the plant surface, the matched Arabidopsis panel determines site density.
  The viewer assigns the original four teaching examples to those sites to preserve
  the comparison. Their displayed frequencies are illustrative. The E. coli envelope
  and whole-cell shape remain illustrative. Its ribosome reference is a condition-
  dependent [published range](https://bionumbers.hms.harvard.edu/bionumber.aspx?id=102015&ver=2),
  excluded from both PaxDb coverage and placement.
- `fidelity.coverage` counts types, including repeated landmark chains. Structured
  and measured fractions overlap. The illustrative fraction counts types with
  schematic, procedural or missing structures. Other illustrative choices, such as
  positioning a real structure or generating a lipid layer, appear in
  `fidelity.illustrative` and the associated provenance.

## Assemblies, measured shapes and function notes (viewer 4.23)

### Assemblies
- `config/assemblies.toml` (human) and `config/assemblies_local.toml` (E. coli, plant) list experimental
  complexes. One is used only when the cell's PaxDb table detects at least `min_detected` of its `genes`.
  Its abundance is the median over subunit slots of ppm divided by chains, with isoforms of a slot summed.
  The subunits are then removed as single chains, so nothing is counted twice.
- Prefer explicit genes to `members_gene_prefix`: symbols collide. Pin `accessions` when two proteins of
  one species share a symbol, and use `members_exclude` for assembly factors.
- `config/homomers.json` pins experimental homo-oligomers whose chain count matches the UniProt native state.
  Refresh it with `scripts/build_protein_notes.py --homomers`.
- A type built this way has `machine` (registry id), `components` (`accession`, `n`, `gene`) and `detected`.
  It has no single `uniprot`. Its `copies` count whole assemblies.
- Sphere flags hold `flag + 8 * shade`. Shades 0 to 4 separate chains; 30 and 31 are reserved for the
  partners a tour caption names by color.
- `structure.proxy_species` marks a structure from another species.

### Measured shapes
`context.shape.measured` names a file in `config/shapes/`, produced by `scripts/measure_cell_shapes.py`:
a radius map (latitude by longitude), optionally in a stretched `scale` frame, plus the nucleus `surface` and
organelle `items`. The viewer evaluates it as a cubic B-spline in `radialMap()`. `profile_um` is the
Evans and Fung red cell thickness profile. `showShapeCredit()` in the viewer names the source in every edition.
After changing only the shape, run `scripts/update_context.py config/human_X.toml viewer/scene_X`.

### Function notes
`viewer/functions.json` is generated by `scripts/build_protein_notes.py` from UniProt (CC BY 4.0), falling
back to Gene Ontology terms, plus `config/functions.toml` for complexes and named objects. Run it after
any scene rebuild. Proteins with no recorded function say so.

### Rebuild order
The four authored scenes read the CD8 pack in `data/build/human_tcell/scene`, so after a T cell rebuild:
T cell and fibroblast manifests, scenes and pathways, then `scripts/refresh_cytosol.py` if a panel changed,
then the manifest and scene for lung, neuron, plant and E. coli, then `build_protein_notes.py`, then
`check_scene_budgets.py` and `check_cytosol.py`.

## Drawn detail, draped bodies and pathway walks (viewer 4.24)

- `types[].fine`: a drawn layer hidden in wide views and left out of the overview sphere budget.
- `bodies[].drape`: the vacuole. `cell` is a superellipsoid (center, axes, power). The surface keeps `margin` from
  it and `gap` from every other body, blended by `soft`. An envelope thicker than 83 nm adds its excess to the
  gap. `vacuole_depth()` in `scripts/build_illustrations.py` and `drapedSurface()` in the viewer must agree.
- `bodies[].landmark`: the point a compartment button flies to.
- `grana[]`: host x, center, width, tilt and stacking axis (0 = y, 1 = x, 2 = z).
- `starch[]`: grain center and axes inside a chloroplast.
- `doorways`: plasmodesmata. `pores` (x, z), `radius`, `flare`, `tube` and `top`, the neighbor membrane height.
- `tunnel`: where the viewer slices Cel7A open to show the chain.
- `context` volumes take an optional `step` for finer sampling of thin layers.
- `pathways.json` `pathways[].steps`: `[reaction id, type, ...]` in Reactome's event order, with names in `reactions`.
- `viewer/routes.json`: curated walks. A step has a title `t`, text `x`, genes `g` or a name pattern `n`, and an
  optional featured view `v`. Rebuild with `scripts/build_routes.py`.
- `viewer/plain.json`: plain captions keyed by the technical title, a glossary and place names. A renamed view
  needs its key renamed here.

## Surroundings (viewer 5.0)

- The viewer builds every environment in `makeSurroundings()`; nothing is stored except the fields named here.
- `arbors` (neuron): the traced dendrites of both cells, in nm from the soma, thinned. One list per cell, one list
  per branch, `[x, y, z, radius]` per point. The neighboring neurons are turned copies.
- Index ranges in `scene.neighbors`: `[0, cutCount)` holds cut faces, drawn only while the section is open.
  `[cutCount, sharedEnd)` is always drawn. `[sharedEnd, count)` holds intact fronts, drawn only when it is closed.
- `scene.surroundingStats`: vertices, triangles and build time in ms.
- Lung, dermis, lymph node and bacterial neighbors reuse the specimen's own outline, so a rebuilt cell shape
  updates its neighbors too.

## Large structures (viewer 5.3)

`context.macro` (packed cells and the lung) holds what a cell has, and the viewer lays it out. Lengths are nm unless the
name says otherwise. A key that is absent means the cell has none.

| Key | Meaning |
|---|---|
| `microtubules` | `layout` (`radial`, `free`, `down`, `long`), `total_um` or `um_per_um3`, `length_um`, `persistence_um`, `from_centrosome` (share), `basis` (shown to visitors) |
| `centrosome` | `position` from the cell's center, `length_nm`, `gap_nm`, `basis` |
| `bodies` | list of `kind`, `per_um3` or `count`, `radius_nm` (10th, 50th and 90th percentile) |
| `joints` | list of `kind` with `belt_nm` (distance from the top) or `count` and `radius_nm` |
| `dyads` | calcium stores: `gap_nm`, `area_nm2`, `half_thickness_nm`, `every_nm`, `channels`, `spacing_nm` |
| `pits` | `coated` and `caveola`, each with `per_um2` and sizes |
| `bundles`, `microvillus_core` | actin bundles: `filaments`, `spacing_nm` |
| `lamina`, `yarn`, `cage` | the type drawn along them, and for `yarn` one repeating block of filament |
| `cristae`, `region_cristae`, `region_mt` | folds of a mitochondrion; what the packed region holds |
| `wall` | lung only: tubulins of one turn of a microtubule, baked because the lung packs none itself |

`context.keep_clear` is a list of `[x, y, z, radius]` that no large structure enters. Types with `template` set to
`lamina` or `cytoskeleton`, or in the compartments `lysosome`, `endosome`, `peroxisome`, `joint`, `caveola`,
`coated_vesicle` and `dyad`, are placed by the viewer and have `placed: 0`.

Hand-built scenes keep theirs beside `views`:

- `strands`: filaments as `piece`, `type`, `step`, `turn`, `reach` and a `path`. The viewer sets one piece per step along the
  path when it comes close. With `out: true` the piece's +z points away from the cell's axis.
- `neurites` and `cargo`: wall paths with a radius per point, and `[x, y, z, radius]` of each sac carried along an axon.
- `coated`: the one synaptic vesicle still in its clathrin cage. It is also the last entry of `vesicles`.
- a view's `hide`: layers or compartments left out while that view is open.

Bacteria have `skeleton`: `core` (Mycoplasma: copies per locus, front, back, length) or `mreb` (Thermotoga: number of
filaments, total length, copies, step).

## backbone.json and backbone.bin (optional, next to scene.json)
Written by `scripts/build_backbones.py` for the Cartoon, Tube and Surface shapes. `backbone.json` is
`{version, stride, bytes, types}`; each entry of `types` maps a type id to
`[first residue, residue count, nm per step, share of beads matched]`. `backbone.bin` holds 10 bytes per residue,
little-endian: three int16 C-alpha coordinates in the type's local frame, three int8 for the carbonyl direction,
and one flag byte. Bits 0-1 are the fold (0 coil, 1 helix, 2 strand, 3 nucleic acid), bit 2 marks low
confidence, bit 3 the first residue after a chain break, and bits 4-6 the chain tone. The viewer reads one
type at a time with an HTTP Range request. A scene without these files keeps its beads.

The fold is worked out from the coordinates with a simplified hydrogen-bond rule, not copied from the PDB
header, so its ends can differ from other programs by a residue or two. Surface is an envelope around residue
beads. It shows overall form, not a solvent-accessible surface at atomic detail.

## context.platelet (optional)
`dense`, `canals`, `tubules`, `coil` and `drawn` describe the dense granules, the surface canals, the dense
tubular system and the microtubule coil of the platelet. Each canal has `open` (part of the network that reaches the
surface), `mouth` (starts at an opening), `flat` (how oval it is) and `path` rows of x, y, z and mean radius. A path may
start or end inside another canal: the viewer blends the two walls into one membrane, and does the same where a
mouth meets the cell surface. Each dense granule has `fill`, the core's share of its volume, and `core`, the core's offset. `drawn` holds the resulting totals. Compartments 11, 12
and 13 in the cell-scale shader are the canal, the dense granule and the coil.

## templates.dense (optional)
A library, like the Golgi. `core` lists the clump types that fill a dense granule core with their shares, placed
`spacing_nm` apart, `rim` is the chance of a loose clump outside the core, and `membrane` lists the proteins docked on
the granule membrane at `membrane_per_nm2`. The clumps have `kind: "small_molecule"`.

## viewer/scenes.json
`scenes` lists the cells. `"local": true` keeps one on the PC: `scripts/build_site.sh` leaves it out of the public
bundle. `roadmap` lists cells to build next, each with an `id`, `name`, `why` and an optional
`"status": "building"`. Visitors back a cell by its id, so an id must not change.
