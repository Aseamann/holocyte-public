# Holocyte tracker (snapshot)

Generated 2026-12-25 23:21 from sheet revision 41 by `scripts/write_tracker.py`.

**The sheet is authoritative, not this file.** It is edited by both Austin and Claude; this is a copy so the roadmap and its reasoning live in git too, and can be read without opening the artifact. Refresh it whenever the sheet changes.

101 items: In progress 9, Next 6, Question 1, Later 12, Done 73.

## In progress (9)

### 19. Human complexes and filaments
*Human · High priority · Medium · scene 2.0 to scene 2.2*

Done: 80S ribosome (6QZP), 26S proteasome (5GJR), ATP synthase (8H9S), TCR-CD3 (6JXR) ectodomains outward, 140 F-actin filaments (8A2R helix), one microtubule (13 protofilaments, B lattice, AlphaFold TUBA1B/TUBB). Still to do: ATP synthase dimers and cristae, intermediate filaments.

### 20. Glycans: N-glycan shells, GAG chains, glycolipids
*Human · High priority · Medium · scene 2.0 to scene 2.2*

Done: N- and O-glycan shells at UniProt sites; GAG chains (~40 nm) at chondroitin/heparan sites (CD44); ~14k glycolipid head groups in the outer leaflet (4% of lipids); viewer toggle (G). Still to do: specific glycoforms (GlyGen/GlyConnect), heparan sulfate proteoglycans of other cell types.

### 28. Overlap relaxation, then GPU packing
*Pipeline · Medium priority · Medium · scene 2.2*

Done (human region scenes): molecules random insertion could not place are added, then 40 soft-repulsion passes (scipy KD-tree) push overlaps apart while keeping each molecule in its compartment; filaments and membrane proteins stay fixed. Fibroblast: cortex and mitochondrial matrix now at 100% of target density, mean residual overlap 0.57 nm. Still to do: Mycoplasma capsule, GPU packing.

### 35. Use AlphaFold DB multimer models for complexes and oligomers
*Pipeline · High priority · Medium · scene 2.2*

Done: AlphaFold DB /api/complex used for soluble human proteins; confident homo-oligomers (ipTM >= 0.75) replace monomers and copies are divided by chain count. 86 proteins became dimers (GAPDH, 14-3-3, TPI1, SOD1, GSTP1, MDH2, DJ-1...). Also fixed: canonical F1 models are preferred over isoform models. Still to do: membrane homo-oligomers (orientation across chains), hetero pairs, raising ipTM to 0.8 for borderline cases like CAPZA1.

### 38. Macro structures: flagella, pili, motors and other assemblies
*Pipeline · High priority · Large · v5.3.0*

A general helical-assembly builder from PDB/EMDB filament symmetry, shared with F-actin and microtubules. Flagellum = filament + hook + basal-body motor; also type IV pili, secretion systems, the Mycoplasma attachment-organelle core. M. pneumoniae has no flagellum, so showcase it on E. coli or similar.

### 39. Extracellular matrix
*Human · High priority · Large · scene 2.2 to v3.2.0*

Region: collagen I fibrils, hyaluronan, deep-dermis matrix proteins. v3.2: cell-scale dermis as crimped collagen bundles in stacked layers (basket weave). Still to do: basement membrane (laminin, collagen IV, perlecan), elastin, fibronectin fibrils.

### 40. Human tissues and cell types: pick one and focus on it
*Human · High priority · Large · scene 2.2 to v3.2.0*

Two human cell types (CD8 T cell, dermal fibroblast), config per type. v3.1: cell shapes after electron micrographs. Still to do: on-demand cell/tissue picker fed by the cell roadmap below (rows 77-81), neighboring cells. The picker should list built cells plus ones people have asked for through Suggest a cell.

### 51. Tailnet viewer for other devices
*Sharing · Medium priority · Quick · v1.2.0 to v3.8.0*

On the PC itself use http://localhost:8765. The tailnet address is for other devices only: the listener is inside WSL and the host's own tailnet IP does not hairpin back into it. From other devices it also needs a Windows inbound firewall rule for port 8765.

