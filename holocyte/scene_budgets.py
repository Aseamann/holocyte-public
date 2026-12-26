"""Counts in one region or repeat unit, never extrapolated to the whole cell."""
from collections import defaultdict
from pathlib import Path
import tomllib

import numpy as np
from holocyte.scene_region import area_count, footprint_nm2, volume_count
from holocyte import lung_macro
from holocyte.pack_cytosol import composition, locked_profile

ROOT=Path(__file__).resolve().parents[1]
AREA={'surface','er','mito','innerMito','golgi'}


def windows(key,j):
    """Each type belongs to at most one reusable pool. Pinned landmarks are excluded."""
    for t in j['types']:
        if t.get('crowd'):
            yield 'cytosol',t
        elif key!='ecoli' and t.get('localRole'):
            yield t['localRole'],t
        elif key=='lung' and t['display_group']==t['compartment'] and (t.get('uniprot') or t.get('machine')):
            role={'nucleus':'nuclear','mito_matrix':'matrix','cytosol':'cyto',
                  'plasma_membrane':'surface'}.get(t['compartment'])
            if role and lung_macro.loose(t):
                yield role,t


def split(pool,weight,total):
    """Largest remainder, including the small types that round to zero."""
    quota=np.array(weight)*total/sum(weight)
    copies=np.floor(quota).astype(int)
    copies[np.argsort(copies-quota)[:round(total)-int(copies.sum())]]+=1
    for t,n in zip(pool,copies):
        t['copies']=int(n)


def budgets(key,j,reference,shapes=None):
    cfg=tomllib.loads((ROOT/f'config/{key}.toml').read_text())['abundance']
    if shapes is None:
        shapes=np.fromfile(ROOT/'viewer'/key/'shapes.bin','<f4').reshape(-1,5)
    pools=defaultdict(list)
    for t in j['types']:
        t.pop('copies',None)
        t.pop('budget',None)
    for role,t in windows(key,j):
        if role=='cyto' and t.get('residues_per_chain',0)<=cfg['min_cytosol_residues']:
            continue
        if t.get('crowd') or t.get('abundance',{}).get('ppm_in_compartment'):
            pools[role].append(t)
    result=j['budgets']={}
    for role,ts in pools.items():
        cp=ts[0]['compartment']
        area=role in AREA
        target=cfg['membrane_area_fraction' if area else 'density_g_per_l'].get(cp)
        if not target:
            continue
        unit='area_nm2' if area else 'volume_nm3'
        side={'nuclear':160,'surface':200,'cytosol':160}.get(role,100)
        size=side**(2 if area else 3)
        # A protein can be present in both a landmark panel and a reference
        # panel. Never spend the same STRING measurement twice in one pool.
        if role!='cytosol':
            ts=list({t['abundance']['string']:t for t in ts}.values())
        record=result[role]=dict(compartment=cp,tile_nm=side,**{unit:size})
        if role=='cytosol':
            # Locked soluble-only panels already debit limiting subunits,
            # including the illustrated 14-3-3 and chaperonin pairs.
            data=locked_profile(key)
            if j['templates']['cytosol']['density']!=target:
                raise ValueError('Rebuild the scene with build_scene.py after changing cytosol density')
            stock={parts['id'] if 'function' in parts else tuple(sorted(parts.items())):n
                   for _,parts,n in composition(data)}
            for t in ts:
                t['copies']=stock.pop(t.get('machine') or tuple(sorted((p['accession'],p['n']) for p in t['components'])),0)
            assert not stock,stock
        else:
            weight=[t['abundance']['ppm_in_compartment'] for t in ts]
            # Abundance of a machine is already per assembly. A homomer's is per chain.
            stoich=[1 if t.get('components') else t['structure'].get('oligomer') or 1 for t in ts]
            if area:
                for t in ts:
                    start=t['sphere_offset']
                    t['footprint_nm2']=round(float(footprint_nm2(shapes[start:start+t['sphere_count']], 'membrane')),4)
                costs=[t['footprint_nm2'] for t in ts]
                count=area_count
            else:
                costs=[t['massDa'] for t in ts]
                count=volume_count
            share=np.array(weight)/stoich
            total=count(target,size,np.average(costs,weights=share))
            split(ts,share,total)
            # One respirasome covers a tenth of a small membrane tile, so whole-number
            # rounding can miss the target. Take the nearby total that lands closest.
            goal=target*size*(1 if area else .602214076)
            def miss(n):
                split(ts,share,n)
                return abs(sum(t['copies']*c for t,c in zip(ts,costs))/goal-1)
            if miss(total)>.02:
                near=[round(total)+d for d in range(-6,7) if round(total)+d>0]
                total=min(near,key=lambda n:(miss(n),abs(n-total)))
            split(ts,share,total)
            if key=='lung' and role=='cyto':
                record['microtubule_dimers']=lung_macro.debit(ts,size)
        for t in ts:
            t['budget']=role
        n=sum(t['copies'] for t in ts)
        record.update(molecules=n,types=len(ts))
        if area:
            record.update(area_fraction=target)
        else:
            record.update(density_g_per_l=target)
        comparison=reference['budgets'].get(cp)
        if comparison and unit in comparison:
            expected=size*comparison['molecules']/comparison[unit]
            record['tcell_ratio']=round(n/expected,3)
        print(f"  {role:12} {size:>10,} {unit} -> {n:>6,} assemblies  CD8 ratio {record.get('tcell_ratio','n/a')}")
        if key=='lung' and role=='cyto':
            lo,hi=j['region']['box']
            # Clip to the host side only. A solvent mask will subtract the
            # space occupied by fixed landmarks before packing.
            volume=(hi[0]-lo[0])*(hi[2]-lo[2])*(-4-lo[1])
            result['region']=dict(compartment=cp,volume_nm3=volume,density_g_per_l=target,
                                  molecules=round(n*volume/size),tcell_ratio=record['tcell_ratio'])
            print(f"  region {volume:,} nm3 -> {result['region']['molecules']:,} before masking")
