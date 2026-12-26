"""Normalize authored scene metadata using the same local UniProt cache as the pipeline.

Run .venv/bin/python scripts/refine_scenes.py [cell ...] to repack existing assets.
The original scene builders run both steps before writing scene.json.
"""
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
import json
import re
import sys
import tomllib


ROOT = Path(__file__).resolve().parents[1]
from holocyte import human
from holocyte.sources import paxdb
from holocyte.http import CachedClient

CELLS = ('lung', 'neuron', 'plant', 'ecoli')
TAXON = dict(lung=9606, neuron=9606, plant=3702, ecoli=83333)
CACHE = CachedClient(ROOT/'data/cache', offline=True)
# Use the human vocabulary for shared compartments. Extend only for anatomy
# absent from that reference, keeping protein names out of compartment IDs.
SPECIAL = {
    'chromatin': ('Chromatin','cc8ac6'), 'cell_wall': ('Cell wall','dbbb71'),
    'viral_envelope': ('Viral envelope','e06940'), 'viral_interior': ('Viral interior','b291dc'),
    'ergic': ('ER–Golgi intermediate compartment','59bbae'),
    'vesicle': ('Vesicles','efa156'), 'synaptic_cleft': ('Synaptic cleft','e0cc5d'),
    'vacuole': ('Vacuole','6cc0e8'), 'tonoplast': ('Vacuolar membrane','528db8'),
    'chloroplast_envelope': ('Chloroplast envelope','70bfa9'),
    'stroma': ('Chloroplast stroma','98d77a'), 'thylakoid': ('Thylakoid membrane','3c915b'),
    'thylakoid_lumen': ('Thylakoid lumen','b6d45e'),
    'outer_membrane': ('Outer membrane','5c9cea'), 'inner_membrane': ('Inner membrane','e6ab62'),
    'periplasm': ('Periplasm','85b7a7'), 'nucleoid': ('Nucleoid','ae8bda'),
    'flagellum': ('Flagellum','7bc7c4'),
    'cytoskeleton': ('Cytoskeleton','ffd66b'), 'peroxisome': ('Peroxisome','9edb66'),
}
ROLES = dict(er='er_membrane', roughER='er_membrane', erFluid='er_lumen',
             golgi='golgi', golgiFluid='golgi', matrix='mito_matrix',
             mito='mito_outer_membrane', innerMito='mito_inner_membrane',
             nuclear='nucleus', surface='plasma_membrane', sap='vacuole', perox='peroxisome', peroxFluid='peroxisome',
             tonoplast='tonoplast', lumen='thylakoid_lumen', stroma='stroma',
             chlOuter='chloroplast_envelope', chlInner='chloroplast_envelope',
             chlBridge='chloroplast_envelope', thylakoid='thylakoid', wallFiber='cell_wall',
             mesh='cell_wall', inner='inner_membrane', efflux='inner_membrane', thylakoidEnd='thylakoid', outer='outer_membrane', periplasm='periplasm')
