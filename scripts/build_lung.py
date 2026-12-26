"""Build the illustrated lung scene from 6XR8.cif, 7A94.cif and 6M17.cif."""
import json
import math
import struct
import sys
from datetime import date
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

root = Path(__file__).resolve().parents[1]
out = Path(sys.argv[4]) if len(sys.argv)>4 else root / 'viewer/lung'
out.mkdir(exist_ok=True, parents=True)
types, shapes, instances, detail = [], [], [], []
rng = np.random.default_rng(391)
library = root / 'data/build/human_tcell/scene'
catalog = json.loads((library / 'scene.json').read_text())['types']
coarse = np.fromfile(library / 'shapes.bin', dtype='<f4').reshape(-1, 5)


def soluble_model(source, color):
    """Keep the original soluble model panel. The region solver sets the positions."""
    index = len(types)
    types.append(dict(id=index, name=source['name'], color=color, kind=source['kind'],
                      compartment='cytosol', structure=source['structure'], placed=0,
                      provenance={'placement': 'Host protein panel'},
                      sphere_offset=len(shapes), sphere_count=source['sphere_count']))
    start = source['sphere_offset']
    shapes.extend(coarse[start:start+source['sphere_count']])


def group(name, color, points):
    # Center each shape for picking and keep its original world placement.
    points = np.asarray(points)
    center = points[:, :3].mean(axis=0)
    index = len(types)
    types.append(dict(id=index, name=name, color=color, kind='illustration',
                      structure=dict(source='Schematic'),
                      placed=1, sphere_offset=len(shapes), sphere_count=len(points)))
    instances.append((*center, 0, 0, 0, 1, index))
    for x, y, z, r in points:
        shapes.append((*(np.array([x, y, z]) - center), r, 0))


def shell(center, radius, count, bead):
    for i in range(count):
        y = 1 - 2 * (i + .5) / count
        r = math.sqrt(1 - y*y)
        a = i * 2.39996323
        yield (*np.add(center, radius * np.array([r*math.cos(a), y, r*math.sin(a)])), bead)


def backbone(path):
    """Return CA traces and residue-level side-chain centroids in the same frame."""
    rows, sides = {}, {}
    for line in Path(path).read_text().splitlines():
        if not line.startswith('ATOM '):
            continue
        fields = line.split()
        if fields[4] not in ('.', 'A'):
            continue
        chain, atom = fields[6], fields[3]
        point = [float(x)/10 for x in fields[10:13]]
        if atom == 'CA':
            rows.setdefault(chain, []).append(point)
        elif atom not in ('N','C','O','OXT') and fields[2] != 'H':
            sides.setdefault(chain,{}).setdefault(fields[8],[]).append(point)
    return ({k:np.array(v) for k,v in rows.items()},
            {k:np.array([np.mean(a,axis=0) for a in v.values()]) for k,v in sides.items()})


def focus_shape(t, data, description):
    t['lod'] = dict(residue=[len(detail),len(data)])
    t.setdefault('provenance',{})['Focus detail'] = description
    detail.extend(data)


def protein_detail(side):
    t = types[-1]
    start = t['sphere_offset']
    trace = np.array(shapes[start:start+t['sphere_count']])
    trace[:,3] = .255
    # Each chain keeps the exact same instance origin as the normal view.
    origin = np.array(instances[-1][:3])
    extra = [(*(p-origin),.24,0) for p in side]
    focus_shape(t, list(trace)+extra, 'Cα and side-chain centroids')


