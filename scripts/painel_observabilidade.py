"""Painel de observabilidade da Lexo.AI, a partir dos registros locais (sem texto de pergunta nem IP).

Junta, por dia e por versão do motor:
  - **uso:** perguntas, ações da Triagem (responder, resposta fixa, risco imediato…), casos sensíveis;
  - **qualidade (eval online):** aprovadas, resposta segura, frases reprovadas por motivo, erros;
  - **latência:** p50 e p95 do tempo total e de cada etapa (pesquisa, análise, comunicação, validação), espera por
    limite por minuto do provedor (429), perguntas que foram ao modelo de reserva (transbordo), chamadas por modelo;
  - **custo:** tokens por dia, por pergunta (mediana e maior) e fração de um limite diário, se informado;
  - **avaliação do público:** votos sim/não, taxa de "ajudou" e motivos do "não", por versão;
  - **documentos:** leituras por status, origem (nativo/OCR) e tempo;
  - **abuso:** recusas e sinais por tipo.

Lê `logs/lexia_registro.jsonl`, `logs/avaliacoes.jsonl`, `logs/documentos.jsonl` e `logs/abuso.jsonl` (ou os
caminhos das variáveis LEXIA_REGISTRO*). Mostra no terminal e grava uma página HTML local, sem nada de fora:

  python scripts/painel_observabilidade.py                     # últimos 7 dias; grava logs/painel.html
  python scripts/painel_observabilidade.py --dias 30 --limite-tokens-dia 500000
  python scripts/painel_observabilidade.py --sem-html

Os registros só têm a data (sem hora), então tudo é agregado por dia.
"""
from __future__ import annotations

import argparse
import html
import json
import math
import os
import statistics
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ETAPAS = ('pesquisa', 'analise', 'comunicacao', 'validacao')
NOMES_ACAO = {'responder': 'respondida', 'orientar_sem_aconselhar': 'caso concreto', 'institucional': 'sobre o app',
              'consulta_individual': 'consulta individual', 'fora_escopo': 'fora do escopo',
              'outra_jurisdicao': 'outro país', 'risco_imediato': 'risco imediato'}


def ler(caminho, inicio):
    caminho = Path(caminho)
    if not caminho.exists():
        return []
    linhas = []
    with caminho.open(encoding='utf-8') as f:
        for linha in f:
            try:
                reg = json.loads(linha)
            except ValueError:
                continue
            if isinstance(reg, dict) and reg.get('data', '') >= inicio:
                linhas.append(reg)
    return linhas


def pct(valores, p):
    """Percentil p (0–100) pelo método do vizinho mais próximo; None sem valores."""
    v = sorted(x for x in valores if x is not None)
    if not v:
        return None
    return v[min(len(v) - 1, max(0, math.ceil(p / 100 * len(v)) - 1))]


