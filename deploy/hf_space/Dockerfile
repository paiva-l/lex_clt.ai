# LexIA no Hugging Face Spaces (plano gratuito: 2 vCPU, 16 GB de RAM). Ver docs/hospedagem_hf_spaces.md.
#
# Um container só, com o serviço e o banco. O Space apaga o disco a cada reinício, então o banco é restaurado na
# construção da imagem: o dump vem de um dataset privado do Hugging Face (lido com o segredo LEXIA_DUMP_TOKEN) e os dados
# do PostgreSQL ficam dentro da imagem. Assim o Space sobe em cerca de 1 minuto, sem restaurar nada.
# O LLM vem por API: Groq (plano grátis), qwen/qwen3.8-27b com reserva openai/gpt-oss-120b, no motor de agentes.
# O plano grátis do Space só deixa sair pelas portas 80, 443 e 8080; por isso os dados pessoais (aprovações, contas
# e conversas guardadas) ficam num Postgres do Neon (São Paulo), falado pela API HTTPS dele (LEXIA_DADOS_HTTP=1,
# src/integracao/neon_http.py), e o e-mail sai pela API do Gmail (src/integracao/gmail_api.py). O banco desta imagem
# é só o da busca (lei, súmulas, precedentes), sem nenhuma tabela lexia_*. A leitura de documentos roda no próprio
# processo (sem Redis). Nenhum segredo fica na imagem: chaves e URLs entram como segredos do Space.
#
# Este arquivo é um modelo: scripts/montar_space_hf.py preenche LEXIA_DUMP_DATASET, LEXIA_DUMP_SHA256 e LEXIA_URL_PUBLICA.
FROM python:3.14-slim

ARG LEXIA_DUMP_DATASET=__DATASET__
ARG LEXIA_DUMP_SHA256=__SHA256__

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/hf \
    TIKTOKEN_CACHE_DIR=/opt/tiktoken \
    PATH=/usr/lib/postgresql/17/bin:$PATH \
    PGDATA=/home/user/pgdata \
    LANG=en_US.UTF-8

# PostgreSQL 17 e pgvector do repositório oficial do PostgreSQL (o mesmo da imagem pgvector/pgvector usada no
# computador) e o locale en_US.UTF-8, que é a ordenação do banco original.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl locales \
 && sed -i 's/^# *en_US.UTF-8/en_US.UTF-8/' /etc/locale.gen && locale-gen \
 && install -d /usr/share/postgresql-common/pgdg \
 && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
 && . /etc/os-release \
 && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" \
      > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends postgresql-17 postgresql-17-pgvector \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Mesmas dependências e modelos de busca do Dockerfile do serviço (mesmas versões e revisões).
RUN pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
COPY requirements-docker.txt .
RUN pip install -r requirements-docker.txt
# Leitura de documentos no próprio processo (mesmas versões do worker; docs/leitura_documentos.md). O RapidOCR baixa
# os modelos do português (~30 MB) para a pasta do pacote aqui, ainda como root: na partida não baixa nada.
RUN pip install pymupdf==2.1 rapidocr==3.10.1 onnxruntime==1.31.1 opencv-python-headless==5.1.0.95 pillow==13.0.0 \
 && python -c "from rapidocr import RapidOCR; RapidOCR(params={'Rec.lang_type': 'pt'})"
RUN python -c "from huggingface_hub import snapshot_download as s; \
base = ['*.json', 'sentencepiece.bpe.model']; \
s('BAAI/bge-m3', revision='5617a9f61b028005a4858fdac845db406aefb181', allow_patterns=base + ['1_Pooling/*', 'pytorch_model.bin']); \
s('BAAI/bge-reranker-v2-m3', revision='953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e', allow_patterns=base + ['model.safetensors'])" \
 && python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"

# O Space roda o container com o usuário 1000; o banco é criado e restaurado com ele.
RUN useradd --create-home --uid 1000 user
USER user

