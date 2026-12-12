"""Worker da leitura de documentos (2026-12-11): tira da fila do Redis os documentos que a API recebeu e os lê.

Roda num contêiner Linux (compose.worker.yaml, Dockerfile.worker). Usa o `Worker` do RQ, que cria um processo filho
(fork) para cada leitura: se um arquivo travar a leitura, o filho é morto no prazo da tarefa (fila.PRAZO); se
estourar a memória do contêiner (LEXIA_WORKER_MEMORIA), morre só o filho. O worker segue para a próxima tarefa, e
a API e as perguntas nem percebem. Não roda no Windows: o RQ precisa de fork (os.fork ou os.posix_spawn).

Variáveis:
  LEXIA_REDIS_URL            fila (padrão redis://redis:6379/0, o Redis do compose)
  LEXIA_REGISTRO_DOCUMENTOS  registro de uso (padrão logs/documentos.jsonl): só contagens, nunca o texto
  LEXIA_RETENCAO_DIAS        dias que as linhas do registro ficam guardadas (padrão 90)
Uso:   python scripts/worker_documentos.py [--burst]
"""
import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n', 1)[0])
    ap.add_argument('--burst', action='store_true', help='sai quando a fila esvaziar (testes)')
    args = ap.parse_args()
    if os.name == 'nt':
        raise SystemExit('O worker do RQ não roda no Windows (precisa de fork). Use o contêiner: '
                         'docker compose -f compose.worker.yaml up -d')
    from redis import Redis
    from rq import Queue, Worker

    from src.documentos.fila import FILA
    from src.integracao.retencao import RETENCAO_PADRAO, podar

    # Só importa os módulos (o filho herda sem recarregar); o modelo do OCR é criado no filho, porque a sessão do
    # ONNX abre threads e um fork depois de threads abertas pode travar.
    import src.documentos.servico  # noqa: F401
    import src.documentos.tarefas  # noqa: F401
    import src.agentes.validacao  # noqa: F401  (lê prompts/agentes: falta de arquivo aparece já na partida)

    registro = os.environ.get('LEXIA_REGISTRO_DOCUMENTOS', 'logs/documentos.jsonl')
    dias = int(os.environ.get('LEXIA_RETENCAO_DIAS', RETENCAO_PADRAO))
    if (saem := podar(registro, dias)):
        print(f'registro {Path(registro).name}: {saem} linhas com mais de {dias} dias apagadas', flush=True)
    conexao = Redis.from_url(os.environ.get('LEXIA_REDIS_URL', 'redis://redis:6379/0'))
    conexao.ping()
    print(f'worker de documentos na fila "{FILA}" ({conexao.connection_pool.connection_kwargs.get("host")})', flush=True)
    Worker([Queue(FILA, connection=conexao)], connection=conexao).work(burst=args.burst, with_scheduler=False)


if __name__ == '__main__':
    main()
