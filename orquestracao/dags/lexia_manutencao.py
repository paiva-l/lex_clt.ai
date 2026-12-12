"""Manutenção diária (6h30 UTC).

- `podar_prazos`: os prazos de guarda da LGPD (docs/lgpd.md): aprovações vencidas no Postgres, convites e chaves da
  API vencidos e as linhas velhas dos registros em logs/ (scripts/manutencao_lexia.py prazos). O serviço já poda
  na escrita; aqui é a garantia diária, também nos dias sem tráfego.
- `podar_emails`: apaga da caixa de saída os e-mails "[Lexo.AI]" antigos (scripts/podar_emails.py); sem a senha do
  SMTP no .env.servico.local, a tarefa só avisa e passa.
- `checar_prompts`: compara o hash dos prompts dos agentes e da versão congelada com a Variable
  `lexia_prompts_sha256`; se mudou, atualiza a Variable e emite o Asset `lexia://prompts`, que dispara a
  reavaliação dos motores (`lexia_motor`). Sem mudança, a tarefa é pulada. Na primeira vez, só grava o hash.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from airflow.exceptions import AirflowSkipException
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG, Asset, Variable, task

from orquestracao.avisos import ao_falhar
from orquestracao.etapas import ASSET_PROMPTS, PODAR_EMAILS, PODAR_PRAZOS

with DAG(
    dag_id="lexia_manutencao",
    description="prazos de guarda (LGPD) e e-mails antigos; prompts mudados disparam a reavaliação dos motores",
    schedule="30 6 * * *",
    start_date=datetime(2026, 12, 12),
    catchup=False,
    default_args={"retries": 2, "retry_delay": timedelta(minutes=5), "on_failure_callback": ao_falhar},
    tags=["lexia", "privacidade"],
) as dag:
    BashOperator(task_id="podar_prazos", bash_command=PODAR_PRAZOS)
    BashOperator(task_id="podar_emails", bash_command=PODAR_EMAILS)

    @task(task_id="checar_prompts", outlets=[Asset(ASSET_PROMPTS)])
    def checar_prompts() -> str:
        from orquestracao.decisoes import prompts_sha256
        from orquestracao.etapas import RAIZ

        from pathlib import Path

        atual, anterior = prompts_sha256(Path(RAIZ)), Variable.get("lexia_prompts_sha256", default=None)
        if atual == anterior:
            raise AirflowSkipException("prompts sem mudança")
        Variable.set("lexia_prompts_sha256", atual)
        if anterior is None:
            raise AirflowSkipException("primeiro hash dos prompts gravado; nada a reavaliar")
        print(f"prompts mudaram: {anterior[:12]} → {atual[:12]}")
        return atual

    checar_prompts()