# Use both ACE2 chains in the 6M17 frame. The combined scene is a visual
# composite, with no fitted interface or inference of native oligomer abundance.
dimer, dimer_side = backbone(sys.argv[3])
assert set(dimer) == set('ABCDEF')
fusion = [174,0,0]
fusing_center = np.add(fusion,[0,52,0])
for label, auth, name, color in [
        ('B','B','ACE2 1',[.18,.80,.76]), ('E','D','ACE2 2',[.26,.63,.94])]:
    points = (dimer[label]-[15.65,15.65,13])[:,[1,2,0]]
    group(name,color,[(*point,.34) for point in points])
    types[-1].update(compartment='Binding complex',kind='protein',membrane='pm',
                     structure=dict(source='PDB',id='6M17',chain=auth),
                     provenance={'Placement':'Illustrative dimer on the apical surface'})
    protein_detail((dimer_side[label]-[15.65,15.65,13])[:,[1,2,0]])
    # A second copy stands next to the entry cutaway on the same surface.
    instances.append((*np.add(instances[-1][:3],[fusion[0]-29,0,-4]),0,0,0,1,len(types)-1))
    types[-1]['placed']=2


red = [.96, .41, .26]
mint = [.38, .94, .74]
gold = [1, .76, .28]
center = [0, 78, 0]
bound, bound_side = backbone(sys.argv[2])
for chain, trace in bound.items():
    if chain == 'D':
        continue  # the scene already contains the paired receptor
    # Keep the trimer intact, above the taller receptor illustration.
    points = (trace - [27, 27, 43]) @ np.array([[1,0,0], [0,0,1], [0,-1,0]])
    group('Bound spike ' + chain,red,[(*p,.34) for p in points+[0,5.4,0]])
    types[-1].update(structure=dict(source='PDB', id='7A94', chain=chain),
                     compartment='Binding complex', kind='protein')
    protein_detail((bound_side[chain]-[27,27,43]) @ np.array([[1,0,0],[0,0,1],[0,-1,0]])+[0,5.4,0])


def textured(points, jitter):
    return [(*np.add(p[:3], rng.uniform(-jitter, jitter, 3)), p[3]*rng.uniform(.88, 1.14))
            for p in points]


# Small, schematic integral proteins interrupt the two native lipid leaflets.
def virus_group(name, color, beads, integral=False):
    group(name, color, beads)
    types[-1]['compartment'] = 'Virus'
    if integral:
        types[-1]['membrane'] = 'envelope'


# All resolved trimer coordinates from the full-length preparation. Repeat one
# shape via viewer instances. Muted connectors denote unresolved membrane spans.
trimer, trimer_side = backbone(sys.argv[1])
assert sorted(map(len, trimer.values())) == [1107]*3
points = np.vstack([trimer[k] for k in 'ABC'])
origin = points.mean(axis=0)
points -= origin
points *= [1,-1,-1]
index = len(types)
types.append(dict(id=index, name='Spike trimer', color=red, kind='complex', compartment='Virus',
                  structure=dict(source='PDB', id='6XR8', chain='ABC'),
                  provenance={'coverage':'Resolved backbone only, residues 14 to 1162 with gaps'},
                  sphere_offset=len(shapes), sphere_count=len(points)))
shapes.extend([(*p,.34,0) for p in points])
side = (np.vstack([trimer_side[k] for k in 'ABC'])-origin)*[1,-1,-1]
focus_shape(types[-1], [(*p,.255,0) for p in points]+[(*p,.24,0) for p in side],
            'Cα and side-chain centroids')
links, glycans, axes = [], [], []


def stalk(base, axis, low, high):
    # Three gently twisted strands. These are illustrative, not fitted coordinates.
    a = np.cross(axis, [1,0,0] if abs(axis[0]) < .8 else [0,1,0])
    a /= np.linalg.norm(a)
    b = np.cross(axis, a)
    for y in np.arange(low, high, .47):
        for i in range(3):
            u = i*2*math.pi/3 + .57*y
            point = base + axis*y + .57*(a*math.cos(u)+b*math.sin(u))
            links.append((*point,.46))


stalk(np.zeros(3),np.array([0.,1.,0.]),30.4,40)
# Sparse branching silhouettes indicate the glycan coat without implying site assignments.
tips = []
for direction in shell([0,0,0],1,26,1):
    d = np.array(direction[:3])
    if d[2] < -.5:
        continue
    base = points[(points@d).argmax()]
    for step in range(5):
        tips.append(base+d*(.45+.41*step))
        if step > 2:
            tips.append(base+d*(.45+.41*step)+np.array([.55,0,.22]))

