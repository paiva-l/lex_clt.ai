"""Quantas normas do gabarito perdidas pela busca da v3.6 são citadas no texto das 9 fontes recuperadas (2026-12-09).

Usa output/integracao/crag/diagnostico_busca.jsonl (scripts/diagnosticar_busca_gabarito.py) e os 9 ids de
`fontes_escolha` da geração v3.6. Duas leituras das citações:
  explicita   norma nomeada no texto ("art. 477 da CLT", "Súmula 338", "art. 29-A da Lei 8.213");
  com_remissao  também "art. N" sem nome de lei dentro de um artigo de lei, lido como artigo da mesma lei.
Saídas: output/integracao/crag/citacoes_gabarito.jsonl (por pergunta) e reports/integracao/crag/citacoes_gabarito.json.
"""
import collections
import importlib.util
import json
import re
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location('avaliar_crag_busca', ROOT / 'scripts/avaliar_crag_busca.py')
av = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(av)

from src.integracao import guardrails as g  # noqa: E402

DIAGNOSTICO = ROOT / 'output/integracao/crag/diagnostico_busca.jsonl'
DETALHE = ROOT / 'output/integracao/crag/citacoes_gabarito.jsonl'
RELATORIO = ROOT / 'reports/integracao/crag/citacoes_gabarito.json'
REMISSAO = re.compile(r'\bart(?:igo)?s?\.?\s*(\d{1,4}(?:\.\d{3})?(?:\s*-\s*[A-Z]{1,2})?)', re.IGNORECASE)
PERDIDAS = ('fora_do_reranker', 'fora_da_busca', 'cortada_na_cota')


def textos(rec, ids):
    from src.integracao.recuperacao import texto_precedente
    saida = []
    for aid, a in rec.artigos([i for i in ids if not i.startswith('TST-')]).items():
        saida.append(('legislacao', a['texto'], a['metadata']))
    for d in rec.precedentes([i for i in ids if i.startswith('TST-')]).values():
        saida.append(('precedentes', texto_precedente(d), {}))
    for reg, texto in rec.conexao.execute(
            "SELECT registro_id, string_agg(texto, ' ' ORDER BY chunk_id) FROM lex_jurisprudencia.embeddings "
            'WHERE dataset_id=%s AND registro_id = ANY(%s) GROUP BY registro_id', (rec.dataset_jurisprudencia, list(ids))).fetchall():
        saida.append(('jurisprudencia', texto, {}))
    return saida


def citado(item, citacoes_explicitas, remissoes):
    if item in citacoes_explicitas:
        return 'explicita'
    if item[0] == 'lei' and any(c[0] == 'artlei' and c[1] == item[1] for c in citacoes_explicitas):
        return 'explicita'
    if any(av.cobre(item, dict(fonte='legislacao', unidade='', metadata=m)) for m in remissoes):
        return 'remissao'
    return None


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    from src.integracao.recuperacao import Configuracao, Recuperador
    from src.storage.pgvector_store import load_database_url

    pedidos = {p['pergunta_id']: p for p in map(json.loads, open(av.EFETIVOS, encoding='utf-8')) if p.get('precisa_llm')}
    rec = Recuperador(load_database_url(ROOT / '.env.pgvector.local'), device='cpu', carregar_reranker=True)
    linhas, contagem, citadas_por_pergunta = [], collections.Counter(), []
    with open(DETALHE, 'w', encoding='utf-8') as saida:
        for d in map(json.loads, open(DIAGNOSTICO, encoding='utf-8')):
            explicitas, remissoes = set(), []
            p = pedidos[d['pergunta_id']]
            # as 9 fontes da v3.6: salvas na geração ou, quando não salvas, refeitas pela mesma busca (reproduz a v3.6)
            ids = p.get('fontes_escolha') or [u['unidade'] for u in rec.buscar(p['pergunta_sanitizada'], Configuracao())[0]]
            print(d['numero'], flush=True)
            for fonte, texto, meta in textos(rec, ids):
                explicitas |= {tuple(x) for x in av.gabarito(texto)}
                if fonte == 'legislacao':
                    remissoes += [dict(meta, artigo_ref=g._sem_pontos(m.group(1)).replace(' ', ''))
                                  for m in REMISSAO.finditer(texto)]
            n_citadas = len(explicitas) + len({(m.get('caminho_relativo'), m['artigo_ref']) for m in remissoes})
            citadas_por_pergunta.append(n_citadas)
            linha = dict(pergunta_id=d['pergunta_id'], numero=d['numero'], normas_citadas=n_citadas, itens=[])
            for x in d['itens']:
                item = tuple(x['item'])
                c = citado(item, explicitas, remissoes)
                linha['itens'].append(dict(item=x['item'], classe=x['classe'], citada=c))
                contagem[(x['classe'], c)] += 1
            saida.write(json.dumps(linha, ensure_ascii=False) + '\n')
            linhas.append(linha)
    rec.fechar()

    perdidas = [i for l in linhas for i in l['itens'] if i['classe'] in PERDIDAS]
    rel = dict(
        data='2026-12-09', perguntas=len(linhas), normas_perdidas=len(perdidas),
        perdidas_citadas_explicitamente=sum(1 for i in perdidas if i['citada'] == 'explicita'),
        perdidas_citadas_so_por_remissao=sum(1 for i in perdidas if i['citada'] == 'remissao'),
        perdidas_por_classe={k: dict(total=sum(1 for i in perdidas if i['classe'] == k),
                                     citadas=sum(1 for i in perdidas if i['classe'] == k and i['citada']))
                             for k in PERDIDAS},
        perguntas_com_alguma_perdida_recuperavel=sum(1 for l in linhas if any(i['classe'] in PERDIDAS and i['citada']
                                                                              for i in l['itens'])),
        normas_citadas_por_pergunta=dict(mediana=statistics.median(citadas_por_pergunta), maximo=max(citadas_por_pergunta)),
        entregues_que_tambem_sao_citadas=sum(1 for l in linhas for i in l['itens'] if i['classe'] == 'entregue' and i['citada']),
    )
    RELATORIO.write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(rel, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
