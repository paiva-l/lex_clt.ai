# LexIA no Hugging Face Spaces (hospedagem gratuita)

Passo a passo para pôr o serviço do LexIA (v3.6) no ar num Space do Hugging Face, no plano gratuito.

## Como fica

- **Um container só**, com o serviço e o banco (PostgreSQL 17 com pgvector 0.8.7, as mesmas versões do computador).
- **O Space apaga o disco a cada reinício.** Por isso o banco é restaurado na construção da imagem e vai junto com ela. O dump fica num dataset privado do Hugging Face, lido com um token só de leitura.
- **Os modelos de busca vão na imagem:** o BGE-M3 e o reranker, nas mesmas revisões do `Dockerfile` do serviço.
- **O LLM vem por API:** o **Qwen3 14B no OpenRouter** (`qwen/qwen3-14b`). O plano gratuito não tem GPU, e o Qwen3 8B da v3.6 saiu do OpenRouter em dezembro de 2026. O `Dockerfile` já traz a configuração testada em 08/12/2026 (`LEXIA_MODELO` e `LEXIA_CORPO_EXTRA`):
  - o modo de raciocínio do Qwen3 vem desligado (`"reasoning":{"enabled":false}`). Sem isso, o modelo gasta os tokens "pensando" e a resposta volta vazia;
  - o provedor preferido é a DeepInfra (FP8), e o int4 fica de fora;
  - o provedor precisa aceitar todos os parâmetros do pedido (`require_parameters`). Com isso, a escolha com ferramentas e a saída estruturada vão para quem as aceita.

Arquivos:

| Arquivo | O que é |
|---|---|
| `deploy/hf_space/Dockerfile` | Imagem do Space. É um modelo, com o dataset e o SHA-256 do dump a preencher. |
| `deploy/hf_space/iniciar.sh` | Sobe o PostgreSQL e depois o serviço, na porta 7860. |
| `deploy/hf_space/README.md` | Cartão do Space. O cabeçalho diz ao Hugging Face que é um Space Docker. |
| `scripts/montar_space_hf.py` | Monta a pasta `output/hf_space/` que vai para o Space. |

## Limitações (ler antes)

- **A resposta vai demorar.** O plano gratuito tem 2 vCPU. Neste computador, de 6 núcleos, o reranker leva uns 34 s. No Space deve levar uns 100 s, mas isso é estimativa e precisa ser medido. O LLM por API leva alguns segundos.
- **O Space dorme** depois de uns 2 dias sem acesso. Quem abrir depois espera cerca de 1 minuto para ele acordar.
- **O registro técnico** (`logs/`) se perde a cada reinício.
- **Space público expõe o código:** o conteúdo de `src/`, os prompts e o `Dockerfile`. Os dados não ficam expostos, porque o dump está no dataset privado. Se preferir esconder o código, crie o Space privado. Nesse caso, só quem estiver logado na sua conta vê o app.
- **O Space não roda a v3.6 congelada.** O prompt, a busca e o validador são os da v3.6, mas o modelo é o Qwen3 14B, e não o `qwen3:8b-q8_0`. No teste local de 08/12/2026, três perguntas genéricas foram aprovadas pelo validador. O 14B ainda precisa ser medido nas 111 perguntas e no `externo_01` antes de valer como versão. A v3.6 com o 8B continua reproduzível no Ollama.

## Passo 0: testar a API no computador

Para separar os problemas da API dos problemas do Space, faça este teste antes.

1. No `.env.servico.local`, use `LEXIA_LLM=openai`, `LEXIA_LLM_CHAVE=<sua chave do OpenRouter>` e o mesmo `LEXIA_MODELO` e `LEXIA_CORPO_EXTRA` do `Dockerfile`. Se a variável `LEXIA_CONSULTA_MODELO` estiver definida no Windows, ela vale para a consulta processual e precisa ser um modelo da API, como `qwen/qwen3-14b`.
2. Rode `.\.venv\Scripts\python.exe scripts\servir_lexia.py`, faça perguntas genéricas em http://127.0.0.1:8000 e confira:
   - se a resposta sai com as fontes;
   - se o tempo caiu;
   - se o registro técnico (`logs/lexia_registro.jsonl`) mostra a escolha com fontes escolhidas.

## Passo 1: conta e tokens do Hugging Face

1. Crie uma conta em https://huggingface.co.
2. Em **Settings → Access Tokens**, crie dois tokens:
   - **Um de escrita** (Write), para você enviar os arquivos deste computador.
   - **Um só de leitura** (Fine-grained, com leitura apenas do dataset do passo 2), para o Space baixar o dump na construção. Ele não deve ter permissão de escrita.
3. Faça o login no terminal com o token de escrita:
   ```powershell
   .\.venv\Scripts\hf.exe auth login
   ```

## Passo 2: enviar o dump para um dataset privado

O dump é o de 2026-12-04, gerado depois do congelamento da v3.6. Ele está em `C:\Users\LAISA\lexia_backup\lex_clt.dump` (2,1 GB), com o SHA-256 em `lex_clt.dump.sha256`. Troque `USUARIO` pelo seu nome de usuário no Hugging Face:

```powershell
.\.venv\Scripts\hf.exe upload USUARIO/lexia-banco C:\Users\LAISA\lexia_backup\lex_clt.dump lex_clt.dump --repo-type dataset --private
```

