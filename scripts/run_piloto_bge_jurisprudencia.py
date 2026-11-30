from pathlib import Path
import sys,os
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
from src.jurisprudencia.piloto_bge import run
if __name__=='__main__':print(run(ROOT).to_string(index=False),flush=True)
