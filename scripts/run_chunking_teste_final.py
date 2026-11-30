from pathlib import Path
import argparse,sys,os
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
from src.jurisprudencia.teste_final_chunking import freeze,run
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--congelar',action='store_true');parser.add_argument('--retomar',action='store_true');args=parser.parse_args()
    if args.congelar:print(freeze(ROOT))
    else:print(run(ROOT,resume=args.retomar).to_string(index=False))
