"""Local molecular templates for illustrated cells. Coordinates in nm, normal +Z.
Run with the build's assembly directory as argument to cache extra public inputs.
"""
from pathlib import Path
import json

import numpy as np

# Relative sampling weights for an illustration, not measured copy numbers.
WALL_AND_NUCLEOID=('3qr3','2mwk','2o97')
SOLUBLE={'1omp','2dri','1dsb','1ag6','1a70'}
MODELS = {
    'ecoli': [
        ('outer','2j1n','OmpC porin','ff996c',4),
        ('outer','1qjp','OmpA membrane domain','7fcdfa',6),
        ('outer','1qj8','OmpX','ba8fdc',3),
        ('outer','1mal','Maltoporin','fbd566',2),
        ('inner','1rc2','Aquaporin Z','95dd85',2),
        ('inner','1fx8','Glycerol facilitator','f6a9ba',2),
        ('inner','1pv7','Lactose permease','eabb79',3),
        ('periplasm','2dri','Ribose-binding protein','8bcfcc',2),
        ('periplasm','1dsb','DsbA oxidoreductase','eba95e',1),
        ('periplasm','1omp','Maltodextrin-binding protein','cf98c5',1)],
    'plant': [
        ('surface','1z98','Spinach aquaporin SoPIP2;1','fab366',5),
        ('surface','5ksd','AHA2 proton pump','dc7199',4),
        ('surface','5a2n','NRT1.1 nitrate transporter','9e8bea',2),
        ('surface','7aaq','STP10 sugar transporter','92d569',2),
        ('tonoplast','4a01','Vacuolar proton pyrophosphatase','acdc79',4),
        ('tonoplast','5i32','TIP2;1 aquaporin','ffab68',5),
        ('tonoplast','5e1j','TPC1 two-pore channel','dc82bc',2),
        ('lumen','1ag6','Plastocyanin','7cbfd4',1),
        ('stroma','1a70','Ferredoxin','e6a472',1),
        ('chlOuter','7bgh','Outer envelope channel OEP21','ac97e1',1),
        ('chlInner','5y78','Triose phosphate translocator','f4b768',1),
        ('chlBridge','7xzi','TOC-TIC protein import complex','f68083',1),
        ('thylakoid','1rwt','Light-harvesting complex II','f4dd74',8),
        ('thylakoid','3jcu','Photosystem II with light-harvesting complexes','43bfa8',2),
        ('thylakoid','6rqf','Cytochrome b6f complex','e98b89',2)]
}


def filename(folder,code):
    return folder/(code+('.ref.pdb' if code in SOLUBLE else '.opm.pdb'))


def envelope(types,shapes,instances):
    # Sample the curved envelope with a hard separation and an irregular
    # network of protein-rich regions. Relative weights remain illustrative.
    from scipy.spatial.transform import Rotation
    from itertools import product
    from math import sin,cos,sqrt,floor
    rng=np.random.default_rng(241)
    offsets=list(product(range(-1,2),repeat=3))
    for role,r,count in [('outer',380,12305),('inner',350,7239)]:
        pool=[t for t in types if t.get('localRole')==role]
        weights=np.array([t['weight'] for t in pool])
        chosen=rng.choice(len(pool),size=count,p=weights/weights.sum())
        bins={(0,37,0):[(0,380,0)]} if role=='outer' else {}
        for j in chosen:
            for _ in range(500):
                x=rng.uniform(-400-r,400+r)
                a=rng.uniform(-np.pi,np.pi)
                dx=x-max(-400,min(x,400))
                dy=sqrt(r*r-dx*dx)
                y,z=dy*cos(a),dy*sin(a)
                if role=='outer' and sin(x/26+z/37)+cos(y/32-z/22)+sin((x-y)/19)<-1.52:
                    continue
                u,v,w=floor(x/10.1),floor(y/10.1),floor(z/10.1)
                if all((x-i)**2+(y-k)**2+(z-l)**2>10.1**2 for du,dv,dw in offsets
                       for i,k,l in bins.get((u+du,v+dv,w+dw),())):
                    break
            else:
                raise ValueError('Envelope sampling failed')
            bins.setdefault((u,v,w),[]).append((x,y,z))
            normal=np.array([dx,y,z])/r
            tangent=np.array([0.,-sin(a),cos(a)])
            spin=rng.uniform(-np.pi,np.pi)
            tangent=tangent*cos(spin)+np.cross(normal,tangent)*sin(spin)
            quat=Rotation.from_matrix(np.stack([tangent,np.cross(normal,tangent),normal],axis=1)).as_quat()
            t=pool[j]
            instances.append((x,y,z,*quat,t['id']))
            t['placed']+=1

    # Small glycan repeat and peptide bridge, sampled on the local wall.
    strand=[(i*.53,0,.09*np.sin(i),.32,0) for i in range(-5,6)]
    strand.extend((0,i*.51,.15,.24,0) for i in range(1,8))
    types.append(dict(id=len(types),name='Peptidoglycan mesh',compartment='Cell wall',
                      kind='polymer',localRole='mesh',weight=1,placed=0,color=[.94,.75,.5],
                      structure=dict(source='Schematic'),sphere_offset=len(shapes),sphere_count=len(strand)))
    shapes.extend(strand)


