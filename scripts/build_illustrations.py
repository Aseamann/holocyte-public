"""Build the three schematic teaching scenes. Dimensions are illustrative, in nm."""
from datetime import date
from pathlib import Path
from math import sin, cos, pi, sqrt, exp, sinh, cosh, atan2, hypot
import gzip
import json
import sys
import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from holocyte.pack_cytosol import append_cytosol
from holocyte.pack_compartments import append_compartments
from holocyte import strands as ST

ROOT = Path(__file__).resolve().parents[1] / 'viewer'
OUTPUT = ROOT
ARBORS = json.loads((ROOT.parent/'config/shapes/neuron.json').read_text())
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
        self.sourced = {}   # models that are not plain RCSB assemblies
        self.moving = {}    # parts a process turns: model -> how (holocyte/flagellum.py)
        self.process = None
        self.strands = []   # filaments the viewer lays piece by piece up close (holocyte/strands.py)
        self.pieces = {}    # repeating pieces: key -> structure record
        self.neurites, self.cargo, self.tracks, self.window = [], [], None, None
        self.grana_spacing = None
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
        if name in ('Nucleus','Chloroplast','Vacuole','Mitochondria','Peroxisomes') or name.endswith(' nucleus'):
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

    def membrane_model(self, code, name, color, file, spans=None, inside_first=True, flip=False, note=None):
        """Membrane protein with +Z along the membrane normal and z=0 at the bilayer center.
        OPM files are already in that frame. AlphaFold files are oriented on their UniProt spans."""
        from holocyte import structure as S
        from holocyte.assemblies import membrane_plane
        text=(ASSEMBLIES/file).read_text()
        if file.endswith('.pdb'):
            atoms=[a for a in S.parse_pdb_atoms(text) if a['atom']=='CA']
            xyz=np.array([[a['x'],a['y'],a['z']] for a in atoms])
            xyz[:,2]-=membrane_plane(text,float(xyz[:,2].mean()))
        else:
            atoms=[a for a in S.parse_mmcif_atoms(text) if a['atom']=='CA' and a['b']>=50]
            xyz=np.array([[a['x'],a['y'],a['z']] for a in atoms])
            if spans:
                topo=[[1,spans[0][0]-1,'Cytoplasmic' if inside_first else 'lumenal']]
                o=S.orient_by_tm_spans(atoms,[[a,b,''] for a,b in spans],topo)
                xyz=(xyz-np.array(o['center']))@np.array(o['R']).T
            else:
                xyz-=xyz.mean(axis=0)
        if flip:
            xyz*=[1,-1,-1]
        xyz/=10
        if file.endswith('.pdb') or spans:
            xyz[:,:2]-=xyz[:,:2].mean(axis=0)
        chains=list(dict.fromkeys(a['chain'] for a in atoms))
        self.chains[code]=len(chains)
        self.models[code]=(name,color,[(*q,.34,8*(chains.index(a['chain'])%5)) for q,a in zip(xyz,atoms)],[])
        self.sourced[code]=note
        return xyz

    def piece(self, code, name, color, beads, structure, chains, note):
        """The repeating piece of a filament, axis along +z."""
        self.models[code]=(name,color,[tuple(map(float,b)) for b in beads],[])
        self.chains[code]=chains
        self.sourced[code]=note
        self.pieces[code]=structure

    def filament(self, code, path, step, reach, layer, color, bead, spacing, turn=0., out=False, lift=0.):
        """One filament along path (points in nm). Far away it is a row of beads.
        out: the piece keeps its +x side turned away from the long axis of the cell, toward the membrane.
        lift: nm the far row stands off the membrane, whose own coarse beads would bury it."""
        path=np.asarray(path,float)
        self.strands.append(dict(piece=code,step=step,reach=reach,turn=turn,path=np.round(path,1).tolist(),**({'out':True} if out else {})))
        for q in ST.smooth(path,spacing):
            if lift:
                q=q-[0,*(lift*q[1:]/np.linalg.norm(q[1:]))]
            self.bead(layer,color,q,bead)

    def place(self, code, pos, normal, spin=0.):
        """Put a +Z model at pos with its axis along normal."""
        from scipy.spatial.transform import Rotation
        n=np.asarray(normal,float)/np.linalg.norm(normal)
        side=np.cross(n,[0,0,1.] if abs(n[2])<.9 else [1.,0,0])
        side/=np.linalg.norm(side)
        x=side*cos(spin)+np.cross(n,side)*sin(spin)
        self.models[code][3].append((*pos,*Rotation.from_matrix(np.stack([x,np.cross(n,x),n],axis=1)).as_quat()))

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
                    if body.get('drape'):
                        keep &= self.vacuole_depth(p[:,:3])[0]<-p[:,3]-120
                        continue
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
            elif pdb in ('2O97','2OMF','6WLB','3QR3','2MWK','4C4C','3ZYZ','3KG2','1TUB','1KX5','6QZP'):
                types[-1]['anchored']=True
            if pdb in self.pieces:
                types[-1].update(structure=dict(self.pieces[pdb]),strand=True,kind='filament')
                types[-1]['provenance'].pop('Geometry')
            if pdb in self.sourced:
                types[-1]['anchored']=True
                types[-1]['provenance'].update(self.sourced[pdb])
                if pdb.startswith('AF-'):
                    types[-1]['structure'].update(source='AlphaFold DB',id=pdb+'-F1')
            if self.chains[pdb]>1:
                types[-1]['structure'].update(oligomer=self.chains[pdb],**({} if pdb in self.pieces else {'assembly':1}))
            if pdb in self.moving:
                m=self.moving[pdb]
                types[-1].update(structure=dict(m['structure']),compartment=m['compartment'],anchored=True,kind=m['kind'],
                                 **{k:m[k] for k in ('fiber','attachment') if k in m})
                types[-1]['provenance']=dict(m['note'])
                if 'ratio' in m: self.process['movers'].append(dict(type=idx,ratio=m['ratio'],**{k:m[k] for k in ('axis','centers') if k in m}))
                instances.extend((*point,idx) for point in placements)
                detail.extend(residues)
                continue
            if pdb in self.notes:
                types[-1]['provenance']['Geometry']=self.notes[pdb]
            if pdb=='6QZP':
                types[-1]['provenance'].update(Geometry='Human 80S ribosome proxy, PDB 6QZP. Attachment poses are illustrative.')
                types[-1]['kind']='complex'
            if pdb=='1KX5':
                types[-1]['provenance'].update(Geometry='1KX5 histone and DNA proxy from the T-cell scene')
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
            at,(along,_,_)=self.window
            self.stop('Along the axon',[round(float(v),1) for v in at[:3]],1150,'Gold microtubules run the length of the axon, 25 nm wide and about 21 nm apart. Motor proteins walk along them and pull sacs of cargo. The thinner green neurofilaments give the axon its width. Spacing and sac sizes were measured in mouse axons. The number of neurofilaments and every path are drawn.',round(float(at[2]))+26)
            self.views[-1].update(aspect=1.5,yaw=.05,pitch=.05)
            self.tour=[4,5,11,10,12,6,0,1,8,2,3,7,9]
        elif self.path.name=='plant':
            self.stop('Traffic at the cell surface',[505,0,0],85,'Pink proton pumps use ATP to push protons out of the cell. Look for gold water channels, violet nitrate transporters and green sugar transporters alongside them. The mixture illustrates several plant species.',3)
            self.views[-1].update(molecular=True,pitch=.28,yaw=.08)
            top=self.doorways['top']
            self.stop('Doorways between cells',[-428,top/2,-12],930,'Plasmodesmata cross the shared wall. The membranes of both cells are continuous through each channel. Inside runs a thin strand of ER, the desmotubule. Widths follow electron tomography of Arabidopsis: about 39 nm for the channel and 19 nm for the strand.',-12)
            self.views[-1].update(aspect=1.3,yaw=.10,pitch=.06)
            self.stop('The chain cutter up close',self.tunnel,14.5,'This section opens Cel7A along its tunnel. One cellulose chain lifts off the crystal at the right and threads through. The catalytic site near the left end releases two glucose units at a time. Chain and enzyme come from PDB 4C4C.',self.tunnel[2]+.25)
            self.views[-1].update(yaw=0,pitch=.05,focus=8)
            x,y,z=(round(float(v),1) for v in self.peroxisome)
            self.stop('A peroxisome',[x,y,z],2100,'The yellow ball is a peroxisome. It sits beside a chloroplast because the two share a job. When Rubisco picks up oxygen instead of carbon dioxide, a peroxisome helps save the carbon. Its size, and how much of the cell peroxisomes fill, were measured in leaves. Where each one sits is drawn.',0)
            self.views[-1].update(aspect=1.4,yaw=.05,pitch=.05)
            self.tour=[4,5,6,12,8,10,7,9,1,0,2,3,11]
        elif self.path.name=='ecoli':
            self.stop('Nucleoid DNA',[0,84,-55],127,'Follow the violet strands among the surrounding proteins. HU binding sites and this shortened DNA path are illustrative.',-52)
            self.views[-1].update(molecular=True)
            self.stop('The frame under the skin',[0,0,0],1010,'The fluid is left out here. Orange threads of MreB run around the cell just under its inner membrane and guide the machines that build the wall, which keeps the cell a rod. The yellow ring at the middle is FtsZ. It marks where the cell will split in two. Numbers and lengths were measured in E. coli. Where each thread lies is drawn.',0)
            self.views[-1].update(aspect=1.45,hide=['cytosol','nucleoid'],yaw=.16,pitch=.12)
            self.stop('The ring that splits the cell',[0,-332,2],120,'FtsZ molecules line up in filaments about 16 nm under the inner membrane, as seen in frozen E. coli cells. They are relatives of the tubulin in our own microtubules. Before the cell divides, this ring gathers the proteins that pinch it in two.',4)
            self.views[-1].update(molecular=True,yaw=.05,pitch=.05)
            self.tour=[4,8,5,0,11,12,6,10,1,2,7,3,9]
        assert sorted(self.tour)==list(range(len(self.views)))
        append_compartments(self.path,ASSEMBLIES,types,shapes,detail,instances)
        if self.process:     # nothing else stands where a motor does
            wide={t['id']:36 if t['localRole']=='inner' else 15 for t in types if t.get('localRole') and t.get('placed')}
            gone=[k for k,v in enumerate(instances) if int(v[7]) in wide and self.room(v[:3],0,wide[int(v[7])],-60)]
            for k in reversed(gone):
                types[int(instances[k][7])]['placed']-=1
                del instances[k]
            print('  kept out of the motors',len(gone))
        np.asarray(detail,'<f4').tofile(self.path/'shapes_residue.bin')
        if self.process:      # what stands out from the cell belongs to its bounds
            out=np.concatenate([np.array(self.models[k][3])[:,:3] for k in self.moving])
            allpts=np.concatenate([allpts,np.column_stack([out,np.full(len(out),14.)])])
        bounds = [fn(allpts[:,:3]+sign*allpts[:,3:],axis=0).tolist()
                  for fn,sign in [(np.min,-1),(np.max,1)]]
        j = dict(format='holocyte-scene', version=2, scene_version='2.6', built=date.today().isoformat(),
                 bodies=self.bodies, templates=dict(cytosol=meta), organism=dict(name=self.title), types=types, bounds=bounds,
                 views=self.views, sources=[self.source,meta['url']]+[('https://alphafold.ebi.ac.uk/entry/'+k[3:]) if k.startswith('AF-') else 'https://www.rcsb.org/structure/'+k for k in self.models if k not in self.pieces and k not in self.moving]+sorted({'https://www.rcsb.org/structure/'+m['structure']['id'] for m in self.moving.values()})+['https://www.rcsb.org/structure/'+v['id'] for v in self.pieces.values() if v['source']=='PDB'],
                 environment=self.path.name, tour=self.tour, cytosolView=cytosol_view, home=self.home, regionView=self.region,
                 lods=[dict(name='residue', file='shapes_residue.bin', stride=5, spheres=len(detail))],
                 caption='PaxDb-based cytosol in an illustrative cell. '+self.views[0]['text'],
                 files=dict(shapes='shapes.bin', instances='instances.bin'),
                 counts=dict(instances=len(instances),shape_spheres=len(shapes)))
        if self.process: j['process']=self.process
        j['sources'].extend('https://www.rcsb.org/structure/'+t['structure']['id'] for t in types
                            if t.get('localRole') and t['structure']['source']=='PDB')
        if self.strands:
            ids={k:len(self.layers)+i for i,k in enumerate(self.models)}
            j['strands']=[dict(s,type=ids[s['piece']]) for s in self.strands]
        if self.path.name=='ecoli':
            j['sources']+=['https://pmc.ncbi.nlm.nih.gov/articles/PMC8612244/','https://www.rcsb.org/structure/1JCG',
                           'https://pmc.ncbi.nlm.nih.gov/articles/PMC5018124/','https://pmc.ncbi.nlm.nih.gov/articles/PMC4383033/']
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
                           'https://pmc.ncbi.nlm.nih.gov/articles/PMC3243370/',
                           'https://pdb101.rcsb.org/motm/281',
                           'https://pmc.ncbi.nlm.nih.gov/articles/PMC9240970/',
                           'https://pmc.ncbi.nlm.nih.gov/articles/PMC9802074/']
            j['grana']=self.grana
            j['starch']=self.starch
            j['doorways']=self.doorways
            j['tunnel']=self.tunnel
            j['granaSpacing']=self.grana_spacing
            j['sources'].append('https://elifesciences.org/articles/105496')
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
            j['coated']=self.coated
            j['arbors']=self.arbors
            j['neurites']=self.neurites
            j['cargo']=[[round(v,1) for v in q] for q in self.cargo]
            j['shapeSource']={k:ARBORS[k] for k in ('source','method')}
            j['sources']+=['https://pmc.ncbi.nlm.nih.gov/articles/PMC5002394/',
                           'https://pubmed.ncbi.nlm.nih.gov/17110340/','https://pmc.ncbi.nlm.nih.gov/articles/PMC1182136/',
                           'https://pmc.ncbi.nlm.nih.gov/articles/PMC3225953/']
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


