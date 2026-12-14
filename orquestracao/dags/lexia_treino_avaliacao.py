"""Avaliação semanal (segunda, 4h UTC): mede a busca de reforço e barra regressão; acompanha o treino no Kaggle.

- `medir_reforco`: só a busca, local, sem LLM (scripts/medir_reforco.py), nas 111 perguntas da curadoria e nas 20
  externas: as protegidas não saem do computador. Leva cerca de 70 minutos na CPU.
- `portao_regressao`: falha se `trouxe_norma` ou o acerto quando o reforço dispara caírem em relação à medição de
  referência (reports/integracao/reforco/medicao.json). Reprovado, nada é registrado.
- `registrar_mlflow`: só as métricas, no experimento lexo-ai-avaliacao.
- `kaggle_status`: o estado do treino LoRA no Kaggle, se a credencial estiver montada no contêiner; senão pula.

O treino em si (LoRA fp16 na T4 do Kaggle) não roda aqui: a fila do Kaggle e a GPU são de lá.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

from orquestracao.avisos import ao_falhar
from orquestracao.etapas import KAGGLE_STATUS, MEDIR_REFORCO, REGISTRAR_REFORCO, REGRESSAO_REFORCO, pasta_jinja

PASTA = pasta_jinja("lexia_treino_avaliacao")

with DAG(
    dag_id="lexia_treino_avaliacao",
    description="medição da busca de reforço + portão de regressão + MLflow; estado do treino no Kaggle",
    schedule="0 4 * * 1",
    start_date=datetime(2026, 12, 12),
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 1, "retry_delay": timedelta(minutes=10), "execution_timeout": timedelta(hours=3),
                  "on_failure_callback": ao_falhar},
    tags=["lexia", "ml", "avaliacao"],
) as dag:
    medir = BashOperator(task_id="medir_reforco", bash_command=MEDIR_REFORCO(PASTA))
    portao = BashOperator(task_id="portao_regressao", bash_command=REGRESSAO_REFORCO(PASTA), retries=0)
    registrar = BashOperator(task_id="registrar_mlflow", bash_command=REGISTRAR_REFORCO(PASTA))
    medir >> portao >> registrar
    BashOperator(task_id="kaggle_status", bash_command=KAGGLE_STATUS, retries=0)
