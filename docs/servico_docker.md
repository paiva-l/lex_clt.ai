# Serviço do LexIA em Docker

O serviço web (`scripts/servir_lexia.py`, FastAPI) roda em container, separado dos notebooks e do Kaggle. A página
chama a API por HTTP, como fora do Docker. Configuração do serviço em si: [servico_producao.md](servico_producao.md).

## O que fica onde

| Peça | Onde | Versão |
|---|---|---|
| Serviço (código, validador, página) | imagem `lexia-servico:v3.6` ([Dockerfile](../Dockerfile)) | código do repositório; dependências fixas em [requirements-docker.txt](../requirements-docker.txt), Python 3.14 |
| Modelos de busca | dentro da imagem, baixados na construção | `BAAI/bge-m3` @ `5617a9f6…`, `BAAI/bge-reranker-v2-m3` @ `953dc6f6…` |
| Banco (pgvector) | serviço `postgres` de [compose.pgvector.yaml](../compose.pgvector.yaml) | `pgvector/pgvector:0.8.7-pg17`, volume `pgvector_data` |
| LLM | Ollama do computador (padrão), Ollama do compose ou API hospedada | v3.6: `qwen3:8b-q8_0`, fallback `llama3.1:8b` |

A imagem não leva o LLM, os dados da base, a pasta `output/` nem segredos ([.dockerignore](../.dockerignore) só deixa
entrar `src/`, os dois scripts do serviço e o requirements). Com os modelos de busca dentro, ela sobe sem internet,
mas fica grande (perto de 6 GB).

## Subir

1. `.env.pgvector.local` com a senha do banco (já usado pelo pgvector) e, se for preciso, `.env.servico.local`
   copiado de [.env.servico.example](../.env.servico.example): DataJud, limites, outro LLM.
2. Construir e subir o banco e o serviço juntos:

   ```
   docker compose --env-file .env.pgvector.local -f compose.pgvector.yaml -f compose.servico.yaml up -d --build
   ```

3. Abrir `http://127.0.0.1:8000`. A porta muda com `LEXIA_PORTA` no `.env.pgvector.local`. O serviço só escuta no
   próprio computador: para abrir ao público, ponha um proxy reverso com HTTPS (nginx, Caddy) na frente e
   `LEXIA_CONFIAR_PROXY=1`.

O container fica "healthy" quando o `/saude` responde. O primeiro início leva alguns minutos (carrega os modelos de
busca). Os registros técnicos vão para `logs/` do repositório, montado no container. Em servidor Linux, a pasta
`logs/` precisa aceitar escrita do usuário 1000, o do container.

## O LLM: três jeitos

- **Ollama do computador (padrão).** O container fala com `host.docker.internal:11434`. Nesta máquina (AMD RX 5700 XT)
  é o único jeito de usar a GPU: o Docker Desktop no Windows não passa GPU AMD para containers.
- **Ollama do compose**, para um servidor Linux com GPU NVIDIA (16 GB ou mais para o q8_0 com contexto de 16k):

  ```
  docker compose --env-file .env.pgvector.local -f compose.pgvector.yaml -f compose.servico.yaml --profile ollama up -d --build
  docker compose -f compose.pgvector.yaml -f compose.servico.yaml exec ollama ollama pull qwen3:8b-q8_0
  docker compose -f compose.pgvector.yaml -f compose.servico.yaml exec ollama ollama pull llama3.1:8b
  ```

  e `LEXIA_LLM_URL=http://ollama:11434` no `.env.servico.local`. A imagem do Ollama é a 0.40.16, a das medições.
  Confira com `ollama show --modelfile` ou `ollama list` que os digests são os de
  [resultados_multiagentes.md](resultados_multiagentes.md).
- **API hospedada** (`LEXIA_LLM=openai`, por exemplo o OpenRouter, ou um vLLM próprio). Não precisa de GPU, mas o
  modelo do provedor não é o arquivo `qwen3:8b-q8_0` validado. Antes de usar com o público, repita a medição da v3.6
  (111 + 20 perguntas) com ele.

## Antes de publicar

Ver [checklist_licencas_publicacao.md](checklist_licencas_publicacao.md): "Built with Llama" no site, atribuições
das bases, aviso de IA e as pendências de dados. Se a imagem for publicada num registro (Docker Hub etc.), ela leva os
modelos de busca e passa a ser redistribuição deles. Confira as licenças do bge-m3 e do reranker antes disso.
