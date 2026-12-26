"""Abundance-driven, periodic cytosol tiles for multiscale cell illustrations.

Run with --refresh after caching additional AFDB structures. Normal illustration
builds use the locked inputs in config/cytosol and never change the model panel.
"""
from collections import Counter
from pathlib import Path
import hashlib
import json
import math
import random
import tomllib

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
from holocyte import assemblies, human, structure
from holocyte.http import CachedClient, HttpError
from holocyte.pack import Grid, quat_random
from holocyte.scene import r_eff
from holocyte.scene_region import AVOGADRO, volume_count
from holocyte.shapes import build_levels, shade_chains
from holocyte.sources import alphafold, paxdb

CFG = tomllib.loads((ROOT/'config/human_tcell.toml').read_text())
LOCK = ROOT/'config/cytosol'
SIZE = 160
SOURCE = {
    'ecoli': (511145, 83333, 'WHOLE_ORGANISM', 'E. coli K-12'),
    'neuron': (9606, 9606, 'CEREBRAL_CORTEX', 'Human cerebral cortex (mixed tissue proxy)'),
    'plant': (3702, 3702, 'LEAF', 'Arabidopsis leaf (tissue proxy)'),
}
# Soluble pool only. Exclude structural filaments, glial/myelin markers,
# membrane anchors and serum contaminants. Ribosomes have their own layer.
EXCLUDE = set('MBP NEFM NEFH NEFL MAPT MAP6 GFAP VIM DES CNP ACTB ACTG1 SNAP25 PCAP1 TPPP'.split())
PDB = {'P04406': ('1U8F',4), 'P0A9B2': ('1GAD',4), 'P0A6F5': ('1OEL',14),
       'P0A6F9': ('1AON',7), 'O80852': ('6EZY',2), 'P25858': ('4Z0H',4),
       'P12277': ('3DRB',2), 'P0A7A9': ('1IGP',6)}
# Share of a protein that stands in the drawn filaments of the scene (build_illustrations.bacterial_skeleton). All MreB, and
# about half of FtsZ, which is what the ring of a dividing cell holds (Fu 2010, doi 10.1371/journal.pone.0012680).
SKELETON = {'ecoli': {'P0A9X4': 1., 'P0A9A6': .47}}
# model: (shade, fewest chains, chain names or None for the second chain)
MARKED = {'1AON': (31,21,'OPQRSTU'), 'AF-0000000211014854': (30,2,None), '6EZY': (30,2,None)}
# Filaments and cortex proteins with their own layers in the neuron illustration.
NEURON_SKIP = {'TUBULIN','MYOSIN2','SEPTIN','CALPROTECTIN','PA28_20S'}
PAIR = {'neuron': ('AF-0000000211014854', {'P62258':1,'P63104':1}),
        'ecoli': ('1AON', {'P0A6F5':14,'P0A6F9':7})}


def pdb_record(code, n):
    return dict(source='PDB', id=code, oligomer=n,
                url=f'https://files.rcsb.org/download/{code}-assembly1.cif.gz')


def lookup(client, acc):
    """Resolve experimental overrides first, then cached AFDB complex or monomer."""
    if acc in PDB:
        st = pdb_record(*PDB[acc])
        if acc=='P0A6F9':
            st['chain']='OPQRSTU'  # GroES cap extracted from deposited assembly
        return st
    exp = assemblies.homomer_structure(acc, 3)
    if exp:
        return {k: exp[k] for k in ('source','id','oligomer','url','assembly','state_source')}
    try:
        ho = alphafold.homo_oligomer(client, acc, CFG['structures']['min_iptm'])
        if ho:
            c = ho['complex']
            url = ho['prediction']['cifUrl']
            if client.meta(url) and c.get('uniprotAccession')==[acc] and ho['n']>1:
                return dict(source='AlphaFold DB (complex)',id=c['modelEntityId'],url=url,
                            oligomer=ho['n'],iptm=c['complexPredictionAccuracy_ipTM'],
                            oligomeric_state=c['oligomericState'])
    except HttpError:
        pass
    exp = assemblies.homomer_structure(acc)
    if exp:
        return {k: exp[k] for k in ('source','id','oligomer','url','assembly','state_source')}
    # A single-chain reference does not establish the native oligomeric state.
    code = f'AF-{acc}-F1'
    for version in (6,5,4):
        url=f'https://alphafold.ebi.ac.uk/files/{code}-model_v{version}.cif'
        try:
            found=client.get_bytes(url,allow_404=True,timeout=300)
        except HttpError as e:
            if e.status!=404:
                raise  # a network fault must not quietly turn a protein into a plain sphere
            found=None
        if found:
            return dict(source='AlphaFold DB',id=code,url=url,version=f'v{version}')
    return dict(source='Mass estimate')


