# Line-shaped gaps in ER and Golgi membranes

## Local fix in viewer 4.19.1 · 2026-12-17

The ER button lands on a curved sheet assembled from overlapping plane patches.
The cylinder test in the earlier investigation exercised a different path. The
worker moved each neighbor along the current patch's radial direction, so the
two sides of a boundary disagreed about the location of their shared edge.
Both discarded the strip between those edges. Both now use the actual center
of each patch at the sheet depth. The nuclear envelope uses its own surface
normals in the same calculation.

The Golgi had a separate error. The sign of the face offset reversed both
leaflet normals on one face. The offset now sets position only. Tails on both
faces point into their own bilayer. In a flat test disc at −11 nm, 974 of 974
heads had reversed normals before the fix and zero did afterward. The +11 nm
control had zero in both versions. Lighting, protein carving, nuclear pores
and intentional openings near the Golgi rim are unchanged.

Run `python scripts/check_membrane_seams.py /tmp/seams` with the local PC viewer
running. Replaying the captured worker patches in stable center order gave the
following maximum distances to the nearest ER lipid head, in nm. Each row
covers both leaflets of both walls on a 131 × 131 grid at 1 nm intervals.

| ER button | 4.19.0 | 4.19.1 | Samples over 1.5 nm before | After |
| --- | ---: | ---: | ---: | ---: |
| CD8 T cell | 12.99 | 0.86 | 13,506 | 0 |
| Lung epithelium | 11.75 | 0.89 | 10,880 | 0 |
| Fibroblast | 13.14 | 1.30 | 11,784 | 0 |

The probe runs at full lipid density before carving to isolate sheet geometry.
The High quality screenshots and off-center picks use ordinary rendering with
carving enabled. The earlier observations about brightness and protein footprints
remain useful for separate investigations.

## Archived investigation for 4.19.0

The original plan and preliminary conclusions below predate the patch tests.

Every attempt so far, with what was measured and how it turned out, is in
[ER_MEMBRANE_LOG.md](ER_MEMBRANE_LOG.md). Read it before trying anything: several
plausible fixes have already been measured and rejected.

Austin sees stretches of missing membrane, in lines, when rendering at high quality. Mostly on the
ER in the lung cell, and he believes elsewhere too.

Work through this in order. Each step is a test with a stated expected result, so it either
confirms a cause or eliminates it. Do not change shipped behaviour before a test confirms the
cause: three plausible-sounding fixes have already been measured as no-ops or near-no-ops.

### Initial hypothesis

**The lipid carve is involved.** Commenting out the last line of `push()` in `lipidPoints`,
`if (carved(p[0], p[1], p[2], 0.16)) return;`, makes the leaflet rows continuous along the tubule.
Same camera, lung ER compartment view, high quality:

| carve setting | lipid heads |
| --- | --- |
| pad 0.16 (shipped) | 139.8k |
| pad 0.0 | 144.1k |
| disabled | 156.9k |

**Ruled out.**

- *The Golgi fenestration rule* (`Math.sin(u*0.05)*Math.sin(v*0.05) > 0.6` in the `disc` branch).
  The ER is `shape: 'cylinder'`; it never reaches that code. Still a candidate for the Golgi alone.
- *The carve tolerance.* The pad is a quarter of what the carve removes and the render barely
  changes. Dropping it to zero also lets lipids intersect the proteins beside them.
- *Hidden molecules carving.* `carveTypes` only admits types with a membrane footprint, so hidden
  cytosolic proteins never carved; in the ER view the ER's own membrane proteins are visible.

**Facts the next step should build on.**

- The carve spheres are the molecule's own coarse shape spheres at their real positions
  (`membraneSpheres`), so the carve follows the drawn geometry rather than approximating it.
- `s.mem2.carve` is built once (`if (!s.mem2.carve)`) and never invalidated.
- It is built from `const B = s.base || s`. `s.base` is captured at the first `setInstances` and
  holds the base region only, so **streamed tiles never carve**.

### Earlier interpretation after leaflet tagging (2026-12-17)

**The inner leaflet is not missing. It is drawn, and it renders about 40 percent dimmer than the
outer leaflet.** That is what reads as a line of absent membrane.

Method: tag each lipid head with the leaflet it belongs to, by the sign of
`dot(p - membraneCentre, n)` inside `lipidPoints`, then colour the outer leaflet cyan and the inner
magenta in `VS_LIPID2`. Rendered the T cell ER view at a pinned camera
(target 2752,-4633,0 dist 137, clip on, high quality).

| | pixels on screen | mean luminance |
| --- | --- | --- |
| outer leaflet | 179,531 | 134.4 |
| inner leaflet | 111,268 | 77.9 |

The generator is not at fault either: calling `lipidPoints` on a test cylinder gives 18,228 outer
heads and 15,582 inner, the ratio expected from radii 27 and 23.

### Ruled out, each by experiment

- **The lipid carve.** The lines persist with it disabled. (Austin observed this first.)
- **Ambient occlusion.** `?debug=ao` on the same view gives a bright map, mean 216 of 255, with no
  fully occluded pixels. AO is not darkening the inner leaflet.
- **The leaflet-normal blend at line 665.** Disabling it moves the inner leaflet from 77.9 to 83.9
  and the outer from 134.4 down to 127.4. It contributes a few luminance points, nowhere near the
  gap, and it is not worth changing on its own.
- **The Golgi fenestration rule.** Wrong shape branch; the ER is a cylinder. Still untested for the
  Golgi itself.

### What is left

The brightness gap comes from direct lighting in `FS_SPHERE`: a fixed light direction
`L = normalize(vec3(-0.45, 0.62, 0.64))` with a wrap term. The two leaflets face opposite ways, and
the inner one is seen through the gaps between outer heads and their tails, so more of its visible
area is the dim rim of each bead rather than a lit face.

Open question before changing anything: **how much of the gap is correct?** A bilayer seen from
outside should show the near leaflet lit and the far one dimmer. The bug, if there is one, is that
the ratio is severe enough to read as absence rather than depth. Worth deciding with Austin whether
the target is a brighter far leaflet or a different cue entirely.

### Method notes for whoever continues

- **Do not pixel-diff two renders.** Skipping a lipid advances the shared random sequence, so 73
  percent of pixels differ between runs.
- **Classify by hue, not by threshold on both channels.** An early count of the magenta leaflet used
  `R > 120 and B > 120` and reported 1.19 percent, because the leaflet is dark aubergine rather than
  bright magenta. It is actually 111,268 pixels. The wrong threshold invented a missing leaflet.
- **Measure the tagged pixels, not a crop.** Aggregate darkness over a crop containing other
  molecules moved the wrong way twice and sent this investigation down a blind alley.
