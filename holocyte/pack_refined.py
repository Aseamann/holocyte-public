"""Adapt the pipeline region packer to pinned landmarks and streamed repeat units."""
from collections import Counter

import numpy as np
from scipy.spatial.transform import Rotation

from holocyte.pack import Grid
from holocyte.region import pack_region
from holocyte.scene_region import volume_count
from holocyte.scene_budgets import split


class Window:
    """Local Cartesian frame for pack_region, including its relax_fill pass.

    Fixed landmarks live in a separate read-only grid. Both insertion and
    relaxation consult it, so the solver never obtains a movable landmark.
    """
    has_mito=False
    granule=None
    cristae=()
    er=()
    mito_c=mito_r=np.zeros(3)
    cortex_depth=0
    t=4

    def __init__(self,lo,hi,pins=(),host=False):
        self.lo,self.hi=np.array(lo,float),np.array(hi,float)
        self.pm_z=self.top=self.hi[2]
        self.fixed=Grid(12)
        self.fixed.max_r=0
        for x,y,z,r in pins:
            self.fixed.add((x,y,z),r)
            self.fixed.max_r=max(self.fixed.max_r,r)
        self.host=host

    def compartment_ok(self,comp,p,r):
        if self.host:
            x,y,z=p
            # Match the open side of the existing polysome section.
            if z>-14 and -148<x<-7 and -125<y<-55:
                return False
            if y>-51 and (x-174)**2+z*z<32**2:
                return False
        return not self.fixed.max_r or self.fixed.free(p,r)

    def comp_ok_vec(self,comp,p,r):
        ok=((p>=self.lo)&(p<self.hi)).all(axis=1)
        if self.host or self.fixed.max_r:
            ok &= [self.compartment_ok(comp,q,h) for q,h in zip(p,r)]
        return ok

    def sample_membrane(self,comp,rng,rim=False):
        return np.array([*rng.uniform(self.lo[:2],self.hi[:2]),0]),np.array([0.,0.,1.])

    def in_box(self,p):
        return ((p>=self.lo)&(p<self.hi)).all(axis=1)


def pack(ts,window,seed,membrane=False,counts=None):
    models=[]
    for t in ts:
        r=t['r_eff']
        models.append(dict(id=t['id'],compartment='plasma_membrane' if membrane else 'cytosol',
                           frame='membrane' if membrane else 'centroid',centroid=[0,0,0],
                           r_eff=r,copies=t['copies'] if counts is None else counts[t['id']]))
    # pack_region calls relax_fill with 40 iterations and the same window mask.
    rows,stats=pack_region(models,window,np.random.default_rng(seed),log=lambda *a:None)
    actual=Counter(int(row[7]) for row in rows)
    assert all(actual[m['id']]==m['copies'] for m in models),stats
    out=np.asarray(rows,dtype='<f4')
    out[:,:3]=np.minimum(out[:,:3],np.nextafter(window.hi.astype('f'),-np.float32(np.inf)))
    return out


def periodic(rows,ts,side,pin):
    """Repair soft contacts and periodic seams without moving the tour target."""
    grid=Grid(8)
    radii={t['id']:t['r_eff'] for t in ts}
    grid.max_r=max(radii.values())
    rng=np.random.default_rng(7309)
    result=[]
    for row in [pin,*sorted(rows,key=lambda a:-radii[a[7]])]:
        r=radii[row[7]]
        for trial in range(1500):
            if grid.free(row[:3].tolist(),r):
                break
            row[:3]=rng.uniform(0,side,3)
        else:
            raise ValueError('Periodic seam repair failed')
        grid.add_periodic(row[:3].tolist(), r, side)
        result.append(row)
    return np.asarray(result,dtype='<f4')


