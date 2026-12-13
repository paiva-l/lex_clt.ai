# Serviço do LexIA em produção

Este documento explica como o LexIA responde a uma pergunta de cada vez, para o público em geral, e como uma versão nova substitui a que está no ar. Criado em 2026-11-30, com a v3.5 congelada. **Desde 2026-12-03, a versão congelada é a v3.6** (a v3.5 com a escolha que pode chamar a ferramenta `buscar_fontes`).

## Decisões da usuária (2026-11-30)

- **Público:** o público em geral.
- **Hospedagem:** proposta de usar a Oracle Cloud gratuita (máquina ARM sem GPU) para o banco, a busca e o serviço, e uma API paga por uso para o modelo. A hospedagem ainda não foi escolhida.
- **Resposta bloqueada pelo validador:** tentar outro modelo (Llama 3.1 8B) e mostrar a resposta só se ela passar no validador.
- **Streaming com troca no fim:** o texto aparece enquanto é escrito. Se o validador o bloquear, ele some e entra a nova versão, o fallback ou o aviso. O público pode ver um texto não validado ser retirado.

## Fluxo de uma pergunta

O fluxo está em `src/integracao/servico.py` e repete a v3.6 congelada, que é a v3.5 com a escolha da v3.6 no passo 2:

1. **Busca.** O guardrail de entrada classifica a pergunta, e a busca consulta as 3 bases (3 artigos, 3 decisões e 3 precedentes).
   - Perguntas fora do escopo, institucionais ou de consulta individual recebem a resposta fixa, sem chamar o modelo. Desde 2026-12-03, a de consulta individual indica o campo Consulta processual da página ([consulta_processual.md](consulta_processual.md)), que consulta o DataJud só com o número completo do processo.
   - Se as fontes não couberem na janela de contexto, sai um precedente de cada vez, como na v3.3.
2. **Escolha.** O modelo escolhe até 2 fontes. Esta etapa devolve um JSON, por isso não tem streaming.
   - Sem gatilho, o prompt é o da escolha v3.5, byte a byte.
   - Com gatilho (nenhuma lei entregue é a regra geral, ou uma decisão cita um artigo de código que falta), a escolha recebe a ferramenta `buscar_fontes` (seção da v3.6 abaixo).
3. **Redação.** O modelo escreve só com as fontes escolhidas, em streaming.
   - Se a resposta for cortada no limite de tokens, ela é descartada e refeita uma vez com o dobro do limite.
4. **Validador v3.** Se aprovar, a resposta fica, com o aviso legal acrescentado se faltar.
5. **Segunda passada.** Se o validador bloquear, o texto é descartado e vem a segunda passada da v3.5: busca complementar pela norma citada fora das fontes e reescrita pelo mesmo modelo, ainda com no máximo 2 fontes. A nova versão também passa pelo validador.
6. **Fallback.** Se ainda bloquear, ou se o modelo principal falhar, o texto é descartado e o Llama 3.1 8B escreve com o pedido da redação. A resposta só fica se passar no validador.
7. **Resposta segura.** Se nada passar, o público vê a `RESPOSTA_SEGURA` (procurar um advogado, a Defensoria Pública ou o sindicato) e as fontes encontradas.

**Conferência com a v3.5 (antes da v3.6):** o serviço monta os mesmos pedidos da v3.5. Nas 20 perguntas do `externo_01`, a escolha e a redação são idênticas (mensagens, hash e fontes) às que rodaram no Kaggle. O validador do serviço dá o mesmo resultado: 19 aprovadas e a `ext_19` bloqueada.

## Peças

| Arquivo | O que faz |
|---|---|
| `src/integracao/servico.py` | Fluxo da pergunta, que gera os eventos `etapa`, `texto`, `descartar` e `final` |
| `src/integracao/clientes_llm.py` | Clientes do Ollama (teste local) e de APIs compatíveis com a da OpenAI (produção), com e sem streaming. Retira trechos `<think>` do Qwen3 |
| `src/integracao/api.py` | FastAPI: página, `/saude` e `POST /api/perguntar` (Server-Sent Events). Aplica o limite por IP por hora e o limite de perguntas simultâneas |
| `src/integracao/web/index.html` | Página para o público, com aviso de privacidade e aviso legal. Mostra a resposta em streaming, a troca no fim e as fontes |
| `scripts/servir_lexia.py` | Sobe o serviço, configurado por variáveis de ambiente |
| `requirements-servico.txt` | FastAPI e uvicorn, além do `requirements.txt` |
| `tests/test_integracao_servico.py`, `tests/test_integracao_api.py` | Testes do fluxo, dos clientes e da API, com modelos falsos |
| `src/integracao/ferramentas.py`, `src/integracao/busca_ferramenta.py` | Experimento da v3.6: ferramenta `buscar_fontes` na escolha e o executor da busca (ver abaixo) |
| `scripts/geracao_ferramentas.py`, `scripts/kaggle/gerar_respostas_ferramentas.py` | Medição do experimento no Kaggle, em duas rodadas |
| `tests/test_integracao_ferramentas.py` | Testes do experimento: escolha com ferramenta, executor, serviço, lote e clientes |