def profile(key):
    tax,up_tax,organ,label = SOURCE[key]
    client = CachedClient(ROOT/'data/cache')
    ds=f'{tax}-{organ}-integrated.txt'
    table,header=paxdb.fetch_dataset(client,tax,ds)
    t=client.get_text('https://rest.uniprot.org/uniprotkb/stream',
                      params={'query':f'organism_id:{up_tax} AND reviewed:true',
                              'format':'tsv','fields':human.UNIPROT_FIELDS})
    up_date=client.last_meta['fetched']
    lines=t.splitlines()
    columns=lines[0].split('\t')
    sel=CFG['selection']
    source=assemblies.local(key) if key!='neuron' else [a for a in assemblies.registry()
        if a['compartment'] in ('cytosol','cortex') and a['id'] not in NEURON_SKIP]
    pinned={x for a in source for x in a.get('accessions',[])}
    candidates={}
    measured={}
    for line in lines[1:]:
        p=human.parse_row(dict(zip(columns,line.split('\t'))))
        gene=p['gene']
        sid=next((x for x in p['string'] if x in table),None)
        # Large subunits such as RNA polymerase beta fall outside the single-chain filters below.
        if sid and gene and table[sid]['ppm']>0 and (gene not in measured or p['accession'] in pinned):
            measured[gene]=(p['accession'],table[sid]['ppm'],p['mass_da'])
        if not sid or not gene or not p['mass_da'] or p['transmembrane'] or p['signal'] or p['transit']:
            continue
        if gene in EXCLUDE or gene in sel['exclude_genes'] or gene.startswith(tuple(sel['exclude_gene_prefixes'])):
            continue
        if not any(loc in ('Cytoplasm','Cytosol','Cytoplasm, cytosol') for loc in p['locations']):
            continue
        if gene.startswith(('RPS','RPL')) or any(w in p['name'].lower() for w in ('ribosomal protein','histone ','chloroplast','mitochondrial')):
            continue
        if not 70<p['length']<1200 or table[sid]['ppm']<sel['min_ppm']:
            continue
        # One STRING measurement is used at most once.
        candidates.setdefault(sid,dict(gene=gene,uniprot=p['accession'],mass=p['mass_da'],
                                        ppm=table[sid]['ppm'],string=sid))
    built,absorbed=assemblies.select(client,measured,source=source)
    # The illustrated folding chamber keeps its own allocation (PAIR).
    candidates={s:r for s,r in candidates.items() if r['uniprot'] not in absorbed}
    machines=[dict(id=c['id'],name=c['name'],function=c['function'],note=c['note'],ppm=c['abundance']['ppm'],
                   detected=c['detected'],members=c['members'],
                   components=[dict(accession=x['accession'],n=x['n'],gene=x['gene']) for x in c['components']],
                   structure={k:v for k,v in dict(c['structure'],oligomer=c['structure']['oligomer_chains']).items()
                              if k in ('source','id','url','oligomer','keep_chains','assembly','proxy_species')})
              for c in built]
    for m in machines:
        atoms=structure.parse_mmcif_atoms(client.get_text(m['structure']['url'],timeout=300))
        keep=m['structure'].get('keep_chains')
        n=sum(a['atom'] in ('CA','P') and not a['het'] and (not keep or assemblies.base_chain(a['chain']) in keep) for a in atoms)
        m['mass']=round(n*110.)  # modeled residues, so flexible tails are not counted
    total=sum(r['ppm'] for r in candidates.values())
    chosen={}
    used=0
    for r in sorted(candidates.values(),key=lambda x:(-x['ppm'],x['uniprot'])):
        acc=r['uniprot']
        r['structure']=lookup(client,acc)
        chosen[acc]=r
        used+=r['ppm']
        if used>=total*sel['coverage'] or len(chosen)>=sel['max_per_compartment']['cytosol']:
            break
    complex_model=None
    if key in PAIR:
        code,composition=PAIR[key]
        assert set(composition)<=chosen.keys()
        if code.startswith('AF-'):
            records=client.get_json('https://alphafold.ebi.ac.uk/api/complex/'+next(iter(composition)))
            hit=next(h for h in records if h['modelEntityId']==code)
            assert {m['identifier']:m['stoichiometry'] for m in hit['complexComposition']}==composition
            assert hit['complexPredictionAccuracy_ipTM']>=.8
            pred=client.get_json(alphafold.API+code)[0]
            complex_model=dict(source='AlphaFold DB (complex)',id=code,oligomer=2,
                               iptm=hit['complexPredictionAccuracy_ipTM'],url=pred['cifUrl'])
        else:
            complex_model=pdb_record(code,sum(composition.values()))
        complex_model['composition']=composition
    return dict(dataset=ds,label=label,url=header['url'],retrieved=header['retrieved'],
                uniprotRetrieved=up_date,taxid=up_tax,eligible=len(candidates),
                coverage=round(used/total,5),density=CFG['abundance']['density_g_per_l']['cytosol'],
                proteins=list(chosen.values()),pair=complex_model,assemblies=machines)


