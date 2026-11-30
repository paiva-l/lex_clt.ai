"""Diagnóstico da recuperação de jurisprudência (Hit@10 = 0,29 com o gabarito de 17 perguntas).

Perguntas que o script responde:
  1. Profundidade: em que posição a decisão do gabarito aparece em cada busca (semântica exata, lexical IDF e RRF)
     quando a lista vai até 1.000 trechos? Se aparece logo depois do corte (cota de 10), o problema é o corte;
     se não aparece nem em 1.000, o problema é o gabarito (decisão única) ou a representação.
  2. Tamanho dos trechos: quantos tokens do reranker têm os trechos de jurisprudência? O reranker lê 256.
  3. Reranker: com mais candidatos (10, 30, 50) e lendo 256 ou 512 tokens, a decisão do gabarito sobe?

Saídas: reports/integracao/recuperacao/diagnostico_jurisprudencia/ (só ids, posições e números agregados).
Uso: python scripts/diagnosticar_recuperacao_jurisprudencia.py [--sem-reranker]
"""
from pathlib import Path
import json
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np
import pandas as pd

from src.integracao.avaliacao_recuperacao import gabarito_jurisprudencia
from src.integracao.recuperacao import Recuperador, rrf
from src.storage.pgvector_store import load_database_url

PROFUNDIDADE = 1000
SAIDA = ROOT / 'reports/integracao/recuperacao/diagnostico_jurisprudencia'


def registros_de(rec, chunk_ids):
    linhas = rec.conexao.execute('SELECT chunk_id, registro_id FROM lex_jurisprudencia.embeddings '
                                 'WHERE dataset_id=%s AND chunk_id = ANY(%s)',
                                 (rec.dataset_jurisprudencia, list(chunk_ids))).fetchall()
    return dict(linhas)


def posicoes(ranking_chunks, chunk_reg, alvo):
    """Posição (1-based) do primeiro trecho do registro-alvo e posição contando decisões distintas."""
    vistos = []
    pos_chunk = pos_unidade = None
    for i, c in enumerate(ranking_chunks, 1):
        r = chunk_reg.get(c)
        if r not in vistos:
            vistos.append(r)
        if r in alvo and pos_chunk is None:
            pos_chunk, pos_unidade = i, len(vistos)
            break
    return pos_chunk, pos_unidade


