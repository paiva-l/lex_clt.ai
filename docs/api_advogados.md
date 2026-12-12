# API para escritórios de advocacia (piloto fechado)

Desde 2026-12-11. É a mesma Lexo.AI da página: mesmo motor de agentes, mesmas bases, mesmo validador e no máximo 2 fontes. A diferença está no acesso, que é por chave de cada escritório, e no formato: resposta em JSON, com as fontes detalhadas e o público escolhido no pedido.

**A resposta é apoio à pesquisa.** Ela não substitui a análise do advogado, e cada frase deve ser conferida na fonte indicada.

## Pedido

```
POST /v1/perguntar
Authorization: Bearer lx_...
Content-Type: application/json

{"pergunta": "Qual o prazo para pagamento das verbas rescisórias?", "publico": "advogado"}
```

- `pergunta`: de 3 a 1.500 caracteres. O corpo do pedido tem no máximo 16 KB.
- `publico`: `"advogado"`, o padrão, mantém a terminologia técnica; `"leigo"` explica os termos, como na página.
  - Com `"advogado"`, o aviso final é "Conteúdo de apoio à pesquisa jurídica, gerado a partir das fontes indicadas: confira cada uma antes de usar em peça ou parecer.", no lugar do aviso da página para o leigo.
- O pedido espera a resposta inteira, sem streaming. Hoje leva de 20 a 60 s; reserve um tempo de espera de 120 s no cliente.

## Resposta

```json
{
  "versao": "agentes-v1",
  "status": "aprovada",
  "texto": "O pagamento das verbas rescisórias deve ser feito em até dez dias contados do término do contrato [Fonte 1]. ...",
  "publico": "advogado",
  "fontes": [
    {"numero": 1, "tipo": "legislacao", "rotulo": "Art. 477 da CLT", "artigo": "Art. 477", "lei": "CLT",
     "trecho": "Art. 477. ... § 6º A entrega ao empregado de documentos ... deverão ser efetuados até dez dias ..."},
    {"numero": 2, "tipo": "jurisprudencia", "rotulo": "Decisão do TRT-2, processo ..., julgada em ...",
     "tribunal": "TRT-2", "processo": "...", "orgao_julgador": "...", "data_julgamento": "...", "trecho": "..."}
  ],
  "modelo": "qwen/qwen3.8-27b",
  "segundos": 24.5
}
```

**`status`:**
- **`aprovada`:** cada frase passou pelo validador e cita a fonte `[Fonte N]`.
- **`resposta_segura`:** a base não sustentou uma resposta. O texto diz isso, e `fontes` traz o que foi achado, para a pesquisa continuar.
- **`fixa`:** resposta de regra, sem modelo. Exemplos: pergunta sobre o próprio app, fora do escopo trabalhista, caso concreto com dados pessoais, risco imediato.

**`fontes`:** os campos mudam com o `tipo`. Campos vazios não aparecem.

| `tipo` | Campos |
|---|---|
| `legislacao` | `artigo`, `lei`, `situacao` |
| `precedentes` (súmulas, OJs, temas) | `nome`, `especie`, `situacao`, `alerta_vigencia` |
| `jurisprudencia` | `tribunal`, `processo`, `orgao_julgador`, `data_julgamento` |

Todos os tipos têm `numero`, `rotulo` e `trecho`. O `trecho` tem até 1.500 caracteres do texto usado. Nas decisões, CPF, RG, telefone, e-mail, endereço e afins são mascarados, e o número do processo da própria decisão é mantido. Lei e súmula vão sem máscara. A `situacao` da lei vem em português (`vigente`, `revogado`).

**`dados_sensiveis_removidos`:** lista das categorias de dado sensível retiradas da pergunta antes do modelo (`saude`, `religiao`, `orientacao_sexual`, `identidade_genero`, `raca_cor`, `opiniao_politica`, `genetico`), vazia se nada saiu. A pergunta foi respondida já sem o dado ([lgpd.md](lgpd.md)).

## Contratação e cancelamento

- **Contratar:** o escritório recebe um convite (`cv_...`, uso único, 14 dias) e contrata em `/contratar`, que mostra antes do aceite o preço, a periodicidade, a renovação, as cotas, o cancelamento, o arrependimento de 7 dias e o que acontece com os dados ([planos.json](../src/integracao/planos.json)). A chave aparece uma vez, com o protocolo da contratação.
- **Cancelar:** `POST /v1/cancelar` com `Authorization: Bearer lx_...`, ou a página `/cancelar`. Efeito imediato, sem multa: `{"cancelado": true, "id_chave", "protocolo", "data"}`. Depois, a chave responde 401.

