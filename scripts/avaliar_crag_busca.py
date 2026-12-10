"""Mede o CRAG (src/integracao/crag.py) contra a busca da v3.6 nas 111 perguntas revisadas pelo advogado (2026-12-09).

Gabarito: as normas que o advogado escreveu no campo "faltou" (artigos de código, artigos de lei, leis, súmulas, OJs
e temas), nas respostas em que ele marcou "a fonte estava?" = não ou em parte. Uma norma conta como entregue se está
entre as 9 fontes da busca (3 por base), como unidade: o artigo, a lei ou o precedente.

  python scripts/avaliar_crag_busca.py                 # todas as estratégias
  python scripts/avaliar_crag_busca.py --limite 10     # fumaça

Saídas:
  output/integracao/crag/detalhe_busca.jsonl    por pergunta (fica fora do Git: tem os ids das perguntas protegidas)
  reports/integracao/crag/avaliacao_busca.json  só números agregados
"""
import argparse
import collections
import csv
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.integracao import crag  # noqa: E402
from src.integracao import guardrails as g  # noqa: E402

EFETIVOS = ROOT / 'output/kaggle/geracao_v3_6_insistencia_efetivos/dataset/pedidos.jsonl'
REVISAO = ROOT / 'output/integracao/revisao_advogado/correcao_advogado_v3_6_dr_evandro_pereira.csv'
DETALHE = ROOT / 'output/integracao/crag/detalhe_busca.jsonl'
RELATORIO = ROOT / 'reports/integracao/crag/avaliacao_busca.json'
VARIANTES = {
    'v3_6': None,
    'ampliar': ('ampliar',),
    'decompor': ('decompor',),
    'citacoes': ('citacoes',),
    'crag_completo': crag.ESTRATEGIAS,
}
ARTIGO_DE_LEI = re.compile(r'\bart(?:igo)?s?\.?\s*(?P<art>\d+(?:-[A-Z])?)\s*[ºo°]?[^.;\n]{0,40}?\b(?:da|na|pela)\s+'
                           r'(?:lei(?:\s+complementar)?|lc)\s*(?:n[º°o.]*\s*)?(?P<lei>\d{1,2}\.\d{3}|\d{1,5})', re.I)


def gabarito(faltou):
    """Normas citadas no "faltou": tuplas ('codigo', CLT, 477) · ('artlei', 8213, 29-A) · ('lei', 8213) · ('sumula', 338)…"""
    itens = {('codigo', c, a) for c, a in g.artigos_de_codigo(faltou)}
    arts = {(g._sem_pontos(m.group('lei')), m.group('art').upper()) for m in ARTIGO_DE_LEI.finditer(faltou)}
    itens |= {('artlei', lei, art) for lei, art in arts}
    for tipo, numero in g.normas_citadas(faltou):
        if tipo != 'lei':
            itens.add((tipo, numero))
        elif numero not in {l for l, _ in arts}:
            itens.add(('lei', numero))
    return sorted(itens)


def cobre(item, u):
    """A unidade entregue `u` (formato de `Recuperador.buscar`) é a norma `item` do gabarito?"""
    meta = u.get('metadata') or {}
    if u['fonte'] == 'legislacao':
        caminho, artigo = str(meta.get('caminho_relativo') or ''), g._normaliza_artigo(meta.get('artigo_ref'))
        if item[0] == 'codigo':
            return g.CODIGOS[item[1]][0] in caminho and artigo == item[2]
        if item[0] == 'artlei':
            return f'-{item[1]}-' in caminho and artigo == item[2]
        return item[0] == 'lei' and f'-{item[1]}-' in caminho
    if u['fonte'] == 'precedentes':
        uid = u['unidade']
        return {'sumula': uid == f'TST-SUM-{item[1]}' if item[0] == 'sumula' else False,
                'tema': uid == f'TST-IRR-{item[1]}' if item[0] == 'tema' else False,
                'oj': bool(re.fullmatch(rf'TST-OJ-[A-Z0-9-]+-{item[1]}', uid)) if item[0] == 'oj' else False}.get(item[0], False)
    return False


