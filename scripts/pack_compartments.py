"""Download reference coordinates for the anatomy recipes."""
from pathlib import Path
import sys
from urllib.request import urlretrieve

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from holocyte.pack_compartments import ASSEMBLED, MODELS, SOLUBLE, WALL_AND_NUCLEOID, filename

if __name__=='__main__':
    for code in WALL_AND_NUCLEOID:
        urlretrieve(f'https://files.rcsb.org/download/{code.upper()}.pdb',Path(sys.argv[1])/(code+'.ref.pdb'))
    for models in MODELS.values():
        for _,code,*_ in models:
            url=(f'https://files.rcsb.org/download/{code}.pdb'+('1' if code in ASSEMBLED else '') if code in SOLUBLE else
                 f'https://opm-assets.storage.googleapis.com/pdb/{code}.pdb')
            urlretrieve(url,filename(Path(sys.argv[1]),code))
