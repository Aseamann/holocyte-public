"""Illustrative T-cell contact patch in the local frame of the existing 7PHR site."""
from pathlib import Path
from difflib import SequenceMatcher
import json
import sys
import numpy as np

root = Path(__file__).resolve().parents[1]/'viewer'


def traces(path):
    chains = {}
    for line in Path(path).read_text().splitlines():
        if line.startswith('ATOM  ') and line[12:16].strip() == 'CA':
            chains.setdefault(line[21], []).append((line[17:20], [float(line[i:i+8])/10 for i in (38,46,30)]))
    return chains


def align(fixed, mobile):
    # Fit only matching CD3 residues. Variable domains bind different antigens.
    pairs = []
    for a,b in zip('CDEeZz','gdefab'):
        x,y = fixed[a], mobile[b]
        matches = SequenceMatcher(None,[r[0] for r in x],[r[0] for r in y],autojunk=False)
        for i,j,n in matches.get_matching_blocks():
            if n >= 5:
                pairs.extend((x[i+k][1],y[j+k][1]) for k in range(n))
    f,m = np.array(pairs).transpose(1,0,2)
    x,y = f-f.mean(0),m-m.mean(0)
    u,_,v = np.linalg.svd(y.T@x)
    rot = u @ np.diag([1,1,np.linalg.det(u@v)]) @ v
    rmsd = np.sqrt(np.mean(np.sum((y@rot-x)**2,axis=1)))
    if len(pairs)<350 or rmsd>.5:
        raise ValueError('Check CD3 chain mapping and OPM files')
    note = f'6JXR fitted to 7PHR using {len(pairs)} matched CD3 Cα pairs. RMSD {rmsd:.3f} nm.'
    print(note)
    return lambda p: (np.array(p)-m.mean(0))@rot+f.mean(0), note


