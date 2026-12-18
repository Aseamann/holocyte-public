# ER membrane lines: everything tried

**Historical log for 4.19.0.** The [4.19.1 local fix and measurements](ER_MEMBRANE_GAPS.md)
supersede the interpretation below. The ER button uses curved sheet patches.
Their shared edges were missing heads even though both leaflets rendered elsewhere.

A readout of each attempt on the "lines of missing lipids" in ER and Golgi membranes, with what was
measured and how it turned out. The current state and the plan live in
[ER_MEMBRANE_GAPS.md](ER_MEMBRANE_GAPS.md); this file is the record of the dead ends, so nobody
repeats them.

Nothing below is in the tree. Every experiment was reverted. The shipped build is viewer 4.19.0.

**Reported by Austin:** at high quality, ER and Golgi membranes show gaps of missing membrane in a
line. Seen in the lung cell and in the T cell, on the PC build.

## Earlier interpretation

The inner leaflet is **drawn**, in comparable quantity to the outer one, and renders about 40
percent dimmer. That is what reads as absent membrane. The remaining question is how much of that
dimming is correct for a far-facing leaflet.

## Attempts, in order

| # | Hypothesis | What was done | Result | Verdict |
| --- | --- | --- | --- | --- |
| 1 | Golgi fenestration rule removes membrane on a lattice | Read the `disc` branch of `lipidPoints` | The rule is real, but the ER is `shape: 'cylinder'` and never reaches that code | Wrong for the ER. Still untested for the Golgi |
| 2 | The lipid carve removes too much | Commented out `if (carved(...)) return;` in `push()`, same pinned camera | Lipid heads 139.8k to 156.9k. Leaflet rows looked more continuous in the lung | Looked right, was wrong. See 6 |
| 3 | The carve tolerance is too generous | Changed pad 0.16 to 0.0 | 139.8k to 144.1k heads, a quarter of what the carve removes. Render barely changed | Rejected. Would also let lipids intersect proteins |
| 4 | The carve covers whole molecules, not the part in the bilayer | Measured carve radius against membrane footprint per type | 71 of 111 types, 1,479 of 2,177 instances, carve wider than 1.5x their footprint. One carves a 10.7 nm disc with a footprint of 0 | **Real finding, separate issue.** Not the cause of the lines |
| 5 | Hidden molecules carve lipids and leave empty holes | Read `carveTypes` before implementing | Only types with a membrane footprint are eligible, so hidden cytosolic proteins never carved | Abandoned before coding |
| 6 | (test of 2) | Austin checked the carve-disabled render | **The lines are still present with the carve fully disabled** | Carve eliminated |
| 7 | Compare renders pixel by pixel to isolate the carve | Diffed two frames at a pinned camera | 73 percent of pixels differed. Skipping a lipid advances the shared random sequence, so every later lipid's colour and jitter changes | Method invalid here |
| 8 | Render with lipids off to see what fills the gap | `S.lipids = false`, same camera | Confounded: removing the membrane reveals everything behind it, not just what is embedded in it | Method invalid |
| 9 | The leaflet-normal blend shades the far leaflet black | Flipped the leaflet normal toward the eye at line 665 | Crop got **darker**: mean luminance 84.0 to 71.9, dark pixels 35.9 to 44.2 percent | Rejected |
| 10 | (same) | Disabled the blend entirely, lung ER view | Brighter: mean 84.0 to 87.2, dark 35.9 to 29.5 percent | Looked confirmed. Did not hold up, see 12 |
| 11 | (same) | Weighted the blend by `max(0, dot(sn, toEye))`, T cell ER view | Crop slightly **worse**: dark 14.2 to 16.8 percent | Rejected |
| 12 | (same) | Disabled the blend entirely, T cell ER view | Also worse: dark 14.2 to 16.8 percent, the opposite of the lung result | Blend eliminated as the main cause |
| 13 | Ambient occlusion darkens the enclosed inner leaflet | Rendered `?debug=ao` on the same view | AO map mean 216 of 255, zero fully occluded pixels | Eliminated |
| 14 | The generator only makes one leaflet for cylinders | Called `lipidPoints` directly on a test cylinder via `window.cellviewer._dbg` | 18,228 outer heads and 15,582 inner, the ratio expected from radii 27 and 23 | Generator is fine |
| 15 | Find where the inner leaflet actually goes | Tagged each head by `sign(dot(p - centre, n))` in `lipidPoints`, coloured outer cyan and inner magenta in `VS_LIPID2` | Outer 179,531 px at mean luminance 134.4. Inner 111,268 px at 77.9 | **The inner leaflet is drawn and dim, not missing** |

## Measurement mistakes made along the way

Worth reading before trusting any number in a future attempt.

**A bad colour threshold invented a missing leaflet.** The first count of the tagged inner leaflet
used `R > 120 and B > 120` and reported 1.19 percent of pixels, which became a claim that 88
percent of inner heads never reached the screen. The leaflet renders dark aubergine, not bright
magenta, so the threshold excluded exactly the pixels being counted. The true figure is 111,268
pixels. Classify by hue ratios, not by a brightness threshold on the channels you expect.

**Aggregate darkness over a crop is a poor instrument.** Crops contain other molecules whose
brightness moves for unrelated reasons. Attempts 10 and 12 disagreed with each other partly for
this reason. Measure the tagged pixels themselves.

**Two renders of this scene are not comparable pixel by pixel.** See attempt 7.

**One scene is not enough to confirm a rendering cause.** Attempt 10 was called confirmed on the
lung alone and was contradicted by the T cell. Check at least two scenes before believing a result.

## Related experiments, also reverted

These were on the virion LOD rather than the membrane, and are recorded here because they are the
same class of change and were measured the same way.

| Hypothesis | What was done | Result | Verdict |
| --- | --- | --- | --- |
| Hero types collapse to proxy balls | Exempted large, few-instance illustration types from the LOD cutoff | Stats identical before and after: `detail 43.5k mol, 1.62M spheres`. The types were already inside the cutoff | No-op, reverted |
| Sub-pixel spheres vanish at distance | Added a minimum pixel radius in `emit()` | No visible change. The shader culls these spheres before projection: `lodWeight` shrinks the radius toward zero past `uLodD * 0.7` and `if (r < 0.02) cull()` fires first, so a floor inside `emit` never runs | Reverted. Any screen-size fix must act on `lodWeight` |

The virion problem was then fixed properly by rebuilding the fusing envelope as a real `membranes`
entry, and the spike-to-sphere problem by raising the illustration sphere budget. Both shipped in
4.19.0 and lung scene 1.11.