def align_envelope(xyz,lines):
    """Fit one rigid 7XZI to parallel leaflets without stretching the intermembrane region."""
    # OPM puts TIC at z=0. Fit the other two dummy planes around TOC,
    # preserving their mean separation from TIC at the protein center.
    planes=[]
    for atom in ('N','O'):
        points=np.array([[float(row[i:i+8]) for i in (30,38,46)] for row in lines
                         if row.startswith('HETATM') and row[17:20]=='DUM' and
                         row[12:16].strip()==atom and float(row[46:54])>25])*.1
        a,b,d=np.linalg.lstsq(np.c_[points[:,:2],np.ones(len(points))],points[:,2],rcond=None)[0]
        planes.append([a,b,d])
    a,b,d=np.mean(planes,axis=0)
    center=xyz[:,:2].mean(axis=0)
    normal=np.array([-a,-b,1])
    z=normal/np.linalg.norm(normal)+[0,0,1]
    z/=np.linalg.norm(z)
    y=np.cross(z,[1,0,0])
    y/=np.linalg.norm(y)
    gap=(d+center@[a,b])*z[2]
    if not 12<gap<15:
        raise ValueError('Unexpected OPM envelope planes for 7XZI')
    xyz[:]=xyz@np.stack([np.cross(y,z),y,z],axis=1)
    xyz[:,2]-=center@z[:2]+gap
    return round(float(gap),3)


