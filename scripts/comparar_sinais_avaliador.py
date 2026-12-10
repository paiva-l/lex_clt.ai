"""Qual sinal separa melhor as buscas boas das ruins, segundo o advogado? Avaliador do CRAG sem o reranker (2026-12-09).

Para cada uma das 111 perguntas, refaz a busca da v3.6 e calcula três sinais:
  reranker      nota máxima do reranker nas fontes entregues (o avaliador atual do CRAG);
  concordancia  quanto a busca por significado e a busca por palavras concordam: fração das 10 primeiras unidades de cada
                base que aparecem nas duas listas, na média das 3 bases;
  consenso      quantas fontes entregues citam a mesma norma que não foi entregue (o máximo entre as normas citadas).
Compara cada sinal com a coluna "a fonte estava?" da revisão do advogado (sim · em parte · não) pela AUC: a chance de o
sinal pôr uma pergunta "não" como pior que uma "sim" (0,5 = acaso, 1 = separa sempre). A conta é feita nas duas metades
das perguntas (sorteio fixo pelo id), para ver se o resultado se repete.
Para o consenso, mede também em que posição as normas do gabarito perdidas pela busca ficam na ordem das citações (mais
citadas primeiro).

Saídas: output/integracao/crag/sinais_avaliador.jsonl (por pergunta, fora do Git) e
reports/integracao/crag/sinais_avaliador.json (só números).
"""
import collections
import csv
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location('avaliar_crag_busca', ROOT / 'scripts/avaliar_crag_busca.py')
av = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(av)

from src.integracao import guardrails as g  # noqa: E402

DIAGNOSTICO = ROOT / 'output/integracao/crag/diagnostico_busca.jsonl'
DETALHE = ROOT / 'output/integracao/crag/sinais_avaliador.jsonl'
RELATORIO = ROOT / 'reports/integracao/crag/sinais_avaliador.json'
REMISSAO = re.compile(r'\bart(?:igo)?s?\.?\s*(\d{1,4}(?:\.\d{3})?(?:\s*-\s*[A-Z]{1,2})?)', re.IGNORECASE)
PERDIDAS = ('fora_do_reranker', 'fora_da_busca', 'cortada_na_cota')
TOPO = 10


def metade(pergunta_id):
    return int(hashlib.sha256(pergunta_id.encode()).hexdigest(), 16) % 2


def unidades_do_topo(rec, fonte, chunks):
    vistas = []
    for c in rec.conteudo([dict(fonte=fonte, chunk_id=c) for c in chunks]):
        if c['unidade'] not in vistas:
            vistas.append(c['unidade'])
    return vistas[:TOPO]


def concordancia(rec, pergunta, config):
    vetor = rec.vetor(pergunta)
    fracoes = {}
    for fonte in config.fontes:
        sem = unidades_do_topo(rec, fonte, rec.semantica(fonte, vetor, 4 * TOPO))
        lex = unidades_do_topo(rec, fonte, rec.lexical(fonte, pergunta, 4 * TOPO, config.lexical_modo, config.lexical_poda))
        fracoes[fonte] = len(set(sem) & set(lex)) / TOPO
    return fracoes


def citacoes(entregues):
    """Normas citadas nos textos entregues que não foram entregues: {chave: (nº de fontes que citam, ordem de aparição,
    pseudo-unidade para comparar com o gabarito)}."""
    entregues_leg = {(str((u.get('metadata') or {}).get('caminho_relativo') or ''),
                      g._normaliza_artigo((u.get('metadata') or {}).get('artigo_ref')))
                     for u in entregues if u['fonte'] == 'legislacao'}
    citantes, ordem, pseudo = collections.defaultdict(set), {}, {}
    for k, u in enumerate(entregues):
        texto = u.get('texto') or ''
        achadas = {}
        for item in av.gabarito(texto):
            item = tuple(item)
            if item[0] == 'lei' or any(av.cobre(item, e) for e in entregues):
                continue                      # lei inteira não é uma unidade; já entregue não conta
            achadas[item] = None
        if u['fonte'] == 'legislacao':
            caminho = str((u.get('metadata') or {}).get('caminho_relativo') or '')
            for m in REMISSAO.finditer(texto):
                artigo = g._normaliza_artigo(g._sem_pontos(m.group(1)).replace(' ', ''))
                if artigo and (caminho, artigo) not in entregues_leg:
                    achadas[('remissao', caminho, artigo)] = dict(caminho_relativo=caminho, artigo_ref=artigo)
        for chave, meta in achadas.items():
            citantes[chave].add(k)
            ordem.setdefault(chave, len(ordem))
            if meta:
                pseudo[chave] = meta
    return {c: (len(f), ordem[c], pseudo.get(c)) for c, f in citantes.items()}


def posicao_no_consenso(item, citadas):
    """Posição (1 = mais citada) da norma do gabarito na ordem das citações, ou None se não é citada."""
    ordenadas = sorted(citadas.items(), key=lambda kv: (-kv[1][0], kv[1][1]))
    for pos, (chave, (_, _, meta)) in enumerate(ordenadas, 1):
        if chave == item or (item[0] == 'lei' and chave[0] == 'artlei' and chave[1] == item[1]):
            return pos
        if meta and av.cobre(item, dict(fonte='legislacao', unidade='', metadata=meta)):
            return pos
    return None


