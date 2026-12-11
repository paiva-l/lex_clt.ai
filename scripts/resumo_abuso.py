"""Resumo do registro de abuso da API (logs/abuso.jsonl; src/integracao/abuso.py), por dia.

Para cada dia: eventos por tipo, quantas origens diferentes e as origens com mais eventos. A origem é um código
que muda todo dia, então só dá para comparar origens dentro do mesmo dia.

  python scripts/resumo_abuso.py                 # últimos 7 dias
  python scripts/resumo_abuso.py --dias 30 --top 5
  python scripts/resumo_abuso.py --arquivo outro.jsonl
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def resumir(linhas, dias=7, top=3, hoje=None):
    inicio = ((hoje or date.today()) - timedelta(days=dias - 1)).isoformat()
    por_dia = defaultdict(lambda: dict(eventos=Counter(), origens=Counter()))
    for linha in linhas:
        try:
            reg = json.loads(linha)
        except ValueError:
            continue
        if reg.get('data', '') < inicio:
            continue
        d = por_dia[reg['data']]
        d['eventos'][reg.get('evento', '?')] += 1
        d['origens'][reg.get('origem', '?')] += 1
    return {dia: dict(total=sum(d['eventos'].values()), eventos=dict(d['eventos'].most_common()),
                      origens=len(d['origens']), mais_ativas=d['origens'].most_common(top))
            for dia, d in sorted(por_dia.items())}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--arquivo', default=ROOT / 'logs/abuso.jsonl')
    ap.add_argument('--dias', type=int, default=7)
    ap.add_argument('--top', type=int, default=3)
    args = ap.parse_args()
    caminho = Path(args.arquivo)
    if not caminho.exists():
        print(f'{caminho} não existe: nenhuma recusa ou sinal registrado ainda.')
        return
    resumo = resumir(caminho.read_text(encoding='utf-8').splitlines(), args.dias, args.top)
    if not resumo:
        print(f'Nenhum evento nos últimos {args.dias} dias.')
    for dia, r in resumo.items():
        eventos = ', '.join(f'{k} {v}' for k, v in r['eventos'].items())
        ativas = ', '.join(f'{o} ({n})' for o, n in r['mais_ativas'])
        print(f'{dia}: {r["total"]} eventos de {r["origens"]} origens | {eventos} | mais ativas: {ativas}')


if __name__ == '__main__':
    main()