GROUPS = {
    'cytosol': 'Cytoplasm|Neighbor cytoplasm|Surface cytoplasm|Cytosol proteins|Infection illustration|Bouton cytoplasm|Spine cytoplasm|Soma cytoplasm|Axoplasm|Dendrite cytoplasm|70S ribosome|Green fluorescent protein|Messenger RNA|Nascent chain',
    'plasma_membrane': 'NMDA receptor|N-type calcium channel|Apical surface|AMPA receptor|Plasma membrane|Doorway membrane|Neighbor membrane|Sending terminal|Receiving spine|Sending neuron|Receiving neuron|Axon|Dendrite|Cellulose synthase',
    'cortex': 'PSD-95|CaMKII holoenzyme|Actin network|Active zone|Postsynaptic density|Vesicle connectors|Vesicle tethers',
    'vesicle': 'Synaptobrevin-2|Synaptotagmin-1|Synaptophysin|Vesicular glutamate transporter 1|SV2A|Vesicle V-ATPase|Synaptic vesicles|Transport vesicles|Transport vesicle lining|Vesicle lining',
    'cytoskeleton': 'Tubulin|Microtubules|Microtubule|Neurofilaments|Neurofilament|Motor proteins|MreB skeleton|MreB double filament|Division ring|FtsZ filament',
    'peroxisome': 'Peroxisomes|Peroxisome matrix|Catalase|Catalase crystal',
    'coated_vesicle': 'Clathrin triskelion',
    'synaptic_cleft': 'Cleft bridges|Glutamate',
    'er_membrane': 'ER-bound ribosomes|Endoplasmic reticulum|Cortical ER|Desmotubule',
    'golgi': 'Golgi apparatus', 'ergic': 'ERGIC',
    'mito_outer_membrane': 'Mitochondria', 'mito_inner_membrane': 'Cristae',
    'nucleus': 'Sending neuron nucleus|Receiving neuron nucleus|Nucleus|Nucleolus',
    'chromatin': 'Chromatin|Nucleosome',
    'cell_wall': 'Cell wall|Cellulose|Exposed cellulose|Cellulose crystal|Pectin|Callose|Hemicellulose|Wall microfibrils|Flexible linker|Linker sugars|Chain in the tunnel|Cel5A catalytic domain|Cel7A catalytic domain|Beta-glucosidase Cel3A|Cellulose-binding module · CBM1|Released sugars|Glucose',
    'chloroplast_envelope': 'Chloroplast', 'stroma': 'Chloroplast stroma|Rubisco|Starch grain',
    'thylakoid': 'Grana|Stroma lamellae', 'tonoplast': 'Vacuole', 'vacuole': 'Cell sap',
    'outer_membrane': 'Outer membrane', 'inner_membrane': 'Inner membrane|Flagellar motor',
    'flagellum': 'Flagella|Filament ridges|Flagellin core',
    'nucleoid': 'Chromosome|HU heterodimer|Plasmid|Plasmid insert',
}
# Plant enzymes whose structures come from a crop, not from the measured species: taxon and accession.
OTHER_SPECIES = {'1GOX': (3562,'P05414'), '1SMK': (3654,'P19446')}
GROUP = {label:cp for cp,labels in GROUPS.items() for label in labels.split('|')}


@lru_cache(None)
def reference():
    return json.loads((ROOT/'data/build/human_tcell/scene/scene.json').read_text())


@lru_cache(None)
def accessions():
    by_model = defaultdict(set)
    for t in reference()['types']:
        if t.get('uniprot'):
            by_model[t['structure'].get('id')].add(t['uniprot'])
    return {m:next(iter(ids)) for m,ids in by_model.items() if m and len(ids)==1}


@lru_cache(None)
def uniprot(tax):
    text=CACHE.get_text('https://rest.uniprot.org/uniprotkb/stream',params={
        'query':f'organism_id:{tax} AND reviewed:true','format':'tsv','fields':human.UNIPROT_FIELDS})
    lines=iter(text.splitlines())
    fields=next(lines).split('\t')
    records={}
    for line in lines:
        p=human.parse_row(dict(zip(fields,line.split('\t'))))
        records[p['accession']]={k:p[k] for k in ('locations','mass_da','string','pdb_ids','length')}
        records[p['accession']]['distribution']=human.compartment_distribution(p,None)[0] if p['locations'] else {}
        records[p['accession']]['tm']=bool(p['transmembrane'])
    return records


def placement(t):
    g=t['display_group']
    if t.get('localRole'):
        return ROLES[t['localRole']]
    if g in human.REGION_COMPARTMENTS or g in ('chromatin','lamina') or t.get('template')=='cytoskeleton':
        return g
    if g=='Binding complex':
        return 'plasma_membrane' if t['name'].startswith('ACE2') else 'viral_envelope'
    if g in ('Virus','Membrane fusion'):
        if t['name'] in ('Genomic RNA','Nucleoprotein clusters'):
            return 'viral_interior'
        if t['name']=='Released viral RNA':
            return 'cytosol'
        return 'viral_envelope'
    if g=='ERGIC' and 'vesicle' in t['name'].lower():
        return 'vesicle'
    return GROUP[g]


