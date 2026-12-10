"""De qual base vem a resposta certa, por tipo de pergunta? Medição para priorizar bases na v3.7 candidata (2026-12-09).

Classifica as 111 perguntas da revisão do advogado (v3.6) por regras simples em três tipos:
  definicao  "o que é", "o que significa", "qual a diferença", "para que serve"…;
  processo   ação, audiência, recurso, sentença, prazo para entrar com a ação, advogado, provas…;
  direito    o resto (tenho direito, a empresa pode, quanto recebo…).
Para cada pergunta, as bases úteis são:
  - das normas que o advogado disse que faltaram ("faltou"): artigo de lei → legislação; súmula, OJ, tema → precedentes;
  - das 2 fontes que a v3.6 escolheu, quando o advogado disse que a fonte estava certa (sim) ou em parte (em_parte).
Saídas: output/integracao/roteamento/bases_por_tipo.jsonl (por pergunta, fora do Git) e
reports/integracao/roteamento/bases_por_tipo.json (só números).
"""
import collections
import csv
import importlib.util
import json
import re
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location('avaliar_crag_busca', ROOT / 'scripts/avaliar_crag_busca.py')
av = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(av)

DETALHE = ROOT / 'output/integracao/roteamento/bases_por_tipo.jsonl'
RELATORIO = ROOT / 'reports/integracao/roteamento/bases_por_tipo.json'
BASES = ('legislacao', 'jurisprudencia', 'precedentes')

DEFINICAO = re.compile(r'^\W*(o que (e|sao|significa|quer dizer)|qual (e )?a diferenca|para que serve|o que se entende|'
                       r'como (se )?define|qual o significado|que e )')
PROCESSO = re.compile(r'\b(processo|acao|reclamacao trabalhista|reclamatoria|audiencia|recurso|recorrer|sentenca|'
                      r'acordao|juiz|juiza|vara|tribunal|justica do trabalho|advogad|peticao|testemunha|prova|pericia|'
                      r'custas|execucao|penhora|entrar na justica|processar|ajuizar|prescricao|prescreve|'
                      r'acordo judicial|honorarios|defensoria|atermacao)')


def _base(texto):
    t = unicodedata.normalize('NFD', (texto or '').lower())
    return ''.join(c for c in t if unicodedata.category(c) != 'Mn')


def tipo(pergunta):
    p = _base(pergunta)
    if DEFINICAO.search(p):
        return 'definicao'
    if PROCESSO.search(p):
        return 'processo'
    return 'direito'


def base_do_item(item):
    return 'precedentes' if item[0] in ('sumula', 'oj', 'tema') else 'legislacao'


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    revisao = {r['pergunta_id']: r for r in csv.DictReader(open(av.REVISAO, encoding='utf-8-sig'), delimiter=';')}
    pedidos = [p for p in map(json.loads, open(av.EFETIVOS, encoding='utf-8'))
               if p.get('precisa_llm') and p['pergunta_id'] in revisao]
    linhas = []
    DETALHE.parent.mkdir(parents=True, exist_ok=True)
    with open(DETALHE, 'w', encoding='utf-8') as saida:
        for p in pedidos:
            r = revisao[p['pergunta_id']]
            gab = av.gabarito(r['faltou'] or '')
            do_gabarito = collections.Counter(base_do_item(i) for i in gab)
            escolhidas = collections.Counter(f['fonte'] for f in p.get('fontes') or []) \
                if r['fonte_estava'] in ('sim', 'em_parte') else collections.Counter()
            uteis = set(do_gabarito) | set(escolhidas)
            linha = dict(pergunta_id=p['pergunta_id'], numero=r['numero'], tipo=tipo(p['pergunta_sanitizada']),
                         fonte_estava=r['fonte_estava'], normas_gabarito=dict(do_gabarito),
                         escolhidas_aprovadas=dict(escolhidas), bases_uteis=sorted(uteis))
            saida.write(json.dumps(linha, ensure_ascii=False) + '\n')
            linhas.append(linha)

    rel = dict(data='2026-12-09', perguntas=len(linhas), por_tipo={})
    for t in ('definicao', 'direito', 'processo'):
        grupo = [l for l in linhas if l['tipo'] == t]
        com_base = [l for l in grupo if l['bases_uteis']]
        rel['por_tipo'][t] = dict(
            perguntas=len(grupo), com_alguma_base_util=len(com_base),
            perguntas_que_usam={b: sum(1 for l in com_base if b in l['bases_uteis']) for b in BASES},
            so_uma_base={b: sum(1 for l in com_base if l['bases_uteis'] == [b]) for b in BASES},
            mais_de_uma_base=sum(1 for l in com_base if len(l['bases_uteis']) > 1),
            normas_do_gabarito_por_base=dict(sum((collections.Counter(l['normas_gabarito']) for l in grupo),
                                                 collections.Counter())),
            fontes_aprovadas_por_base=dict(sum((collections.Counter(l['escolhidas_aprovadas']) for l in grupo),
                                               collections.Counter())),
            avaliacao=dict(collections.Counter(l['fonte_estava'] or 'sem_avaliacao' for l in grupo)))
    RELATORIO.parent.mkdir(parents=True, exist_ok=True)
    RELATORIO.write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(rel, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
