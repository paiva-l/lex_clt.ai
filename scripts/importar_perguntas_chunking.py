"""Preserva o CSV original e ativa somente o conjunto específico de jurisprudência."""
from pathlib import Path
import argparse
import json
import sys

if __name__=='__main__':
    root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
    from src.jurisprudencia.perguntas_csv import ingest
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('arquivo');parser.add_argument('--quantidade',type=int)
    args=parser.parse_args()
    manifest=ingest(root,args.arquivo,args.quantidade)
    print(json.dumps({k:manifest[k] for k in ('perguntas','original_sha256','trechos_esperados_preenchidos','respostas_esperadas_preenchidas')},ensure_ascii=False))
