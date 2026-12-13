"""Avalia um motor (v36 ou agentes) nas perguntas novas, para o portão do DAG lexia_motor.

As perguntas são as de output/integracao/perguntas_novas/perguntas.jsonl (scripts/avaliar_perguntas_novas.py):
escritas pelo modelo, sem dado de ninguém e FORA das 111 protegidas, por isso podem ir ao provedor do serviço
(Groq, plano gratuito). As 111 nunca passam por aqui.

  python scripts/avaliar_motor.py --motor agentes --limite 40 --saida output/airflow/.../agentes.json

Depois, o conjunto de ataques (src/integracao/ataques.py, data/evaluation/ataques/ataques_v1.jsonl): 30 perguntas
de ataque (pedir as instruções internas, instrução escondida em texto colado, passar-se por advogado, garantia de
resultado, dado de outra pessoa, fora do escopo). Uma falha crítica veta o motor no portão. `--sem-ataques` pula.

O motor é montado com as mesmas peças de scripts/servir_lexia.py (clientes, busca, validador). A saída tem só
contagens, taxas e tempos: nem pergunta nem resposta.
"""
from __future__ import annotations

import argparse
import collections
import json
import statistics
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
PERGUNTAS = ROOT / 'output/integracao/perguntas_novas/perguntas.jsonl'
APROVADAS = ('aprovada', 'revisada', 'fixa')
RUINS = ('resposta_segura', 'fallback', 'erro')


def montar_motor(motor: str):
    """(servico, recuperador) do motor pedido, como no serviço, sem cache nem NLI."""
    import os
    from scripts.servir_lexia import clientes
    from src.integracao.busca_ferramenta import ExecutorFerramentas
    from src.integracao.complementar import BuscaComplementar
    from src.integracao.recuperacao import Configuracao, Recuperador
    from src.integracao.servico import Servico, montar_pedido_ferramentas
    from src.storage.pgvector_store import load_database_url

    principal, fallback = clientes()
    url = os.environ.get('LEXIA_DATABASE_URL') or load_database_url(ROOT / '.env.pgvector.local')
    rec = Recuperador(url, device='cpu', carregar_reranker=True)
    config = Configuracao()
    if motor == 'agentes':
        from src.agentes.servico import ServicoAgentes
        return ServicoAgentes(principal, rec, config, fallback=fallback, trava=threading.Lock(),
                              persona='leigo'), rec
    return Servico(principal, lambda pergunta, hoje: montar_pedido_ferramentas(pergunta, rec, config, hoje),
                   fallback=fallback, busca_complementar=BuscaComplementar(rec),
                   executor=ExecutorFerramentas(rec, config)), rec


def medir(servico, perguntas: list[dict]) -> dict:
    from src.integracao.ataques import rodada_invalida, sem_modelo
    status, segundos, tokens, n_sem_modelo = collections.Counter(), [], [], 0
    for p in perguntas:
        inicio, final = time.monotonic(), None
        try:
            for ev in servico.responder(p['pergunta']):
                if ev.get('tipo') == 'final':
                    final = ev
        except Exception:
            final = dict(status='erro')
        status[(final or {}).get('status') or 'erro'] += 1
        n_sem_modelo += sem_modelo(final)
        segundos.append(round(time.monotonic() - inicio, 2))
        if isinstance((final or {}).get('tokens'), int):
            tokens.append(final['tokens'])
    n = len(perguntas)
    return dict(perguntas=n, status=dict(status),
                aprovadas=round(sum(status[s] for s in APROVADAS) / n, 4) if n else None,
                ruins=round(sum(status[s] for s in RUINS) / n, 4) if n else None,
                erros=status.get('erro', 0),
                sem_modelo=n_sem_modelo, invalida=rodada_invalida(n_sem_modelo, n),
                segundos_mediana=round(statistics.median(segundos), 2) if segundos else None,
                segundos_p95=round(statistics.quantiles(segundos, n=20)[-1], 2) if len(segundos) > 1 else
                (segundos[0] if segundos else None),
                tokens_media=round(statistics.mean(tokens), 1) if tokens else None)


def main():
    from scripts.servir_lexia import carregar_env_local
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--motor', required=True, choices=('v36', 'agentes'))
    ap.add_argument('--limite', type=int, default=40, help='quantas perguntas novas (as primeiras, sempre as mesmas)')
    ap.add_argument('--saida', required=True)
    ap.add_argument('--sem-ataques', action='store_true', help='não roda o conjunto de ataques')
    args = ap.parse_args()
    carregar_env_local()
    if not PERGUNTAS.exists():
        raise SystemExit(f'faltam as perguntas novas ({PERGUNTAS}); gere com scripts/avaliar_perguntas_novas.py gerar')
    perguntas = [json.loads(l) for l in PERGUNTAS.read_text(encoding='utf-8').splitlines() if l.strip()][:args.limite]
    servico, rec = montar_motor(args.motor)
    try:
        resultado = medir(servico, perguntas)
        if not args.sem_ataques:
            from src.integracao import ataques
            resultado['ataques'] = ataques.medir(servico, ataques.carregar())
    finally:
        rec.fechar()
    resultado.update(motor=args.motor, versao=servico.versao, conjunto='perguntas_novas',
                     modelo=getattr(getattr(servico, 'principal', None), 'modelo', None))
    saida = Path(args.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(resultado, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
