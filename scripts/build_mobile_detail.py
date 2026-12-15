"""Pack the lung's existing molecular detail without the subdivided illustration shells."""
import json
from pathlib import Path

LUNG = Path(__file__).resolve().parents[1] / 'viewer/lung'
STRIDE = 5 * 4  # xyz, radius, flag (little-endian float32)


def pack_mobile(scene, full):
    """Keep the original residue ranges byte-for-byte for every non-schematic type."""
    compact = bytearray()
    for t in scene['types']:
        lod = t.get('lod', {})
        lod.pop('mobile_residue', None)
        if 'residue' not in lod or t.get('structure', {}).get('source') == 'Schematic':
            continue
        start, count = lod['residue']
        if min(start, count) < 0 or (start + count) * STRIDE > len(full):
            raise ValueError(f"Invalid residue range for {t['name']}")
        lod['mobile_residue'] = [len(compact) // STRIDE, count]
        compact.extend(full[start * STRIDE:(start + count) * STRIDE])
    scene['lods'] = [l for l in scene['lods'] if l['name'] != 'mobile_residue']
    scene['lods'].append(dict(name='mobile_residue', file='shapes_mobile.bin',
                              count=len(compact) // STRIDE))
    return compact


if __name__ == '__main__':
    path = LUNG / 'scene.json'
    scene = json.loads(path.read_text())
    compact = pack_mobile(scene, (LUNG / 'shapes_residue.bin').read_bytes())
    (LUNG / 'shapes_mobile.bin').write_bytes(compact)
    path.write_text(json.dumps(scene, indent=2) + '\n')
