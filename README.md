# lex_clt.ai — Lexo.AI

[![Testes do servidor](https://github.com/paiva-l/lex_clt.ai/actions/workflows/testes-servidor.yml/badge.svg)](https://github.com/paiva-l/lex_clt.ai/actions/workflows/testes-servidor.yml)
[![Testes da página](https://github.com/paiva-l/lex_clt.ai/actions/workflows/testes-web.yml/badge.svg)](https://github.com/paiva-l/lex_clt.ai/actions/workflows/testes-web.yml)

![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17%20%2B%20pgvector-4169E1?logo=postgresql&logoColor=white)
![Embeddings](https://img.shields.io/badge/Embeddings-BGE--M3%20(BAAI)-F97316)
![LLM](https://img.shields.io/badge/LLM-Qwen3%20%C2%B7%20Groq-7C3AED)
![Agentes](https://img.shields.io/badge/Motor-multiagentes-8B5CF6)
![OCR](https://img.shields.io/badge/OCR-RapidOCR-0EA5E9)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![Redis](https://img.shields.io/badge/Fila-Redis%20%2B%20RQ-DC382D?logo=redis&logoColor=white)
![MLflow](https://img.shields.io/badge/MLflow-experimentos-0194E2?logo=mlflow&logoColor=white)
![Airflow](https://img.shields.io/badge/Airflow-orquestra%C3%A7%C3%A3o-017CEE?logo=apacheairflow&logoColor=white)
![LGPD](https://img.shields.io/badge/LGPD-consentimento%20por%20finalidade-16A34A)
![Licença](https://img.shields.io/badge/Licen%C3%A7a-MIT-EAB308)

A **Lexo.AI** explica direitos e processos trabalhistas em linguagem simples. Cada resposta se apoia na legislação, na
jurisprudência e em precedentes, e mostra de onde saiu cada informação. O nome interno do código é **LexIA**: é o
prefixo das variáveis de ambiente (`LEXIA_*`) e de vários arquivos.

A Lexo.AI informa e orienta; não substitui a análise de um advogado.

## O que já funciona

O serviço está no ar em ambiente de teste: uma página web e uma API, servidas pelo FastAPI.

| Funcionalidade | Como funciona |
|---|---|
| Perguntas sobre direitos | Busca nas três bases, redação pelo modelo de linguagem e conferência frase a frase; a resposta cita até 2 fontes |
| Leitura de documentos | Recebe PDF ou foto, extrai o texto (PyMuPDF e RapidOCR) e devolve o tipo do documento, o resultado e os pedidos, cada um com o trecho de onde saiu ([leitura_documentos.md](docs/leitura_documentos.md)) |
| Consulta processual | Movimentação de um processo público pelo DataJud do CNJ, só com o número CNJ completo ([consulta_processual.md](docs/consulta_processual.md)) |
| Glossário e calculadora | Termos jurídicos com resposta fixa, sem IA, e cálculos trabalhistas simples |
| API para escritórios | `POST /v1/perguntar` com chave própria ([api_advogados.md](docs/api_advogados.md)) |
| Direitos do titular (LGPD) | Consentimento por finalidade, consulta e revogação da aprovação ([lgpd.md](docs/lgpd.md)) |
| Aplicativo | A página pode ser instalada no celular como app (PWA) |

## Como uma pergunta é respondida

Um orquestrador coordena **5 agentes** ([motor_agentes.md](docs/motor_agentes.md), código em `src/agentes/`):

1. **Triagem:** escolhe o caminho. Termos do glossário recebem resposta fixa, sem IA; um classificador de ML reconhece o tipo da pergunta.
2. **Pesquisa:** busca híbrida (lexical + vetorial com BGE-M3), fusão por RRF e reordenação com reranker nas três bases.
3. **Análise:** o modelo de linguagem redige a explicação a partir das fontes. Há um modelo de reserva (fallback) quando o principal falha ou chega ao limite de uso.
4. **Comunicação:** reescreve em linguagem simples.
5. **Validação:** confere cada frase contra as fontes. Pode devolver o texto para a Análise refazer as frases (1 vez) ou para a Pesquisa buscar de novo (1 vez).

No fim, o texto passa de novo pelo validador da versão congelada (v3.6). Se não passar, a pessoa recebe uma resposta segura, sem afirmação sem fonte. Guardrails barram perguntas fora do escopo na entrada e conferem a saída.

### Bases de conhecimento

| Base | Conteúdo | No banco |
|---|---|---|
| Legislação | CLT e normas relacionadas, atualizadas pela EC 141 | 65.086 trechos |
| Jurisprudência | Recorte de 20.000 decisões do TST, dos TRTs 10, 13 e 17 e do STF | 303.257 trechos |
| Precedentes | Súmulas, OJs e teses de recursos repetitivos (IRR) | 1.493 registros |

Os trechos e os vetores ficam no PostgreSQL com pgvector, fora do repositório ([pgvector.md](docs/pgvector.md)).

## Tecnologias

| Área | O que é usado |
|---|---|
| Serviço | FastAPI, página em HTML e JavaScript sem framework, PWA |
| Busca | BGE-M3, busca híbrida, RRF, reranker `bge-reranker-v2-m3`, PostgreSQL 17 + pgvector |
| Geração | Qwen3 pela API do Groq (local: Ollama), com modelo de fallback e janela de contexto de 16 mil tokens |
| Verificação | Validação frase a frase, guardrails de entrada e saída, juiz automático Gemma 3 27B na avaliação |
| Documentos | PyMuPDF, RapidOCR, fila Redis + RQ |
| Dados externos | DataJud do CNJ, também como servidor MCP ([datajud_mcp.md](docs/datajud_mcp.md)) |
| Treino e avaliação | Notebooks no Kaggle com GPU NVIDIA, fine-tuning com LoRA, MLflow ([mlflow.md](docs/mlflow.md)) |
| Orquestração | Apache Airflow ([airflow.md](docs/airflow.md)) |
| Observabilidade | Prometheus, Grafana, Loki, Alertmanager, OpenTelemetry + Jaeger ([observabilidade.md](docs/observabilidade.md)) |
| Entrega | Docker e Docker Compose, GitHub Actions |

## Estrutura do repositório

```text
.
├── src/
│   ├── agentes/              # motor de 5 agentes + orquestrador (o que o serviço usa)
│   ├── integracao/           # API (FastAPI), busca, validador, guardrails, LGPD, métricas e a página (web/)
│   ├── documentos/           # leitura de PDF e foto (OCR) e fila de tarefas
│   ├── consulta_processual/  # consulta ao DataJud e ponte MCP
│   ├── datajud/              # cliente do DataJud
│   ├── precedentes/          # base de súmulas, OJs e teses
│   ├── jurisprudencia/       # preparação da base de jurisprudência
│   ├── storage/              # acesso ao pgvector
│   └── multiagentes/         # primeira versão com LangGraph (2 agentes); não é usada pelo serviço
├── notebooks/                # experimentos de cada etapa, salvos com as saídas
│   ├── 01_legislacao/  02_jurisprudencia/  03_integracao/  04_multiagentes/  05_docs_precedentes/
├── scripts/                  # linha de comando: servir, avaliar, preparar dados, MLflow
├── orquestracao/             # fluxos (DAGs) do Airflow
├── observabilidade/          # configuração do Prometheus, Grafana, Loki e Alertmanager
├── deploy/                   # arquivos de hospedagem
├── tests/                    # cerca de 1.000 testes em Python e 80 da página (Vitest)
├── data/                     # gabaritos de avaliação e os trechos da legislação usados nos testes
├── reports/                  # relatórios gerados pelos notebooks e scripts
├── prompts/                  # prompts versionados
└── docs/                     # documentação de cada parte
```

## Como executar

- **Instalação completa numa máquina nova** (banco, modelos, página): [instalacao_local.md](docs/instalacao_local.md).
- **Serviço em Docker:** [servico_docker.md](docs/servico_docker.md).
- **Configuração do serviço** (variáveis `LEXIA_*`, limites, e-mail): [servico_producao.md](docs/servico_producao.md).
- **Hospedagem:** [hospedagem_oracle.md](docs/hospedagem_oracle.md) e [hospedagem_hf_spaces.md](docs/hospedagem_hf_spaces.md).

O banco com os vetores (cerca de 4 GB) não está no repositório; a instalação usa um dump separado.

### Testes

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements-testes.txt
python -m pytest tests

npm install
npm test        # testes da página (Node 18 ou mais novo)
```

Os testes usam busca, modelo e Redis falsos. A única coisa baixada da internet é o tokenizador `cl100k_base`, na
primeira vez; ele fica guardado em `~/.cache/lexia/tiktoken`, e daí em diante os testes rodam sem rede. No GitHub, os
testes rodam sozinhos a cada mudança (`.github/workflows/`).

### Arquivos de dependências

Cada arquivo atende a uma parte e é usado por um Dockerfile, pelos testes ou por um notebook:

| Arquivo | Para quê |
|---|---|
| `requirements-servico.txt` | Serviço web |
| `requirements-docker.txt` | Imagem Docker do serviço (versões fixas) |
| `requirements-worker.txt` | Fila de leitura de documentos (Redis + RQ) |
| `requirements-testes.txt` | Testes do servidor no GitHub Actions |
| `requirements-mlflow.txt` | MLflow (também na imagem do Airflow) |
| `requirements-mcp-datajud.txt` | Servidor MCP do DataJud |
| `requirements.txt` | Notebooks de legislação |
| `requirements-jurisprudencia.txt` e `requirements-chunking-jurisprudencia.txt` | Notebooks de jurisprudência |
| `requirements-multiagentes.txt` e `requirements-buscador-local.txt` | Versão com LangGraph (`src/multiagentes/`) |

## Avaliação

As versões do motor são congeladas e avaliadas antes de entrar em uso: 111 perguntas de curadoria (protegidas, fora do
repositório), juiz automático Gemma 3 27B e revisão de um advogado. O estado atual e o histórico estão em
[estado_integracao.md](docs/estado_integracao.md); o registro das versões e das medições fica no MLflow.

## Privacidade (LGPD)

- Consentimento por finalidade antes de usar o serviço, com consulta e revogação a qualquer momento.
- Dados sensíveis (CPF, saúde etc.) são retirados das perguntas antes de irem ao modelo.
- Os registros técnicos não guardam o texto das perguntas nem das respostas.
- Documentos enviados são apagados em poucos minutos.

Detalhes em [lgpd.md](docs/lgpd.md). A Política de Privacidade e os Termos de Uso ficam em `src/integracao/web/`.

## Limitações

- As respostas podem conter erros ou deixar de citar uma fonte relevante. A Lexo.AI não substitui um advogado.
- A jurisprudência cobre um recorte de 20.000 decisões, não a base inteira.
- Estimativas de resultado, cálculo de prazos e estratégia jurídica estão fora do escopo.

## Contribuições

Sugestões e relatos de problemas são bem-vindos por meio de issues. Não inclua dados pessoais, documentos processuais
reais ou credenciais nas issues e nos pull requests.

## Licença

O código está sob a [licença MIT](LICENSE). As fontes de dados e os modelos usados têm condições próprias de uso,
listadas em [checklist_licencas_publicacao.md](docs/checklist_licencas_publicacao.md). A base de jurisprudência é
privada: os CPFs estão mascarados, mas ela não está anonimizada e não deve ser redistribuída.
