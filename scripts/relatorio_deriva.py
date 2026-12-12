"""Deriva das respostas no ar, pelo registro técnico (Airflow: DAG lexia_monitoramento).

Compara a janela recente (padrão: o último dia) com a de referência (os 30 dias antes dela), sobre
logs/lexia_registro.jsonl e logs/avaliacoes.jsonl. Os dois só têm status, ação, tempos, tokens e o hash da pergunta,
nunca o texto: o relatório herda isso.

  python scripts/relatorio_deriva.py relatorio --saida reports/integracao/monitoramento/deriva.json
  python scripts/relatorio_deriva.py lote --relatorio .../deriva.json --saida .../lote_revisao.json

Alerta (código de saída 2), com pelo menos MIN_RESPOSTAS na janela recente:
  - aprovadas (aprovada + revisada + fixa) caem mais de 10 pontos percentuais;
  - respostas seguras, fallbacks e erros sobem mais de 10 pontos;
  - o tempo no percentil 95 sobe mais de 50%;
  - os votos "não" sobem mais de 15 pontos (com pelo menos 5 votos na janela).
O `lote` lista, para revisão humana, as respostas da janela recente que não foram aprovadas e as que tiveram voto
"não": hash da pergunta, status, ação, motivo e versão. O texto não existe no registro; quem revisa refaz a pergunta.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIN_RESPOSTAS = 20
MIN_VOTOS = 5
APROVADAS = ('aprovada', 'revisada', 'fixa')
RUINS = ('resposta_segura', 'fallback', 'erro')


def ler(caminho: Path) -> list[dict]:
    if not caminho.exists():
        return []
    saida = []
    for linha in caminho.read_text(encoding='utf-8').splitlines():
        try:
            saida.append(json.loads(linha))
        except ValueError:
            continue
    return saida


def janela(regs: list[dict], inicio: date, fim: date) -> list[dict]:
    """Registros com `data` em [inicio, fim)."""
    a, b = inicio.isoformat(), fim.isoformat()
    return [r for r in regs if isinstance(r.get('data'), str) and a <= r['data'][:10] < b]


def p95(valores):
    if not valores:
        return None
    if len(valores) == 1:
        return valores[0]
    return statistics.quantiles(valores, n=20)[-1]


def resumo(respostas: list[dict], votos: list[dict]) -> dict:
    n = len(respostas)
    taxa = lambda cond: round(sum(1 for r in respostas if cond(r)) / n, 4) if n else None
    segundos = [r['segundos'] for r in respostas if isinstance(r.get('segundos'), (int, float))]
    nv = len(votos)
    return dict(
        respostas=n,
        aprovadas=taxa(lambda r: r.get('status') in APROVADAS),
        ruins=taxa(lambda r: r.get('status') in RUINS),
        casos_sensiveis=taxa(lambda r: r.get('acao') == 'caso_sensivel'),
        segundos_mediana=round(statistics.median(segundos), 2) if segundos else None,
        segundos_p95=round(p95(segundos), 2) if segundos else None,
        tokens_media=round(statistics.mean([r['tokens'] for r in respostas if isinstance(r.get('tokens'), int)]), 1)
        if any(isinstance(r.get('tokens'), int) for r in respostas) else None,
        votos=nv,
        votos_nao=round(sum(1 for v in votos if v.get('voto') == 'nao') / nv, 4) if nv else None,
    )


def alertas(recente: dict, referencia: dict) -> list[str]:
    if recente['respostas'] < MIN_RESPOSTAS or not referencia['respostas']:
        return []
    saida = []
    if referencia['aprovadas'] - recente['aprovadas'] > 0.10:
        saida.append(f"aprovadas caíram de {referencia['aprovadas']:.0%} para {recente['aprovadas']:.0%}")
    if recente['ruins'] - referencia['ruins'] > 0.10:
        saida.append(f"respostas seguras, fallbacks e erros subiram de {referencia['ruins']:.0%} para {recente['ruins']:.0%}")
    if referencia['segundos_p95'] and recente['segundos_p95'] and recente['segundos_p95'] > 1.5 * referencia['segundos_p95']:
        saida.append(f"tempo p95 subiu de {referencia['segundos_p95']} s para {recente['segundos_p95']} s")
    if (recente['votos'] >= MIN_VOTOS and referencia['votos'] and recente['votos_nao'] is not None
            and recente['votos_nao'] - (referencia['votos_nao'] or 0) > 0.15):
        saida.append(f"votos \"não\" subiram de {referencia['votos_nao']:.0%} para {recente['votos_nao']:.0%}")
    return saida


def relatorio(logs: Path, hoje: date, dias_recentes: int = 1, dias_referencia: int = 30) -> dict:
    respostas, votos = ler(logs / 'lexia_registro.jsonl'), ler(logs / 'avaliacoes.jsonl')
    inicio_recente = hoje - timedelta(days=dias_recentes - 1)
    fim = hoje + timedelta(days=1)
    inicio_ref = inicio_recente - timedelta(days=dias_referencia)
    recente = resumo(janela(respostas, inicio_recente, fim), janela(votos, inicio_recente, fim))
    referencia = resumo(janela(respostas, inicio_ref, inicio_recente), janela(votos, inicio_ref, inicio_recente))
    return dict(data=hoje.isoformat(), janela_recente=[inicio_recente.isoformat(), hoje.isoformat()],
                janela_referencia=[inicio_ref.isoformat(), (inicio_recente - timedelta(days=1)).isoformat()],
                recente=recente, referencia=referencia, alertas=alertas(recente, referencia),
                minimo_para_alerta=MIN_RESPOSTAS)


def lote(logs: Path, rel: dict) -> dict:
    inicio, fim = (date.fromisoformat(d) for d in rel['janela_recente'])
    fim += timedelta(days=1)
    campos = ('data', 'pergunta_sha256', 'status', 'acao', 'versao', 'motor', 'segundos')
    nao_aprovadas = [{k: r.get(k) for k in campos} for r in janela(ler(logs / 'lexia_registro.jsonl'), inicio, fim)
                     if r.get('status') not in APROVADAS]
    votos_nao = [{k: v.get(k) for k in ('data', 'pergunta_sha256', 'status', 'motivo', 'versao')}
                 for v in janela(ler(logs / 'avaliacoes.jsonl'), inicio, fim) if v.get('voto') == 'nao']
    return dict(data=rel['data'], alertas=rel['alertas'], nao_aprovadas=nao_aprovadas, votos_nao=votos_nao)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('etapa', choices=('relatorio', 'lote'))
    ap.add_argument('--logs', default=str(ROOT / 'logs'))
    ap.add_argument('--saida', required=True)
    ap.add_argument('--relatorio', help='para o lote: o deriva.json do dia')
    ap.add_argument('--hoje', help='AAAA-MM-DD (padrão: hoje)')
    ap.add_argument('--dias-recentes', type=int, default=1)
    args = ap.parse_args()
    saida = Path(args.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    if args.etapa == 'relatorio':
        hoje = date.fromisoformat(args.hoje) if args.hoje else date.today()
        rel = relatorio(Path(args.logs), hoje, args.dias_recentes)
        saida.write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding='utf-8')
        print(json.dumps(dict(recente=rel['recente'], alertas=rel['alertas']), ensure_ascii=False), flush=True)
        sys.exit(2 if rel['alertas'] else 0)
    if not args.relatorio:
        raise SystemExit('lote precisa de --relatorio')
    resultado = lote(Path(args.logs), json.loads(Path(args.relatorio).read_text(encoding='utf-8')))
    saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f"lote: {len(resultado['nao_aprovadas'])} não aprovadas, {len(resultado['votos_nao'])} votos \"não\"",
          flush=True)


if __name__ == '__main__':
    main()
