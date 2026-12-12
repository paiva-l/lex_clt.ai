"""Carrega os DAGs com o Airflow e falha se houver erro de importação ou se não forem os 5.

    docker compose -f compose.airflow.yaml exec airflow python -m orquestracao.checar_dags
"""
import sys
from pathlib import Path

from airflow.models.dagbag import DagBag

pasta = Path(__file__).with_name("dags")
bag = DagBag(dag_folder=str(pasta), include_examples=False)
for arquivo, erro in bag.import_errors.items():
    print(f"ERRO {arquivo}:\n{erro}", file=sys.stderr)
for dag_id, dag in sorted(bag.dags.items()):
    print(f"{dag_id}: {len(dag.tasks)} tarefas, agenda {dag.timetable.summary}")
    for t in dag.tasks:
        print(f"   {t.task_id} ← {sorted(t.upstream_task_ids)}")
sys.exit(1 if bag.import_errors or len(bag.dags) != 5 else 0)
