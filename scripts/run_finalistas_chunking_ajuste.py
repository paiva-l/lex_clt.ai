from pathlib import Path
import sys,os
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
from src.jurisprudencia.finalistas_chunking import run
if __name__=='__main__':
    if (ROOT/'data/evaluation/jurisprudencia/teste_final_iniciado.json').exists():
        raise RuntimeError('O teste reservado já foi iniciado. Leia os relatórios congelados; não selecione novas finalistas para a mesma reserva.')
    print(run(ROOT).to_string(index=False),flush=True)