def bacterial_skeleton(p):
    """MreB filaments under the inner membrane and the FtsZ ring at mid-cell. Returns a tree of their points."""
    rng=np.random.default_rng(734)
    face=350-2.         # cytosolic side of the inner membrane
    beads,step,info=ST.mreb_pair(ASSEMBLIES)
    p.piece('MREB2','MreB double filament','ff9a3c',beads,dict(source='PDB',id='4CZJ'),2,
            dict(Geometry='Two chains side by side and pointing opposite ways, as in crystals of the Caulobacter protein (4CZJ), each drawn with the Thermotoga chain (1JCG). E. coli MreB has no structure of its own here.',
                 Placement='Seven filaments, 500 nm long and square to the long axis: averages measured in E. coli (Ouzounov 2016). Where each one lies is drawn.'))
    lines=[]
    # 7 per cell, 500 nm long, 91 degrees from the long axis (Ouzounov 2016, doi 10.1016/j.bpj.2016.07.017).
    r=face-info['loop'][0]+.8
    for x,a0 in zip([-352,-268,-196,-118,122,214,318],[2.9,5.2,.7,3.9,1.7,4.6,.2]):
        n=int(500/step)
        a=a0+np.arange(n+1)*step/r
        tilt=np.tan(np.radians(rng.normal(1,6)))
        s=(np.arange(n+1)-n/2)*step
        q=np.column_stack([x+s*tilt+3*np.sin(s/90),r*np.cos(a),r*np.sin(a)])
        lines.append(q)
        p.filament('MREB2',q[::4],step,4.2,'MreB skeleton','ff9a3c',3.3,5.,out=True,lift=6.5)
    beads,step,info=ST.ftsz_piece(ASSEMBLIES)
    p.piece('FTSZ1','FtsZ filament','fff07a',beads,dict(source='PDB',id='8IBN'),1,
            dict(Geometry='One protein of a straight filament from Klebsiella, a close relative of E. coli (8IBN, cryo-EM).',
                 Placement='A single layer 16 nm from the membrane with pairs 6.8 nm apart, as seen in E. coli (Szwedziak 2014). Where filaments start and stop is drawn.'))
    # One layer, 16 nm from the membrane, 5 to 10 filaments wide, 6.8 nm between partners (Szwedziak 2014, doi 10.7554/eLife.04601).
    r=face-16
    count=0
    for k,x in enumerate([-23.4,-16.6,0,16.6,23.4]):
        start=rng.uniform(0,2*pi)
        cuts=np.sort(rng.uniform(.75,1.25,3)); cuts=np.r_[0,np.cumsum(cuts/cuts.sum())]*2*pi
        phase=[0,0,2.1,4.4,4.4][k]
        for a,b in zip(cuts,cuts[1:]):
            t=start+np.arange(a+9/r,b-9/r,step/r)
            q=np.column_stack([x+2.5*np.sin(2*t+phase),r*np.cos(t),r*np.sin(t)])
            count+=len(q); lines.append(q)
            p.filament('FTSZ1',q[::4],step,3.0,'Division ring','fff07a',2.4,4.4,out=True)
    print('  FtsZ in the ring',count)
    from scipy.spatial import cKDTree
    return cKDTree(np.concatenate(lines))


def flagella(p):
    """Five flagella from measured parts, laid so that a process can turn them. Returns a test for the room the motors need."""
    from holocyte import flagellum as F
    from scipy.spatial.transform import Rotation
    parts,chains,_=F.motor()
    hook,rise,twist,z0=F.hook_ring(chains)
    piece,info=F.filament_piece()
    ring,pair,drive=F.drive_unit()
    tup=lambda rows: [tuple(map(float,r)) for r in rows]
    salm=dict(source='PDB',id='8WO5')
    where={'Placement':'Five motors on one end of the cell, which is drawn. Real ones sit all around it.'}
    whole=dict(Geometry='Whole motor of Salmonella, a close relative of E. coli, in the state that drives swimming (8WO5, cryo-EM).',**where)
    part='Flagellar motor'
    p.process=dict(id='flagellar_motor',rate=F.RATE,slow=1000,movers=[],anchors=[],paths=[],keep=[])
    def add(code,name,color,rows,chains,structure,note,**how):
        p.models[code]=(name,color,tup(rows),[]); p.chains[code]=chains
        p.moving[code]=dict(structure=dict(structure,oligomer=chains),note=note,compartment=how.pop('compartment',part),kind=how.pop('kind','complex'),**how)
    add('M-ring','Rotor ring','e8b04a',parts['ring'],170,salm,whole,ratio=1,axis=[])
    add('M-base','Rotor base and export gate','c98a5b',parts['base'],44,salm,whole,ratio=1,axis=[])
    add('M-rod','Drive rod','f0d58a',parts['rod'],46,salm,whole,ratio=1,axis=[])
    add('M-bearing','Bearing rings','7f9fd0',parts['bearing'],52,salm,whole)
    cs=dict(source='PDB',id='8UCS')
    unit=dict(Geometry='Drive unit of Clostridium sporogenes holding on to the rotor (8UCS, cryo-EM), laid on the same protein in the ring. It leaned %d degrees in that fit and is drawn upright.'%round(drive['tilt']),
              Placement='11 around the ring, about the number counted in living E. coli (Leake 2006). The number changes with the load.')
    add('M-motA','Drive unit, turning part (MotA)','e0705f',ring,5,cs,unit,ratio=-F.TEETH/5,axis=[],kind='membrane_protein')
    add('M-motB','Drive unit, fixed part (MotB)','a8d08d',pair,2,cs,dict(unit,Missing='The arm that holds on to the cell wall was not resolved.'),kind='membrane_protein')
    bend=dict(Geometry='One turn of the hook of Salmonella (8WO5, cryo-EM), repeated along the bend.',
              Placement='55 nm long, as measured. The bend is drawn.')
    file=dict(Geometry='E. coli K-12 flagellin: the core as cryo-EM shows it in the swimming corkscrew (8CXM), the outer part from its AlphaFold model fitted on the core.',
              Placement='Left-handed, 2.2 µm from turn to turn, 0.39 µm wide and 7.1 µm long, as measured in swimming cells (Darnton 2007). How it leaves the cell and joins the bundle is drawn.')
    base=[]
    starts=[np.array([-400-sqrt(380**2-y*y-z*z),y,z]) for y,z in [(-218,28),(-90,190),(88,-130),(235,35),(16,220)]]
    lanes=F.lanes(starts)
    for i,start in enumerate(starts):
        n=(start+[400,0,0])/380
        R=F.frames(n); q=R.as_quat(); base.append((start,n))
        p.process['anchors'].append(start.round(2).tolist())
        for code in ['M-ring','M-base','M-rod','M-bearing']:
            p.models[code][3].append((*start,*q))
            if 'axis' in p.moving[code]: p.moving[code]['axis'].append(n.round(5).tolist())
        for k in range(F.DRIVES):
            # every unit holds one tooth of the ring in the same way
            a=2*pi/F.TEETH*round(k*F.TEETH/F.DRIVES); T=Rotation.from_rotvec([0,0,a])
            at=start+R.apply(T.apply([*drive['at'],0]))
            for code in ['M-motA','M-motB']:
                p.models[code][3].append((*at,*(R*T).as_quat()))
            p.moving['M-motA']['axis'].append(n.round(5).tolist())
        c,d,path=F.filament_path(start,n,z0,lanes[i])
        _,pos,quat=F.lay(c,0,rise,twist,F.HOOK)
        code='M-hook@%d'%i
        add(code,'Hook','d99ad0',hook,11,salm,bend,ratio=1,centers=pos.round(2).tolist(),fiber=F.FAR['hook'],kind='filament',attachment=start.tolist(),compartment='Flagella')
        p.models[code][3].extend((*a,*b) for a,b in zip(pos,quat))
        code='8CXM@%d'%i
        add(code,'Flagella','8ed4cc',piece,info['subunits'],dict(source='PDB',id='8CXM'),file,ratio=1,centers=[],fiber=F.FAR['filament'],
            kind='filament',attachment=start.tolist(),compartment='Flagella')
        at,pos,quat=F.lay(path,F.HOOK+info['step']*.5,info['step'],info['turn'],F.HOOK+F.LENGTH)
        mid=np.stack([np.interp(at,np.arange(len(c)),c[:,k]) for k in range(3)],1)
        p.models[code][3].extend((*a,*b) for a,b in zip(pos,quat))
        p.moving[code]['centers']=mid.round(2).tolist()
        p.process['paths'].append(path[:int(at[-1])+1:60].round(1).tolist())
        if i==0:
            p.process['tube']=pos[int(330/info['step'])].round(2).tolist()
            p.process['look']=(start-n*8).round(2).tolist()
        for h,r in [(-48,34),(-36,37),(-30,35),(-18,17),(-8,15),(2,13),(12,11),(22,11)]:
            p.process['keep'].append([*(start+n*h).round(1).tolist(),r])
    def inside(q,pad,near=26,deep=-54):
        q=np.asarray(q,float)
        for s,n in base:
            h=(q-s)@n
            if deep-pad<h<14 and np.linalg.norm(q-s-h*n)<near+pad: return True
        return False
    for (name,color),pts in list(p.layers.items()):
        near={'Outer membrane':11,'Cell wall':14,'Inner membrane':17}.get(name)
        if near: p.layers[name,color]=[q for q in pts if q[0]>-560 or not inside(q[:3],q[3]*.6,near)]
    p.room=inside
    return lambda q,pad=0: inside(q,pad+14)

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
    motors=flagella(p)
    for _ in range(40800):
        x,y,z = p.rng.uniform([-735,-335,-335],[735,335,335])
        if max(0,abs(x)-400)**2+y*y+z*z>335**2: continue
        if (x-370)**2+y*y<134**2 and abs(z)<40: continue
        if (x+316)**2+(y-73)**2<118**2 and abs(z)<60: continue
        if x<-500 and motors([x,y,z],0): continue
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
    skeleton=bacterial_skeleton(p)
    ribosomes[:]=[v for v in ribosomes if skeleton.query(v[:3])[0]>18]
    for key,pts in p.layers.items():
        if key[0]=='Cytoplasm':
            p.layers[key]=[q for q in pts if skeleton.query(q[:3])[0]>q[3]+6]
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
    p.stop('A bundle in motion',[-1110,0,0],2530,'Trace the long corkscrews back to their motors in the cell. When all motors turn the same way, the filaments gather into a bundle that pushes the cell forward. Width, length and winding were measured in swimming E. coli.')
    p.views[-1].update(aspect=2.45,yaw=-.16,pitch=.19)
    p.stop('Where rotation starts',p.process['look'],150,'A rotary engine sits in the envelope. Protons flowing in through the drive units turn the ring. The rod passes the turning out through a bearing, and the bent hook hands it on to the filament.',29)
    p.stop('A pore through the outer membrane',[0,380,0],23,'The three openings belong to one OmpF trimer. Small solutes can pass through the outer membrane here. A second membrane still separates them from the cytoplasm.',8)
    p.views[-1].update(pitch=1.39,yaw=-.21,cut=False,focus=11)
    p.stop('The ribosome up close',[-315,106,0],47,'This E. coli ribosome uses PDB 4YBB. Gold marks the RNA backbone among the protein chains. The message and emerging chain illustrate translation.',12)
    p.stop('Inside a flagellum',p.process['tube'],74,'What looks like a single thread is a hollow tube of thousands of copies of one protein, flagellin. New copies travel through the channel in the middle and add on at the far tip. The core comes from cryo-EM of E. coli K-12.')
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


