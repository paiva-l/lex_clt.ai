from pathlib import Path
import argparse,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.jurisprudencia.proxima_etapa import run
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--aguardar-recurso',action='store_true');a=p.parse_args()
    run(ROOT,watch_policy=a.aguardar_recurso)