for *axis, _ in shell([0,0,0], 1, 32, 1):
    if axis[1] < -.87:
        continue
    n = np.array(axis)
    q = np.array([-n[1], n[0], 0, 1+n[2]])
    instances.append((*np.add(center, n*60), *(q/np.linalg.norm(q)), index))
    axes.append(n)
    stalk(center,n,38,50)
    vec = q[:3]/np.linalg.norm(q)
    for point in tips:
        rotated = point + 2*np.cross(vec,np.cross(vec,point)+point*q[3]/np.linalg.norm(q))
        glycans.append((*np.add(center,n*60+rotated),.34))
# Reuse the same coordinate library on the second particle. Keep the
# foreground of the cutaway clear and group its connectors for local focus.
first_links, first_glycans = links, glycans
links, glycans = [], []
for n in axes:
    if n[1] < -.54:
        continue
    q = np.array([-n[1],n[0],0,1+n[2]])
    instances.append((*(fusing_center+n*60),*(q/np.linalg.norm(q)),index))
    stalk(fusing_center,n,38,50)
    vec = q[:3]/np.linalg.norm(q)
    for point in tips:
        rotated = point + 2*np.cross(vec,np.cross(vec,point)+point*q[3]/np.linalg.norm(q))
        glycans.append((*(fusing_center+n*60+rotated),.34))
types[-1]['placed'] = sum(i[-1] == index for i in instances)
virus_group('Spike stalks and anchors', [.89,.46,.31], first_links, True)
virus_group('Illustrative spike glycans', [.84,.76,.44], first_glycans)
virus_group('Spike stalks and anchors', [.89,.46,.31], links, True)
virus_group('Illustrative spike glycans', [.84,.76,.44], glycans)
m_beads, e_beads = [], []
for i, (*xyz, _) in enumerate(shell([0,0,0],1,720,1)):
    axis = np.array(xyz)
    if axis[1] < -.994 or np.max(np.array(axes)@axis) > .997:
        continue
    side = np.cross(axis,[0,1,0])
    side /= np.linalg.norm(side)
    if i%29 == 0:
        e_beads.extend([(*np.add(center,r*axis),.94) for r in range(38,46)])
    else:
        for sign in [-1,1]:
            m_beads.extend([(*np.add(center,r*axis+sign*.68*side),.84) for r in range(37,46)])
virus_group('M protein', [.43,.63,.83], m_beads, True)
virus_group('E protein', [.97,.53,.38], e_beads, True)

for name,color,beads in [('M protein',[.43,.63,.83],m_beads),('E protein',[.97,.53,.38],e_beads)]:
    virus_group(name,color,[(*np.add(fusing_center,np.subtract(p[:3],center)),p[3])
                            for p in beads if p[1]>center[1]-32],True)

# Folded RNA winds through a three-dimensional set of RNP condensates.
strand, clusters = [], []
nodes = [np.array(p[:3]) for r,n in [(29,31),(14,7)] for p in shell(center,r,n,1)]
packing = np.random.default_rng(462)
prev = nodes[0]
while nodes:
    node = nodes.pop(np.argmin([np.linalg.norm(x-prev) for x in nodes]))
    for f in np.linspace(0,1,25):
        strand.append((*(prev*(1-f)+node*f),.79))
    for t in np.linspace(0,4*math.pi,48):
        strand.append((*(node+[4*math.cos(t),.66*(t-2*math.pi),4*math.sin(t)]),.86))
    for x,y,z,_ in shell(node,5.1,19,1):
        color_shift = rng.uniform(-.55,.55,3)
        clusters.extend(textured(shell(np.array([x,y,z])+color_shift,1.18,8,1.03),.32))
    # Vary the silhouettes and fill hollow cluster centers without adding RNA copies.
    for radius,count in [(2.3,13),(6.8,31)]:
        for x,y,z,_ in shell(node,radius,count,1):
            p = np.array([x,y,z]) + packing.uniform(-.6,.6,3)
            if np.linalg.norm(p-center) < 35.5:
                clusters.extend(shell(p,.85,5,1.14))
    prev=node