## Como rodar

**Local, com o Ollama:**
```
pip install -r requirements.txt -r requirements-servico.txt
set LEXIA_MODELO=qwen3:8b
set LEXIA_MODELO_FALLBACK=nenhum
python scripts/servir_lexia.py --port 8000
```
O banco pgvector precisa estar no ar (`compose.pgvector.yaml`). Sem GPU NVIDIA, o Qwen3 8B fica lento: são minutos por pergunta.

**Produção, com o modelo por API:**
```
LEXIA_LLM=openai
LEXIA_LLM_URL=https://openrouter.ai/api/v1      # ou outro provedor compatível
LEXIA_LLM_CHAVE=...                             # nunca no Git
LEXIA_MODELO=qwen/qwen3-8b
LEXIA_MODELO_FALLBACK=meta-llama/llama-3.1-8b-instruct
LEXIA_CORPO_EXTRA={"...": "..."}                # campos próprios do provedor (ver abaixo)
LEXIA_PROMPT_CACHE=implicito                    # ou chave / marcado (ver "Prompt caching")
LEXIA_DATABASE_URL=postgresql://...
LEXIA_CONFIAR_PROXY=1                           # atrás de nginx/Caddy com HTTPS
python scripts/servir_lexia.py --host 127.0.0.1 --port 8000
```
Os nomes dos modelos e o campo que desliga o raciocínio do Qwen3 variam por provedor. Confira na documentação do provedor escolhido.

## Prompt caching

Criado em 2026-12-02 (`src/integracao/prompt_cache.py`). **O texto dos prompts não muda**: a versão congelada continua igual.

- **Como funciona:** o servidor do modelo só reaproveita o processamento de um prompt se o começo dele for idêntico ao de um pedido anterior. No LexIA, esse começo é a mensagem de sistema de cada etapa (escolha, redação, fallback), que é a mesma em todas as perguntas. A data, as fontes e a pergunta ficam depois, na mensagem do usuário. O teste `tests/test_integracao_prompt_cache.py` garante isso: se alguém puser a data ou a pergunta no prompt de sistema, ele falha.
- **Ollama:** o cache do prefixo é automático enquanto o modelo está carregado. O serviço manda `keep_alive` (`LEXIA_OLLAMA_KEEP_ALIVE`, padrão `30m`; `-1` mantém sempre) para o modelo não ser descarregado entre perguntas. Rode o Ollama com `OLLAMA_NUM_PARALLEL=2` ou mais: com um só slot, a escolha e a redação se alternam e apagam o cache uma da outra. Cada slot ocupa memória para o seu contexto de 16.384 tokens. Todas as etapas usam o mesmo `num_ctx`; um valor diferente faria o Ollama recarregar o modelo.
- **API (`LEXIA_PROMPT_CACHE`):**
  - `implicito` (padrão): não muda o pedido. Serve para provedores com cache automático de prefixo.
  - `chave`: manda `prompt_cache_key` (hash do prefixo) para o provedor mandar pedidos com o mesmo prefixo ao mesmo servidor. Só use se o provedor aceitar o campo.
  - `marcado`: marca a mensagem de sistema com `cache_control`, para provedores que só fazem cache com marca explícita.
- **Medir:** o registro técnico de cada etapa ganhou `prefixo_sha256`, `prompt_tokens` e `tokens_cache` (tokens lidos do cache, quando o provedor informa; o Ollama não informa). Só hashes e contagens, nenhum texto.

## v3.6: tool calling na escolha (congelada em 2026-12-03, ligada por padrão)

Criado em 2026-12-01 para o caso do art. 73 da CLT (ver `docs/estado_integracao.md`). Está em `src/integracao/ferramentas.py` e `src/integracao/busca_ferramenta.py`. Foi um experimento até 2026-12-03, quando a usuária a congelou (ver "Congelamento da v3.6" em `docs/estado_integracao.md`).

