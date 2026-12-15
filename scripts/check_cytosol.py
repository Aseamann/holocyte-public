"""Audit the shipped tile geometry and component accounting. Requires numpy and scipy."""
from collections import Counter
from itertools import combinations
import json
import tomllib
import numpy as np
from scipy.spatial import cKDTree
from scipy.spatial.transform import Rotation

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from holocyte.pack_cytosol import LOCK, ROOT, SOURCE, alphafold


def check_models():
    """Reject incompatible or incomplete models even if the ipTM is higher."""
    part = dict(identifierType='uniprotAccession', identifier='A', stoichiometry=4)
    good = dict(assemblyType='Homo', complexPredictionAccuracy_ipTM=.8,
                complexComposition=[part], modelEntityId='valid')

    class Fixture:
        def get_json(self, url, **kwargs):
            if url.startswith(alphafold.API):
                assert url == alphafold.API+'valid'
                return [{'cifUrl':'model'}]
            bad = dict(good, complexPredictionAccuracy_ipTM=.98, modelEntityId='invalid')
            return [dict(bad, complexComposition=parts) for parts in (
                [], [dict(part, identifier='B')], [part,part], [dict(part, stoichiometry=1)],
                [dict(part, stoichiometry=None)])] + [good]

    assert alphafold.homo_oligomer(Fixture(), 'A')['n'] == 4
    assert alphafold.homo_oligomer(Fixture(), 'A', .99) is None


