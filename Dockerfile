# Serviço web do LexIA (scripts/servir_lexia.py) em container. Ver docs/servico_docker.md.
#
# A imagem leva o código do serviço, as dependências com versão fixa e os modelos de busca (bge-m3 e
# bge-reranker-v2-m3, nas revisões usadas nas medições). Não leva o LLM, o banco nem segredos: o LLM é o Ollama
# (do computador ou do compose) ou uma API, e o banco é o pgvector do compose.pgvector.yaml.
FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/hf \
    TIKTOKEN_CACHE_DIR=/opt/tiktoken

WORKDIR /app

RUN pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu
COPY requirements-docker.txt .
RUN pip install -r requirements-docker.txt

# Modelos de busca e codificação do tiktoken baixados na construção: o serviço os carrega com local_files_only
# e não depende da internet para subir. Só os arquivos que o sentence-transformers usa (os repositórios também têm
# ONNX e cópias dos pesos, que dobrariam o tamanho da imagem).
RUN python -c "from huggingface_hub import snapshot_download as s; \
base = ['*.json', 'sentencepiece.bpe.model']; \
s('BAAI/bge-m3', revision='5617a9f61b028005a4858fdac845db406aefb181', allow_patterns=base + ['1_Pooling/*', 'pytorch_model.bin']); \
s('BAAI/bge-reranker-v2-m3', revision='953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e', allow_patterns=base + ['model.safetensors'])" \
 && python -c "import tiktoken; tiktoken.get_encoding('cl100k_base')"
# LEXIA_LLM_URL padrão: o Ollama do computador que roda o Docker (o .env.servico.local do compose pode trocar).
ENV HF_HUB_OFFLINE=1 \
    LEXIA_LLM_URL=http://host.docker.internal:11434

COPY src/ src/
COPY prompts/agentes/ prompts/agentes/
COPY scripts/servir_lexia.py scripts/mcp_datajud.py scripts/

RUN useradd --create-home --uid 1000 lexia && mkdir -p logs && chown lexia logs
USER lexia

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/saude', timeout=4)"
CMD ["python", "scripts/servir_lexia.py", "--host", "0.0.0.0", "--port", "8000"]