def main():
    SAIDA.mkdir(parents=True, exist_ok=True)
    usar_reranker = '--sem-reranker' not in sys.argv
    rec = Recuperador(load_database_url(ROOT / '.env.pgvector.local'), device='cpu', carregar_reranker=usar_reranker)
    perguntas = gabarito_jurisprudencia(ROOT)

    # 1. Profundidade
    linhas, rankings = [], {}
    for q in perguntas:
        v = rec.vetor(q['pergunta'])
        sem = rec.semantica('jurisprudencia', v, PROFUNDIDADE)
        lex = rec.lexical('jurisprudencia', q['pergunta'], PROFUNDIDADE)
        fus, _ = rrf([sem, lex])
        chunk_reg = registros_de(rec, set(sem) | set(lex))
        # posição semântica do melhor trecho do gabarito, mesmo fora das 1.000 (distância exata)
        alvo_chunks = rec.conexao.execute(
            'SELECT chunk_id, 1 - (embedding <=> %s) FROM lex_jurisprudencia.embeddings '
            'WHERE dataset_id=%s AND registro_id = ANY(%s) ORDER BY 2 DESC',
            (v, rec.dataset_jurisprudencia, list(q['registros']))).fetchall()
        melhor_sim = alvo_chunks[0][1] if alvo_chunks else None
        pos_exata = rec.conexao.execute(
            'SELECT count(*) + 1 FROM lex_jurisprudencia.embeddings WHERE dataset_id=%s AND 1 - (embedding <=> %s) > %s',
            (rec.dataset_jurisprudencia, v, melhor_sim)).fetchone()[0] if alvo_chunks else None
        sim_topo = rec.conexao.execute(
            'SELECT 1 - (embedding <=> %s) FROM lex_jurisprudencia.embeddings WHERE dataset_id=%s '
            'ORDER BY embedding <=> %s LIMIT 10', (v, rec.dataset_jurisprudencia, v)).fetchall()
        linha = dict(query_id=q['query_id'], trechos_do_gabarito=len(alvo_chunks),
                     sim_gabarito=round(melhor_sim, 4) if melhor_sim is not None else None,
                     sim_10o=round(sim_topo[-1][0], 4), posicao_semantica_exata=pos_exata)
        for nome, ranking in (('semantica', sem), ('lexical', lex), ('rrf', fus)):
            pc, pu = posicoes(ranking, chunk_reg, q['registros'])
            linha[f'{nome}_trecho'], linha[f'{nome}_decisao'] = pc, pu
        linhas.append(linha)
        rankings[q['query_id']] = dict(rrf=fus, chunk_reg=chunk_reg)
        print(q['query_id'], {k: linha[k] for k in ('posicao_semantica_exata', 'semantica_decisao', 'lexical_decisao', 'rrf_decisao')})
    prof = pd.DataFrame(linhas)
    prof.to_csv(SAIDA / 'profundidade.csv', index=False, encoding='utf-8')

    resumo = {}
    for nome in ('semantica', 'lexical', 'rrf'):
        col = prof[f'{nome}_decisao']
        resumo[nome] = {f'recall@{k}': round(float((col <= k).mean()), 3) for k in (10, 30, 50, 100, 300, 1000)}
    resumo['semantica_exata_mediana_posicao_trecho'] = float(prof.posicao_semantica_exata.median())

    # 2. Tamanho dos trechos (amostra aleatória fixa)
    tok = None
    if usar_reranker:
        tok = rec.reranker.tokenizer
        amostra = [r[0] for r in rec.conexao.execute(
            'SELECT texto FROM lex_jurisprudencia.embeddings WHERE dataset_id=%s ORDER BY md5(chunk_id) LIMIT 2000',
            (rec.dataset_jurisprudencia,)).fetchall()]
        n = np.array([len(tok(t, add_special_tokens=False)['input_ids']) for t in amostra])
        resumo['tokens_trecho'] = dict(mediana=int(np.median(n)), p75=int(np.percentile(n, 75)),
                                       p90=int(np.percentile(n, 90)), acima_256=round(float((n > 240).mean()), 3),
                                       acima_512=round(float((n > 500).mean()), 3))

    # 3. Reranker sobre o pool do RRF
    if usar_reranker:
        textos = {}
        todos = {c for r in rankings.values() for c in r['rrf'][:50]}
        for cid, t in rec.conexao.execute('SELECT chunk_id, texto FROM lex_jurisprudencia.embeddings '
                                          'WHERE dataset_id=%s AND chunk_id = ANY(%s)',
                                          (rec.dataset_jurisprudencia, list(todos))).fetchall():
            textos[cid] = t
        res = []
        for q in perguntas:
            r = rankings[q['query_id']]
            for pool in (10, 30, 50):
                cand = r['rrf'][:pool]
                for max_len in (256, 512):
                    rec.reranker.max_length = max_len
                    inicio = time.monotonic()
                    s = rec.reranker.predict([(q['pergunta'], textos[c]) for c in cand], show_progress_bar=False)
                    ordem = [c for _, c in sorted(zip(-np.asarray(s), cand))]
                    _, pu = posicoes(ordem, r['chunk_reg'], q['registros'])
                    res.append(dict(query_id=q['query_id'], pool=pool, max_length=max_len, posicao=pu,
                                    segundos=round(time.monotonic() - inicio, 2)))
            print(q['query_id'], 'reranker ok')
        rr = pd.DataFrame(res)
        rr.to_csv(SAIDA / 'reranker.csv', index=False, encoding='utf-8')
        # linha de base: RRF sem reranker, com o mesmo pool
        base = []
        for q in perguntas:
            r = rankings[q['query_id']]
            for pool in (10, 30, 50):
                _, pu = posicoes(r['rrf'][:pool], r['chunk_reg'], q['registros'])
                base.append(dict(query_id=q['query_id'], pool=pool, max_length=0, posicao=pu))
        todas = pd.concat([pd.DataFrame(base), rr])
        tabela = todas.groupby(['pool', 'max_length']).agg(
            hit3=('posicao', lambda p: round(float((p <= 3).mean()), 3)),
            hit10=('posicao', lambda p: round(float((p <= 10).mean()), 3)),
            mrr10=('posicao', lambda p: round(float(np.where(p <= 10, 1 / p, 0).mean()), 3)),
            no_pool=('posicao', lambda p: int(p.notna().sum())))
        tabela.to_csv(SAIDA / 'reranker_resumo.csv', encoding='utf-8')
        resumo['reranker_segundos_medios'] = {f'pool {p} · {m} tokens': s for (p, m), s in
                                              rr.groupby(['pool', 'max_length']).segundos.mean().round(1).items()}
        print(tabela.to_string())

    (SAIDA / 'resumo.json').write_text(json.dumps(resumo, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps(resumo, ensure_ascii=False, indent=1, default=str))
    rec.fechar()


if __name__ == '__main__':
    main()