virus_group('Genomic RNA', gold, strand)
virus_group('Nucleoprotein clusters', [.34,.74,.76], clusters)

# Existing human models add texture and recognizable silhouettes on the apical surface.
residue = np.fromfile(library/'shapes_residue.bin', dtype='<f4').reshape(-1, 5)
for gene, color, locations in [
    ('CD81',[.56,.76,.45],[(-11,1),(13,-2),(8,8),(-7,-11)]),
    ('CD47',[.52,.7,.89],[(-15,-6),(16,-9),(-20,6),(22,4)]),
    ('ATP1A1',[.78,.51,.67],[(-9,10),(19,11),(9,-15),(-26,-11)])]:
    source = next(t for t in catalog if t.get('gene')==gene or (gene=='ATP1A1' and t['structure'].get('id')=='7E1Z'))
    start,count = source['lod']['residue']
    trace = residue[start:start+count,:3][:,[0,2,1]]*[1,1,-1]
    for x,z in locations+[(fusion[0]+32+locations[0][0]*.4,locations[0][1]-6),
                          (fusion[0]-42+locations[1][0],locations[1][1]-15)]:
        group(gene,color,[(*point,.34) for point in trace+[x,0,z]])
        types[-1].update(structure=source['structure'],membrane='pm',compartment='Apical surface',kind='protein')
brush=[]
for _ in range(820):
    x,z = rng.uniform([-147,-79],[265,44])
    if np.hypot(x,z)<22 or (abs(x)<15 and z>0):
        continue
    height = rng.uniform(5,14)
    if np.hypot(x-fusion[0],z)<32 or np.hypot(x-fusion[0]+29,z+4)<7:
        continue
    for h in np.arange(1.5,height,.69):
        brush.append((x+.9*math.sin(h*.56),h,z+.6*math.cos(h*.51),.62))
group('Apical glycocalyx',[.47,.79,.63],brush)
types[-1]['compartment']='Apical surface'

# Free cytosolic polysome. Ribosome geometry is experimental, RNA path and tethers schematic.
def mrna(x):
    return np.array([x,-86+6*math.sin(x/12),6*math.cos(x/13)])


polysome_start=len(types)
group('Viral RNA',gold,[(*mrna(x),.98) for x in np.arange(-147,-9,.7)])
ribosome = next(t for t in catalog if t['structure'].get('id')=='6QZP')
start, count = ribosome['lod']['residue']
trace = residue[start:start+count,:3]
sites = [-116,-76,-36]
for i,x in enumerate(sites):
    pos = mrna(x)
    group('80S ribosome (human)',mint,[(*p,.41) for p in trace+pos])
    types[-1].update(kind='complex',structure=ribosome['structure'],compartment='cytosol')
    group('Growing protein', red, [(*(pos+[3*math.sin(t/3),-10-t,4+2*math.cos(t/6)]), .96)
                                   for t in np.arange(0,23-i*6,.55)])
for t in types[polysome_start:]:
    t['motionGroup']=1
# A distinct entry cutaway. Revolve a smooth neck between the two bilayers.
def ring(radius, y, bead=.72):
    count = max(8, round(2*math.pi*radius/(bead*1.55)))
    phase = rng.random()
    for i in range(count):
        a = (i+phase)*2*math.pi/count
        yield (radius*math.cos(a),y,radius*math.sin(a),bead)


def entry(name, color, beads):
    group(name,color,[(*np.add(fusion,p[:3]),p[3]) for p in beads])
    types[-1].update(compartment='Membrane fusion')


for side in (-1,1):
    neck = []
    for a in np.linspace(-math.pi/2,math.pi/2,38):
        neck.extend(ring(17-(7+side*2)*math.cos(a),7+(7+side*2)*math.sin(a),.53))
    entry('Fusion pore',[.91,.64,.44],neck)
entry('Released viral RNA',gold,[(5*math.sin(y/4)+max(0,-y)*.45,y,-3+2*math.sin(y/3),1.05)
                                for y in np.arange(-46,69,.64)])
