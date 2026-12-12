"""Entrada do contêiner do Airflow (compose.airflow.yaml). As credenciais vêm do .env.pgvector.local (env_file).

  python entrada_lexia.py               cria o banco "airflow" no Postgres do pgvector, se faltar, e sobe o
                                        `airflow standalone` (api-server, scheduler, dag-processor e triggerer num
                                        processo, LocalExecutor): o tamanho certo para um computador só
  python entrada_lexia.py --url airflow imprime a URL do banco do Airflow (AIRFLOW__DATABASE__SQL_ALCHEMY_CONN_CMD:
                                        vale também para `docker compose exec airflow airflow …`)
  python entrada_lexia.py --url projeto imprime a URL do banco do projeto (lexia_env.sh, pelo BASH_ENV das tarefas;
                                        o .env.servico.local do repositório aponta para 127.0.0.1)
"""
import os
import sys
import time
from urllib.parse import quote


def credenciais():
    return dict(host=os.environ.get("POSTGRES_HOST", "postgres"), user=os.environ["POSTGRES_USER"],
                password=os.environ["POSTGRES_PASSWORD"], dbname=os.environ.get("POSTGRES_DB", "lex_clt"))


def url(qual: str) -> str:
    pg = credenciais()
    esquema, banco = ("postgresql+psycopg2", "airflow") if qual == "airflow" else ("postgresql", pg["dbname"])
    return f"{esquema}://{quote(pg['user'], safe='')}:{quote(pg['password'], safe='')}@{pg['host']}:5432/{banco}"


def ligar_mlruns():
    """Os experimentos do mlflow.db guardam o caminho dos artefatos do Windows (file:///C:/…/lex_clt.ai/mlruns/…).
    No contêiner, esse caminho vira um atalho para o repositório montado, e os anexos caem no mesmo mlruns/."""
    import sqlite3
    from pathlib import Path
    from urllib.parse import unquote, urlparse

    banco = os.environ.get("LEXIA_MLFLOW_URI", "").removeprefix("sqlite:///")
    raiz = Path(os.environ.get("LEXIA_RAIZ", "/opt/lexia/app"))
    if not banco or not Path(banco).exists():
        return
    try:
        with sqlite3.connect(f"file:{banco}?mode=ro", uri=True) as conn:
            locais = [l for (l,) in conn.execute("select artifact_location from experiments")]
    except sqlite3.Error:
        return
    for local in locais:
        if not local.startswith("file:"):                    # p. ex. o "Default", que o projeto não usa
            continue
        caminho = unquote(urlparse(local).path)
        if not caminho.startswith("/") or "/mlruns/" not in caminho or Path(caminho).exists():
            continue
        origem = Path(caminho.split("/mlruns/")[0])          # /C:/Users/…/lex_clt.ai
        try:
            origem.parent.mkdir(parents=True, exist_ok=True)
            if not origem.exists():
                origem.symlink_to(raiz)
        except OSError as erro:
            print(f"aviso: anexos do MLflow em {origem} não ligados ({erro})", flush=True)


def subir():
    import psycopg2

    ligar_mlruns()

    pg = credenciais()
    for _ in range(30):
        try:
            conn = psycopg2.connect(**pg)
            break
        except psycopg2.OperationalError:
            time.sleep(2)
    else:
        raise SystemExit("Postgres não respondeu")
    conn.autocommit = True
    with conn.cursor() as c:
        c.execute("select 1 from pg_database where datname = 'airflow'")
        if not c.fetchone():
            c.execute("create database airflow")
    conn.close()
    os.environ.setdefault("AIRFLOW__CORE__EXECUTOR", "LocalExecutor")
    os.execvp("airflow", ["airflow", "standalone"])


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--url":
        print(url(sys.argv[2]), end="")  # sem \n: o Airflow não tira o fim de linha do _CMD
    else:
        subir()
