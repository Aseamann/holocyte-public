# Bringing the newer scenes onto the pipeline

For Codex. This is not a rewrite. The lung, neuron, plant and E. coli scenes are further along than a
first glance suggests, and the work in them should be kept. What follows closes a specific gap, in
order, so the scenes improve step by step and stay shippable the whole way.

## What is already right

Of the types in each new scene, about 95 percent already carry a real structure:

| Scene | Types | Real structures (AlphaFold DB or PDB) | Schematic |
| --- | --- | --- | --- |
| lung | 705 | 668 | 32 |
| neuron | 530 | 498 | 32 |
| plant | 419 | 389 | 30 |
| E. coli | 262 | 235 | 27 |

That is the hard part and it is done. The roughly 30 schematic objects per scene are mostly membranes,
envelopes, cilia and walls, which the original cells generate procedurally too. Keep them.

The authored composition is also worth keeping. The receptor contacts, the synapse geometry, the
landmark framing that the journeys fly through: that was judgment, it reads well, and it should
survive this work as constraints the packer respects, not as casualties of it.

## What is missing

Three things, and they are the same three in every scene.

**1. There is no abundance.** Every type has `copies: 0` and no `abundance` block. The numbers of each
molecule were chosen rather than derived. In the pipeline cells, counts come from a compartment's
protein density times its volume, divided across types by their measured share (PaxDb ppm). That is
the project's central claim and these scenes do not make it yet.

**2. `compartment` holds the wrong kind of value.** Samples read `"compartment": "Binding complex"`
and `"compartment": "AMPA receptor"`: the molecule's own name, or a display grouping, where the
pipeline expects a cell compartment id such as `cytosol`, `plasma_membrane`, `mito_matrix`. Because of
this the density budgets, the Compartments panel, the colour-by-compartment mode and pathway grouping
all have nothing to work with.

**3. The scenes are sparse.** 8,551 instances across 705 types in lung, 911 across 530 in neuron,
against 272,709 across 1,626 in the T cell. Roughly 12 molecules per type where the measured cells
carry 170. Crowding is most of what makes a cell look like a cell, and it is also most of what makes
the pictures honest.

## The order of work

Do the lung scene first. It already has a `region` box, two membranes and templates for nucleus,
cytosol, mitochondria, surface and Golgi, so it is closest to a pipeline region scene. Then neuron and
plant. Leave E. coli until last: it is a `plate: true` whole-cell layout spanning 3.7 um with no
region box, which is a different paradigm and needs a decision before it needs code.

Each step below is shippable on its own. Do not start the next until the previous is checked in.

### Step 1. Give every type a real compartment

Add a `compartment` id from the vocabulary the pipeline already uses, and move the current display
label to a separate field (`group` or `display_group`) so the journeys and Featured Views keep working.

Map with `location_to_compartment` in `holocyte/human.py` where a UniProt accession is known, which it
is for every AlphaFold-derived type. Only hand-assign where that fails, and record why.

**Done when** `scripts/check_scene_review.py` reports no type whose `compartment` is absent from the
scene's `compartments` list, the Compartments panel lists real compartments for all four scenes, and
colour-by-compartment produces a sensible picture rather than noise.

### Step 2. Attach measured abundance

Three of the four scenes already cite the right dataset in `sources`:

- neuron: `9606-CEREBRAL_CORTEX-integrated.txt`
- plant: `3702-LEAF-integrated.txt` (Arabidopsis)
- E. coli: `511145-WHOLE_ORGANISM-integrated.txt`
- lung: cites none yet. Use `9606-Adult_Lung_Kim_2014_SEQUEST.txt` or `9606-LUNG-integrated.txt`.

Attach `abundance: {ppm, ppm_in_compartment, source, method, confidence}` to every type that resolves,
exactly as `holocyte/human.py` does. Where a type does not resolve (a complex, a schematic object, a
virus protein with no host proteomics), say so in `provenance` rather than inventing a number.

