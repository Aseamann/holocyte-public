#!/usr/bin/env python3
"""Write viewer/routes.json: ordered, plain-language walks through well-known pathways.

Each step names the genes or models that can fill it. The viewer picks the first that a scene
contains and says so when a step has no model in that cell. Order and chemistry follow the
textbook account linked from each route. The walk shows sequence, not timing or physical channeling.

    python scripts/build_routes.py            writes the file and prints coverage per scene
"""
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
R = 'https://reactome.org/content/detail/'


def step(title, text, genes='', name='', view=''):
    out = dict(t=title, x=text)
    if genes:
        out['g'] = genes.split()
    if name:
        out['n'] = name
    if view:
        out['v'] = view   # a featured view that shows this drawn layer best
    return out


ROUTES = [
 dict(id='glycolysis', name='Getting energy from sugar', tech='Glycolysis', url=R+'R-HSA-70171',
  plain='Ten quick steps split one sugar molecule in two and save some of its energy as ATP.', steps=[
  step('Sugar comes in', 'This gate in the cell skin lets glucose, a simple sugar, into the cell.', 'SLC2A1 SLC2A3'),
  step('Trap the sugar', 'Hexokinase adds a phosphate tag to glucose. The tagged sugar cannot leave the cell. This costs one ATP.', 'HK1 HK2 GCK', '^(Glucokinase|PTS system.*(glucose|fructose)|Phosphoenolpyruvate-protein phosphotransferase)'),
  step('Rearrange it', 'This enzyme swaps a few atoms around, so the sugar can later be split evenly.', 'GPI PGI PGIB', '^Glucose-6-phosphate isomerase'),
  step('Commit', 'A second phosphate is added, at the cost of another ATP. This is the main control point. The cell slows it down when energy is plentiful.', 'PFKP PFKL PFKM PFKA', '6-phosphofructokinase'),
  step('Split it in two', 'Aldolase cuts the sugar into two smaller pieces.', 'ALDOA ALDOC FBAB FBA8 FBA6 FBA5 FBA4 FBA', '[Ff]ructose-bisphosphate aldolase'),
  step('Match the halves', 'The two pieces are not quite the same. This enzyme converts one into the other, as fast as physics allows.', 'TPI1 TPIA CTIMC', '^Triosephosphate isomerase'),
  step('Take the first energy', 'GAPDH strips off high-energy electrons and loads them onto a carrier called NADH.', 'GAPDH GAPA GAPC1 GAPC2', '^Glyceraldehyde-3-phosphate dehydrogenase'),
  step('First ATP back', 'This enzyme moves a phosphate onto ADP to make ATP. The early costs are now paid back.', 'PGK1 PGK PGK3', '^Phosphoglycerate kinase'),
  step('Shift the tag', 'The remaining phosphate is moved to a new spot, ready for the next step.', 'PGAM1 GPMI', '[Pp]hosphoglycerate mutase'),
  step('Remove water', 'Enolase pulls out a water molecule. That leaves the phosphate loaded like a spring.', 'ENO1 ENO2 ENO LOS2', '^(Alpha-|Gamma-)?[Ee]nolase'),
  step('Second ATP', 'Pyruvate kinase releases the spring and makes more ATP. What is left is pyruvate.', 'PKM PKLR PYKF', '^Pyruvate kinase'),
  step('Recycle the carrier', 'When oxygen is short, this enzyme empties the NADH carrier so the process can keep running. It makes lactate.', 'LDHA LDHB LDH', '^L-lactate dehydrogenase')]),
 dict(id='tca', name='The energy wheel', tech='Pyruvate oxidation and the citric acid cycle', url=R+'R-HSA-71403',
  plain='Inside mitochondria, a loop of reactions strips the last energy out of food.', steps=[
  step('Enter the mitochondrion', 'This large machine turns pyruvate, the end product of sugar splitting, into a two-carbon fuel. It releases the first carbon dioxide you breathe out.', 'PDHA1 PDHB'),
  step('Start the wheel', 'Citrate synthase joins the two-carbon fuel to a four-carbon partner. That makes citrate, the acid in lemons.', 'CS', '^Citrate synthase'),
  step('Tidy up', 'Aconitase moves one group on the citrate so that the next enzyme can work on it.', 'ACO2', '^Aconitate hydratase, mito'),
  step('Energy and CO₂', 'Isocitrate dehydrogenase takes off electrons and releases carbon dioxide.', 'IDH3A IDH2'),
  step('More energy and CO₂', 'A second release of carbon dioxide. The electrons go to a carrier, NADH.', 'OGDH DLST'),
  step('A direct payment', 'This step makes one energy molecule on the spot.', 'SUCLG1 SUCLA2'),
  step('Join the next system', 'This enzyme belongs to two pathways. It works in the wheel and also feeds electrons into the inner membrane.', 'SDHA'),
  step('Add water', 'Fumarase adds a water molecule.', 'FH FUM2', '^Fumarate hydratase'),
  step('Back to the start', 'The last enzyme rebuilds the four-carbon partner. The wheel can turn again.', 'MDH2', '^Malate dehydrogenase, mito')]),
 dict(id='respiration', name='How cells make ATP', tech='Oxidative phosphorylation', url=R+'R-HSA-163200',
  plain='Mitochondria use electrons from food to pump protons, then let them flow back through a tiny turbine.', steps=[
  step('Take the electrons', 'Complex I receives electrons from food and uses their energy to pump protons across the inner membrane.', 'NDUFS1'),
  step('A side entrance', 'Complex II adds more electrons. It does not pump protons itself.', 'SDHA', '^Succinate dehydrogenase'),
  step('Pass them on', 'Complex III hands the electrons on and pumps more protons.', 'UQCRC1', 'complex III dimer'),
  step('The shuttle', 'Cytochrome c is a small red protein. It ferries electrons one at a time.', 'CYCS', '^Cytochrome c$'),
  step('Meet the oxygen', 'Complex IV gives the electrons to oxygen and makes water. This is why you need to breathe.', 'COX4I1', 'Cytochrome bo3 oxidase'),
  step('The turbine', 'Protons rush back through ATP synthase and turn it like a water wheel. Each turn makes about three ATP.', 'ATP5F1A ATPA', '^ATP synthase'),
  step('Ship it out', 'This gate swaps finished ATP for used ADP, so the rest of the cell can spend it.', 'SLC25A5 SLC25A6 SLC25A4', '^ADP/ATP translocase')]),
 dict(id='protein', name='Building a protein', tech='Translation and folding', url=R+'R-HSA-72766',
  plain='Follow a genetic message as it is read and turned into a working protein.', steps=[
  step('Copy the gene', 'RNA polymerase reads DNA and writes a working copy in RNA.', 'POLR2A POLR2B RPOB RPOC'),
  step('Protect the message', 'This protein coats the tail of the message so it lasts longer and is read more often.', 'PABPC1 PAB8'),
  step('Untangle it', 'This enzyme straightens out knots in the message so it can be read.', 'EIF4A1 EIF4A2 TIF4A-1 INFB'),
  step('Deliver a building block', 'This carrier brings the next amino acid, the building block of proteins, to the ribosome.', 'EEF1A1 EEF1A2 TUFA', '^Elongation factor (1-alpha|Tu$)'),
  step('Join them up', 'The ribosome checks each building block against the message and links it to the growing chain.', '', '^(80S|70S) ribosome|^ER-bound ribosomes'),
  step('Move along', 'This protein shifts the ribosome forward by one step. Then the next block can come in.', 'EEF2 FUSA LOS1', '^Elongation factor (2|G)'),
  step('Help it fold', 'Heat shock protein 70 holds the new chain and stops it sticking to its neighbors.', 'HSPA8 HSPA1A DNAK HSP70-1', '^(Heat shock (cognate )?7[01] kDa|Chaperone protein DnaK)'),
  step('A private chamber', 'Some proteins can only fold inside a closed barrel like this one.', 'CCT1 TCP1 CCT2', 'TRiC|GroEL|chaperonin')]),
 dict(id='clot', name='Plugging a leak', tech='Platelet adhesion, activation and aggregation', url=R+'R-HSA-76002',
  plain='A vessel tears. Follow how a platelet catches on, raises the alarm and ties itself to its neighbors.', steps=[
  step('Catch the wall', 'This receptor snags a sticky protein on the torn vessel wall. It slows the platelet down as it rushes past.', 'GP1BA GP1BB', '^Glycoprotein Ib-IX'),
  step('Feel the collagen', 'Collagen is normally hidden behind the vessel lining. Touching it tells this receptor that the wall is open.', 'GP6'),
  step('Release calcium', 'This channel lets calcium flood out of its store. Calcium is the alarm inside the platelet.', 'ITPR1 ITPR2 STIM1'),
  step('Pass the signal', 'This small switch turns on and carries the message to the grip.', 'RAP1B'),
  step('Switch on the grip', 'Kindlin and talin push on the tail of the grip from the inside.', 'FERMT3'),
  step('Open the grip', 'The integrin unfolds and can now hold on. A resting platelet carries it closed, as drawn here.', 'ITGA2B', '^Integrin alphaIIb'),
  step('Tie together', 'Fibrinogen is a rope with a handle at each end. It links the grips of two platelets.', 'FGB', '^Fibrinogen'),
  step('Call for more', 'This enzyme starts making thromboxane, a signal that wakes up other platelets. Aspirin blocks it.', 'PTGS1'),
  step('Pull tight', 'Myosin pulls on actin and squeezes the plug.', 'MYH9', '^Nonmuscle myosin')]),
 dict(id='heartbeat', only=['cardiomyocyte'], name='One heartbeat', tech='Excitation-contraction coupling', url=R+'R-HSA-390522',
  plain='An electric signal arrives and the cell squeezes. Follow the calcium in, and back out again.', steps=[
  step('The signal comes in', 'The electric signal opens this gate in the cell skin, and a little calcium enters.', 'CACNA1C', '^L-type calcium channel'),
  step('Open the floodgates', 'That little calcium opens this much larger gate on the calcium store. Far more pours out.', 'RYR2', '^Ryanodine receptor'),
  step('Uncover the track', 'Calcium lands on troponin, which rolls a long protein aside. Now the thin thread can be grabbed. Here it is drawn at rest, still covered.', '', '^Thin filament'),
  step('Pull', 'Myosin arms on the thick thread reach out, grab and pull. Each pull uses one ATP.', '', '^Thick filament'),
  step('Hold the ends', 'These ties anchor the thin threads, so the pull is passed along the whole cell.', 'ACTN2', '^Alpha-actinin'),
  step('Spring back', 'Titin was squeezed like a spring. It helps the cell lengthen again.', 'TTN', '^Titin'),
  step('Refill the store', 'This pump puts the calcium back into its store. That ends the squeeze.', 'ATP2A2'),
  step('The pump brake', 'Phospholamban slows that pump down. Adrenaline releases the brake, so the heart can beat faster.', 'PLN'),
  step('Send the rest out', 'This exchanger pushes the calcium that came in back out of the cell.', 'SLC8A1'),
  step('Recharge', 'Creatine kinase tops up ATP right where it is used, in time for the next beat.', 'CKM CKMT2')]),
 dict(id='insulin', only=['beta_cell'], name='From sugar to insulin', tech='Glucose-stimulated insulin secretion', url=R+'R-HSA-422356',
  plain='Sugar rises after a meal. Follow how this cell notices, and how insulin gets out.', steps=[
  step('Sugar comes in', 'Glucose slips from the blood into the cell through this gate.', 'SLC2A1 SLC2A2'),
  step('Taste the sugar', 'Glucokinase tags glucose with a phosphate. The more sugar there is, the faster it works, so this step is how the cell measures sugar.', 'GCK'),
  step('Burn it', 'This large machine sends what is left of the sugar into the energy wheel inside a mitochondrion.', 'PDHA1 PDHB'),
  step('Make ATP', 'The turbine turns that energy into ATP. More sugar means more ATP.', 'ATP5F1A', '^ATP synthase'),
  step('Close the gauge', 'ATP shuts this potassium channel. Charge builds up and the voltage across the skin jumps.', 'KCNJ11', '^KATP channel'),
  step('Let calcium in', 'The jump in voltage opens this gate, and calcium rushes in next to the waiting granules.', 'CACNA1D', '^L-type calcium channel'),
  step('Feel the calcium', 'This protein on the granule senses calcium and starts the release.', 'SYT7 SYT5'),
  step('Zip up', 'VAMP2 on the granule winds together with two partners in the outer skin, syntaxin and SNAP25. That pulls the two membranes into one.', 'VAMP2 STX1A SNAP25'),
  step('Release insulin', 'The crystal meets the blood and falls apart. Single insulin molecules travel through the body and tell it to take sugar in.', '', '^Insulin hexamer')]),
 dict(id='hydrogen', only=['tmaritima'], name='From sugar to hydrogen gas', tech='Sugar fermentation to H2 in Thermotoga maritima', url='https://www.genome.jp/pathway/tma00010',
  plain='This cell breathes no oxygen. It takes sugar apart and dumps the leftover electrons as hydrogen gas, which bubbles away.', steps=[
  step('Catch the sugar', 'Sugar from plant matter is caught outside the cell and handed to a gate in the membrane. These catchers are used as the sensing part of laboratory sugar detectors.', '', '^Maltose ABC transporter, periplasmic'),
  step('Cut up the chain', 'Enzymes carried on the sheath and inside the cell cut long plant sugars into single units.', '', '^(Endo-1,4-beta-xylanase|Alpha-glucosidase$)'),
  step('Trap it inside', 'A phosphate tag is added so the sugar cannot leave again.', '', '^Glucose-6-phosphate isomerase'),
  step('Commit', 'A second phosphate is added. From here the sugar is going to be split, whatever else happens.', '', '^ATP-dependent 6-phosphofructokinase'),
  step('Split it in two', 'Aldolase cuts the six-carbon sugar into two three-carbon pieces.', '', '^Fructose-bisphosphate aldolase'),
  step('Take the electrons', 'This enzyme, the most common protein in the cell, strips high-energy electrons off and loads them onto a carrier.', '', '^Glyceraldehyde-3-phosphate dehydrogenase'),
  step('Collect the ATP', 'One protein does two jobs here: it collects the energy as ATP and rearranges the other piece so it can follow.', '', '^Bifunctional PGK'),
  step('Last squeeze', 'Removing water loads the remaining phosphate like a spring, and the next step spends it on ATP.', '', '[Ee]nolase'),
  step('Hand over to ferredoxin', 'This large machine takes the last carbon dioxide off and passes the electrons to ferredoxin, a tiny iron-sulfur carrier.', '', '^Pyruvate synthase subunit'),
  step('The carrier', 'Ferredoxin is one of the smallest proteins in the cell and carries electrons from one enzyme to the next.', '', '^Ferredoxin$'),
  step('Make hydrogen', 'This hydrogenase takes electrons from ferredoxin and from the other carrier at the same time, and puts them on protons. Hydrogen gas leaves the cell.', '', '[Hh]ydrogenase'),
  step('Or dump it as lactate', 'When hydrogen builds up, the cell empties its carriers by making lactate instead.', '', '^L-lactate dehydrogenase')]),
 dict(id='secretion', name='From gene to delivery', tech='The secretory pathway', url=R+'R-HSA-199977',
  plain='Proteins that leave the cell, or live in its skin, take this route through the ER and Golgi.', steps=[
  step('Read the message', 'A ribosome sits on the ER and begins to build the protein.', '', '^(80S|ER-bound) ribosome|80S ribosome'),
  step('Thread it in', 'The new chain is fed through this channel into the ER.', 'SEC61A1'),
  step('Cut the address tag', 'Signal peptidase removes the short tag that brought the protein here.', 'SPCS2 SEC11A SPCS3', '^Signal peptidase'),
  step('Add sugar', 'This machine attaches a branched sugar to the chain. It helps the protein fold and stay stable.', 'STT3A RPN1 DDOST', '[Oo]ligosaccharyltransferase'),
  step('Keep it from clumping', 'BiP holds sticky parts of the chain until they are folded away.', 'HSPA5', 'BiP'),
  step('Lock the shape', 'Disulfide isomerase forms strong links between parts of the protein.', 'P4HB PDIA3'),
  step('Quality check', 'Calnexin holds on to proteins that have not folded properly yet.', 'CANX'),
  step('Pack it for transport', 'This cargo receptor helps gather finished proteins into bubbles bound for the Golgi.', 'LMAN1 SEC23A TFG'),
  step('Through the Golgi', 'Bubbles with this coat carry material back, so the ER does not run short of parts.', 'COPA COPB1 COPE', 'coatomer')]),
 dict(id='tcr', name='Sounding the alarm', tech='T cell receptor signaling', url=R+'R-HSA-202403',
  plain='What happens inside a T cell in the first minute after it finds a sick cell.', steps=[
  step('Spot the problem', 'The receptor recognizes a scrap of foreign protein on another cell.', 'CD3E TRAC TRBC1', 'TCR|T cell receptor'),
  step('A second look', 'CD8 steadies the contact by gripping the holder of the scrap.', 'CD8A'),
  step('Flip the first switch', 'LCK sits just under the skin and adds phosphate tags to the tail of the receptor.', 'LCK'),
  step('Pass it on', 'ZAP70 lands on those tags and becomes active.', 'ZAP70'),
  step('Build a hub', 'LAT is a scaffold. Once tagged, it gathers many signaling proteins in one place.', 'LAT'),
  step('Add adaptors', 'GRB2 is a connector with no activity of its own. It plugs one protein into another.', 'GRB2 LCP2'),
  step('Release calcium', 'This enzyme cuts a membrane fat into two messengers. One of them releases stored calcium.', 'PLCG1'),
  step('Read the calcium', 'Calmodulin binds calcium and changes shape. That switches on its partners.', 'CALM1 CALM3 CALM2'),
  step('Free the messenger', 'Calcineurin removes tags from a protein that is waiting to enter the nucleus. Some transplant drugs block this step.', 'PPP3CA PPP3R1'),
  step('Relay to the nucleus', 'MAP kinases carry a second alarm to the nucleus, where new genes are switched on.', 'MAPK1 MAPK3')]),
 dict(id='killing', only=['tcell'], name='How a T cell kills', tech='Perforin and granzyme pathway', url=R+'R-HSA-5620971',
  plain='A T cell stores its weapons in packets and releases them only into the gap with a target.', steps=[
  step('Safe storage', 'This sugar-covered protein keeps the weapons packed tightly and inactive.', 'SRGN'),
  step('Punch holes', 'Perforin opens pores in the skin of the target cell.', 'PRF1'),
  step('Send in the cutter', 'Granzyme B enters through those pores. It switches on the machinery a cell uses to take itself apart.', 'GZMB'),
  step('A second cutter', 'Granzyme A damages the target in a different way, so escape is harder.', 'GZMA GZMK'),
  step('Burst bacteria', 'Granulysin can also kill microbes hiding inside the target.', 'GNLY')]),
 dict(id='antigen', name='Showing what is inside', tech='Antigen processing and presentation on MHC class I', url=R+'R-HSA-983169',
  plain='Every cell displays samples of its own proteins, so T cells can check that nothing is wrong.', steps=[
  step('Start the tag', 'This enzyme activates ubiquitin, a small label that marks proteins for recycling.', 'UBA1'),
  step('Carry the tag', 'A second enzyme carries the label to the protein that is due for recycling.', 'UBE2N UBE2D3 UBE2L3 UBE2V1'),
  step('Pull it out', 'This ring-shaped motor pulls tagged proteins out of larger structures.', 'VCP'),
  step('Shred it', 'The proteasome cuts the protein into short scraps.', 'PSMA1 PSMD1', '26S proteasome|20S proteasome'),
  step('Pump scraps into the ER', 'TAP moves the scraps into the ER.', 'TAP1 TAP2'),
  step('Trim to fit', 'An enzyme trims each scrap to the right length.', 'ERAP1 PDIA3'),
  step('Display it', 'MHC class I holds one scrap and carries it to the cell surface for T cells to read.', 'HLA-A HLA-B B2M', 'MHC')]),
 dict(id='actin', name='How cells push forward', tech='Actin filament growth', url=R+'R-HSA-2029482',
  plain='Cells move by building thin fibers at the front and taking them apart at the back.', steps=[
  step('The brick', 'Actin is the building block. The cell keeps a large supply ready.', 'ACTB ACTG1'),
  step('Load it', 'Profilin prepares each actin and delivers it to the growing end.', 'PFN1'),
  step('Give the order', 'This protein tells the branching machine where to start.', 'WAS WASL CYFIP1'),
  step('Start a branch', 'ARP2/3 sticks to a fiber and starts a new one from its side.', 'ACTR2 ARPC2', 'Arp2/3'),
  step('Stop the growth', 'Capping protein seals the end when a fiber is long enough.', 'CAPZB CAPZA1'),
  step('Tie fibers together', 'Actinin links fibers into bundles.', 'ACTN4 ACTN1'),
  step('Take it apart', 'Cofilin cuts old fibers so the bricks can be used again.', 'CFL1')]),
 dict(id='collagen', only=['fibroblast'], name='Spinning collagen', tech='Collagen biosynthesis', url=R+'R-HSA-1650814',
  plain='Skin cells build the strongest rope in your body. The process needs vitamin C.', steps=[
  step('Prepare the chain', 'This enzyme modifies the new chain so three of them can lock together. It needs vitamin C, which is why sailors without it got scurvy.', 'P4HA2 P4HA1 P4HB'),
  step('Add anchor points', 'This enzyme prepares the spots where fibers will later be tied to each other.', 'PLOD1 PLOD2'),
  step('Speed up folding', 'This helper turns stiff joints in the chain so it can fold in reasonable time.', 'PPIB'),
  step('Hold the rope straight', 'HSP47 clamps onto the finished rope and stops it unraveling on the way out.', 'SERPINH1'),
  step('Outside the cell', 'Collagen ropes line up outside the cell and form striped fibers.', 'COL1A1', '[Cc]ollagen'),
  step('Glue the cell on', 'Fibronectin connects collagen to the cell.', 'FN1'),
  step('Hold tight', 'Integrins reach through the cell skin and grip the fibers outside.', 'ITGB1 ITGA2 ITGA5')]),
 dict(id='oxygen', only=['rbc'], name='Carrying oxygen', tech='Gas exchange in red blood cells', url=R+'R-HSA-1480926',
  plain='Red cells pick up oxygen in the lungs, drop it in the body and bring carbon dioxide back.', steps=[
  step('Hold the oxygen', 'Hemoglobin picks up four oxygen molecules in the lungs and lets go of them where they are needed.', 'HBA1 HBB'),
  step('Loosen the grip', 'This enzyme makes a small molecule that helps hemoglobin let go. The body makes more of it at high altitude.', 'BPGM'),
  step('Deal with CO₂', 'Carbonic anhydrase turns carbon dioxide into a form that dissolves in blood. It is among the fastest enzymes known.', 'CA1 CA2'),
  step('Send it out', 'Band 3 trades that dissolved form for chloride through the cell skin.', 'SLC4A1'),
  step('Keep the balance', 'Water moves through these channels so the cell does not burst.', 'AQP1'),
  step('Prevent rust', 'Oxygen can damage a cell. This enzyme destroys harmful peroxide.', 'CAT PRDX2'),
  step('Stay flexible', 'Spectrin forms the springy net that lets the cell squeeze through narrow vessels.', 'SPTA1 SPTB')]),
 dict(id='synapse', name='Passing a message', tech='Glutamatergic synaptic transmission', url=R+'R-HSA-112314',
  plain='How one brain cell speaks to the next, in about a thousandth of a second.', steps=[
  step('Power the packet', 'This pump charges up each bubble with protons. The charge is used to load it.', '', '^Vesicle V-ATPase'),
  step('Fill it', 'This transporter uses the charge to pack the bubble with glutamate, the message.', '', '^Vesicular glutamate transporter'),
  step('The signal arrives', 'An electric pulse opens this gate and calcium rushes in.', '', 'calcium channel'),
  step('Feel the calcium', 'Synaptotagmin senses calcium and gives the signal to release.', '', '^Synaptotagmin'),
  step('Zip and open', 'This protein zips together with partners on the cell skin. That pulls the bubble open.', '', '^Synaptobrevin'),
  step('Cross the gap', 'Glutamate spills into the gap and drifts across.', '', '^Glutamate$', 'Across the cleft'),
  step('Catch the message', 'AMPA receptors open when glutamate lands on them. The second cell starts to respond.', '', '^AMPA receptor'),
  step('Notice a strong signal', 'NMDA receptors open only when the signal is strong. They let in calcium.', '', '^NMDA receptor'),
  step('Remember it', 'CaMKII is switched on by that calcium and can stay on. It helps turn a brief signal into a lasting memory.', '', '^CaMKII'),
  step('Hold more receptors', 'PSD-95 keeps receptors in place. A synapse with more of them is stronger.', '', '^PSD-95')]),
 dict(id='photosynthesis', name='From sunlight to sugar', tech='Photosynthesis', url='https://pdb101.rcsb.org/motm/59',
  plain='Follow the energy of light through the machines of a chloroplast.', steps=[
  step('Catch the light', 'These proteins are full of green chlorophyll. They work like an antenna and pass the energy inward.', '', '^Light-harvesting complex II'),
  step('Split water', 'Photosystem II uses the energy to split water. The oxygen it releases is the oxygen you breathe.', '', '^Photosystem II'),
  step('Pump protons', 'This complex passes electrons along and pumps protons into the sac.', '', '^Cytochrome b6f'),
  step('The blue shuttle', 'Plastocyanin is a small copper protein. It ferries electrons to the next machine.', '', '^Plastocyanin'),
  step('A second boost', 'Photosystem I uses another bit of light to raise the energy again.', '', '^Photosystem I with'),
  step('Pass on the power', 'Ferredoxin carries the high-energy electrons away, where they are used to make sugar.', '', '^Ferredoxin'),
  step('The turbine', 'Protons flow back out through ATP synthase and make ATP.', '', '^Chloroplast ATP synthase'),
  step('Build the sugar', 'Rubisco attaches carbon dioxide from the air to a sugar. ATP and electrons from the earlier steps drive this work.', '', '^Rubisco'),
  step('Ship it out', 'This gate sends finished sugar out of the chloroplast.', '', '^Triose phosphate translocator')]),
 dict(id='wall', name='Fiber: made and unmade', tech='Cellulose synthesis and enzymatic breakdown', url='https://pdb101.rcsb.org/motm/281',
  plain='A plant spins cellulose fiber. A fungus takes it apart. People use the same enzymes to make fuel.', steps=[
  step('Spin the fiber', 'This machine joins sugars into chains and pushes them out through the cell skin.', '', '^Cellulose synthase'),
  step('A finished fiber', 'Many chains stick together side by side. The result is strong for its weight and hard to break down.', '', '^(Cellulose microfibril|Exposed cellulose|Cellulose Iβ fiber)', 'From fiber to fuel'),
  step('Make a start', 'A cutting enzyme from a fungus, Cel5A, snips a chain in the middle and creates loose ends.', '', '^Cel5A'),
  step('Pull and snip', 'Cel7A holds a loose end, pulls the chain into a tunnel and cuts off two sugars at a time.', '', '^Cel7A catalytic'),
  step('Hold on', 'A small foot with a flat, sticky side keeps the enzyme on the fiber.', '', '^Cellulose-binding module|Cel7A binding'),
  step('Finish the job', 'Beta-glucosidase splits each pair into single sugars. Yeast can turn these into ethanol.', '', '[Bb]eta-glucosidase')]),
 dict(id='clone', only=['ecoli'], name='From gene to glow', tech='Recombinant protein expression', url='https://www.genome.gov/genetics-glossary/Plasmid',
  plain='How a bacterium is asked to make a protein it never had.', steps=[
  step('A loop of DNA', 'Scientists place a gene in a small ring of DNA, called a plasmid, and give it to the cell.', '', '^Plasmid$', 'Two envelopes, one cell'),
  step('The new gene', 'This section holds the added instructions.', '', '^Plasmid insert', 'A borrowed gene'),
  step('Copy it to RNA', 'RNA polymerase reads the gene and writes a message.', 'RPOB RPOC RPOA'),
  step('Read the message', 'Ribosomes read the message and build the protein.', '', '^70S ribosome'),
  step('Help it fold', 'Trigger factor waits at the exit of the ribosome and shields the new chain.', 'TIG'),
  step('It glows', 'Green fluorescent protein folds into a barrel and starts to glow by itself.', '', '^Green fluorescent')]),
 dict(id='maltose', name='How a bacterium eats', tech='Maltose uptake', url='https://pdb101.rcsb.org/motm/115',
  plain='Food has to pass two skins and the space between them.', steps=[
  step('Through the outer skin', 'This three-part pore lets a sugar called maltose drift in.', '', '^Maltoporin'),
  step('Catch it', 'A binding protein closes around the sugar like a clam and carries it across.', '', '^Maltodextrin-binding'),
  step('Pump it inside', 'This machine spends ATP to push the sugar through the inner skin.', '', '^Maltose transporter')]),
 dict(id='infection', name='How the virus takes over', tech='SARS-CoV-2 life cycle', url='https://pdb101.rcsb.org/learn/flyers-posters-and-calendars/flyer/sars-cov-2-genome-and-proteins',
  plain='Follow the virus from landing on the cell to building copies of itself.', steps=[
  step('The key', 'A spike on the virus drifts toward the cell.', '', '^Spike trimer'),
  step('Find the lock', 'The spike binds to ACE2, a protein on the surface of airway cells.', '', '^ACE2'),
  step('Break in', 'The two skins merge and open a hole.', '', '^Fusion pore', 'Membrane fusion'),
  step('Deliver the plans', 'The RNA slips into the cell.', '', '^Released viral RNA', 'Membrane fusion'),
  step('Hijack the factory', 'The ribosomes of the cell read the RNA and build viral proteins.', '', '^80S ribosome \\(human\\)$'),
  step('Wrap the copies', 'This protein packs new RNA into a tight bundle.', '', '^Nucleoprotein clusters'),
  step('Bud off', 'New viruses form at a membrane inside the cell and leave in small bubbles.', '', '^Assembling particle', 'Assembly · ERGIC')]),
]