def coated_vesicle(p,vesicles):
    """One clathrin-coated vesicle in the sending terminal, where used vesicle membrane is taken back in.

    The cage is 36 triskelions on the measured D6 barrel (PDB 1XI4), fitted by holocyte/macro.py
    cage() for the T cell and read from that scene. Its place is drawn, clear of the counted vesicles.
    """
    from scipy.spatial.transform import Rotation
    ref=ROOT.parent/'data/build/human_tcell/scene'
    data=json.loads((ref/'scene.json').read_text())
    cage=data['context']['macro']['cage']
    model=data['types'][cage['type']]
    off,n=model['lod']['residue']
    beads=np.fromfile(ref/'shapes_residue.bin','<f4',count=n*5,offset=20*off).reshape(-1,5)
    reach=max(np.linalg.norm(Rotation.from_quat(s[3:]).apply(beads[:,:3])+s[:3],axis=1).max() for s in cage['spots'])
    rng=np.random.default_rng(1974)
    others=np.array(vesicles)
    best=None
    for q in rng.uniform([-330,110,-10],[330,360,30],(20000,3)):
        room=min(terminal_depth(*q)-reach-8,
                 (np.linalg.norm(others[:,:3]-q,axis=1)-others[:,3]).min()-reach-4,
                 (np.linalg.norm((q-[35,409,-30])/[117+reach+8,40+reach+8,49+reach+8])-1)*60)
        if room>0 and (best is None or q[1]<best[1]): best=q      # the lowest free place, nearest the synapse
    if best is None: raise ValueError('No room for the coated vesicle')
    p.models['1XI4']=('Clathrin triskelion','c98ddb',beads,[(*(best+s[:3]),*s[3:]) for s in cage['spots']])
    p.chains['1XI4']=6
    p.sourced['1XI4']=dict(Geometry='Bovine clathrin, whose heavy chain is nearly the same as the human one. 36 of these make the cage (PDB 1XI4, the D6 barrel).',
                           Placement='One is drawn. Its place in the terminal is illustrative.')
    p.shell('Synaptic vesicles','f2a568',best.tolist(),[15.2]*3,2.1,320)
    p.shell('Vesicle lining','c76a54',best.tolist(),[12.7]*3,2.15,180)
    p.coated=[*(round(float(v),1) for v in best),round(float(reach),1)]
    print('  coated vesicle at',p.coated)
    return (*p.coated[:3],reach)


def terminal_depth(x,y,z):
    """Distance in nm inside the membrane drawn by nerve(). Negative values lie outside.

    The sending bouton occupies y > 0 and the receiving spine y < 0. The
    viewer repeats this formula in terminalDepth().
    """
    s=1 if y>0 else -1
    sx,sz,lift,rise=(1.16,.91,90,412) if s>0 else (.91,.85,115,282)
    h=s*(y-3.8*sin(x/70+z/60)-2*cos(z/38)+.00013*x*x)
    rim=15.25+lift
    if h>rim:
        t=min(1,(h-rim)/rise)
        u,v=(x-s*84*t*t)/sx,z/sz
        a=atan2(v,u)
        w=1+.036*sin(3*a+.6*s)+.022*cos(5*a+1)
        scale=max(0,1-t*t)**.46*(1+.058*sin(5*t+3*a)*sin(pi*t))
        return min((300*scale*w-hypot(u,v))*min(sx,sz),(1-t)*rise)
    r,a=hypot(x,z),atan2(z,x)
    for _ in range(7):
        t=min(1,max(0,(r-177)/123))
        w=1+.036*sin(3*a+.6*s)+.022*cos(5*a+1)
        u,v=x/(1+t*(sx*w-1)),z/(1+t*(sz*w-1))
        r,a=hypot(u,v),atan2(v,u)
    if r>=300:
        return 300-r
    t=max(0,(r-177)/123)
    root=sqrt(1-t*t)
    slope=.00005*r+(lift*t/(root*123) if t else 0)
    return (h-13-.000025*r*r-(1-root)*lift)/hypot(1,slope)