The red cell shows the fallback when no dataset fits: published copies per cell in the config, under
`[[proteins]]`, each with its own `source` and `confidence`. Use that for anything the proteomics
cannot cover, and mark the values for checking as `config/human_rbc.toml` does.

**Done when** every scene reports what share of its types carry measured abundance, and that share is
printed in the build log and recorded in `fidelity`.

### Step 3. Derive the counts

Replace chosen counts with derived ones. Reuse the budget code in
`holocyte/scene_region.py`: for a volume compartment, `density_g_per_l * volume / mean_mass`, split
across types by abundance share; for a membrane, the area fraction divided by each protein's footprint.

Put the densities in a `config/<scene>.toml` so they are visible and arguable, not buried in a script.
Start from the values the existing cells use and say in a comment where each came from.

**Done when** each scene has a config, the build log prints the volume or area and the resulting count
per compartment the way the human cells do, and the totals land within a factor of two of the
equivalent compartment in a pipeline cell.

### Step 4. Pack to that density, keeping the composition

Use `pack_region` and `relax_fill` in `holocyte/region.py`. The landmarks that journeys depend on must
be pinned first and treated as fixed obstacles, the way filaments and membrane proteins already are,
so the packer fills around them instead of displacing them.

Expect the instance counts to rise by ten to thirty times. Watch the budgets: the public build is
already 132 MB, and the viewer's cell-scale blob budget sits near a million. Check load time and frame
rate on a phone layout before and after.

**Done when** each scene is packed to its derived density, every journey still frames its landmark,
and the before and after screenshots are attached to the tracker entry.

### Step 5. Keep the scaffolding, and label it

The schematic membranes, walls and cilia stay. Make sure each carries provenance saying what it stands
for and what it is based on, and that it is counted as illustrative in the `fidelity` block described
in `docs/PUBLIC_LAUNCH.md` section A. A scene that reaches measured abundance everywhere except its
procedural membranes is in exactly the same position as the T cell, which is the standard to hit.

### E. coli, last

Decide before coding: either give it a region box at the cell envelope and convert it like the others,
or keep it as a whole-cell plate and label it an illustration for good. Both are defensible. A 3.7 um
bacterium cannot be packed at measured density in a browser, so the honest options are a region at
molecular detail or a cell-scale overview, not both at once.

## Checks that apply throughout

- Never raise a count without a source for it. A number with no provenance is worse than a smaller
  honest one.
- Rebuild the four pipeline cells after touching anything in `holocyte/`, and compare molecule counts
  with the previous build. A change there is a regression unless it was intended.
- Record in the handoff, per scene, the share of types with a real structure, the share with measured
  abundance, and what remains illustrative. Those three numbers are the progress measure.

---

# Round two: give the plate scenes scale

Austin reports that the plant scene and the others have no density when zoomed out, that the refined
compartments do not behave like the intracellular compartments of the measured cells, and that they
cannot be zoomed in and out of the way those cells can. All three are the same root cause, and it is
a structural one rather than a tuning problem.

## The cause

| Scene | `region` box | `context` block | `plate` | Cell-scale blobs when loaded |
| --- | --- | --- | --- | ---: |
| T cell, fibroblast, red cell, Mycoplasma | yes | yes | no | hundreds of thousands |
| lung | yes | yes | no | 1,501,217 |
| neuron | no | **none** | yes | **none** |
| plant | no | **none** | yes | **none** |
| E. coli | no | **none** | yes | **none** |

The lung scene was converted and now behaves like a measured cell. The other three are still `plate`
layouts: a single flat composition with no cell envelope and no molecular region.

Everything multi-scale in the viewer keys off `scene.ctx`, which is built from the `context` block.
With no context there is nothing to draw at cell scale, so the view is empty when pulled back; `molScale`
stays pinned at 1 no matter the distance (measured: plant reports `molScale 1` at 60 um, where lung
reports 0 at 31 um), so the fade between scales never happens; and the compartment buttons have no
geometry to fly to, which is why they do not feel like the compartments of the real cells.

