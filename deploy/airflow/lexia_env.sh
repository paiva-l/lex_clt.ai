# Lido pelo bash de toda tarefa (BASH_ENV no compose.airflow.yaml): o banco do projeto pela rede do compose.
export LEXIA_DATABASE_URL="${LEXIA_DATABASE_URL:-$(python /opt/airflow/entrada_lexia.py --url projeto)}"