def neurite(p,name,color,shaft,sign):
    """Axon or dendrite from the synapse to its cell body: wall, microtubules, neurofilaments and cargo."""
    rng=np.random.default_rng(271+sign)
    dense=np.array([[*v,r] for v,r in map(shaft,np.linspace(.04,.80,6000))])
    path=ST.smooth(dense,100)
    whole=np.array([[*v,r] for v,r in map(shaft,np.linspace(0,.80,6000))])
    p.neurites.append(dict(name=name,path=np.round(ST.smooth(whole,100),1).tolist()))
    fr=ST.frames(path)
    at=lambda i,a,b: path[i,:3]+a*fr[i][1]+b*fr[i][2]
    t_of=np.linspace(.04,.80,len(path))
    # The stretch shown up close: finer beads for everything in it.
    mid=int(np.argmin(abs(np.linalg.norm(path[:,:3]-shaft(.33)[0],axis=1)))) if sign>0 else -99
    if sign>0: p.window=(path[mid],fr[mid])
    near=lambda q,pad=0: sign>0 and np.linalg.norm(np.asarray(q[:3])-path[mid,:3])<780+pad
    # Cross section. Microtubules keep the 21 nm gap measured in axons, neurofilaments fill in between.
    # A filament stops where the process grows too thin to hold it.
    spots,want=[],((15,46,'mt'),(38,24,'nf')) if sign>0 else ((22,62,'mt'),(10,40,'nf'))
    limit=.70*path[:,3].max()
    for n,gap,kind in want:
        done=0
        for _ in range(9000):
            if done==n: break
            a,b=rng.uniform(-limit,limit,2)
            if a*a+b*b>limit**2 or any((a-c)**2+(b-d)**2<((gap+g)/2)**2 for c,d,g,k in spots): continue
            spots.append((a,b,gap,kind)); done+=1
    lines=[]
    for a,b,gap,kind in spots:
        end=int(len(path)*rng.uniform(.90,.96)); begin=0 if rng.random()<.6 else int(len(path)*rng.uniform(0,.35))
        f1,f2=rng.uniform(0,6.28,2)
        wave=3. if kind=='mt' else 6.
        q=[(*at(i,a+wave*sin(i*.21+f1),b+wave*sin(i*.17+f2)),) for i in range(begin,end)
           if hypot(a,b)+18<.78*path[i,3]]
        if len(q)<6: continue
        q=np.array(q); lines.append((kind,q))
        if kind=='mt':
            p.filament('MT13',q,ST.DIMER,14,'Microtubules','ffd66b',12.5,18)
        else:
            p.filament('NF20',q,20.,8,'Neurofilaments','9fd58a',5.,11)
    tree=cKDTree(np.concatenate([ST.smooth(q,9) for _,q in lines]))
    p.tracks=tree if p.tracks is None else cKDTree(np.concatenate([p.tracks.data,tree.data]))
    # Small sacs on their way along the microtubules: 63 and 95 nm wide, 8 in each micrometer, as counted in axons.
    if sign>0:
        tubes=[q for k,q in lines if k=='mt']
        length=len(path)*100/1000
        for i in range(int(8*length)):
            for _ in range(400):
                q=tubes[rng.integers(len(tubes))]; j=rng.integers(3,len(q)-3); r=47.5 if rng.random()<.35 else 31.5
                k=int(np.argmin(np.linalg.norm(path[:,:3]-q[j],axis=1))); a=rng.uniform(0,6.28)
                side=cos(a)*fr[k][1]+sin(a)*fr[k][2]
                c=q[j]+side*(12.5+17+r)          # kinesin holds its cargo 17 nm from the track
                if np.linalg.norm(c-path[k,:3])+r+14>.84*path[k,3]: continue
                if tree.query(c)[0]<r+9 or any(np.linalg.norm(c-np.array(o[:3]))<r+o[3]+12 for o in p.cargo): continue
                p.cargo.append([*map(float,c),r])
                close=near(c,60); s_=2.1 if close else 9.
                p.shell('Transport vesicles','f2a568',c,[r-s_*.6]*3,s_,int((r/s_)**2*(3.0 if close else 2.2)))
                if close:
                    p.shell('Transport vesicle lining','c76a54',c,[r-4.2]*3,2.1,int((r/2.1)**2*1.7))
                    for h in np.arange(0,17,1.3):
                        p.bead('Motor proteins','ff7f6e',q[j]+side*(12.5+h),1.5 if 2<h<15 else 2.4)
                break
    boxes=np.array(p.cargo) if p.cargo else np.zeros((0,4))
    # Wall: a sheet of beads around the path, finer in the stretch shown up close and open toward the reader there.
    for i,v in enumerate(ST.smooth(np.column_stack([path,np.arange(len(path))]),15.)):
        k,r=min(int(v[4]),len(path)-1),v[3]
        fine=near(v)
        if not fine and i%3: continue
        size=14. if fine else 38.
        if np.interp(v[4],np.arange(len(path)),t_of)<.06: continue
        for a in np.arange(0,2*pi,1.45*size/r)+(i%2)*.7*size/r:
            p.bead(name,color,v[:3]+(r-size*.6)*(cos(a)*fr[k][1]+sin(a)*fr[k][2]),size)
    # Fluid between the filaments.
    steps=np.linalg.norm(np.diff(path[:,:3],axis=0),axis=1).sum()
    for size,share,only in ((27.,.30,False),(10.5,.34,True)):
        span=1560 if only else steps
        if only and sign<0: continue
        for _ in range(int(share*span*pi*(.8*path[:,3].max())**2/(4.19*size**3))):
            i=int(np.clip(mid+rng.uniform(-7.8,7.8),0,len(path)-1)) if only else rng.integers(len(path))
            r,a=.84*path[i,3]*sqrt(rng.random()),rng.uniform(0,6.28)
            q=at(i,r*cos(a),r*sin(a))+fr[i][0]*rng.uniform(-50,50)
            if not only and near(q,-20) or t_of[i]<.06 and r>.6*path[i,3]: continue
            s_=size*rng.uniform(.72,1.1)
            if tree.query(q)[0]<s_+(10 if only else 2): continue
            if len(boxes) and (np.linalg.norm(boxes[:,:3]-q,axis=1)<boxes[:,3]+s_+3).any(): continue
            p.bead('Axoplasm' if name=='Axon' else 'Dendrite cytoplasm','6896ac',q,s_)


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
    # Roughly 15 to 20 NMDA receptors sit in one density (Sheng and Kim 2011). A separate seed
    # leaves every other position in this scene where it was.
    extra=np.random.default_rng(6021)
    p.membrane_model('7EU7','NMDA receptor','f2b45c','7eu7.opm.pdb',
        note=dict(Geometry='Human GluN1-GluN2A in the OPM membrane frame, PDB 7EU7',
                  Placement='About 20 per density is a published estimate. Positions are illustrative.'))
    nmda=[]
    for _ in range(9000):
        if len(nmda)==20: break
        cx,cz=clusters[int(extra.integers(5))]
        x,z=extra.normal([cx,cz],34)
        if x*x+z*z>165**2 or min((x-u)**2+(z-v)**2 for u,v in receptors+nmda)<16.5**2: continue
        nmda.append((x,z))
        p.place('7EU7',(x,face(x,z)-15,z),(0,1,0),extra.uniform(0,6.28))
    p.membrane_model('7MIY','N-type calcium channel','8fd2f0','7miy.opm.pdb',
        note=dict(Geometry='Human CaV2.2 with its alpha2-delta and beta subunits, PDB 7MIY',
                  Placement='Two beside each release site. Number and position are illustrative.'))
    for cx,cz in clusters:
        for k in range(2):
            x,z=cx+17*cos(2.1+k*2.6),cz+17*sin(2.1+k*2.6)
            p.place('7MIY',(x,face(x,z)+15,z),(0,-1,0),extra.uniform(0,6.28))
    for sign,name,color,deep in [(1,'Sending terminal','58b9af','347f90'),(-1,'Receiving spine','ab8ed8','7664a1')]:
        for layer in [0,4]:
            # Golden-angle sampling avoids a grid aligned to the viewing axis.
            # Radially graded leaflet resolution, with no rectangular insert.
            for i in range(62000):
                u = 2.55*sqrt((i+.5)/62000)
                r = 300*sinh(u)/sinh(2.55)
                a = i*2.39996323
                x,y,z = surface(sign,r,a)
                if sign<0 and r<178 and min((x-v)**2+(z-w)**2 for v,w in receptors+nmda)<3.2**2:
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
    # Protein coat of each vesicle. Mean copies per vesicle from quantitative blots of purified
    # rat brain vesicles (Takamori et al. 2006, rounded as listed in BioNumbers).
    coat=[('AF-P63027','Synaptobrevin-2','8fe08a',70,'AF-P63027.cif',[(95,114)],True),
          ('AF-P08247','Synaptophysin','f3d06a',32,'AF-P08247.cif',[(26,49),(107,130),(138,161),(200,223)],True),
          ('AF-P21579','Synaptotagmin-1','6fb7f5',15,'AF-P21579.cif',[(58,80)],False),
          ('AF-Q9P2U7','Vesicular glutamate transporter 1','d98be0',10,'AF-Q9P2U7.cif',
           [(64,84),(117,137),(141,161),(170,190),(209,229),(237,257),(303,323),(342,362),(379,399),(402,422),(436,456),(470,490)],True),
          ('AF-Q7L0J3','SV2A','f09a7a',2,'AF-Q7L0J3.cif',
           [(170,190),(206,226),(234,254),(263,283),(295,315),(335,355),(448,468),(599,619),(627,647),(652,672),(686,708),(713,731)],True)]
    copies='Mean copies per vesicle from Takamori et al. 2006. Positions are random.'
    p.membrane_model('6WM2','Vesicle V-ATPase','ff8f6b','6wm2.opm.pdb',flip=True,
        note=dict(Geometry='Human V-ATPase in the OPM membrane frame, PDB 6WM2',Placement=copies+' One or two per vesicle were measured.'))
    for code,name,color,n,file,spans,inside in coat:
        p.membrane_model(code,name,color,file,spans,inside,
            note=dict(Geometry='AlphaFold model oriented on its UniProt membrane spans. Residues below pLDDT 50 are left out.',Placement=copies))
    coat_rng=np.random.default_rng(1706)
    for i,(x,y,z,r) in enumerate(vesicles):
        c=np.array([x,y,z])
        def clear(n,reach):
            tip=c+n*(r+reach)
            return tip[1]>face(tip[0],tip[2])+22 and all(
                np.linalg.norm(tip-np.array(q[:3]))>q[3]+3 for k,q in enumerate(vesicles) if k!=i)
        used=[]
        for code,n,gap,reach in [('6WM2',1,9.5,21),*((e[0],e[3],3.1,6) for e in coat)]:
            done=0
            for _ in range(400*n):
                if done==n: break
                v=coat_rng.normal(size=3); v/=np.linalg.norm(v)
                if any(np.linalg.norm(v*r-w*r)<max(gap,g) for w,g in used) or not clear(v,reach): continue
                used.append((v,gap)); done+=1
                p.place(code,c+v*(r-3),-v,coat_rng.uniform(0,6.28))   # +Z faces the lumen
    # Scaffold of the postsynaptic density, at the copy numbers measured for an average one.
    p.membrane_model('AF-P78352','PSD-95','e397b2','AF-P78352.cif',
        note=dict(Geometry='AlphaFold model',Placement='About 300 per average density (Chen et al. 2005). Positions are illustrative.'))
    p.molecule('CaMKII holoenzyme','b48be6','3SOA',(0,-900,0),False)
    p.models['3SOA'][3].clear()
    p.sourced['3SOA']=dict(Geometry='Human CaMKII alpha, all twelve chains, PDB 3SOA',
                           Placement='About 80 holoenzymes per average density (Chen et al. 2005). Positions are illustrative.')
    scaffold=[]
    for code,n,rad,lo,hi in [('3SOA',80,9.2,30,62),('AF-P78352',300,4.4,21,46)]:
        done=0
        for _ in range(60000):
            if done==n: break
            cx,cz=clusters[int(extra.integers(5))]
            x,z=extra.normal([cx,cz],52)
            if x*x+z*z>172**2: continue
            q=np.array([x,face(x,z)-extra.uniform(lo,hi),z])
            if any((q[0]-a)**2+(q[1]-b)**2+(q[2]-d)**2<(rad+h)**2*.8 for a,b,d,h in scaffold): continue
            scaffold.append((*q,rad)); done+=1
            p.place(code,q,extra.normal(size=3),extra.uniform(0,6.28))
        print('  density',code,done)
    # A heterogeneous postsynaptic density beneath the receptor groups,
    # with aligned active-zone material, as in the microscopy references.
    for i in range(6200):
        cx,cz=clusters[i%len(clusters)]
        x,z = p.rng.normal([cx,cz],30)
        if x*x+z*z>176**2: continue
        y=face(x,z)
        q = p.rng.uniform(19,33)
        size = p.rng.uniform(1.25,2.55)
        # The remaining scaffold proteins, thinned where PSD-95 and CaMKII now stand.
        if i%3==0 and all((x-a)**2+(y-q-b)**2+(z-d)**2>(h*.7+size)**2 for a,b,d,h in scaffold):
            p.bead('Postsynaptic density','c9a3b4',(x,y-q,z),size)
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
    vesicles.append(coated_vesicle(p,vesicles))      # everything after this keeps out of its cage too
    p.vesicles=vesicles
    # The same traced dendrites, thinned, for the neighboring cells in the viewer's surroundings.
    p.arbors=[]
    for cell in ARBORS['cells']:
        branches=[]
        for branch in cell['branches']:
            pts=np.array(branch)*500
            keep=[pts[0]]
            for q in pts[1:-1]:
                if np.linalg.norm(q[:3]-keep[-1][:3])>1700: keep.append(q)
            keep.append(pts[-1])
            branches.append([[int(round(v)) for v in q] for q in keep])
        p.arbors.append(branches)
    p.blockers = vesicles + p.layers[('Actin network','7999bc')]
    def cytoplasm(x,y,z,r):
        return abs(y)>40+r and (x/211)**2+((abs(y)-167)/167)**2+(z/159)**2<1
    p.volume = ([-145,-185,-90],[145,185,75],cytoplasm)
    p.shell('Mitochondria','df8169',(35,409,-30),(117,40,49),3.8,3070)
    for t in np.arange(-96,96,.65):
        p.bead('Cristae','fad38c',(35+t,409+26*sin(t*.36),-28),3.3)
    # Fill both compartments to their membranes, away from the aligned
    # release machinery, the mitochondrion and the actin filaments.
    filled=np.array(vesicles)
    actin=cKDTree([b[:3] for b in p.layers[('Actin network','7999bc')]])
    for _ in range(72000):
        x,y,z=p.rng.uniform([-390,-402,-300],[455,522,300])
        r=p.rng.uniform(2.6,5.1)
        if abs(y)<50 or terminal_depth(x,y,z)<r+5: continue
        if y>0:
            if ((x-35)/126)**2+((y-409)/49)**2+((z+30)/58)**2<1: continue
            if np.min(np.sum((filled[:,:3]-[x,y,z])**2,1)-(filled[:,3]+r+1)**2)<0: continue
            p.bead('Bouton cytoplasm','598598',(x,y,z),r)
        elif actin.query([x,y,z])[0]>r+3:
            p.bead('Spine cytoplasm','8a84ac',(x,y,z),r)
    p.stop('A chemical synapse',[0,48,0],1680,'Look for the orange vesicles above the cleft and the pink layer below. Cryo-electron tomography shows this asymmetry between a sending bouton and a receiving spine.',14)
    p.views[-1].update(pitch=.04,yaw=-.07)
    p.stop('The vesicle reserve',[0,164,0],655,'This bouton contains 94 vesicles, matching one study’s average in the imaged volume. Most sit well back from the membrane. Each carries its measured mix of proteins, about 70 synaptobrevins and a proton pump among them.',4)
    p.stop('Across the cleft',[-19,0,0],188,'A vesicle is tethered above the membrane. Gold dots represent glutamate after release. The gap here is about 24 nm, guided by cryo-electron tomography.',10)
    p.stop('Aligned protein clusters',[-19,-5,0],127,'Super-resolution imaging reveals clusters across the gap. Pink PSD-95 and violet twelve-part CaMKII rings hold receptors beneath a release site, at the numbers measured for an average synapse. Their exact places are illustrative.',8)
    # Each thin process starts at its own terminal. A smooth elbow
    # transitions from the vertical neck into the long axon or dendrite.
    ring,genes=ST.microtubule_ring()
    p.piece('MT13','Microtubule','ffd66b',ring,dict(source='procedural',id='13 protofilaments of alpha and beta tubulin'),26,
        dict(Placement='Path is drawn. The 21 nm gap between microtubules was measured in mouse axons (Foster et al. 2022).',
             Assembly='AlphaFold models of human '+' and '.join(genes.values())+' on the 13-protofilament lattice'))
    p.piece('NF20','Neurofilament','9fd58a',ST.neurofilament(),dict(source='procedural',id='10 nm filament with side arms'),1,
        dict(Placement='Number and paths are drawn.',Assembly='Schematic: four protofibrils and the long side arms of neurofilament proteins'))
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
        # Dendrites of a real human CA1 pyramidal neuron. The cell bodies in this scene are about
        # half life size, so the arbor is drawn at half scale to match them.
        arbor=ARBORS['cells'][0 if sign>0 else 1]['branches']
        turn=np.array([[cos(sign*.62),-sin(sign*.62),0],[sin(sign*.62),cos(sign*.62),0],[0,0,1]])*[1,sign,sign]
        # Keep clear of the axon and dendrite that lead to the synapse, and of the other cell.
        t=np.linspace(0,.80,160)[:,None]
        lead=origin*t+sign*np.stack([84+1450*np.sin(t[:,0]*pi*2),(469 if sign>0 else 385)+1750*np.sin(t[:,0]*2*pi),100*np.sin(4*pi*t[:,0])],1)
        for branch in arbor:
            pts=np.array(branch)
            pts[:,:3]=pts[:,:3]@turn.T*500+origin
            pts[:,3]=np.maximum(pts[:,3]*500,130)
            for a,b in zip(pts,pts[1:]):
                n=max(1,int(np.ceil(np.linalg.norm(b[:3]-a[:3])/(max(a[3],b[3])*.75))))
                for u in np.arange(n)/n:
                    q=a*(1-u)+b*u
                    if np.linalg.norm((q[:3]-origin)/[5100,4400,4200])<.97: continue
                    if np.linalg.norm(lead-q[:3],axis=1).min()<1500 or np.linalg.norm((q[:3]+origin)/[5100,4400,4200])<1.15: continue
                    p.bead(label,color,q[:3],q[3])
        name = 'Axon' if sign>0 else 'Dendrite'
        def shaft(t):
            v = origin*t + sign*np.array([84+1450*sin(t*pi*2),(469 if sign>0 else 385)+1750*sin(t*2*pi),100*sin(4*pi*t)])
            return v,70+(206 if sign>0 else 345)*(1-exp(-t*9))
        neurite(p,name,color,shaft,sign)
        # A finer wall where the process meets the synapse, seen close up.
        inside=('Bouton cytoplasm','598598') if sign>0 else ('Spine cytoplasm','8a84ac')
        for i,t in enumerate(np.arange(0,.061,.00036)):
            v,radius=shaft(t)
            for a in np.linspace(0,2*pi,52,endpoint=False)+(i%2)*pi/52:
                p.bead(name,color,v+[radius*.94*cos(a),radius*.19*cos(a),radius*.94*sin(a)],radius*.075)
            for _ in range(16):
                a,q=p.rng.uniform(0,2*pi),radius*p.rng.uniform(.58,.80)
                q=v+[q*cos(a),q*.2*cos(a),q*sin(a)]
                if p.tracks.query(q)[0]>radius*.065+13:
                    p.bead(*inside,q,radius*.065)
    p.stop('Connected neurons',[0,0,0],128000,'Start at the turquoise cell body. Follow its axon toward the lavender dendrite. The two meet in the middle, where a tiny fluid gap keeps their membranes separate. The branches are those of two real human hippocampal neurons, drawn at half scale and cut short.')
    p.views[-1].update(aspect=1.92,yaw=.06,pitch=.04)
    p.stop('At the sending cell',[-14500,11100,0],20500,'The pink nucleolus sits inside the nucleus. Proteins needed at the distant terminal travel along the axon from this cell body.',0)
    p.stop('From axon to spine',[0,0,0],2750,'Trace the turquoise axon into its swollen tip. Directly below, a spine reaches up from the receiving dendrite.')
    p.stop('A glutamate receptor',[-19,-10,0],51,'A four-part AMPA receptor spans the lower membrane. Its large extracellular domains reach into the cleft. PDB 3KG2 captures an antagonist-bound state.',6)
    p.stop('Looking down on release',[-21,6,0],481,'From the vesicle side, look across the islands of coral receptors. The clustered arrangement follows super-resolution microscopy. The individual positions are illustrative.',5)
    p.views[-1].update(pitch=1.5,yaw=.04,axis='y',plane=3)
    p.views[-1].update(focus=147)
    p.home,p.region = 4,7
    p.save()


