"""Audit reported coverage, density and stoichiometry independently of the builders."""
from pathlib import Path
import json
import sys
from collections import Counter

import numpy as np

ROOT=Path(__file__).resolve().parents[1]


def check(key):
    path=ROOT/'viewer'/key
    j=json.loads((path/'scene.json').read_text())
    types=j['types']
    coverage=j['fidelity']['coverage']
    assert coverage['types']==len(types)
    assert coverage['measured']==sum(bool(t.get('abundance',{}).get('ppm')) for t in types)
    assert coverage['structured']==sum(t['structure']['source'].startswith(('PDB','AlphaFold DB')) for t in types)
    for t in types:
        assert t['compartment'] in {c['id'] for c in j['compartments']}
        assert t['provenance']['localization'] and t['provenance']['abundance']
        a=t.get('abundance',{})
        if a.get('ppm'):
            # A complex has no single accession: every subunit must be named.
            assert t.get('uniprot') or (sum(c['n'] for c in t.get('components',[]))>1 and
                                        all(c['accession'] and c['n']>0 for c in t['components'])),t['name']
            assert 0<=(a['ppm_in_compartment'] or 0)<=a['ppm']+.001
            assert not t['compartment'].startswith('viral_')
            if t.get('crowd') and not t.get('machine'):
                assert t['components'][0]['ppm']==a['ppm']
    for role,b in j['budgets'].items():
        assert .5<=b.get('tcell_ratio',1)<=2,(key,role,b)
        if role=='region':
            continue
        pool=[t for t in types if t.get('budget')==role]
        assert sum(t['copies'] for t in pool)==b['molecules']
        if 'area_nm2' in b:
            actual=sum(t['copies']*t['footprint_nm2'] for t in pool)
            target=b['area_fraction']*b['area_nm2']
        else:
            actual=sum(t['copies']*t['massDa'] for t in pool)
            target=b['density_g_per_l']*b['volume_nm3']*.602214076
        assert abs(actual/target-1)<.025,(key,role,actual/target)
    # Attest the delivered buffers too. A manifest with correct arithmetic
    # could still refer to stale files with the same number of instances.
    def buffer(name,count):
        rows=np.fromfile(path/name,'<f4').reshape(-1,8)
        assert len(rows)==count and np.isfinite(rows).all(),name
        assert np.allclose(np.linalg.norm(rows[:,3:7],axis=1),1,atol=.001),name
        assert ((rows[:,7]>=0)&(rows[:,7]<len(types))&(rows[:,7]%1==0)).all()
        return Counter(rows[:,7].astype(int))
    counts=buffer(j['files']['instances'],j['counts']['instances'])
    assert all(t['placed']==counts[t['id']] for t in types)
    for name,meta in j['templates'].items():
        if 'file' not in meta:
            continue
        role={'nucleus':'nuclear','mito':'matrix'}.get(name,name) if key=='lung' else name
        actual=buffer(meta['file'],meta['count'])
        for t in types:
            if t.get('budget')==role:
                assert actual[t['id']]==t['copies'],(name,t['id'])
    if key=='lung':
        b=j['budgets']['region']
        pool=[t for t in types if t.get('budget')=='cyto']
        assert sum(t['placed'] for t in pool)==b['molecules']
        assert all(t['placed']==t['regionCopies'] for t in pool)
        mass=sum(t['placed']*t['massDa'] for t in pool)
        assert abs(mass/(b['available_nm3']*.602214076*b['density_g_per_l'])-1)<.01
        assert b['pinned']+b['molecules']+b['surface_placed']==j['counts']['instances']
    print(key,coverage,len(j['budgets']),'budgets passed')


if __name__=='__main__':
    for k in sys.argv[1:] or ['lung','neuron','plant','ecoli']:
        check(k)