def composition(data):
    """Convert ppm to assembly counts while conserving each subunit's budget."""
    proteins={p['uniprot']:p for p in data['proteins']}
    machines=data.get('assemblies',[])
    factor=volume_count(data['density'],SIZE**3,sum(p['ppm']*p['mass'] for p in proteins.values())
                        +sum(m['ppm']*m['mass'] for m in machines))
    budget={a:factor*p['ppm'] for a,p in proteins.items()}
    # Obligate machines. Their subunits are not in the single-chain list, so nothing is counted twice.
    for m in machines:
        copies=round(factor*m['ppm'])
        if copies:
            yield m['structure'],m,copies
    for a,share in SKELETON.get(data.get('key'),{}).items():   # what stands in filaments is not also loose
        budget[a]*=1-share
    pair=data['pair']
    if pair:
        parts=pair['composition']
        # A visible example, NOT an inference of bound fraction from expression.
        # Reserve one quarter of limiting subunits; debit before homomer rounding.
        copies=math.floor(.25*min(budget[a]/n for a,n in parts.items()))
        if copies:
            for a,n in parts.items():
                budget[a]-=copies*n
            yield pair,parts,copies
    for acc,p in proteins.items():
        st=p['structure']
        chains=st.get('oligomer',1)
        copies=round(budget[acc]/chains)
        if copies:
            yield st,{acc:chains},copies


def geometry(client, st, mass):
    """Use T-cell coarse graining and confidence flags for each selected assembly."""
    if 'url' not in st:
        radius=(mass*.00121*3/(4*math.pi))**(1/3)
        return np.array([[0,0,0,radius,0]]),np.empty((0,5)),radius,None
    token=hashlib.sha256(json.dumps(st,sort_keys=True).encode()).hexdigest()
    path=ROOT/'data/cache/cytosol-v3'/f'{token}.npz'
    if path.exists():
        with np.load(path) as f:
            return f['coarse'],f['residue'],float(f['radius']),float(f['plddt']) or None
    atoms=structure.parse_mmcif_atoms(client.get_text(st['url']),set(st['chain']) if 'chain' in st else None)
    atoms=[a for a in atoms if not a['het']]
    if st.get('keep_chains'):
        atoms=[a for a in atoms if assemblies.base_chain(a['chain']) in st['keep_chains']]
    n=st.get('oligomer',1)
    chains=Counter(a['chain'] for a in atoms if a['atom']=='CA')
    if st.get('assembly') and len(chains)!=n:  # short peptides without an accession still count as chains
        n=len(chains)
    if len(chains)!=n:
        raise ValueError(f"{st['id']} expected {n} chains, found {chains}")
    kind='pdb' if st['source']=='PDB' else 'af'
    levels=build_levels(atoms,kind,CFG,min(160,48*n))
    co,res=levels['coarse'],levels['residue']
    r=r_eff(dict(spheres=co.tolist(),n_residues=len(res),
                 radius=float(np.max(np.linalg.norm(co[:,:3],axis=1)+co[:,3]))))
    path.parent.mkdir(exist_ok=True,parents=True)
    if n>1:
        shade_chains(levels)
        res=levels['residue']
        # Tour captions point at these partners by color, so give them the marked shades.
        marked=MARKED.get(st['id'])
        if marked and n>=marked[1]:
            names=marked[2] or list(chains)[1:2]
            res[:,4]=np.where(np.isin(levels['chains'],list(names)),8*marked[0],res[:,4] if marked[2] else np.mod(res[:,4],8))
    score=round(float(np.mean([a['b'] for a in atoms if a['atom']=='CA']))/100,3) if kind=='af' else None
    np.savez(path,coarse=co,residue=res,radius=r,plddt=score or 0.)
    return co,res,r,score


