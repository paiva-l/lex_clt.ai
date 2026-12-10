"""CRAG (Corrective RAG) nas 3 bases do LexIA: candidato à v3.7 (2026-12-09).

Motivação: na correção do advogado das 111 respostas da v3.6, a fonte certa não chegou ao modelo em 40 respostas e
chegou só em parte em 33; em cerca de 64 delas a norma que faltou está nas bases (relatório em
`reports/integracao/crag/`). O problema principal é a busca, não a falta de material.

Como no CRAG (Yan et al., 2024), um avaliador decide se a busca serviu e, se não serviu, uma correção busca de novo.
Diferenças, por decisão da usuária (2026-12-09):
  - o avaliador são as notas do reranker (`bge-reranker-v2-m3`) que a busca já calcula, sem chamada à LLM;
  - a correção busca só nas 3 bases (legislação, decisões, precedentes), nunca na web: o validador continua
    conferindo as mesmas fontes, com a mesma curadoria e as notas de vigência;
  - a entrega continua a da v3.6 (3 fontes por base, `Configuracao().entrega_por_fonte`), então o prompt, a escolha
    de até 2 fontes, o validador e a segunda passada não mudam.

Correções (`ESTRATEGIAS`), todas reordenadas pelo reranker com a pergunta inteira:
  - `ampliar`: mais candidatos de cada busca vão para o reranker (a v3.6 passa 10 por base);
  - `decompor`: cada parte da pergunta (frases e orações) é buscada separadamente;
  - `citacoes`: os artigos de código, leis e precedentes citados pelas fontes encontradas entram como candidatos
    (as decisões costumam citar o artigo que resolve a pergunta).
O módulo não altera `recuperacao.py`, que é parte da v3.6 congelada.
"""
from __future__ import annotations

import dataclasses
import re

from . import guardrails as g

ESTRATEGIAS = ('ampliar', 'decompor', 'citacoes')
AMPLIAR = dict(candidatos_por_busca=100, cota_por_fonte=30)
MIN_PALAVRAS_PARTE = 4
MAX_PARTES = 4
MAX_CITADAS = 6


def notas(entregues):
    """Maior nota do reranker por base, nas unidades entregues."""
    saida = {}
    for u in entregues:
        saida[u['fonte']] = max(saida.get(u['fonte'], float('-inf')), u.get('escore', float('-inf')))
    return saida


def avaliar(entregues, limiar_correta, limiar_incorreta):
    """'correta', 'ambigua' ou 'incorreta' pela melhor nota entre as bases (CRAG, seção 3.2)."""
    melhor = max(notas(entregues).values(), default=float('-inf'))
    if melhor >= limiar_correta:
        return 'correta'
    return 'incorreta' if melhor < limiar_incorreta else 'ambigua'


def partes_da_pergunta(pergunta):
    """Frases e orações da pergunta com pelo menos `MIN_PALAVRAS_PARTE` palavras (no máximo `MAX_PARTES`). Com uma
    parte só, não há o que decompor: devolve [] (a busca dela seria a da pergunta inteira)."""
    pedacos = re.split(r'[?!.;\n]+|,\s*(?:e|mas|ou|porque|pois|se|quando)\s+|\s+(?:e também|além disso)\s+', pergunta)
    partes = []
    for p in (x.strip(' ,') for x in pedacos):
        if len(p.split()) >= MIN_PALAVRAS_PARTE and p not in partes:
            partes.append(p)
    return partes[:MAX_PARTES] if len(partes) > 1 else []


def _candidatos_citados(rec, unidades):
    """Candidatos (formato de `Recuperador.conteudo`) das normas citadas no texto das unidades encontradas."""
    from .complementar import BuscaComplementar
    busca = BuscaComplementar(rec)
    citadas = []
    for u in unidades:
        texto = u.get('texto') or ' '.join(c.get('texto') or '' for c in u.get('chunks', []))
        citadas += [('codigo', c, a) for c, a in sorted(g.artigos_de_codigo(texto))]
        citadas += [(t, n, None) for t, n in sorted(g.normas_citadas(texto)) if t != 'lei']
    vistas, saida = set(), []
    for chave in citadas:
        if chave in vistas or len(saida) >= MAX_CITADAS:
            continue
        vistas.add(chave)
        tipo, a, b = chave
        try:
            unidade = busca.artigo_de_codigo(a, b) if tipo == 'codigo' else busca.precedente(tipo, a)
        except Exception:
            unidade = None
        if unidade is not None:
            saida.append(dict(fonte=unidade['fonte'], chunk_id=f"citada:{unidade['unidade']}", rrf=0.0,
                              texto=unidade['texto'], unidade=unidade['unidade'], metadata=unidade['metadata']))
    return saida


