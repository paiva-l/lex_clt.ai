#!/usr/bin/env bash
# Instala o LexIA numa VM Ubuntu 24.04 da Oracle Cloud (Always Free, Ampere A1). Ver docs/hospedagem_oracle.md.
#
# Roda dentro do repositório clonado na VM, depois de copiar para a pasta do usuário o dump (lex_clt.dump e
# lex_clt.dump.sha256) e o .env.servico.local (LLM pela API: LEXIA_LLM=openai, chave do OpenRouter etc.):
#
#   sudo bash deploy/oracle/instalar_oracle.sh [--dump ~/lex_clt.dump] [--dominio exemplo.com.br] [--usuario-web lexia]
#
#   --dump          caminho do dump (padrão: ~/lex_clt.dump, do usuário que chamou o sudo)
#   --dominio       domínio que aponta para o IP da VM; sem ele, usa IP.sslip.io (HTTPS automático, sem registrar nada)
#   --usuario-web   liga senha na página (o script pede a senha): o app fica no ar só para quem a souber
#
# Passos: Docker; firewall da VM (portas 80 e 443); .env.pgvector.local com senha aleatória; banco (restaura o dump
# se as contagens não conferirem); serviço (compose.servico.yaml) e fila + worker da leitura de documentos
# (compose.worker.yaml); Caddy com HTTPS na frente. Pode rodar de novo:
# o que já está pronto é pulado.
set -euo pipefail

RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$RAIZ"
DONO="${SUDO_USER:-$(whoami)}"
CASA="$(getent passwd "$DONO" | cut -d: -f6)"
DUMP="$CASA/lex_clt.dump"
DOMINIO=""
USUARIO_WEB=""
CONTAINER="lex-clt-postgres-1"
declare -A ESPERADO=(
  [lex_clt.chunk_embeddings]=65086
  [lex_jurisprudencia.embeddings]=303257
  [lex_precedentes.embeddings]=1268
  [lex_precedentes.registros]=1493
)

while [ $# -gt 0 ]; do
  case "$1" in
    --dump) DUMP="$2"; shift 2 ;;
    --dominio) DOMINIO="$2"; shift 2 ;;
    --usuario-web) USUARIO_WEB="$2"; shift 2 ;;
    *) echo "opção desconhecida: $1" >&2; exit 2 ;;
  esac
done

passo() { printf '\n== %s\n' "$*"; }
ok() { printf '   ok: %s\n' "$*"; }
falhar() { printf '   ERRO: %s\n' "$*" >&2; exit 1; }
[ "$(id -u)" -eq 0 ] || falhar "rode com sudo"
[ -f compose.servico.yaml ] || falhar "rode dentro do repositório lex_clt.ai"

passo "1/7 Docker"
if ! command -v docker >/dev/null || ! docker compose version >/dev/null 2>&1; then
  apt-get update -q
  apt-get install -y -q docker.io docker-compose-v2
fi
systemctl enable --now docker >/dev/null
usermod -aG docker "$DONO"
ok "$(docker --version)"

passo "2/7 Firewall da VM (80 e 443)"
# As imagens Ubuntu da Oracle trazem regras de iptables que recusam tudo além do SSH. As portas também precisam
# estar abertas na Security List da rede, no site da Oracle (passo 3 do guia).
for porta in 80 443; do
  iptables -C INPUT -p tcp --dport "$porta" -m state --state NEW -j ACCEPT 2>/dev/null \
    || iptables -I INPUT 5 -p tcp --dport "$porta" -m state --state NEW -j ACCEPT
done
if command -v netfilter-persistent >/dev/null; then netfilter-persistent save >/dev/null 2>&1 || true; fi
ok "portas 80 e 443 abertas na VM"

passo "3/7 Configuração local (fora do Git)"
if [ ! -f .env.pgvector.local ]; then
  SENHA="$(openssl rand -hex 16)"
  cat > .env.pgvector.local <<EOF
# Configuração privada do banco (criada por deploy/oracle/instalar_oracle.sh). Não versionar.
POSTGRES_DB=lex_clt
POSTGRES_USER=lex_clt
POSTGRES_PASSWORD=$SENHA
PGVECTOR_PORT=15432
DATABASE_URL=postgresql://lex_clt:$SENHA@127.0.0.1:15432/lex_clt?sslmode=disable
EOF
  ok ".env.pgvector.local criado com senha aleatória"