def auc(ruins, boas):
    """Chance de uma pergunta ruim ter sinal maior que uma boa (empate conta meio)."""
    if not ruins or not boas:
        return None
    pares = sum((r > b) + 0.5 * (r == b) for r in ruins for b in boas)
    return round(pares / (len(ruins) * len(boas)), 3)


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    from src.integracao.recuperacao import Configuracao, Recuperador
    from src.storage.pgvector_store import load_database_url

    revisao = {r['pergunta_id']: r for r in csv.DictReader(open(av.REVISAO, encoding='utf-8-sig'), delimiter=';')}
    pedidos = [p for p in map(json.loads, open(av.EFETIVOS, encoding='utf-8'))
               if p.get('precisa_llm') and p['pergunta_id'] in revisao]
    diagnostico = {d['pergunta_id']: d for d in map(json.loads, open(DIAGNOSTICO, encoding='utf-8'))}
    if len(sys.argv) > 1:
        pedidos = pedidos[:int(sys.argv[1])]
    rec = Recuperador(load_database_url(ROOT / '.env.pgvector.local'), device='cpu', carregar_reranker=True)
    config = Configuracao()
    linhas = []
    DETALHE.parent.mkdir(parents=True, exist_ok=True)
    with open(DETALHE, 'w', encoding='utf-8') as saida:
        for i, p in enumerate(pedidos, 1):
            r = revisao[p['pergunta_id']]
            entregues, diag = rec.buscar(p['pergunta_sanitizada'], config)
            conc = concordancia(rec, diag['pergunta_busca'], config)
            citadas = citacoes(entregues)
            contagens = [n for n, _, _ in citadas.values()]
            perdidas = [tuple(x['item']) for x in diagnostico.get(p['pergunta_id'], {}).get('itens', [])
                        if x['classe'] in PERDIDAS]
            linha = dict(
                pergunta_id=p['pergunta_id'], numero=r['numero'], fonte_estava=r['fonte_estava'],
                metade=metade(p['pergunta_id']),
                reranker=round(max(u['escore'] for u in entregues), 4),
                reranker_por_base={f: round(max((u['escore'] for u in entregues if u['fonte'] == f), default=0), 4)
                                   for f in config.fontes},
                concordancia=round(sum(conc.values()) / len(conc), 3), concordancia_por_base=conc,
                consenso=max(contagens, default=0), normas_citadas_por_2_ou_mais=sum(1 for n in contagens if n >= 2),
                normas_citadas=len(citadas),
                perdidas=[dict(item=list(x), posicao_no_consenso=posicao_no_consenso(x, citadas)) for x in perdidas])
            saida.write(json.dumps(linha, ensure_ascii=False) + '\n')
            saida.flush()
            linhas.append(linha)
            print(f"{i}/{len(pedidos)} {r['numero']:>3} {r['fonte_estava']:<9} rr={linha['reranker']:.3f} "
                  f"conc={linha['concordancia']:.2f} cons={linha['consenso']}", flush=True)
    rec.fechar()

    # sinal orientado para "busca ruim": quanto maior, pior
    orientados = {'reranker': lambda l: -l['reranker'], 'concordancia': lambda l: -l['concordancia'],
                  'consenso': lambda l: l['consenso'],
                  'consenso_2_ou_mais': lambda l: l['normas_citadas_por_2_ou_mais'],
                  'reranker_legislacao': lambda l: -l['reranker_por_base']['legislacao'],
                  'concordancia_legislacao': lambda l: -l['concordancia_por_base']['legislacao']}
    grupos = collections.Counter(l['fonte_estava'] for l in linhas)
    resultado = {}
    for nome, f in orientados.items():
        resultado[nome] = {}
        for rotulo, conjunto in (('todas', linhas), ('metade_0', [l for l in linhas if l['metade'] == 0]),
                                 ('metade_1', [l for l in linhas if l['metade'] == 1])):
            sim = [f(l) for l in conjunto if l['fonte_estava'] == 'sim']
            resultado[nome][rotulo] = dict(
                nao_x_sim=auc([f(l) for l in conjunto if l['fonte_estava'] == 'nao'], sim),
                nao_ou_em_parte_x_sim=auc([f(l) for l in conjunto if l['fonte_estava'] in ('nao', 'em_parte')], sim))
    posicoes = [x['posicao_no_consenso'] for l in linhas for x in l['perdidas']]
    citadas_pos = [p for p in posicoes if p is not None]
    rel = dict(
        data='2026-12-09', perguntas=len(linhas), por_avaliacao=dict(grupos),
        auc=resultado,
        normas_perdidas=len(posicoes), perdidas_citadas=len(citadas_pos),
        perdidas_na_ordem_do_consenso={f'ate_{k}': sum(1 for p in citadas_pos if p <= k) for k in (1, 3, 6, 10, 20)},
        normas_citadas_por_pergunta_mediana=sorted(l['normas_citadas'] for l in linhas)[len(linhas) // 2],
    )
    RELATORIO.parent.mkdir(parents=True, exist_ok=True)
    RELATORIO.write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(rel, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
