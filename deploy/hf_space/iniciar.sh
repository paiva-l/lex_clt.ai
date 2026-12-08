#!/bin/sh
# Partida do LexIA no Hugging Face Spaces: sobe o PostgreSQL (já restaurado na imagem) e depois o serviço.
set -e
pg_ctl -D "$PGDATA" -w -t 120 -l /tmp/postgres.log start \
  -o "-c listen_addresses=127.0.0.1 -c unix_socket_directories=/tmp -c shared_buffers=512MB"
exec python scripts/servir_lexia.py --host 0.0.0.0 --port 7860
