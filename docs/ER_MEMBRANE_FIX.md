# ER membrane gaps fixed in viewer 4.19.1

Austin confirmed the fix in the local viewer on December 17, 2026.

The viewer builds curved ER sheets from overlapping patches. Each patch
keeps the lipids closest to its center. When estimating a neighbor’s center,
each patch used its own direction of curvature. That put the shared edge in
two different places, so both patches discarded the same strip of lipids.

In [viewer.js](../viewer/viewer.js), `streamFill` now uses each patch’s own
direction to calculate its center. Both sides agree on the boundary. The
nuclear envelope uses the same rule. A separate fix in `lipidPoints` turns
Golgi lipid tails inward on both faces of each sac.

Across the T cell, lung epithelium and fibroblast, the number of ER samples
more than 1.5 nm from a lipid head fell from 36,170 to zero before protein
carving. To repeat the check with the local viewer running, run
`python scripts/check_membrane_seams.py /tmp/seams`.
