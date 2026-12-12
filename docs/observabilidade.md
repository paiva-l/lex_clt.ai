# Observabilidade

Desde 2026-12-12. A pilha tem cinco peças, todas em Docker e com as portas só em `127.0.0.1`:

| Peça | Função | Endereço local |
|---|---|---|
| Prometheus | Métricas, SLOs e regras de alerta | http://localhost:9090 |
| Alertmanager | Envia os alertas por e-mail | http://localhost:9093 |
| Loki + Alloy | Logs: os registros JSONL de `logs/` | via Grafana |
| Jaeger | Traces, recebidos por OTLP | http://localhost:16686 |
| Grafana | Painel "Lexo.AI: visão geral" | http://localhost:3000 |

O serviço expõe `/metrics` e manda os traces. O resto fica no `compose.observabilidade.yaml`.

O script `scripts/painel_observabilidade.py`, de 2026-12-11, continua existindo para uma leitura rápida dos registros sem a pilha.

## Como subir

```
python scripts/preparar_observabilidade.py          # segredos em observabilidade/segredos/ (fora do Git)
docker compose -f compose.observabilidade.yaml up -d
```

No `.env.servico.local`:
- `LEXIA_METRICAS_TOKEN`: o preparar já põe;
- `LEXIA_OTLP_URL=http://127.0.0.1:4318`.

Depois, reinicie o serviço. A linha de partida mostra "métricas em /metrics · traces para …".

**Acesso ao Grafana:** usuário `admin`; a senha está em `observabilidade/segredos/grafana_senha`. O painel abre como página inicial.

**Com o serviço em contêiner** (Oracle):
```
LEXIA_ALVO_METRICAS=servico docker compose -f compose.pgvector.yaml -f compose.servico.yaml -f compose.worker.yaml \
  -f compose.observabilidade.yaml up -d
```
No serviço, use `LEXIA_OTLP_URL=http://jaeger:4318`. Para ver o Grafana de fora, use um túnel SSH (`ssh -L 3000:127.0.0.1:3000 …`), nunca uma porta aberta. O Caddy responde 404 em `/metrics`.

## Cardinalidade: poucos rótulos nas métricas, o detalhe nos logs e traces

Uma métrica com um rótulo que cresce com o uso, como IP, id de chave, hash da pergunta ou URL bruta, vira milhares de séries. Isso deixa o Prometheus lento e caro. Por isso:

- **Rótulos permitidos** (conjuntos pequenos e fechados, `src/integracao/metricas.py`):

  | Rótulo | Valores |
  |---|---|
  | `rota` | o modelo da rota do FastAPI (`/api/documento/{tarefa}`), nunca o caminho; qualquer outro caminho vira `outra` |
  | `codigo` | código HTTP |
  | `motor`, `status`, `publico`, `etapa`, `resultado`, `evento`, `voto` | listas fixas; fora delas, `outro` |
  | `modelo` | os 1 ou 2 modelos em uso |

  Um teste confere que um robô varrendo `/wp-admin/…` não cria séries novas.
- **O detalhe de cada pedido** fica:
  - **nos logs**, nos registros JSONL que o Loki recebe: hash da pergunta, fontes, rastro dos agentes, tokens, id da chave na API dos escritórios;
  - **nos traces**, nos atributos dos spans: modelo, tokens, chave, status.
- **Rótulos do Loki:** só `arquivo` (qual registro) e `status`.
- **Ligação entre log e trace:** cada linha do registro técnico leva o `trace_id`. No Grafana, um clique nele abre o trace no Jaeger.
- **Volume:** a pilha toda gerou 148 séries `lexia_*` no teste (os histogramas são a maior parte).

## Métricas (Prometheus)

| Métrica | Tipo | Rótulos | Para quê |
|---|---|---|---|
| `lexia_requisicoes_total` | contador | rota, codigo | Pedidos e erros HTTP |
| `lexia_requisicao_segundos` | histograma | rota | Tempo até os cabeçalhos |
| `lexia_respostas_total` | contador | motor, status, publico | Respostas: aprovada, resposta_segura, fixa, erro |
| `lexia_resposta_segundos` | histograma | motor | Tempo da pergunta à resposta final (o que a pessoa espera) |
| `lexia_etapa_segundos` | histograma | etapa | Cada agente do motor |
| `lexia_llm_chamadas_total` | contador | modelo, resultado | ok, transbordo, fallback |
| `lexia_llm_tokens_total` | contador | modelo, tipo | Entrada e saída (custo e cota diária) |
| `lexia_llm_espera_429_segundos_total` | contador | modelo | Espera pelo limite por minuto do provedor |
| `lexia_recusas_total` | contador | evento | Registro de abuso |
| `lexia_avaliacoes_total` | contador | voto | Balão "ajudou?" |
| `lexia_perguntas_em_andamento` | gauge | | Comparar com o máximo de 4 |