def resolve(s, types):
    pat = re.compile(s['n'], re.I) if s.get('n') else None
    for g in s.get('g', []):
        for i, t in enumerate(types):
            if t.get('placed', 1) and (t.get('gene') or '').upper() == g:
                return i
        for i, t in enumerate(types):
            if any((c.get('gene') or '').upper() == g for c in t.get('components') or []):
                return i
    if pat:
        for i, t in enumerate(types):
            if pat.search(t['name']):
                return i
    return None


def main():
    out = ROOT/'viewer/routes.json'
    out.write_text(json.dumps(dict(
        about='Ordered plain-language walks. Written by scripts/build_routes.py.', routes=ROUTES),
        ensure_ascii=False, indent=1)+'\n')
    for sc in json.loads((ROOT/'viewer/scenes.json').read_text())['scenes']:
        types = json.loads((ROOT/'viewer'/sc['path']/'scene.json').read_text())['types']
        print('\n'+sc['name'])
        for r in ROUTES:
            if sc['id'] not in r.get('only', [sc['id']]):
                continue
            hit = [resolve(s, types) for s in r['steps']]
            n = sum(h is not None for h in hit)
            if n >= 3 and n/len(hit) >= .58:
                miss = [s['t'] for s, h in zip(r['steps'], hit) if h is None]
                print(f"  {r['id']:15} {n}/{len(hit)}", ' | '.join(types[h]['name'][:22] for h in hit if h is not None)[:330], '| no model:', miss)


if __name__ == '__main__':
    main()
