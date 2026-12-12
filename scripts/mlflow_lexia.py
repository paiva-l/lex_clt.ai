"""MLflow do lex_clt.ai: versões do motor e histórico das avaliações (docs/mlflow.md).

  python scripts/mlflow_lexia.py importar            # v3.5 e v3.6 no registro + medições já feitas
  python scripts/mlflow_lexia.py status              # apelidos: candidato, aprovado, em-uso, anterior
  python scripts/mlflow_lexia.py registrar src/integracao/versao_congelada.json --apelido candidato
  python scripts/mlflow_lexia.py apelidar v3.7 aprovado      # depois do juiz e da aprovação da usuária
  python scripts/mlflow_lexia.py promover v3.7               # em-uso → anterior; v3.7 → em-uso
  python scripts/mlflow_lexia.py reverter v3.7               # se v3.7 está em uso: anterior volta a em-uso
  python scripts/mlflow_lexia.py idade --dias 90             # sai com 2 se a versão em uso for mais velha
  python scripts/mlflow_lexia.py avaliacao NOME ARQUIVO.json --motor v3.6 --conjunto curadoria_111
  python scripts/mlflow_lexia.py ui                  # abre a tela em http://127.0.0.1:5000 (só neste computador)

Banco em mlflow.db e artefatos em mlruns/ (fora do Git). LEXIA_MLFLOW_URI troca o banco.
Promover no MLflow não troca o que o serviço carrega: isso continua sendo o versao_congelada.json. O MLflow é o
registro da decisão; com LEXIA_MLFLOW_URI definida, o serviço avisa na partida se os dois divergirem.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('MLFLOW_DISABLE_AGENT_HINT', '1')

from src.integracao import mlflow_lexia as ml  # noqa: E402


def mostrar(apelidos: dict):
    if not apelidos:
        print('nenhum apelido ainda (rode: importar)')
    for apelido in ml.APELIDOS:
        if apelido in apelidos:
            versao, numero = apelidos[apelido]
            print(f'  {apelido:10s} {versao}  (versão {numero} de {ml.MODELO})')


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='comando', required=True)
    sub.add_parser('importar')
    sub.add_parser('status')
    r = sub.add_parser('registrar'); r.add_argument('arquivo'); r.add_argument('--apelido', choices=ml.APELIDOS)
    a = sub.add_parser('apelidar'); a.add_argument('versao'); a.add_argument('apelido', choices=ml.APELIDOS)
    p = sub.add_parser('promover'); p.add_argument('versao')
    rv = sub.add_parser('reverter', help='anterior volta a em-uso, se VERSAO estiver em uso')
    rv.add_argument('versao')
    i = sub.add_parser('idade', help='sai com 2 se a versão em uso tiver mais de DIAS dias')
    i.add_argument('--dias', type=float, default=90)
    v = sub.add_parser('avaliacao'); v.add_argument('nome'); v.add_argument('arquivo')
    v.add_argument('--motor', required=True); v.add_argument('--conjunto', required=True)
    v.add_argument('--sem-artefato', action='store_true', help='grava só as métricas, sem anexar o arquivo')
    u = sub.add_parser('ui'); u.add_argument('--porta', default='5000')
    args = ap.parse_args()

    if args.comando == 'ui':
        print(f'MLflow em http://127.0.0.1:{args.porta} (Ctrl+C para sair)')
        subprocess.run([sys.executable, '-m', 'mlflow', 'ui', '--backend-store-uri', ml.uri(),
                        '--host', '127.0.0.1', '--port', args.porta])
        return
    lm = ml.LexiaMLflow()
    if args.comando == 'importar':
        mostrar(ml.importar_historico(lm))
    elif args.comando == 'status':
        mostrar(lm.apelidos())
    elif args.comando == 'registrar':
        mv = lm.registrar_versao(Path(args.arquivo), args.apelido)
        print(f'{mv.tags.get("versao_lexia")} registrada como versão {mv.version} de {ml.MODELO}')
    elif args.comando == 'apelidar':
        lm.apelidar(args.versao, args.apelido)
        mostrar(lm.apelidos())
    elif args.comando == 'promover':
        mostrar(lm.promover(args.versao))
    elif args.comando == 'reverter':
        mostrar(lm.reverter(args.versao))
    elif args.comando == 'idade':
        dias = lm.idade_em_uso()
        em_uso = lm.apelidos().get('em-uso', (None,))[0]
        print(f'em-uso: {em_uso or "(nenhum)"}; registrada há {dias} dias (limite {args.dias:g})')
        if dias is not None and dias > args.dias:
            print('AVISO: a versão em uso passou do limite; reavaliar (DAG lexia_motor ou lexia_treino_avaliacao)')
            raise SystemExit(2)
    elif args.comando == 'avaliacao':
        run = lm.registrar_avaliacao(args.nome, Path(args.arquivo), args.motor, args.conjunto,
                                     artefato=not args.sem_artefato)
        print(f'execução {run.info.run_id} em {ml.EXPERIMENTO_AVALIACAO}: {len(run.data.metrics)} métricas')


if __name__ == '__main__':
    try:
        main()
    except (ml.DadoProibido, ValueError) as erro:
        raise SystemExit(f'recusado: {erro}')