entry('Nucleoprotein clusters',[.33,.72,.76],
      [(x,y-26,z,r) for x,y,z,r in clusters if math.hypot(x,z)>8 and y>45])

# The first cell-scale Golgi cisterna is centered near (-65,-6519,0).
# Leave space between it and the compartment on the nuclear side.
assembly = [-76,-6667,0]
def local(name, color, beads):
    group(name, color, [(*np.add(assembly,p[:3]),p[3]) for p in beads])
    types[-1].update(compartment='ERGIC')


# Flattened, closed ERGIC sac. Sample along arclength so the two leaflets
# roll around the rim without a seam or a row of oversized end caps.
def warp(x,z):
    return (.00045*x*x + 4*math.sin(z/31+x/43))*min(1,(x*x+z*z)/3600)


bud_angle = 2.22


def cisterna():
    for side in (-2,2):
        rx,ry,rz = 170+side,54+side,102+side
        a = np.linspace(-math.pi/2,math.pi/2,2049)
        rho = np.sqrt(np.maximum(0,np.cos(a)))
        height = ry*np.sign(a)*np.sqrt(np.abs(np.sin(a)))
        arc = np.r_[0,np.cumsum(np.hypot(rx*np.diff(rho),np.diff(height)))]
        for d in np.arange(0,arc[-1],1.6):
            r = np.interp(d,arc,rho)
            h = np.interp(d,arc,height)
            count = max(1,round(2*math.pi*r*rx/1.6))
            for j in range(count):
                t = 2*math.pi*j/count + d*.18
                x,z = rx*r*math.cos(t),rz*r*math.sin(t)
                if h<0 and x*x+z*z<40**2:
                    continue
                yield x,18+h+warp(x,z),z,.98
        # Round the opening into the budding envelope. Both leaflets turn
        # through the fold, preserving their order around the bend.
        t = np.linspace(0,1,501)
        u = 1-t
        radius = 40*u**3 + 3*u*u*t*7 + 3*u*t*t*15 + t**3*42*math.sin(bud_angle)
        y = -36*u**3 - 3*u*u*t*36 - 3*u*t*t*49 + t**3*42*math.cos(bud_angle)
        dr,dy = np.gradient(radius),np.gradient(y)
        scale = side/np.hypot(dr,dy)
        radius,y = radius-scale*dy,y+scale*dr
        arc = np.r_[0,np.cumsum(np.hypot(np.diff(radius),np.diff(y)))]
        for d in np.arange(0,arc[-1],1.32):
            h = np.interp(d,arc,y)
            for x,_,z,r in ring(np.interp(d,arc,radius),h,.9):
                yield x,h+warp(x,z)*(1-d/arc[-1]),z,r


local('Secretory membrane (ERGIC)',[.36,.75,.63],cisterna())
# Break up the lumen with a recessed layer of illustrative cargo.
cargo = []
for _ in range(950):
    x,y,z = rng.uniform([-149,-30,-83],[149,65,-54])
    beads = textured(shell([x,y,z],1.8,6,1.24),.45)
    if ((x/161)**2+(z/94)**2)**2+((y-18-warp(x,z))/46)**4 < 1:
        cargo.extend(beads)
local('Lumen cargo',[.38,.55,.62],cargo)

local('Assembling particle',[.74,.52,.77],
      [p for side in (-2,2) for a in np.linspace(0,bud_angle,73)
       for p in ring((42+side)*math.sin(a),(42+side)*math.cos(a),1.02)])
local('Packaged RNA',gold,[(22*math.sin(t),2.3*t,16*math.sin(t*2)-5,1.16)
                          for t in np.arange(-12,12,.04)])
local('Nucleoprotein clusters',[.39,.74,.8],
      [p for x,y,z,_ in shell([0,0,0],27,38,1)
       for p in textured(shell([x,y,z],5,33,1.78),.5)])