else
  ok ".env.pgvector.local já existe"
fi
# Senha do Redis e chave que cifra os documentos na fila (docs/lgpd.md, "Segurança"); exigidas pelo compose.
if ! grep -q '^LEXIA_REDIS_SENHA=' .env.pgvector.local; then
  {
    echo "LEXIA_REDIS_SENHA=$(openssl rand -hex 24)"
    echo "LEXIA_CHAVE_FILA=$(openssl rand 32 | base64 | tr '+/' '-_')"
  } >> .env.pgvector.local
  ok "senha do Redis e chave da fila criadas"
fi
if [ ! -f .env.servico.local ] && [ -f "$CASA/.env.servico.local" ]; then
  cp "$CASA/.env.servico.local" .env.servico.local
fi
[ -f .env.servico.local ] || falhar "copie o .env.servico.local do seu computador para $CASA (passo 5 do guia)"
grep -q '^LEXIA_LLM=openai' .env.servico.local || falhar ".env.servico.local precisa de LEXIA_LLM=openai (a VM não tem GPU)"
grep -q '^LEXIA_LLM_CHAVE=.' .env.servico.local || falhar ".env.servico.local sem LEXIA_LLM_CHAVE"
# A imagem do serviço aponta LEXIA_LLM_URL para o Ollama do computador (Dockerfile); aqui o LLM é a API.
grep -q '^LEXIA_LLM_URL=' .env.servico.local || printf '\nLEXIA_LLM_URL=https://openrouter.ai/api/v1\n' >> .env.servico.local
# Atrás do Caddy, o IP de quem pergunta vem no X-Forwarded-For (limite de perguntas por hora por pessoa).
grep -q '^LEXIA_CONFIAR_PROXY=' .env.servico.local || printf 'LEXIA_CONFIAR_PROXY=1\n' >> .env.servico.local
# Na internet, as contas só com HTTPS: recusa pedido sem TLS e o cookie da sessão sai sempre com Secure.
grep -q '^LEXIA_EXIGIR_HTTPS=' .env.servico.local || printf 'LEXIA_EXIGIR_HTTPS=1\n' >> .env.servico.local
# Não traz configuração só deste computador (consulta processual com modelo do Ollama).
sed -i '/^LEXIA_CONSULTA_MODELO=qwen3:/d' .env.servico.local
chmod 600 .env.pgvector.local .env.servico.local
chown "$DONO" .env.pgvector.local .env.servico.local
ok ".env.servico.local com o LLM pela API"

passo "4/7 Banco PostgreSQL com pgvector"
docker compose -f compose.pgvector.yaml --env-file .env.pgvector.local up -d
for _ in $(seq 60); do
  [ "$(docker inspect -f '{{.State.Health.Status}}' "$CONTAINER" 2>/dev/null)" = healthy ] && break
  sleep 2
done
[ "$(docker inspect -f '{{.State.Health.Status}}' "$CONTAINER")" = healthy ] || falhar "o banco não ficou pronto"
sql() { docker exec "$CONTAINER" psql -U lex_clt -d lex_clt -tAc "$1" 2>/dev/null || true; }
confere() {
  local t
  for t in "${!ESPERADO[@]}"; do [ "$(sql "select count(*) from $t")" = "${ESPERADO[$t]}" ] || return 1; done
}
if confere; then
  ok "banco já restaurado (contagens conferem)"
else
  [ -f "$DUMP" ] || falhar "dump não encontrado em $DUMP (passo 5 do guia)"
  if [ -f "$DUMP.sha256" ]; then
    echo "   conferindo o SHA-256 do dump..."
    [ "$(sha256sum "$DUMP" | cut -d' ' -f1)" = "$(cut -d' ' -f1 "$DUMP.sha256" | tr -d '*\r')" ] \
      || falhar "o SHA-256 do dump não confere: copie de novo"
    ok "SHA-256 confere"
  fi
  for s in lex_clt lex_jurisprudencia lex_precedentes lex_integracao; do sql "drop schema if exists $s cascade" >/dev/null; done
  docker cp "$DUMP" "$CONTAINER:/tmp/lex_clt.dump"
  echo "   restaurando (de 10 a 30 minutos: os índices vetoriais são recriados)..."
  docker exec "$CONTAINER" pg_restore -U lex_clt -d lex_clt --no-owner --no-privileges -j 4 /tmp/lex_clt.dump \
    || echo "   pg_restore terminou com avisos; conferindo as contagens..."
  docker exec "$CONTAINER" rm -f /tmp/lex_clt.dump
  for t in "${!ESPERADO[@]}"; do
    v="$(sql "select count(*) from $t")"
    [ "$v" = "${ESPERADO[$t]}" ] || falhar "$t = $v (esperado ${ESPERADO[$t]})"
    ok "$t = $v"
  done
  [ "$(sql "select count(*) from pg_matviews where schemaname = 'lex_integracao'")" = 2 ] \
    && ok "visões lexicais restauradas" || echo "   aviso: visões lexicais em lex_integracao diferentes de 2"
