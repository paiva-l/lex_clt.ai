"""Busca antes e depois da rota de processo (classificador de tipo da pergunta), sem LLM, no banco local.

    python scripts/medir_rota_processo.py [--saida reports/integracao/tipo_pergunta/busca.json]

Para cada pergunta de processo com artigo esperado (data/evaluation/classificador/perguntas_tipo_v1.jsonl), uma busca
com o código do serviço (`extras={'priorizar_legislacao': 'auto'}`). "antes" é a legislação na ordem do reranker; "depois"
é a ordem entregue com a rota. Métricas: acerto em 1, 3 e 5 (com um artigo esperado, acerto@3 = recall@3), MRR,
nDCG@3 e a fração de artigos de processo entre os 3 entregues. Grava ids e posições, sem texto. Leva uns 30 s por
pergunta na CPU (BGE-M3 e reranker).
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.integracao import recuperacao as rc  # noqa: E402
from src.integracao.avaliacao_recuperacao import relevante  # noqa: E402
from src.integracao.tipo_pergunta import artigo_de_processo  # noqa: E402
from src.storage.pgvector_store import load_database_url  # noqa: E402

DADOS = ROOT / 'data/evaluation/classificador/perguntas_tipo_v1.jsonl'


def metricas(linhas, chave):
    n, pos = len(linhas), [l[chave] for l in linhas]
    return dict(acerto_1=sum(1 for p in pos if p and p <= 1) / n, acerto_3=sum(1 for p in pos if p and p <= 3) / n,
                acerto_5=sum(1 for p in pos if p and p <= 5) / n, mrr=sum(1 / p for p in pos if p) / n,
                ndcg_3=sum(1 / math.log2(p + 1) for p in pos if p and p <= 3) / n,
                processo_no_top3=sum(l['processo_top3_' + chave] for l in linhas) / (3 * n))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--saida', default=str(ROOT / 'reports/integracao/tipo_pergunta/busca.json'))
    args = ap.parse_args()
    perguntas = [json.loads(l) for l in DADOS.read_text(encoding='utf-8').splitlines() if l.strip()]
    gabarito = [q for q in perguntas if q.get('artigo')]
    url = load_database_url(ROOT / '.env.pgvector.local')
    rec = rc.Recuperador(url, device='cpu', carregar_reranker=True)
    config = rc.Configuracao(extras={'priorizar_legislacao': 'auto'})
    linhas = []
    for i, q in enumerate(gabarito, 1):
        inicio = time.monotonic()
        _, diag = rec.buscar(q['pergunta'], config)
        meta = {}
        for c in diag['candidatos_detalhe']:
            meta.setdefault((c['fonte'], c['unidade']), c['metadata'])
        ordens = dict(antes=[tuple(u) for u in diag['ranking_unidades'] if u[0] == 'legislacao'],
                      depois=[tuple(u) for u in diag['ranking_por_fonte']['legislacao']])
        alvo = dict(fonte='legislacao', norma=q['norma'], artigo=q['artigo'])
        linha = dict(id=q['id'], tipo=diag['tipo_pergunta'], segundos=round(time.monotonic() - inicio, 1))
        for nome, ordem in ordens.items():
            linha[nome] = next((k for k, u in enumerate(ordem, 1) if relevante(alvo, u, meta.get(u, {}))), None)
            linha['processo_top3_' + nome] = sum(artigo_de_processo(meta.get(u)) for u in ordem[:3])
        linhas.append(linha)
        print(i, linha, flush=True)
    resumo = {nome: {k: round(v, 3) for k, v in metricas(linhas, nome).items()} for nome in ('antes', 'depois')}
    resumo.update(perguntas=len(linhas), roteadas=sum(1 for l in linhas if l['tipo'] and l['tipo']['tipo']),
                  melhorou=sum(1 for l in linhas if l['depois'] and (l['antes'] is None or l['depois'] < l['antes'])),
                  piorou=sum(1 for l in linhas if l['antes'] and (l['depois'] is None or l['depois'] > l['antes'])),
                  segundos_por_busca=round(sum(l['segundos'] for l in linhas) / len(linhas), 1))
    Path(args.saida).parent.mkdir(parents=True, exist_ok=True)
    Path(args.saida).write_text(json.dumps(dict(resumo=resumo, perguntas=linhas), ensure_ascii=False, indent=1) + '\n',
                                encoding='utf-8')
    print(json.dumps(resumo, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
