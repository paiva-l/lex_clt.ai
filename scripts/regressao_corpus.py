"""Regressão do corpus de legislação: Recall@3 da versão candidata contra a versão em uso (DAG lexia_corpus).

Usa as perguntas aprovadas de data/evaluation/legislacao (dev e test, públicas, com a norma e o artigo esperados)
e a mesma busca do serviço (`Recuperador.buscar`), trocando só a versão da base (`VERSOES_LEGISLACAO`).
A candidata pode seguir se não perde nenhuma pergunta que a versão em uso acertava e não baixa o Recall@3.

  python scripts/regressao_corpus.py --candidata ec141_2026_notas_divisor --saida reports/.../regressao.json

O relatório tem só ids, normas, artigos e acertos.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
CONJUNTOS = ('dev', 'test')


def perguntas() -> list[dict]:
    """As perguntas com norma esperada. As de controle negativo (`rotulo_resposta` sem_resposta: fora do escopo,
    dado individual, documento do caso) não têm lei a recuperar e ficam fora do Recall@3."""
    saida = []
    for split in CONJUNTOS:
        arq = ROOT / f'data/evaluation/legislacao/eval_dataset_{split}_aprovado.json'
        for p in json.loads(arq.read_text(encoding='utf-8')):
            if p.get('elegivel_metricas') and p.get('norma_esperada'):
                saida.append(dict(id=p['query_id'], split=split, pergunta=p['pergunta'],
                                  norma=p['norma_esperada'], artigo=p['artigo_esperado']))
    return saida


def acertos(rec, itens, config) -> dict:
    from src.integracao.comparacao import _artigo, norma_do_caminho, recall_em_3
    saida = {}
    for p in itens:
        entregues, _ = rec.buscar(p['pergunta'], config)
        # caminho e artigo ficam no metadata da unidade entregue; recall_em_3 os lê no primeiro nível
        lei = [dict(caminho_relativo=(u.get('metadata') or {}).get('caminho_relativo'),
                    artigo_ref=(u.get('metadata') or {}).get('artigo_ref'))
               for u in entregues if u.get('fonte') == 'legislacao']
        saida[p['id']] = recall_em_3([(norma_do_caminho(p['norma']), _artigo(p['artigo']))], lei)
    return saida


def recall(acertos: dict) -> float:
    """Média só das perguntas com referência (recall_em_3 devolve None sem referência)."""
    validos = [v for v in acertos.values() if v is not None]
    return sum(validos) / len(validos) if validos else 0.0


def decidir(atual: dict, candidata: dict) -> tuple[bool, str]:
    """Segue se não perde pergunta e não baixa o Recall@3."""
    perdidas = sorted(i for i, v in atual.items() if v == 1 and candidata.get(i) != 1)
    r_atual, r_cand = recall(atual), recall(candidata)
    if perdidas:
        return False, f'a candidata perde {len(perdidas)} pergunta(s) que a versão em uso acertava: {", ".join(perdidas)}'
    if r_cand < r_atual:
        return False, f'Recall@3 caiu de {r_atual:.2f} para {r_cand:.2f}'
    return True, f'Recall@3 {r_atual:.2f} → {r_cand:.2f}, sem pergunta perdida'


def main():
    from scripts.servir_lexia import carregar_env_local
    from src.integracao import recuperacao as rc
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--candidata', required=True, choices=sorted(rc.VERSOES_LEGISLACAO))
    ap.add_argument('--saida', required=True)
    args = ap.parse_args()
    carregar_env_local()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')          # console do Windows (cp1252) e a seta do motivo
    from src.storage.pgvector_store import load_database_url
    url = os.environ.get('LEXIA_DATABASE_URL') or load_database_url(ROOT / '.env.pgvector.local')
    itens, inicio = perguntas(), time.monotonic()
    config = rc.Configuracao()
    resultados = {}
    for versao in dict.fromkeys((rc.VERSAO_LEGISLACAO, args.candidata)):
        rec = rc.Recuperador(url, device='cpu', carregar_reranker=True, versao_legislacao=versao)
        try:
            resultados[versao] = acertos(rec, itens, config)
        finally:
            rec.fechar()
    atual, cand = resultados[rc.VERSAO_LEGISLACAO], resultados[args.candidata]
    ok, motivo = decidir(atual, cand)
    rel = dict(atual=rc.VERSAO_LEGISLACAO, candidata=args.candidata, perguntas=len(itens),
               recall_atual=round(recall(atual), 4), recall_candidata=round(recall(cand), 4),
               pode_seguir=ok, motivo=motivo, segundos=round(time.monotonic() - inicio, 1),
               por_pergunta={i: dict(atual=atual[i], candidata=cand[i]) for i in atual})
    saida = Path(args.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding='utf-8')
    print(motivo, flush=True)


if __name__ == '__main__':
    main()