def resumir_perguntas(regs, limite_tokens_dia=0):
    por_dia = defaultdict(list)
    for r in regs:
        if 'versao' in r and 'pergunta_sha256' in r:
            por_dia[r['data']].append(r)
    dias = []
    for data in sorted(por_dia):
        rs = por_dia[data]
        etapas = defaultdict(list)
        espera, reprovacoes, modelos = [], Counter(), Counter()
        transbordos = 0
        for r in rs:
            for m in r.get('rastro') or []:
                if m.get('de') in ETAPAS and m.get('ms') is not None:
                    etapas[m['de']].append(m['ms'] / 1000)
                if m.get('llm'):
                    espera.append(m['llm'].get('espera_429') or 0)
                    modelos[m['llm'].get('modelo') or '?'] += 1
                for motivo in (m.get('reprovadas') or {}).values():
                    reprovacoes[(motivo or 'sem motivo').split(':')[0][:60]] += 1
            transbordos += any((m.get('llm') or {}).get('transbordo') for m in r.get('rastro') or [])
        com_llm = [r['tokens'] for r in rs if r.get('tokens')]
        dias.append(dict(
            data=data, perguntas=len(rs), versoes=dict(Counter(r['versao'] for r in rs)),
            acoes=dict(Counter(NOMES_ACAO.get(r.get('acao'), r.get('acao') or '?') for r in rs)),
            status=dict(Counter(r.get('status') or '?' for r in rs)),
            erros=sum(1 for r in rs if r.get('erro')),
            casos_sensiveis=dict(Counter(c for r in rs for c in r.get('casos_sensiveis') or [])),
            latencia=dict(p50=pct([r.get('segundos') for r in rs if r.get('status') != 'fixa'], 50),
                          p95=pct([r.get('segundos') for r in rs if r.get('status') != 'fixa'], 95)),
            etapas={e: dict(p50=pct(v, 50), p95=pct(v, 95)) for e, v in etapas.items()},
            espera_429=dict(total=round(sum(espera), 1), chamadas_com_espera=sum(1 for x in espera if x)),
            transbordo=transbordos, modelos=dict(modelos),
            reprovacoes=dict(reprovacoes.most_common(5)),
            tokens=dict(total=sum(com_llm), com_llm=len(com_llm),
                        mediana=int(statistics.median(com_llm)) if com_llm else 0, maior=max(com_llm, default=0),
                        fracao_limite=round(sum(com_llm) / limite_tokens_dia, 3) if limite_tokens_dia else None)))
    return dias


def resumir_avaliacoes(regs):
    por_versao = defaultdict(lambda: dict(sim=0, nao=0, motivos=Counter()))
    for r in regs:
        if r.get('evento') != 'avaliacao':
            continue
        v = por_versao[r.get('versao') or '?']
        v['sim' if r.get('voto') == 'sim' else 'nao'] += 1
        if r.get('voto') == 'nao':
            v['motivos'][r.get('motivo') or 'sem motivo'] += 1
    return {versao: dict(sim=v['sim'], nao=v['nao'], ajudou=round(v['sim'] / (v['sim'] + v['nao']), 3),
                         motivos=dict(v['motivos'])) for versao, v in sorted(por_versao.items())}


def resumir_documentos(regs):
    regs = [r for r in regs if r.get('evento') == 'documento']
    tempos = [r['segundos'] for r in regs if r.get('segundos') is not None]
    return dict(leituras=len(regs), status=dict(Counter(r.get('status') for r in regs)),
                origem=dict(Counter(r.get('origem') for r in regs if r.get('origem'))),
                p50=pct(tempos, 50), p95=pct(tempos, 95))


def resumir_abuso(regs):
    return dict(Counter(r.get('evento') for r in regs if r.get('evento')))


def montar(dias=7, limite_tokens_dia=0, hoje=None, caminhos=None):
    inicio = ((hoje or date.today()) - timedelta(days=dias - 1)).isoformat()
    c = caminhos or {}
    return dict(
        periodo=dict(inicio=inicio, dias=dias),
        perguntas=resumir_perguntas(ler(c.get('registro', ROOT / 'logs/lexia_registro.jsonl'), inicio), limite_tokens_dia),
        avaliacoes=resumir_avaliacoes(ler(c.get('avaliacoes', ROOT / 'logs/avaliacoes.jsonl'), inicio)),
        documentos=resumir_documentos(ler(c.get('documentos', ROOT / 'logs/documentos.jsonl'), inicio)),
        abuso=resumir_abuso(ler(c.get('abuso', ROOT / 'logs/abuso.jsonl'), inicio)))


# --- saída ----------------------------------------------------------------------------------------------------------
def _s(x):
    return '—' if x is None else (f'{x:.1f}' if isinstance(x, float) else str(x))


def _contagem(d):
    return ', '.join(f'{k}: {v}' for k, v in d.items()) or '—'