### 64. Illustration pass toward cover quality
*Viewer · High priority · Medium · v3.2.0 to v3.3.0*

Done: palette from real composition (consistent across zoom), painterly cell-scale shading with compartment outlines, mitochondria with cristae, smooth microvilli, DNA tint, smooth membrane skin at mid zoom. Next: depth of field and light for hero shots, per-scene color scripts.

## Next (6)

### 36. ESMFold2 for proteins with no AlphaFold model, when no PTMs are expected
*Pipeline · Medium priority · Medium*

Faster than AF2/AF3. Use only where general PTMs are not expected; record the method and pLDDT in provenance. Check availability (local GPU or API) when implementing.

### 72. Fix: very abundant proteins placed by minor location annotations
*Pipeline · Medium priority · Small*

Found via the glycolysis pathway: PGK1 fills the mitochondrial matrix, PKM and PGAM1 only in the nucleus. Weight HPA main locations higher, or require a larger share for organelle compartments when the protein is mostly cytosolic.

### 90. Process 2: a motor protein pulls cargo along a track (neuron, then others)
*Dynamics · High priority · Medium*

Kinesin walks one way, dynein the other. Tracks and motors are already in the cells.

### 91. Process 3: a heartbeat (heart cell)
*Dynamics · High priority · Large*

Calcium leaves its store, the filaments slide, the sarcomere and the cell shorten, then relax. Needs a sliding pose for the sarcomere, close up and in the painted cell.

### 92. Process 4: ATP synthase turning (every cell with mitochondria)
*Dynamics · Medium priority · Medium*

The ring and stalk turn against the head. Needs the model split into a part that turns and a part that stands still.

### 102. Speed on real phones
*Viewer · High priority · Small*

Never measured. Phones start at a quality picked from their model; only emulated phones have been tested.

## Question (1)

### 82. Blocked here: SARS-CoV-2 infected airway cell (user request)
*Human · High priority · Large*

Asked for by Austin 2026-12-12. Claude's description of the scene was stopped by a safety classifier mid-message and it was instructed not to reproduce that content, so it did not build the scene or write the config. Not a judgment on the request: this is the kind of illustration PDB-101 publishes. To pursue: send feedback to Anthropic, and/or retry in a fresh session, since classifier results vary.

## Later (12)

### 25. Oligomers and complexes with AF3/Boltz on the cluster
*HPC · Medium priority · Large*

Check AlphaFold DB multimers first (row 35); predict on the cluster only what it lacks. Top 50 by copy number first.

### 26. PPM 3.0 membrane orientation batch on the cluster
*HPC · Low priority · Medium*

Replaces the TM-span stand-in.

### 27. PSORTdb localization for bacteria
*Pipeline · Low priority · Small*

### 29. Attachment organelle geometry
*Pipeline · Low priority · Medium*

Currently a cluster at the +X tip.

### 30. Focus-region coarse-grained physics (Milestone 7)
*Dynamics · Medium priority · Large*

### 31. Unreal real-time and farm rendering on Modal / SLURM (Milestones 5 and 8)
*Rendering · Low priority · Large*

### 47. Start trying Unreal Engine (importer for the scene format)
*Rendering · Medium priority · Large*

Begin only when you say so at the start of a session.

### 93. Process 5: the central dogma, live (E. coli)
*Dynamics · High priority · Large*

RNA polymerase copies a gene while ribosomes already read the message and new chains grow. Needs chains that lengthen.

### 94. Process 6: a message crosses a synapse (neuron)
*Dynamics · Medium priority · Large*

Vesicles fuse, transmitter crosses the gap, channels open on the other side.

### 95. Process 7: the life of an insulin molecule (beta cell)
*Dynamics · High priority · Large*

The showpiece: one protein from gene to release, through the nuclear pore, ER, Golgi, granule and track. Builds on processes 2 and 5 and needs a realistic nuclear pore.

### 96. Process 8: a virus enters a lung cell
*Dynamics · Medium priority · Large*

Spike binds its receptor, the membranes join, the genome comes out.

### 97. Process 9: follow any protein as it wanders
*Dynamics · Medium priority · Medium*

The camera stays with one molecule that moves at a measured rate for its size and compartment.

