# Scene packing review, December 13, 2026

The two frames per cell show the first Journey opening and a molecular close-up.
The camera targets match across each pair. In the lung close-up, follow the yellow
RNA through the teal ribosome. Look for the paired green and blue subunits in the
neuron and plant. The bacterial sample is a control. Its whole-cell layout stays
illustrative and its existing local cytosol repeat unit is unchanged.

| Scene | Opening | Detail | First frame, seconds | Detail, frames/s |
| --- | --- | --- | ---: | ---: |
| Lung | [Before](before/lung-opening.jpg) · [After](after/lung-opening.jpg) | [Before](before/lung-detail.jpg) · [After](after/lung-detail.jpg) | 4.70 → 4.70 | 0.120 → 0.112 |
| Neuron | [Before](before/neuron-opening.jpg) · [After](after/neuron-opening.jpg) | [Before](before/neuron-detail.jpg) · [After](after/neuron-detail.jpg) | 1.01 → 1.01 | 2.850 → 2.794 |
| Plant | [Before](before/plant-opening.jpg) · [After](after/plant-opening.jpg) | [Before](before/plant-detail.jpg) · [After](after/plant-detail.jpg) | 0.90 → 0.93 | 3.326 → 3.213 |
| E. coli | [Before](before/ecoli-opening.jpg) · [After](after/ecoli-opening.jpg) | [Before](before/ecoli-detail.jpg) · [After](after/ecoli-detail.jpg) | 1.22 → 1.23 | 2.154 → 2.142 |

Run `python3 scripts/check_refinement.py /tmp/review` against the local server.
Chromium 160 used SwiftShader, a 360 × 640 touch viewport, Low quality, realistic
materials and motion. Load includes the first completed draw. The detail rate
includes three draws with GPU readback after loading. Each directory includes
raw results. These are single local comparisons on a software renderer. Small
differences may be noise. They cannot predict sustained frame rates on a phone.
The lung close-up remains the most expensive, with 48,187 → 94,410 loaded
instances and 1,501,142 → 1,501,217 whole-cell context spheres.

Use `--journeys` after the output path to save each journey stop separately.
`check_animations.py` tests interpolation, recording and local render requests.
`check_scene_budgets.py` checks the delivered instance buffers and masses.
