# Whole cell to molecules · December 13, 2026

Local PC viewer 4.15.0 compared with the same three cameras in 532ebc9.
The distance is from the camera to its target. The first image is Split cell and
the next two approach the same site. Each pair uses an 800 × 510 viewport,
Chromium WebGL2, Low quality, Realistic style, surroundings on and motion off.
Select any image to enlarge it.

All three now have a context and a molecular region. The previous viewer had
zero generated context samples and held molecular scale at 1. The new viewer
opens at 0, then measures 0 → 0.5 → 1 → 0.5 → 0 over the round trip.
The overview and midpoint return to the same number of non-background ID pixels.
Each near frame contains visible detailed structures. The two sampling columns
are visual spheres. Streamed instances count a local render sample.

| Scene and raw result | Context on load | Fixed illustration | Combined | Streamed near | Buttons |
| --- | ---: | ---: | ---: | ---: | ---: |
| [Neuron](after/neuron-scale.json) | 110,682 | 584,065 | 694,747 | 4,023 | 16 |
| [Plant](after/plant-scale.json) | 233,535 | 460,407 | 693,942 | 3,727 | 16 |
| [E. coli](after/ecoli-scale.json) | 120,459 | 217,740 | 338,199 | 5,953 | 9 |

## What to look for

- The neuron keeps both somata and their connected processes. The two facing
  membranes meet across the cleft. Vesicle and branch placements are schematic.
- The plant section shows the large central vacuole and peripheral organelles.
  On approach the foreground clears to expose the cytosolic face of the rosettes.
  The fibers and human organelle proxies are illustrative. Plant has the lowest
  measured abundance coverage of the four newer scenes, 205 of 419 types.
- The bacterial envelope stays closed at overview scale. The local bilayer,
  adjacent proteins and OmpF resolve together. The cell shape, chromosome path
  and motor are illustrative. The flagellar core uses anchored 8CXM outside the cell.

The camera strips sample the actual flight at 12 points, with viewport 430 × 284.
The buttons were also checked individually. The [off-center click review](after/clicks.jpg)
includes a CD8 reference. These checks cover the silhouette, the transition from
paint to molecules, visible rectangular edges, compartment identity and the return trip.

## Phone layout

| Scene | Before, load / detail | After, load / detail |
| --- | --- | --- |
| Neuron | [1.05 s / 2.75 fps](before/neuron.json) | [2.25 s / 2.58 fps](after/neuron.json) |
| Plant | [1.08 s / 3.21 fps](before/plant.json) | [2.29 s / 2.87 fps](after/plant.json) |
| E. coli | [1.25 s / 2.16 fps](before/ecoli.json) | [2.00 s / 2.00 fps](after/ecoli.json) |

360 × 640, DPR 1, Chromium SwiftShader, Low. Each timing is one load followed
by three synchronized redraws of the same local cytosol view. These are short
software-renderer measurements. Physical iPhone memory limits and sustained
hardware frame rates remain untested.

## Neuron · synaptic cleft

| Distance | Before | After |
| --- | --- | --- |
| 128,520 nm | ![Neuron before far](before/neuron-far.jpg) | ![Neuron after far](after/neuron-far.jpg) |
| 3,200 nm | ![Neuron before mid](before/neuron-mid.jpg) | ![Neuron after mid](after/neuron-mid.jpg) |
| 188 nm | ![Neuron before near](before/neuron-near.jpg) | ![Neuron after near](after/neuron-near.jpg) |

[Camera flight](flight/neuron-flight.jpg) · [Compartment buttons and CD8 reference](after/neuron-compartments.jpg) · [Molecular region button](after/neuron-region.jpg) · [Midpoint on retreat](after/neuron-retreat.jpg) · [Return](after/neuron-return.jpg)

## Plant · cellulose synthase rosette

| Distance | Before | After |
| --- | --- | --- |
| 43,000 nm | ![Plant before far](before/plant-far.jpg) | ![Plant after far](after/plant-far.jpg) |
| 3,200 nm | ![Plant before mid](before/plant-mid.jpg) | ![Plant after mid](after/plant-mid.jpg) |
| 109 nm | ![Plant before near](before/plant-near.jpg) | ![Plant after near](after/plant-near.jpg) |

[Camera flight](flight/plant-flight.jpg) · [Compartment buttons and CD8 reference](after/plant-compartments.jpg) · [Molecular region button](after/plant-region.jpg) · [Midpoint on retreat](after/plant-retreat.jpg) · [Return](after/plant-return.jpg)

## E. coli · outer membrane pore

| Distance | Before | After |
| --- | --- | --- |
| 3,952 nm | ![E. coli before far](before/ecoli-far.jpg) | ![E. coli after far](after/ecoli-far.jpg) |
| 1,350 nm | ![E. coli before mid](before/ecoli-mid.jpg) | ![E. coli after mid](after/ecoli-mid.jpg) |
| 23 nm | ![E. coli before near](before/ecoli-near.jpg) | ![E. coli after near](after/ecoli-near.jpg) |

[Camera flight](flight/ecoli-flight.jpg) · [Compartment buttons and CD8 reference](after/ecoli-compartments.jpg) · [Molecular region button](after/ecoli-region.jpg) · [Midpoint on retreat](after/ecoli-retreat.jpg) · [Return](after/ecoli-return.jpg)