def check_tile(key):
    base = ROOT/'viewer'/key
    scene = json.loads((base/'scene.json').read_text())
    bodies = scene['bodies']
    for first,second in combinations(bodies,2):
        gaps = (np.abs(np.subtract(first['center'],second['center']))
                - np.add(first['half'],second['half']))
        assert max(gaps)>=24, (first,second)
    if key=='plant':
        assert sum(b['name']=='Chloroplast' for b in bodies)==5
        assert {'ER','Golgi','Nucleus','Vacuole','Mitochondria'} <= {b['name'] for b in bodies}
    if key=='ecoli':
        groups = Counter(tuple(t['attachment']) for t in scene['types'] if 'attachment' in t)
        assert sorted(groups.values()) == [3,3,3,3,4]
        pore=next(t for t in scene['types'] if t['structure'].get('id')=='2OMF')
        assert pore['structure']['oligomer']==3 and pore['lod']['residue'][1]==7881
    profile = json.loads((LOCK/(key+'.json')).read_text())
    meta = scene['templates']['cytosol']
    side = meta['tile_nm']
    tile = np.fromfile(base/meta['file'], '<f4').reshape(-1,8)
    assert side > 2*69 and len(tile) == meta['count']
    assert np.isfinite(tile).all() and ((tile[:,:3]>=0)&(tile[:,:3]<side)).all()
    assert np.allclose(np.linalg.norm(tile[:,3:7],axis=1),1,atol=1e-6)
    assert np.equal(tile[:,7],tile[:,7].astype(int)).all()
    counts = Counter(tile[:,7].astype(int))
    types = {t['id']:t for t in scene['types'] if t.get('crowd')}
    assert counts == {i:t['tileCopies'] for i,t in types.items()}
    # Use a different algorithm from the packer, including periodic seams.
    radii = np.array([types[i]['r_eff'] for i in tile[:,7]])
    tree = cKDTree(tile[:,:3],boxsize=side)
    a,b = tree.query_pairs(2*radii.max(),output_type='ndarray').T
    delta = np.abs(tile[a,:3]-tile[b,:3])
    assert (delta>side/2).any()
    gap = np.linalg.norm(np.minimum(delta,side-delta),axis=1)-radii[a]-radii[b]
    assert gap.min()>-3e-5, (key,gap.min())

    proteins = {p['uniprot']:p for p in profile['proteins']}
    assert set(proteins)=={p['accession'] for t in types.values() for p in t['components']}
    assert all('residue' in t.get('lod',{}) for t in types.values())
    units = Counter()
    density=tomllib.loads((ROOT/f'config/{key}.toml').read_text())['abundance']['density_g_per_l']['cytosol']
    assert density==meta['density']
    stock = density * side**3 * .602214076
    scale = stock/sum(p['ppm']*p['mass'] for p in proteins.values())
    mass = 0
    for i,t in types.items():
        parts = t['components']
        assert sum(p['n'] for p in parts) == t['structure'].get('oligomer',1)
        assert t['massDa'] == sum(proteins[p['accession']]['mass']*p['n'] for p in parts)
        for p in parts:
            units[p['accession']] += counts[i]*p['n']
        if len(parts)>1:
            assert counts[i] == int(.25*min(scale*p['ppm']/p['n'] for p in parts))
        mass += counts[i]*t['massDa']
    for acc,p in proteins.items():
        # Round only the residual single-species population to whole assemblies.
        assert abs(units[acc]-scale*p['ppm']) <= p['structure'].get('oligomer',1)*.5+.00001, acc
    assert abs(mass/stock-1)<.01
    assert round(mass/(side**3*.602214076),2)==meta['packedDensity']
    inst = np.fromfile(base/'instances.bin','<f4').reshape(-1,8)
    local=[t for t in scene['types'] if t.get('localRole')]
    assert all(t['weight']>0 and (t['kind'] in ('polymer','solute') or t['lod']['residue'][1]>0) for t in local)
    roles={t['localRole'] for t in local}
    structures={t['structure'].get('id'):t for t in scene['types'] if t['placed']}
    assert sorted(scene['tour'])==list(range(len(scene['views'])))
    if key=='ecoli':
        assert [i for i,v in enumerate(scene['views']) if v.get('loopView')]==[1]
        dna=next(t for t in scene['types'] if t['name']=='Chromosome')
        assert dna['lod']['residue'][1]>dna['sphere_count'] and structures['2O97']['placed']>0
        assert {'periplasm','mesh'}<=roles
        # A correct quaternion cannot rescue a trimer already rotated
        # inside its model. Check the plane through the three barrels too.
        for file,(offset,count) in [
            ('shapes.bin',(pore['sphere_offset'],pore['sphere_count'])),
            ('shapes_residue.bin',pore['lod']['residue'])]:
            xyz=np.fromfile(base/file,'<f4',offset=20*offset,count=5*count).reshape(-1,5)
            centers=np.array([xyz[xyz[:,4]==k,:3].mean(0) for k in (0,8,16)])
            assert np.ptp(centers[:,2])<.2 and np.min(centers[:,2])>.5
            assert xyz[:,2].max()>3 and xyz[:,2].min()<-1.5
            assert abs(np.linalg.det(np.diff(centers[:,:2],axis=0)))>10
        for role,radius in [('outer',380),('inner',350)]:
            ids=[t['id'] for t in local if t['localRole']==role]
            anchors=inst[np.isin(inst[:,7],ids)]
            assert len(anchors)>5000 and len(ids)>=3
            n=anchors[:,:3].copy()
            n[:,0]-=np.clip(n[:,0],-400,400)
            assert np.allclose(np.linalg.norm(n,axis=1),radius,atol=1e-4)
            assert np.allclose(Rotation.from_quat(anchors[:,3:7]).apply([0,0,1]),n/radius,atol=1e-5)
            assert cKDTree(anchors[:,:3]).query(anchors[:,:3],2)[0][:,1].min()>10
    else:
        assert {'er','erFluid','golgi','golgiFluid','surface','mito','innerMito','matrix','nuclear'}<=roles
        assert all(np.all(np.less(b['axes'],b['half'])) for b in bodies if not b['box'])
        # Reconstruct the shipped world points including their radii. A nucleolus
        # is nested, so the sibling bounding-box check above cannot catch this.
        chrom=next(t for t in scene['types'] if t['name']=='Chromatin' and t['kind']=='illustration')
        raw=np.fromfile(base/'shapes.bin','<f4',count=chrom['sphere_count']*5,
                        offset=chrom['sphere_offset']*20).reshape(-1,5)
        xyz=raw[:,:3]+inst[inst[:,7]==chrom['id'],:3]
        nuclei=[b for b in bodies if b['name'].lower().endswith('nucleus')]
        valid=np.zeros(len(raw),dtype=bool)
        for nucleus in nuclei:
            plant=key=='plant'
            offset=[-200,0,-430] if plant else [750,0,0]
            d=xyz-nucleus['center']
            axes=np.array(nucleus['axes'])-(213 if plant else 132)-raw[:,3:4]
            valid |= np.linalg.norm(d/axes,axis=1)<=1.00001
            assert np.all(np.linalg.norm(d-offset,axis=1)>=(934 if plant else 904)+raw[:,3]-.01)
        assert valid.all()
        mito=[b['center'] for b in bodies if b['name']=='Mitochondria' and b['axes'][0]>180]
        assert np.std(mito,axis=0).min()>200
        if key=='plant':
            for role,expected in [('surface',4),('tonoplast',3),('thylakoid',3),('chlBridge',1)]:
                assert len({t['structure']['id'] for t in local if t['localRole']==role})>=expected
            assert 12<scene['envelopeGap']<15
            assert all(t['kind']=='protein' for t in local if t['localRole'] in ('lumen','stroma'))
            assert structures['3QR3']['placed']==structures['2MWK']['placed']>0
            assert all(structures[k]['lod']['residue'][1]>30 for k in ('3QR3','2MWK'))
            assert len([t for t in local if t['localRole']=='sap' and t['kind']=='solute'])==3
            hosts={b['center'][0]:b for b in bodies if b['name']=='Chloroplast'}
            assert set(g[0] for g in scene['grana'])==set(hosts)
            assert len(set(g[-1] for g in scene['grana']))>len(hosts)
            for host,x,y,z,w,tilt in scene['grana']:
                # Sample the rim, including the thickness of the shell.
                body=hosts[host]
                a=np.linspace(0,2*np.pi,72)
                rim=np.array([x+w*np.cos(a),y+tilt*w*np.cos(a),z+183*np.sin(a)]).T
                assert np.linalg.norm((rim-body['center'])/(np.array(body['axes'])-28),axis=1).max()<1
            assert {'chlOuter','chlInner','thylakoid','lumen','stroma','tonoplast'}<=roles
        else:
            assert len(scene['vesicles'])==94
            nuclei=[np.array(b['center']) for b in bodies if 'neuron nucleus' in b['name']]
            assert len(nuclei)==2
            for nucleus in nuclei:
                stacks=[b for b in bodies if b['name'] in ('ER','Golgi') and b['center'][0]*nucleus[0]>0]
                assert len(stacks)==2
                for stack in stacks:
                    n=np.array(stack['normal'])
                    assert np.isclose(np.linalg.norm(n),1)
                    assert np.dot((stack['center']-nucleus)[:2],n)>2500
                    assert (n[0]*nucleus[0]>0)==(stack['name']=='Golgi')
            assert sum('tissueAbundance' in t for t in local)>150
    view = scene['views'][scene['cytosolView']]
    hero = types[view['assembly']]
    assert not np.isin(inst[:,7],list(types)).any(), 'Permanent crowd around a featured view'
    target=np.mod(view['target'],side)
    assert np.any(np.all(np.isclose(tile[tile[:,7]==hero['id'],:3],target),axis=1))
    residue = np.fromfile(base/'shapes_residue.bin','<f4').reshape(-1,5)
    assert np.isfinite(residue).all() and (residue[:,3]>0).all()
    off,n = hero['lod']['residue']
    assert np.max(residue[off:off+n,4])>=8
    assert all(np.sum(inst[:,7]==i)==t['placed'] for i,t in types.items())
    print(key, len(proteins), 'accessions,', len(tile), 'particles,', meta['packedDensity'], 'g/L,',
          Counter(t['structure']['source'] for t in types.values() if t['structure'].get('oligomer')))


if __name__=='__main__':
    check_models()
    for key in SOURCE:
        check_tile(key)
