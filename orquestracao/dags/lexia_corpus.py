"""Atualização do corpus de legislação (manual): ingestão → regressão → aprovação da curadoria → registro → smoke.

O corpus é tratado como modelo: a versão candidata da base (`versao_candidata`, uma de VERSOES_LEGISLACAO) só segue
se não perde nenhuma pergunta de legislação que a versão em uso acertava e não baixa o Recall@3
(scripts/regressao_corpus.py, nas perguntas públicas de data/evaluation/legislacao), e só é aceita com a aprovação
de uma pessoa na tela do Airflow (`ApprovalOperator`; rejeitar pula o resto, sem falha).

- `ingerir`: com o parâmetro `atualizar`, roda um dos scripts de atualização da lista fechada
  (etapas.ATUALIZAR_CORPUS), que gravam a versão nova no pgvector; vazio, usa uma versão que já está no banco;
- `promover`: grava a decisão no MLflow (lexo-ai-avaliacao) e emite o Asset `lexia://corpus/legislacao`, que dispara
  a reavaliação dos motores (`lexia_motor`).

A troca de fato (VERSAO_LEGISLACAO em src/integracao/recuperacao.py) continua à mão, num commit: a v3.6 está
congelada. Sem rollback automático; se o smoke reprovar, a falha fica em output/airflow/falhas.jsonl.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from airflow.providers.standard.operators.bash import BashOperator
from airflow.providers.standard.operators.hitl import ApprovalOperator
from airflow.sdk import DAG, Asset, Param, get_current_context, task

from orquestracao.avisos import ao_falhar
from orquestracao.etapas import (
    ASSET_CORPUS,
    ATUALIZAR_CORPUS,
    ENV_TAREFAS,
    REGISTRAR_CORPUS,
    SMOKE,
    VERSOES_CORPUS,
    XCOM_VERSAO_CORPUS,
    pasta_jinja,
)

PASTA = pasta_jinja("lexia_corpus")
BASH = dict(env=ENV_TAREFAS, append_env=True)

with DAG(
    dag_id="lexia_corpus",
    description="corpus de legislação: candidata, regressão, aprovação da curadoria, registro e smoke test",
    schedule=None,
    start_date=datetime(2026, 12, 12),
    catchup=False,
    max_active_runs=1,
    default_args={"on_failure_callback": ao_falhar},
    params={
        "versao_candidata": Param(VERSOES_CORPUS[-1], enum=list(VERSOES_CORPUS),
                                  description="versão da base de legislação a comparar com a em uso"),
        "atualizar": Param("", enum=["", *ATUALIZAR_CORPUS],
                           description="script que gera a versão antes da regressão (vazio: já está no banco)"),
    },
    tags=["lexia", "corpus", "mlops"],
) as dag:

    @task.bash(task_id="ingerir", env=ENV_TAREFAS, append_env=True)
    def ingerir(params=None) -> str:
        from orquestracao.etapas import ATUALIZAR

        return ATUALIZAR(params["atualizar"]) if params["atualizar"] else 'echo "sem atualização: versão já no banco"'

    @task.bash(task_id="regressao", env=ENV_TAREFAS, append_env=True)
    def regressao(params=None, run_id=None) -> str:
        from orquestracao.etapas import REGRESSAO_CORPUS, pasta_execucao

        return REGRESSAO_CORPUS(params["versao_candidata"], pasta_execucao("lexia_corpus", run_id))

    @task.short_circuit(task_id="regressao_ok")
    def regressao_ok() -> bool:
        from orquestracao.decisoes import corpus_pode_seguir
        from orquestracao.etapas import pasta_execucao

        ctx = get_current_context()
        rel = json.loads((Path(pasta_execucao("lexia_corpus", ctx["run_id"])) / "regressao.json").read_text())
        ok, motivo = corpus_pode_seguir(rel)
        ctx["ti"].xcom_push(key="versao", value=rel["candidata"])
        ctx["ti"].xcom_push(key="resumo", value=f"{motivo}\n\nEm uso: {rel['atual']} (Recall@3 {rel['recall_atual']}); "
                                                f"candidata: {rel['candidata']} (Recall@3 {rel['recall_candidata']}), "
                                                f"{rel['perguntas']} perguntas.")
        print(motivo)
        return ok

    aprovacao = ApprovalOperator(
        task_id="aprovacao_curadoria",
        subject="Aceitar o corpus " + XCOM_VERSAO_CORPUS + "?",
        body='{{ ti.xcom_pull(task_ids="regressao_ok", key="resumo") }}',
    )
    promover = BashOperator(task_id="promover", bash_command=REGISTRAR_CORPUS(PASTA), outlets=[Asset(ASSET_CORPUS)],
                            **BASH)
    smoke = BashOperator(task_id="smoke", bash_command=SMOKE, **BASH)

    ingerir() >> regressao() >> regressao_ok() >> aprovacao >> promover >> smoke
