from pathlib import Path
import os,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
from src.jurisprudencia.experimento_orcamento import run
if __name__=='__main__':print(run(ROOT).to_string(index=False),flush=True)
