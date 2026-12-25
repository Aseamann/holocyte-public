# Quality requirements

Every cell has to meet this list before it is called done, and every rebuild is checked against it.
Most of it is what Austin asked for while reviewing cells, so read it before starting one.

    .venv/bin/python scripts/check_quality.py              every cell, a few seconds
    .venv/bin/python scripts/check_quality.py colon        one cell
    .venv/bin/python scripts/check_quality.py --citations  also look every paper up
    python3 scripts/check_features.py /tmp/quality         in the browser, desktop and phone

`scripts/build_scene.py` runs the first one when a build finishes, and `scripts/build_site.sh` refuses to
package the public site if it fails.

**How a rule is checked** is in brackets. `auto` is a function in `scripts/check_quality.py`. A script name
is a browser check. `eye` means someone has to look, and records it in `config/quality_signoff.json` with the
date and what they saw. An eye rule nobody has signed is listed as open, never as passed.

**When a feature is added** give it a rule here, a check, and a place in the register at the end. The checker
compares the register with the controls in `viewer/index.html` and fails on any it does not know.
When Austin reports a problem, fix it on every cell it affects and add the rule that would have caught it.

## Grounded in data

- **D1** [eye] Outline, nucleus and organelles follow 3D microscopy of that cell type where it exists. Tissue around the cell does too.
- **D2** [auto] Every molecule names the structure it is drawn from.
- **D3** [auto] Abundances look like a proteome: the most common protein is at least 20 times the median. One published heart set failed this and would have made every protein equally common.
- **D4** [auto] A paper cited with a DOI has the author and year that DOI really has. Checked with `--citations`.
- **D5** [eye] Captions and docs say what is measured, what is drawn, and what species or sample it came from. A number is never called measured if it was chosen to look right.
- **D6** [auto] Proteins that work as complexes are drawn as complexes. A packed cell uses at least 20, a red cell at least 5.
- **D7** [eye] There is a side by side of the real data and the model, made from the source images, not from descriptions of them.
- **D8** [eye] Shares and sizes are measured over what was really imaged, leaving out blank borders, and cut-off objects are not used for sizes.
- **D9** [eye] A check of the model against data it was fitted to is described as a fit, not as agreement.
- **D10** [check_scene_budgets.py] Cells packed from authored parts hold the measured number of molecules in each compartment.
- **D11** [auto] A cell shown among cells placed from a scan is one of them: same rule for its outline (or an outline traced in that same scan), its own nucleus from the scan, and a volume that matches its protein counts.
- **D12** [auto] Proteins a config leaves out as blood, another tissue, another muscle or another life stage are gone from the built scene. Proteomes of whole tissue contain all of them. A new cell's list is read through by name before it is called done.
- **D13** [auto] A cell drawn with an outer envelope keeps the spacings it was measured at: the lattice the build lays down is within 0.3 nm of the published one, the two gaps and the sheet thickness are those of the config, and the cell's own plan says which envelope parts are drawn.

## Looks right

- **V1** [check_features.py] Nothing drawn around a cell is sliced open by the camera's near or far plane.
- **V2** [check_features.py] The cell being studied stays visible inside its surroundings. Tissue stays in place while you zoom in from its open side and fades out gradually only once the view is inside the cell. It is away in the views that show the cell alone.
- **V3** [eye] Compartments are filled at realistic density, with real contents and not one repeated placeholder grain.
- **V4** [check_membrane_seams.py] Membranes, canals and tubes join without gaps, shelves or loose ends.
- **V5** [eye] Things that touch in life meet cleanly. Nothing pokes through a neighbor, a vessel or a wall.
- **V6** [eye] Organelles are not lined up more neatly than in microscopy.
- **V7** [eye] Vessels, neighbors and tissue have the width and shape measured for that tissue.
- **V8** [check_labels.py] One label for a selected protein, and labels that hold still.
- **V9** [auto] A cell without a nucleus has no ER or Golgi unless its data says so.
- **V10** [check_scale_seams.py] Zooming in shows no seams, jumps or hard cuts between detail levels.
- **V11** [eye] It would hold up on the cover of Nature: composition, light and color chosen as an artist would.
- **V12** [auto] Anything ordered in life is built as a lattice at its measured spacing, continuous along its length, and not packed at random. Today that is the sarcomere and the insulin crystal.
- **V13** [check_features.py] A tour stop that cuts the cell keeps its subject on the visible side of the cut (measured in packed cells, looked at in hand-built ones), and anything a stop hides is back when the tour ends.
- **V14** [auto] T-tubules, droplets and other parts laid out inside a cell hold their measured share and size, and run into nothing. A T-tubule counts all the way out to its opening. Today that is the heart muscle cell.
- **V15** [check_features.py] The Golgi and the mitochondria stay outside the nucleus. Austin found the heart cell's Golgi 136 nm inside it.
- **V16** [auto] The fat in a droplet is packed at the density of the liquid, and no two molecules touch.
- **V17** [check_features.py] A cut through a fat droplet shows a flat face full of fat molecules, from close up to a view of the whole droplet. Austin asked for real molecules in the heart cell's droplets.