- **O que muda:** só a escolha. Ela recebe a ferramenta `buscar_fontes(consulta, base, referencia?)`. Se faltar a regra do ponto central, o modelo pode pedir até 2 buscas. O código busca na base do LexIA: a norma exata, se o modelo informar a referência ("art. 73 da CLT", "Súmula 60 do TST"), ou a consulta só na base pedida. Acrescenta no máximo 3 fontes, com os próximos números, e o modelo escolhe até 2 entre todas.
- **O que não muda:** a busca inicial, que continua obrigatória e feita pelo código, a redação, o validador, a segunda passada e o fallback. O modelo só recebe texto que vem da base.
- **Na página:** aparece a etapa "Buscando uma fonte que faltava…" quando o modelo chama a ferramenta. O rodapé mostra `v3.6`.
- **Falhas:** se o provedor não aceitar ferramentas ou a chamada falhar, a escolha volta à da v3.5. Se a fonte encontrada não couber na janela de contexto, ela sai, e o modelo recebe um aviso.
- **Registro técnico:** para cada chamada, grava a base, se havia referência, a origem do resultado e as unidades encontradas. Não grava o texto da consulta, porque ele pode repetir dados da pergunta.
- **Ligar e desligar:** ligada por padrão. `LEXIA_FERRAMENTAS=0` volta à v3.5 (o rodapé mostra `v3.5`).
- **Medir no Kaggle:** `scripts/geracao_ferramentas.py`. São duas rodadas, com a busca rodando aqui no meio, porque o Kaggle não tem a base:
  1. `preparar` monta os pedidos a partir da v3.5;
  2. rodada 1 no Kaggle;
  3. `continuar` executa as buscas na base local;
  4. rodada 2 no Kaggle;
  5. `importar` junta as rodadas no formato do validador e do juiz.

## Privacidade (LGPD)

- **Registro técnico:** cada pergunta grava uma linha em `logs/lexia_registro.jsonl`, fora do Git. A linha tem versão, data, hash da pergunta, ação, status, modelos, códigos dos bloqueios, unidades das fontes, tempo e tokens gastos. **O texto da pergunta e o da resposta não são gravados.**
- **Endereço IP:** fica só na memória, para o limite por hora, e não é gravado.
- **Aviso na página:** pede para não escrever dados pessoais.
- **Página de privacidade:** `GET /privacidade` (`src/integracao/web/privacidade.html`), ligada ao "Ajuda e privacidade" da página. O responsável aparece como "a pessoa que mantém a Lexo.AI", com o e-mail de contato para pedidos de privacidade.
- **Máscara de dados pessoais** (entrada e saída, `guardrails.mascarar`): CPF, CNPJ, PIS, RG, CTPS, CEP, endereço com número, e-mail, telefone e número de processo. RG, PIS e CTPS sem formato fixo só são mascarados com o nome do documento antes do número; endereço, só com vírgula ou "nº" antes do número. **Nomes de pessoas não são mascarados.**
- **Documentos enviados** (`POST /api/documento`, [leitura_documentos.md](leitura_documentos.md)): lidos pelo worker (`compose.worker.yaml`), sem disco e sem LLM; o arquivo espera até 10 min na memória do Redis e o resultado fica 5 min; o registro `logs/documentos.jsonl` só tem contagens. Os trechos mostrados vão mascarados, inclusive os nomes depois de "RECLAMANTE:" e rótulos parecidos.
- **Avaliação das respostas** (2026-12-11, `src/integracao/avaliacao.py`): depois de cada resposta, a página mostra um balão "Esta resposta ajudou?", que some depois do voto ou do ×.
  - **Código:** o evento final leva um código de uso único (`avaliacao`, válido por 1 hora), e `POST /api/avaliacao` só aceita o voto com ele, uma vez. Não dá para mandar votos inventados nem repetidos. Há também um limite de 60 avaliações por hora por IP.
  - **Registro:** `logs/avaliacoes.jsonl` (`LEXIA_REGISTRO_AVALIACOES`) guarda o voto, o motivo de uma lista fechada (confusa, incompleta, errada, não respondeu), a versão, o status, os rótulos das fontes e o hash da pergunta, o mesmo do registro técnico, para o revisor achar a linha. Sem texto e sem IP.
  - **E-mail:** cada avaliação vai por SMTP para `LEXIA_AVALIACAO_EMAIL` (padrão: o contato da página de privacidade), numa thread, até `LEXIA_AVALIACAO_MAX_DIA` por dia (200). Sem `LEXIA_SMTP_USUARIO` e `LEXIA_SMTP_SENHA`, a avaliação fica só no registro, e a linha de partida do serviço diz isso. O e-mail não está sujeito à poda de 90 dias.
  - **Risco imediato:** depois de uma resposta de risco imediato (CVV, 190), o balão não aparece.
