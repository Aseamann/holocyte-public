# Holocyte viewer tracker · December 14, 2026

[GitHub issue 1](https://github.com/Aseamann/holocyte/issues/1) tracks this batch. Local viewer 4.15.1. The [password-gated site](https://holocyte.austinseamann.com/) runs 4.15.1. Claude Sheet revision 39 is the last available snapshot. Numbers refer to that sheet. New items need rows on the next sync.

## December 14 · Public and local 4.15.1 · Whole ribosomes and the CD8 synapse

- [x] 50, 57, 79, 81, proposed plant row · Published `f0b0a1f` to the existing gated home server. This includes all three multiscale conversions from 4.15.0. Verified the public health check and password prompt. The static files in the running container match the local release.
- [x] 13, 15, 17, 60 · Keep ribosomes intact in whole-molecule sections, including PC render geometry. Use the same close-up and detail radius for the ribosome stops and single shots. Manual slicing remains available.
- [x] 13, 54, 61 · Only paired views and explicit synapse surroundings show the opposing membrane, target proteins and peptide–MHC. Through the cell surface returns to the prior surroundings. Verified rendered object IDs and both lipid draw ranges in the packaged viewer.
- [x] 40, 64 · Refine the cutaway target and replace four repeated helices with a local protein-processing illustration using [5GJR](https://www.rcsb.org/structure/5GJR). The fragment geometry and target mixture are schematic. The [7PHR](https://www.rcsb.org/structure/7PHR) contact shows a tumor-associated peptide.
- [ ] Physical phone and dedicated GPU review remain open. The PC renderer still omits the browser-added synapse protein overlays.

## December 13 · Local 4.15.0 · Whole cells to molecular detail

- [x] 8, 13, 57, 64, 79, 81, proposed plant row · Give all three scenes a context and region. Both neurons stay connected. The plant wall surrounds a large vacuole and five chloroplasts. E. coli is fully multiscale, with the region across both membranes at OmpF. The zoom ramp measures 0 → 0.5 → 1 → 0.5 → 0 on all three.
- [x] 59, 67 · Review all 41 compartment destinations, off-center clicks, the surface-to-molecule transition, box edges, silhouette and return. Protect nucleoli, grana and DNA from coarse fill. Fixed geometry plus generated samples remain under 700,000 per scene.
- [x] 8, 28 · Rebuild all eight from the common commands. The four authored packs matched byte for byte. The older CD8 and fibroblast rebuild differences also occur at 532ebc9. All shipped measured files and counts remain unchanged.
- [ ] Verify on physical phones and a dedicated GPU. In a 360 × 640 SwiftShader test the extra overview density increased loading time. Plant has the lowest abundance coverage at 205/419 types. Its human proxies and the drawn anatomy in all three scenes remain illustrative.

[Review the flights, compartments and phone timings](https://github.com/Aseamann/holocyte/tree/27b875dcf727777e729eca0c8cbd48272b5268a2). The linked images below use matched camera poses.

| Scene | Context blobs | Far | Midpoint | Near |
| --- | ---: | --- | --- | --- |
| Neuron | 110,682 | [Before](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/before/neuron-far.jpg) · [After](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/after/neuron-far.jpg) | [Before](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/before/neuron-mid.jpg) · [After](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/after/neuron-mid.jpg) | [Before](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/before/neuron-near.jpg) · [After](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/after/neuron-near.jpg) |
| Plant | 233,535 | [Before](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/before/plant-far.jpg) · [After](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/after/plant-far.jpg) | [Before](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/before/plant-mid.jpg) · [After](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/after/plant-mid.jpg) | [Before](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/before/plant-near.jpg) · [After](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/after/plant-near.jpg) |
| E. coli | 120,459 | [Before](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/before/ecoli-far.jpg) · [After](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/after/ecoli-far.jpg) | [Before](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/before/ecoli-mid.jpg) · [After](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/after/ecoli-mid.jpg) | [Before](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/before/ecoli-near.jpg) · [After](https://github.com/Aseamann/holocyte/blob/27b875dcf727777e729eca0c8cbd48272b5268a2/after/ecoli-near.jpg) |

## December 13 · Local 4.14.2 · Render on PC framing

- [x] 13, 17, 56, 58 · **Render this view** and **Render MP4 on PC** close the panel before capturing the scene. Both send a centered camera. Auto detail follows the target and a drawn focus box stays in place. Failed submissions reopen the controls.
- [x] Check the outgoing still and clip requests with the panel open, including desktop and phone layouts. Validate locally without queuing Blender jobs.

## December 13 · Local 4.14.1 · iPhone lung Golgi

- [x] 13, 56, 57, 67, 82 · Reduce memory during compartment navigation. Mobile lung loads 1.39 MB of extra detail, down from 22.87 MB. Verified 69,263 molecular spheres byte for byte. Drawn surfaces stay at base resolution on mobile. Desktop retains the full file.
- [x] Keep an off-center double-tap within the Golgi. The old Assembly trigger reached the adjacent stack and could request a 300 nm neighborhood at the wrong center. The new check follows the padded bounds of the illustrated sac.
- [x] Test the phone panel with an iPhone 13 profile in Chromium. Golgi → ER → Golgi retained visible membrane and lumen proteins on each visit. Compare desktop lung and CD8 compartments. Check the other plates with rendered IDs and off-center clicks.
- [ ] Retest the local viewer on the reporting iPhone in Safari. Chromium reproduced memory pressure only. The cause of the original crash remains unconfirmed. No public deployment.

## December 13 · Local 4.14.0 · Scene refinement

- [x] 8, 13, 72, 79, 81, 82, 83, new plant row · All 1,916 types have compartment IDs and separate display labels. Type coverage counts positive host PaxDb matches via UniProt and STRING. Unresolved complexes, drawn components and cross-species proxies carry notes.
- [x] 28, 59, 64, 67 · Check density against CD8 per equal volume or area. Preserve the 115 fixed lung instances and the original 39 featured cameras. Lung now has 36,613 base instances. Neuron and plant stream local samples. E. coli remains a whole-cell illustration with a measured local cytosol sample.
- [x] 13, 56, 57 · Check off-center taps, compartment buttons, focus boxes, movement and 12 journeys. All 12 PC clips passed request validation without queuing rendering jobs.
- [x] 8, 13, 64, 79 · Show model scope and coverage in Views → Refinement notes. Label the drawn structures in Inspect. Keep the top-down release view focused on all 39 receptor models.
- [x] 28, 72, 83 · The four configs drive repeat-unit counts. The 24 budgets pass. Comparable CD8 count ratios run from 0.739 to 1.485. The local asset estimate rose from 130.9 to 133.1 MiB.
- [ ] Check sustained performance on a physical phone and dedicated GPU. The software-rendered lung close-up remains slow. The human reference organelles in the plant, mixed-species membrane panel and exact assembly occupancy remain illustrative.

| Scene | PDB or AlphaFold | Measured abundance | Illustrative shapes |
| --- | ---: | ---: | ---: |
| Lung · mixed | 668/705 (94.8%) | 659/705 (93.5%) | 37 (5.2%) |
| Neuron · mixed | 498/530 (94.0%) | 491/530 (92.6%) | 32 (6.0%) |
| Plant · mixed | 389/419 (92.8%) | 205/419 (48.9%) | 30 (7.2%) |
| E. coli · illustration | 235/262 (89.7%) | 230/262 (87.8%) | 27 (10.3%) |

[Review frames and raw timing data](https://github.com/Aseamann/holocyte/tree/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18) · 360 × 640, Chromium SwiftShader, Low. One first-frame sample and three completed detail frames per run. Local packing comparison only.

| Scene | Opening | Molecular detail | Load seconds / detail fps |
| --- | --- | --- | --- |
| Lung | [Before](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/before/lung-opening.jpg) · [After](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/after/lung-opening.jpg) | [Before](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/before/lung-detail.jpg) · [After](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/after/lung-detail.jpg) | 4.70 → 4.70 / 0.120 → 0.112 |
| Neuron | [Before](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/before/neuron-opening.jpg) · [After](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/after/neuron-opening.jpg) | [Before](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/before/neuron-detail.jpg) · [After](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/after/neuron-detail.jpg) | 1.01 → 1.01 / 2.850 → 2.794 |
| Plant | [Before](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/before/plant-opening.jpg) · [After](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/after/plant-opening.jpg) | [Before](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/before/plant-detail.jpg) · [After](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/after/plant-detail.jpg) | 0.90 → 0.93 / 3.326 → 3.213 |
| E. coli | [Before](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/before/ecoli-opening.jpg) · [After](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/after/ecoli-opening.jpg) | [Before](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/before/ecoli-detail.jpg) · [After](https://github.com/Aseamann/holocyte/blob/166201021c775ad38f97a3a5bcf7d1b7cfd1bf18/after/ecoli-detail.jpg) | 1.22 → 1.23 / 2.154 → 2.142 |

## December 13 · Local 4.13.1

- [x] 13, 56, 57, 78 · Start [Into the red cell](http://localhost:8765/?notour=1&context=venule&journey=1#rbc) at Whole cell. Keep surrounding blood cells clear of the zoom to the membrane. Compare visible specimen pixels against Cell alone at the opening and during the zoom in all three vessels, in landscape and portrait. Vessel packing remains illustrative.

## December 13 · Public 4.13.0

- [x] 50 · Published `7211a18` with all eight cells, 24 guided journeys, the reorganized panel and Brownian motion enabled. Try [the immune synapse journey](https://holocyte.austinseamann.com/?notour=1&journey=1#tcell). Kept atom data, 2× recording and Blender rendering on the PC.
- [x] 50 · Checked all eight packaged cells in Chromium, all 60 file checksums in the running container, HTTPS health and anonymous access to the password prompt. Kept 4.4.1 for rollback. No changes to the gate or credentials.

## December 13 · Local 4.13.0

- [x] 13, 44, 57, 61 · Make three multi-stop journeys the defaults for each of eight cells. Keep the initial cell view intact until preview or playback. Frame the landmarks from the tours and Featured Views, pull back between distant compartments, pause at each stop and retrace the path on loop. Add numbered previews, scrubbing and links such as [immune synapse on the PC](http://localhost:8765/?notour=1&journey=1#tcell).
- [x] 9, 13, 21 · Start Brownian motion on. Keep M, the Animate checkbox and `?motion=0` for a still scene. Recheck linked assemblies, anchored proteins and mobile molecules across all eight cells.
- [x] 13, 17, 44 · Center browser recordings on the full canvas and add optional 2× browser recording for local desktop sessions, capped at 3840 pixels along the long side and 8.3 MP. Keep Blender MP4 available for single close-ups and fixed custom shots. Test a recorded journey and validate close-up requests without submitting production jobs.
- [x] 56, 58, 73 · Group controls under Views, Inspect, Style and Animate. Molecule selection and search open Inspect. Keep mobile navigation reachable and leave more room for the subjects above Animate. Check all four groups at desktop and narrow phone widths.
- [ ] New · Compare real-time 2× capture on an RTX desktop, MacBook and phone playback. Audit all journeys at production quality. Offline Blender travel across changing molecular neighborhoods needs separate geometry streaming. The existing MP4 path still uses a single snapshot.

## December 13 · Local 4.12.0

- [x] New · Replace single-model plant membranes with four surface transport proteins, three tonoplast models, three granum complexes and an envelope-spanning [TOC-TIC model](https://www.rcsb.org/structure/7XZI) alongside the two metabolite transport models. Add Traffic at the cell surface. Inspect rendered structure IDs. Frequencies, the parallel membrane approximation and local wall fibers are illustrative. See [surface proteomics](https://pubmed.ncbi.nlm.nih.gov/21413151/) and [tonoplast proteomics](https://pmc.ncbi.nlm.nih.gov/articles/PMC2634231/).
- [x] 38, 81 · Remove the second OmpF rotation at both resolutions. Verify the three barrel centers and transformed normals across the barrel and caps. Keep the original [OPM coordinates](https://opm-assets.storage.googleapis.com/pdb/2omf.pdb).
- [x] 52, 57, 60, 79, 81 · Remove fixed cytosol rectangles from E. coli, plant and neuron. Sample the periodic tiles on approach, including the RNA and rosette neighborhoods. Check manual zoom-out after Three readers, one message. Check cell-wall double-clicks during the flight and on arrival on desktop and phone layouts. Compare Cinema and Low ultrawide coverage.
- [x] 10, 13, 17, 44, 58, 63 · Add three camera paths per cell, seeking and browser recording. Enable local 24 fps Blender Cycles MP4 jobs with camera fill, progress, cancel, download and reload in the render tray. Omit browser-only contact IDs from PC payloads. Validate 24 preset requests, record WebM and encode a three-frame MP4 on the PC.
- [ ] New · Refine plant membrane weights with tissue-specific evidence. Compare wall geometry, envelope spacing and the mixed-species models against matched microscopy. Review full-length PC movies on hardware at high resolution. Browser-only overlays, live motion and traveling between separate molecular neighborhoods remain outside the PC movie export.

## December 13 · Local 4.11.1

- [x] 9, 38, 81, 82 · Keep each featured RNA, three ribosomes and growing chains together during Brownian motion. The 4,088 free E. coli ribosomes still drift independently. Check both assemblies before and after streaming.
- [x] 19, 20, 21, 40, 67, 79 · Protect structural anchors including receptor contacts, filaments, plant enzyme linkers, vesicle tethers and rough ER ribosomes. Reduce movement of large free proteins and limit membrane drift to the tangent plane.
- [x] 57, 60 · Use one pose calculation for proxy, detail and focus rendering. Add a WebGL motion regression check across all eight scenes and update the scene review guide. This is illustrative motion.
- [ ] Inspect motion on a physical MacBook, phone and dedicated GPU. Repeat with a focus box and check every Featured View visually.

## December 13 · Local 4.11.0

- [x] 40, 52, 67, 82 · Add lung ER and Golgi membrane and lumen models, rough ER ribosomes and mitochondrial membrane proteins. Swap protein and leaflet buffers together. Check visible protein IDs at the button targets and after 60 nm pans. Align radial distances across overview, stream and camera. This also repairs an empty fibroblast ER destination. Fix the non-unit rotation that stretched a subset of streamed tiles.
- [x] 40, 67, 79 · Give each neuronal soma its own nuclear frame and separate ER and Golgi shortcuts. Turn the Golgi toward a dendritic pole, guided by [neuronal microscopy](https://pubmed.ncbi.nlm.nih.gov/16337914/). Check both nuclei and oblique cuts. The arrangement is schematic and the plant retains its own frame.
- [x] 40, 67, 79 · Break up the ring of neuronal mitochondria and vary plant mitochondrial depth. Replace mathematical chromatin spirals with irregular domains in the plant and both neuron nuclei. Audit the exported beads against the envelope and nucleolus. These are schematic distributions.
- [x] 38, 57, 81 · Replace the fixed 7 × 7 OmpF patch with irregular rotated anchors on the barrel and caps. Reveal nearby pores with the local bilayer. Check separation, orientation and the 2OMF close-up. [Live-cell AFM](https://pmc.ncbi.nlm.nih.gov/articles/PMC8612244/) guides the pattern. Actual occupancy and LPS sugar chains remain unresolved.
- [x] 60, 81 · Clear a narrow path around the gold plasmid and coral insert in A borrowed gene. Bring back foreground molecules on manual exploration or exit. Check desktop and phone framing.
- [x] 55, 57, 61, 74 · Order Featured Views geographically and keep numeric links independent of sidebar position. Group nearby stops, interrupt flight on Next or Back and clear stale labels on long jumps. Test 75 stops forward and backward across all eight scenes. Add shared rough ER and Golgi stops for T cell and fibroblast. Compact the local render tray.
- [x] 40, 79, 82 · Apply [PaxDb lung](https://pax-db.org/downloads/latest/datasets/9606/9606-LUNG-integrated.txt) and [cerebral cortex](https://pax-db.org/downloads/latest/datasets/9606/9606-CEREBRAL_CORTEX-integrated.txt) relative weights to 111 and 171 selected entries respectively. Cite individual sources in the viewer. Structure selection uses human T-cell proxies.
- [x] 17, 60 · Send the current close-up's local molecular transforms and carved lipid heads to the PC renderer. Validate the request and preserve packed jobs. Render E. coli outer membrane and lung ER with Blender 5.3. Include offset, pitch, yaw, roll, color and pose reset for browser-only imported proteins.
- [x] 40, 52, 67, 79, 81 · Exercise compartment navigation in eight scenes and 38 molecular picks and destinations on phone and desktop layouts. Check the two neuronal somata separately. Add rotation and camera checks, route and PC snapshot regressions, and update the scene review skill.

### Further work

- [ ] 40, 52, 67, 79, 81 · Complete the compartment-by-compartment continuity audit beyond the tested locations. Include oblique pans, double-clicks from outside named views and longer flights on physical Safari, phone and RTX ultrawide hardware. Compare public staging to the PC at matching quality. Check label crowding and compare organelle counts and chromatin distributions against matched imaging.
- [ ] 18, 19, 35, 40 · Obtain organelle and subtype-specific abundances and additional multimer evidence. Review contacts, surroundings, cytoskeletal continuity, missing organelles and motion against matched microscopy. Preserve proxy and missing-coverage labels.
- [ ] 17, 22, 52 · Profile Cinema memory and viewport coverage. Review scattering and staining. Extend Blender to browser-only landmarks, full lipid tails and surroundings. Publication and Claude Sheet reconciliation remain open.

## December 13 · Local 4.10.0

- [x] 38, 81 · E. coli Nucleoid overview now fills the cut with a slice of the cytosol tile. Nucleoid DNA adds illustrative paired strands, HU dimers (2O97) and nearby proteins. Keep a clear path around the DNA.
- [x] 40, 67, 79 · Open Mitochondrion on a molecular section in the human and plant scenes that have mitochondria. Add matrix and membrane detail and a separate Cristae view to neuron and plant.
- [x] 55, 57, 60, 74 · Pull back, travel and approach distant destinations. Show loading feedback during flights and detail preparation. Load illustration residue geometry on first close-up or focus. Reduce featured geometry at wide angles, including Three readers, one message.
- [x] 55 · Start Performance on locally with compact phone statistics. Default off in the public package. Add View → Refinement notes to all eight scenes and record partial regions in viewer/README.md.
- [x] New · Vary chloroplast stack positions, widths, count and tilt. Connect adjacent rims. Show sampled water, ions and sugars in the vacuole with a separate Cell sap view.
- [x] New · Reframe From fiber to fuel with experimental Cel5A catalytic domain 3QR3 and a related Cel7A binding module 2MWK on exposed cellulose. Identify the proxy module, linker and illustrative pose.
- [x] 82 · Anchor extended structures near lung Assembly. Apply slow limited displacement to free molecules without independently rotating the bud.
- [ ] New · Remaining limitations include schematic DNA and folds, proxy organelle compositions, illustrative solvent weights and an unvalidated relative domain pose. Review motion and performance on physical phone and RTX hardware. Reconcile Claude Sheet revision 39 or later.

## December 13 · Local 4.9.0

- [x] 38, 40, 57, 60, 79, 81 · One double-click or double-tap from the full cell lands at molecular scale. Resolve extended surfaces, cuts and lipid hits in scene coordinates. Draw coarse protein folds past the residue budget. Check off-center surface and split picks in all three illustrations.
- [x] 38, 81 · Add 12,306 outer and 7,239 inner permanent membrane protein placements in E. coli. Orient OPM models on the barrel and caps. Add both bilayers, a peptidoglycan mesh, local membrane proteins and periplasmic proteins at close range. Keep the dedicated OmpF view.
- [x] 40, 79 · Open neuronal and plant ER and Golgi directly on populated membrane sections. Add lumen proteins and proteins on both faces. Include soma, process and synaptic detail, nucleus and mitochondrial neighborhoods. Shared human protein mixtures use the T-cell pack as a proxy.
- [x] New · Add molecular plant membrane, chloroplast envelope, thylakoid and tonoplast views. Use separate stroma and lumen models. Respect both envelope boundaries when placing Rubisco.
- [x] 55, 61 · Group and order View buttons, fill rows evenly and highlight the selection. Preserve landmark indices for saved links.
- [x] New · Update AGENTS.md and three project skills. Check actual visible protein IDs, residue detail, expected compartment roles, unmodified button destinations, desktop double-clicks and touch input. Compare against CD8 after streaming finishes.
- [ ] 38, 40, 52, 79, 81 · Obtain cell-specific membrane and organelle abundances. The local mixtures are illustrative. Fine appendage, distal branch, wall, vacuole interior and synaptic detail is incomplete. Check longer pans, tile boundaries and GPU frame times on physical hardware. PC renders omit streamed neighborhoods.

## December 13 · Local 4.8.0

- [x] 38, 40, 79, 81 · Replace the three-protein mixtures with periodic cytosol packs. Selected 219 E. coli K-12 proteins, 320 from mixed human cerebral cortex and 201 from Arabidopsis leaf. Those cover 92.1%, 68.9% and 92.0% of eligible PaxDb abundance. The latter two sources are tissue proxies. All 740 selected entries have geometry. Apply the CD8 selection cap and assumed 200 g/L density.
- [x] 19, 35 · Count subunits before rounding copies. The three packs contain 108 AFDB complex entries and nine experimental assembly entries across scenes. Require explicit AFDB homomer composition. Include [GroEL–GroES](https://www.rcsb.org/structure/1AON), 14-3-3 ε/ζ and [GSTF9](https://www.rcsb.org/structure/6EZY) stops, distinguish chains and filter by evidence. Mixed-subunit occupancy is illustrative.
- [x] 18, 40 · Replace the contact map with a second full cell. Receptor contacts retains the target when pulling back. Add paired cuts, a curved target bilayer, CD8-derived target protein proxies, the [1MQ8 adhesion interface](https://www.rcsb.org/structure/1MQ8) and separate CD28 and CD80 domains. Label five schematic MHC I anchor extensions.
- [x] 52, 57, 60 · Cinema adjusts detail to the viewport and panel shift with GPU caps. Load available residue detail at close range across cells. Verify a 1120 × 360 cutaway and mobile and desktop tours.
- [x] 38, 81 · Keep the entire E. coli motor and filament if the attachment survives a cut. Rebuild the OmpF patch around the OPM-oriented 2OMF trimer with heavy atoms, lipid leaflets, tails and short illustrative sugars.
- [x] 40, 79 · Add relevant compartment shortcuts on all eight cells. Follow the axon and dendrite with local protein and membrane detail. Add rough ER and Golgi to plant and neuronal scenes, local nucleosomes and stromal Rubisco. Clarify that Lung → Translation shows a short RNA segment.
- [x] New · Reserve sibling organelle volumes including surface radii. Resize the vacuole and move neuronal mitochondria. Reject overlapping reservations at build time. Add checks to the scene review skill, scripts/check_cytosol.py and scripts/check_compartment_views.py.
- [ ] 19, 35 · Audit the older packs for experimental alternatives to predicted states, including CD8 GAPDH. Extend mixed complexes, membrane assemblies and occupancy evidence.
- [ ] 18, 38, 40, 79, 81 · Obtain cell-specific data for the target and neuronal subtypes. Extend compartment-specific molecular packs beyond the cytosol. The opposing cell outside the contact, accessory stalks, motors, matrix, vesicle machinery, vacuolar and secretory lumens remain partly or entirely illustrative. Validate against segmented microscopy and check geometry beyond conservative bounds.
- [ ] 52 · Profile the new Cinema limits on a physical RTX 3070 with an ultrawide display. The browser regression uses software WebGL.

## December 13 · Local 4.6.0

- [x] 55 · Separate scale bar, legend and mobile PC render tray. Show colors present in the illustrated view and a key for the CD8 map.
- [x] 38, 81 · Rebuild E. coli with a helical bundle, separate illustrated motors, one exposed K-12 core from [8CXM](https://www.rcsb.org/structure/8CXM), OmpF, 70S ribosomes and GFP. Nine tour stops and a 3D community.
- [x] 79 · Frame both neuron arbors and connect their processes to the same synaptic geometry. Nine tour stops, surrounding neural tissue and AMPA receptor assemblies.
- [x] 79 · Use [cryo-ET measurements](https://atbweb.stanford.edu/atb_publications/held_liang_PNAS_2024.pdf) and [super-resolution cluster data](https://pmc.ncbi.nlm.nih.gov/articles/PMC5002394/) to guide a broad cleft, 94 vesicles, tethers, active zone, postsynaptic scaffold, actin and receptor clusters. Geometry is illustrative.
- [x] 18, 40 · Revise the CD8 map with adhesion folds, receptor clusters and an illustrative [secretory domain](https://pubmed.ncbi.nlm.nih.gov/11728337/).
- [x] New · Integrate the full plant cell, chloroplasts, Rubisco, 6WLB trimers and wall. Eight tour stops and 3D tissue.
- [x] 57, 60, 61 · Continuous scene coordinates, point-based zoom on extended layers, local cytoplasmic protein examples, residue detail and focus boxes. Whole, split, section and molecular presets in the three illustrations.
- [x] New · Add holocyte-scene-review to the Claude skills, link it from AGENTS.md and both related guides, and save the browser regression in scripts/check_scene_review.py.
- 38, 40, 79, 81 · Follow-up work on quantitative coverage and microscopy is tracked under 4.8.0.

## Rendering and navigation

- [x] 64, 22 · Review Thomas Ricouard’s [Afterlight](https://afterlight-piscine-des-ormes.openai.chatgpt.site/) and [Blender Gala](https://maomlab.github.io/blender_gala/guide/getting-started.html). Added adjustable studio lighting, exposure and bounce approximation in Realistic.
- [x] 52 · Cinema quality above Ultra, explicit warning, low-quality recovery. Confirmed Edge D3D11 on RTX 3070 with a 1920 × 1080 drawing buffer at 1280 × 720 CSS pixels.
- [x] 22 · Screen-space subsurface scattering in Realistic. Cycles already has a subsurface weight of 0.08. A previous Blender material graph is welcome for visual matching.
- [x] 17, 60 · Increase local focus rectangle limit from 360 to 480 nm for cell regions. Add optional automatic detail for close sections and prioritize a drawn box. The PC renderer reads the packed files.
- [x] 61 · Refresh captions and framing for all five original tours. Add three new tours, contact stops and a focal-plane scale bar. Checked 54 stops at desktop and phone widths in 4.5.1. The three revised tours now contain 26 stops combined.
- [x] 54, 82 · Restore both ACE2 chains and all three bound spike chains in whole-molecule cuts, focus and staining. Fix the Binding complex shortcut and phone Membrane framing. Check rendered object IDs instead of relying on labels.
- [x] 20, 73 · Hide both sets of illustrative stalks and glycans with their spike parent in the browser. Keep the independent Glycans switch.
- [ ] 17 · Extend close-up export to whole-cell visibility, browser-only contact landmarks, overlays and surrounding cells.

## Structures and evidence

- [x] New · Place a personal protein or de novo design from local PDB coordinates, move, rotate, locate and remove. Browser-only and no collision fitting.
- [x] 19, 35 · Highlight predicted AFDB multimer types. Preserve oligomer state and ipTM from the manifests. Make a rigid 6JXR comparison overlay using 532 matched CD3 Cα positions from 7PHR.
- [x] New · Info page with PDB, UniProt, AFDB, OPM, protein abundance, pathway data, packing, rendering tools and evidence limits.
- [ ] 35 · Integrate site-specific AlphaFold Kinome predictions with attribution and usage terms. Current viewer links human entries to AFDB. Kinase rankings do not supply stable assembly geometry.
- [x] 40 · Audit missing organelles and distinguish secretory granules from ordinary lysosomes.
- [ ] New · Add endosomes, conventional lysosomes, peroxisomes and centrosomes where appropriate. Verify overlap and abundance across scales.

## Cell illustrations

- [x] 81 · E. coli, flagella, plasmid and conceptual cloning, expression and purification. Purification is discussed outside the cell.
- [x] 79 · Connected neurons, vesicles, cleft and postsynaptic receptors. Cell layout and branches are schematic.
- [x] New · Plant cell section, wall and long cellulose strands, lignin, hemicellulose, degradation and separate fermentation. Rosettes use six copies of OPM-oriented 6WLB.
- [x] 18, 40 · CD8 contact map, five 7PHR examples, infected target illustration, accessory and optional costimulation markers. Illustrate a representative 5 µm contact and a 260 nm detail window. Document the antigen and scale limitations.
- [ ] 18, 40 · Validate accessory poses and spatial distributions against matched microscopy. The resolved domains are recorded under 4.8.0. The current contact map is an illustration, not a reconstruction.
- [x] 50 · Published these cell illustrations in 4.13.0 on December 13.
