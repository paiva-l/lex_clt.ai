# Lexo.AI no Hugging Face Spaces (hospedagem gratuita)

Passo a passo para pôr o serviço no ar num Space do Hugging Face, no plano gratuito, com o motor de agentes, a
leitura de documentos, as contas e a consulta processual.

## Como fica

- **Um container só**, com o serviço e o banco da busca (PostgreSQL 17 com pgvector 0.8.7, as mesmas versões do computador). O Space apaga o disco a cada reinício: o banco da busca é restaurado na construção da imagem e vai junto com ela. O dump fica num dataset privado do Hugging Face, lido com um token só de leitura.
- **Só as portas 80, 443 e 8080 saem do Space grátis.** O Postgres (5432), o SMTP (587) e o IMAP (993) ficam bloqueados. Por isso:
  - **os dados pessoais ficam fora do container**, num Postgres do **Neon em São Paulo** (plano grátis), falado pela API HTTPS dele (`LEXIA_DADOS_URL` + `LEXIA_DADOS_HTTP=1`, `src/integracao/neon_http.py`): aprovações dos Termos e da Política, contas e conversas guardadas. Assim eles não somem a cada reinício e o dump da busca não leva nenhuma tabela `lexia_*`;
  - **o e-mail sai pela API do Gmail** (`src/integracao/gmail_api.py`), da mesma conta que já mandava as avaliações e os códigos. A poda diária dos e-mails "[Lexo.AI]" também usa a API.
- **Os modelos de busca e do OCR vão na imagem:** o BGE-M3 e o reranker, nas revisões do `Dockerfile` do serviço, e o RapidOCR em português. A leitura de documentos roda no próprio processo (sem Redis nem worker).
- **O LLM vem por API:** Groq (plano grátis), `qwen/qwen3.8-27b` com reserva `openai/gpt-oss-120b`, os mesmos do `.env.servico.local`. Limite: cerca de 200 mil tokens por dia por modelo.

| Arquivo | O que é |
|---|---|
| `deploy/hf_space/Dockerfile` | Imagem do Space. É um modelo, com o dataset, o SHA-256 do dump e o endereço público a preencher. |
| `deploy/hf_space/iniciar.sh` | Sobe o PostgreSQL e depois o serviço, na porta 7860. |
| `deploy/hf_space/README.md` | Cartão do Space. O cabeçalho diz ao Hugging Face que é um Space Docker. |
| `scripts/montar_space_hf.py` | Monta a pasta `output/hf_space/` que vai para o Space. |
| `scripts/autorizar_gmail.py` | Autoriza uma vez a API do Gmail e grava as três chaves no `.env.servico.local`. |

## Limitações (ler antes)

- **A resposta demora.** O plano grátis tem 2 vCPU; o reranker deve levar perto de 100 s por pergunta (estimativa, a medir).
- **O Space dorme** depois de uns 2 dias sem acesso. Quem abrir depois espera cerca de 1 minuto.
- **O registro técnico** (`logs/`) se perde a cada reinício. Os dados pessoais, não: estão no Neon.
- **Space público expõe o código** (`src/`, prompts, `Dockerfile`), que já é público no GitHub. Os dados, não: o dump está no dataset privado e os segredos ficam nos segredos do Space.
- **O servidor fica nos Estados Unidos.** A Política de Privacidade vigente (2026-12-13) fala do servidor no Brasil com o túnel da Cloudflare. Para o Space, ela e o balão da entrada precisam de uma versão nova que conte a Hugging Face (EUA) e o Neon (São Paulo), revisada pelo advogado antes de abrir ao público.
- **A API dos escritórios fica desligada** no Space (não vai arquivo de chaves).

## Passo 1: Neon (banco dos dados pessoais)

1. Crie a conta em https://neon.tech e um projeto na região **AWS São Paulo (sa-east-1)**, Postgres 17.
2. Em **Connect**, copie a *connection string* (`postgresql://...neon.tech/neondb?sslmode=require`), **sem** o `-pooler` no host.
3. Grave no `.env.servico.local`, sem colar no chat:
   ```
   LEXIA_DADOS_URL=postgresql://...
   ```
   As tabelas são criadas na primeira partida do serviço.

## Passo 2: Gmail pela API

1. No Google Cloud Console, com a conta que manda os e-mails (`LEXIA_SMTP_USUARIO`): crie um projeto, ative a **Gmail API**, configure a **tela de consentimento OAuth** (Externo) e **publique** ("Em produção"; em "Teste" o token vence em 7 dias).
2. **Credenciais → Criar credenciais → ID do cliente OAuth → App para computador**, e baixe o JSON.
3. Rode:
   ```powershell
   .\.venv\Scripts\python.exe scripts\autorizar_gmail.py C:\caminho\client_secret_....json
   ```
   O Google avisa que o app não foi verificado: é o seu próprio app (**Avançado → Acessar**). O escopo é `gmail.modify` (mandar e mandar para a lixeira; a poda lê só o assunto). O script grava `LEXIA_GMAIL_CLIENT_ID`, `LEXIA_GMAIL_CLIENT_SECRET` e `LEXIA_GMAIL_REFRESH_TOKEN` no `.env.servico.local` e não mostra nenhum deles.

Para testar no computador antes: com essas três chaves no `.env.servico.local`, o serviço já manda pela API em vez do SMTP; com `LEXIA_DADOS_URL` e `LEXIA_DADOS_HTTP=1`, já guarda no Neon.

## Passo 3: token e dump

