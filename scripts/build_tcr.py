"""Build 6JXR or 7PHR from the OPM-oriented PDB file (one per invocation)."""
import json
import sys
from pathlib import Path

import numpy as np

root = Path(__file__).resolve().parents[1]
lines = Path(sys.argv[1]).read_text().splitlines()
pdb = next(line[62:66].strip() for line in lines if line.startswith('HEADER'))
if pdb not in ('6JXR','7PHR') or 'bilayer thickness' not in lines[0]:
    raise ValueError('Expected an OPM-oriented 6JXR or 7PHR file')
bound = pdb == '7PHR'
half = float(lines[0].split(':')[1])/10
out = root/'viewer'/('tcr' if bound else 'tcr6')
out.mkdir(exist_ok=True)
traces = {}
for line in lines:
    if line.startswith('ATOM  ') and line[12:16].strip()=='CA':
        traces.setdefault(line[21], []).append([float(line[i:i+8])/10 for i in (30,38,46)])

types, shapes, instances = [], [], []


def add(name, points, color, structure, compartment):
    center = points.mean(axis=0)
    index = len(types)
    types.append(dict(id=index, name=name, color=color, structure=structure, placed=1,
                      kind='protein', compartment=compartment, membrane='pm',
                      sphere_offset=len(shapes), sphere_count=len(points)))
    shapes.extend([(*p, .34, 0) for p in points-center])
    instances.append((*center, 0, 0, 0, 1, index))


# Author chain IDs. One common rigid rotation takes the membrane normal to +Y.
chains = {
    'A': ('TCR α', [1,.45,.2]), 'B': ('TCR β', [1,.7,.26]),
    'C': ('CD3 γ', [.29,.66,.94]), 'D': ('CD3 δ', [.42,.49,.97]),
    'E': ('CD3 ε', [.49,.84,.98]), 'e': ('CD3 ε′', [.49,.84,.98]),
    'Z': ('CD3 ζ', [.71,.48,.95]), 'z': ('CD3 ζ′', [.84,.55,.91]),
    'H': ('MHC I heavy chain', [.36,.8,.58]), 'L': ('β2-microglobulin', [.69,.86,.45]),
    'P': ('Presented peptide', [1,.21,.45])
}
if not bound:
    chains = {chain:chains[other] for chain,other in zip('mngdfeab','ABCDEeZz')}
assert traces.keys() == chains.keys()

for chain, (name,color) in chains.items():
    points = np.asarray(traces[chain])[:,[1,2,0]]
    compartment = 'pMHC' if chain in 'HLP' else 'TCR' if chain in 'ABmn' else 'CD3'
    add(name, points, color, dict(source='PDB', id=pdb, chain=chain), compartment)
    inside = np.abs(points[:,1]) <= half
    if compartment != 'pMHC':
        assert points[:,1].min() < -half and points[:,1].max() > half
        types[-1]['provenance'] = {'Membrane placement': f'OPM prediction, {inside.sum()} Cα positions within ±{half} nm'}
    else:
        assert not inside.any()
        types[-1].pop('membrane')

library = root/'data/build/human_tcell/scene'
catalog = json.loads((library/'scene.json').read_text())['types']
residues = np.fromfile(library/'shapes_residue.bin', dtype='<f4').reshape(-1,5)
for gene, offset, color in [('CD8A',[7,0,0],[.15,.85,.87]), ('CD81',[-8,0,-1],[.81,.49,.54])]:
    model = next(t for t in catalog if t.get('gene') == gene)
    start, count = model['lod']['residue']
    points = residues[start:start+count,:3][:,[0,2,1]] * [1,1,-1] + offset
    add('CD8α' if gene == 'CD8A' else gene,points,color,model['structure'],'Neighbors')

bounds = [[-13,-6,-10],[13,16,10]]
scene = dict(format='holocyte-scene', version=2, scene_version='1.1', receptor_id=pdb, membrane_half_core_nm=half, built='2026-12-12',
             organism=dict(name='TCR–CD3 bound to peptide–MHC I · 7PHR'), receptor=True,
             caption='7PHR · Orange TCR αβ, blue and violet CD3, green MHC I and pink peptide. CD8α and CD81 are illustrative neighbors. Unresolved tails omitted.',
             bounds=bounds, region=dict(box=bounds), types=types,
             files=dict(instances='instances.bin', shapes='shapes.bin'), lods=[],
             counts=dict(instances=len(instances), shape_spheres=len(shapes)),
             membranes=[dict(id='pm',shape='plane',center=[0,0,0],axis=[0,1,0],
                             basis=[[1,0,0],[0,0,-1]],size=[26,20],thickness=4)],
             views=[dict(title='Full complex',target=[0,5,0],dist=38,text='7PHR · Eight receptor chains engage peptide–MHC I. Nearby CD8α and CD81 are placed for context.'),
                    dict(title='Peptide interface',target=[2.4,9.6,0],dist=17,text='Pink peptide between the antigen-presenting MHC I and the TCR variable domains.'),
                    dict(title='CD3 and membrane',target=[0,1,0],dist=26,cut=True,plane=3.7,text='The cut removes foreground lipids to reveal the transmembrane bundle.')])
if not bound:
    scene['organism']['name'] = 'TCR–CD3 · 6JXR'
    scene['caption'] = '6JXR · Orange TCR αβ, blue CD3 γε and δε, violet ζζ. CD8α and CD81 are illustrative neighbors. Unresolved tails omitted.'
    scene['views'][0].update(target=[0,3.5,0],dist=33,text=scene['caption'])
    scene['views'][1] = dict(title='Variable domains',target=[1.5,7.6,-1],dist=18,
                            text='The two orange TCR domains face outward. This structure has no bound peptide–MHC.')
scene['caption'] += f' OPM predicts a {2*half:.2f} nm hydrophobic core.'
scene['views'][2].update(plane=1.6,text=f'All eight receptor chains cross the OPM-predicted {2*half:.2f} nm hydrophobic core. The cut removes foreground lipids.')
(out/'scene.json').write_text(json.dumps(scene,indent=2)+'\n')
for name, data in [('instances',instances),('shapes',shapes)]:
    np.asarray(data,dtype='<f4').tofile(out/(name+'.bin'))
