"""O que cada DAG roda: sem importar o Airflow, para os testes conferirem sem instalá-lo.

As tarefas chamam os scripts do projeto num ambiente Python separado do Airflow (`LEXIA_PYTHON`, padrão
/opt/lexia-venv/bin, Python 3.14 como o serviço), na raiz do repositório montada no contêiner (`LEXIA_RAIZ`, padrão
/opt/lexia/app). Assim as dependências do Airflow e as do projeto (torch, sentence-transformers, mlflow) não precisam
caber no mesmo ambiente. Cada execução grava em output/airflow/<dag>/<run_id>/ (fora do Git).
"""
from __future__ import annotations

import os
import re
import shlex

RAIZ = os.getenv('LEXIA_RAIZ', '/opt/lexia/app')
BIN = os.getenv('LEXIA_PYTHON', '/opt/lexia-venv/bin')
SAIDA = f'{RAIZ}/output/airflow'

ASSET_PROMPTS = 'lexia://prompts'
ASSET_CORPUS = 'lexia://corpus/legislacao'
MOTORES = ('v36', 'agentes')
REFORCO_BASE = f'{RAIZ}/reports/integracao/reforco/medicao.json'
LIMITE_IDADE_DIAS = 90

# Versões da base de legislação que o DAG lexia_corpus aceita (src/integracao/recuperacao.VERSOES_LEGISLACAO) e os
# scripts que geram uma versão nova. Lista fechada: o parâmetro do DAG nunca vira comando livre.
VERSOES_CORPUS = ('original', 'ec141_2026', 'ec141_2026_notas', 'ec141_2026_notas_divisor')
ATUALIZAR_CORPUS = ('atualizar_legislacao_ec141.py', 'atualizar_legislacao_notas_ec141.py',
                    'atualizar_legislacao_nota_divisor_lc150.py')

# O `env` de todo BashOperator (com append_env=True): o que muda sem rebuild fica em Variables do Airflow.
ENV_TAREFAS: dict[str, str] = {
    'LEXIA_SMOKE_API': "{{ var.value.get('lexia_smoke_api', 'http://host.docker.internal:8000') }}",
    'LEXIA_LIMITE_MOTOR': "{{ var.value.get('lexia_limite_motor', '40') }}",
}


def _q(valor: str) -> str:
    return shlex.quote(valor)


def script(nome: str, *args: str) -> str:
    """Linha de shell que roda um script do projeto no ambiente do projeto."""
    return f'cd {RAIZ} && {BIN}/python scripts/{nome}' + ''.join(f' {a}' for a in args)


def modulo(nome: str, *args: str) -> str:
    return f'cd {RAIZ} && {BIN}/python -m {nome}' + ''.join(f' {a}' for a in args)


def aceita_alerta(comando: str) -> str:
    """Código 2 = alerta registrado no relatório: a tarefa passa (quem decide é o próximo passo)."""
    return f'{comando}; codigo=$?; [ $codigo -eq 0 ] || [ $codigo -eq 2 ]'


def pasta_execucao(dag_id: str, run_id: str) -> str:
    """Uma pasta por execução do DAG: execuções diferentes nunca sobrescrevem os arquivos umas das outras."""
    return f"{SAIDA}/{dag_id}/{re.sub(r'[^A-Za-z0-9_.-]', '_', run_id)}"


def pasta_jinja(dag_id: str) -> str:
    """A mesma pasta de `pasta_execucao`, como template do Airflow (o run_id só existe na execução). Os run_id do
    Airflow 3 trazem letras, dígitos, `_ - .` e os `:` `+` da data, que viram `_`."""
    return f'{SAIDA}/{dag_id}/{{{{ run_id | replace(":", "_") | replace("+", "_") }}}}'


# --- lexia_manutencao ---
PODAR_PRAZOS = script('manutencao_lexia.py', 'prazos')
PODAR_EMAILS = script('manutencao_lexia.py', 'emails')

# --- lexia_monitoramento ---
def DERIVA(pasta: str) -> str:  # noqa: N802 - comando, como as constantes
    return aceita_alerta(script('relatorio_deriva.py', 'relatorio', '--saida', f'{pasta}/deriva.json'))


def LOTE_REVISAO(pasta: str) -> str:  # noqa: N802
    return script('relatorio_deriva.py', 'lote', '--relatorio', f'{pasta}/deriva.json',
                  '--saida', f'{pasta}/lote_revisao.json')


IDADE_MODELOS = aceita_alerta(script('mlflow_lexia.py', 'idade', '--dias', str(LIMITE_IDADE_DIAS)))

