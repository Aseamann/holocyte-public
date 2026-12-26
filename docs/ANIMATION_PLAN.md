# Processes: cells that do something

Austin asked for dynamic animations: machines that run, one protein followed around a cell, the central dogma, muscle
that moves. Until now the camera moved and molecules shook in place, but nothing in a cell did its job.

How to build one: the skill in [.claude/skills/holocyte-animation](../.claude/skills/holocyte-animation/SKILL.md).

## The list

Work down it when there is capacity. The order is by what each one teaches the next.

| # | Process | Cell | What moves | Needs first | Status |
| --- | --- | --- | --- | --- | --- |
| 1 | **The motor of a flagellum** | E. coli | Rotor, rod, hook and filament turn. Drive units turn against them like cogs | Done: the real motor in place of gold rings | Live since 5.4.0 |
| 2 | Cargo on a track | neuron, then every cell with tracks | A kinesin walks and pulls a vesicle. Dynein goes the other way | Nothing: tracks and motors are built | Next |
| 3 | A heartbeat | heart | Calcium leaves the store, filaments slide, the sarcomere shortens, the cell with it | A sliding pose for the sarcomere template and its painting | Next |
| 4 | ATP synthase | every cell with mitochondria | The ring and stalk turn, three sites open and close in step | Rotor and stator split into two models | Next |
| 5 | The central dogma, live | E. coli | RNA polymerase copies the gene while ribosomes read the message and chains grow | Growing chains: beads shown one after another | Later |
| 6 | A message crosses a synapse | neuron | Vesicles fuse, transmitter crosses, channels open | Two states of a vesicle | Later |
| 7 | The life of an insulin molecule | beta cell | One protein from gene to release: RNA, pore, ER, Golgi, crystal, track, release | 2 and 5, and a real nuclear pore | Later, the showpiece |
| 8 | A virus gets in | lung | Spike binds, the membranes join, the RNA comes out | Two states of the spike | Later |
| 9 | Follow any protein | all | The camera stays with one molecule that wanders at a measured rate | Diffusion rates by size and compartment | Later |

## What was measured, for the first one

| Quantity | Value | Source |
| --- | --- | --- |
| Motor speed in a swimming cell | 163 ± 43 turns per second | Darnton et al. 2007, doi 10.1128/JB.01501-06, Table 1 |
| Bundle against the water | 130 ± 40 per second, counterclockwise seen from behind the cell | same |
| Cell body | 24 ± 12 per second, the other way | same |
| Swimming speed | 25 ± 8 µm per second (29 ± 6 in their second set) | same |
| Filament while turning | left-handed, pitch 2.22 ± 0.20 µm, diameter 0.39 ± 0.05 µm, length 7.1 ± 1.8 µm | same, Table 3 |
| Whole motor with rod and hook, in the state that drives swimming | PDB 8WO5, *Salmonella* | Tan et al. 2024, doi 10.1038/s41422-024-01017-z |
| Drive unit: five MotA around two MotB. MotA turns | PDB 8UCS (*Clostridium sporogenes*, with FliG) | Johnson et al. 2024, doi 10.1038/s41564-024-01630-z; Santiveri et al. 2020, doi 10.1016/j.cell.2020.08.016 |
| Drive units around one motor | about 11, counted in *E. coli* | Leake et al. 2006, doi 10.1038/nature05135 |
| Hook length | about 55 nm, *Salmonella* | Kinoshita et al. 2020, doi 10.1038/s41598-020-57782-5 |
| Drive units sit outside the C ring for counterclockwise, inside for clockwise | | Johnson et al. 2024 |

Two species stand in for *E. coli* here, and the page has to say so.

The flagella drawn before were right-handed and about a quarter of the real length. `holocyte/flagellum.py` corrects both.

## The engine

The scene lists what turns (`process` in `scene.json`): the molecule type, the line each copy turns about, and its ratio to the
motor. `poseProcess` in the viewer works out every pose from the time and sends them to the graphics card, about 3,500 pieces in
one go. `PROCESS` in the viewer holds the steps, captions, views and names. The next process that turns or slides needs no new
engine, only a new list and, for sliding, a second kind of pose. Watched by `scripts/check_process.py`.

On the PC's graphics card the first one runs at 60 frames a second at every step. It has not been tried on a real phone.