Confira no site que o dataset aparece como **Private**.

## Passo 3: criar o Space

1. Em https://huggingface.co/new-space:
   - **Space name:** `lexia`;
   - **SDK:** Docker, modelo Blank;
   - **Hardware:** CPU basic (gratuito);
   - **Visibilidade:** Public ou Private (ver "Limitações").
2. Em **Settings → Variables and secrets** do Space, crie os segredos (*New secret*) **antes** de enviar os arquivos, porque a construção da imagem precisa deles:

   | Segredo | Valor |
   |---|---|
   | `LEXIA_DUMP_TOKEN` | o token só de leitura do passo 1 |
   | `LEXIA_LLM_CHAVE` | a chave do OpenRouter |
   | `DATAJUD_API_KEY` | a chave pública do DataJud. Sem ela, a consulta processual aparece como indisponível. |

   E, se quiser, as variáveis (*New variable*):

   | Variável | Padrão no Space | Para que serve |
   |---|---|---|
   | `LEXIA_LIMITE_POR_HORA` | 20 | perguntas por pessoa (IP) por hora |
   | `LEXIA_MAX_SIMULTANEAS` | 2 | perguntas respondidas ao mesmo tempo |
   | `LEXIA_MODELO` | `qwen/qwen3-14b` | o modelo da API |
| `LEXIA_CORPO_EXTRA` | raciocínio desligado e provedor (ver "Como fica") | campos próprios do provedor |
   | `LEXIA_CORPO_EXTRA_FALLBACK` | o `LEXIA_CORPO_EXTRA` sem `reasoning` | campos do modelo de fallback (Llama 3.1 8B). O `reasoning` é só do Qwen3: com ele, o OpenRouter respondia 404 ao Llama e o fallback nunca funcionava (corrigido em 10/12/2026) |

   O `Dockerfile` já define `LEXIA_LLM=openai`. Também define `LEXIA_CONFIAR_PROXY=1`, porque o Space fica atrás de um proxy e sem isso todas as pessoas contariam como um IP só no limite por hora.

## Passo 4: montar e enviar os arquivos

```powershell
.\.venv\Scripts\python.exe scripts\montar_space_hf.py --dataset USUARIO/lexia-banco
.\.venv\Scripts\hf.exe upload USUARIO/lexia output\hf_space . --repo-type space
```

O script copia para `output/hf_space/` só o que está no Git em `src/`, os dois scripts do serviço e o `requirements-docker.txt`. Ele não copia dados, `.env` nem logs. Também preenche no `Dockerfile` o dataset e o SHA-256 do dump.

## Passo 5: acompanhar a construção

Na aba **Logs** do Space, a construção leva uns 30 a 60 minutos na primeira vez:

1. instala o PostgreSQL e as dependências Python;
2. baixa os modelos de busca (4,5 GB);
3. baixa o dump, confere o SHA-256 e restaura. No computador, isso levou 387 s; no Space, deve levar mais.

Quando aparecer `LexIA v3.6 em http://0.0.0.0:7860`, o app está no ar em `https://USUARIO-lexia.hf.space`.

**Para conferir:**
- `https://USUARIO-lexia.hf.space/saude` deve responder com a versão;
- uma pergunta genérica deve voltar com as fontes;
- uma consulta processual com um número CNJ completo deve funcionar, se a chave do DataJud estiver configurada.

## Atualizar

- **Código novo:** rode de novo o passo 4. O Space reconstrói a imagem sozinho.
- **Banco novo:** gere o dump (`docs/instalacao_local.md`, "Gerar um dump novo"), envie-o como no passo 2 e rode o passo 4. O SHA-256 novo muda o `Dockerfile` e força a restauração.
- **Reconstruir do zero:** Settings → **Factory rebuild**.

## Problemas comuns

| Sintoma nos Logs | Causa provável |
|---|---|
| `secret LEXIA_DUMP_TOKEN not found` / `required` | O segredo não foi criado antes do envio. Crie e use Factory rebuild. |
| `401` ou `404` ao baixar `lex_clt.dump` | O token não tem leitura do dataset, ou o nome em `--dataset` está errado. |
| `sha256sum: WARNING ... did NOT match` | O dump do dataset não é o do arquivo `.sha256` local. Envie de novo o dump certo. |
| A construção para no `pg_restore` por tempo | A restauração passou do limite de tempo da construção. Nesse caso, a alternativa é restaurar na partida (mais lenta a cada reinício). |
| `Memory limit exceeded` | Os 16 GB não bastaram. Baixe `LEXIA_MAX_SIMULTANEAS` para 1. |
| A página abre, mas a pergunta volta com erro | Veja nos Logs a chamada da API. Pode ser a chave do OpenRouter ou a saída estruturada da escolha (passo 0). |

## Custos e privacidade

- **O Space e o dataset são gratuitos.** O custo é o do LLM por API, centavos por dia num uso de demonstração. Ponha um limite de gasto na conta do OpenRouter.
- **As perguntas vão para o provedor da API.** O aviso da página pede para não escrever dados pessoais. O registro técnico não grava o texto das perguntas (`docs/servico_producao.md`, "Privacidade").
- **Não envie para o Space** nada de `output/`, como as correções do advogado ou os pedidos do Kaggle. O script de montagem só copia o que está no Git.