fi

passo "5/7 Serviço do LexIA (constrói a imagem na primeira vez: 15 a 30 minutos)"
# O container grava o registro técnico em ./logs com o usuário 1000 (Dockerfile); criada pelo Docker, a pasta
# seria do root.
mkdir -p logs && chown 1000:1000 logs
docker compose --env-file .env.pgvector.local -f compose.pgvector.yaml -f compose.servico.yaml -f compose.worker.yaml \
  up -d --build
for _ in $(seq 120); do
  curl -fsS http://127.0.0.1:8000/saude >/dev/null 2>&1 && break
  sleep 5
done
curl -fsS http://127.0.0.1:8000/saude >/dev/null || falhar "o serviço não respondeu: docker compose -f compose.pgvector.yaml -f compose.servico.yaml -f compose.worker.yaml logs lexia"
ok "serviço respondendo: $(curl -fsS http://127.0.0.1:8000/saude)"

passo "6/7 Caddy (HTTPS)"
if [ -z "$DOMINIO" ]; then
  IP="$(curl -fsS https://api.ipify.org)"
  DOMINIO="${IP//./-}.sslip.io"
fi
command -v caddy >/dev/null || { apt-get update -q; apt-get install -y -q caddy; }
SENHA_BLOCO=""
if [ -n "$USUARIO_WEB" ]; then
  read -rsp "   senha da página para '$USUARIO_WEB': " SENHA_WEB; echo
  [ -n "$SENHA_WEB" ] || falhar "senha vazia"
  HASH="$(caddy hash-password --plaintext "$SENHA_WEB")"
  SENHA_BLOCO="    basicauth {
        $USUARIO_WEB $HASH
    }"
fi
cat > /etc/caddy/Caddyfile <<EOF
# LexIA (deploy/oracle/instalar_oracle.sh). HTTPS automático pelo Let's Encrypt.
$DOMINIO {
$SENHA_BLOCO
    # Pedido de no máximo 16 KB (a pergunta tem até 1.500 caracteres); acima disso o Caddy responde 413. Só o envio
    # de documento (PDF ou foto, em /api/documento) vai até 10 MB; a API confere de novo os dois limites.
    @documento path /api/documento
    request_body @documento {
        max_size 10MB
    }
    @pedido not path /api/documento
    request_body @pedido {
        max_size 16KB
    }
    # Cabeçalhos de segurança: HTTPS sempre (1 ano), sem adivinhar tipo de arquivo, sem abrir a página dentro de
    # outro site, endereço de origem só com o domínio, sem câmera/microfone/localização, sem anunciar o servidor.
    header {
        Strict-Transport-Security "max-age=31536000"
        X-Content-Type-Options "nosniff"
        X-Frame-Options "DENY"
        Referrer-Policy "strict-origin-when-cross-origin"
        Permissions-Policy "camera=(), microphone=(), geolocation=()"
        -Server
    }
    # Métricas só para o Prometheus da rede interna (docs/observabilidade.md): nunca pela internet.
    respond /metrics 404
    encode gzip
    reverse_proxy 127.0.0.1:8000
}
EOF
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile >/dev/null
systemctl enable caddy >/dev/null
systemctl reload caddy 2>/dev/null || systemctl restart caddy
ok "Caddy configurado para https://$DOMINIO"

passo "7/7 Pronto"
echo "   Endereço: https://$DOMINIO"
[ -n "$USUARIO_WEB" ] && echo "   Com senha: usuário '$USUARIO_WEB'" || echo "   Sem senha: qualquer pessoa com o endereço usa o app"
echo "   O certificado HTTPS sai no primeiro acesso (alguns segundos)."
echo "   Logs: docker compose -f compose.pgvector.yaml -f compose.servico.yaml -f compose.worker.yaml logs -f lexia worker"