# Cytosolic material and the adjacent Golgi stack come from cell streaming.
for pos,radius in [([-94,6,-19],28),([103,23,-8],21),([72,-12,-36],14)]:
    local('Transport vesicle',[.49,.69,.66],textured(shell(pos,radius,1800,1.25),.28))
    local('Vesicle cargo',[.84,.61,.45],
          [p for x,y,z,_ in shell(pos,radius*.55,24,1)
           for p in textured(shell([x,y,z],2.7,14,1.35),.38)])
# These layers share contacts across multiple types, including children
# with separate visibility controls. Their positions define the illustration.
for t in types:
    if 'motionGroup' not in t:
        t['anchored']=True
# A recessed cytosolic layer leaves a clear sight line to the polysome.
# Restrict the library to compact, soluble human models.
palette = [[.35,.49,.72], [.43,.49,.68], [.52,.45,.7], [.36,.57,.66], [.53,.54,.75]]
soluble = [t for t in catalog if t['compartment'] == 'cytosol' and t['kind'] == 'protein'
           and 3 < t['radius'] < 5 and 8 <= t['sphere_count'] <= 26]
for i,source in enumerate(soluble[:18]):
    soluble_model(source,palette[i % len(palette)])

# Only generic cellular material is repeatable. Keep all illustration groups out
# of the tiles, including the high-detail ribosomes of the featured polysome.
templates = {}
source_instances = np.fromfile(library/'instances.bin',dtype='<f4').reshape(-1,8)
remap = {}


def tile(key, rows, size):
    rows = rows.copy()
    for old in np.unique(rows[:,7]).astype(int):
        if old not in remap:
            source = catalog[old]
            index = len(types)
            remap[old] = index
            start = source['sphere_offset']
            entry = {k:source[k] for k in ('name','kind','gene','structure','compartment','color','membrane','components','note') if source.get(k)}
            if source['kind']=='complex' and source.get('components'):
                entry['machine'] = source['structure']['id']
            entry.update(id=index, placed=0, sphere_offset=len(shapes),sphere_count=source['sphere_count'],
                         provenance={'placement':'Illustrative human tissue tile'})
            types.append(entry)
            shapes.extend(coarse[start:start+source['sphere_count']])
    rows[:,7] = [remap[int(t)] for t in rows[:,7]]
    filename = 'template_'+key+'.bin'
    rows.astype('<f4').tofile(out/filename)
    templates[key] = dict(file=filename,tile_nm=size,count=len(rows))


tile('nucleus',np.fromfile(library/'template_nucleus.bin',dtype='<f4').reshape(-1,8),160)
for key,compartment,origin in [('cyto','cytosol',[-40,-80,-220]),('mito','mito_matrix',[-90,-194,-20])]:
    ids = [t['id'] for t in catalog if t['compartment']==compartment and t['radius']<15]
    rows = source_instances[np.isin(source_instances[:,7],ids)]
    rows[:,:3] -= origin
    tile(key,rows[np.all((rows[:,:3]>=0)&(rows[:,:3]<100),axis=1)],100)
patch=[]
for x in range(-90,100,20):
    for z in range(-90,100,20):
        gene = rng.choice(['CD81','CD47','ATP1A1'])
        old = next(t['id'] for t in catalog if t.get('gene')==gene or (gene=='ATP1A1' and t['structure'].get('id')=='7E1Z'))
        patch.append((x+rng.uniform(-5,5),0,z+rng.uniform(-5,5),-.70710678,0,0,.70710678,old))
tile('surface',np.array(patch),200)

# Schematic groups have no deposited residues. Subdivide their surface in
# focus mode to resolve finer texture without assigning fictional residues.
fine_rng = np.random.default_rng(781)
for t in types:
    if t['kind']!='illustration' or t.get('compartment') not in ('Virus','Membrane fusion','ERGIC'):
        continue
    i,n = t['sphere_offset'], t['sphere_count']
    a = np.asarray(shapes[i:i+n])
    normals = fine_rng.normal(size=(n,3,3))
    normals /= np.linalg.norm(normals,axis=2,keepdims=True)
    beads = np.repeat(a[:,None,:],3,axis=1)
    beads[:,:,:3] += normals*a[:,None,3:4]*.44
    beads[:,:,3] *= .69
    focus_shape(t,beads.reshape(-1,5),'Illustrative surface texture')