```
curl -X POST https://<servidor>/v1/cancelar -H "Authorization: Bearer lx_..."
```

## Erros

| Código | Quando |
|---|---|
| 400 | Pergunta fora do tamanho ou `publico` inválido |
| 401 | Sem chave, chave errada ou revogada (cabeçalho `WWW-Authenticate: Bearer`) |
| 413 / 411 | Pedido acima de 16 KB / sem `Content-Length` |
| 429 | Cota da chave atingida nesta hora: de perguntas ou de tokens |
| 500 | Falha ao responder (provedor do modelo fora do ar, por exemplo); tente de novo |
| 501 | O serviço está com o motor v3.6, que não tem esta API |
| 503 | Muitas perguntas ao mesmo tempo no serviço; tente de novo em instantes |

O corpo do erro é `{"detail": "mensagem"}`.

## Chaves e cotas

```
python scripts/chaves_api.py criar "Escritório Exemplo" --perguntas-por-hora 60 --tokens-por-hora 120000
python scripts/chaves_api.py listar
python scripts/chaves_api.py revogar <id>                 # suspensão pela Lexo.AI (Termos, cláusula 6)
python scripts/chaves_api.py convidar "Escritório Exemplo" --plano piloto
python scripts/chaves_api.py convites
```

- **Armazenamento:** a chave (`lx_` + 43 caracteres aleatórios) aparece só na criação; entregue-a por um canal seguro. O arquivo `.env.chaves_api.json` (`LEXIA_CHAVES_API`), fora do Git, guarda só o SHA-256 dela, o nome do escritório e as cotas.
- **Revogação:** o serviço relê o arquivo quando ele muda, então revogar ou mudar uma cota vale sem reiniciar.
- **Cotas por chave:** janela deslizante de 1 hora, de perguntas e de tokens (entrada + saída da LLM).
  - Uma resposta que falha desconta 6.000 tokens, o gasto típico, porque o motor já pode ter chamado o modelo.
  - As cotas não usam o limite por IP da página: um escritório com vários advogados atrás do mesmo IP não é barrado por ele.
  - As cotas, como as da página, ficam na memória de um processo só e zeram quando o serviço reinicia.
- **Sem arquivo de chaves:** a rota responde 404. A linha de partida do serviço diz "API dos escritórios ligada (N chaves ativas)" ou "desligada".
- **Tentativa com chave inválida:** vai para o registro de abuso (`chave_invalida`), com a origem no código diário, sem IP.

## Dados

- **Registro de uso:** `logs/api_uso.jsonl` (`LEXIA_REGISTRO_API`) tem, por pedido, a data, o id da chave, o público, o status, a versão, os tokens, o tempo e o hash da pergunta. Não grava o texto da pergunta nem o da resposta, como o registro técnico. Serve para medir o uso de cada escritório no piloto e para uma cobrança futura. A poda de 90 dias vale para ele também.
- **Dados pessoais:** o escritório deve tirá-los da pergunta. A máscara de entrada continua valendo, mas não pega nomes.
- **Treino e terceiros:** as perguntas não são usadas para treino. Elas passam pelo provedor do modelo (hoje o Groq), como na página.
- **Contrato:** os Termos de Uso (cláusula 8) dizem que o escritório é o controlador dos dados dos clientes dele e a Lexo.AI, a operadora. Num piloto pago, isso ainda pede um contrato de tratamento de dados revisto pelo advogado ([lgpd.md](lgpd.md), "Pendências").
- **Aprovação:** a da contratação fica na tabela `lexia_aprovacoes` (tipo `contratacao_api`, com o id da chave); a do cancelamento também (`cancelamento_api`). Sem IP e sem pergunta.

## Capacidade

No plano gratuito do Groq, o modelo principal tem, para o serviço todo e com a página incluída, 8.000 tokens por minuto e 200.000 por dia. Uma resposta gasta cerca de 6.000 tokens, o que dá perto de 1 resposta completa por minuto e **cerca de 33 por dia**. Com o transbordo para o gpt-oss-120b, chega a umas 60 por dia. Isso basta para um piloto pequeno, com 1 ou 2 escritórios e poucas perguntas. Para mais, é preciso o plano pago do Groq ([servico_producao.md](servico_producao.md), "Transbordo").

## Pendências

- **Docker e Oracle:** montar o arquivo de chaves no contêiner, só leitura, e apontar `LEXIA_CHAVES_API` para ele, porque a imagem não leva nenhum `.env.*`.
- **OpenAPI:** a documentação automática do FastAPI está desligada para todo o serviço (`docs_url=None`). Este documento é o contrato da v1.
- **Cotas no Redis**, para mais de um processo.