def pack_periodic(entries):
    """Largest first, with periodic boundary checks across all six tile faces."""
    rng=random.Random(7309)
    grid=Grid(8)
    grid.max_r=max(t['r_eff'] for t in entries)
    rows=[]
    for t in sorted(entries,key=lambda x:-x['r_eff']):
        radius=t['r_eff']
        for _ in range(t['tileCopies']):
            for trial in range(750):
                p=[rng.random()*SIZE for _ in range(3)]
                if grid.free(p,radius):
                    break
            else:
                raise RuntimeError(f"Packing failed for {t['name']} at radius {radius}")
            grid.add_periodic(p, radius, SIZE)
            rows.append((*p,*quat_random(rng),t['id']))
    return np.array(rows,dtype='<f4')


def locked_profile(key):
    data=json.loads((LOCK/f'{key}.json').read_text())
    config=tomllib.loads((ROOT/f'config/{key}.toml').read_text())
    data['key']=key
    data['density']=config['abundance']['density_g_per_l']['cytosol']
    return data


def build_tile(key, start):
    data=locked_profile(key)
    proteins={p['uniprot']:p for p in data['proteins']}
    client=CachedClient(ROOT/'data/cache',offline=True)
    entries=[]
    geometry_by_id={}
    colors=['789ac1','b89aca','e9aa83','75bfba','86b3d1','d487a2','99bb8b','6d88b4','d8b378']
    for st,parts,copies in composition(data):
        machine=parts if 'function' in parts else None
        if machine:
            mass,gene=machine['mass'],machine['name']
            parts={}
        else:
            mass=sum(proteins[a]['mass']*n for a,n in parts.items())
            gene=' + '.join(proteins[a]['gene'] for a in parts)
        idx=start+len(entries)
        co,res,r,plddt=geometry(client,st,mass)
        geometry_by_id[idx]=(co,res)
        color=colors[int(hashlib.sha256(gene.encode()).hexdigest()[:6],16)%len(colors)]
        if len(parts)>1:
            color='5ee0bb'
        entries.append(dict(id=idx, name=gene,gene='' if machine else gene,kind='complex' if st.get('oligomer',1)>1 else 'protein',
                            uniprot=next(iter(parts)) if len(parts)==1 else None,compartment='Cytosol proteins',
                            crowd=True,structure=st,r_eff=round(r,5),tileCopies=copies,massDa=mass,
                            confidence=plddt,
                            color=[int(color[j:j+2],16)/255 for j in (0,2,4)],
                            components=[dict(accession=a,gene=proteins[a]['gene'],ppm=proteins[a]['ppm'],n=n)
                                        for a,n in parts.items()]))
        if machine:
            entries[-1].update(components=machine['components'],detected=machine['detected'],machine=machine['id'],
                               abundance=dict(ppm=machine['ppm'],source='PaxDb '+data['dataset'],
                                              method='Median subunit abundance divided by chains per assembly',confidence=.6))
            note=machine.get('note') or (f"Structure from {st['proxy_species']}, standing in for this species." if st.get('proxy_species') else '')
            if note:
                entries[-1]['note']=note
    tile=pack_periodic(entries)
    total=sum(t['massDa']*t['tileCopies'] for t in entries)
    resolved=sum(t['massDa']*t['tileCopies'] for t in entries if 'url' in t['structure'])
    meta={k:v for k,v in data.items() if k not in ('proteins','pair')}
    meta.update(tile_nm=SIZE,file='cytosol.bin',count=len(tile),stride=8,
                packedDensity=round(total/(SIZE**3*1e-24*AVOGADRO),2),
                structureMassFraction=round(resolved/total,4),selected=len(proteins))
    print(key,meta['count'],meta['packedDensity'],meta['structureMassFraction'],flush=True)
    return entries,geometry_by_id,tile,meta