def locate(key,t):
    group=t.setdefault('display_group',t['compartment'])
    cp=placement(t)
    model=t['structure'].get('id','')
    match=re.fullmatch(r'AF-([A-Z0-9]+)-F[0-9]+',model)
    acc=t.get('uniprot') or (match[1] if match else accessions().get(model))
    source=9606 if key=='plant' and t.get('localRole') in (
        'matrix','mito','innerMito','er','erFluid','nuclear','golgi','golgiFluid','perox','peroxFluid') else TAXON[key]
    if model in OTHER_SPECIES:
        source,acc=OTHER_SPECIES[model]
    if cp.startswith('viral_'):
        acc=None
        t.pop('uniprot',None)
        t.pop('source_taxid',None)
    elif not acc and t['structure']['source']=='PDB' and not t.get('components'):
        acc='Q9BYF1' if model=='6M17' and t['name'].startswith('ACE2') else pdb_accessions(source).get(model)
    locations=[]
    if acc:
        t.update(uniprot=acc,source_taxid=source)
        record=uniprot(source).get(acc)
        if record:
            locations=[human.location_to_compartment(text,record['tm']) for text in record['locations']]
    # This is a placement in a specific geometry. Do not move a protein
    # into a different organelle because another isoform also occurs there.
    if cp in locations:
        method=f'UniProt {acc} mapped to {cp}'
    else:
        reason='no unique accession' if not acc else 'no matching UniProt location'
        method=f'Curated from {group} ({t.get("localRole",cp)}), {reason}'
    t['compartment']=cp
    t.setdefault('provenance',{})['localization']=method


DATASETS = dict(lung=(9606,'LUNG'), neuron=(9606,'CEREBRAL_CORTEX'),
                plant=(3702,'LEAF'), ecoli=(511145,'WHOLE_ORGANISM'))


@lru_cache(None)
def pdb_accessions(taxon):
    ids=defaultdict(set)
    for acc,record in uniprot(taxon).items():
        for model in record['pdb_ids']:
            ids[model].add(acc)
    return {p:next(iter(a)) for p,a in ids.items() if len(a)==1}


