"""Onde a busca da v3.6 perde as normas que o advogado disse que faltaram (2026-12-09).

Para cada norma do gabarito (campo "faltou", com "a fonte estava?" = não ou em parte; ver
scripts/avaliar_crag_busca.py), classifica em que etapa da busca ela fica de fora:
  entregue          entre as 3 da sua base (chega à escolha);
  cortada_na_cota   passou pelo reranker, mas ficou do 4º lugar em diante na base;
  fora_do_reranker  está entre os 50 primeiros da busca semântica ou por palavras, mas não entre os 10 que vão ao
                    reranker;
  fora_da_busca     não aparece nos 50 primeiros de nenhuma das buscas;
  nao_existe        não foi encontrada na base.
E compara a nota que o reranker daria à norma com a nota da 3ª fonte entregue na base dela.

Saídas: output/integracao/crag/diagnostico_busca.jsonl (por pergunta, fora do Git) e
reports/integracao/crag/diagnostico_busca.json (só números).
"""
import collections
import csv
import importlib.util
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location('avaliar_crag_busca', ROOT / 'scripts/avaliar_crag_busca.py')
av = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(av)

from src.integracao import guardrails as g  # noqa: E402

DETALHE = ROOT / 'output/integracao/crag/diagnostico_busca.jsonl'
RELATORIO = ROOT / 'reports/integracao/crag/diagnostico_busca.json'


def base_do_item(item):
    return 'precedentes' if item[0] in ('sumula', 'oj', 'tema') else 'legislacao'


def _unidades(chunks):
    """Agrupa chunks (em ordem) por unidade, mantendo a primeira ocorrência: dicts com fonte, unidade e metadata."""
    vistas, saida = set(), []
    for c in chunks:
        if (c['fonte'], c['unidade']) not in vistas:
            vistas.add((c['fonte'], c['unidade']))
            saida.append(dict(fonte=c['fonte'], unidade=c['unidade'], metadata=c.get('metadata')))
    return saida


