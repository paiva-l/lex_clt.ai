"""Cria, lista e revoga as chaves da API dos escritórios (src/integracao/chaves_api.py, docs/api_advogados.md).

O arquivo padrão é `.env.chaves_api.json` (fora do Git, como os outros `.env.*`); LEXIA_CHAVES_API muda o caminho.

  python scripts/chaves_api.py criar "Escritório Exemplo" [--perguntas-por-hora 60] [--tokens-por-hora 120000]
  python scripts/chaves_api.py listar
  python scripts/chaves_api.py revogar <id>          (suspensão pela Lexo.AI, Termos de Uso cláusula 6)
  python scripts/chaves_api.py convidar "Escritório Exemplo" [--plano piloto] [--dias 14]
  python scripts/chaves_api.py convites

Pelo convite, o próprio escritório contrata em /contratar, depois de ver o plano e aceitar os Termos e a Política,
e a chave nasce lá (a aprovação fica no banco). `criar` continua para o piloto feito à mão.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.integracao import chaves_api as ca  # noqa: E402
from src.integracao import contratacao as ct  # noqa: E402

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
    cv = sub.add_parser('convidar')
    cv.add_argument('escritorio')
    cv.add_argument('--plano', default='piloto')
    cv.add_argument('--dias', type=int, default=ct.DIAS_CONVITE)
    sub.add_parser('convites')
    args = ap.parse_args()
    convites = ct.Convites(Path(os.environ.get('LEXIA_CONVITES_API') or ROOT / '.env.convites_api.json'))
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
    elif args.comando == 'revogar':
        print('revogada' if ca.revogar(caminho, args.id, 'pela_lexo_ai') else 'id não encontrado ou já revogada')
    elif args.comando == 'convidar':
        planos = {p['id'] for p in ct.carregar_planos()['planos']}
        if args.plano not in planos:
            raise SystemExit(f"plano {args.plano!r} não existe ou não está ativo ({', '.join(sorted(planos))})")
        codigo, reg = convites.criar(args.escritorio, args.plano, args.dias)
        print(f"convite {reg['id']} para {reg['escritorio']}, plano {reg['plano']}, vale até {reg['expira']}.")
        print('Entregue ao escritório por um canal seguro, com o endereço /contratar. Ele não é mostrado de novo:\n')
        print(codigo)
    else:
        for reg in convites.listar():
            estado = f"usado em {reg['usado']} (chave {reg.get('chave')})" if reg.get('usado') else f"vale até {reg['expira']}"
            print(f"{reg['id']}  {reg['criado']}  {reg['plano']:8}  {estado}  {reg['escritorio']}")


if __name__ == '__main__':
    main()