# --- lexia_treino_avaliacao ---
def MEDIR_REFORCO(pasta: str) -> str:  # noqa: N802
    """Só a busca, local (sem LLM): pode usar as 111 perguntas protegidas, que não saem do computador."""
    return script('medir_reforco.py', '--saida', f'{pasta}/medicao.json')


def REGRESSAO_REFORCO(pasta: str) -> str:  # noqa: N802
    return modulo('orquestracao.decisoes', 'reforco', '--nova', f'{pasta}/medicao.json', '--base', REFORCO_BASE)


def REGISTRAR_REFORCO(pasta: str) -> str:  # noqa: N802
    """Só métricas no MLflow (--sem-artefato): o arquivo da medição tem a lista de normas por pergunta."""
    return script('mlflow_lexia.py', 'avaliacao', 'reforco-busca-{{ ds_nodash }}', f'{pasta}/medicao.json',
                  '--motor', '"$(' + modulo('orquestracao.motor_mlflow', 'em-uso') + ' | tail -1)"',
                  '--conjunto', 'curadoria_111+externo', '--sem-artefato')


KAGGLE_STATUS = ('if [ -f "$HOME/.kaggle/kaggle.json" ] || [ -f "$HOME/.kaggle/access_token" ]; then '
                 f'{BIN}/kaggle kernels status laisapaiva93/lexia-treino-lora-fp16-v3-6b; '
                 'else echo "sem credencial do Kaggle no contêiner: pulado"; fi')

# --- lexia_motor ---
MOTOR_EM_USO = modulo('orquestracao.motor_mlflow', 'em-uso')


def avaliar_motor(motor: str, pasta: str) -> str:
    return script('avaliar_motor.py', '--motor', motor, '--limite', '"$LEXIA_LIMITE_MOTOR"',
                  '--saida', f'{pasta}/{motor}.json')


def PORTAO_MOTORES(pasta: str) -> str:  # noqa: N802
    resultados = ''.join(f' --resultado {m}={pasta}/{m}.json' for m in MOTORES)
    return (f'ATUAL=$({MOTOR_EM_USO} | tail -1) && '
            + modulo('orquestracao.decisoes', 'motor' + resultados, '--atual', '"$ATUAL"',
                     '--saida', f'{pasta}/decisao.json'))


def REGISTRAR_CANDIDATO(pasta: str) -> str:  # noqa: N802
    return modulo('orquestracao.motor_mlflow', 'candidato', '--decisao', f'{pasta}/decisao.json',
                  '--saida', f'{pasta}/candidato.json')


XCOM_CANDIDATO = '{{ ti.xcom_pull(task_ids="registrar_candidato") }}'


def PROMOVER_MOTOR(versao: str) -> str:  # noqa: N802
    """aprovado (decisão da pessoa na tela) → em-uso; o em-uso de antes vira anterior."""
    return (script('mlflow_lexia.py', 'apelidar', _q(versao), 'aprovado') + ' && '
            + script('mlflow_lexia.py', 'promover', _q(versao)))


def REVERTER_MOTOR(versao: str) -> str:  # noqa: N802
    """Só desfaz se a versão em uso é a que esta execução promoveu (mlflow_lexia reverter confere)."""
    return script('mlflow_lexia.py', 'reverter', _q(versao))


SMOKE = script('smoke_lexia.py', '--api', '"$LEXIA_SMOKE_API"')

# --- lexia_corpus ---
XCOM_VERSAO_CORPUS = '{{ ti.xcom_pull(task_ids="regressao_ok", key="versao") }}'


def ATUALIZAR(nome: str) -> str:  # noqa: N802
    if nome not in ATUALIZAR_CORPUS:
        raise ValueError(f'script de atualização fora da lista: {nome}')
    return script(nome)


def REGRESSAO_CORPUS(versao: str, pasta: str) -> str:  # noqa: N802
    if versao not in VERSOES_CORPUS:
        raise ValueError(f'versão de corpus fora da lista: {versao}')
    return script('regressao_corpus.py', '--candidata', versao, '--saida', f'{pasta}/regressao.json')


def REGISTRAR_CORPUS(pasta: str) -> str:  # noqa: N802
    """A decisão da curadoria fica no MLflow (lexo-ai-avaliacao); a troca de VERSAO_LEGISLACAO continua à mão."""
    return script('mlflow_lexia.py', 'avaliacao', 'corpus-' + XCOM_VERSAO_CORPUS, f'{pasta}/regressao.json',
                  '--motor', '"$(' + MOTOR_EM_USO + ' | tail -1)"', '--conjunto', 'legislacao_dev_test')