So the work in round one was not wasted. Those scenes now have real compartments, measured abundance
and derived counts. What they lack is the frame those numbers live in.

## What to do

For neuron, plant and E. coli, in that order. This is the same conversion the lung scene already went
through, so use `viewer/lung/scene.json` and `scripts/build_lung.py` as the worked example.

### 1. Give each scene a cell envelope

Add a `[context]` block to the scene's TOML and emit it with `context_spec` in
`holocyte/scene_region.py`, the same function the measured cells use. It needs the cell's radii, its
shape, the nucleus if it has one, and counts for the organelles that should appear at cell scale.

Each scene needs its own answer to "what is the cell here":

- **neuron**: the presynaptic bouton is the subject, but the thing a viewer pulls back to see is the
  terminal with its target. Model the bouton as the cell, keep the postsynaptic side as context
  geometry. A synapse is not a free-floating cell, so the envelope is a judgment: write it down.
- **plant**: the cell is well defined. The wall, the vacuole and the chloroplasts are what should
  appear at cell scale, and the vacuole dominating the volume is most of what makes a plant cell
  recognisable from far away.
- **E. coli**: this forces the decision left open in round one. To zoom, it needs a region box and a
  context envelope. Either convert it like the others, or accept that it stays a flat illustration
  with no zoom and label it so. Do not leave it half converted.

### 2. Give each scene a region box

Pick the volume that holds the molecular detail, as `region.box`, and place it where the scene's
subject is: the cleft for the neuron, a slab crossing the wall and the cytoplasm for the plant, the
envelope for E. coli. The streaming templates added in round one already hold the measured material;
they need a box and a cell surface to be streamed against.

### 3. Check the scales meet

The seam between scales is where this will look wrong first, and the measured cells took several
passes to get right. For each converted scene, check:

- Pulled fully back, the cell reads as a cell, not as scattered molecules.
- Flying in, the cell-scale painting gives way to molecules with no hard edge and no gap.
- The region box is never visible as a box.
- Each compartment button flies somewhere that looks like that compartment.
- Pulling back out returns to the cell-scale view without a jump.

`.claude/skills/holocyte-viewer/SKILL.md` describes how that transition works and the traps in it.

### 4. Watch the budget

The lung scene builds 1,501,217 cell-scale blobs, above the roughly one million the viewer is tuned
for and the reason it needed a mobile memory fix. Budget the other three from the start: spacing from
an area or volume target, not a fixed step. Check load time and frame rate on a phone layout before
calling a scene done.

## Also outstanding from round one

- **Converge the duplicate code.** Round one added `scripts/refine_scenes.py`, `scene_budgets.py` and
  `pack_refined.py` rather than reusing the budget and packing code in `holocyte/`. Keeping
  `holocyte/` untouched did protect the measured cells from regression, which was the right instinct,
  but there are now two implementations of budget, count and pack that will drift. Fold the new
  scripts into `holocyte/` behind the same entry points, then rebuild all eight scenes and confirm
  the four measured cells are byte-identical or explain any difference.
- **Plant coverage.** 205 of 419 types matched to PaxDb, against 92 percent or better elsewhere, with
  human organelle proxies standing in. Either raise it with a better Arabidopsis dataset, or state
  plainly in `fidelity` that plant is the least measured of the four.
- **Rebuildability.** Section A4 of `docs/PUBLIC_LAUNCH.md` is still open: the four newer scenes
  cannot be rebuilt through `build_manifest.py` and `build_scene.py` the way the measured cells can.

## Definition of done

For each of neuron, plant and E. coli: a `context` block, a `region` box, a non-zero cell-scale blob
count on load, `molScale` falling to 0 when pulled back and reaching 1 on approach, the five checks in
step 3 passing, and before and after screenshots at three distances attached to the tracker entry.
If E. coli is kept as a flat illustration instead, say so in `fidelity` and in the scene name.
