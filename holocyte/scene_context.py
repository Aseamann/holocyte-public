"""Describe authored envelopes in the same world frame as the molecular templates."""
import json
from pathlib import Path
import sys
import tomllib

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
from holocyte.region import Region
from holocyte.scene_region import context_spec


FINE = {'Wall microfibrils','Cellulose','Exposed cellulose','Cellulose crystal','Hemicellulose','Pectin','Callose',
        'Chain in the tunnel','Flexible linker','Linker sugars','Released sugars','Glucose',
        'Doorway membrane','Neighbor membrane','Desmotubule','Cortical ER',
        'Neighbor cytoplasm','Surface cytoplasm','Neurofilaments','Transport vesicle lining','Motor proteins'}


def attach_context(scene, config):
    spec = config.get('context')
    if not spec or config['organism']['kind'] != 'anatomy':
        return
    # In these authored scenes the config box is already y-up. Region
    # supplies the membrane height, no extra ellipsoid organelles or rotation.
    reg = Region(config)
    context = context_spec(config, reg, reg.lo, reg.hi)
    center = spec.get('cell_center', context['cell']['center'])
    delta = np.subtract(center, context['cell']['center'])
    context['cell'].update(center=center, shape=spec['shape_kind'])
    context['nucleus']['center'] = (context['nucleus']['center'] + delta).tolist()
    context['seed'] = spec['seed']
    context['provenance'] = dict(representation='Illustrative compartment geometry',
                                 basis=spec['judgment'])
    anatomy = context['anatomy'] = {k:spec[k] for k in ('blob_budget','near_nm','far_nm','volumes')}
    bodies = scene.get('bodies', [])
    anatomy['organelles'] = {name:sum(b['name']==name for b in bodies)
                              for name in sorted({b['name'] for b in bodies})}
    if scene.get('vesicles'):
        anatomy['organelles']['Synaptic vesicles'] = len(scene['vesicles'])
    if not (0 < anatomy['near_nm'] < anatomy['far_nm'] and np.all(reg.lo < reg.hi)):
        raise ValueError('Invalid scale range or region')
    for v in anatomy['volumes']:
        if not any(t['name']==v['layer'] and t['placed'] for t in scene['types']):
            raise ValueError(f"Missing context layer {v['layer']}")
    if abs(sum(v['share'] for v in anatomy['volumes'])-1) > 1e-6:
        raise ValueError('Distribute exactly one context budget')
    # The viewer hides fine layers until the camera comes close, so they do
    # not count toward the cell overview.
    for t in scene['types']:
        if t['name'] in FINE:
            t['fine'] = True
    fixed = sum(t['sphere_count']*t['placed'] for t in scene['types'] if t['kind']=='illustration' and not t.get('fine'))
    if fixed + anatomy['blob_budget'] > 1_000_000:
        raise ValueError('Static anatomy and context exceed the cell overview budget')
    scene.pop('plate', None)
    scene.update(context=context, region=context['region'], scene_version='3.0')
    fidelity = scene['fidelity']
    if spec.get('coverage_note') and spec['coverage_note'] not in fidelity['summary']:
        fidelity['summary'] += ' ' + spec['coverage_note']
    if spec['judgment'] not in fidelity['illustrative']:
        fidelity['illustrative'].append(spec['judgment'])
    print(config['organism']['slug'], 'context budget', anatomy['blob_budget'], 'fixed', fixed)


def main():
    for key in sys.argv[1:]:
        path = ROOT/'viewer'/key/'scene.json'
        scene = json.loads(path.read_text())
        attach_context(scene, tomllib.loads((ROOT/'config'/f'{key}.toml').read_text()))
        path.write_text(json.dumps(scene,indent=2)+'\n')