def append_cytosol(plate, types, shapes, detail):
    """Choose a tour target in the periodic lattice. Only the viewer instantiates the local crowd."""
    key=plate.path.name
    entries,models,tile,meta=build_tile(key,len(types))
    tile.tofile(plate.path/meta['file'])
    grid=Grid(16)
    grid.max_r=0
    for x,y,z,r in plate.blockers:
        grid.max_r=max(grid.max_r,r)
        grid.add((x,y,z),r)
    lo,hi,allowed=plate.volume
    lo,hi=np.array(lo),np.array(hi)
    origins=np.mgrid[tuple(slice(a,b+1) for a,b in zip(lo//SIZE,hi//SIZE))].reshape(3,-1).T*SIZE
    grouped={t['id']:[] for t in entries}
    for origin in origins:
        xyz=tile[:,:3]+origin
        for row in tile[((xyz>=lo)&(xyz<hi)).all(axis=1)]:
            idx=int(row[7])
            pos=row[:3]+origin
            r=entries[idx-len(types)]['r_eff']
            if allowed(*pos,r) and grid.free(pos,r):
                grouped[idx].append((*pos,*row[3:7],idx))
    for t in entries:
        idx=t['id']
        co,res=models[idx]
        t.update(sphere_offset=len(shapes),sphere_count=len(co),placed=0)
        shapes.extend(co)
        if len(res):
            t['lod']=dict(residue=[len(detail),len(res)])
            detail.extend(res)
        types.append(t)
    # Center a real instance, without increasing its abundance for the tour.
    model,title,dist,caption={
        'ecoli':('1AON','A folding chamber',53,
                 'Two rings of seven GroEL chains and a gold seven-chain GroES cap form this folding chamber. Its shape comes from PDB 1AON. The fraction with a cap is illustrative.'),
        'neuron':('AF-0000000211014854','A pair of 14-3-3 proteins',30,
                  'Two different 14-3-3 proteins form the teal and blue pair. AlphaFold predicts this interface. Cortex tissue gives the abundance estimate, but cannot tell us how many pairs bind here.'),
        'plant':('GSTF9','A leaf enzyme in pairs',30,
                 'Look for the two matching halves of GSTF9. This dimer comes from the crystal structure PDB 6EZY. The packing uses relative abundance from Arabidopsis leaves.')
    }[key]
    selected=next(t for t in entries if t['structure'].get('id')==model or t['gene']==model)
    if selected['structure'].get('oligomer',1)<2:
        raise ValueError(f'Missing tour assembly {model}')
    selected['color']=[.37,.9,.7]
    center=(lo+hi)/2
    # Favor orientations that show the interface in profile.
    res=models[selected['id']][1]
    mark=31 if key=='ecoli' else 30
    side=res[:,4]>=8*mark
    axis=res[side,:3].mean(0)-res[~side,:3].mean(0)
    axis/=np.linalg.norm(axis)
    def score(row):
        x,y,z,w=row[3:7]
        view=[2*(x*z-w*y),2*(y*z+w*x),1-2*(x*x+y*y)]
        return abs(np.dot(axis,view)) + np.linalg.norm((row[:3]-center)/(hi-lo))*.65
    target=min(grouped[selected['id']],key=score)[:3]
    plate.stop(title,list(target),dist,caption,target[2]+.75)
    plate.views[-1].update(focus=dist*.44,assembly=selected['id'],yaw=0,pitch=0)
    return meta