def resumo(linhas, variante):
    com_gab = [l for l in linhas if l['gabarito']]
    itens = sum(len(l['gabarito']) for l in com_gab)
    achados = sum(l[variante]['achados'] for l in com_gab)
    alguma = sum(1 for l in com_gab if l[variante]['achados'])
    return dict(perguntas_com_gabarito=len(com_gab), normas_no_gabarito=itens, normas_entregues=achados,
                recall_normas=round(achados / itens, 3) if itens else None,
                perguntas_com_alguma_norma=alguma,
                segundos_medios=round(sum(l[variante]['segundos'] for l in linhas) / len(linhas), 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limite', type=int)
    ap.add_argument('--variantes', default=','.join(VARIANTES))
    a = ap.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')

    from src.integracao.recuperacao import Configuracao, Recuperador
    from src.storage.pgvector_store import load_database_url

    revisao = {r['pergunta_id']: r for r in csv.DictReader(open(REVISAO, encoding='utf-8-sig'), delimiter=';')}
    pedidos = [json.loads(l) for l in open(EFETIVOS, encoding='utf-8')]
    pedidos = [p for p in pedidos if p.get('precisa_llm') and p['pergunta_id'] in revisao][:a.limite]
    variantes = [v for v in a.variantes.split(',') if v]
    rec = Recuperador(load_database_url(ROOT / '.env.pgvector.local'), device='cpu', carregar_reranker=True)
    config = Configuracao()
    DETALHE.parent.mkdir(parents=True, exist_ok=True)
    linhas = []
    with open(DETALHE, 'w', encoding='utf-8') as saida:
        for i, p in enumerate(pedidos, 1):
            r = revisao[p['pergunta_id']]
            gab = gabarito(r['faltou'] or '') if r['fonte_estava'] in ('nao', 'em_parte') else []
            linha = dict(pergunta_id=p['pergunta_id'], numero=r['numero'], fonte_estava=r['fonte_estava'],
                         avaliacao=r['avaliacao'], gabarito=[list(x) for x in gab])
            originais = None
            escolhidas = [u for u in (p.get('escolhidas_unidades') or []) if u] or [p['fontes'][i]['unidade'] for i in range(len(p.get('fontes') or []))]
            linha['escolhidas'] = len(escolhidas)
            for v in variantes:
                t0 = time.monotonic()
                if VARIANTES[v] is None:
                    entregues, _ = rec.buscar(p['pergunta_sanitizada'], config)
                    originais = entregues
                    gravadas = list(p.get('fontes_escolha') or [])     # as 9 fontes que a busca da v3.6 entregou
                    extra = dict(reproduz_v3_6=sorted(u['unidade'] for u in entregues) == sorted(gravadas))
                else:
                    if originais is None:
                        originais, _ = rec.buscar(p['pergunta_sanitizada'], config)
                    entregues, d = crag.buscar_corrigida(rec, p['pergunta_sanitizada'], config, VARIANTES[v], originais)
                    extra = dict(partes=d['partes'], citados=d['citados'], candidatos=d['candidatos'])
                achados = [list(x) for x in gab if any(cobre(x, u) for u in entregues)]
                # fontes que a v3.6 escolheu (até 2): com fonte_estava = sim, o advogado disse que eram as certas
                mantidas = sum(1 for e in escolhidas if e in {u['unidade'] for u in entregues})
                linha[v] = dict(achados=len(achados), normas_achadas=achados, escolhidas_mantidas=mantidas, notas=crag.notas(entregues),
                                unidades=[u['unidade'] for u in entregues],
                                segundos=round(time.monotonic() - t0, 2), **extra)
            saida.write(json.dumps(linha, ensure_ascii=False) + '\n')
            saida.flush()
            linhas.append(linha)
            print(f'{i}/{len(pedidos)} {r["numero"]:>3} {r["fonte_estava"] or "-":<8} gab={len(gab)} ' +
                  ' '.join(f'{v}={linha[v]["achados"]}' for v in variantes), flush=True)

    rel = dict(data='2026-12-09', perguntas=len(linhas), gabarito='normas do campo "faltou" (fonte_estava = nao ou em_parte)',
               reproduz_v3_6=sum(1 for l in linhas if l.get('v3_6', {}).get('reproduz_v3_6')) if 'v3_6' in variantes else None,
               variantes={v: resumo(linhas, v) for v in variantes},
               escolhidas_mantidas_fonte_estava_sim={v: [sum(l[v]['escolhidas_mantidas'] for l in linhas if l['fonte_estava'] == 'sim'), sum(l['escolhidas'] for l in linhas if l['fonte_estava'] == 'sim')] for v in variantes},
               por_fonte_estava={fe: {v: resumo([l for l in linhas if l['fonte_estava'] == fe], v) for v in variantes}
                                 for fe in ('nao', 'em_parte')})
    if 'v3_6' in variantes:
        # Para calibrar o avaliador: a melhor nota do reranker na busca da v3.6, pelo que o advogado marcou.
        rel['melhor_nota_v3_6_por_fonte_estava'] = {
            fe: sorted(round(max(l['v3_6']['notas'].values(), default=-99), 2) for l in linhas if l['fonte_estava'] == fe)
            for fe in ('sim', 'em_parte', 'nao')}
    RELATORIO.parent.mkdir(parents=True, exist_ok=True)
    RELATORIO.write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(rel['variantes'], ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