- **Prazo de guarda:** as linhas dos registros (técnico, consulta processual, documentos e abuso) com mais de `LEXIA_RETENCAO_DIAS` dias (padrão 90) são apagadas quando o serviço sobe e na primeira gravação de cada dia (`src/integracao/retencao.py`).

## API dos escritórios (piloto)

`POST /v1/perguntar` (2026-12-11) responde em JSON, com as fontes detalhadas e o público (`advogado` ou `leigo`) escolhido no pedido. O acesso é por chave de cada escritório, com cotas próprias de perguntas e tokens por hora. Só funciona com o motor de agentes e com o arquivo de chaves (`scripts/chaves_api.py`). Detalhes em [api_advogados.md](api_advogados.md).

## Transbordo para um segundo modelo

Implementado em 2026-12-11/12 e **desligado por padrão**.

**Como funciona:**
- Com `LEXIA_MODELO_FALLBACK` e `LEXIA_TRANSBORDO_ESPERA=5`, o cliente principal só espera um 429 de até 5 s. Acima disso, a chamada vai na hora ao modelo de reserva, que no Groq tem cota própria.
- O fallback também entra em falhas comuns (rede, crédito, saída fora do formato).
- O registro marca `transbordo` na chamada desviada, e o painel conta as perguntas desviadas e as chamadas por modelo.

**Candidatos no Groq desta conta:** os Llama não estão disponíveis, então sobram o `openai/gpt-oss-120b` e o `openai/gpt-oss-20b`.

**Ajustes que o gpt-oss precisa** (`LEXIA_CORPO_EXTRA_FALLBACK`):
- `max_tokens` de 6.000, porque o raciocínio conta no teto de saída;
- `modo_json: "objeto"`, porque no modo estrito o Groq devolveu geração vazia (400 `json_validate_failed`) em metade das perguntas, mesmo com o teto maior.

No modo `objeto`, o esquema vai escrito no prompt de sistema e o Pydantic confere a resposta (`src/integracao/clientes_llm.py`).

**Medição** (`scripts/medir_transbordo.py`, `externo_01`, motor de agentes; relatórios em `reports/integracao/transbordo/`, respostas fora do Git):

| | Qwen 27B (principal) | gpt-oss-120b | gpt-oss-20b |
|---|---|---|---|
| Aprovadas | 20 de 20 | 16 de 16 medidas (4 ficaram sem medir: cota diária) | 9 de 20 (11 erros: formato e cota diária) |
| Frases cortadas pelo validador | 8 | 5 | 6 |
| Tokens por pergunta (mediana) | 6.562 | cerca de 6.600 (até 12.500) | 6.962 |

**Leitura lado a lado (Qwen × 120b):** qualidade parecida, com erros diferentes.
- **O 120b acerta melhor** a rescisão indireta por falta de FGTS (ext_05) e o desconto do aviso prévio no pedido de demissão (ext_08). Nessa, o Qwen aplica a Súmula 276 fora do caso.
- **O 120b erra mais:**
  - cita a multa administrativa de 160 BTN como se fosse do trabalhador (ext_02);
  - usa o art. 58-A, de tempo parcial, para banco de horas (ext_04);
  - não diz o que se recebe ao pedir demissão (ext_01).
- **O 20b** omite pontos e corta mais frases. Descartado.

**Achado que vale para os três** (ext_19, horas in itinere): a resposta segue a regra anterior à Reforma de 2017 (art. 58, § 2º da CLT), por causa das decisões antigas na base. Vai para a revisão do advogado.

**Capacidade com o transbordo:** cerca de 33 respostas por dia no Qwen mais umas 28 no 120b, ou seja, perto de 60 por dia no plano gratuito. O transbordo dobra a vazão, mas o teto diário continua baixo para abrir ao público.

## Observabilidade

**LGPD (2026-12-12):** aprovação dos Termos e da Política antes da primeira pergunta (428 sem ela), só a aprovação guardada no Postgres, retirada de dados sensíveis antes do motor, `/termos`, `/contratar` e `/cancelar`: [lgpd.md](lgpd.md).