## Done (73)

### 2. Cached, rate-limited fetchers: UniProt, PaxDb, AlphaFold DB, PDB, OPM, GlyGen
*Pipeline · High priority · v1.0*

cellviz/http.py, cellviz/sources/. AlphaFold files need 1 request/s (429 otherwise); GlyGen hangs under urllib, so it is probed once per organism.

### 3. Manifest with provenance and coverage report (M. pneumoniae)
*Pipeline · High priority · v1.0 to v1.1*

686 proteins; 82% with PaxDb copy numbers (100% of copies); 100% with a structure (74 PDB, 611 AlphaFold). docs/coverage_mpneumoniae.md

### 4. Sequence-based localization predictor
*Pipeline · High priority · v1.1*

Signal peptide, lipobox, KD hydropathy TM, mito presequence, KDEL/HDEL, SKL, NLS. Validated on annotated proteins: 90% membrane, 87% cytoplasm, 80% lipoprotein. cellviz/predict.py

### 5. Membrane density raised to measured occupancy
*Pipeline · High priority · v1.1*

Targets 28% embedded, 35% lipoprotein surface (Dupuy & Engelman 2008). Live in the published viewer since v1.1.

### 6. Coarse shape library and membrane orientation
*Pipeline · High priority · v1.0*

k-means spheres per protein; OPM frame when available, else TM spans + topology. 70S ribosome from PDB 7P6Z.

### 7. CPU packing: capsule cell, DNA nucleoid, membrane, attachment organelle
*Pipeline · High priority · v1.0 to v1.1*

About 148k molecules, 3.6M spheres, 27k DNA segments. cellviz/pack.py

### 8. Scene format v1 and v2 spec
*Format · High priority · v1.0 to v1.1*

docs/SCENE_FORMAT.md (v2: membranes list, region box, compartments, labels, residue/atom LODs)

### 9. WebGL2 viewer v1
*Viewer · High priority · v1.0 to v1.1*

Impostors, AO, outlines, smooth LOD, cutaway, picking, search, Brownian motion, touch. 57 fps on the 3070.

### 10. Blender Cycles headless stills
*Rendering · Medium priority · v1.0*

scripts/blender_render.py: point clouds, carved lipids. About 40 s per still on the GPU.

### 11. Published viewer and preview gallery
*Sharing · Medium priority · v1.0 to v1.1*

Viewer: claude.ai/artifact/9mFZJhpy5tFzintU162KGA  Gallery: claude.ai/artifact/FktSi8D9biaG3eVQVhz3Dt

### 12. uv and numpy environment; PC never sleeps
*Setup · Low priority · v1.0 to v1.1*

~/work/cellviz/.venv (numpy, scipy). powercfg sleep and hibernate set to 0.

### 13. Viewer v2: multi-membrane scenes, dynamic labels, glycans, animation keyframes and recording
*Viewer · High priority · Large · v2.0.0 to v2.5.0*