1. Em https://huggingface.co → **Settings → Access Tokens**: um token de escrita (para enviar daqui; `hf auth login`) e um **fine-grained só de leitura** do dataset `USUARIO/lexia-banco`, para o Space baixar o dump.
2. Gere o dump **sem as tabelas de dados pessoais**:
   ```powershell
   docker exec lex-clt-postgres-1 pg_dump -U lex_clt -d lex_clt -Fc -Z 6 -T 'lex_clt.lexia_*' -f /tmp/lex_clt_hf.dump
   docker cp lex-clt-postgres-1:/tmp/lex_clt_hf.dump C:\Users\LAISA\lexia_backup\hf\lex_clt.dump
   ```
   e o SHA-256 em `C:\Users\LAISA\lexia_backup\hf\lex_clt.dump.sha256`. **Nunca envie o dump antigo** (`lexia_backup\lex_clt.dump`): ele tem a tabela de aprovações.
3. Envie para o dataset privado:
   ```powershell
   .\.venv\Scripts\hf.exe upload USUARIO/lexia-banco C:\Users\LAISA\lexia_backup\hf\lex_clt.dump lex_clt.dump --repo-type dataset --private
   ```

## Passo 4: criar o Space e os segredos

1. Space `USUARIO/lexia`, SDK Docker, CPU basic (grátis).
2. Em **Settings → Variables and secrets**, crie os segredos **antes** de enviar os arquivos (os valores vêm do `.env.servico.local`):

   | Segredo | Para quê |
   |---|---|
   | `LEXIA_DUMP_TOKEN` | o token só de leitura (só a construção usa) |
   | `LEXIA_LLM_CHAVE` | chave do Groq |
   | `LEXIA_DADOS_URL` | o banco do Neon |
   | `LEXIA_CHAVE_CONTAS` | cifra da 2FA e das conversas guardadas. **A mesma** do computador, se os dados do Neon tiverem sido criados com ela |
   | `LEXIA_SMTP_USUARIO` | o endereço Gmail que manda |
   | `LEXIA_GMAIL_CLIENT_ID`, `LEXIA_GMAIL_CLIENT_SECRET`, `LEXIA_GMAIL_REFRESH_TOKEN` | e-mail pela API |
   | `DATAJUD_API_KEY` | consulta processual |
   | `LEXIA_ISCA_CHAVE` | a chave-isca |
   | `LEXIA_TRANSBORDO_ESPERA` | espera do transbordo para a reserva |

   O `Dockerfile` já define o resto: motor de agentes, Groq e os modelos, `LEXIA_DADOS_HTTP=1`, contas e aprovações no banco, `LEXIA_URL_PUBLICA`, `LEXIA_EXIGIR_HTTPS=1`, `LEXIA_CONFIAR_PROXY=1` (o Space fica atrás de um proxy) e `LEXIA_MAX_SIMULTANEAS=2`.

## Passo 5: montar e enviar

```powershell
.\.venv\Scripts\python.exe scripts\montar_space_hf.py --dataset USUARIO/lexia-banco --url https://USUARIO-lexia.hf.space --sha256-arquivo C:\Users\LAISA\lexia_backup\hf\lex_clt.dump.sha256
.\.venv\Scripts\hf.exe upload USUARIO/lexia output\hf_space . --repo-type space
```

O script copia só o que está no Git em `src/` e `prompts/agentes/`, os scripts do serviço, o classificador do tipo da pergunta e o `requirements-docker.txt`. Não copia dados, `.env` nem logs.

## Passo 6: acompanhar e conferir

A primeira construção leva de 30 a 60 minutos (PostgreSQL e dependências, modelos de busca de 4,5 GB, OCR, dump). Quando aparecer a linha do serviço em `0.0.0.0:7860` nos **Logs**:

- `https://USUARIO-lexia.hf.space/saude` responde com a versão;
- uma pergunta genérica volta com as fontes;
- uma foto ou PDF é lido;
- uma consulta com número CNJ completo funciona;
- criar uma conta manda o código por e-mail, e a conta continua lá depois de um **Restart** do Space.

## Atualizar

- **Código novo:** passo 5 de novo. O Space reconstrói sozinho.
- **Banco da busca novo:** passo 3.2 e 3.3, depois o passo 5 (o SHA-256 novo força a restauração).
- **Do zero:** Settings → **Factory rebuild**.

## Problemas comuns

| Sintoma nos Logs | Causa provável |
|---|---|
| `secret LEXIA_DUMP_TOKEN not found` | O segredo não existia na construção. Crie e use Factory rebuild. |
| `401`/`404` ao baixar `lex_clt.dump` | O token não lê o dataset, ou `--dataset` está errado. |
| `sha256sum: ... did NOT match` | O dump do dataset não é o do `.sha256` informado. |
| `não deu para abrir a tabela de aprovações` | `LEXIA_DADOS_URL` faltando ou errada, ou o projeto do Neon suspenso. |
| `e-mail não enviado: ErroGmail` | Token de atualização revogado ou vencido (app em "Teste"): rode `autorizar_gmail.py` de novo e atualize os três segredos. |
| `Memory limit exceeded` | Baixe `LEXIA_MAX_SIMULTANEAS` para 1. |

## Custos e privacidade

- **Desde dezembro de 2026, Space Docker exige o PRO** (cerca de US$ 9 por mês; o plano grátis só aceita Space estático). Dataset, Neon e Groq continuam no plano grátis. O Groq dá cerca de 15 perguntas por dia por modelo.
- **O servidor (Hugging Face) e o provedor de IA (Groq) ficam nos EUA**; o banco dos dados pessoais, no Brasil. A Política precisa contar isso numa versão nova (ver acima).
- **Não envie para o Space** nada de `output/` nem dumps com tabelas `lexia_*`.