# Eighteen chains in a rough hexagon, the number expected from one rosette.
# Offsets across the fiber in nm, from the cellulose I-beta sheet spacings.
LATTICE18=[(.82*(k-(n-1)/2),.39*(row-2.5)) for row,n in enumerate([2,3,4,4,3,2]) for k in range(n)]
FIBER=(300.,104.,8.)   # surface of the cellulose crystal in the enzyme scene


def strand(number,x):
    """Path of the new fiber behind rosette 0, 1 or 2."""
    u=max(0,x+140-125*number-24)
    return np.array([x,7.6+2.2*(1-exp(-u/60))+1.1*sin(x/52+number*2)*(1-exp(-u/90)),
                     -(17+4*number)*(1-exp(-(u/72)**2))+1.4*sin(x/39+number)*(1-exp(-u/90))])


# A leaf peroxisome holds .97 fL and all of them fill .14% of a spongy mesophyll cell
# (Tolleter et al. 2024, doi 10.1017/qpb.2024.1, sections 4.12.1 and 2.3.5).
PEROXISOME=dict(volume=.97e9,share=.0014,gap=45,color='efcf5a')


def peroxisomes(p,plastids,center,cell):
    """As many round peroxisomes as the measured share asks for, each beside a chloroplast.

    Size and share are measured. The places are drawn: in the thin layer under the wall, clear
    of every other body, with one on the plane of the cutaway.
    """
    radius=(PEROXISOME['volume']*3/(4*pi))**(1/3)
    rng=np.random.default_rng(1969)
    q=rng.uniform(-1,1,(200000,3))
    volume=np.prod(2*cell)*((q**8).sum(1)<1).mean()
    count=round(PEROXISOME['share']*volume/PEROXISOME['volume'])
    # Points on every other body, to measure clear distances from.
    j=np.arange(900)
    u,t=1-(2*j+1)/900,j*2.39996323
    ball=np.stack([u,np.sqrt(1-u*u)*np.cos(t),np.sqrt(1-u*u)*np.sin(t)],1)
    skin=np.concatenate([np.array(b['center'])+ball*(np.array(b['half']) if 'axes' in b else np.array(b['half'])*1.45) for b in p.bodies])
    tree=cKDTree(skin)
    green=cKDTree(np.concatenate([np.array(c)+ball*(np.array(a)+83) for c,a,_ in plastids]))
    shell=45
    placed=[]
    for _ in range(400000):
        if len(placed)==count: break
        c=center+rng.uniform(-1,1,3)*cell
        if not placed: c[2]=rng.uniform(-150,150)          # one on the cut plane
        wall=np.linalg.norm((c-center)/(cell-radius-shell-130),ord=8)
        if wall>1 or np.linalg.norm((c-center)/(cell-radius-700),ord=8)<1: continue
        if abs(c[0])<2000 and c[1]>-2500 and abs(c[2])<1800: continue     # the close-ups at the shared wall
        if abs(c[2])<radius+200 and placed: continue
        gap=tree.query(c)[0]-radius-shell
        if gap<PEROXISOME['gap'] or green.query(c)[0]-radius-shell>260: continue
        if any(np.linalg.norm(c-d)<6*radius for d in placed): continue
        try: p.reserve('Peroxisomes',c,[radius+shell]*3)
        except ValueError: continue                        # its box would touch another body's
        p.bodies.pop()
        placed.append(c)
        p.shell('Peroxisomes',PEROXISOME['color'],c.tolist(),[radius]*3,shell,1500 if len(placed)==1 else 900)
        near=len(placed)==1
        for d in rng.uniform(-1,1,(9000 if near else 900,3)):      # densely filled where the section shows it
            r=rng.uniform(20,34) if near else 38
            if np.linalg.norm(d)<1-(shell+r)/radius: p.bead('Peroxisome matrix','b9983a' if rng.random()<.6 else 'd9bb55',c+d*radius,r)
    if len(placed)!=count: raise ValueError(f'Placed {len(placed)} of {count} peroxisomes')
    p.peroxisome=placed[0]
    print('  peroxisomes',count,'radius',round(radius),'on the cut plane at',placed[0].round())


def vacuole_neighbors(bodies):
    """Center, axes and extra gap of every body the vacuole folds around.

    An envelope thicker than a chloroplast's adds its excess to the gap.
    drapedSurface() in the viewer uses the same list.
    """
    return [(np.array(b['center']),np.array(b['axes']) if 'axes' in b else np.array(b['half'])*1.12,
             max(0,b['half'][0]-b['axes'][0]-83) if 'axes' in b else 40) for b in bodies]


def vacuole_depth(q,drape,others):
    """Depth inside the vacuole and its outward normal at each point of q.

    The vacuole keeps a margin from the cell surface and a gap from every
    organelle, blended with a soft minimum. bodySurface() in the viewer
    repeats this formula.
    """
    def shell(center,axes,power):
        d=q-center
        level=np.maximum(1e-9,(np.abs(d/axes)**power).sum(1)**(1/power))
        slope=np.sign(d)*np.abs(d/(axes*level[:,None]))**(power-1)/axes
        size=np.linalg.norm(slope,axis=1)
        return (level-1)/size,slope/size[:,None]
    center,axes,power=drape['cell']
    d,n=shell(np.array(center),np.array(axes),power)
    terms,normals=[-d-drape['margin']],[n]
    for center,axes,pad in others:
        d,n=shell(center,axes,2)
        terms.append(d-drape['gap']-pad); normals.append(-n)
    terms,k=np.array(terms),drape['soft']
    low=terms.min(0)
    w=np.exp(-(terms-low)/k)
    depth=low-k*np.log(w.sum(0))
    normal=(w[:,:,None]*np.array(normals)).sum(0)
    return depth,normal/np.maximum(1e-9,np.linalg.norm(normal,axis=1))[:,None]