As métricas de resposta, etapa e modelo saem da mesma linha do registro técnico (`metricas.observar_registro`). Assim, o painel e o registro contam a mesma coisa.

`/metrics` só responde com `Authorization: Bearer <LEXIA_METRICAS_TOKEN>`. Sem o token configurado, a rota responde 404.

## SLOs

Janela de 28 dias. As regras estão em `observabilidade/prometheus/regras.yml`.

| SLO | Meta | SLI | Fica de fora |
|---|---|---|---|
| Disponibilidade | 99% | Perguntas sem erro: sem HTTP 5xx e sem erro do motor | 4xx (limites e pedidos inválidos são recusas de propósito) |
| Latência | 95% em até 60 s | Respostas que chamam o modelo, da pergunta à resposta final | Respostas fixas (0 s), para não melhorar o número à toa |
| Qualidade (eval online) | 85% | Aprovadas pelo validador entre as que chegaram ao modelo | |

**Orçamento de erros:** 1% das perguntas em 28 dias. O painel mostra quanto sobra. Abaixo de 25%, não entra mudança arriscada até ele se recuperar.

**Por que essas metas:**
- **Latência:** hoje a mediana é de 25 a 50 s e quase tudo é busca e espera do modelo. 60 s é o ponto em que a pessoa desiste.
- **Qualidade:** as aprovações medidas ficam entre 90% e 100% (`externo_01`: 20 de 20). 85% dá margem sem esconder uma queda.
- **Revisão:** as metas valem para o piloto e devem ser revistas com dados de uso real.

## Alertas (Alertmanager)

| Alerta | Quando | Severidade |
|---|---|---|
| `LexiaTaxaDeErrosAcimaDe5PorCento` | Mais de 5% das perguntas com erro em 10 min, com ao menos 2 erros, por 5 min. Dispara antes da reclamação | crítica |
| `LexiaQueimaRapidaDoOrcamentoDeErros` | Erros acima de 14,4% em 1 h e em 5 min: 2% do orçamento do mês numa hora | crítica |
| `LexiaQueimaLentaDoOrcamentoDeErros` | Erros acima de 6% em 6 h e em 30 min | aviso |
| `LexiaLatenciaP95Alta` | p95 acima de 60 s por 10 min | aviso |
| `LexiaQualidadeBaixa` | Menos de 70% aprovadas na última hora, com ao menos 5 respostas | aviso |
| `LexiaCotaDiariaDeTokens` | Um modelo acima de 160.000 tokens em 24 h, ou seja, 80% dos 200.000 do Groq gratuito | aviso |
| `LexiaTransbordoFrequente` | Mais de 30% das chamadas indo ao modelo de reserva por 15 min | aviso |
| `LexiaServicoFora` | O Prometheus não lê o `/metrics` por 2 min | crítica |
| `LexiaRecusasEmExcesso` | Mais de 50 recusas ou sinais de abuso em 10 min | aviso |

- **Envio:** por e-mail para o contato da página de privacidade (digital.forensics.tracing@gmail.com), pela mesma conta SMTP das avaliações. A senha de app fica em `observabilidade/segredos/smtp_senha`.
- **Repetição:** críticos a cada 1 h, avisos a cada 4 h. Um crítico segura o aviso do mesmo assunto, e "serviço fora" segura todos os avisos.
- **Testes:** `observabilidade/prometheus/testes_regras.yml` tem 6 casos:
  - 6% de erros dispara;
  - 4% não dispara;
  - um erro isolado não dispara;
  - um 429 não conta como erro;
  - cota diária;
  - serviço fora.

  Para rodar:
  ```
  docker run --rm -v "$PWD/observabilidade/prometheus:/p" --entrypoint promtool prom/prometheus:v3.1.0 test rules /p/testes_regras.yml
  ```