# Only the local host roles are streamed. Keep the infection landmarks unique.
from holocyte.pack_compartments import append_compartments
append_compartments(out,None,types,shapes,detail,instances)
templates['golgi']=dict(library=True,types=[t['id'] for t in types if t.get('localRole') in ('golgi','golgiFluid')],
                        membrane_per_nm2=.006,lumen_g_per_l=120,
                        provenance='Illustrative human T-cell mixture and display density')
for t in types:
    if t.get('localRole') in ('golgi','golgiFluid'):
        t['golgi_share']=t['weight']
        t['golgi_role']='membrane' if t['localRole']=='golgi' else 'lumen'
        t['frame']='membrane' if t['localRole']=='golgi' else 'centroid'

from holocyte import lung_macro
large = lung_macro.append(types,shapes,detail,templates)

bounds = [[-180,-140,-110],[290,150,110]]
for t in types:
    t.setdefault('compartment', 'Infection illustration')
# Nucleus outline and its depth below the airway surface come from one ciliated cell in a FIB-SEM
# volume of human airway (config/shapes/lung.json). Neighboring cells interlock there and are not
# segmented, so the tapering side walls are a drawing sized to fit that nucleus.
seen = json.loads((root/'config/shapes/lung.json').read_text())
nuclear = np.array(seen['nucleus']['surface'], float)
latitude = (np.arange(len(nuclear))+.5)/len(nuclear)*np.pi-np.pi/2
around = np.arange(nuclear.shape[1])/nuclear.shape[1]*2*np.pi
extent = [float(np.abs(v).max()) for v in (nuclear*np.cos(latitude)[:,None]*np.cos(around),
          nuclear*np.cos(latitude)[:,None]*np.sin(around), nuclear*np.sin(latitude)[:,None])]
context = dict(version=1, seed=91,
    cell=dict(center=[0,-13600,0], radii=[6500,13600,6300], color=[.38,.73,.72]),
    shape=dict(kind='columnar', noise=.014, seed=45, taper=.5, cilia=dict(count=260,length=[5800,7000],radius=125),
               source=seen['source'], measured=seen['measured'], method=seen['method']),
    # On the line through the Golgi stack, so the ERGIC stop keeps its place beside it.
    nucleus=dict(center=[-774,-seen['nucleus']['depth'],0], radii=extent, surface=seen['nucleus']['surface'], color=[.55,.47,.78], pores_per_um2=5),
    cytoplasm_color=[.42,.5,.72], mitochondria=dict(count=190, apical=.62, radius=185, length=[800,2100], color=[.9,.47,.38]),
    golgi=dict(on=True,color=[.94,.71,.35],position=[-54.8, 7220.8, 0]), granules=dict(count=0, color=[.52,.7,.75],name='Vesicles'),
    # Tracks and bodies go around the assembly site and its transport vesicles.
    keep_clear=[[*assembly,330]],
    macro=large, region=dict(box=bounds,pm_y=0))
