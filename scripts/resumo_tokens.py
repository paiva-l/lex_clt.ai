"""Consumo de tokens da LLM por dia, a partir do registro técnico (logs/lexia_registro.jsonl, LEXIA_REGISTRO).

Para cada dia: perguntas, quantas chamaram a LLM, tokens (total, mediana e maior por pergunta) e a fração do limite
diário do provedor, se for informado. O campo `tokens` existe no registro desde 2026-12-11; linhas anteriores, ou
sem uso informado pelo provedor, contam como pergunta mas não somam tokens. Não há texto nem IP no registro.

  python scripts/resumo_tokens.py                        # últimos 7 dias
  python scripts/resumo_tokens.py --dias 30
  python scripts/resumo_tokens.py --limite-dia 500000    # mostra a fração de um limite diário de tokens
  python scripts/resumo_tokens.py --arquivo outro.jsonl
"""
from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def resumir(linhas, dias=7, hoje=None):
    inicio = ((hoje or date.today()) - timedelta(days=dias - 1)).isoformat()
    por_dia = defaultdict(lambda: dict(perguntas=0, com_llm=[]))
    for linha in linhas:
        try:
            reg = json.loads(linha)
        except ValueError:
            continue
        if not isinstance(reg, dict) or reg.get('data', '') < inicio or 'versao' not in reg:
            continue
        dia = por_dia[reg['data']]
        dia['perguntas'] += 1
        if reg.get('tokens'):
            dia['com_llm'].append(int(reg['tokens']))
    saida = []
    for data in sorted(por_dia):
        d, t = por_dia[data], por_dia[data]['com_llm']
        saida.append(dict(data=data, perguntas=d['perguntas'], com_llm=len(t), tokens=sum(t),
                          mediana=int(statistics.median(t)) if t else 0, maior=max(t) if t else 0))
    return saida


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dias', type=int, default=7)
    ap.add_argument('--limite-dia', type=int, default=0, help='limite diário de tokens do provedor, para a fração')
    ap.add_argument('--arquivo', default=str(ROOT / 'logs/lexia_registro.jsonl'))
    args = ap.parse_args()
    caminho = Path(args.arquivo)
    if not caminho.exists():
        raise SystemExit(f'sem registro em {caminho}')
    with caminho.open(encoding='utf-8') as f:
        dias = resumir(f, args.dias)
    if not dias:
        print('nenhuma pergunta no período')
        return
    print(f"{'data':10}  {'perguntas':>9}  {'com LLM':>7}  {'tokens':>9}  {'mediana':>7}  {'maior':>6}"
          + ('  do limite' if args.limite_dia else ''))
    for d in dias:
        fracao = f"  {d['tokens'] / args.limite_dia:9.0%}" if args.limite_dia else ''
        print(f"{d['data']:10}  {d['perguntas']:9}  {d['com_llm']:7}  {d['tokens']:9}  {d['mediana']:7}  {d['maior']:6}{fracao}")


if __name__ == '__main__':
    main()
