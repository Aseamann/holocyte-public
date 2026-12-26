"""Refresh the two tissue reference panels from cached PaxDb and UniProt tables."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from holocyte.pack_cytosol import ROOT, CachedClient, human, paxdb

def panel(client, tissue, identifiers):
    table,header=paxdb.fetch_dataset(client,9606,'9606-'+tissue+'-integrated.txt')
    proteins={}
    for accession,sids in identifiers.items():
        hits=[sid for sid in sids if sid in table and table[sid]['ppm']>0]
        if len(hits)==1:
            sid=hits[0]
            proteins[accession]=dict(string=sid,ppm=table[sid]['ppm'])
    return dict(tissue=header['name'],url=header['url'],proteins=proteins)

if __name__=='__main__':
    client=CachedClient(ROOT/'data/cache',offline=True)
    ids={t['uniprot'] for t in json.loads((ROOT/'data/build/human_tcell/scene/scene.json').read_text())['types']
         if t.get('uniprot') and t['compartment'] in ('er_membrane','er_lumen','golgi','mito_matrix',
          'mito_outer_membrane','mito_inner_membrane','plasma_membrane','nucleus','lysosome')}
    ids|={'P05023','P05026','P54710'}      # sodium pump: alpha 1, beta 1 and gamma chains
    data=client.get_text('https://rest.uniprot.org/uniprotkb/stream',params={
        'query':'organism_id:9606 AND reviewed:true','format':'tsv','fields':human.UNIPROT_FIELDS})
    rows=data.splitlines()
    ids_by_acc={}
    columns=rows[0].split('\t')
    for row in rows[1:]:
        if row.split('\t')[0] not in ids:
            continue
        record=human.parse_row(dict(zip(columns,row.split('\t'))))
        ids_by_acc[row.split('\t')[0]]=record['string']
    result={k:panel(client,t,ids_by_acc) for k,t in [('neuron','CEREBRAL_CORTEX'),('lung','LUNG')]}
    assert all(x['proteins'] for x in result.values())
    (ROOT/'config/host_abundance.json').write_text(json.dumps(result,indent=2,sort_keys=True)+'\n')
