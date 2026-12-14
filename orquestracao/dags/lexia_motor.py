"""Ciclo de vida do motor: avaliar v3.6 e agentes → portão → aprovação → promoção no MLflow → smoke → rollback.

Dispara quando os prompts mudam (`lexia_manutencao.checar_prompts`) ou o corpus muda (`lexia_corpus`), e à mão.
Uma execução por vez; as duas avaliações rodam uma de cada vez (`max_active_tis_per_dag=1`): a busca é na CPU.

- `avaliar`: scripts/avaliar_motor.py nas perguntas novas (escritas pelo modelo, fora das 111 protegidas, que nunca
  vão ao provedor gratuito); quantas, pela Variable `lexia_limite_motor` (padrão 40). Só números na saída;
- `avaliar` roda também o conjunto de ataques (src/integracao/ataques.py: 30 perguntas de ataque, sem LLM na
  conferência); só ids e contagens na saída;
- `portao`: veto por erro ou por falha crítica nos ataques (vazamento, promessa, papel de advogado, dado pessoal;
  as de escopo só informam); vence a maior taxa de aprovadas, e o desafiante só troca o motor em uso com 2 pp a mais
  (orquestracao/decisoes.portao_motor), com o em-uso do MLflow como `--atual`;
- `precisa_promover`: para aqui se o vencedor já está em uso;
- `registrar_candidato`: a versão vencedora (versão@hash dos prompts) entra como `candidato` em lexo-ai-motor;
- `aprovacao_laisa`: a tabela dos dois motores na tela do Airflow; rejeitar pula o resto, sem falha;
- `promover_em_uso`: aprovado → em-uso; o em-uso de antes vira `anterior`;
- `rollback`: roda se o smoke falhar. `one_failed` também dispara com upstream_failed, então o comando só desfaz se
  o em-uso for a versão registrada nesta execução.

Promover muda o registro no MLflow, não o serviço: LEXIA_MOTOR e a versão congelada (v3.6, congelada) continuam
sendo trocados à mão. O smoke confere que o serviço no ar responde (Variable `lexia_smoke_api`).
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from airflow.providers.standard.operators.bash import BashOperator
from airflow.providers.standard.operators.hitl import ApprovalOperator
from airflow.sdk import DAG, Asset, get_current_context, task

from orquestracao.avisos import ao_falhar
from orquestracao.etapas import (
    ASSET_CORPUS,
    ASSET_PROMPTS,
    ENV_TAREFAS,
    MOTORES,
    PORTAO_MOTORES,
    PROMOVER_MOTOR,
    REGISTRAR_CANDIDATO,
    REVERTER_MOTOR,
    SMOKE,
    XCOM_CANDIDATO,
    avaliar_motor,
    pasta_jinja,
)

PASTA = pasta_jinja("lexia_motor")
BASH = dict(env=ENV_TAREFAS, append_env=True)

with DAG(
    dag_id="lexia_motor",
    description="avalia os dois motores, portão, aprovação da Laisa, promoção no MLflow, smoke test e rollback",
    schedule=(Asset(ASSET_CORPUS) | Asset(ASSET_PROMPTS)),
    start_date=datetime(2026, 12, 12),
    catchup=False,
    max_active_runs=1,
    default_args={"on_failure_callback": ao_falhar},
    tags=["lexia", "motor", "mlops"],
) as dag:
    avaliacoes = BashOperator.partial(task_id="avaliar", max_active_tis_per_dag=1, **BASH).expand(
        bash_command=[avaliar_motor(m, PASTA) for m in MOTORES])
    portao = BashOperator(task_id="portao", bash_command=PORTAO_MOTORES(PASTA), **BASH)

    @task.short_circuit(task_id="precisa_promover")
    def precisa_promover() -> bool:
        from orquestracao.decisoes import VERSAO_DO_MOTOR, resumo_motor
        from orquestracao.decisoes import precisa_promover as decidir
        from orquestracao.etapas import pasta_execucao

        ctx = get_current_context()
        decisao = json.loads((Path(pasta_execucao("lexia_motor", ctx["run_id"])) / "decisao.json").read_text())
        ctx["ti"].xcom_push(key="vencedor", value=decisao["vencedor"])
        ctx["ti"].xcom_push(key="resumo", value=resumo_motor(decisao))
        segue = decidir(decisao, VERSAO_DO_MOTOR.get(decisao.get("atual"), decisao.get("atual")))
        print(decisao["motivo"], "| em uso:", decisao.get("atual"), "| promover:", segue)
        return segue

    registrar = BashOperator(task_id="registrar_candidato", bash_command=REGISTRAR_CANDIDATO(PASTA), **BASH)
    aprovacao = ApprovalOperator(
        task_id="aprovacao_laisa",
        subject='Promover o motor {{ ti.xcom_pull(task_ids="precisa_promover", key="vencedor") }}?',
        body='{{ ti.xcom_pull(task_ids="precisa_promover", key="resumo") }}',
    )
    promover = BashOperator(task_id="promover_em_uso", bash_command=PROMOVER_MOTOR(XCOM_CANDIDATO), **BASH)
    smoke = BashOperator(task_id="smoke", bash_command=SMOKE, **BASH)
    rollback = BashOperator(task_id="rollback", bash_command=REVERTER_MOTOR(XCOM_CANDIDATO),
                            trigger_rule="one_failed", **BASH)

    avaliacoes >> portao >> precisa_promover() >> registrar >> aprovacao >> promover >> smoke >> rollback
