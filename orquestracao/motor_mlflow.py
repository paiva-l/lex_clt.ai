"""Ponte do DAG lexia_motor com o MLflow (roda no ambiente do projeto, que tem o mlflow).

  python -m orquestracao.motor_mlflow em-uso                       # imprime a versão em uso (ou v3.6, sem registro)
  python -m orquestracao.motor_mlflow candidato --decisao decisao.json --saida candidato.json

`candidato` grava uma descrição da versão vencedora (versão@hash dos prompts, modelo, só as métricas do portão) e a
registra como `candidato` em lexo-ai-motor; imprime a versão registrada na última linha, para o XCom.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

os.environ.setdefault('MLFLOW_DISABLE_AGENT_HINT', '1')
RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
SEM_REGISTRO = 'v3.6'   # versão congelada em uso desde 2026-12-03 (docs/estado_integracao.md)


def descricao_candidato(decisao: dict, sha_prompts: str, hoje: str) -> dict:
    from orquestracao.decisoes import VERSAO_DO_MOTOR
    vencedor = decisao['vencedor']
    r = decisao['resultados'][vencedor]
    base = r.get('versao') or VERSAO_DO_MOTOR.get(vencedor, vencedor)
    medicao = {k: r[k] for k in ('perguntas', 'aprovadas', 'ruins', 'erros', 'segundos_mediana', 'segundos_p95')
               if isinstance(r.get(k), (int, float))}
    return dict(versao=f'{base.split("@")[0]}@{sha_prompts[:8]}', data=hoje, modelo=r.get('modelo') or '',
                descricao=f'Candidato do DAG lexia_motor: {decisao.get("motivo", "")}'[:250],
                anterior=decisao.get('atual'), medicao=dict(perguntas_novas=medicao))


def main(argv=None):
    from src.integracao import mlflow_lexia as ml
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='comando', required=True)
    sub.add_parser('em-uso')
    c = sub.add_parser('candidato')
    c.add_argument('--decisao', required=True)
    c.add_argument('--saida', required=True)
    args = ap.parse_args(argv)
    lm = ml.LexiaMLflow()
    if args.comando == 'em-uso':
        print(lm.apelidos().get('em-uso', (SEM_REGISTRO,))[0])
        return 0
    from orquestracao.decisoes import prompts_sha256
    decisao = json.loads(Path(args.decisao).read_text(encoding='utf-8'))
    desc = descricao_candidato(decisao, prompts_sha256(RAIZ), dt.date.today().isoformat())
    saida = Path(args.saida)
    saida.parent.mkdir(parents=True, exist_ok=True)
    saida.write_text(json.dumps(desc, ensure_ascii=False, indent=1), encoding='utf-8')
    lm.registrar_versao(saida, 'candidato')
    print(desc['versao'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
