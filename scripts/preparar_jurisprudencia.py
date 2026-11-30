"""Executa EDA de agregados e/ou limpeza em lotes das fontes auditadas."""
import argparse
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--etapa',choices=['eda','estrutura','todas'],default='todas')
    args=parser.parse_args()
    if args.etapa in ('eda','todas'):
        from src.jurisprudencia.eda import run
        folder,result=run(ROOT)
        print('EDA concluída:',folder,flush=True)
    if args.etapa in ('estrutura','todas'):
        from src.jurisprudencia.structure import run
        folder,result=run(ROOT)
        print('Estruturação concluída:',folder,flush=True)
        print('Registros preservados:',result['registros'],flush=True)