## Every cell has every feature

- **F1** [auto] A thumbnail, a plain name with no "(illustration)" tag, and a one-line description.
- **F2** [check_features.py] A guided tour, with an everyday caption for every stop in Normal mode.
- **F3** [check_tour_routes.py] Tours end by turning smoothly back to the front view, and stop when the cell is changed.
- **F4** [check_features.py] Featured Views: three or more, or every place its tour visits in a small cell.
- **F5** [check_features.py] Animations: camera journeys and single shots.
- **F6** [check_features.py] 3D surroundings that belong to that cell.
- **F7** [auto] A plain summary of what the protein does for at least 90% of the proteins whose job is known. The rest say that none is recorded. A name that only gives a sequence domain, such as DUF4914, counts as unknown.
- **F8** [auto] Backbone data, so cartoon, tube and surface styles work.
- **F9** [auto] Pathway walks: at least one route has three or more of its steps in the cell.
- **F10** [check_compartment_views.py] A working button for each compartment.
- **F11** [check_molecular_clicks.py] Double-clicking the cell away from any landmark lands on visible molecules.
- **F12** [auto] Cells with more than one state hold the same proteins in each, and open colored by change.
- **F13** [check_features.py] Switching state keeps the camera and swaps the tissue for the one that state lives in.
- **F14** [auto] A page of real data, reached from Real data in the toolbar: real microscopy beside the model at the same scale, where the two differ, what is drawn, and every source with its license. The public site carries it for each public cell. How to make one is in [EVIDENCE.md](EVIDENCE.md).
- **F15** [auto] The red cell can wear all four ABO blood types in place. Every band 3 carries one sugar chain, the chains touch nothing, and each type shows its own end sugars and no others, in the view, the legend and the labels. The camera stays when the type changes up close. The types to choose from come up with the blood type view and leave with it, as Austin asked.
- **F16** [check_features.py] A view about one molecule ends on a real copy of it: selected, on screen, and named in the caption, in every state of the cell. If the measurements put none in the patch drawn, one copy is placed and the caption says so. Austin found colon views that pointed at nothing in the healthy cell.
- **F17** [check_features.py] A picture can have a see-through or a white background, PNG or JPEG, and full proteins. The see-through one has clear and solid parts. A single molecule can be taken alone.

## Easy to use

- **U1** [check_features.py] Every visible control can be clicked with a pointer. Nothing sits on top of it.
- **U2** [check_features.py] Controls do not overlap at desktop, tablet, phone or landscape phone size.
- **U3** [check_features.py] The highlighted view button matches what is on screen.
- **U4** [check_features.py] Change cell marks the open cell as "You are here".
- **U5** [check_features.py] The floating legend describes the coloring in use.
- **U6** [eye] A non-biologist can follow the tour in Normal mode.
- **U7** [check_features.py] A new cell is no heavier than the heaviest one today: 1.6 million cell-scale beads and 1.1 million triangles around it. Speed on real phones has not been measured.
- **U8** [check_features.py] No errors in the page while any of this runs.
- **U9** [check_features.py] On a phone the panel can be dragged to any height, from its tabs alone up to just under the top buttons, and the cell stays centered in the space that is left.
- **U10** [check_features.py] A phone starts at the quality its hardware can carry: high on the newest, medium on those a few years old, low on the rest. If the picture still lags at the fewest pixels, the page goes one level down and remembers it. A choice made by hand is never overruled.
- **U11** [check_features.py] A zoom bar on every screen goes from a few molecules to the whole cell and its surroundings, by dragging, by keys and by its buttons. It closes in on what is in the middle of the view, and no control covers it.
- **U12** [check_features.py] Coloring by change runs from gray to red and from gray to blue, and a bigger change always stands further from gray.
- **U13** [check_features.py] The line that opens a cell's description on the public site can be reached, read and closed on every screen. The local build does not show it, so the check adds it.