def _entregar(rec, pergunta, candidatos, config):
    """Reordena pelo reranker com a pergunta inteira e entrega como `Recuperador.buscar` (mesma lógica de unidade e
    de cotas por base). Devolve as unidades entregues."""
    from .recuperacao import alerta_lei_posterior, texto_precedente
    unicos = {}
    for c in candidatos:
        unicos.setdefault((c['fonte'], c['chunk_id']), c)
    candidatos = list(unicos.values())
    rec.reranker.max_length = config.reranker_max_length or rec._max_length_original
    escores = rec.reranker.predict([(pergunta, c['texto']) for c in candidatos], show_progress_bar=False)
    for c, s in zip(candidatos, escores):
        c['rerank'] = float(s)
    candidatos.sort(key=lambda c: (-c['rerank'], c['chunk_id']))
    unidades, vistas = [], {}
    for posicao, c in enumerate(candidatos, 1):
        chave = (c['fonte'], c['unidade'])
        if chave in vistas:
            vistas[chave]['chunks'].append(c)
            continue
        u = dict(fonte=c['fonte'], unidade=c['unidade'], posicao_chunk=posicao, chunks=[c], escore=c['rerank'])
        vistas[chave] = u
        unidades.append(u)
    entregues = [u for f in config.fontes for u in [x for x in unidades if x['fonte'] == f][:config.entrega_por_fonte.get(f, 0)]]
    artigos = rec.artigos([u['unidade'] for u in entregues if u['fonte'] == 'legislacao'])
    registros = rec.precedentes([u['unidade'] for u in entregues if u['fonte'] == 'precedentes']) \
        if any(u['fonte'] == 'precedentes' for u in entregues) else {}
    for u in entregues:
        if u['fonte'] == 'legislacao':
            a = artigos.get(u['unidade'])
            u['texto'] = a['texto'] if a else u['chunks'][0]['texto']
            u['metadata'] = a['metadata'] if a else u['chunks'][0]['metadata']
        elif u['fonte'] == 'precedentes':
            d = registros[u['unidade']]
            u['texto'] = texto_precedente(d, com_lei_posterior=config.alerta_lei_posterior)
            u['metadata'] = dict(nome_citacao=d['nome_citacao'], tipo=d['tipo'], titulo=d['titulo'],
                                 situacao=d['situacao'], alerta_vigencia=d.get('alerta_vigencia'),
                                 alerta_lei_posterior=alerta_lei_posterior(d.get('id')) if config.alerta_lei_posterior else None,
                                 item_encontrado=(u['chunks'][0].get('metadata') or {}).get('item'),
                                 data_referencia=(d.get('fonte') or {}).get('data_referencia'))
        else:
            u['texto'] = u['chunks'][0]['texto']
            u['metadata'] = u['chunks'][0]['metadata']
    return entregues, unidades


def buscar_corrigida(rec, pergunta, config, estrategias=ESTRATEGIAS, entregues_originais=()):
    """Busca corrigida: candidatos da busca da v3.6 mais os das correções pedidas, reordenados juntos.
    Devolve (entregues, diagnóstico)."""
    if config.expandir_sinonimos:
        from .sinonimos import expandir
        pergunta = expandir(pergunta)
    vetor = rec.vetor(pergunta)
    candidatos = []
    base = dataclasses.replace(config, **AMPLIAR) if 'ampliar' in estrategias else config
    for fonte in config.fontes:
        candidatos += rec.candidatos_fonte(fonte, pergunta, base, vetor)
    partes = partes_da_pergunta(pergunta) if 'decompor' in estrategias else []
    for parte in partes:
        v = rec.vetor(parte)
        for fonte in config.fontes:
            candidatos += rec.candidatos_fonte(fonte, parte, config, v)
    candidatos = rec.conteudo(candidatos)
    citados = _candidatos_citados(rec, list(entregues_originais)) if 'citacoes' in estrategias else []
    entregues, unidades = _entregar(rec, pergunta, candidatos + citados, config)
    return entregues, dict(estrategias=list(estrategias), partes=len(partes), citados=len(citados),
                          candidatos=len(candidatos) + len(citados), unidades=len(unidades))


def buscar(rec, pergunta, config, limiar_correta, limiar_incorreta, estrategias=ESTRATEGIAS):
    """Busca da v3.7: a da v3.6 e, se o avaliador não a der por correta, a busca corrigida.
    Devolve (entregues, diagnóstico com a confiança e as notas)."""
    entregues, diag = rec.buscar(pergunta, config)
    confianca = avaliar(entregues, limiar_correta, limiar_incorreta)
    diag = dict(diag, crag=dict(confianca=confianca, notas=notas(entregues), corrigida=False))
    if confianca == 'correta':
        return entregues, diag
    novos, d = buscar_corrigida(rec, pergunta, config, estrategias, entregues)
    diag['crag'].update(corrigida=True, notas_corrigida=notas(novos), **d)
    return novos, diag
