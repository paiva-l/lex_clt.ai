"""Falhas das tarefas do Airflow (`on_failure_callback`): uma linha em output/airflow/falhas.jsonl.

A linha leva só identificadores e o **tipo** do erro: a mensagem da exceção pode trazer texto de alguém (LGPD).
Nada sai do computador (sem e-mail nem issue). Nada aqui levanta exceção.
"""
from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

from orquestracao.etapas import SAIDA

FALHAS = Path(SAIDA) / 'falhas.jsonl'
log = logging.getLogger('lexia.airflow')


def linha_falha(contexto: dict) -> dict:
    ti = contexto.get('ti') or contexto.get('task_instance')
    excecao = contexto.get('exception')
    return dict(dag_id=getattr(ti, 'dag_id', None), task_id=getattr(ti, 'task_id', None),
                run_id=getattr(ti, 'run_id', None), tentativa=getattr(ti, 'try_number', None),
                erro_tipo=type(excecao).__name__ if excecao is not None else None,
                quando=datetime.now(UTC).isoformat(timespec='seconds'))


def ao_falhar(contexto: dict) -> None:
    try:
        FALHAS.parent.mkdir(parents=True, exist_ok=True)
        with FALHAS.open('a', encoding='utf-8') as f:
            f.write(json.dumps(linha_falha(contexto), ensure_ascii=False) + '\n')
    except Exception:  # noqa: BLE001 - o aviso de falha nunca vira outra falha
        log.warning('falha não registrada', exc_info=True)
