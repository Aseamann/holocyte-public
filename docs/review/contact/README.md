# CD8 T cell · Viewer 4.15.1

The [end of Through the cell surface](ribosome.jpg) shows an intact ribosome
after a direct jump from the infected target. The viewer keeps its center
behind the cut, even when one subunit extends beyond it. To see an intentional
flat slice, turn off **Whole molecules**.

The [paired section](pair.jpg) and [infected target](target.jpg) use the same
contact site. The teal model comes from [human 26S proteasome 5GJR](https://www.rcsb.org/structure/5GJR).
The adjacent gold traces illustrate a protein and shorter pieces. Their shapes,
locations and spacing are drawn. The opposing cytoplasm borrows a CD8 protein
sample. Its nucleus and other organelles are illustrative.

[Class I antigen presentation](https://www.ncbi.nlm.nih.gov/books/NBK459467/)
involves peptide loading in the ER. The image combines a local example of
protein breakdown with a separate receptor contact at the membrane. The
[7PHR structure](https://www.rcsb.org/structure/7PHR) contains a tumor-associated
peptide. The image does not establish the identity of a viral peptide.

## Reproduce the review

With the local viewer on port 8765 and Playwright Chromium available, run
`python3 scripts/check_contact_visibility.py /tmp/holocyte-contact` and
`python3 scripts/check_scene_review.py /tmp/holocyte-review tcell`.
The first check uses a fixed lipid density to exercise both modes of a single
cached buffer. It checks GPU draw counts, visible object IDs, and the nearest
ribosome in the residue draw list. The second uses automatic lipid density.
The screenshots here use Chromium WebGL2 with software rendering. The
ribosome frame comes from the packaged public edition at 520 × 340. The pair
and target use the PC viewer at 390 × 740 and 1100 × 680.