Multi-membrane v2 scenes, region framing, compartment colors, scene picker (#tcell), dynamic labels (L), glycan toggle (G) with a softer glycan look, camera keyframes (K adds, P plays; Catmull-Rom with eased keys; JSON copy/load) and WebM recording (download works from the PC or website; the claude.ai frame blocks downloads). Labels are not in recorded video (canvas only).

### 14. Residue and atom detail levels for every shape
*Pipeline · High priority · Medium · scene 1.2*

Coarse, residue (229k spheres, 4.6 MB) and atom (1.89M, 38 MB) levels share one frame; checked: 94-100% of fine spheres inside the coarse envelope. Residue level ships with the viewer and site; atom level stays on the PC for host renders. DNA gets a two-strand helix model.

### 15. Pop-out cross-sections (keep whole molecules at the cut)
*Viewer · High priority · Small · v1.3.0*

Cuts keep or drop each molecule whole by its center (pop-out relief); DNA, filaments and assemblies over 15 nm radius are still sliced with flat caps. 'Whole molecules' checkbox in Cutaway, on by default.

### 16. Draw a focus box and show it in high detail
*Viewer · High priority · Medium · v1.4.0*

Focus box button or B, then drag a rectangle: the view-aligned box behind it is drawn at residue detail (loaded on first use), with a dashed wireframe; Esc or Clear box removes it. Tested: 831 molecules / 222k residue spheres and 9,130 / 2.4M, both at 57 fps. Next: adjustable depth handles, several saved boxes, atom detail via render-on-PC.

### 17. Render the selected region on the PC at high quality
*Rendering · High priority · Medium · v1.5.0*

Open the viewer from the PC (http://localhost:8765 on the PC itself, served by scripts/render_server.py): panel > Render on PC. Blender Cycles matches the camera, cutaway and focus box; the box renders at atom detail. Tested: 1920 px, 32 samples in 44 s. Hidden in the artifact and public site. Next: HPC/Modal farm for animations.

### 18. Human immune cell surface scene (first human scene)
*Human · High priority · Large · scene 2.0 to scene 2.1*

Live in the viewer (#tcell): 500 x 500 x 370 nm CD8 T-cell edge, 209k molecules of 927 kinds from PaxDb CD8 (Kim 2014) + UniProt + HPA: glycocalyx, plasma membrane, actin cortex, cytosol, ER tubules, mitochondrion. 2.1: proteins join a compartment only with a real share there (>= 50% extracellular, 20% elsewhere); keratin/serum contaminants excluded. Caveats: top-N proteins per compartment (58% of cytosol abundance), matrix packed to 83% of target density.

### 21. Lipid rafts and realistic membrane protein motion
*Viewer · Medium priority · Large · v2.6.0*

First version: Panel > Membrane dynamics on flat membranes (#tcell). 140 nm patch, ~60k lipids: Saffman-Delbruck diffusion with a viscosity slider, rotational diffusion, actin-fence hop diffusion (70 nm corrals), drifting/merging rafts with raft-loving proteins. Next: rafts as a phase field, GPU simulation for bigger patches, curved membranes.

### 22. Art styles
*Viewer · Medium priority · Medium · v2.5.0*

Style menu: Goodsell-inspired, Watercolor (paper, pigment pooling), Cel (bands, ink), Realistic (key light, specular, filmic), Cryo-ET slice (dark membranes, gray proteins, noise), Blueprint (white edges on a blue grid), X-ray (ghosted, highlighted type solid). All in the composite pass, so picking, labels and focus boxes keep working.

### 23. Membrane flow field with a moving protein (Milestone 6)
*Viewer · Medium priority · Large · v2.6.0*

Driven protein (selected, else largest) loops through the patch; lipids and proteins follow the 2D Stokes flow around a translating disk (u = U on the disk, log decay to the Saffman-Delbruck length) with excluded volume, so a wake forms. Physics in viewer/README.md. Next: couple to focus-region coarse-grained physics (Milestone 7).

### 24. Republish viewer with the dense-membrane scene
*Sharing · Medium priority · v1.1*

Scene binaries ship as base64 .b64.txt (artifact host refuses .bin). The v2 viewer is tracked in row 13.

### 32. Answered: cluster GPUs are A100 40 GB
*HPC · Low priority*

Amarel (Rutgers): <user>@<amarel login node> via the Mac mini on the tailnet; partition [redacted, see the sheet]; follow the rules in /projects/<group>/<user>/CLAUDE.md. 40 GB fits AF3/Boltz for complexes up to a few thousand residues.

### 33. Answered: glycan shells are generic per site first
*Human · Low priority*

Typical complex N-glycan and O-glycan shells at every UniProt site; specific glycoforms later where GlyGen/GlyConnect has data.

### 34. Version badge in the viewer (bottom left)
*Viewer · Medium priority · v1.1*

Shows viewer version, scene version and scene build date. vX.Y here = viewer X.Y.0 with scene X.Y.

### 37. Viewer favicon (cell cross-section icon)
*Viewer · Low priority · v1.1.1*

viewer/favicon.svg, embedded in index.html. Shows in browser tabs when the viewer is served from the PC; claude.ai keeps its own icon for artifacts.

### 41. Refresh the preview gallery (dense membrane, pop-out sections, focus box, atom render)
*Sharing · Low priority · Quick · v1.5.0*

Gallery now leads with the atom-detail render on PC and adds pop-out section and focus box screenshots.

### 42. Keyboard and touch help overlay in the viewer (? key)
*Viewer · Low priority · Quick · v1.3.1*

One small panel listing the controls; the README already has the list.

### 43. Show localization method as a colored tag in the info panel
*Viewer · Low priority · Quick · v1.3.1*

UniProt / predicted from sequence / default, so weak calls stand out.

### 44. Answered: main output is all three equally (interactive tool, animations, hero stills)
*Planning · Low priority*

Keep alternating between viewer features, dynamics/animation and Cycles quality.

### 45. Hero scene: dense glycocalyx with a known lectin docked
*Human · Medium priority · Medium · v3.4.0*

Galectin-1 homodimer with bound lactose (PDB 1GZW) docked on N-glycan tips of the T cell's surface glycoproteins (60 copies; galectin-1 is already in this cell's glycocalyx by PaxDb). The crystal's sugar marks the binding site. Tour stop 'A lectin reads the sugar code': top-down view, residue-detail focus box, lectin in color with the rest ghosted, no labels. Swap in a designed binder later via config [hero].

### 46. Back up the code to a private GitHub repo
*Setup · High priority · Quick · v1.1.1*

Private repo: github.com/Aseamann/holocyte (renamed from cellviz; old links redirect). Download cache, .venv, shape caches and the site's .env stay out. Push after each session's commits.

### 48. Rename to Holocyte (repo, package, viewer, artifacts) with a Goodsell credit
*Setup · Medium priority · Quick · v1.2.0*

Viewer title, HUD and artifact are Holocyte; the panel credits David S. Goodsell's paintings (PDB-101 Molecule of the Month) and the open data sources.

### 49. MIT license and README with open-science licensing guidance
*Setup · Medium priority · Quick · v1.2.0*

README asks people to release renders as CC0 or CC BY 4.0 and lists each data source's license and attribution.

### 50. Public site holocyte.austinseamann.com (password-gated, public edition)
*Sharing · High priority · Small · v2.6.0 to v3.7.0*

LIVE: https://holocyte.austinseamann.com. Home server stack ~/Docker/holocyte behind SWAG (CrowdSec in front), Namecheap A record. Per-IP lockouts on X-Real-IP plus a global hourly limit. No Render on PC in the public edition. Update with scripts/deploy_site.sh when a build is ready. The password is in the chat history, not here.

### 52. GPU memory safety (context-loss message, safe restart, lipid budget per device)
*Viewer · High priority · Small · v2.2.1*

After a reported 'proxy shader: null ... WebGL context lost': plain-language message, next load starts at Low quality, lipid heads capped (phones 600k, desktop 3M).

### 53. Getting-started tour (splash after login)
*Viewer · High priority · Small · v2.7.0*

Five illustrated steps: what Holocyte is and the scene picker; moving and inspecting; cross-sections and focus box; styles, labels and recording; membrane dynamics and open science. Shown once per browser, reopen with Tour. Bottom sheet on phones (44 px buttons). Try-it buttons jump to the view.

### 54. Labels follow what is rendered (fix)
*Viewer · High priority · Small · v2.7.1*

Compartment labels used fixed 3D points, so a cut-away membrane kept its label. Now each label comes from visible pixels grouped by compartment, anchored on a visible molecule near the middle of that area (on the ring for a sliced membrane); thin membranes and small organelles included.

### 55. Quick bar: labels on/off, legend on/off, scene switcher; floating legend
*Viewer · High priority · Small · v2.8.0*

Always-visible toolbar (N toggles labels). Floating legend shows compartment colors even in by-type mode; hidden while the phone panel is open (the panel has its own). Open: the legend covers a lot of a phone screen; consider starting it collapsed there.

### 56. Phone: view moves up when the panel opens
*Viewer · High priority · Small · v2.8.0*

Vertical lens shift so the subject sits above the bottom sheet (also applied to picking, labels and Render on PC). Labels avoid the toolbar and title; stats hidden on phones.

### 57. Zoom out to the whole human cell (multi-scale rendering)
*Viewer · High priority · Large · v2.9.0 to v3.4.0*

v3.0: Nanite-like multi-resolution streaming of template tiles. v3.1: seamless region edge (the cell surface flattens into the region membrane; region mitochondrion and ER continue past the box); graded detail: molecules, then a dithered shell of thinned, enlarged stand-ins, then cell-scale blobs (no hard cut). v3.2: streaming starts before molecules fade in, so the region never shows as a square.

### 58. Stable labels; render jobs tray (preview, cancel, background queue); scene pickers in sync
*Viewer · High priority · Medium · v2.10.0*

Labels: deterministic sampling, sticky anchors and sides (0 changes in still views). Render on PC: quick 35%-scale preview first, Cancel stops that job's Blender only, tray lists jobs while you explore or switch cells. Top and panel scene pickers stay in sync.

### 59. Nucleus at molecular detail anywhere (chromatin + nuclear proteins)
*Human · High priority · Large · v3.2.0*

Nucleosomes (PDB 1KX5, histone genes as members) in irregular clutches with procedural linker DNA, plus the cell's top 90 nuclear proteins at PaxDb share, in a 160 nm tile (holocyte/templates.py). Double nuclear envelope with holes at eight-fold pore complexes. Cell scale: heterochromatin along the envelope, nucleoli.

### 60. Focus box builds detail anywhere in a cell
*Viewer · High priority · Medium · v3.2.0*

Drawn on the whole cell, the box lands on the surface or cut face under it, streams molecules there and shows them at residue detail (box up to 0.36 um across). Works for any scene with templates.

### 61. Guided cell tours
*Viewer · High priority · Medium · v3.2.0 to v3.4.0*

Cell tour button: stops generated from each scene (whole cell, surface, membrane, cytoplasm, mitochondrion, ER, matrix, nuclear envelope, chromatin, hero lectin), rise/travel/descend flights, captions quoting the scene's numbers, slow drift, pauses when you take the controls.

### 62. Suggest a cell (request inbox)
*Sharing · Medium priority · Small · v3.2.0 to v3.7.0*

Panel > Suggest a cell: kind, name, use, details, contact. Public site: signed-in JSON only, 6/hour per address, 300/day, stored in the container's requests volume. Read with scripts/list_requests.sh. Live since the 3.7.0 deploy. The scene picker also lists queued cells with a Back this button that pre-fills the form.

### 63. Renders tray: clear, delete, hide
*Rendering · Medium priority · Quick · v3.1.0*

Clear deletes finished renders from the PC (running jobs kept), x deletes one, tray hides (persisted) and returns with the next render or Show renders. Past jobs reload after a server restart.

### 65. Streaming off the main thread (no hitch)
*Viewer · High priority · Medium · v3.3.0 to v3.5.0*

Pool of up to 4 workers fills the neighborhood in parallel (each also builds its share of the bilayer); region lipids are generated in a worker during idle warm-up. First detail after zooming ~0.5 s (was ~3 s), later updates ~0.5-0.8 s; main thread ~150-300 ms per update.

### 66. Seamless membrane at every zoom
*Viewer · High priority · Medium · v3.3.0*

Smooth membrane skin at cell scale (surface normals, no cobblestones); streamed patches draped on the curved surface and Voronoi-tiled (fixed the V-shaped trench); the region box fades like any streamed tile, with stand-ins beyond.

### 67. Streamed mitochondria and ER carry their membrane proteins
*Viewer · Medium priority · Medium · v3.4.0*

Per-membrane protein libraries learned from the region (orientation, depth, density) populate streamed mitochondrial and ER membranes anywhere in the cell.

### 68. Cytotoxic granules at molecular detail
*Human · Medium priority · Medium · v3.4.0 to v3.5.0*

Granule lumen tile at 250 g/L (granzymes, perforin, granulysin, cathepsins) with serglycin cores carrying chondroitin sulfate chains (8 per core, 40-70 nm), streamed inside every granule with a bilayer.

### 69. Rough ER sheets and the ER tubular network at molecular detail
*Human · High priority · Medium · v3.5.0*

Three rough-ER sheets parallel to the nucleus: paired membranes with ER proteins from the region library, 80S ribosomes on both cytosolic faces, lumen cargo. Seventy branching tubules from the nuclear envelope with lumen cargo. Cell scale: green sheets with ribosome specks.

### 70. Golgi stack at molecular detail
*Human · High priority · Medium · v3.5.0*

Six curved, fenestrated cisternae with rim vesicles beside the nucleus. Golgi proteins from the pipeline by role: TM enzymes oriented by topology (catalytic side in the lumen), coat and traffic proteins on the cytosolic faces, lumen residents plus secretory cargo. Works for every cell with a Golgi.

### 71. Pathways inside the cell (Reactome)
*Viewer · High priority · Medium · v3.6.0 to v3.7.0*

Panel > Pathways: pick from ~1,030 Reactome pathways with 3+ of the cell's molecule kinds; members glow gold where they sit (streamed copies too), the rest ghosts, labels name members, list by compartment, link to Reactome. Reactome (CC BY 4.0) rather than KEGG for redistribution. Next: reaction steps in order and arrows between consecutive enzymes.

### 73. Compartments panel: show, hide, solo, fly to
*Viewer · High priority · Small · v3.7.0*

Each compartment (incl. chromatin as DNA on nucleosomes, lipid bilayers) can be hidden, soloed or flown to; the cell-scale painting follows. One-tap destinations in View: Nucleus, Chromatin, Mitochondrion, ER, Golgi, Granule, Cytosol. Streamed stand-ins are not yet filtered per type.

### 74. Streaming progress bar
*Viewer · Medium priority · Quick · v3.7.0*

A hairline under the top bar fills as workers report molecules, then bilayers; fades when done.

### 75. Fix: pinch zoom snapping on phones
*Viewer · High priority · Quick · v3.7.0*

Both fingers lifting after a pinch counted as a double tap and flew to a fixed zoom. Double tap now needs two still one-finger taps at the same spot. Not yet confirmed on a real iPhone.

### 76. Fix: human cells failed to load in the artifact; fibroblast slow
*Viewer · High priority · Small · v3.7.0*

Template libraries without a data file crashed base64 loading (and the site builder). Cell-scale blob budgets: fibroblast 1.95M to 0.92M, T cell 0.87M to 0.69M; both now load in about the same time.

### 77. Cell roadmap: human cardiomyocyte (heart muscle)
*Human · High priority · Large · v5.3.0*

Most visually distinct option: sarcomeres as a strict repeating lattice (thick and thin filaments, titin, Z-disc) built from real structures, and about a third of the volume mitochondria, which reuses the mitochondria work. Needs a lattice packer rather than random insertion. Feeds the cell picker (row 40).

### 78. Human red blood cell (built)
*Human · High priority · Medium · v3.8.0*

248k molecules of 40 kinds: 16 cytosolic, 13 membrane skeleton, 10 membrane, plus glycolipids. Hemoglobin about 222k copies in the region. Biconcave disc with a dimple profile; no nucleus, mitochondria, ER or Golgi. CHECK THE NUMBERS: copies per cell in config/human_rbc.toml were written from the cited literature, not read back from it, with per-entry confidence (0.8 for hemoglobin, band 3, spectrin, ankyrin; 0.5 to 0.6 for the rest). Each is one line to correct. Next: name the cortex row 'membrane skeleton' for this cell, and build spectrin as a net rather than loose molecules.

### 79. Cell roadmap: neuron synapse (presynaptic bouton)
*Human · Medium priority · Large · v5.3.0*

Docked vesicles, release machinery and receptors across the cleft; reuses vesicle and membrane work and makes a hero image. Quantitative synaptic vesicle proteomics gives grounded counts. Feeds the cell picker (row 40).

### 80. Cell roadmap: pancreatic beta cell
*Human · Medium priority · Medium · v5.3.0*

Insulin granules at high density plus heavy rough ER and Golgi: reuses the granule and Golgi machinery almost directly, with a clear secretory story for a tour. Feeds the cell picker (row 40).

### 81. Cell roadmap: E. coli with flagella
*Pipeline · Medium priority · Large · v5.3.0*

Second bacterium alongside Mycoplasma, and the home for the helical-assembly builder in row 38 (flagellar filament, hook, basal-body motor). Pairs naturally with a bacteriophage later. Feeds the cell picker (row 40).

### 83. Copies per cell as an abundance source
*Pipeline · High priority · Medium · v3.8.0*

[[proteins]] with copies/compartment/confidence/source, and 'copies' on a complex. Scaled into the region by its share of cell volume, or membrane area for anything in or on the bilayer ([abundance] cell_volume_fl, cell_area_um2). For any cell with no proteomics dataset. Also: [colors] per gene or complex, and [context] cytoplasm_color.

### 84. Cells with no organelles
*Pipeline · Medium priority · Small · v3.8.0*

[region] mitochondrion/er_tubules = false; organelle labels and the context's region_organelles are conditional; the viewer handles a cell with no nucleus and keeps the blob hole when a camera inside the region has nothing to stream.

### 85. Agent skills (how-to guides)
*Setup · Medium priority · Small · v3.8.0*

.claude/skills/: holocyte-new-cell (config to published scene, including which abundance source to pick and the pitfalls), holocyte-viewer (streaming, shaders, the detail transition, CDP testing), holocyte-ops (artifact, public site, home server rules, render server, tracker, disk). Loaded automatically when a session works on the matching task.

### 86. Hosting and storage notes
*Setup · Low priority · Quick · v3.8.0*

docs/HOSTING.md: measured 2.3 GB on the PC (cache 1.2 GB, build 414 MB, viewer 241 MB, renders 22 MB), well under the first guess; atom-detail levels are 381 MB and the easiest reclaim. S3+CloudFront versus a small EC2 instance weighed, bandwidth is the real cost. Open: whether the public site stays password-gated.

### 87. Local snapshot of this tracker in the repo
*Setup · Medium priority · Quick · v3.8.0*

docs/TRACKER.md, written by scripts/write_tracker.py from a dump of this sheet. Nothing on the PC can fetch the sheet (no credentials there), so Claude refreshes it whenever the sheet changes or Austin asks. The sheet stays authoritative; the file is the git-tracked copy.

### 88. Processes: a shared engine for molecules that do their job
*Dynamics · High priority · Medium · v5.4.0*

Local only. Play, pause, slider, steps, and a line that always says how much it is slowed. Molecules move as rigid bodies from the time alone. Handles turning parts; sliding parts come with the next process. Rules M1 to M5 and scripts/check_process.py. Plan and measured numbers in docs/ANIMATION_PLAN.md, approach in the holocyte-animation skill. 60 frames a second on the PC; not measured on a real phone.

### 89. Process 1: the motor that turns a flagellum (E. coli)
*Dynamics · High priority · Large · v5.4.0*

Local only. Watch the motor turn, in Views and Animate: four steps. Real motor (PDB 8WO5, Salmonella) and drive units (8UCS, Clostridium) in place of gold rings, 163 turns per second as measured in swimming cells (Darnton 2007), shown 1,000 times slower. Filaments corrected to left-handed and 7.1 µm. Not shown: the cell body turning the other way, tumbling, motors around the whole cell. The neighbors' flagella stand still.

### 98. Large structures in every cell
*Viewer · High priority · Large · v5.3.0*

Local only. Tracks, motors, filaments, pores and other large structures in every cell, with buttons grouped under Cellular features. All browser checks pass. Known gaps: cilia of the lung cell without their 9+2 core, schematic nuclear pores, no keratin in the beta cell.

### 99. Cells added since v3.8: platelet, colon healthy and cancerous, Thermotoga maritima, plant, lung
*Human · High priority · Large · v5.2.2*

All on the public site. Each has its own page, tours, featured views and a page of the real data it is based on.

### 100. Quality requirements checked on every build
*Setup · High priority · Medium · v5.3.0*

docs/QUALITY.md: rules, the check for each, and a register of features. A new feature is finished when it has a rule, a check and a line there.

### 101. Page text, share picture and address for every cell, for search engines
*Sharing · Medium priority · Small · v5.2.3*

Finished on the local build, not deployed: waiting for Austin's OK.