**Pilha completa (2026-12-12):** Prometheus, Alertmanager, Loki, Jaeger e Grafana, com SLOs, alertas, traces e logs, em [observabilidade.md](observabilidade.md). O script abaixo continua servindo para uma leitura rápida sem a pilha.

`python scripts/painel_observabilidade.py --dias 7 --limite-tokens-dia N` (2026-12-11) lê os quatro registros locais (técnico, avaliações, documentos e abuso). Mostra o resultado no terminal e grava `logs/painel.html`, uma página sem nada carregado de fora; `--sem-html` só mostra no terminal.

O painel junta, por dia:
- **Uso:** perguntas, versões e ações da Triagem. O tipo do caso sensível não está nos registros, só no Grafana ([lgpd.md](lgpd.md)).
- **Qualidade (eval online):** aprovadas, resposta segura, fixas, erros e os motivos das frases reprovadas pelo validador.
- **Latência:** p50 e p95 do tempo total, sem contar as respostas fixas, e de cada etapa dos agentes (pesquisa, análise, comunicação, validação). Inclui a espera por limite por minuto do provedor (429), que o cliente agora grava em `espera_429` de cada chamada.
- **Custo:** tokens por dia, mediana e maior por pergunta, e a fração do limite diário.
- **Avaliação do público:** sim/não, taxa de "ajudou" e motivos do "não", por versão.
- **Documentos e abuso:** leituras por status, origem e tempo; eventos de abuso por tipo.

**Limites:**
- Os registros só têm a data, então não há série por hora.
- Não há rastreio distribuído: o "trace" é o `rastro` de cada linha.
- A avaliação offline (juiz) continua nos notebooks e no Kaggle.

## Abuso e tamanho dos pedidos

- **Orçamento de tokens por pessoa** (2026-12-11, `LEXIA_TOKENS_POR_HORA`, padrão 30.000; 0 desliga): janela deslizante de 1 hora por IP, na memória (`api.OrcamentoTokens`).
  - **Como desconta:** cada resposta desconta os tokens de entrada e de saída informados pelo provedor. O motor os manda no campo `tokens` do evento final, e a API tira o campo antes de mandar o evento à página.
  - **Quando recusa:** com o orçamento gasto, 429 "Você atingiu o limite de uso desta hora" e evento `limite_tokens` no registro de abuso. A pergunta que começa dentro do orçamento termina.
  - **Resposta sem evento final:** se a página foi fechada ou houve erro, são descontados `TOKENS_SEM_FINAL` (6.000), porque o motor de agentes segue rodando e gastando.
  - **Por quê:** uma pergunta gasta cerca de 6.000 tokens; medido no Groq em 2026-12-11: 5.284, 5.560 e 6.137, com 2 chamadas e quase tudo de entrada. O plano gratuito dá, por modelo, 8.000 tokens por minuto e **200.000 por dia** (confirmado pela mensagem de erro do Groq em 2026-12-12), para o serviço todo. Isso dá cerca de 33 respostas completas por dia no modelo principal.
  - **Contagem na v3.6:** fica abaixo do gasto real quando há rodada da ferramenta ou redação refeita por corte, porque essas chamadas não guardam o uso (`servico.tokens_das_etapas`).
  - **Consulta processual:** a classificação por LLM, quando as regras não decidem, não entra no orçamento.
