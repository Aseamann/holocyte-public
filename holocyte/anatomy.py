"""Offline manifests and clean staging for the four authored anatomy builders."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from .pack_compartments import MODELS, filename

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT/'data/cache/anatomy'
INPUTS = {
    'neuron': ['3KG2.cif.gz', '3SOA.cif.gz', '7eu7.opm.pdb', '7miy.opm.pdb', '6wm2.opm.pdb',
               'AF-P63027.cif', 'AF-P21579.cif', 'AF-P08247.cif', 'AF-Q9P2U7.cif', 'AF-Q7L0J3.cif', 'AF-P78352.cif'],
    'plant': ['1RCX.cif.gz', '1TUB.cif.gz', '6wlb.opm.pdb', '2mwk.ref.pdb', '3qr3.ref.pdb', '4c4c.ref.pdb', '3zyz.ref.pdb'],
    'ecoli': ['8CXM.cif.gz', '4YBB.cif.gz', '1EMA.cif.gz', '2omf.opm.pdb', '2o97.ref.pdb',
              '4CZJ.cif', '1JCG.cif', '8IBN.cif'],
    'lung': ['6xr8.cif', '7a94.cif', '6m17.cif'],
}


def digest(path):
    with path.open('rb') as src:
        return hashlib.file_digest(src, 'sha256').hexdigest()


def manifest(config, assets=ASSETS):
    """Pin local coordinate files, input panels and the checked-in CD8 reference."""
    key = config['organism']['slug']
    names = INPUTS[key] + [filename(assets, row[1]).name for row in MODELS.get(key, [])]
    cd8 = Path('data/build/human_tcell/scene')
    paths = [Path('config', key+'.toml'), Path('config/human_tcell.toml'), cd8/'scene.json']
    if key != 'ecoli':
        paths.append(Path('config/host_abundance.json'))
        paths.extend(cd8/f for f in ('shapes.bin','shapes_residue.bin'))
    if key == 'lung':
        paths.extend(cd8/f for f in ('instances.bin','template_nucleus.bin'))
        gut = Path('data/build/human_colon_normal/scene')      # models of the large structures, holocyte/lung_macro.py
        paths.extend(gut/f for f in ('scene.json','shapes.bin','shapes_residue.bin','instances.bin'))
    else:
        paths.append(Path('config/cytosol',key+'.json'))
    if key in ('neuron','lung'):
        paths.append(Path('config/shapes',key+'.json'))
    if key == 'neuron':
        paths.append(cd8/'instances.bin')     # the microtubule wall is read off the T cell's
    missing = [assets/name for name in names if not (assets/name).is_file()]
    if missing:
        raise FileNotFoundError('Missing anatomy coordinates: '+', '.join(map(str, missing)))
    return dict(kind='anatomy', slug=key, inputs={str(p): digest(ROOT/p) for p in paths},
                coordinates={name: digest(assets/name) for name in names})


def build(m, config, out, assets=ASSETS):
    if manifest(config, assets) != m:
        raise ValueError('Anatomy inputs have changed. Review them and rebuild the manifest.')
    key = m['slug']
    # Each recipe uses the leaf directory name as the library key. A fresh
    # directory also prevents reusing a packed tile from the previous build.
    with tempfile.TemporaryDirectory() as work:
        scene = Path(work, key)
        if key == 'lung':
            args = [ROOT/'scripts/build_lung.py', *(assets/f for f in INPUTS[key]), scene]
        else:
            args = [ROOT/'scripts/build_illustrations.py', assets/'6wlb.opm.pdb', assets,
                    '--cell', key, '--out-root', work]
        subprocess.run([sys.executable, *args], check=True)
        result = json.loads((scene/'scene.json').read_text())
        if not result.get('context') or not result.get('region', {}).get('box'):
            raise ValueError(f'{key} has no cell context or molecular box')
        shutil.copytree(scene, out, dirs_exist_ok=True)
        return result