def enzymes(p):
    """Fungal enzymes on a cellulose crystal, after PDB-101 'Cellulases and Bioenergy'.

    Cellulose uses the published I-beta spacings: .82 nm between chains in a
    sheet, .39 nm between sheets and .519 nm per glucose. The flat face points
    up. Cel7A comes with the chain bound in its tunnel in PDB 4C4C.
    """
    from scipy.spatial.transform import Rotation
    X,Y,Z=FIBER
    rng=np.random.default_rng(281)
    def heavy(code,chain='A'):
        rows=[r for r in (ASSEMBLIES/(code+'.ref.pdb')).read_text().split('ENDMDL')[0].splitlines()
              if r.startswith(('ATOM  ','HETATM')) and r[16] in ' A']
        return [(r[17:20].strip(),r[21],int(r[22:26]),r[12:16].strip(),
                 np.array([float(r[i:i+8]) for i in (30,38,46)])*.1) for r in rows]
    cel7=p.reference('4C4C','Cel7A catalytic domain','ef6f5c','A','Trichoderma reesei Cel7A E217Q with a bound cellulose chain, PDB 4C4C')
    cel5=p.reference('3QR3','Cel5A catalytic domain','f0a24a','A','Trichoderma reesei Cel5A catalytic domain, PDB 3QR3 chain A')
    foot=p.reference('2MWK','Cellulose-binding module · CBM1','5ed8cb','A',
                     'Cel7A CBM1 from PDB 2MWK, first NMR model. It also stands in for the missing Cel5A module.')
    bgl=p.reference('3ZYZ','Beta-glucosidase Cel3A','e68fc0','A','Trichoderma reesei Cel3A, PDB 3ZYZ')
    def middle(code):
        rows=[a for a in heavy(code) if a[3]=='CA' and a[1]=='A' and a[0]!='HOH']
        return np.array([a[4] for a in rows]).mean(0)
    # A flat glucose unit from the bound chain. x runs toward the next unit.
    atoms=[a for a in heavy('4c4c') if a[0]=='BGC']
    unit={a[3]:a[4] for a in atoms if a[2]==6 and a[3]!='O1'}
    x=unit['O4']-unit['C1']; x/=np.linalg.norm(x)
    ring=np.array([unit[k] for k in ('C1','C2','C3','C4','C5','O5')])
    up=np.linalg.svd(ring-ring.mean(0))[2][2]
    up-=x*(up@x); up/=np.linalg.norm(up)
    flat=np.stack([x,up,np.cross(x,up)])
    unit=[((v-ring.mean(0))@flat.T,k[0]) for k,v in unit.items()]
    colors=dict(C=('Cellulose crystal','e9bd62',.17),O=('Cellulose crystal','f7dd9b',.15))
    def glucose(q,flip,name=None,R=None):
        for v,e in unit:
            v=v*[1,-1,-1] if flip else v
            if R is not None: v=R@v
            layer,color,r=colors[e]
            p.bead(name or layer,color if not name else 'ffe28a',np.asarray(q)+v,r)
    layers=[5,6,7,7,6,5]
    pulled=0.    # z of the chain that Cel7A is drawing in
    # Pose of Cel7A: bound chain along +x, entrance ahead, crystal side down.
    ligand={k:np.mean([a[4] for a in atoms if a[2]==k],axis=0) for k in range(1,10)}
    mid=middle('4c4c')
    axis=ligand[9]-ligand[3]; axis/=np.linalg.norm(axis)
    side=np.cross(axis,[0,0,1.]); side/=np.linalg.norm(side)
    frame=np.stack([axis,side,np.cross(axis,side)])
    best=None
    for t in np.arange(0,2*pi,.05):
        R=np.array([[1,0,0],[0,cos(t),-sin(t)],[0,sin(t),cos(t)]])@frame
        body=cel7@R.T
        entry=(ligand[9]-mid)@R.T
        under=body[abs(body[:,2]-entry[2])<1.4,1].min()
        cost=(entry[1]-under)+.4*(entry[1]-body[:,1].min())
        if best is None or cost<best[0]: best=(cost,R)
    R=best[1]
    body=cel7@R.T
    entry=(ligand[9]-mid)@R.T
    base=np.array([X-7,Y+.55-np.sort(body[:,1])[6],Z+pulled-entry[2]])
    p.models['4C4C'][3].append((*base,*Rotation.from_matrix(R).as_quat()))
    entrance=base+entry
    exit_=base+(ligand[1]-mid)@R.T
    for a in atoms:
        q=base+(a[4]-mid)@R.T
        p.bead('Chain in the tunnel','ffe28a' if a[3][0]=='C' else 'fff3c4',q,.17 if a[3][0]=='C' else .15)
    # The chain peels off the crystal and rises to the entrance.
    land=entrance[0]+3.4
    n=8
    for i in range(1,n):
        t=i/n
        q=np.array([entrance[0]+(land-entrance[0])*t,Y+(entrance[1]-Y)*(1-t*t*(3-2*t)),Z+pulled+(entrance[2]-Z-pulled)*(1-t)])
        slope=atan2(-(entrance[1]-Y)*6*t*(1-t),land-entrance[0])
        glucose(q,i%2,'Chain in the tunnel',Rotation.from_euler('z',slope).as_matrix())
    # Cel5A works on a loosened stretch. Its two catalytic acids face down.
    acids=[a[4] for a in heavy('3qr3') if a[1]=='A' and a[3]=='CA' and a[2] in (218,329)]
    def pose(points,down,turn=0.):
        d=np.asarray(down)/np.linalg.norm(down)
        u=np.cross(d,[1.,0,0]); u/=np.linalg.norm(u)
        R=np.stack([np.cross(-d,u),-d,u])
        if np.linalg.det(R)<0: R[2]*=-1
        return Rotation.from_euler('y',turn).as_matrix()@R
    R5=pose(cel5,np.mean(acids,axis=0)-middle('3qr3'),.5)
    low=np.sort((cel5@R5.T)[:,1])[6]
    five=np.array([X+13.5,Y+.95-low,Z-.6])
    p.models['3QR3'][3].append((*five,*Rotation.from_matrix(R5).as_quat()))
    # The crystal, in atomic detail near the enzymes.
    for row,m in enumerate(layers):
        for k in range(m):
            z=Z+(k-(m-1)/2)*.82+(.41 if row%2 else 0)*(1 if m%2 else -1)*0
            y=Y-row*.387
            for i in range(-46,63):
                x0=X+i*.519+(.26 if row%2 else 0)
                top=row==0 and k==2
                if top and x0<land+.2: continue
                # Two chains fray where Cel5A has cut them.
                lift=0.
                if row==0 and k in (1,3) and abs(x0-five[0])<2.6:
                    if abs(x0-five[0]-(.4 if k==1 else -.6))<.5: continue
                    lift=.9*cos((x0-five[0])/2.6*pi/2)**2
                glucose((x0,y+lift,z),i%2)
            for end,first in [(-1,X-46*.519),(1,X+63*.519)]:
                for t in np.arange(0,46,.52):
                    x0=first+end*t
                    fade=1-t/46
                    p.bead('Exposed cellulose','edbb59' if k%2 else 'ffd886',
                           (x0,y*fade+(Y-1)*(1-fade)+.5*sin(t/9),z-(1-fade)**2*13+.3*sin(t/7+k)*(1-fade)),.33)
    # Flat aromatic side of each binding module rests on the crystal.
    tyr=[a[4] for a in heavy('2mwk') if a[2] in (5,31,32) and a[0]=='TYR' and a[3]=='CZ']
    RF=pose(foot,np.mean(tyr,axis=0)-middle('2mwk'),.2)
    floor=np.sort((foot@RF.T)[:,1])[1]
    def tether(start,end,height,seed):
        for i,u in enumerate(np.linspace(0,1,52)[1:-1]):
            q=start*(1-u)+end*u+sin(pi*u)*np.array([0,height,.9*sin(2*pi*u+seed)])+np.array([0,.22*sin(i*.9),.22*cos(i*.9)])
            p.bead('Flexible linker','ce98e0',q,.21)
            if i%6==3:   # O-linked sugars stiffen the linker
                for k in range(1,4):
                    p.bead('Linker sugars','a9d8f0',q+np.array([.05*k,.34*k,.30*k*(-1)**(i//6)]),.21)
    tail=base+body[-1]
    way=1 if body[-1][0]>-1 else -1
    foot7=np.array([base[0]+way*(body[:,0].max()+3.4 if way>0 else -body[:,0].min()+3.4),Y+.5-floor,Z-1.7])
    p.models['2MWK'][3].append((*foot7,*Rotation.from_matrix(RF).as_quat()))
    tether(tail,foot7+(foot@RF.T)[0],2.2,.3)
    foot5=np.array([five[0]+6.6,Y+.5-floor,Z-.9])
    p.models['2MWK'][3].append((*foot5,*Rotation.from_matrix(RF).as_quat()))
    tether(foot5+(foot@RF.T)[-1],five+(cel5@R5.T)[0],2.0,1.7)
    # Beta-glucosidase stays in solution and finishes the job.
    RB=Rotation.from_euler('xyz',[.4,.8,.2]).as_matrix()
    bgl_at=np.array([X-1.5,Y+13.2,Z-2.5])
    p.models['3ZYZ'][3].append((*bgl_at,*Rotation.from_matrix(RB).as_quat()))
    # Pairs leave the tunnel and drift up. Single sugars leave the glucosidase.
    for i in range(9):
        t=(i+1)/9
        q=exit_+np.array([-1.3-6.5*t,.4+8.5*t**1.3,.8*sin(i*2.1)])
        S=Rotation.random(random_state=300+i).as_matrix()
        glucose(q,0,'Released sugars',S)
        glucose(q+S@[.519,0,0],1,'Released sugars',S)
    for i in range(13):
        q=bgl_at+np.array([5.2+rng.uniform(0,7),rng.uniform(-3.5,4),rng.uniform(-1.5,3)])
        glucose(q,0,'Glucose',Rotation.random(random_state=400+i).as_matrix())
    print('  Cel7A entrance',np.round(entrance-FIBER,2),'exit',np.round(exit_-FIBER,2),'tail side',way)
    p.tunnel=((entrance+exit_)/2).tolist()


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
    detail_rng=np.random.default_rng(9120)
    for number,x in enumerate([-140,-10,115]):
        ends=[]
        for i in range(6):
            a=i*pi/3
            rot = np.array([[cos(a),0,-sin(a)],[0,1,0],[sin(a),0,cos(a)]])
            offset = [x+14*cos(a),0,14*sin(a)]
            p.models['6WLB'][3].append((*offset,0,-sin(a/2),0,cos(a/2)))
            for path in paths:
                points = np.array(path)@rot.T+offset
                for point in points:
                    p.bead('Cellulose',GOLD,point,.32)
                ends.append(max(points,key=lambda q:q[1]))
        # The 18 chains meet a few nanometers above the lobes, bend over and
        # lie flat in the newest wall layer. The rosette moves toward -x.
        ends=sorted(ends,key=lambda q:(round(q[0]/6),q[2]))
        for start,(v,w) in zip(ends,LATTICE18):
            anchor=np.array([x+24,7.6,0.])
            for t in np.linspace(0,1,64)[1:]:
                # Quadratic curve that leaves the pore vertically and lands along +x.
                bend=np.array([start[0]+(x-start[0])*.35,7.8+w*.4,start[2]*.45])
                q=start*(1-t)**2+2*t*(1-t)*bend+t*t*(anchor+[0,w,v])
                p.bead('Cellulose',GOLD,q,.33)
            for step in range(1,300):
                q=strand(number,x+24+step*.56)
                p.bead('Cellulose',GOLD,q+[0,w,v],.33)
        for along in np.arange(x+24+300*.56,566,1.5):
            q=strand(number,along)
            for k in range(3):
                p.bead('Wall microfibrils','e5bf74',q+[0,cos(k*2.1+along*.2),sin(k*2.1+along*.2)],1.05)

    # Two cells share this wall. Each laid its own side down against its own
    # membrane, with a pectin-rich middle lamella between them.
    TOP=310.
    doors=[(-505,-12),(-428,-12),(-348,-12),(-468,-84),(-388,-92),(-540,-118),(-318,-112)]
    PORE,FLARE,TUBE=19.5,9.,9.5
    door=np.array(doors,float)
    def aside(q,clear=31.):
        """Bend a wall fiber around the channels, without breaking it."""
        for c in door:
            d=q[[0,2]]-c
            r=np.hypot(*d)
            if r<90:
                q[[0,2]]=c+d/max(r,.01)*(r**4+clear**4)**.25
        return q
    # Crossed layers of cellulose. Cryo-electron tomography of onion wall
    # finds thin fibers in alternating oblique layers.
    turns=[.10,.88,-.72,.80,-.86,.70,-.78,.92]
    level,count=17.,0
    while level<TOP-15:
        middle=abs(level-TOP/2)<15
        a=turns[count%8]+detail_rng.uniform(-.10,.10)
        way=np.array([cos(a),0,sin(a)])
        side=np.array([-sin(a),0,cos(a)])
        for offset in np.arange(-980,760,26. if middle else 15.):
            shift=offset+detail_rng.uniform(-5,5)
            phase=detail_rng.uniform(0,6.28)
            height=level+detail_rng.uniform(-3.4,3.4)
            base=np.array([0,height,-106.])+side*shift
            # Keep the part of this fiber that crosses the exposed slab.
            t=np.arange(-1250,900,2.5)
            z=base[2]+t*way[2]
            x=base[0]+t*way[0]
            for u in t[(z<-14)&(z>-196)&(x>-900)&(x<566)]:
                q=base+way*u+side*(3.2*sin(u/47+phase))
                q[1]+=2.1*sin(u/33+phase*2)
                q=aside(q)
                if q[2]>-12: continue
                p.bead('Wall microfibrils','e5bf74' if count%2 else 'd3a964',q,1.62)
        level+=11.5
        count+=1
    # Thin glucan tethers follow one fiber, then cross to the next layer.
    for _ in range(430):
        q=np.array([detail_rng.uniform(-880,545),detail_rng.uniform(16,TOP-24),detail_rng.uniform(-60,-14)])
        heading=detail_rng.uniform(0,6.28)
        for j in range(38):
            rise=.62 if 13<j<25 else .06
            heading+=detail_rng.normal(0,.13)
            q=q+np.array([cos(heading),rise,.42*sin(heading)])*1.15
            if q[2]>-11 or np.min(np.hypot(*(door-q[[0,2]]).T))<25: break
            p.bead('Hemicellulose',ICE,q,.82)
            if j%8==3:
                for k in range(1,4):
                    p.bead('Hemicellulose',ICE,q+[.2*k,.9*k,.75*k],.66)
    # Pectin forms a fine mesh, densest beside each membrane and in the middle.
    for i in range(1500):
        band=i%5
        y=(detail_rng.uniform(TOP/2-15,TOP/2+15) if band<2 else detail_rng.uniform(6,34) if band==2
           else TOP-detail_rng.uniform(6,34) if band==3 else detail_rng.uniform(34,TOP-34))
        q=np.array([detail_rng.uniform(-890,560),y,detail_rng.uniform(-70,-12.5)])
        v=detail_rng.normal(size=3)
        for _ in range(24):
            v=v*.75+detail_rng.normal(size=3)*[.6,.42,.6]
            v/=np.linalg.norm(v)
            q=q+v*1.5
            if q[2]>-11.5 or not 5<q[1]<TOP-5 or np.min(np.hypot(*(door-q[[0,2]]).T))<24: break
            p.bead('Pectin','b9d68c',q,.88)

    # Plasmodesmata. In Arabidopsis tomograms the channel is about 39 nm wide
    # with a 19 nm strand of ER inside it.
    for number,(x,z) in enumerate(doors):
        near=number<3
        step=2.7 if near else 5.2
        size=1.5 if near else 3.0
        profile=[]   # (radius, height, radial part of the normal, vertical part)
        for a in np.arange(0,pi/2,step/(FLARE+1)):
            profile.append((PORE+FLARE-FLARE*sin(a),FLARE-FLARE*cos(a),sin(a),cos(a)))
        for y in np.arange(FLARE,TOP/2,step):
            profile.append((PORE,y,1,0))
        for k,(r,y,out,up) in enumerate(profile):
            n=int(2*pi*r/step)
            for a in (np.arange(n)+.5*(k%2))*2*pi/n:
                for leaf in [-1.9,1.9]:
                    R,Y=r+leaf*out,y+leaf*up
                    p.bead('Doorway membrane',TEAL if leaf<0 else '2f8f80',(x+R*cos(a),Y,z+R*sin(a)),size)
                    p.bead('Doorway membrane',TEAL if leaf<0 else '2f8f80',(x+R*cos(a),TOP-Y,z+R*sin(a)),size)
        for k,y in enumerate(np.arange(-52,TOP+52,2.5 if near else 4.8)):
            # The strand widens where it joins the ER on either side.
            edge=max(0,-y,y-TOP)
            r=TUBE-1.8+edge**2*.0052
            n=int(2*pi*r/(2.5 if near else 4.8))
            for a in (np.arange(n)+.5*(k%2))*2*pi/n:
                p.bead('Desmotubule','62b5ae',(x+r*cos(a),y,z+r*sin(a)),1.55 if near else 2.9)
        # Callose collars the two openings and can close them.
        for _ in range(330 if near else 110):
            a,r,y=detail_rng.uniform(0,6.28),PORE+detail_rng.uniform(5,12.5),FLARE+detail_rng.uniform(2,33)
            if z+r*sin(a)>-12 and near and detail_rng.random()<.5: continue
            for h in (y,TOP-y):
                p.bead('Callose','e3c9ef',(x+r*cos(a),h,z+r*sin(a)),1.5 if near else 2.6)
    # ER tubules run just under each membrane and feed the strands.
    for y,flip in [(-68,1),(TOP+68,-1)]:
        for z,first,last in [(-12,-640,-290),(-92,-620,-270)]:
            for k,x in enumerate(np.arange(first,last,4.6)):
                r=17+2.4*sin(x/37)
                n=int(2*pi*r/4.6)
                for a in (np.arange(n)+.5*(k%2))*2*pi/n:
                    p.bead('Cortical ER','62b5ae',(x,y+4*sin(x/61)*flip+r*sin(a),z+r*cos(a)),2.75)
    # Fine membrane around the pit field on both sides, and the neighbor's
    # membrane beyond it. The first loop above drew this cell's own.
    def away(x,z):
        return np.min(np.hypot(*(door-[x,z]).T))>=PORE+FLARE-.5
    box_lo,box_hi=(-590,-150),(-265,26)
    key=('Plasma membrane',TEAL)
    p.layers[key]=[b for b in p.layers[key] if not (box_lo[0]<b[0]<box_hi[0] and box_lo[1]<b[2]<box_hi[1])]
    for i,x in enumerate(np.arange(box_lo[0],box_hi[0],3.3)):
        for z in np.arange(box_lo[1],box_hi[1],3.3)+1.6*(i%2):
            if away(x,z):
                for leaf in [-1.9,1.9]:
                    p.bead('Plasma membrane',TEAL,(x,leaf,z),1.85)
                    p.bead('Neighbor membrane','5fb6cf',(x,TOP+leaf,z),1.85)
    for first,last,back,front,step in [(-910,610,-260,60,9.),(-1750,1750,-1650,60,46.)]:
        for i,x in enumerate(np.arange(first,last,step)):
            for z in np.arange(back,front,step)+step*.5*(i%2):
                if box_lo[0]<x<box_hi[0] and box_lo[1]<z<box_hi[1]: continue
                if step>9 and -905<x<605 and z>-256: continue
                p.bead('Neighbor membrane','5fb6cf',(x,TOP,z),step*.62)
    track=(-31.,-41.)
    # Fluid of the neighboring cell above its membrane, and a finer sample
    # of this cell's own fluid under the doorways.
    tubes=lambda y,z,r: abs(abs(y-TOP/2)-TOP/2-68)<22+r and min(abs(z+12),abs(z+92))<22+r
    for n in range(17500):
        deep=n>=14000
        x,y,z=detail_rng.uniform([-910,136 if deep else 16,-250],[640,262 if deep else 134,34])
        r=detail_rng.uniform(13,22) if deep else detail_rng.uniform(5.5,11)
        for h in (-y,TOP+y):
            if (y>40 and tubes(h,z,r)) or np.min(np.hypot(*(door-[x,z]).T))<13+r+max(0,y-30)*.35: continue
            if h<0 and (hypot(h-track[0],z-track[1])<13+r and abs(x)<275 or abs(x+10)<170 and abs(z)<26 and h>-24-r): continue
            p.bead('Surface cytoplasm' if h<0 else 'Neighbor cytoplasm','638da3' if h<0 else '5d8c86',(x,h,z),r)
    for _ in range(3600):
        x,y,z=detail_rng.uniform([-1750,TOP+30,-1650],[1750,TOP+720,40])
        r=detail_rng.uniform(38,66)
        if y-r<TOP+(250 if -910<x<640 and z>-250 else 8): continue
        p.bead('Neighbor cytoplasm','5d8c86',(x,y,z),r)

    # A cortical microtubule guides the synthases from below the membrane.
    p.molecule('Tubulin',ICE,'1TUB',(0,-900,0),False)
    p.models['1TUB'][3].clear()
    dimer=np.array([r[:3] for r in p.models['1TUB'][2]])
    axes3=np.linalg.svd(dimer-dimer.mean(0),full_matrices=False)[2]
    from scipy.spatial.transform import Rotation
    for i in range(13):
        a=2*pi*i/13
        out=np.array([0,cos(a),sin(a)])
        frame=np.stack([[1,0,0],out,np.cross([1,0,0],out)],axis=1)@axes3*1.
        if np.linalg.det(frame)<0:
            axes4=axes3*np.array([[1],[1],[-1]])
            frame=np.stack([[1,0,0],out,np.cross([1,0,0],out)],axis=1)@axes4
        q=Rotation.from_matrix(frame).as_quat()
        for x in np.arange(-262+i*12/13,262,8.1):
            p.models['1TUB'][3].append((x,track[0]+10.6*out[1],track[1]+10.6*out[2],*q))

    enzymes(p)
    p.stop('A plant cell wall',[-95,150,-20],850,'Two leaf cells share this wall. Each builds its own side from crossed layers of cellulose, and a pectin-rich middle lamella joins them. At the left, narrow channels connect the two cells.')
    p.views[-1]['aspect'] = 1.32
    p.views[-1].update(cut=True,plane=35)
    p.stop('Six-lobed rosette',[-10,1,0],109,'Each lobe uses the poplar synthase trimer from PDB 6WLB. The six-lobed arrangement is illustrative. A microtubule runs alongside and guides the path of the rosettes.')
    p.views[-1].update(pitch=-1.48, yaw=.3,focus=21)
    p.stop('A woven composite',[40,44,-8],150,'Follow the 18 bright chains from a rosette as they gather into one fiber and join the newest layer of the wall. Blue hemicellulose ties fibers together. Green pectin fills the spaces, most densely beside the membrane.',15)
    p.views[-1].update(pitch=.10,yaw=-.12)
    p.stop('From fiber to fuel',[FIBER[0]+3,FIBER[1]+3.6,FIBER[2]],47,
           'Fungal enzymes share one cellulose crystal. Coral Cel7A pulls a chain into its tunnel, orange Cel5A cuts chains in the middle and pink beta-glucosidase splits the released pairs into glucose for fermentation. Structures come from PDB 4C4C, 3QR3 and 3ZYZ. Their poses are illustrative.',FIBER[2]+9)
    p.views[-1].update(pitch=.17,yaw=-.10,focus=20)

    # The molecular wall is at y=0, on the upper face of this cutaway.
    CENTER,CELL=np.array([0,-8100,0.]),np.array([14700,8100,8200.])
    def box(x,y,z):
        q=np.array([x,y,z])
        return q/np.linalg.norm(q,ord=8)*CELL+CENTER
    def face(x,y,z):
        x,y,z = box(x,y,z)
        if y>-400 and abs(x)<1700 and abs(z)<1600:
            return None
        return x,y,z
    # Subdivide the upper wall toward the molecular tile. The same world
    # coordinates are used at every zoom, including an oblique approach.
    for j in range(78000):
        u = 1-(2*j+1)/78000
        a = j*2.39996323
        v = sqrt(1-u*u)
        q = face(u,v*cos(a),v*sin(a))
        if q is not None:
            p.bead('Cell wall','b4b869',q,205)
    for extent,depth,step,hole,hz in [(1750,1650,82,850,345),(890,370,23,-1,196)]:
        for x in range(-extent,extent+1,step):
            for z in range(-depth,1,step):
                if abs(x)<hole and abs(z)<hz: continue
                for y in range(22,int(TOP)-14,step if step<80 else 66):
                    if -905<x<570 and z>-200: continue
                    q = p.rng.uniform(-.35,.35,3)*step + [x,y,z]
                    q[1]=np.clip(q[1],step*.6,TOP-step*.6)
                    p.bead('Cell wall','b4b869',q,step*p.rng.uniform(.51,.81))

    # Organelles sit in a thin layer of cytoplasm pressed against the wall.
    # Chloroplast positions, sizes and tilts vary, as in tomograms of leaf
    # mesophyll. Each is (center, half axes, stacking axis of the grana).
    plastids=[([0,-1390,0],[2250,838,1900],0),
              ([-5650,-1500,650],[1850,905,1700],0), ([5340,-1330,-620],[2080,770,1700],0),
              ([10080,-1790,420],[1560,980,1650],0), ([-9650,-1640,-3300],[1700,850,1500],0),
              ([2700,-1430,-4700],[1900,850,1500],0),
              ([-8250,-14790,-320],[1880,800,1650],0), ([-2380,-14600,880],[2230,930,1800],0),
              ([3310,-14850,-720],[1720,750,1500],0), ([8980,-14570,380],[2160,960,1850],0),
              ([13230,-8420,-150],[880,2180,1750],1), ([13120,-4150,-3500],[850,1700,1500],1),
              ([-5500,-5150,-6800],[2000,1900,810],2), ([1230,-9900,-6850],[2200,2000,840],2),
              ([8150,-5500,-6780],[1900,1750,790],2), ([-2600,-7000,6800],[2050,1900,830],2),
              ([5230,-10700,6850],[2200,1850,800],2), ([10400,-5900,6700],[1700,1900,820],2)]
    secretory_system(p,[-12420,-4470,60],[-12420,-12330,0])
    nucleus,span=[-12650,-8100,0],[1600,2900,2700]
    chromatin_domains(p,nucleus,np.array(span)-213,[-200,0,-430],934,61,7800,'9775b8',450)
    p.shell('Nucleus',PLUM,nucleus,span,213,2100)
    p.shell('Nucleolus','ea89b8',[nucleus[0]-200,-8100,-430],[820]*3,114,340)
    mitochondria=[([-3000,-900,-60],[430,590,370]), ([7930,-1050,-900],[290,560,330]),
                  ([2760,-820,1500],[340,480,560]), ([-5420,-15240,170],[560,310,370]),
                  ([520,-15060,-2900],[590,330,380]), ([5930,-15330,-150],[560,300,370]),
                  ([13560,-11720,120],[350,610,370]), ([13480,-5150,900],[360,520,370]),
                  ([-12900,-13620,-260],[560,350,380]), ([-13350,-2900,250],[370,600,350]),
                  ([-1800,-5900,-7440],[590,380,300]), ([5150,-8150,-7430],[560,400,310]),
                  ([900,-4600,7400],[590,360,300])]
    for center,axes in mitochondria:
        cut=abs(center[2])<axes[2]+45
        x,y,z=center
        p.shell('Mitochondria',CORAL,center,axes,45,1150 if cut else 800)
        # Folds run along x, as the close-up draws them.
        fold,rise=(12,18) if cut else (30,34)
        for j in range(-4,5):
            for h in np.arange(-axes[1]*.72,axes[1]*.72,fold):
                for u in np.arange(-axes[2]*.58,axes[2]*.58,rise):
                    X=j*axes[0]*.174+axes[0]*.05*sin(h/63)
                    if (X/axes[0])**2+(h/axes[1])**2+(u/axes[2])**2<.74:
                        p.bead('Cristae','e89b69',(x+X,y+h,z+u),12 if cut else 21)

    # Keep stacked thylakoids, vary their centers, widths, counts and tilt.
    # Export the same surfaces for the runtime membrane and exclusion tests.
    # Stacking distances measured in intact spinach chloroplasts by cryo-electron tomography
    # (Wietrzynski et al. 2025): membrane 5.1, lumen 10.8 and stromal gap 3.2 nm. One thylakoid
    # therefore repeats every 24.3 nm, with membrane centers 7.95 nm either side of its middle.
    HALF,REPEAT = 7.95,24.3
    p.grana=[]
    p.grana_spacing=[HALF,REPEAT]
    p.starch=[]
    rng=np.random.default_rng(4802)
    # Work in a frame whose y axis is the stacking axis, then turn it.
    turn=[lambda q:q, lambda q:np.array([q[1],q[0],q[2]]), lambda q:np.array([q[0],q[2],q[1]])]
    for number,(center,axes,axis) in enumerate(plastids):
        center,T=np.array(center,float),turn[axis]
        near=number==0
        cut=abs(center[2])<1000
        host=float(center[0])
        p.shell('Chloroplast','56b997',center,axes,83,2500 if near else 1900 if cut else 1300)
        L=T(np.array(axes,float))
        starch=[]
        if not near and rng.random()<.8:
            for k in range(int(rng.integers(1,3))):
                size=np.array([rng.uniform(330,560),rng.uniform(170,250),rng.uniform(260,400)])
                c=np.array([rng.uniform(-.42,.42)*L[0],rng.uniform(-.18,.18)*L[1],rng.uniform(-.2,.2)*L[2]-T(center)[2]*(.55 if cut and axis<2 else 0)])
                if any(np.all(abs(c-d)<size+e+90) for d,e in starch): continue
                if np.linalg.norm((abs(c)+size)/(L-120))>1.15: continue
                starch.append((c,size))
                p.starch.append([*(center+T(c)).tolist(),*T(size).tolist()])
                for j in range(420 if cut else 160):
                    u=1-(2*j+1)/(420 if cut else 160); a=j*2.39996323; v=sqrt(1-u*u)
                    p.bead('Starch grain','ece6d2',center+T(c+(size-34)*[u,v*cos(a),v*sin(a)]),34 if cut else 54)
        placed=[]
        goal=38 if near else 17
        for _ in range(14000):
            if len(placed)==goal: break
            q=rng.uniform(-1,1,3)
            if np.linalg.norm(q)>.98: continue
            count=int(rng.integers(6,19))
            width=rng.uniform(165,255)
            tilt=rng.uniform(-.24,.24)
            c=q*L
            reach=np.array([width+20,count*REPEAT/2+tilt*tilt*400+18,205])
            if np.linalg.norm((np.abs(c)+reach*.8)/(L-[130,130,130]))>1: continue
            # Room for the Rubisco close-up, and stacks across the cut plane in the near one.
            if near and np.all(np.abs(c-[0,0,-30])<reach+[250,175,150]): continue
            if near and len(placed)<19 and abs(c[2])>95: continue
            if cut and not near and axis<2 and len(placed)<9 and abs(c[2]+center[2]-60)>120: continue
            if any(np.all(np.abs(c-d)<reach+e+30) for d,e in starch): continue
            if any(np.all(np.abs(c-d)<reach+e+[38,30,34]) for d,e,*_ in placed): continue
            placed.append((c,reach,count,width,tilt))
        spread,bead=(18.5,11.2) if near else (38,20) if cut else (66,35)
        for c,_,count,width,tilt in placed:
            for i in range(count):
                k=i-(count-1)/2
                a,b,d=c[0]+rng.uniform(-9,9),c[1]+REPEAT*k,c[2]+rng.uniform(-9,9)
                w=width+rng.uniform(-9,9)
                p.grana.append([host,*(center+T(np.array([a,b,d]))).tolist(),w,tilt,axis])
                if not near and i%(2 if cut else 3): continue
                n=int(pi*w*183/spread**2)
                for j in range(n):
                    rho=sqrt((j+.5)/n); t=j*2.39996323
                    X,Z=a+w*rho*cos(t),d+183*rho*sin(t)
                    p.bead('Grana','a4cf64',center+T(np.array([X,b+tilt*(X-a),Z])),bead)
        # Unstacked membranes run from the edge of one stack to its nearest neighbors.
        linked=set()
        for i,(c,_,_,w,t) in enumerate(placed):
            order=sorted((j for j in range(len(placed)) if j!=i),key=lambda j:np.linalg.norm(placed[j][0]-c))
            for j in order[:2]:
                if (min(i,j),max(i,j)) in linked: continue
                linked.add((min(i,j),max(i,j)))
                e,_,_,v,r=placed[j]
                way=np.sign(e[0]-c[0]) or 1
                start=np.array([c[0]+way*.95*w,c[1]+way*.95*w*t,c[2]])
                end=np.array([e[0]-way*.95*v,e[1]-way*.95*v*r,e[2]])
                bend=rng.uniform(-34,34)
                for u in np.linspace(0,1,2+int(np.linalg.norm(end-start)/(14 if near else 30 if cut else 56))):
                    q=start*(1-u)+end*u+sin(pi*u)*np.array([0,bend,0])
                    if near and np.linalg.norm((q-[0,0,-30])/[255,235,150])<1: continue
                    if any(np.linalg.norm((q-d)/(e2+30))<1 for d,e2 in starch): continue
                    for s in range(-2,3) if near or cut else (0,):
                        p.bead('Stroma lamellae','a4cf64',center+T(q+[0,0,s*17]),10.8 if near else 17 if cut else 34)
        for _ in range(1300 if near else 420):
            q = p.rng.uniform(-1,1,3)
            if np.linalg.norm(q)>.93: continue
            q=q*L
            if any(np.all(np.abs(q-d)<e+30) for d,e,*_ in placed): continue
            if any(np.linalg.norm((q-d)/(e+60))<1 for d,e in starch): continue
            p.bead('Chloroplast stroma','6caa96',center+T(q),59)

    peroxisomes(p,plastids,CENTER,CELL)
    # The vacuole fills whatever the organelles leave free.
    drape=dict(cell=[CENTER.tolist(),CELL.tolist(),8],margin=560.,gap=230.,soft=120.)
    p.layers.setdefault(('Cell sap','5faacc'),[])
    others=vacuole_neighbors(p.bodies)
    def sap_depth(q):
        return vacuole_depth(np.atleast_2d(q),drape,others)
    p.vacuole_depth=sap_depth
    half=np.array([14100,7500,7600.])
    p.bodies.append(dict(name='Vacuole',center=CENTER.tolist(),half=half.tolist(),box=False,drape=drape))
    step=265.
    grid=np.stack(np.meshgrid(*[np.arange(-h,h+step,step) for h in half],indexing='ij'),-1).reshape(-1,3)+CENTER
    grid+=np.random.default_rng(5).uniform(-.42,.42,grid.shape)*step
    d,n=sap_depth(grid)
    seeds,normals=grid[abs(d)<step*.62],None
    for _ in range(9):
        d,n=sap_depth(seeds)
        seeds=seeds+n*np.clip(d,-150,150)[:,None]
    # Points between an organelle and the wall have no membrane to land on.
    seeds=seeds[abs(sap_depth(seeds)[0])<1]
    # Thin the projected points to an even cover.
    order=np.random.default_rng(12).permutation(len(seeds))
    tree=cKDTree(seeds)
    alive=np.ones(len(seeds),bool)
    skin=[]
    for i in order:
        if not alive[i]: continue
        skin.append(i)
        alive[tree.query_ball_point(seeds[i],step*.66)]=False
    for q in seeds[skin]:
        p.bead('Vacuole','519dad',q,155)
    q=rng.uniform(CENTER-half,CENTER+half,(30000,3))
    q=q[sap_depth(q)[0]>330]
    for point in q:
        p.bead('Cell sap','5faacc' if rng.random()<.85 else '9addd9',point,rng.uniform(34,91))
    print('  vacuole skin',len(skin),'share of cell',round(len(q)/30000*np.prod(half*2)/(np.prod(CELL*2)*.93),2))
    # Destination on a flat part of the vacuole membrane, on the cut plane.
    lo,hi=-8000.,-300.
    for _ in range(50):
        mid=(lo+hi)/2
        lo,hi=(mid,hi) if sap_depth([420.,mid,0])[0][0]>0 else (lo,mid)
    p.bodies[-1]['landmark']=[420.,lo,0.]
    for x,y,z in p.rng.uniform([-14300,-15900,-7900],[14300,-120,7900],(64000,3)):
        if np.linalg.norm([x/14500,(y+8100)/7900,z/8000],ord=8)<.99 and not (abs(x)<1750 and y>-200):
            p.bead('Cytoplasm','638da3',(x,y,z),96)

    # Keep the central Rubisco distinct, with a graded density of neighbors.
    p.molecule('Rubisco','a5da79','1RCX',[0,-1390,0])
    for pos in p.scatter([0,-1390,-30],[245,224,143],15,
                         lambda x,y,z:x*x+(y+1390)**2+z*z>16**2 and
                         (x/245)**2+((y+1390)/224)**2+((z+30)/143)**2<1):
        p.molecule('Rubisco','a5da79','1RCX',pos)
    p.doorways=dict(top=TOP,pores=[list(map(float,d)) for d in doors],radius=PORE,flare=FLARE,tube=TUBE,
                    clear=[[-910,-250],[640,40]])
    p.blockers = [(*point[:3],12) for point in p.models['6WLB'][3]]
    p.blockers += [(x,*track,13.5) for x in np.arange(-262,263,6)]
    p.volume = ([-201,-135,-75],[201,-7,74],lambda x,y,z,r:(x+10)**2+z*z >= (25+r)**2)
    p.stop('A living plant cell',[0,-8100,0],43000,'A water-filled vacuole takes up most of this leaf cell. It presses the green chloroplasts, orange mitochondria and purple nucleus into a thin layer of cytoplasm along the wall. The neighbors share those walls.',100)
    p.views[-1].update(aspect=1.38,yaw=.06,pitch=.04)
    p.stop('A chloroplast in section',[0,-1390,0],4900,'The green stacks are grana. Each layer is a flat sac that repeats every 24 nm, the spacing seen by electron tomography of spinach. The fluid around them contains the carbon-fixing enzyme Rubisco.',0)
    p.views[-1].update(aspect=1.51,plane=128,yaw=.025,pitch=.05)
    p.stop('Fixing carbon',[0,-1390,0],65,'Each green particle is a model of spinach Rubisco from PDB 1RCX. Plants use carbon fixed by this enzyme to build sugars, including the building blocks of cellulose.',6)
    p.stop('Where the wall begins',[0,60,0],1900,'The flat turquoise membrane separates the blue cytoplasm from the wall above. On the far side of the wall, the neighboring cell begins with its own membrane.',40)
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
