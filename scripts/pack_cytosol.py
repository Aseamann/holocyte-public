"""Refresh or fetch locked cytosol panels."""
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from holocyte.pack_cytosol import LOCK, ROOT, SOURCE, profile
from holocyte.http import CachedClient


if __name__=='__main__' and '--refresh' in sys.argv:
    LOCK.mkdir(exist_ok=True)
    for key in SOURCE:
        data=profile(key)
        print(key,data['eligible'],data['coverage'],Counter(r['structure']['source'] for r in data['proteins']))
        (LOCK/f'{key}.json').write_text(json.dumps(data,indent=1,ensure_ascii=False)+'\n')

if __name__=='__main__' and '--fetch' in sys.argv:
    # Restore the exact input files used for the checked-in panels.
    client=CachedClient(ROOT/'data/cache')
    for key in SOURCE:
        data=json.loads((LOCK/f'{key}.json').read_text())
        for st in [data['pair']]+[p['structure'] for p in data['proteins']]:
            if st and 'url' in st:
                client.get_bytes(st['url'])