def append_compartments(path, folder, types, shapes, detail, instances):
    key=path.name

    def append(role,weight,cp,name,color,model,coarse,residues,mem,source,**meta):
        types.append(dict(id=len(types),name=name,color=color,structure=model,placed=0,
                          compartment=cp,localRole=role,weight=weight,
                          kind='membrane_protein' if mem else 'protein',
                          sphere_offset=len(shapes),sphere_count=len(coarse),
                          lod=dict(residue=[len(detail),len(residues)]),
                          provenance=dict(Geometry=source,Placement='Illustrative local mixture and density'),**meta))
        shapes.extend(coarse)
        detail.extend(residues)

    for role,code,name,col,weight in MODELS.get(key,[]):
        mem=code not in SOLUBLE
        lines=filename(folder,code).read_text().splitlines()
        atoms=[row for row in lines if row.startswith('ATOM  ') and row[12:16].strip()=='CA' and row[16] in ' A']
        if code=='1dsb':
            atoms=[row for row in atoms if row[21]=='A']
        xyz=np.array([[float(row[i:i+8]) for i in (30,38,46)] for row in atoms])*.1
        if role=='chlBridge':
            gap=align_envelope(xyz,lines)
        xyz[:,:2]-=xyz[:,:2].mean(axis=0)
        if not mem:
            xyz[:,2]-=xyz[:,2].mean()
        chains=sorted(set(row[21] for row in atoms))
        residues=[(*p,.32,8*chains.index(row[21])) for p,row in zip(xyz,atoms)]
        coarse=[]
        for j,chain in enumerate(chains):
            points=xyz[[row[21]==chain for row in atoms]]
            for i in range(0,len(points),7):
                group=points[i:i+7]
                coarse.append((*group.mean(axis=0),.32*np.cbrt(len(group)),8*j))
        cp=dict(outer='Outer membrane',inner='Inner membrane',surface='Plasma membrane',
                lumen='Grana',stroma='Chloroplast stroma',
                chlOuter='Chloroplast',chlInner='Chloroplast',chlBridge='Chloroplast',
                tonoplast='Vacuole',thylakoid='Grana',periplasm='Periplasm')[role]
        append(role,weight,cp,name,[v/255 for v in bytes.fromhex(col)],
               dict(source='PDB',id=code.upper(),oligomer=len(chains)),coarse,residues,mem,
               'OPM membrane frame, Cα positions' if mem else 'RCSB Cα positions')
        if key=='plant' and mem:
            t=types[-1]
            t['orientation']=dict(method='OPM ('+code.upper()+')')
            t['provenance']['Placement']='Mixed species teaching models. Frequencies and local positions are illustrative.'
            if role=='chlBridge':
                t.update(spanNm=gap,anchored=True)
                t['provenance']['Geometry']='Green algal TOC-TIC proxy. The two OPM membrane normals are averaged to fit parallel membranes.'

    if key=='ecoli':
        envelope(types,shapes,instances)
        return
    # Use the same two LODs, topology frames and relative weights as the
    # human reference. Exclude immune receptors and unanchored TM models.
    ref=Path(__file__).resolve().parents[1]/'data/build/human_tcell/scene'
    beads=np.fromfile(ref/'shapes.bin','<f4').reshape(-1,5)
    res=np.fromfile(ref/'shapes_residue.bin','<f4').reshape(-1,5)
    roles={'er_membrane':('er','Endoplasmic reticulum',True),
           'er_lumen':('erFluid','Endoplasmic reticulum',False),
           'golgi':('golgi','Golgi apparatus',True),
           'mito_matrix':('matrix','Mitochondria',False),
           'mito_outer_membrane':('mito','Mitochondria',True),
           'mito_inner_membrane':('innerMito','Mitochondria',True),
           'nucleus':('nuclear','Chromatin',False)}
    if key=='lung':
        roles={k:(role,k,mem) for k,(role,_,mem) in roles.items()
               if role in ('er','erFluid','golgi','mito','innerMito')}
    if key=='neuron':
        roles['plasma_membrane']=('surface','Plasma membrane',True)
    source=Path(__file__).resolve().parents[1]/'config'/'host_abundance.json'
    panel=json.loads(source.read_text()).get(key)
    used={}
    for t in json.loads((ref/'scene.json').read_text())['types']:
        cp=t['compartment']
        if key=='lung' and t['structure'].get('id')=='6QZP':
            a,n=t['sphere_offset'],t['sphere_count']
            b,m=t['lod']['residue']
            append('roughER',1,'er_membrane','ER-bound 80S ribosome',t['color'],t['structure'],
                   beads[a:a+n],res[b:b+m],False,'Human reference ribosome, illustrative ER placement')
            continue
        if cp not in roles or not t.get('gene') or t['radius']>11:
            continue
        role,group,mem=roles[cp]
        if role=='surface' and t['gene'] not in 'ATP1A1 ATP1B3 CD81 CD47 ITGB1 SLC2A3 SCAMP3 TMEM205'.split():
            continue
        if role=='golgi' and t.get('golgi_role')=='lumen':
            role,mem='golgiFluid',False
        if mem!=(t['frame']=='membrane') or used.get(role,0)>=28 or not t.get('lod',{}).get('residue'):
            continue
        used[role]=used.get(role,0)+1
        a,n=t['sphere_offset'],t['sphere_count']
        b,m=t['lod']['residue']
        append(role,max(1,t['copies']),group,t['name'],t['color'],t['structure'],
               beads[a:a+n],res[b:b+m],mem,'Human T-cell proxy, not cell-specific abundance',
               gene=t['gene'],uniprot=t['uniprot'],orientation=t.get('orientation'))
        if panel:
            entry=types[-1]
            row=panel['proteins'].get(t['uniprot'])
            if row:
                entry['weight']=row['ppm']
                entry['tissueAbundance']=dict(**row,url=panel['url'],tissue=panel['tissue'])
                entry['provenance']['Placement']='Relative PaxDb tissue weight within a selected role. Local density and placement are illustrative.'
    print(key,used)
