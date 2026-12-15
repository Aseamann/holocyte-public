"""Build the three schematic teaching scenes. Dimensions are illustrative, in nm."""
from pathlib import Path
from math import sin, cos, pi, sqrt, exp, sinh, cosh
import gzip
import json
import sys
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from holocyte.pack_cytosol import append_cytosol
from holocyte.pack_compartments import append_compartments

ROOT = Path(__file__).resolve().parents[1] / 'viewer'
OUTPUT = ROOT
TEAL, GOLD, CORAL = '4fbea7', 'ffcc58', 'fc785e'
BLUE, ICE, PLUM = '536994', '8ecde6', 'aa78b9'


class Plate:
    def __init__(self, key, title, source):
        self.path = OUTPUT / key
        self.path.mkdir(exist_ok=True, parents=True)
        self.title, self.source = title, source
        self.layers, self.views = {}, []
        self.models = {}
        self.notes = {}
        self.anchors = {}
        self.bodies = []
        self.ribosomes = []
        self.chains = {"6WLB":3}
        self.rng = np.random.default_rng(45)

    def bead(self, name, color, pos, radius):
        self.layers.setdefault((name, color), []).append((*pos, radius))

    def reserve(self,name,center,half,box=False):
        # Require a separating axis for sibling volumes, including bead radii.
        # Nested contents such as grana and nucleoli belong to the parent.
        c,h=np.asarray(center,float),np.asarray(half,float)
        for other in self.bodies:
            gaps=abs(c-other['center'])-h-other['half']
            if gaps.max()<24:
                raise ValueError(f"{name} at {center} overlaps {other}")
        self.bodies.append(dict(name=name,center=c.tolist(),half=h.tolist(),box=box))

    def shell(self, name, color, center, axes, radius, count, transform=None):
        if name in ('Nucleus','Chloroplast','Vacuole','Mitochondria') or name.endswith(' nucleus'):
            self.reserve(name,center,np.asarray(axes)+radius)
            self.bodies[-1]['axes']=list(axes)
        for j in range(count):
            u = 1 - (2*j+1)/count
            t = j*2.39996323
            v = sqrt(1-u*u)
            xyz = np.array(center)+np.array(axes)*[u,v*cos(t),v*sin(t)]
            self.bead(name, color, transform(*xyz) if transform else xyz, radius)

    def stop(self, title, target, dist, text, cut=None):
        self.views.append(dict(title=title, target=target, dist=dist, text=text,
                               cut=cut is not None, plane=cut or 0))

    def scatter(self, center, axes, spacing, accept):
        """Random sequential packing with hard exclusions and a soft edge."""
        bins = {}
        center, axes = np.array(center), np.array(axes)
        for pos in self.rng.uniform(center-axes,center+axes,(int(42*np.prod(axes/spacing)),3)):
            if not accept(*pos):
                continue
            x,y,z = (int(v//spacing) for v in pos)
            if any((pos[0]-a)**2+(pos[1]-b)**2+(pos[2]-c)**2<spacing**2
                   for i in (x-1,x,x+1) for j in (y-1,y,y+1) for k in (z-1,z,z+1)
                   for a,b,c in bins.get((i,j,k),())):
                continue
            bins.setdefault((x,y,z),[]).append(pos)
            yield pos

    def molecule(self, name, color, pdb, pos, randomize=True):
        if pdb not in self.models:
            # RCSB assembly files use label_asym_id for generated copies.
            with gzip.open(ASSEMBLIES / (pdb+'.cif.gz'), 'rt') as f:
                rows = [row.split() for row in f if row.startswith('ATOM ')]
            atoms = [r for r in rows if r[3] in ('CA','P') and r[4] in ('.','A')]
            self.chains[pdb] = len({r[6] for r in atoms})
            coords = np.array([r[10:13] for r in atoms],float)/10
            coords -= coords.mean(axis=0)
            if pdb == '3KG2':
                # Approximate receptor axis from the long principal axis.
                axis = np.linalg.svd(coords,full_matrices=False)[2][0]
                if axis[2]<0:
                    axis *= -1
                side = np.cross(axis,[0,1,0])
                side /= np.linalg.norm(side)
                coords = coords @ np.array([side,axis,np.cross(side,axis)]).T
                coords[:,1] -= coords[:,1].min()+3.5
            residues = [(*q,.47 if r[3]=='P' else .32,4 if r[3]=='P' else 0)
                        for q,r in zip(coords,atoms)]
            self.models[pdb] = (name,color,residues,[])
        q = self.rng.normal(size=4) if randomize else np.array([0,0,0,1])
        self.models[pdb][3].append((*pos,*(q/np.linalg.norm(q))))

    def reference(self, code, name, color, chains, note):
        """Cα trace of a selected experimental domain or assembly, first model."""
        text=(ASSEMBLIES/(code.lower()+'.ref.pdb')).read_text().split('ENDMDL')[0]
        rows=[r for r in text.splitlines() if r.startswith('ATOM  ') and r[21] in chains
              and r[12:16].strip()=='CA' and r[16] in ' A']
        xyz=np.array([[float(r[i:i+8]) for i in (30,38,46)] for r in rows])*.1
        xyz-=xyz.mean(axis=0)
        self.chains[code]=len(chains)
        self.notes[code]=note
        self.models[code]=(name,color,[(*q,.32,8*chains.index(r[21])) for q,r in zip(xyz,rows)],[])
        return xyz

    def save(self):
        if self.bodies:
            for key,pts in self.layers.items():
                if key[0] not in ('Cytoplasm','Soma cytoplasm'): continue
                p=np.asarray(pts)
                keep=np.ones(len(p),bool)
                for body in self.bodies:
                    d=np.abs(p[:,:3]-body['center'])
                    h=np.asarray(body['half'])+p[:,3:]
                    keep &= (d>h).any(axis=1) if body['box'] else ((d/h)**2).sum(axis=1)>1
                self.layers[key]=p[keep]
            # Same conserved nucleosome geometry as the CD8 scene. Locations
            # along chromatin in these two illustrations are schematic.
            ref=ROOT.parent/'data/build/human_tcell/scene'
            data=json.loads((ref/'scene.json').read_text())
            model=next(t for t in data['types'] if t['structure'].get('id')=='1KX5')
            off,n=model['lod']['residue']
            beads=np.fromfile(ref/'shapes_residue.bin','<f4',count=n*5,offset=20*off).reshape(-1,5)
            self.models['1KX5']=('Nucleosome','9c80c3',beads,[])
            self.chains['1KX5']=10
            model=next(t for t in data['types'] if t['structure'].get('id')=='6QZP')
            off,n=model['lod']['residue']
            beads=np.fromfile(ref/'shapes_residue.bin','<f4',count=n*5,offset=20*off).reshape(-1,5)
            self.models['6QZP']=('ER-bound ribosomes','e59aa1',beads,self.ribosomes)
            self.chains['6QZP']=1  # polymer count not inferred from the trace
        types, shapes, instances, detail = [], [], [], []
        for i, ((name, color), pts) in enumerate(self.layers.items()):
            anchor = self.anchors.get(name)
            name = name.split('@')[0]
            points = np.array(pts)
            center = points[:, :3].mean(axis=0)
            instances.append((*center, 0, 0, 0, 1, i))
            types.append(dict(id=i, name=name, kind='illustration', compartment=name, placed=1,
                              color=[int(color[j:j+2], 16)/255 for j in (0,2,4)],
                              structure=dict(source='Schematic'), sphere_offset=len(shapes),
                              sphere_count=len(pts)))
            if name in ('Messenger RNA','Nascent chain'):
                types[-1]['motionGroup']=1
            if name=='Chromosome':
                # Schematic helical backbones on the illustrated path. This
                # layer has no sequence or genome-length interpretation.
                path=points[:,:3]-center
                lengths=np.r_[0,np.cumsum(np.linalg.norm(np.diff(path,axis=0),axis=1))]
                d=np.arange(0,lengths[-1],.36)
                xyz=np.array([np.interp(d,lengths,v) for v in path.T]).T
                t=np.gradient(xyz,axis=0)
                t/=np.linalg.norm(t,axis=1)[:,None]
                a=np.cross(t,[0,0,1])
                a/=np.maximum(1e-6,np.linalg.norm(a,axis=1))[:,None]
                b=np.cross(t,a)
                phase=(d*2*pi/3.5)[:,None]
                offset=.88*(a*np.cos(phase)+b*np.sin(phase))
                types[-1].update(lod=dict(residue=[len(detail),len(d)*3]),
                                  provenance=dict(Geometry='Illustrative paired DNA strands on a compressed path'))
                for beads,flag in [(xyz+offset,0),(xyz,4),(xyz-offset,0)]:
                    detail.extend([(*q,.39,flag) for q in beads])
            if anchor is not None:
                types[-1]['attachment']=anchor
            shapes.extend([(*((x,y,z)-center), r, 0) for x,y,z,r in points])
        allpts = np.concatenate(list(self.layers.values()))
        for pdb,(name,color,residues,placements) in self.models.items():
            # Group adjacent residues into coarse beads, retaining the full
            # assembly as an independent focus-box LOD.
            cells = {}
            for x,y,z,r,flag in residues:
                key = (*np.floor(np.array([x,y,z])/1.12),flag)
                cells.setdefault(key,[]).append((x,y,z,r))
            start = len(shapes)
            for key,group in cells.items():
                pts = np.asarray(group)
                shapes.append((*pts[:,:3].mean(axis=0),np.cbrt(sum(pts[:,3]**3)),key[-1]))
            idx = len(types)
            types.append(dict(id=idx,name=name,kind='protein',compartment=name,placed=len(placements),
                              color=[int(color[j:j+2],16)/255 for j in (0,2,4)],
                              structure=dict(source='PDB',id=pdb),
                              provenance={'Placement':'Illustrative, counts are not measured abundances',
                                          'Geometry':'RCSB assembly 1, protein Cα and RNA phosphate positions'},
                              sphere_offset=start,sphere_count=len(shapes)-start,
                              lod=dict(residue=[len(detail),len(residues)])))
            # Keep a type-local range so thousands of free ribosomes do
            # not become part of the three-ribosome teaching assembly.
            if pdb=='4YBB':
                types[-1].update(motionGroup=1,motionRange=[self.polysome_start,3])
            elif pdb=='1EMA':
                types[-1]['motionGroup']=1
            elif pdb in ('2O97','8CXM','2OMF','6WLB','3QR3','2MWK','3KG2','1TUB','1KX5','6QZP'):
                types[-1]['anchored']=True
            if self.chains[pdb]>1:
                types[-1]['structure'].update(oligomer=self.chains[pdb],assembly=1)
            if pdb in self.notes:
                types[-1]['provenance']['Geometry']=self.notes[pdb]
            if pdb=='6QZP':
                types[-1]['provenance'].update(Geometry='Human 80S ribosome proxy, PDB 6QZP. Attachment poses are illustrative.')
                types[-1]['kind']='complex'
            if pdb=='1KX5':
                types[-1]['provenance'].update(Geometry='1KX5 histone and DNA proxy from the T-cell scene')
            if pdb=='8CXM':
                types[-1]['attachment']=self.anchors['Flagella@0']
            if pdb=='2OMF':
                types[-1].update(kind='membrane_protein',localRole='outer',weight=5,compartment='Outer membrane')
                types[-1]['provenance'].update(Geometry='OPM 2OMF trimer, heavy atoms in the close-up',
                                               Membrane='2.52 nm hydrophobic core, illustrative lipid and sugar composition')
            if pdb=='6WLB':
                types[-1]['provenance'].update(Geometry='OPM-oriented 6WLB trimer, protein Cα positions',
                                                Assembly='Six copies per illustrative rosette')
            instances.extend((*point,idx) for point in placements)
            detail.extend(residues)
        meta = append_cytosol(self,types,shapes,detail)
        cytosol_view=len(self.views)-1
        # Additional destinations go after the original public IDs. The
        # tour and the sidebar share the same spatial reading order.
        if self.path.name=='neuron':
            for name,offset,title,text in [
                ('ER',-19,'Rough ER by the nucleus','The green sheets curve alongside the nucleus. Ribosomes sit on the cytoplasmic side. The interior contains a selection of soluble proteins.'),
                ('Golgi',7,'The dendritic side','Look for the two faces of a gold cisterna. This stack faces a dendritic pole, an arrangement seen in some hippocampal neurons. The exact placement here is illustrative.')]:
                b=next(v for v in self.bodies if v['name']==name)
                self.stop(title,list(np.array(b['center'])+np.array([*b['normal'],0])*offset),137,text,2)
                self.views[-1].update(molecular=True)
            self.tour=[4,5,11,10,6,0,1,8,2,3,7,9]
        elif self.path.name=='plant':
            self.stop('Traffic at the cell surface',[505,0,0],85,'Pink proton pumps use ATP to push protons out of the cell. Look for gold water channels, violet nitrate transporters and green sugar transporters alongside them. The mixture illustrates several plant species.',3)
            self.views[-1].update(molecular=True,pitch=.28,yaw=.08)
            self.tour=[4,5,6,7,8,0,9,1,2,3]
        elif self.path.name=='ecoli':
            self.stop('Nucleoid DNA',[0,84,-55],127,'Follow the violet strands among the surrounding proteins. HU binding sites and this shortened DNA path are illustrative.',-52)
            self.views[-1].update(molecular=True)
            self.tour=[4,8,5,0,6,10,1,2,7,3,9]
        assert sorted(self.tour)==list(range(len(self.views)))
        append_compartments(self.path,ASSEMBLIES,types,shapes,detail,instances)
        np.asarray(detail,'<f4').tofile(self.path/'shapes_residue.bin')
        bounds = [fn(allpts[:,:3]+sign*allpts[:,3:],axis=0).tolist()
                  for fn,sign in [(np.min,-1),(np.max,1)]]
        j = dict(format='holocyte-scene', version=2, scene_version='2.6', built='2026-12-13',
                 bodies=self.bodies, templates=dict(cytosol=meta), organism=dict(name=self.title), types=types, bounds=bounds,
                 views=self.views, sources=[self.source,meta['url']]+['https://www.rcsb.org/structure/'+k for k in self.models],
                 environment=self.path.name, tour=self.tour, cytosolView=cytosol_view, home=self.home, regionView=self.region,
                 lods=[dict(name='residue', file='shapes_residue.bin', stride=5, spheres=len(detail))],
                 caption='PaxDb-based cytosol in an illustrative cell. '+self.views[0]['text'],
                 files=dict(shapes='shapes.bin', instances='instances.bin'),
                 counts=dict(instances=len(instances),shape_spheres=len(shapes)))
        j['sources'].extend('https://www.rcsb.org/structure/'+t['structure']['id'] for t in types
                            if t.get('localRole') and t['structure']['source']=='PDB')
        if self.path.name=='ecoli':
            j['sources'].append('https://pmc.ncbi.nlm.nih.gov/articles/PMC8612244/')
        if self.path.name=='plant':
            j['envelopeGap']=next(t['spanNm'] for t in types if t.get('localRole')=='chlBridge')
            j['sources'].append('https://pubmed.ncbi.nlm.nih.gov/26676644/')
            # A short repeat for local wall patches outside the teaching rosette.
            fiber=[(.53*i,.82*cos(a+.07*i),.82*sin(a+.07*i),.39,0)
                   for i in range(-8,8) for a in np.arange(0,2*pi,pi/4)]
            types.append(dict(id=len(types),name='Cellulose microfibril',kind='polymer',
                              compartment='Cell wall',placed=0,localRole='wallFiber',weight=1,
                              color=[.94,.76,.44],structure=dict(source='Schematic'),
                              sphere_offset=len(shapes),sphere_count=len(fiber),
                              provenance=dict(Geometry='Illustrative cellulose bundle. Layer directions and spacing are schematic.')))
            shapes.extend(fiber)
            j['sources']+=['https://pubmed.ncbi.nlm.nih.gov/21413151/',
                           'https://pmc.ncbi.nlm.nih.gov/articles/PMC2634231/',
                           'https://pubmed.ncbi.nlm.nih.gov/21110939/']
            j['sources']+=['https://www.uniprot.org/uniprotkb/P07982/entry',
                           'https://pmc.ncbi.nlm.nih.gov/articles/PMC1197436/',
                           'https://pmc.ncbi.nlm.nih.gov/articles/PMC3243370/']
            j['grana']=self.grana
            for name,color,weight,beads in [
                ('Water · sampled','71c8eb',85,[(0,0,0,.154,0),(.09,0,0,.10,0),(-.024,.093,0,.10,0)]),
                ('Dissolved ions','a8e9d4',10,[(0,0,0,.19,0)]),
                ('Soluble sugars','f6cb71',5,[(.24*cos(a),.24*sin(a),0,.16,0) for a in np.arange(0,6,pi/3)])]:
                types.append(dict(id=len(types),name=name,kind='solute',compartment='Vacuole',placed=0,
                                  localRole='sap',weight=weight,color=[n/255 for n in bytes.fromhex(color)],
                                  structure=dict(source='Schematic'),sphere_offset=len(shapes),sphere_count=len(beads),
                                  provenance=dict(Placement='Sparse visual sample, not a concentration estimate')))
                shapes.extend(beads)
            j['counts']['shape_spheres']=len(shapes)
        if self.path.name=='neuron':
            j['sources'].append('https://pubmed.ncbi.nlm.nih.gov/16337914/')
            j['vesicles']=self.vesicles
            j['sources'].append('https://pmc.ncbi.nlm.nih.gov/articles/PMC5002394/')
        from holocyte.refine_scenes import refine
        refine(self.path.name, j, shapes)
        from holocyte.pack_refined import rebuild
        instances=rebuild(self.path.name, j, self.path, np.asarray(instances,dtype='<f4'), shapes)
        (self.path/'scene.json').write_text(json.dumps(j,indent=2)+'\n')
        for name, arr in [('shapes',shapes), ('instances',instances)]:
            np.asarray(arr,'<f4').tofile(self.path/(name+'.bin'))
        print(self.path.name,len(shapes))


def porin(p):
    # OPM provides the membrane normal (+Z out) and hydrocarbon half-width.
    # Every placement already rotates +Z to its local normal. Keep the
    # unrotated OPM frame for both LODs, including the addressable trimer.
    lines=(ASSEMBLIES/'2omf.opm.pdb').read_text().splitlines()
    assert '12.6' in lines[0] and 'OMPF' in lines[2]
    atoms=[row for row in lines if row.startswith('ATOM  ') and row[16] in ' A']
    xyz=np.array([[float(row[i:i+8]) for i in (30,38,46)] for row in atoms]) * .1
    xyz[:,:2]-=xyz[:,:2].mean(0)
    chain=sorted(set(row[21] for row in atoms))
    assert len(chain)==3
    radii={'N':.157,'C':.17,'O':.152,'S':.18}
    detail=[(*point,radii[row[13]],8*chain.index(row[21])) for point,row in zip(xyz,atoms)]
    p.chains['2OMF']=3
    p.models['2OMF']=('OmpF porin','ffc261',detail,[])
    # One addressable trimer for the close-up. Other copies use the same
    # membrane library across the entire cylinder and its rounded caps.
    p.models['2OMF'][3].append((0,380,0,-sqrt(.5),0,0,sqrt(.5)))


def bacterium():
    p = Plate('ecoli','E. coli · plasmid and protein','https://www.genome.gov/genetics-glossary/Plasmid')
    # Coarse envelope remains continuous when the local leaflet patch unloads.
    porin(p)
    surface_rng = np.random.default_rng(1106)
    for r,color,label in [(380,'449b98','Outer membrane'),(362,'e8bd83','Cell wall'),(350,'70babb','Inner membrane')]:
        for j in range(48000):
            x = (2*(j+.5)/48000-1)*(400+r)
            rad = sqrt(max(0,r*r-max(0,abs(x)-400)**2))
            # Break up the lattice without displacing the membrane normal.
            a = 2.39996323*j + surface_rng.uniform(-2.8,2.8)/max(1,rad)
            p.bead(label,color,(x,rad*cos(a),rad*sin(a)),surface_rng.uniform(6.55,7.45))
    # A swept bundle with separate anchors, hooks and gradually developing helices.
    for i,(y,z) in enumerate([(-218,28),(-90,190),(88,-130),(235,35),(16,220)]):
        start = np.array([-400-sqrt(380**2-y*y-z*z),y,z])
        for name in ['Flagella','Filament ridges','Flagellar motor']:
            p.anchors[f'{name}@{i}']=start.tolist()
        axis = (start+[400,0,0])/380
        side = np.cross(axis,[0,0,1])
        side /= np.linalg.norm(side)
        for d in range(-42,37,2):
            radius = 16 if d in range(-40,-30) or abs(d)<4 else 6
            for a in np.arange(0,2*pi,.23):
                p.bead(f'Flagellar motor@{i}',GOLD,start+d*axis+radius*(cos(a)*side+sin(a)*np.cross(side,axis)),2.6)
        def filament(t):
            a = 2*pi*(1.17+.08*i)*t+i*.48
            amp = 176*(1-exp(-t*8))
            return start + axis*(36+80*(1-exp(-t*17))) + [-t*(1770+85*i),
                 amp*sin(a)+t*(i-2)*64,amp*cos(a)+t*45*sin(i)]
        if i==0:
            core = filament(.34)
            tangent = filament(.341)-filament(.339)
            tangent /= np.linalg.norm(tangent)
            q = np.array([-tangent[1],tangent[0],0,1+tangent[2]])
            p.molecule('Flagellin core','80ebd9','8CXM',core,False)
            p.models['8CXM'][3][0] = (*core,*(q/np.linalg.norm(q)))
        for t in np.linspace(0,1,1140):
            pt = filament(t)
            if i==0 and np.linalg.norm(pt-core)<25: continue
            p.bead(f'Flagella@{i}','8ed4cc',pt,10)
            for k in range(3):
                phi = k*2*pi/3+t*370
                p.bead(f'Filament ridges@{i}','69b3b9',pt+[0,8*cos(phi),8*sin(phi)],3.6)
    for _ in range(40800):
        x,y,z = p.rng.uniform([-735,-335,-335],[735,335,335])
        if max(0,abs(x)-400)**2+y*y+z*z>335**2: continue
        if (x-370)**2+y*y<134**2 and abs(z)<40: continue
        if (x+316)**2+(y-73)**2<118**2 and abs(z)<60: continue
        if p.rng.random()<.16:
            p.molecule('70S ribosome','e78093','4YBB',(x,y,z))
        else:
            p.bead('Cytoplasm',p.rng.choice([BLUE,'7996b0','607caf']),(x,y,z),p.rng.uniform(5,10))
    p.reference('2O97','HU heterodimer','72e2c5','AB','E. coli HU, PDB 2O97 chains A and B. DNA contacts are illustrative.')
    from scipy.spatial import cKDTree
    for i,t in enumerate(np.linspace(0,2*pi,19000)):
        q=np.array([480*cos(t)+60*cos(37*t),134*sin(9*t)+50*sin(47*t),-105+50*sin(33*t)])
        p.bead('Chromosome','cf80dd',q,3.1)
        if i%24==0:
            p.molecule('HU heterodimer','72e2c5','2O97',q+[3*cos(i),3*sin(i),1.2],False)
    # The DNA-rich region is permeable to small proteins. Keep bulky
    # 70S models and coarse cytoplasm beads off the chromosome centerline.
    tree=cKDTree(np.asarray(p.layers[('Chromosome','cf80dd')])[:,:3])
    ribosomes=p.models['4YBB'][3]
    ribosomes[:]=[v for v in ribosomes if tree.query(v[:3])[0]>17]
    for key,pts in p.layers.items():
        if key[0]=='Cytoplasm':
            p.layers[key]=[q for q in pts if tree.query(q[:3])[0]>q[3]+4]
    for t in np.linspace(0,2*pi,1900):
        for sign in [-1,1]:
            r = 101+14*sin(3*t)+1.1*sign*cos(165*t)
            p.bead('Plasmid insert' if t<1.28 else 'Plasmid',CORAL if t<1.28 else GOLD,
                   (370+r*cos(t),r*sin(t),12*sin(3*t)+1.1*sign*sin(165*t)),.92)
    for x in np.arange(-412,-220,.5):
        p.bead('Messenger RNA',GOLD,(x,105+5*sin((x+480)/25),0),.86)
    p.polysome_start=len(ribosomes)
    for i,x in enumerate([-378,-315,-252]):
        y=105+5*sin((x+480)/25)
        p.molecule('70S ribosome','e78093','4YBB',(x,y,0),False)
        for t in range(52+25*i):
            p.bead('Nascent chain',TEAL,(x+1.6*cos(t*.34),y-9-t*.36,1.6*sin(t*.34)),.52)
        p.molecule('Green fluorescent protein','76ef86','1EMA',(x,y-10-(52+25*i)*.36,0))
    # Search the periodic tile for the GroEL tour target. The browser fills
    # the entire cytosol from that tile, including the message neighborhood.
    p.blockers = [(*pos[:3],13) for pos in p.models['4YBB'][3]]
    def clear(x,y,z,r):
        return z< -15-r or (abs(y-105)>19+r and (y<48-r or min(abs(x-u) for u in [-378,-315,-252])>9+r))
    p.volume = ([-426,-12,-45],[-206,172,15],clear)
    p.stop('Two envelopes, one cell',[0,0,0],1510,'Follow the coral ribosomes along the edge of the violet chromosome. The smaller gold loop on the right carries its own genetic instructions.',20)
    p.views[-1]['aspect'] = 1.8
    p.stop('A borrowed gene',[370,0,0],565,'Find the coral arc on the gold plasmid. It represents a gene copied along with this DNA circle. That is the idea behind molecular cloning.',19)
    p.views[-1].update(loopView=True,pitch=.02,yaw=.02,aspect=.68)
    p.stop('Three readers, one message',[-315,92,0],202,'Several ribosomes can read one RNA at the same time. Look for three green chains of different lengths emerging from the pink particles.',12)
    p.views[-1].update(aspect=1.32,focus=75)
    p.stop('Which molecule would you keep?',[-315,69,0],17,'The green barrel is GFP, a fluorescent protein originally found in a jellyfish. Purification separates the product from its crowded surroundings outside the cell.',4)
    p.stop('A bundle in motion',[-1110,0,0],2530,'Trace the long corkscrews back to independent motors on the cell. A swimming bacterium can gather its flexible filaments into a bundle. Lengths are compressed here.')
    p.views[-1].update(aspect=2.45,yaw=-.16,pitch=.19)
    p.stop('Where rotation starts',[-710,-218,28],254,'Gold rings mark a motor in the envelope. A flexible hook joins it to a helical filament. The rings and filament ridges are schematic.',28)
    p.stop('A pore through the outer membrane',[0,380,0],23,'The three openings belong to one OmpF trimer. Small solutes can pass through the outer membrane here. A second membrane still separates them from the cytoplasm.',8)
    p.views[-1].update(pitch=1.39,yaw=-.21,cut=False,focus=11)
    p.stop('The ribosome up close',[-315,106,0],47,'This E. coli ribosome uses PDB 4YBB. Gold marks the RNA backbone among the protein chains. The message and emerging chain illustrate translation.',12)
    p.stop('Inside a flagellum',core.tolist(),54,'What looks like a single thread is a tube built from repeating flagellin proteins. This short exposed core comes from cryo-EM of E. coli K-12 (8CXM). The surrounding filament is illustrated.')
    p.views[-1].update(yaw=-.24,pitch=-.23)
    p.home,p.region = 4,6
    p.save()


def secretory_system(p, er, golgi, polarity=0):
    """Representative rough ER cisternae and a separate curved Golgi stack."""
    # The local y axis points outward from the nuclear envelope.
    def stack(tag,base,shift,half,axis):
        center=np.array(base,dtype=float)
        if not polarity:
            center[1]+=shift
        matrix=np.array([[axis[1],axis[0],0],[-axis[0],axis[1],0],[0,0,1]])
        p.reserve(tag,center,abs(matrix)@half,True)
        p.bodies[-1]['normal']=list(axis)
        return lambda x,y,z:center+matrix@[x,y-shift,z]
    E=stack('ER',er,190,[571,320,260],[polarity,0] if polarity else [0,1])
    G=stack('Golgi',golgi,250,[552,302,231],[-polarity,0] if polarity else [0,1])
    for i in range(4):
        for x in np.arange(-550,552,22):
            for z in np.arange(-242,243,22):
                y=i*123+58*sin(x/174+i*.39)+24*cos(z/94+x/238)
                for side in [-1,1]:
                    p.bead('Endoplasmic reticulum','62b5ae',E(x,y+side*21,z),13)
                if (x+z)%132==0 and z%44==0:
                    p.ribosomes.append((*E(x,y+36,z),0,0,-polarity*sqrt(.5),sqrt(.5) if polarity else 1))
    for i in range(6):
        width=436-17*abs(i-3)
        for x in np.arange(-width,width,18):
            for z in np.arange(-190,191,18):
                y=80*i+98*(x/width)**2+19*cos(z/81+i*.3)
                p.bead('Golgi apparatus','e8ae56',G(x,y,z),13+9*(abs(x)/width)**5)
        for side in [-1,1]:
            p.shell('Transport vesicles','f3c772',G(side*(width+65),i*80+110,-65+i*13),
                    [27]*3,7,155)


def chromatin_domains(p, center, axes, nucleolus, clearance, radius, count, color, seed):
    """Illustrative short, irregular paths inside the envelope, excluding the nucleolus."""
    rng=np.random.default_rng(seed)
    span=np.asarray(axes)-radius
    center=np.asarray(center)
    def inside(q):
        return np.sum((q/span)**2)<1 and np.linalg.norm(q-nucleolus)>clearance+radius
    remaining=count
    while remaining:
        point=rng.uniform(-span,span)
        if not inside(point):
            continue
        drift=rng.normal(size=3)
        for _ in range(min(remaining,int(rng.integers(18,80)))):
            p.bead('Chromatin',color,center+point,radius*rng.uniform(.76,1))
            remaining-=1
            for trial in range(12):
                drift=drift*(.72 if not trial else .2)+rng.normal(size=3)
                drift/=np.linalg.norm(drift)
                q=point+drift*radius*1.46
                if inside(q):
                    point=q
                    break
            else:
                break


def soma_mitochondria(p,origin,seed):
    """Distribute mitochondria in the volume available around this nucleus."""
    rng=np.random.default_rng(seed)
    placed=0
    for _ in range(500):
        unit=rng.normal(size=3)
        unit/=np.linalg.norm(unit)
        axes=rng.integers([315,205,186],[492,309,286]).tolist()
        if rng.random()<.42:
            axes[0],axes[1]=axes[1],axes[0]
        half=np.array(axes)+61
        offset=unit*[5100,4400,4200]*rng.uniform(.69,.86)
        if np.linalg.norm(offset/[5100,4400,4200])+max(half)/4200>.958:
            continue
        center=origin+offset
        if any(np.max(abs(center-b['center'])-half-b['half'])<90 for b in p.bodies):
            continue
        p.shell('Mitochondria','ed9768',center,axes,61,175)
        placed+=1
        if placed==10:
            return
    raise ValueError('Could not place soma mitochondria')


def nerve():
    p = Plate('neuron','Neuron · chemical synapse','https://openstax.org/books/introduction-behavioral-neuroscience/pages/5-3-synapse-formation-and-maturation')
    # Held et al. Fig 2C, cultured hippocampal boutons. Dimensions in nm.
    p.source = 'https://atbweb.stanford.edu/atb_publications/held_liang_PNAS_2024.pdf'
    # Tang et al. Fig 1, representative ~80 nm RIM nanoclusters.
    clusters = [(-19,0),(-95,-73),(98,-25),(28,-112),(24,97)]
    def face(x,z):
        return 3.8*sin(x/70+z/60)+2*cos(z/38)-.00013*x*x
    # Two apposed surfaces share curvature across the active zone. Outside
    # it the bouton flares laterally and the spine narrows toward its neck.
    def surface(s,r,a):
        t=max(0,(r-177)/123)
        x,z = r*cos(a),r*sin(a)
        w = 1+.036*sin(3*a+.6*s)+.022*cos(5*a+1)
        x *= 1+t*((1.16 if s>0 else .91)*w-1)
        z *= 1+t*((.91 if s>0 else .85)*w-1)
        return x,face(x,z)+s*(13+(.000025*r*r)+(1-sqrt(max(0,1-t*t)))*(90 if s>0 else 115)),z
    # Cluster the receptors without intersecting adjacent extracellular domains.
    receptors = [(-19,0)]
    for cx,cz in clusters:
        for _ in range(54):
            x,z = p.rng.normal([cx,cz],20)
            if (x-cx)**2+(z-cz)**2>39**2 or (z>0 and abs(z)<20 and abs(x+19)<32): continue
            if min((x-u)**2+(z-v)**2 for u,v in receptors)<17**2: continue
            receptors.append((x,z))
    for x,z in receptors:
        p.molecule('AMPA receptor',CORAL,'3KG2',(x,face(x,z)-15,z),False)
    for sign,name,color,deep in [(1,'Sending terminal','58b9af','347f90'),(-1,'Receiving spine','ab8ed8','7664a1')]:
        for layer in [0,4]:
            # Golden-angle sampling avoids a grid aligned to the viewing axis.
            # Radially graded leaflet resolution, with no rectangular insert.
            for i in range(62000):
                u = 2.55*sqrt((i+.5)/62000)
                r = 300*sinh(u)/sinh(2.55)
                a = i*2.39996323
                x,y,z = surface(sign,r,a)
                if sign<0 and r<178 and min((x-v)**2+(z-w)**2 for v,w in receptors)<3.2**2:
                    continue
                size = .63*sqrt(cosh(u)*sinh(u)/u)
                p.bead(name,color if not layer else deep,(x,y+sign*layer,z),size)
            # Continue around the outer rim, then close toward an off-axis neck.
            for i in range(21000):
                a = i*2.39996323
                t = (i+.5)/21000
                x,y,z=surface(sign,300,a)
                scale = (1-t**2)**.46*(1+.058*sin(5*t+3*a)*sin(pi*t))
                x = x*scale + sign*84*t**2
                z *= scale
                y += sign*(layer+t*(412 if sign>0 else 282))
                p.bead(name,color,(x,y,z),4.7)
    # Eight membrane-proximal vesicles, followed by a non-overlapping reserve.
    vesicles=[]
    for x,z in [(-19,0),(-95,-73),(98,-25),(28,-112),(24,97),(-135,19),(65,30),(-67,102)]:
        vesicles.append((x,face(x,z)+46,z,24.35))
    for _ in range(6000):
        if len(vesicles)==94: break
        x,y,z=p.rng.normal([0,177,-14],[158,91,104])
        r=p.rng.uniform(21.6,27.1)
        if y<89 or y>355 or (x/251)**2+(z/190)**2+((y-204)/218)**2>1: continue
        if min((x-a)**2+(y-b)**2+(z-c)**2-(r+d+4)**2 for a,b,c,d in vesicles)<0: continue
        vesicles.append((x,y,z,r))
    assert len(vesicles)==94
    for i,(x,y,z,r) in enumerate(vesicles):
        p.shell('Synaptic vesicles','f2a568',[x,y,z],[r-1.8]*3,2.1,638)
        p.shell('Vesicle lining','c76a54',[x,y,z],[r-4.3]*3,2.15,361)
        for _ in range(72):
            v=p.rng.normal(size=3)
            p.bead('Glutamate','ffda72',[x,y,z]+v*17/max(2,np.linalg.norm(v)),1.04)
        if i<8:
            for a in np.arange(0,2*pi,1.25):
                for h in range(9):
                    p.bead('Vesicle tethers','f6c482',(x+cos(a)*(7+h*.65),y-r+2-h,z+sin(a)*(7+h*.65)),.92)
        near=[q for q in vesicles[:i] if np.linalg.norm(np.array(q[:3])-[x,y,z])<78]
        for q in near[:2]:
            for t in np.arange(.36,.64,.02):
                p.bead('Vesicle connectors','ce8d84',np.array(q[:3])*t+np.array([x,y,z])*(1-t),1.16)
    # A heterogeneous postsynaptic density beneath the receptor groups,
    # with aligned active-zone material, as in the microscopy references.
    for i in range(6200):
        cx,cz=clusters[i%len(clusters)]
        x,z = p.rng.normal([cx,cz],30)
        if x*x+z*z>176**2: continue
        y=face(x,z)
        q = p.rng.uniform(19,33)
        p.bead('Postsynaptic density','e397b2',(x,y-q,z),p.rng.uniform(1.25,2.55))
        if i%3==0 and (x-cx)**2+(z-cz)**2>14**2:
            p.bead('Active zone','76dfca',(x,y+p.rng.uniform(19,27),z),2.06)
    for i in range(164):
        x,z=p.rng.uniform(-168,168,2)
        if x*x+z*z>175**2 or min((x-u)**2+(z-v)**2 for u,v in receptors)<110: continue
        for h in range(-12,13):
            p.bead('Cleft bridges','76accd',(x+1.8*sin(i+h*.16),face(x,z)+h,z),1.27)
    for _ in range(98):
        x,z=p.rng.normal([-19,0],14)
        p.bead('Glutamate',GOLD,(x,face(x,z)+p.rng.uniform(1.7,11),z),.59)
    # Spine heads are rich in actin. Keep mitochondria out of the spine.
    for i in range(98):
        x,z = p.rng.uniform(-135,135,2)
        for h in range(112):
            a=i+1.22*h
            q=[x*(1-h/157)+21*sin(h/22+i)+1.4*cos(a),-54-2.5*h,z+22*sin(h/32+i)+1.4*sin(a)]
            p.bead('Actin network','7999bc',q,2.45)
    p.vesicles=vesicles
    p.blockers = vesicles + p.layers[('Actin network','7999bc')]
    def cytoplasm(x,y,z,r):
        return abs(y)>40+r and (x/211)**2+((abs(y)-167)/167)**2+(z/159)**2<1
    p.volume = ([-145,-185,-90],[145,185,75],cytoplasm)
    p.shell('Mitochondria','df8169',(35,409,-30),(117,40,49),3.8,3070)
    for t in np.arange(-96,96,.65):
        p.bead('Cristae','fad38c',(35+t,409+26*sin(t*.36),-28),3.3)
    # Coarser peripheral cytosol away from the aligned release machinery.
    for i in range(22400):
        x,y,z=p.rng.uniform([-308,59,-213],[308,392,203])
        if (x/302)**2+((y-207)/231)**2+(z/205)**2>1: continue
        if y>350 and abs(x-35)<141 and abs(z+30)<60: continue
        if min((x-a)**2+(y-b)**2+(z-c)**2-(r+5)**2 for a,b,c,r in vesicles)>0:
            p.bead('Bouton cytoplasm','598598',(x,y,z),p.rng.uniform(2.6,5.1))
        if (x/233)**2+((y-176)/164)**2+(z/192)**2<1 and abs(x)>98:
            p.bead('Spine cytoplasm','8a84ac',(x,-y,z),p.rng.uniform(2.4,4.9))
    p.stop('A chemical synapse',[0,48,0],1680,'Look for the orange vesicles above the cleft and the pink layer below. Cryo-electron tomography shows this asymmetry between a sending bouton and a receiving spine.',14)
    p.views[-1].update(pitch=.04,yaw=-.07)
    p.stop('The vesicle reserve',[0,164,0],655,'This bouton contains 94 vesicles, matching one study’s average in the imaged volume. Most sit well back from the membrane. Follow the fine connectors to the front row.',4)
    p.stop('Across the cleft',[-19,0,0],188,'A vesicle is tethered above the membrane. Gold dots represent glutamate after release. The gap here is about 24 nm, guided by cryo-electron tomography.',10)
    p.stop('Aligned protein clusters',[-19,-5,0],127,'Super-resolution imaging reveals clusters across the gap. The pink scaffold concentrates receptors beneath a release site. The alignment is statistical and varies between synapses.',8)
    # Each thin process starts at its own terminal. A smooth elbow
    # transitions from the vertical neck into the long axon or dendrite.
    for sign,color,label in [(1,TEAL,'Sending neuron'),(-1,'a88ad3','Receiving neuron')]:
        origin = np.array([-sign*14500,sign*11100,0])
        # Each soma has its own dendritic pole. The Golgi faces that
        # pole, with the ER on the opposing perinuclear surface.
        axes=(2500,2300,2200)
        secretory_system(p,origin+[sign*(axes[0]+500),-sign*245,0],
                          origin+[-sign*(axes[0]+505),sign*390,0],sign)
        p.shell(label,color,origin,(5100,4400,4200),157,12500)
        p.shell(label+' nucleus',PLUM,origin,axes,132,4100)
        for _ in range(10600):
            q = p.rng.uniform(-1,1,3)
            a,b,c=q*[5100,4400,4200]
            if .60<np.linalg.norm(q)<.97:
                p.bead('Soma cytoplasm','7a92ab',origin+q*[5100,4400,4200],132)
        chromatin_domains(p,origin,np.array(axes)-132,[750,0,0],904,74,4600,'9678ba',211+sign)
        soma_mitochondria(p,origin,418+sign)
        p.shell('Nucleolus','df95ca',origin+[750,0,0],[800]*3,104,280)
        for i in range(8):
            angle = -1.22+i*.49
            axis = np.array([-sign*cos(angle),sign*sin(angle),.18*sin(i)])
            side = np.array([-axis[1],axis[0],.15])
            for j in range(93):
                c = origin+axis*(4220+j*142)+side*380*sin(j/12)
                p.bead(label,color,c,490-4*j)
                if j in (34,58,75):
                    direction = (-1)**(j+i)
                    for k in range(49):
                        branch = c+axis*(98*k+420*sin(k/11))+side*direction*(80*k+315*sin(k/8))
                        branch += np.array([120*sin(k/5),85*sin(k/3),440*sin(k/9)])
                        p.bead(label,color,branch,211-3.2*k)
        name = 'Axon' if sign>0 else 'Dendrite'
        for t in np.linspace(0,.80,480):
            v = origin*t + sign*np.array([84+1450*sin(t*pi*2),(469 if sign>0 else 385)+1750*sin(t*2*pi),100*sin(4*pi*t)])
            radius = (70+(206 if sign>0 else 345)*(1-exp(-t*9)))
            for a in np.linspace(0,2*pi,18,endpoint=False):
                p.bead(name,color,v+[radius*.78*cos(a),radius*.16*cos(a),radius*.78*sin(a)],radius*.24)
            p.bead('Axoplasm','6896ac',v,radius*.60)
        for i in range(7 if sign>0 else 0):
            x,z = 27*cos(2*pi*i/7),27*sin(2*pi*i/7)
            for j in range(16):
                p.molecule('Tubulin',ICE,'1TUB',(x+76,sign*(505+8*j),z))
    p.stop('Connected neurons',[0,0,0],105000,'Start at the turquoise cell body. Follow its axon toward the lavender dendrite. The two meet in the middle, where a tiny fluid gap keeps their membranes separate. Branch lengths are compressed.')
    p.views[-1].update(aspect=1.92,yaw=.06,pitch=.04)
    p.stop('At the sending cell',[-14500,11100,0],20500,'The pink nucleolus sits inside the nucleus. Proteins needed at the distant terminal travel along the axon from this cell body.',0)
    p.stop('From axon to spine',[0,0,0],2750,'Trace the turquoise axon into its swollen tip. Directly below, a spine reaches up from the receiving dendrite.')
    p.stop('A glutamate receptor',[-19,-10,0],51,'A four-part AMPA receptor spans the lower membrane. Its large extracellular domains reach into the cleft. PDB 3KG2 captures an antagonist-bound state.',6)
    p.stop('Looking down on release',[-21,6,0],481,'From the vesicle side, look across the islands of coral receptors. The clustered arrangement follows super-resolution microscopy. The individual positions are illustrative.',5)
    p.views[-1].update(pitch=1.5,yaw=.04,axis='y',plane=3)
    p.views[-1].update(focus=147)
    p.home,p.region = 4,7
    p.save()


def wall(opm):
    p = Plate('plant','Plant cell · cellulose wall','https://pdb101.rcsb.org/motm/254')
    lines = Path(opm).read_text().splitlines()
    if '6WLB' not in next(l for l in lines if l.startswith('HEADER')):
        raise ValueError('Expected OPM 6WLB')
    def xyz(line):
        x,y,z = [float(line[i:i+8])/10 for i in [30,38,46]]
        return np.array([x,z,-y])
    trimer = np.array([xyz(l) for l in lines if l.startswith('ATOM  ') and l[12:16].strip()=='CA'])
    if len(trimer)!=2160:
        raise ValueError('Unexpected 6WLB trimer')
    paths = [[xyz(l) for l in lines if l.startswith('HETATM') and l[17:20]=='BGC'
              and l[21]==chain and l[12:16].strip()=='C2'] for chain in 'ABC']
    # Carve only where the transmembrane belt actually passes through the
    # leaflets. A circular hole would leave detached gaps between the lobes.
    belt = trimer[np.abs(trimer[:,1])<2.1][:,[0,2]]
    mask = set()
    for i in range(6):
        a=i*pi/3
        for xx,zz in belt@np.array([[cos(a),sin(a)],[-sin(a),cos(a)]])+[14*cos(a),14*sin(a)]:
            for u in range(round(xx)-2,round(xx)+3):
                for v in range(round(zz)-2,round(zz)+3):
                    if (u-xx)**2+(v-zz)**2<1.45**2:
                        mask.add((u,v))
    # One continuous membrane around the row of synthases. Sample
    # concentric rounded contours from the centerline out, limiting samples
    # per contour at large radii. A separate seed preserves organelle poses.
    rng = np.random.default_rng(721)
    length, stop, samples = 255, 3500, 258
    d = 1.05
    while d<stop:
        perimeter = 2*(length+pi*d)
        step = 2.1 + 2*pi*max(0,d-38)/samples
        n = round(perimeter/step)
        phase = rng.random()
        for i in range(n):
            u = (i+phase)*perimeter/n
            sign = 1 if u<perimeter/2 else -1
            u %= perimeter/2
            if u<length:
                x,z = u-length/2,d
            else:
                a = (u-length)/d
                x,z = length/2+d*sin(a),d*cos(a)
            jitter = min(.22,.055+.0013*d)
            x,z = np.array([x,z])*sign + rng.uniform(-jitter,jitter,2)*step
            x -= 12.5
            if d<30 and any((round(x-i),round(z)) in mask for i in [-140,-10,115]):
                continue
            height = max(0, 2-max(d-45,0)/28)
            size = min(.77,.61+.0015*d)
            for y in ([-height,height] if height else [0]):
                p.bead('Plasma membrane',TEAL,(x,y,z),step*size*rng.uniform(.94,1.06))
        d += step
    p.models['6WLB'] = ('Cellulose synthase',CORAL,[(*q,.34,0) for q in trimer],[])
    for x in [-140,-10,115]:
        for i in range(6):
            a=i*pi/3
            rot = np.array([[cos(a),0,-sin(a)],[0,1,0],[sin(a),0,cos(a)]])
            offset = [x+14*cos(a),0,14*sin(a)]
            p.models['6WLB'][3].append((*offset,0,-sin(a/2),0,cos(a/2)))
            for path in paths:
                points = np.array(path)@rot.T+offset
                for point in points:
                    p.bead('Cellulose',GOLD,point,.32)
                xx,y,z = max(points,key=lambda q:q[1])
                for k in range(1,323):
                    u=1-exp(-k/34)
                    p.bead('Cellulose',GOLD,(xx+(x-xx)*u*.87+k*.18+2*sin(k/47),y+k*.5,z*(1-u*.87)),.34)
    for i in range(42):
        y,z=p.rng.uniform([15,-72],[172,-16])
        for x in range(-570,570,2):
            if i%3==0 and x>125 and x<160: continue
            for j in range(3):
                p.bead('Wall microfibrils','e5bf74',(x,y+8*sin(x/38+i)+2*cos(j*2+x/11),z+2*sin(j*2+x/11)),1.35)
    for i in range(70):
        x,y,z=p.rng.uniform([-185,27,-65],[165,155,-12])
        for j in range(44):
            p.bead('Hemicellulose',ICE,(x+8*cos(j*.18),y+j*.66,z+8*sin(j*.18)),1.34)
            if j%7==0:
                for k in range(1,6):
                    p.bead('Hemicellulose',ICE,(x+8*cos(j*.18)+k,y+j*.66+k,z+8*sin(j*.18)),1.2)
    for _ in range(95):
        origin=p.rng.uniform([-198,25,-66],[175,152,-19])
        for j in range(5):
            q=origin+p.rng.normal(size=3)*5
            for a in np.arange(0,6.28,pi/3):
                p.bead('Lignin','b86f52',q+[3*cos(a),3*sin(a),0],1.8)
    # Experimental domains, illustrative poses and flexible linker. The
    # deposited Cel5A fragment lacks its CBM1, so use a labeled family proxy.
    core=p.reference('3QR3','Cel5A catalytic domain','ea7959','A','Trichoderma reesei Cel5A catalytic domain, PDB 3QR3 chain A')
    cbm=p.reference('2MWK','Cellulose-binding module · CBM1','5ed8cb','A',
                    'Cel7A CBM1 from PDB 2MWK, first NMR model. Proxy for the missing Cel5A module.')
    # Exposed fibrils continue into the coarse network behind this edge.
    for j in range(4):
        for i in range(-140,141):
            x=i*.47
            for k in range(5):
                if j==0 and k==0 and 30<x<36: continue
                q=(150+x,108-j*4+.35*cos(.16*x+j)+.46*cos(k*1.25),
                   1-j*1.35+.46*sin(k*1.25)+.2*sin(.17*x+j))
                p.bead('Exposed cellulose','edbb59' if k%2 else 'ffd886',q,.32)
    for x,y,z in [(177,111.35,1),(131,111.8,1.3),(199,111.5,.7)]:
        a=np.array([x,y,z])
        b=np.array([x-6.8,109.6,z])
        p.molecule('Cel5A','ea7959','3QR3',a,False)
        p.molecule('CBM1','5ed8cb','2MWK',b,False)
        start,end=b+cbm[-1],a+core[0]
        for u in np.linspace(0,1,34)[1:-1]:
            q=start*(1-u)+end*u+sin(pi*u)*np.array([-.3,3.2,1.5*sin(2*pi*u)])
            p.bead('Flexible linker','ce98e0',q,.23)
        for i in range(6):
            p.bead('Released sugars','ffdf8a',(x+4+.52*i,y-1.6+.25*i,.8+.1*sin(i)),.31)
    p.stop('A plant cell wall',[0,82,0],592,'This enlarged edge of a plant cell compares wall construction and breakdown. Cellulose bundles give the wall tensile strength. Lignin stiffens a mature secondary wall.')
    p.views[-1]['aspect'] = 1.32
    p.views[-1].update(cut=True,plane=35)
    p.stop('Six-lobed rosette',[-10,1,0],109,'Each lobe uses the poplar synthase trimer from PDB 6WLB. The six-lobed arrangement and the extended cellulose strands are illustrative.')
    p.views[-1].update(pitch=-1.48, yaw=.3,focus=21)
    p.stop('A woven composite',[1,93,0],226,'Trace the gold cellulose through blue branched hemicellulose and rust-colored lignin. These overlapping networks make the wall a tough composite.',15)
    p.stop('From fiber to fuel',[174,110,1],33,
           'Coral shows the Cel5A catalytic domain (3QR3). Its cellulose-binding module is missing from that structure. Teal shows a related Cel7A CBM1 (2MWK). The linker and pose are illustrative. Cellulose breakdown releases sugars for later fermentation.',8)
    p.views[-1].update(pitch=.19,yaw=-.11,focus=12)

    # The molecular wall is at y=0, on the upper face of this cutaway.
    def box(x,y,z):
        q=np.array([x,y,z])
        return q/np.linalg.norm(q,ord=8)*[14700,8100,8200]+[0,-8100,0]
    def face(x,y,z):
        x,y,z = box(x,y,z)
        if y>-400 and abs(x)<1700 and abs(z)<1600:
            return None
        return x,y,z
    # Subdivide the upper wall toward the molecular tile. The same world
    # coordinates are used at every zoom, including an oblique approach.
    for j in range(88000):
        u = 1-(2*j+1)/88000
        a = j*2.39996323
        v = sqrt(1-u*u)
        q = face(u,v*cos(a),v*sin(a))
        if q is not None:
            p.bead('Cell wall','b4b869',q,203)
    for extent,depth,step,hole,hz in [(1750,1650,82,475,345),(500,370,23,196,73)]:
        for x in range(-extent,extent+1,step):
            for z in range(-depth,depth+1,step):
                if abs(x)<hole and abs(z)<hz: continue
                p.rng.random(2)  # retain the seeded wall and organelle poses
                if z<0:
                    for y in range(24,170,step):
                        if abs(x)<570 and z>-92: continue
                        q = p.rng.uniform(-.35,.35,3)*step + [x,y,z]
                        p.bead('Cell wall','b4b869',q,step*p.rng.uniform(.51,.81))
    for _ in range(22000):
        x,y,z = p.rng.uniform([-14200,-15600,-7400],[14200,-500,7400])
        if np.linalg.norm([x/14500,(y+8100)/7900,z/7900],ord=8)<.98:
            p.bead('Cytoplasm','638da3',(x,y,z),139)
    secretory_system(p,[-10600,-4550,0],[-10700,-12360,0])
    chromatin_domains(p,[-10700,-8100,0],np.array([2300,2880,2700])-213,
                      [-200,0,-430],934,61,7800,'9775b8',450)
    p.shell('Vacuole','519dad',[1900,-8100,0],[9600,5230,6300],295,9200)
    rng=np.random.default_rng(4802)
    for q in rng.uniform(-1,1,(29000,3)):
        if q@q<.95:
            p.bead('Cell sap','5faacc' if rng.random()<.85 else '9addd9',
                   [1900,-8100,0]+q*[9600,5230,6300],rng.uniform(34,91))
    p.shell('Nucleus',PLUM,[-10700,-8100,0],[2300,2880,2700],213,1900)
    p.shell('Nucleolus','ea89b8',[-10900,-8100,-430],[820]*3,114,340)
    mito_rng=np.random.default_rng(1407)
    for i in range(8):
        x = -11000+3070*i+int(mito_rng.integers(-510,511))
        y,z = int(mito_rng.integers(-15190,-14120)),int(mito_rng.integers(-4300,4301))
        p.shell('Mitochondria',CORAL,[x,y,z],[590,320,380],45,1370)
        for j in range(-4,5):
            for h in range(36):
                for u in range(19):
                    p.bead('Cristae','e89b69',(x+103*j+28*sin(h*.19),y+(h-18)*12*(1-.019*j*j),
                           z+(u-9)*18),12)
    # Keep stacked thylakoids, vary their centers, widths, counts and tilt.
    # Export the same surfaces for the runtime membrane and exclusion tests.
    p.grana=[]
    for x in [-9650,-5000,0,5000,9680]:
        p.shell('Chloroplast','56b997',[x,-1390,0],[1940,838,866],83,2010)
        bridges=[]
        for u in [-1210,-622,622,1210]:
            dx,dy,dz=rng.uniform([-53,-205,-142],[53,205,90])
            count=int(rng.integers(5,10))
            tilt=rng.uniform(-.25,.25)
            width=rng.uniform(175,228)
            for i in range(count):
                k=i-(count-1)/2
                a=x+u+dx+6*k+rng.uniform(-10,10)
                b=-1390+dy+60*k+rng.uniform(-2,2)
                c=dz+rng.uniform(-16,16)
                w=width+rng.uniform(-9,9)
                p.grana.append([x,a,b,c,w,tilt])
                if i==count//2:
                    bridges.append((a,b,c,w,tilt))
                p.shell('Grana','a4cf64',[a,b,c],[w,15,183],13,430,
                        transform=lambda X,Y,Z:(X,Y+tilt*(X-a),Z))
        # Join the rims of neighboring stacks. Bow the middle connection
        # away from the exposed Rubisco instead of running a straight row.
        for left,right in zip(bridges,bridges[1:]):
            a,b,c,w,t=left
            d,e,f,v,r=right
            start=np.array([a+.95*w,b+.95*w*t,c])
            end=np.array([d-.95*v,e-.95*v*r,f])
            for u in np.linspace(0,1,1+int(np.linalg.norm(end-start)/11)):
                q=start*(1-u)+end*u+sin(pi*u)*np.array([0,65,-310 if a<x<d else -84])
                p.bead('Stroma lamellae','a4cf64',q,17)
    # Keep the central Rubisco distinct, with a graded density of neighbors.
    p.molecule('Rubisco','a5da79','1RCX',[0,-1390,0])
    for pos in p.scatter([0,-1390,-30],[245,224,143],15,
                         lambda x,y,z:x*x+(y+1390)**2+z*z>16**2 and
                         (x/245)**2+((y+1390)/224)**2+((z+30)/143)**2<1):
        p.molecule('Rubisco','a5da79','1RCX',pos)
    for x in [-9650,-5000,0,5000,9680]:
        for _ in range(3800):
            q = p.rng.uniform(-1,1,3)
            if np.linalg.norm(q)>.93: continue
            a,b,c=q*[1940,838,866]
            if abs(b)<490 and abs(c)<385 and min(abs(a-u) for u in [-1210,-622,622,1210])<345: continue
            p.bead('Chloroplast stroma','6caa96',(x+a,b-1390,c),59)
    p.blockers = [(*point[:3],12) for point in p.models['6WLB'][3]]
    p.volume = ([-201,-135,-75],[201,-7,74],lambda x,y,z,r:(x+10)**2+z*z >= (25+r)**2)
    p.stop('A living plant cell',[0,-8100,0],43000,'Blue flecks represent the watery cell sap in the central vacuole. Look for the purple nucleus at the left and green chloroplasts along the upper edge. Follow that edge to find the wall.',100)
    p.views[-1].update(aspect=1.38,yaw=.06,pitch=.04)
    p.stop('A chloroplast in section',[0,-1390,0],4350,'The green stacks are grana, made of thylakoid membranes. The fluid around them contains the carbon-fixing enzyme Rubisco.',0)
    p.views[-1].update(aspect=1.51,plane=128,yaw=.025,pitch=.05)
    p.stop('Fixing carbon',[0,-1390,0],65,'Each green particle is a model of spinach Rubisco from PDB 1RCX. Plants use carbon fixed by this enzyme to build sugars, including the building blocks of cellulose.',6)
    p.stop('Where the wall begins',[0,-84,0],1670,'The flat turquoise membrane separates the blue cytoplasm from the wall above. Zoom in to see the machinery that threads sugar chains through this boundary.',40)
    p.home,p.region = 4,1
    p.save()


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('opm')
    parser.add_argument('assemblies', type=Path)
    parser.add_argument('--cell', choices=['neuron','plant','ecoli'])
    parser.add_argument('--out-root', type=Path, default=ROOT)
    args = parser.parse_args()
    OUTPUT, ASSEMBLIES = args.out_root, args.assemblies
    for cell, recipe in [('neuron', nerve), ('plant', lambda: wall(args.opm)), ('ecoli', bacterium)]:
        if not args.cell or args.cell == cell:
            recipe()
