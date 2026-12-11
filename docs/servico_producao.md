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

- **Registro técnico:** cada pergunta grava uma linha em `logs/lexia_registro.jsonl`, fora do Git. A linha tem versão, data, hash da pergunta, ação, status, modelos, códigos dos bloqueios, unidades das fontes e tempo. **O texto da pergunta e o da resposta não são gravados.**
- **Endereço IP:** fica só na memória, para o limite por hora, e não é gravado.
- **Aviso na página:** pede para não escrever dados pessoais.
- **Página de privacidade:** `GET /privacidade` (`src/integracao/web/privacidade.html`), ligada ao "Ajuda e privacidade" da página. O responsável aparece como "a pessoa que mantém a Lexo.AI", com o e-mail de contato para pedidos de privacidade.
- **Máscara de dados pessoais** (entrada e saída, `guardrails.mascarar`): CPF, CNPJ, PIS, RG, CTPS, CEP, endereço com número, e-mail, telefone e número de processo. RG, PIS e CTPS sem formato fixo só são mascarados com o nome do documento antes do número; endereço, só com vírgula ou "nº" antes do número. **Nomes de pessoas não são mascarados.**
- **Prazo de guarda:** as linhas dos três registros (técnico, consulta processual e abuso) com mais de `LEXIA_RETENCAO_DIAS` dias (padrão 90) são apagadas quando o serviço sobe e na primeira gravação de cada dia (`src/integracao/retencao.py`).

## Abuso e tamanho dos pedidos

- **Tamanho:** a pergunta tem de 3 a 1.500 caracteres (400 fora disso). O corpo do pedido tem no máximo 16 KB: o Caddy corta acima disso (`request_body`, em `deploy/oracle/instalar_oracle.sh`) e a própria API também (413; sem `Content-Length`, 411), para valer sem o Caddy.
- **Cabeçalhos de segurança no Caddy:** HSTS de 1 ano, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy` sem câmera, microfone e localização, e sem o cabeçalho `Server`. Não há `Content-Security-Policy`, porque a página tem script e estilo dentro do HTML e usa o Google Fonts.
- **Registro de abuso:** `logs/abuso.jsonl` (`LEXIA_REGISTRO_ABUSO`) recebe as recusas (429 limite por hora, 503 ocupado, 413, 411, 400) e os sinais `instrucao_suspeita` e `dados_pessoais`. Sem texto e sem IP: a origem é um HMAC do IP com um segredo sorteado a cada dia, que só fica na memória.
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