def machine_ppm(key,t,table):
    """Assemblies per million protein chains, on the same rule as holocyte/assemblies.py."""
    if key=='plant':  # human stand-ins have no Arabidopsis measurement
        return None
    found=[]
    for part in t['components']:
        record=uniprot(TAXON[key]).get(part['accession'])
        sid=record and next((x for x in record['string'] if x in table and table[x]['ppm']>0),None)
        if sid:
            found.append(table[sid]['ppm']/part['n'])
    if not found:
        return None
    share=len(found)/len(t['components'])
    value=sorted(found)[len(found)//2]*(min(1,share) if len(t['components'])>=10 else 1)
    return round(value,3),len(found),len(t['components'])


def measure(key,j):
    tax,tissue=DATASETS[key]
    dataset=f'{tax}-{tissue}-integrated.txt'
    table,_=paxdb.fetch_dataset(CACHE,tax,dataset)
    url=f'{paxdb.BASE}/{tax}/{dataset}'
    if url not in j['sources']:
        j['sources'].append(url)
    config=ROOT/f'config/{key}.toml'
    cfg=tomllib.loads(config.read_text()) if config.exists() else {}
    fallback={item['pdb']:item for item in cfg.get('proteins',[])}
    for t in j['types']:
        t.pop('abundance',None)
        prov=t['provenance']
        st=t['structure']
        acc=t.get('uniprot')
        record=uniprot(TAXON[key]).get(acc)
        if prov.get('placement')=='Illustrative, no abundance estimate':
            prov['placement']='Authored instance or template'
        if st['source'] in ('Schematic','none','procedural'):
            reason='No protein measurement assigned to this drawing or unresolved model'
        elif st.get('id') in fallback:
            item=fallback[st['id']]
            t['abundance']=dict(ppm=None,ppm_in_compartment=None,copies_per_cell=None,
                copies_per_cell_range=[item['copies'],item['upper']],source=item['source'],
                confidence=item['confidence'],method='Published reference range only',note=item['note'])
            reason=item['note']
        elif t.get('machine') and t.get('source_taxid',TAXON[key])==TAXON[key] and machine_ppm(key,t,table):
            ppm,seen,total=machine_ppm(key,t,table)
            t['abundance']=dict(ppm=ppm,ppm_in_compartment=ppm,copies_per_cell=None,source=f'PaxDb {dataset}',
                string='assembly:'+t['machine'],confidence=0.6,
                method='Median subunit abundance divided by chains per assembly')
            t.setdefault('massDa',(t['lod']['residue'][1] if 'lod' in t else 1000)*110.)
            reason=f'PaxDb {dataset}, median of {seen} of {total} subunits. Population average, not a local measurement.'
        elif len(t.get('components',[]))>1:
            reason='Individual subunits measured. Bound fraction unknown.'
        elif t['compartment'].startswith('viral_'):
            reason='Outside host proteome'
        elif not acc:
            reason='No single reviewed host accession for this structure'
        elif t.get('source_taxid')!=TAXON[key]:
            reason='Cross-species structural proxy'
        elif not record:
            reason='Missing reviewed host record'
        else:
            sid=next((x for x in record['string'] if x in table and table[x]['ppm']>0),None)
            if not sid:
                reason='No positive PaxDb match via reviewed UniProt and STRING'
            else:
                ppm=table[sid]['ppm']
                frac=record['distribution'].get(t['compartment'])
                # An authored location outside the human vocabulary carries no
                # inferred fractional localization. Never infer complex occupancy.
                t['abundance']=dict(ppm=ppm,ppm_in_compartment=round(ppm*frac,3) if frac else None,
                    copies_per_cell=None,source=f'PaxDb {dataset}',string=sid,
                    method='Relative subunit abundance via UniProt and STRING. '+(
                        'Weighted by UniProt localization.' if frac else 'Compartment share unknown.'),
                    confidence=0.6)
                t['residues_per_chain']=record['length']
                t.setdefault('massDa',record['mass_da']*(st.get('oligomer') or 1))
                reason=f'PaxDb {dataset}, {sid}. Population average, not a local measurement.'
        prov['abundance']=reason
    ts=j['types']
    measured=sum(bool(t.get('abundance',{}).get('ppm')) for t in ts)
    structured=sum(t['structure']['source'].startswith(('AlphaFold DB','PDB')) for t in ts)
    stats=dict(types=len(ts),structured=structured,measured=measured,
               structure_fraction=round(structured/len(ts),5),abundance_fraction=round(measured/len(ts),5))
    j.setdefault('fidelity',{})['coverage']=stats
    print(f"  {dataset}: {measured}/{len(ts)} ({measured/len(ts):.1%}) with measured abundance, "
          f"{structured}/{len(ts)} ({structured/len(ts):.1%}) with structures")


# These statements describe what the builder actually uses. A PDB entry
# identifies a model, never the frequency or pose of an illustrated object.
DESCRIPTIONS={
    'lung': (
        'A model of an airway cell combines lung protein measurements with a drawn infection sequence.',
        'Human cytosol, nuclear proteins and membrane samples use relative levels in whole lung.',
        'Receptor pairs, particles, RNA paths, fusion and budding are staged. The cell outline and surface projections are drawn.',
        '6M17'),
    'neuron': (
        'A pair of neurons shows how a signal crosses a synapse, with protein levels estimated from cerebral cortex.',
        'The cytosol and selected organelle and membrane samples use a mixture of cell types from cerebral cortex.',
        'Branches, synapse geometry, vesicles and receptor positions are representative. They do not reconstruct one specimen.',
        '3KG2'),
    'plant': (
        'This model combines leaf measurements with examples of plant structures from several species.',
        'Arabidopsis leaf data sets soluble protein shares. Two matching membrane models set the density of surface sites.',
        'The four surface examples share those sites in an illustrative mix. Human models stand in for several organelles. Organelle positions, wall fibers, channels to the next cell and cell sap are schematic.',
        '6WLB'),
    'ecoli': (
        'Zoom through an illustrated bacterial envelope into a local sample of K-12 cytosol.',
        'The local soluble sample uses relative levels in E. coli K-12.',
        'The envelope, flagella, DNA paths and ribosome positions are drawn. Local samples do not estimate whole-cell copy numbers.',
        '2OMF')
}


def basis(key,t):
    cp=t['compartment']
    if t['structure']['source']=='none':
        return 'Unresolved protein represented by the original human reference placeholder.'
    if t['structure']['source']=='procedural':
        return t['structure']['id']
    if key=='lung':
        if cp=='viral_envelope':
            return 'Schematic surface fitted to the illustrated envelope and anchored to the spike models.'
        if cp in ('ergic','vesicle'):
            return 'Drawn around the secretory membrane and transport vesicles in the Golgi region.'
        if cp=='viral_interior':
            return 'Sampled chains and clusters inside the spherical cutaway. Their positions are unknown.'
        if cp=='cytosol':
            return 'Illustrative chain path relative to the entry site or the 6QZP ribosome models.'
        return 'Drawn on the cell-facing side of the apical surface model.'
    if key=='ecoli':
        if cp=='flagellum' or 'motor' in t['name'].lower():
            return 'Procedural helix and attachment at the envelope. The 8CXM model illustrates a local segment.'
        if cp=='nucleoid':
            return 'Shortened DNA path in the bacterial capsule. The plasmid is a circular teaching example.'
        if cp=='cytosol':
            return 'Sampled cytoplasm and sketched chain paths around the 4YBB ribosomes.'
        return 'Concentric capsule surfaces and a wall mesh between the inner and outer membranes.'
    if key=='neuron':
        if cp in ('vesicle','coated_vesicle','synaptic_cleft','cortex') or t['name'] in ('Sending terminal','Receiving spine'):
            return 'Procedural synapse based on the cleft, tether and vesicle layout in the cited microscopy references.'
        if t['name'] in ('Axon','Dendrite','Sending neuron','Receiving neuron','Axoplasm','Dendrite cytoplasm'):
            return 'Branch paths between the two modeled cell bodies and their terminals.'
    if key=='plant':
        if cp=='cell_wall':
            return 'Wall layers and sketched carbohydrate chains around the 6WLB synthase and enzyme examples.'
        if cp in ('tonoplast','vacuole'):
            return 'Vacuolar shell with a sparse sample of water, ions and sugars. The spacing is illustrative.'
        if cp in ('chloroplast_envelope','stroma','thylakoid'):
            return 'Procedural chloroplast with stacked disks joined by lamellae inside the envelope.'
    return 'Procedural compartment geometry in the whole-cell layout. Shape and position are illustrative.'


def fidelity(key,j):
    summary,measured,drawn,pdb=DESCRIPTIONS[key]
    cov=j['fidelity']['coverage']
    template='scripts/build_lung.py' if key=='lung' else 'scripts/build_illustrations.py'
    for t in j['types']:
        if t['structure']['source'].startswith(('AlphaFold DB','PDB')):
            continue
        t['provenance'].update(representation='Illustration of '+t['name'],basis=basis(key,t),builder=template)
    cov['illustrative_types']=cov['types']-cov['structured']
    cov['illustrative_fraction']=round(cov['illustrative_types']/cov['types'],5)
    # Surface meshes, cilia and lipid layers have no protein ID. Count these
    # as illustrative geometry independently of the molecular denominator.
    geometry=['Cell outline and procedural lipid layers']
    if key=='lung':
        geometry.append('Apical cilia and compartment shells')
        j['context']['provenance']=dict(representation=geometry[-1],
            basis='Procedural projections on the columnar cell in viewer.js. Their spacing and length are illustrative.')
        for m in j['membranes']:
            m['provenance']=dict(representation='Illustrative lipid bilayer',
                basis='Lipid positions generated on the scene '+m['shape']+' with protein footprints removed.')
    dataset=next(s for s in j['sources'] if 'pax-db.org' in s)
    j['fidelity']=dict(level='mixed',summary=summary,
        measured=[measured],illustrative=[drawn,*geometry],
        inputs=[f'PDB {pdb}', 'AlphaFold DB', 'UniProt', 'PaxDb '+dataset.split('/')[-1],dataset,
                f'config/{key}.toml'],coverage=cov)
    j['scene_version']='1.11' if key=='lung' else '2.7'


def refine(key,j,shapes=None):
    for t in j['types']:
        locate(key,t)
    palette={c['id']:c for c in reference()['compartments']}
    for cp,(name,color) in SPECIAL.items():
        palette[cp]=dict(id=cp,name=name,color=[round(v/255,3) for v in bytes.fromhex(color)])
    if key=='plant':
        palette['peroxisome']['color']=[.94,.81,.35]      # apart from the greens of the chloroplast
    ids=sorted({t['compartment'] for t in j['types']})
    j['compartments']=[palette[cp] for cp in ids]
    print(key,len(ids),'compartments',len(j['types']),'types',flush=True)
    measure(key,j)
    from holocyte.scene_budgets import budgets
    budgets(key,j,reference(),shapes)
    fidelity(key,j)
    if key != 'lung':
        from holocyte.scene_context import attach_context
        attach_context(j,tomllib.loads((ROOT/'config'/f'{key}.toml').read_text()))


def main():
    for key in sys.argv[1:] or CELLS:
        path=ROOT/'viewer'/key/'scene.json'
        j=json.loads(path.read_text())
        refine(key,j)
        from holocyte.pack_refined import rebuild
        import numpy as np
        def read(name,stride):
            return np.fromfile(path.parent/name,'<f4').reshape(-1,stride)
        out=rebuild(key,j,path.parent,read('instances.bin',8),read('shapes.bin',5))
        if key=='lung':
            out.astype('<f4').tofile(path.parent/'instances.bin')
        path.write_text(json.dumps(j,indent=2)+'\n')
