"""Cria, lista e revoga as chaves da API dos escritórios (src/integracao/chaves_api.py, docs/api_advogados.md).

O arquivo padrão é `.env.chaves_api.json` (fora do Git, como os outros `.env.*`); LEXIA_CHAVES_API muda o caminho.

  python scripts/chaves_api.py criar "Escritório Exemplo" [--perguntas-por-hora 60] [--tokens-por-hora 120000]
  python scripts/chaves_api.py listar
  python scripts/chaves_api.py revogar <id>
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.integracao import chaves_api as ca  # noqa: E402

PADRAO = ROOT / '.env.chaves_api.json'


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='comando', required=True)
    c = sub.add_parser('criar')
    c.add_argument('escritorio')
    c.add_argument('--perguntas-por-hora', type=int, default=ca.PERGUNTAS_POR_HORA)
    c.add_argument('--tokens-por-hora', type=int, default=ca.TOKENS_POR_HORA)
    sub.add_parser('listar')
    r = sub.add_parser('revogar')
    r.add_argument('id')
    args = ap.parse_args()
    caminho = Path(os.environ.get('LEXIA_CHAVES_API') or PADRAO)

    if args.comando == 'criar':
        chave, reg = ca.criar(caminho, args.escritorio, args.perguntas_por_hora, args.tokens_por_hora)
        print(f"chave criada para {reg['escritorio']} (id {reg['id']}, {reg['perguntas_por_hora']} perguntas e "
              f"{reg['tokens_por_hora']} tokens por hora).")
        print('Entregue esta chave ao escritório por um canal seguro; ela não é mostrada de novo:\n')
        print(chave)
    elif args.comando == 'listar':
        for reg in ca.listar(caminho):
            print(f"{reg['id']}  {'ativa   ' if reg.get('ativa', True) else 'revogada'}  {reg['criada']}  "
                  f"{reg['perguntas_por_hora']:4} perg./h  {reg['tokens_por_hora']:7} tokens/h  {reg['escritorio']}")
    else:
        print('revogada' if ca.revogar(caminho, args.id) else 'id não encontrado ou já revogada')


if __name__ == '__main__':
    main()
