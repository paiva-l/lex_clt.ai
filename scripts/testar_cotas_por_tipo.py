"""Cotas por base conforme o tipo de pergunta: v3.7 candidata contra a v3.6 (2026-12-09).

As 3 bases continuam sendo consultadas sempre; só muda quantas fontes de cada base são entregues à escolha. Como a
cota só corta a lista de cada base depois do reranker, uma busca da v3.6 por pergunta basta para simular todas as
variantes (a variante v3_6 tem de reproduzir as fontes entregues de verdade, o que é conferido pergunta a pergunta).

Variantes (legislação, precedentes, jurisprudência); nas perguntas sobre processo, os precedentes ganham uma vaga:
  v3_6        3, 3, 3 em todas
  leg5        5, 3, 1   (processo: 5, 4, 1)
  leg6        6, 3, 1   (processo: 6, 4, 1)
Medidas, contra a revisão do advogado das 111 perguntas:
  normas do gabarito ("faltou") que chegam às fontes entregues;
  fontes que a v3.6 escolheu e o advogado aprovou (fonte certa: sim ou em parte) que continuam entregues;
  quantas fontes vão à escolha (o tamanho do pedido ao modelo).
Saídas: output/integracao/roteamento/cotas_por_tipo.jsonl (por pergunta, fora do Git) e
reports/integracao/roteamento/cotas_por_tipo.json (só números).
"""
import collections
import csv
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _carregar(nome, arquivo):
    spec = importlib.util.spec_from_file_location(nome, ROOT / arquivo)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


av = _carregar('avaliar_crag_busca', 'scripts/avaliar_crag_busca.py')
bt = _carregar('medir_bases_por_tipo', 'scripts/medir_bases_por_tipo.py')

DETALHE = ROOT / 'output/integracao/roteamento/cotas_por_tipo.jsonl'
RELATORIO = ROOT / 'reports/integracao/roteamento/cotas_por_tipo.json'
VARIANTES = {
    'v3_6': lambda tipo: dict(legislacao=3, precedentes=3, jurisprudencia=3),
    'leg5': lambda tipo: dict(legislacao=5, precedentes=4 if tipo == 'processo' else 3, jurisprudencia=1),
    'leg6': lambda tipo: dict(legislacao=6, precedentes=4 if tipo == 'processo' else 3, jurisprudencia=1),
}


def ranking_por_base(diag, fontes):
    """Unidades de cada base na ordem do reranker (fonte, unidade, metadata do primeiro chunk)."""
    saida = {f: [] for f in fontes}
    vistas = set()
    for c in diag['candidatos_detalhe']:
        if (c['fonte'], c['unidade']) not in vistas:
            vistas.add((c['fonte'], c['unidade']))
            saida[c['fonte']].append(c)
    return saida


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    from src.integracao.recuperacao import Configuracao, Recuperador
    from src.storage.pgvector_store import load_database_url

    revisao = {r['pergunta_id']: r for r in csv.DictReader(open(av.REVISAO, encoding='utf-8-sig'), delimiter=';')}
    pedidos = [p for p in map(json.loads, open(av.EFETIVOS, encoding='utf-8'))
               if p.get('precisa_llm') and p['pergunta_id'] in revisao]
    if len(sys.argv) > 1:
        pedidos = pedidos[:int(sys.argv[1])]
    rec = Recuperador(load_database_url(ROOT / '.env.pgvector.local'), device='cpu', carregar_reranker=True)
    config = Configuracao()
    linhas = []
    DETALHE.parent.mkdir(parents=True, exist_ok=True)
    with open(DETALHE, 'w', encoding='utf-8') as saida:
        for i, p in enumerate(pedidos, 1):
            r = revisao[p['pergunta_id']]
            tipo = bt.tipo(p['pergunta_sanitizada'])
            gab = av.gabarito(r['faltou'] or '') if r['fonte_estava'] in ('nao', 'em_parte') else []
            aprovadas = [f['unidade'] for f in p.get('fontes') or []] if r['fonte_estava'] in ('sim', 'em_parte') else []
            entregues, diag = rec.buscar(p['pergunta_sanitizada'], config)
            ranking = ranking_por_base(diag, config.fontes)
            linha = dict(pergunta_id=p['pergunta_id'], numero=r['numero'], tipo=tipo, fonte_estava=r['fonte_estava'],
                         gabarito=len(gab), aprovadas=len(aprovadas),
                         reproduz_v3_6={u['unidade'] for u in entregues} == {
                             x['unidade'] for f, q in VARIANTES['v3_6'](tipo).items() for x in ranking[f][:q]})
            for nome, cotas in VARIANTES.items():
                dados = [x for f, q in cotas(tipo).items() for x in ranking[f][:q]]
                ids = {x['unidade'] for x in dados}
                linha[nome] = dict(entregues=len(dados),
                                   gabarito_entregue=sum(1 for item in gab if any(av.cobre(item, x) for x in dados)),
                                   aprovadas_mantidas=sum(1 for u in aprovadas if u in ids))
            saida.write(json.dumps(linha, ensure_ascii=False) + '\n')
            saida.flush()
            linhas.append(linha)
            print(f"{i}/{len(pedidos)} {r['numero']:>3} {tipo:<9} " + ' '.join(
                f"{n}={linha[n]['gabarito_entregue']}/{len(gab)}·{linha[n]['aprovadas_mantidas']}/{len(aprovadas)}"
                for n in VARIANTES), flush=True)
    rec.fechar()

    def resumo(grupo):
        g = sum(l['gabarito'] for l in grupo)
        a = sum(l['aprovadas'] for l in grupo)
        return {n: dict(gabarito_entregue=f"{sum(l[n]['gabarito_entregue'] for l in grupo)}/{g}",
                        aprovadas_mantidas=f"{sum(l[n]['aprovadas_mantidas'] for l in grupo)}/{a}",
                        perguntas_com_alguma_norma_do_gabarito=sum(1 for l in grupo if l[n]['gabarito_entregue']),
                        fontes_entregues_media=round(sum(l[n]['entregues'] for l in grupo) / len(grupo), 2))
                for n in VARIANTES} | dict(perguntas=len(grupo),
                                           perguntas_com_gabarito=sum(1 for l in grupo if l['gabarito']))

    rel = dict(data='2026-12-09', perguntas=len(linhas),
               v3_6_reproduzida=f"{sum(l['reproduz_v3_6'] for l in linhas)}/{len(linhas)}",
               todas=resumo(linhas),
               por_tipo={t: resumo([l for l in linhas if l['tipo'] == t]) for t in ('definicao', 'direito', 'processo')
                         if any(l['tipo'] == t for l in linhas)})
    RELATORIO.parent.mkdir(parents=True, exist_ok=True)
    RELATORIO.write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(rel, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