def region(j,base,shapes,ts,path):
    # Only generic host protein instances may be replaced. The rest of
    # the scene retains its original type IDs and transforms byte for byte.
    types=j['types']
    fixed=np.array([r for r in base if not (
        types[int(r[7])]['display_group'] in ('cytosol','plasma_membrane') and
        types[int(r[7])]['structure']['source'].startswith('AlphaFold'))],dtype='<f4')
    lo,hi=np.array(j['region']['box'],float)
    hi[1]=-4
    pins=[]
    for row in fixed:
        t=types[int(row[7])]
        if row[1]<lo[1]-50 or row[1]>30:
            continue
        start=t['sphere_offset']
        beads=shapes[start:start+t['sphere_count']]
        if t['structure'].get('id')=='6QZP':
            pins.append((*row[:3],17))
        else:
            points=Rotation.from_quat(row[3:7]).apply(beads[:,:3])+row[:3]
            pins.extend((*p,float(r)) for p,r in zip(points,beads[:,3]) if p[1]<5)
    # The apical window shares the same local panel as the tiled surface.
    # Reserve both receptor sites, the pore and adjacent authored proteins.
    side=j['budgets']['surface']['tile_nm']
    patch=np.fromfile(path/'template_surface.bin','<f4').reshape(-1,8)
    membrane=[]
    for x in [-side,0,side]:
        for z in [-side,0,side]:
            for row in patch:
                q=row.copy()
                q[0]+=x
                q[2]+=z
                a,b,c=q[:3]
                if not (lo[0]<=a<hi[0] and lo[2]<=c<hi[2]):
                    continue
                if min(a*a+c*c,(a-174)**2+c*c)<39**2:
                    continue
                pins.append((a,b,c,types[int(q[7])]['r_eff']+2))
                membrane.append(q)
    window=Window(lo,hi,pins,True)
    budget=j['budgets']['region']
    # Deterministic volume quadrature of the free host mask.
    points=np.random.default_rng(121).uniform(lo,hi,(50000,3))
    volume=round(np.prod(hi-lo)*np.mean([window.compartment_ok('',p,0) for p in points]))
    weight=np.array([t['abundance']['ppm_in_compartment']/(t['structure'].get('oligomer') or 1) for t in ts])
    n=volume_count(budget['density_g_per_l'], volume,
                   np.average([t['massDa'] for t in ts],weights=weight))
    items=[dict(t) for t in ts]
    split(items,weight,n)
    for t,model in zip(ts,items):
        t['regionCopies']=model['copies']
    budget.update(available_nm3=volume,molecules=round(n),surface_placed=len(membrane),pinned=len(fixed))
    placed=pack(items,window,1908)
    # The packer tests 64-bit positions and the file stores 32-bit ones. Allow that rounding only.
    bad=[(types[int(r[7])]['name'],types[int(r[7])]['r_eff']) for r in placed
         if not window.compartment_ok('',r[:3],types[int(r[7])]['r_eff']-.001)]
    assert not bad,(len(bad),bad[:5])
    out=np.vstack([fixed,membrane,placed])
    out=out[np.argsort(out[:,7],kind='stable')]
    counts=Counter(out[:,7])
    for t in types:
        t['placed']=counts[t['id']]
        if t.get('budget') in ('cyto','matrix','nuclear','surface') or t['provenance'].get('placement')=='Host protein panel':
            t['provenance']['placement']='Density-derived host pool' if t.get('copies') else 'Reference model only'
    j['counts']['instances']=len(out)
    print('  host region',budget,flush=True)
    return out


def rebuild(key,j,path,base,shapes):
    if key=='ecoli':
        return base  # use the K-12 tile packed by append_cytosol and the anchored envelope
    types=j['types']
    for role,b in j['budgets'].items():
        if role=='region':
            continue
        ts=[t for t in types if t.get('budget')==role]
        side=b['tile_nm']
        area='area_nm2' in b
        for t in ts:
            if area:
                t['r_eff']=round((t['footprint_nm2']/np.pi)**.5,4)
            elif 'r_eff' not in t:
                t['r_eff']=round((t['massDa']*.00121*3/(4*np.pi))**(1/3),4)
        window=Window([0,0,-1 if area else 0],[side,side,1 if area else side])
        output={'matrix':'mito','nuclear':'nucleus'}.get(role,role) if key=='lung' else role
        if key=='lung' and role not in ('matrix','nuclear','cyto','surface'):
            continue  # curved membranes and cisternae use the budget in the streaming worker
        meta=j['templates'].setdefault(output,dict(file='packed_'+role+'.bin',tile_nm=side))
        file=path/meta['file']
        if role=='cytosol':
            old=np.fromfile(file,'<f4').reshape(-1,8)
            view=j['views'][j['cytosolView']]
            pts=old[old[:,7]==view['assembly']]
            pin=pts[np.linalg.norm(pts[:,:3]-np.mod(view['target'],side),axis=1).argmin()]
            assert np.allclose(pin[:3],np.mod(view['target'],side))
            r=types[int(pin[7])]['r_eff']
            window=Window([0]*3,[side]*3,[(*pin[:3],r)])
            counts={t['id']:t['copies']-int(t['id']==pin[7]) for t in ts}
            rows=periodic(pack(ts,window,935,counts=counts),ts,side,pin)
        elif key=='lung' and role=='nuclear':
            old=np.fromfile(file,'<f4').reshape(-1,8)
            dna=np.array([r for r in old if types[int(r[7])]['compartment']=='chromatin'])
            pins=[(*r[:3],4.8 if types[int(r[7])]['structure'].get('id')=='1KX5' else 1.3) for r in dna]
            window=Window([0]*3,[side]*3,pins)
            rows=np.vstack([dna,pack(ts,window,611)])
        else:
            rows=pack(ts,window,932+len(ts),area)
        if key=='lung' and role=='surface':
            rows[:,:3]=np.column_stack([rows[:,0]-side/2,rows[:,2],side/2-rows[:,1]])
            rows[:,3:7]=(Rotation.from_euler('x',-90,degrees=True)*Rotation.from_quat(rows[:,3:7])).as_quat()
        meta.update(count=len(rows))
        rows.astype('<f4').tofile(file)
        print('  packed',key,role,len(rows),flush=True)
    if key=='lung':
        return region(j,base,np.asarray(shapes),[t for t in types if t.get('budget')=='cyto'],path)
    return base