def texto(p):
    linhas = [f"Lexo.AI — painel de {p['periodo']['inicio']} ({p['periodo']['dias']} dias)", '']
    linhas.append('Perguntas por dia')
    linhas.append(f"{'data':10}  {'perg.':>5}  {'aprov.':>6}  {'segura':>6}  {'fixa':>4}  {'erros':>5}  "
                  f"{'p50 s':>6}  {'p95 s':>6}  {'tokens':>8}  {'429 s':>6}")
    for d in p['perguntas']:
        st = d['status']
        linhas.append(f"{d['data']:10}  {d['perguntas']:5}  {st.get('aprovada', 0):6}  {st.get('resposta_segura', 0):6}  "
                      f"{st.get('fixa', 0):4}  {d['erros']:5}  {_s(d['latencia']['p50']):>6}  {_s(d['latencia']['p95']):>6}  "
                      f"{d['tokens']['total']:8}  {_s(d['espera_429']['total']):>6}")
    if p['perguntas']:
        ultimo = p['perguntas'][-1]
        linhas += ['', f"Último dia ({ultimo['data']})",
                   f"  ações: {_contagem(ultimo['acoes'])}",
                   f"  chamadas por modelo: {_contagem(ultimo['modelos'])}; perguntas com transbordo: {ultimo['transbordo']}",
                   f"  etapas (p50/p95 s): " + (', '.join(f"{e} {_s(v['p50'])}/{_s(v['p95'])}" for e, v in ultimo['etapas'].items()) or '—'),
                   f"  frases reprovadas: {_contagem(ultimo['reprovacoes'])}",
                   f"  casos sensíveis: {_contagem(ultimo['casos_sensiveis'])}"]
    linhas += ['', 'Avaliação do público (por versão)']
    for versao, a in p['avaliacoes'].items():
        linhas.append(f"  {versao}: {a['sim']} sim, {a['nao']} não ({a['ajudou']:.0%} ajudou); motivos do não: {_contagem(a['motivos'])}")
    if not p['avaliacoes']:
        linhas.append('  nenhuma avaliação no período')
    doc = p['documentos']
    linhas += ['', f"Documentos: {doc['leituras']} leituras ({_contagem(doc['status'])}); origem {_contagem(doc['origem'])}; "
                   f"p50 {_s(doc['p50'])} s, p95 {_s(doc['p95'])} s",
               f"Abuso: {_contagem(p['abuso'])}"]
    return '\n'.join(linhas)