def unidade_do_item(rec, busca, item):
    """A unidade da base (texto e metadados) que é a norma do gabarito, ou None."""
    if item[0] == 'codigo':
        return busca.artigo_de_codigo(item[1], item[2])
    if item[0] in ('sumula', 'oj', 'tema'):
        return busca.precedente(item[0], item[1])
    caminhos = [c for c in busca._caminhos() if f'-{item[1]}-' in c]
    for caminho in caminhos:
        linhas = rec.conexao.execute(
            "SELECT DISTINCT article_id, metadata->>'artigo_ref' FROM lex_clt.chunk_embeddings "
            'WHERE dataset_id=%s AND source_path=%s', (rec.legislacao_a, caminho)).fetchall()
        for aid, ref in linhas:
            if item[0] == 'lei' or g._normaliza_artigo(ref) == item[2]:
                return busca._unidade_artigo(aid)
    return None


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    from src.integracao.complementar import BuscaComplementar
    from src.integracao.recuperacao import Configuracao, Recuperador
    from src.storage.pgvector_store import load_database_url

    revisao = {r['pergunta_id']: r for r in csv.DictReader(open(av.REVISAO, encoding='utf-8-sig'), delimiter=';')}
    pedidos = [json.loads(l) for l in open(av.EFETIVOS, encoding='utf-8')]
    pedidos = [p for p in pedidos if p.get('precisa_llm') and p['pergunta_id'] in revisao
               and revisao[p['pergunta_id']]['fonte_estava'] in ('nao', 'em_parte')]
    if len(sys.argv) > 1:          # teste rápido: python scripts/diagnosticar_busca_gabarito.py 3
        pedidos = pedidos[:int(sys.argv[1])]
    rec = Recuperador(load_database_url(ROOT / '.env.pgvector.local'), device='cpu', carregar_reranker=True)
    busca = BuscaComplementar(rec)
    config = Configuracao()
    DETALHE.parent.mkdir(parents=True, exist_ok=True)
    itens_todos = []
    with open(DETALHE, 'w', encoding='utf-8') as saida:
        for i, p in enumerate(pedidos, 1):
            r = revisao[p['pergunta_id']]
            gab = av.gabarito(r['faltou'] or '')
            if not gab:
                continue
            entregues, diag = rec.buscar(p['pergunta_sanitizada'], config)
            pergunta_busca = diag['pergunta_busca']
            terceira = {f: min((u['escore'] for u in entregues if u['fonte'] == f), default=None) for f in config.fontes}
            # unidades que passaram pelo reranker, na ordem do reranker, por base
            reranqueadas = {f: _unidades(c for c in diag['candidatos_detalhe'] if c['fonte'] == f) for f in config.fontes}
            # primeiros 50 de cada busca (semântica e por palavras, fundidas), por base, como unidades
            profundas = {f: _unidades(rec.conteudo(rec.buscar_fonte(f, pergunta_busca, config)))
                         for f in ('legislacao', 'precedentes')}
            linha = dict(pergunta_id=p['pergunta_id'], numero=r['numero'], fonte_estava=r['fonte_estava'], itens=[])
            for item in gab:
                base = base_do_item(item)
                u = None
                try:
                    u = unidade_do_item(rec, busca, item)
                except Exception:
                    pass
                nota, pos = None, None
                if u is not None and item[0] != 'lei':
                    nota = float(rec.reranker.predict([(pergunta_busca, u['texto'])], show_progress_bar=False)[0])
                pos_rr = next((k for k, x in enumerate(reranqueadas[base], 1) if av.cobre(item, x)), None)
                pos_prof = next((k for k, x in enumerate(profundas[base], 1) if av.cobre(item, x)), None)
                if any(av.cobre(item, x) for x in entregues):
                    classe, pos = 'entregue', pos_rr
                elif pos_rr is not None:
                    classe, pos = 'cortada_na_cota', pos_rr
                elif pos_prof is not None:
                    classe, pos = 'fora_do_reranker', pos_prof
                elif u is None:
                    classe = 'nao_existe'
                else:
                    classe = 'fora_da_busca'
                info = dict(item=list(item), base=base, classe=classe, posicao=pos,
                            nota_norma=None if nota is None else round(nota, 3),
                            nota_3a_entregue=None if terceira.get(base) is None else round(terceira[base], 3))
                linha['itens'].append(info)
                itens_todos.append(info)
            saida.write(json.dumps(linha, ensure_ascii=False) + '\n')
            saida.flush()
            print(f'{i}/{len(pedidos)} {r["numero"]:>3} ' + ' '.join(f"{x['classe']}" for x in linha['itens']), flush=True)

    classes = collections.Counter(x['classe'] for x in itens_todos)
    por_base = {b: dict(collections.Counter(x['classe'] for x in itens_todos if x['base'] == b)) for b in ('legislacao', 'precedentes')}
    perdidas = [x for x in itens_todos if x['classe'] in ('cortada_na_cota', 'fora_do_reranker', 'fora_da_busca')]
    ganharia = sum(1 for x in perdidas if x['nota_norma'] is not None and x['nota_3a_entregue'] is not None
                   and x['nota_norma'] > x['nota_3a_entregue'])
    posicoes = collections.Counter(x['posicao'] for x in itens_todos if x['classe'] == 'fora_do_reranker')
    rel = dict(data='2026-12-09', normas=len(itens_todos), classes=dict(classes), por_base=por_base,
               perdidas_com_nota_maior_que_a_3a_entregue=[ganharia, len(perdidas)],
               posicao_na_busca_das_fora_do_reranker=dict(sorted(posicoes.items())),
               posicao_no_ranking_das_cortadas=dict(sorted(collections.Counter(
                   x['posicao'] for x in itens_todos if x['classe'] == 'cortada_na_cota').items())),
               nota_mediana=dict({c: round(statistics.median([x['nota_norma'] for x in itens_todos
                                                               if x['classe'] == c and x['nota_norma'] is not None]), 3)
                                  for c in classes if any(x['classe'] == c and x['nota_norma'] is not None for x in itens_todos)}))
    RELATORIO.parent.mkdir(parents=True, exist_ok=True)
    RELATORIO.write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(rel, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
