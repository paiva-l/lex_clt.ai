"""Monitoramento diário (9h UTC, 6h em Brasília): deriva das respostas e lote de revisão; idade do motor em uso.

- `relatorio_deriva`: compara o último dia de logs/lexia_registro.jsonl e logs/avaliacoes.jsonl com os 30 dias
  anteriores (aprovadas, respostas ruins, tempo p95, votos "não"); só contagens (scripts/relatorio_deriva.py).
  Código 2 = alerta, aceito como sucesso: quem decide é `houve_alerta`.
- `lote_revisao`: com alerta, lista as respostas não aprovadas e os votos "não" do dia (hash, status, versão; sem
  texto) para a revisão humana.
- `idade_modelos`, em paralelo: avisa (código 2) se a versão em uso no MLflow passou de 90 dias.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, get_current_context, task

from orquestracao.avisos import ao_falhar
from orquestracao.etapas import DERIVA, IDADE_MODELOS, LOTE_REVISAO, pasta_jinja

PASTA = pasta_jinja("lexia_monitoramento")

with DAG(
    dag_id="lexia_monitoramento",
    description="deriva das respostas + lote de revisão humana; idade do motor em uso",
    schedule="0 9 * * *",
    start_date=datetime(2026, 12, 12),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=5), "on_failure_callback": ao_falhar},
    tags=["lexia", "monitoramento"],
) as dag:
    deriva = BashOperator(task_id="relatorio_deriva", bash_command=DERIVA(PASTA))

    @task.short_circuit(task_id="houve_alerta")
    def houve_alerta() -> bool:
        from orquestracao.decisoes import houve_alerta as decidir
        from orquestracao.etapas import pasta_execucao

        arq = Path(pasta_execucao("lexia_monitoramento", get_current_context()["run_id"])) / "deriva.json"
        relatorio = json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else None
        print("alertas:", (relatorio or {}).get("alertas"))
        return decidir(relatorio)

    lote = BashOperator(task_id="lote_revisao", bash_command=LOTE_REVISAO(PASTA))
    deriva >> houve_alerta() >> lote
    BashOperator(task_id="idade_modelos", bash_command=IDADE_MODELOS)