## Working rules

- **R1** [auto] A cell stays marked `"local": true` until Austin approves it for the public site. The approved ones are listed in `config/quality_signoff.json`.
- **R2** [eye] Ask Austin before each deploy. Approval covers one.
- **R3** [auto] No host names, addresses, accounts or home folders in tracked files.
- **R4** [eye] A check that fails is fixed or reported. If one does not apply to a cell, the handoff says so by name. It is not recorded as passing.
- **R5** [auto] Cells being worked on are marked "Being built" in Change cell only while they are not there to open.
- **R6** [eye] The private repository is pushed and `docs/STATUS.md` has a dated handoff.
- **R7** [auto] A cell on the public site has its own page at `/cell/`, with counts that match the scene, and somebody who suggests it is told it is already there.

## Feature register

Each line is a feature and the ids of its controls in `viewer/index.html`.

- Choose a cell, and see which one is open: `cellBtn` `cells` `sceneSel`
- Vote for or suggest the next cell: `roadSec` `roadAdd` `btnSuggest` `sgKind` `sgName` `sgUse` `sgContact` `sgWebsite` `sgSend` `sgClose`
- Switch a cell between states, and see what changed and what treatment aims at: `stateRow` `changed` `changedSort` `treatment`
- Blood type of the red cell, one at a time or all four side by side, offered while a view of the sugars is open: `stateRow`
- Read about the cell on the public site: the "About this cell" line that `deploy/site/gate.py` fills in
- Toolbar over the cell: `qInfo` `qData` `qTour` `qLabels` `qPhoto` `qLegend` `panelToggle`
- Zoom bar, drag or tap: `zoomIn` `zoomTrack` `zoomOut`
- Normal and Advanced: `modeRow`
- Panel height on a phone, by dragging, tapping or arrow keys: `panelGrip`
- About, help and first steps: `about` `btnHelp` `helpClose` `btnTour` `tourSkip` `tourTry` `tourBack` `tourNext` `btnHideUI`
- Guided tour: `ctPrev` `ctPlay` `ctNext` `ctExit`
- Pathway walks: `routeSec` `rtPrev` `rtNext` `rtExit` `pwSec` `pwTop` `pwSearch`
- Views, Featured Views and saved views: `btnRegion` `saveView` `savedViews` `loadView` `removeView`
- Surroundings: `surroundings` `fitVessel` `returnCell` `infectionLabels`
- Focus box: `btnFocusBox` `btnFocusVirus` `btnFocusClear`
- Cutting: `clipOn` `slabOn` `wholeOn` `clipAxis` `clipPos` `slabTh`
- Search and compartments: `search` `compSec` `compAll`
- A selected protein, its function and its look: `info` `infoClose` `shapeTint` `shapeCol` `shapeScope` `shapeReset` `btnFocus` `btnIsolate` `allShape`
- One protein alone: `btnAlone` `soloBg` `soloBack`
- Pictures from the browser: `btnPicture` `shotClose` `shotFull` `shotFog` `shotOnly` `shotLabels` `shotScale` `shotGo` `picShare` `picCopy` `picClose`
- Structure comparison, complexes and a visitor's own protein: `compare` `spikes` `complexFilter` `complexBtn` `guestFile` `guestMove` `guestFind` `guestClear` `guestColor` `guestReset` `guestX` `guestY` `guestZ` `guestPitch` `guestYaw` `guestRoll`
- Coloring, art style and labels: `colorMode` `styleSel` `labelMode` `keyAngle` `studioEV` `scatter` `bounce` `exposure`
- Membrane and quality: `lipidsOn` `glycansOn` `lipidDensity` `quality` `statsOn`
- Animations and recording: `animSec` `moviePreset` `btnPlay` `btnRecord` `endRecording` `movieSeek` `keyDur` `keyLoop` `movieHD` `movieRender` `btnKey` `btnKeysCopy` `btnKeysLoad` `btnKeysClear` `vidClose`
- Motion: `turntable` `rock` `motion`
- Membrane dynamics: `dynSec` `dynOn` `dynRafts` `dynRate` `dynLsd` `dynSpeed`
- Renders on the PC, local build only: `renderSec` `rRes` `rSamples` `rStyle` `autoDetail` `btnRender` `btnRenders` `rtrayClear` `rtrayToggle` `rtrayHide` `rvClose`
- Local files: `fileInput` `dirInput`
