# Instalação local em outra máquina

Criado em 2026-12-04. Passo a passo para abrir o LexIA localmente (página, perguntas e consulta processual) numa máquina nova, com o clone do GitHub e o dump do banco. O script `scripts/instalar_local.ps1` faz a instalação inteira.

## O que levar além do repositório

O repositório não tem o banco: são 4 GB de embeddings e trechos de decisões. Leve o dump à parte, num HD externo ou num drive privado.

| Arquivo | Tamanho | Origem |
|---|---|---|
| `lex_clt.dump` | 2,1 GB | dump do PostgreSQL feito em 2026-12-04 (`pg_dump -Fc`) |
| `lex_clt.dump.sha256` | — | hash do dump; o script confere antes de restaurar |

Na máquina de origem, os dois ficam em `C:\Users\LAISA\lexia_backup\`, fora do Git e do OneDrive.

**Conteúdo do dump:**
- legislação com a EC 141: `lex_clt.chunk_embeddings`, 65.086 chunks;
- jurisprudência: `lex_jurisprudencia.embeddings`, 303.257 chunks;
- precedentes: `lex_precedentes`, 1.493 registros e 1.268 embeddings;
- as duas visões lexicais de `lex_integracao`.

## O que instalar antes

- **Docker Desktop**, aberto.
- **Ollama.**
- **Python 3.14**, com "Add to PATH" marcado.
- **Git**, para clonar o repositório.
- **GPU NVIDIA:** recomendada. O modelo da versão congelada (`qwen3:8b-q8_0`) ocupa 11 GB. Se não couber inteiro na GPU, uma pergunta leva de 3 a 5 minutos.

## Instalação

```powershell
git clone https://github.com/paiva-l/lex_clt.ai.git
cd lex_clt.ai
powershell -ExecutionPolicy Bypass -File scripts\instalar_local.ps1 -Dump D:\lexia_backup\lex_clt.dump -ChaveDataJud "<chave pública do DataJud>" -Iniciar
```

A chave do DataJud é pública e fica na wiki do CNJ (`datajud-wiki.cnj.jus.br/api-publica/acesso`). Sem ela, tudo funciona, menos a consulta processual.

**O que o script faz.** Cada passo é pulado se já estiver feito, então dá para rodar de novo depois de uma falha:
1. confere se Docker, Ollama e Python 3.14 estão instalados e abre o Docker Desktop se ele estiver fechado;
2. cria `.env.pgvector.local`, com senha aleatória, e `.env.servico.local`, com o modelo e a chave do DataJud. Os dois ficam fora do Git;
3. sobe o PostgreSQL com pgvector (`compose.pgvector.yaml`, porta 15432);
4. confere o SHA-256 do dump, restaura o banco e confere as contagens das tabelas. A restauração leva de 10 a 30 minutos, porque os índices vetoriais são recriados;
5. cria o `.venv` e instala as dependências do serviço, nas mesmas versões da imagem Docker e com o torch só para CPU;
6. baixa os modelos de busca, `bge-m3` e `bge-reranker-v2-m3`, nas revisões medidas, e a codificação do tiktoken;
7. baixa os modelos do Ollama: o principal e o de fallback;
8. com `-Iniciar`, sobe o serviço e abre http://127.0.0.1:8000.

**Downloads:** cerca de 2 GB de dependências Python, 4,5 GB de modelos de busca e de 9 a 14 GB de modelos do Ollama.

## Opções

| Opção | Efeito |
|---|---|
| `-Modelo qwen3:8b` | Usa um modelo menor (5,2 GB), mais rápido em GPU pequena. As respostas não são as da versão congelada. |
| `-Fallback nenhum` | Não baixa nem usa o modelo de fallback. |
| `-RestaurarDeNovo` | Apaga os dados do banco e restaura o dump outra vez. |
| `-SemModelosOllama` | Não baixa os modelos do Ollama, por exemplo para usar uma API. Nesse caso, configure `LEXIA_LLM=openai` no `.env.servico.local`. |
| `-Iniciar` | Sobe o serviço no fim. |

## Depois da instalação

```powershell
docker compose -f compose.pgvector.yaml --env-file .env.pgvector.local up -d    # se o banco estiver parado
.\.venv\Scripts\python.exe scripts\servir_lexia.py
```

- **Versão do serviço:** por padrão, sobe a v3.6 congelada. Para a v3.5, sem a ferramenta, defina `LEXIA_FERRAMENTAS=0` no `.env.servico.local`.
- **Configuração:** as demais variáveis estão no começo de `scripts/servir_lexia.py`.

## Gerar um dump novo

Faça um dump novo quando o banco mudar, por exemplo com uma base nova ou uma atualização da legislação:

```powershell
docker exec lex-clt-postgres-1 pg_dump -U lex_clt -d lex_clt -Fc -Z 6 -f /tmp/lex_clt.dump
docker cp lex-clt-postgres-1:/tmp/lex_clt.dump C:\Users\LAISA\lexia_backup\lex_clt.dump
docker exec lex-clt-postgres-1 rm -f /tmp/lex_clt.dump
(Get-FileHash C:\Users\LAISA\lexia_backup\lex_clt.dump -Algorithm SHA256).Hash.ToLower() + "  lex_clt.dump" | Set-Content C:\Users\LAISA\lexia_backup\lex_clt.dump.sha256
```

Depois, atualize as contagens esperadas em `$Esperado`, no começo de `scripts/instalar_local.ps1`.

## Verificação (2026-12-04)

- **Dump:** 2.241.483.835 bytes, gerado em 270 s.
- **SHA-256 do dump:** `39e5007e3dff5fdcd7d314da66b78064f101e19d649ea720ff00666372150758`.
- **Restauração:** testada num contêiner pgvector novo, separado do banco em uso. O `pg_restore` terminou sem erros em 387 s. As contagens das quatro tabelas conferem, as 2 visões lexicais vieram, e os 18 índices são os mesmos do banco original.
- **Script nesta máquina:** rodou de ponta a ponta no Windows PowerShell 5.1 e pulou todos os passos já feitos. A sintaxe também foi conferida no PowerShell 7.