scene = dict(templates=templates,fusion_center=fusing_center.tolist(),assembly_center=assembly,illustration='lung', format='holocyte-scene', version=2, scene_version='1.11', context=context, built=date.today().isoformat(),
             caption='Illustrative epithelial cell. Choose Infection site to explore the molecular cutaway. Placement and timing are schematic.',
             organism={'name':'Human lung epithelium · SARS-CoV-2 illustration'}, bounds=bounds,
             region={'box':bounds}, lods=[dict(name='residue',file='shapes_residue.bin',count=len(detail))], files={'instances':'instances.bin','shapes':'shapes.bin'},
             membranes=[dict(id='pm', shape='plane', center=[55,0,0], axis=[0,1,0], basis=[[1,0,0],[0,0,-1]], size=[470,220], thickness=4,holes=[[fusion,17.1]]),
                        dict(id='envelope',shape='sphere',center=center,radius=42,thickness=4,
                             lipid_colors=[[.73,.48,.7],[.82,.61,.76]],lipid_weights=[.76,.24]),
                        # The fusing particle. Same sphere as the free virion, with the bottom cap
                        # removed where it opens into the plasma membrane: the pore beads cover
                        # that neck. 17.6 nm reaches the rim at horizontal radius 17, which is
                        # where the bead envelope used to stop.
                        dict(id='fusing_envelope',shape='sphere',center=fusing_center.tolist(),radius=42,thickness=4,
                             holes=[[np.add(fusing_center,[0,-42,0]).tolist(),17.6]],
                             lipid_colors=[[.73,.48,.7],[.82,.61,.76]],lipid_weights=[.76,.24])],
             types=types, counts=dict(instances=len(instances), shape_spheres=len(shapes)),
             sources=['https://www.rcsb.org/structure/6M17','https://www.rcsb.org/structure/6XR8','https://www.rcsb.org/structure/7A94','https://www.rcsb.org/structure/6QZP','https://pmc.ncbi.nlm.nih.gov/articles/PMC11721117/',
                      seen['source']['url'],'https://www.pnas.org/doi/10.1073/pnas.2318771121'],
             views=[
                 dict(title='Spike and ACE2', target=[0,18,0], dist=72,
                      text='Illustrative composite of the 7A94 spike trimer and the 6M17 ACE2 dimer (teal and blue). The interface is schematic.'),
                 dict(title='Inside virus', target=[0,69,0], dist=246, cut=True,
                      text='Two lipid leaflets enclose RNA (gold) and nucleoprotein (teal). Interior packing and M and E proteins are illustrative.'),
                 dict(title='Surface spikes', target=[0,83,51], dist=85,
                      text='6XR8 comes from full-length spike. Its three chains have resolved coordinates from 14 to 1162 with gaps.'),
                 dict(title='Membrane fusion', target=[fusion[0],38,0], dist=234, cut=True,
                      text='An illustrative surface-entry route. The viral and host membranes join around a pore, releasing viral RNA into the cytosol.'),
                 dict(title='Translation', target=[-76,-85,0], dist=131, cut=True, plane=25,
                      text='Three human 80S ribosomes read a short stretch of viral RNA in the cytosol. The gold strand is a schematic segment of a longer RNA. Coral chains show growing proteins.'),
                 dict(title='Assembly · ERGIC', target=assembly, dist=395, cut=True,
                      text='A new particle buds from the cytosol into the ER–Golgi intermediate compartment near the Golgi stack. The cut reveals packaged RNA.')])
spike_type = next(t['id'] for t in types if t['name'] == 'Spike trimer')
for t in types:
    # Preserve separate IDs and colors, but clip the five chains as a unit.
    # Each translated dimer copy inherits its own translated section anchor.
    if t['compartment'] == 'Binding complex':
        origin = next(row[:3] for row in instances if row[7] == t['id'])
        t['clipOffset'] = ([0,12,0] - np.asarray(origin,dtype=np.float32)).tolist()
    if t['name'].startswith('Bound spike ') or t['id'] == spike_type:
        t['family'] = 'spike'
    elif t['name'] in ('Spike stalks and anchors', 'Illustrative spike glycans'):
        t['parentType'] = spike_type
        t['glycanChild'] = t['name'] == 'Illustrative spike glycans'
from holocyte.refine_scenes import refine
refine('lung', scene, shapes)
lung_macro.shares(scene)
from holocyte.pack_refined import rebuild
instances=rebuild('lung', scene, out, np.asarray(instances,dtype='<f4'), shapes)
from build_mobile_detail import pack_mobile
full = np.asarray(detail, dtype='<f4').tobytes()
(out/'shapes_residue.bin').write_bytes(full)
(out/'shapes_mobile.bin').write_bytes(pack_mobile(scene, full))
(out/'scene.json').write_text(json.dumps(scene, indent=2)+'\n')
for name, data in [('instances',instances), ('shapes',shapes)]:
    (out/f'{name}.bin').write_bytes(b''.join(struct.pack('<'+'f'*len(row), *row) for row in data))
