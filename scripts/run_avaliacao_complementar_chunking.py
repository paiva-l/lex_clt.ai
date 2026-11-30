from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.jurisprudencia.avaliacao_complementar import run
if __name__=='__main__':print(run(ROOT))
