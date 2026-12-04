# Servidor MCP do DataJud (CNJ)

Criado em 2026-12-03. Conecta o Claude Code à API Pública do DataJud, a base nacional de metadados processuais do CNJ. O CNJ não publica um servidor MCP oficial, e os servidores da comunidade são de terceiros. Por isso este é próprio: o código é curto, fica no repositório e chama a API do CNJ direto, sem intermediários.

## O que o DataJud traz e o que não traz

- **Traz:** número, tribunal, grau, classe, assuntos, órgão julgador, data de ajuizamento, sistema, nível de sigilo e as movimentações do processo.
- **Não traz:** as partes, os advogados nem o texto das decisões.
- **Uso no LexIA:** conferir processos, por exemplo se o número citado por uma decisão existe, de que tribunal é e em que fase está. Não serve para ampliar a base de busca, porque não tem o texto das decisões. O [Agente de Consulta Processual](consulta_processual.md) usa este servidor para responder sobre movimentações e dados de um processo.

## Ferramentas

| Ferramenta | O que faz |
|---|---|
| `buscar_processo(numero, tribunal?, max_movimentos?)` | Busca pelo número CNJ, com ou sem pontuação. Confere o dígito verificador e deduz o tribunal pelo segmento J.TR do número (por exemplo, `5.02` é o TRT-2). Devolve as movimentações mais recentes (20, por padrão). |
| `pesquisar_processos(tribunal, classe_codigo?, assunto_codigo?, orgao_julgador_codigo?, atualizado_desde?, atualizado_ate?, tamanho?, depois_de?)` | Pesquisa num tribunal por códigos das Tabelas Processuais Unificadas do CNJ (classe 985 é "Ação Trabalhista - Rito Ordinário") ou pela data da última atualização. Para a página seguinte, passe `proxima_pagina` em `depois_de`. |
| `listar_tribunais()` | Os códigos aceitos (`tst`, `trt1` a `trt24`, `tjsp`, `tre-sp`, `trf1`…). O STF não está no DataJud. |

Todas são só de leitura. O servidor não grava nada.

## Instalação

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-mcp-datajud.txt
claude mcp add datajud -s local -e DATAJUD_API_KEY=<chave pública do DataJud> -- "<caminho do projeto>\.venv\Scripts\python.exe" "<caminho do projeto>\scripts\mcp_datajud.py"
claude mcp list
```

- **Chave:** é pública. O CNJ a publica na página "Acesso" da wiki do DataJud (`datajud-wiki.cnj.jus.br/api-publica/acesso`) e pode trocá-la. Se a API responder 401 ou 403, pegue a chave nova na wiki e registre o servidor de novo.
- **Escopo `local`:** a chave fica só na configuração do Claude Code desta máquina (`~/.claude.json`), fora do Git.

## Limites da API

- **Limite de pedidos:** a API pública limita a taxa de pedidos (HTTP 429) e às vezes demora até dar tempo esgotado (HTTP 504). O cliente tenta de novo duas vezes, esperando 3 e 8 segundos ou o tempo indicado em `Retry-After`. Depois disso, devolve um erro pedindo para tentar mais tarde.
- **Total de resultados:** a pesquisa informa no máximo 10.000 como total; nesse caso, `total_e_minimo` vem `true`.
- **Datas:** o formato de `data_ajuizamento` varia entre tribunais (por exemplo, `20260920140516`). Por isso o filtro de período usa a data da última atualização (`@timestamp`), que tem o mesmo formato em todos.

## Arquivos

- `src/datajud/cliente.py`: cliente HTTP, só com biblioteca padrão (número CNJ, tribunal, consultas, resumo e novas tentativas).
- `scripts/mcp_datajud.py`: o servidor MCP (stdio, `mcp` 2.x).
- `tests/test_datajud.py`: testes sem rede. O dígito verificador é conferido com um número real devolvido pela API.

## Verificação (2026-12-03)

- **`claude mcp list`:** `datajud` conectado.
- **`buscar_processo`, chamada pelo protocolo MCP:** devolveu um processo real do TRE-SP, com o tribunal deduzido do número.
- **`pesquisar_processos` no TRT-2 (classe 985, duas páginas):** a paginação funcionou.
