"""Mede o reforço da norma central (src/agentes/reforco.py) só na busca, sem LLM: quantas perguntas disparam o
reforço, por qual sinal, e que norma ele traz.

Roda no banco local. Nenhuma pergunta vai para provedor. Usa a pergunta sanitizada dos pedidos da v3.5 (as 111 da
curadoria e as 20 do externo_01) e a mesma 1ª busca da Pesquisa (expansão + Recuperador). O relatório tem só ids,
sinais e normas, sem o texto das perguntas:

  python scripts/medir_reforco.py                                # grava reports/integracao/reforco/medicao.json
  python scripts/medir_reforco.py --pergunta "Quem trabalha à noite tem direito a adicional? De quanto?"
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CONJUNTOS = {'curadoria': ROOT / 'output/kaggle/geracao_v3_5/dataset/pedidos.jsonl',
             'externo_01': ROOT / 'output/kaggle/externo_01_v3_5/dataset/pedidos.jsonl'}
COM_BUSCA = ('responder', 'orientar_sem_aconselhar')


def medir(pergunta, busca, reforco):
    from src.agentes.expansao import expandir
    from src.agentes.reforco import sinais
    from src.integracao.geracao import fonte_para_prompt
    from src.integracao.servico import rotulo_fonte
    consulta, _ = expandir(pergunta)
    trechos = busca.buscar(consulta)
    unidades = [busca.unidades[t.id] for t in trechos]
    s = sinais([fonte_para_prompt(u) for u in unidades], pergunta)
    novas, registro = reforco.buscar(unidades, pergunta, consulta)
    return dict(leis=[rotulo_fonte(fonte_para_prompt(u)) for u in unidades if u['fonte'] == 'legislacao'],
                citados=[c['rotulo'] for c in s['citados']], sem_regra_geral=s['sem_regra_geral'],
                tentativas=registro, novas=[rotulo_fonte(fonte_para_prompt(u)) for u in novas])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pergunta')
    ap.add_argument('--saida', default=str(ROOT / 'reports/integracao/reforco/medicao.json'))
    args = ap.parse_args()

    from src.agentes.pesquisa import BuscadorRecuperador
    from src.agentes.reforco import Reforco
    from src.integracao.recuperacao import Configuracao, Recuperador
    from src.storage.pgvector_store import load_database_url
    rec = Recuperador(load_database_url(ROOT / '.env.pgvector.local'), device='cpu', carregar_reranker=True)
    config = Configuracao()
    reforco = Reforco(rec, config)

    if args.pergunta:
        print(json.dumps(medir(args.pergunta, BuscadorRecuperador(rec, config), reforco), ensure_ascii=False, indent=1))
        return

    resultado, inicio = {}, time.monotonic()
    for nome, caminho in CONJUNTOS.items():
        pedidos = [json.loads(l) for l in caminho.open(encoding='utf-8')]
        pedidos = [p for p in pedidos if p['acao'] in COM_BUSCA]
        itens = {}
        for n, p in enumerate(pedidos, 1):
            itens[p['pergunta_id']] = medir(p['pergunta_sanitizada'], BuscadorRecuperador(rec, config), reforco)
            print(f"{nome} {n}/{len(pedidos)} {p['pergunta_id']}: {itens[p['pergunta_id']]['novas']}", flush=True)
        disparou = {k: v for k, v in itens.items() if v['tentativas']}
        resultado[nome] = dict(
            perguntas=len(itens), disparou=len(disparou), trouxe_norma=sum(bool(v['novas']) for v in itens.values()),
            por_sinal=dict(Counter(t['motivo'] for v in itens.values() for t in v['tentativas'])),
            achou_por_sinal=dict(Counter(t['motivo'] for v in itens.values() for t in v['tentativas'] if t['achou'])),
            normas=dict(Counter(n for v in itens.values() for n in v['novas']).most_common()), itens=itens)
    resultado['segundos'] = round(time.monotonic() - inicio)
    saida = Path(args.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding='utf-8')
    for nome in CONJUNTOS:
        r = resultado[nome]
        print(f"{nome}: {r['perguntas']} perguntas, reforço disparou em {r['disparou']}, trouxe norma em "
              f"{r['trouxe_norma']}; sinais {r['por_sinal']}, achou {r['achou_por_sinal']}")


if __name__ == '__main__':
    main()