- **Consumo por dia:** o registro técnico tem `tokens` por pergunta e, nos agentes, `prompt_tokens` e `tokens_saida` de cada chamada no rastro. `python scripts/resumo_tokens.py --dias 7 --limite-dia N` mostra perguntas, tokens, mediana, maior gasto e a fração de um limite diário.
- **Tamanho:** a pergunta tem de 3 a 1.500 caracteres (400 fora disso). O corpo do pedido tem no máximo 16 KB: o Caddy corta acima disso (`request_body`, em `deploy/oracle/instalar_oracle.sh`) e a própria API também (413; sem `Content-Length`, 411), para valer sem o Caddy. A exceção é o envio de documento (`/api/documento`), que vai até 10 MB nos dois, conta no limite por hora e espera numa fila de até 20, com 2 minutos por leitura (ver "Worker e limites" em [leitura_documentos.md](leitura_documentos.md)).
- **Cabeçalhos de segurança no Caddy:** HSTS de 1 ano, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy` sem câmera, microfone e localização, e sem o cabeçalho `Server`. Não há `Content-Security-Policy`, porque a página tem script e estilo dentro do HTML e usa o Google Fonts.
- **Cabeçalhos de segurança no próprio serviço** (`src/integracao/cabecalhos.py`, valem também sem o Caddy):
  - nas páginas, `Content-Security-Policy`: só rodam os scripts do próprio site e os embutidos na página, pela impressão digital SHA-256 calculada da página como ela sai (nada de `unsafe-inline` nem `unsafe-eval` em scripts); sem frames de outros sites, sem `<object>`, sem `<base>` e sem formulário para fora. É a segunda barreira contra XSS, depois do `formatar` que escapa o texto do modelo;
  - nas respostas de `/api/`, `Cache-Control: no-store`: o navegador não grava respostas, leituras de documento nem consultas de processo no disco.
- **Registro de abuso:** `logs/abuso.jsonl` (`LEXIA_REGISTRO_ABUSO`) recebe as recusas (429 limite por hora, 429 `limite_tokens`, 503 ocupado, 413, 411, 400) e os sinais `instrucao_suspeita` e `dados_pessoais`. Sem texto e sem IP: a origem é um HMAC do IP com um segredo sorteado a cada dia, que só fica na memória.
- **Alerta:** quando a mesma origem chega a `LEXIA_ALERTA_ABUSO` eventos no dia (padrão 30), sai uma linha `[abuso]` no log do serviço.
- **Resumo:** `python scripts/resumo_abuso.py --dias 7` mostra, por dia, os eventos por tipo, o número de origens e as mais ativas.
- **Limites que continuam:** o limite por hora é por IP e fica na memória (zera ao reiniciar, um processo só); não há contas de usuário nem bloqueio automático. A detecção de injeção é por expressões (`guardrails.INJECAO`).

## Como atualizar (versões)

1. **Uma versão por tag.** Cada versão congelada ganha uma tag no Git (`v3.5`, `v3.6`…) e o servidor roda sempre uma tag, nunca o `main`. O `VERSAO` em `servico.py` aparece em `/saude` e no rodapé da página.
2. **Regra para promover uma versão nova:**
   - ela roda as 111 perguntas da curadoria e o `externo_01`;
   - entra no ar só se não bloquear mais respostas que a versão atual e se passar pela revisão do advogado.

   Isso segue a regra de só abrir uma versão nova quando o juiz 27B ou o advogado apontarem um erro.
3. **Voltar atrás:** basta subir a tag anterior. As versões da legislação convivem no banco (`VERSOES_LEGISLACAO`), então uma lei nova entra como versão nova, sem apagar a que está no ar.
4. **Banco:** as atualizações do banco (legislação nova, precedentes) são feitas antes de trocar a tag e não podem quebrar a versão que está no ar.

## Antes de abrir ao público

- [ ] **Medir a v3.5 pela API.** O modelo da API não é idêntico ao `qwen3:8b-q8_0` do Ollama, porque a quantização e o provedor mudam. Rodar as 111 perguntas e o `externo_01` pela API e comparar com a v3.5 do Kaggle.
- [ ] **Saída estruturada.** Confirmar que o provedor aceita `response_format` com `json_schema`, usado na escolha. Se não aceitar, a escolha pode vir vazia.
- [ ] **Prompt caching na API.** Conferir se o provedor escolhido faz cache do prefixo para o Qwen3 8B (`tokens_cache` no registro técnico) e qual modo de `LEXIA_PROMPT_CACHE` ele aceita.
- [ ] **Raciocínio do Qwen3.** Confirmar como o provedor desliga o modo de raciocínio (`LEXIA_CORPO_EXTRA`). O filtro de `<think>` protege o texto, mas não o custo nem o tempo.
- [ ] **Tempo de busca na Oracle.** Medir a busca no ARM sem GPU, com o BGE-M3 e o reranker `bge-reranker-v2-m3` no processador.
- [ ] **Juiz 27B na v3.6:** `laisapaiva93/lexia-juiz-gemma3-27b-v3-6-fontes-novas`. A v3.6 foi congelada antes dele, com empate no validador.
- [ ] **Segunda passada e fallback com a v3.6:** a medição do Kaggle foi só da 1ª passada.
- [ ] **Revisão do advogado** nas páginas da v3.6 (e da v3.5) e do `externo_01`.
- [ ] **HTTPS e domínio:** proxy reverso (Caddy ou nginx) na frente do uvicorn.
- [ ] **Lacunas de conteúdo de memória** registradas para a v3.6 (`docs/estado_integracao.md`, seção de 2026-11-30).