# Banco: baixa o dump do dataset privado, confere o SHA-256, restaura e para o PostgreSQL. Tudo num passo só, para
# o dump (2,1 GB) não ficar em nenhuma camada da imagem.
RUN --mount=type=secret,id=LEXIA_DUMP_TOKEN,mode=0444,required=true \
    HF_TOKEN="$(cat /run/secrets/LEXIA_DUMP_TOKEN)" python -c "import sys; from huggingface_hub import hf_hub_download; \
hf_hub_download(sys.argv[1], 'lex_clt.dump', repo_type='dataset', local_dir='/tmp/dump')" "$LEXIA_DUMP_DATASET" \
 && echo "$LEXIA_DUMP_SHA256  /tmp/dump/lex_clt.dump" | sha256sum -c - \
 && initdb -D "$PGDATA" -U lexia --auth=trust -E UTF8 --locale=en_US.UTF-8 \
 && pg_ctl -D "$PGDATA" -w -t 600 start \
      -o "-c listen_addresses=127.0.0.1 -c unix_socket_directories=/tmp -c maintenance_work_mem=1GB" \
 && createdb -h 127.0.0.1 -U lexia lex_clt \
 && pg_restore -h 127.0.0.1 -U lexia -d lex_clt --no-owner --no-privileges --exit-on-error -j 2 /tmp/dump/lex_clt.dump \
 && psql -h 127.0.0.1 -U lexia -d lex_clt -v ON_ERROR_STOP=1 -c "ANALYZE;" \
 && pg_ctl -D "$PGDATA" -m fast -w stop \
 && rm -rf /tmp/dump /home/user/.cache

# Os modelos de busca já estão na imagem: o serviço não depende da internet do Hugging Face para subir.
ENV HF_HUB_OFFLINE=1 \
    LEXIA_DATABASE_URL=postgresql://lexia@127.0.0.1:5432/lex_clt \
    LEXIA_MOTOR=agentes \
    LEXIA_LLM=openai \
    LEXIA_LLM_URL=https://api.groq.com/openai/v1 \
    LEXIA_MODELO=qwen/qwen3.8-27b \
    LEXIA_CORPO_EXTRA='{"reasoning_effort":"none"}' \
    LEXIA_MODELO_FALLBACK=openai/gpt-oss-120b \
    LEXIA_CORPO_EXTRA_FALLBACK='{"reasoning_effort":"low","max_tokens":6000,"modo_json":"objeto"}' \
    LEXIA_DADOS_HTTP=1 \
    LEXIA_APROVACOES=postgres \
    LEXIA_CONTAS=postgres \
    LEXIA_PODAR_EMAILS=1 \
    LEXIA_URL_PUBLICA=__URL_PUBLICA__ \
    LEXIA_EXIGIR_HTTPS=1 \
    LEXIA_CONFIAR_PROXY=1 \
    LEXIA_MAX_SIMULTANEAS=2
# Segredos do Space (Settings > Variables and secrets), nunca aqui: LEXIA_LLM_CHAVE, LEXIA_DADOS_URL,
# LEXIA_CHAVE_CONTAS, LEXIA_SMTP_USUARIO, LEXIA_GMAIL_CLIENT_ID, LEXIA_GMAIL_CLIENT_SECRET, LEXIA_GMAIL_REFRESH_TOKEN,
# DATAJUD_API_KEY, LEXIA_ISCA_CHAVE, LEXIA_TRANSBORDO_ESPERA. E, só para a construção, LEXIA_DUMP_TOKEN.

COPY --chown=user src/ src/
COPY --chown=user prompts/agentes/ prompts/agentes/
COPY --chown=user data/modelos/tipo_pergunta_v1.json data/modelos/
COPY --chown=user scripts/servir_lexia.py scripts/mcp_datajud.py scripts/podar_emails.py scripts/
COPY --chown=user iniciar.sh .
RUN mkdir -p logs

EXPOSE 7860
CMD ["sh", "iniciar.sh"]