def pagina(p):
    e = html.escape

    def tabela(cabecalho, linhas):
        th = ''.join(f'<th>{e(c)}</th>' for c in cabecalho)
        tr = ''.join('<tr>' + ''.join(f'<td>{e(_s(c) if not isinstance(c, str) else c)}</td>' for c in l) + '</tr>' for l in linhas)
        return f'<table><thead><tr>{th}</tr></thead><tbody>{tr or "<tr><td colspan=99>sem dados</td></tr>"}</tbody></table>'

    dias = p['perguntas']
    secoes = [
        ('Perguntas e qualidade', tabela(
            ['Data', 'Perguntas', 'Aprovadas', 'Resposta segura', 'Fixas', 'Erros', 'Versões'],
            [[d['data'], d['perguntas'], d['status'].get('aprovada', 0), d['status'].get('resposta_segura', 0),
              d['status'].get('fixa', 0), d['erros'], _contagem(d['versoes'])] for d in dias])),
        ('Latência (segundos)', tabela(
            ['Data', 'Total p50', 'Total p95'] + [f'{x} p50/p95' for x in ETAPAS] + ['Espera 429', 'Chamadas com espera', 'Transbordo', 'Chamadas por modelo'],
            [[d['data'], d['latencia']['p50'], d['latencia']['p95']]
             + [f"{_s((d['etapas'].get(x) or {}).get('p50'))} / {_s((d['etapas'].get(x) or {}).get('p95'))}" for x in ETAPAS]
             + [d['espera_429']['total'], d['espera_429']['chamadas_com_espera'], d['transbordo'], _contagem(d['modelos'])]
             for d in dias])),
        ('Custo (tokens)', tabela(
            ['Data', 'Total', 'Perguntas com LLM', 'Mediana', 'Maior', 'Do limite diário'],
            [[d['data'], d['tokens']['total'], d['tokens']['com_llm'], d['tokens']['mediana'], d['tokens']['maior'],
              f"{d['tokens']['fracao_limite']:.0%}" if d['tokens']['fracao_limite'] is not None else '—'] for d in dias])),
        ('Triagem e casos sensíveis', tabela(
            ['Data', 'Ações', 'Casos sensíveis', 'Frases reprovadas (motivos)'],
            [[d['data'], _contagem(d['acoes']), _contagem(d['casos_sensiveis']), _contagem(d['reprovacoes'])] for d in dias])),
        ('Avaliação do público', tabela(
            ['Versão', 'Sim', 'Não', 'Ajudou', 'Motivos do não'],
            [[v, a['sim'], a['nao'], f"{a['ajudou']:.0%}", _contagem(a['motivos'])] for v, a in p['avaliacoes'].items()])),
        ('Documentos e abuso', tabela(
            ['Leituras', 'Status', 'Origem', 'p50 s', 'p95 s', 'Abuso'],
            [[p['documentos']['leituras'], _contagem(p['documentos']['status']), _contagem(p['documentos']['origem']),
              p['documentos']['p50'], p['documentos']['p95'], _contagem(p['abuso'])]])),
    ]
    corpo = ''.join(f'<section><h2>{e(t)}</h2>{h}</section>' for t, h in secoes)
    return f'''<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8"><title>Lexo.AI — observabilidade</title>
<style>
body {{ font-family: system-ui, sans-serif; margin: 32px; color: #2A1B14; background: #f9f4eb; }}
h1 {{ font-size: 22px; margin: 0 0 4px; }} p.sub {{ color: #6E5F4D; margin: 0 0 24px; }}
section {{ background: #fffdf9; border: 1px solid #e6dccd; border-radius: 12px; padding: 16px 20px; margin-bottom: 18px; overflow-x: auto; }}
h2 {{ font-size: 15px; margin: 0 0 10px; }}
table {{ border-collapse: collapse; font-size: 13px; width: 100%; }}
th, td {{ text-align: left; padding: 6px 10px; border-bottom: 1px solid #efe6d8; vertical-align: top; }}
th {{ color: #6E5F4D; font-weight: 600; }} td {{ font-variant-numeric: tabular-nums; }}
</style></head><body>
<h1>Lexo.AI — observabilidade</h1>
<p class="sub">De {e(p['periodo']['inicio'])}, {p['periodo']['dias']} dias. Só contagens, tempos e rótulos: sem texto de pergunta nem IP. Registros agregados por dia.</p>
{corpo}
</body></html>'''


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dias', type=int, default=7)
    ap.add_argument('--limite-tokens-dia', type=int, default=0)
    ap.add_argument('--html', default=str(ROOT / 'logs/painel.html'))
    ap.add_argument('--sem-html', action='store_true')
    args = ap.parse_args()
    caminhos = dict(registro=os.environ.get('LEXIA_REGISTRO') or ROOT / 'logs/lexia_registro.jsonl',
                    avaliacoes=os.environ.get('LEXIA_REGISTRO_AVALIACOES') or ROOT / 'logs/avaliacoes.jsonl',
                    documentos=os.environ.get('LEXIA_REGISTRO_DOCUMENTOS') or ROOT / 'logs/documentos.jsonl',
                    abuso=os.environ.get('LEXIA_REGISTRO_ABUSO') or ROOT / 'logs/abuso.jsonl')
    p = montar(args.dias, args.limite_tokens_dia, caminhos=caminhos)
    print(texto(p))
    if not args.sem_html:
        destino = Path(args.html)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(pagina(p), encoding='utf-8')
        print(f'\npágina: {destino}')


if __name__ == '__main__':
    main()