def build(fixed, mobile):
    transform, note = align(traces(fixed), traces(mobile))
    types, shapes, instances = [], [], []
    def group(name, color, points, r, **extra):
        pts = np.array(points)
        center = pts.mean(0)
        i = len(types)
        types.append(dict(id=i, name=name, color=color, placed=1, kind='illustration',
                          compartment='Immune synapse', sphere_offset=len(shapes),
                          sphere_count=len(pts), **extra))
        shapes.extend([(*p,r,0) for p in pts-center])
        instances.append((*center,0,0,0,1,i))

    # Cyan comparison trace is optional and is never counted as another contact.
    matched = [p for c,rows in traces(mobile).items() if c in 'mngdefab' for _,p in rows]
    group('6JXR comparison', [.16,.98,.98], transform(matched),.24, comparison=True,
          structure={'source':'PDB','id':'6JXR'}, provenance={'Superposition':note})
    # The viewer builds both lipid leaflets and the opposing cytosol using
    # the same host packing and rendering pipeline as the T cell.
    def domain(code, chain):
        rows = traces(Path(fixed).parent / (code+'.pdb'))[chain]
        return np.array([p for _,p in rows])

    def frame(axis):
        y = axis / np.linalg.norm(axis)
        x = np.cross(y,[0,0,1])
        x /= np.linalg.norm(x)
        return np.stack([x,y,np.cross(x,y)],axis=1)

    def place(name,code,chain,color,points,note):
        group(name,color,points,.34,structure=dict(source='PDB',id=code,chain=chain),
              provenance=dict(Geometry=note), membrane='contact')

    def stalk(name,a,b,color,width):
        # Schematic remaining domains, connected to the last resolved residue.
        pts=[]
        for t in np.linspace(0,1,max(3,int(np.linalg.norm(b-a)*3))):
            r = width*(.42+.55*np.sin(t*np.pi*3)**2)
            q = a*(1-t)+b*t+[.55*np.sin(t*6.28),0,.34*np.sin(t*9.42)]
            for angle in np.arange(0,6,.63):
                pts.append(q+[r*np.cos(angle),0,r*np.sin(angle)])
        group(name,color,pts,.35,membrane='contact',
              provenance=dict(Geometry='Illustrative connector to the membrane, unresolved here'))

    # 7PHR ends before the target transmembrane segment. Preserve those
    # coordinates and label the short extension separately from the PDB.
    offsets = [[-51,0,0],[51,0,0],[-24,0,-41],[24,0,-41]]
    tail = np.asarray(traces(fixed)['H'][-1][1])
    for delta in [[0,0,0]]+offsets:
        start = tail+delta
        stalk('MHC I membrane anchor',start,np.array([start[0],22,start[2]]),[.43,.75,.5],.31)

    # Preserve the measured ICAM-1 / integrin domain interface in a rigid frame.
    icam,integrin = domain('1MQ8','A'),domain('1MQ8','B')
    axis = frame(icam[-1]-integrin.mean(0))
    origin = integrin.mean(0)
    for x in [-108,108]:
        for model,name,chain,y,color in [(icam,'ICAM-1','A',39,[.8,.72,.45]),
                                         (integrin,'LFA-1 αL I domain','B',-1,[.25,.72,.84])]:
            pts = (model-origin)@axis+[x,17,-3]
            place(name,'1MQ8',chain,color,pts,'1MQ8 bound domains. The membrane orientation is schematic.')
            stalk(name+' connector',pts[-1],np.array([x,y,-3]),color,1.3)

    # Only the separate CD28 and CD80 domains are experimentally resolved
    # here. No CTLA-4 or antibody coordinates are used for these molecules.
    for x in [-23,25]:
        for name,code,chain,sign,color in [('CD28','1YJD','C',-1,[.98,.76,.23]),
                                          ('CD80 (B7-1)','1I8L','A',1,[.79,.51,.91])]:
            p = domain(code,chain)
            pts=(p-p.mean(0))@frame(sign*(p[-1]-p.mean(0)))
            pts[:,1] += 8+sign*.32-(pts[:,1].max() if sign<0 else pts[:,1].min())
            pts += [x,0,-3]
            place(name,code,chain,color,pts,'Separate extracellular domain. The relative pose is illustrative.')
            stalk(name+' connector',pts[-1],np.array([x,20 if sign>0 else -1,-3]),color,.73)
    # Reuse the residue coordinates and radii from the measured pack. This
    # vignette is a single pickable illustration, not a resolved substrate
    # complex. The short traces are drawn separately from the PDB coordinates.
    cd8 = root/'scene_tcell'
    src = json.loads((cd8/'scene.json').read_text())
    model = next(t for t in src['types'] if (t.get('structure') or {}).get('id')=='5GJR')
    start, count = model['lod']['residue']
    core = np.fromfile(cd8/'shapes_residue.bin','<f4',count=count*5,offset=start*20).reshape(-1,5)
    a = .16
    rotation = np.array([[np.cos(a),np.sin(a),0],[-np.sin(a),np.cos(a),0],[0,0,1]])
    center = [-2,36,-2]
    i = len(types)
    offset = len(shapes)
    shapes.extend((*p,r,0) for p,r in zip(core[:,:3] @ rotation,core[:,3]))
    # Unequal pieces close to the folded substrate and barrel, in nm.
    # Flag 16 distinguishes the illustrative peptide traces in type colors.
    for path in [
        [(22,-2,0),(23,-1,1),(24,-1.4,1.4),(25,-.4,1),(26,-.1,2),
         (27,-1,2.5),(26,-2,3),(25,-1.4,3.3),(25.3,-.5,4),(26.5,-.2,4),
         (27.6,-1,3.5),(28,-2,2.3),(27.8,-2.5,1),(26.4,-2.8,1),(25,-2.3,1.7)],
        [(22.5,2,2),(23.2,2.6,2.4),(24,2.4,2.1),(24.6,3,1.6)],
        [(3,7.8,1.6),(4.3,7.1,1.3),(5,7.5,2.1),(6,7.2,2.6),(6.7,8,2.8)],
        [(-4,8.4,-1),(-3.4,9,-.4),(-2.6,8.6,.2)]
    ]:
        for u,v in zip(path,path[1:]):
            steps = int(np.ceil(np.linalg.norm(np.subtract(v,u))/.38))
            shapes.extend((*p,.49,16) for p in np.linspace(u,v,steps,endpoint=False))
        shapes.append((*path[-1],.49,16))
    types.append(dict(id=i,name='26S proteasome and illustrative fragments',kind='illustration',
                      compartment='Immune synapse',placed=1,color=[.22,.83,.73],
                      sphere_offset=offset,sphere_count=len(shapes)-offset,
                      structure=model['structure'],provenance=dict(
                          Geometry='Human 26S proteasome from PDB 5GJR. Substrate, peptides and placement are schematic.')))
    instances.append((*center,0,0,0,1,i))
    out = root/'contact'
    out.mkdir(exist_ok=True)
    j = dict(format='holocyte-scene',version=2,scene_version='1.2',types=types,alignment=note,
             receptorOffsets=offsets,
             files=dict(shapes='shapes.bin',instances='instances.bin'),lods=[],
             counts=dict(shape_spheres=len(shapes),instances=len(instances)),
             views=[dict(title='Receptor contacts',target=[0,16,0],dist=186,plane=6,
                         text='Zoom out to see both cells. A 15 nm cleft at TCR–pMHC widens to 34 nm near adhesion domains. CD28 and CD80 are separately resolved structures in illustrative poses.'),
                    dict(title='Infected target',target=[0,30,0],dist=98,plane=5,
                         text='The 26S proteasome (5GJR) cuts proteins into peptides. The gold traces are illustrative. Some peptides enter the ER for loading onto MHC I before display at the surface. The 7PHR example shows a tumor antigen, not a viral sequence.'),
                    dict(title='Adhesion interface',target=[108,19,-3],dist=66,plane=1,
                         text='PDB 1MQ8 captures ICAM-1 bound to the αL I domain of LFA-1. The stalks connecting these domains to the two membranes are illustrative.')])
    (out/'scene.json').write_text(json.dumps(j,indent=2)+'\n')
    for name,arr in [('instances',instances),('shapes',shapes)]:
        np.asarray(arr,'<f4').tofile(out/(name+'.bin'))


if __name__=='__main__':
    build(*sys.argv[1:])