## Traces (OpenTelemetry → Jaeger)

`src/integracao/rastreio.py`. Os spans seguem um nome por camada, os mesmos de quando o serviço crescer:

| Camada | Spans | Onde |
|---|---|---|
| `gateway` | `gateway POST /api/perguntar` (rota, método, código) | middleware da API |
| `auth` | `auth.chave` (API dos escritórios), `auth.limites` (por IP ou por chave) | rotas de pergunta |
| `pedidos` | `pedidos.agentes` (a pergunta inteira); `pedidos.triagem`, `.pesquisa`, `.analise`, `.comunicacao`, `.validacao`; `llm` (cada chamada: modelo, tokens, espera 429); `llm.desvio` (fallback ou transbordo) | motor de agentes |
| `pagamentos` | `pagamentos.cota` (cota de tokens de cada escritório: o ponto onde a cobrança vai entrar) | `/v1/perguntar` |
| `bancos` | `bancos.pgvector` (busca e reforço), `bancos.redis` (fila de documentos) | Pesquisa, Reforço, fila |

- **Privacidade:** nenhum span leva o texto da pergunta ou da resposta, nem o IP. Há teste para isso.
- **Threads:** o trace atravessa a thread dos agentes; o contexto é levado de propósito, porque a resposta sai em streaming.
- **v3.6:** o motor congelado só tem o span `gateway`.
- **Armazenamento:** desde 2026-12-12, em disco (Badger, volume `jaeger_dados`), com prazo de vida de **48 h**. Cada trace é apagado sozinho 2 dias depois de chegar ([observabilidade/jaeger/jaeger.yml](../observabilidade/jaeger/jaeger.yml)), o prazo da Política de Privacidade ([lgpd.md](lgpd.md)).
- **Medido em 2026-12-12:** uma pergunta deu um trace de 17 spans no Jaeger, com o transbordo visível em `llm.desvio`.

## Logs (Loki)

- **Coleta:** o Alloy lê `logs/*.jsonl` (registro técnico, avaliações, documentos, abuso, uso da API, consulta processual) e manda ao Loki.
- **Conteúdo:** os registros já não têm texto de pergunta nem IP, e o Loki recebe a mesma coisa.
- **Retenção:** 90 dias, o mesmo prazo dos registros (`LEXIA_RETENCAO_DIAS`).
- **No painel:**
  - **Tendência:** linhas por arquivo a cada 5 min, para ver se as recusas sobem ou as respostas caem.
  - **Status:** respostas por status vindas do log, para comparar com o mesmo gráfico das métricas.
  - **Registro técnico:** a lista de linhas, com o link do `trace_id`.

## Painel do Grafana

O painel está em `observabilidade/grafana/paineis/lexo_ai.json` e é criado na partida, só para leitura.

1. **SLOs (28 dias):** disponibilidade, respostas em até 60 s, aprovadas pelo validador e orçamento de erros restante. A meta vai no título; vermelho abaixo dela e verde nela.
2. **Tráfego, erros e latência:** pedidos por minuto por rota, taxa de erros com a linha de 5% e tempo de resposta p50/p95 com a linha de 60 s.
3. **Motor e modelo:**
   - tempo por etapa (p95);
   - respostas por status;
   - tokens em 24 h por modelo, contra a cota de 200.000;
   - chamadas por resultado (ok, transbordo, fallback);
   - espera por 429;
   - recusas.
4. **Público e alertas:** avaliações por dia, perguntas em andamento e alertas disparados agora.
5. **Logs:** tendência, status e o registro técnico.

**Cores:** a paleta categórica é validada para daltonismo e contraste no fundo escuro (azul `#338ced`, laranja `#e76624`, verde-água `#00a888`, mostarda `#d28e05`). A cor segue a entidade, e as cores de estado (verde, amarelo e vermelho) ficam só nos limites e nos SLOs, sempre com o nome ao lado. Cada gráfico tem um eixo só.

## Pendências

- **Dados reais:** as metas dos SLOs devem ser revistas depois de algumas semanas de uso.
- **Traces:** para mais de 2 dias, o prazo da Política precisa mudar antes.
- **Oracle:** subir a pilha junto com o serviço, quando o deploy for autorizado.
- **Regras:** um alerta de "sem tráfego" ainda não existe. Ele só faz sentido com uso constante.
