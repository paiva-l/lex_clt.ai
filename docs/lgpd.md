# LGPD na Lexo.AI

Como a Lexo.AI aplica a Lei Geral de Proteção de Dados (Lei 13.709/2018) e as regras de consumo na página e na API dos escritórios. Criado em 12/12/2026.

> **Rascunho técnico, sujeito à revisão do advogado.** Os textos de `/privacidade`, `/termos` e `planos.json` foram escritos para cumprir a lei, mas ainda não foram revistos por um profissional. A lista do que conferir está em [Pendências](#pendências).

## Resumo

| Pedido | Onde está |
|---|---|
| Política de Privacidade | `/privacidade` ([privacidade.html](../src/integracao/web/privacidade.html)), versionada |
| Responsabilidade pelo conteúdo e cláusula de remoção pelo serviço | `/termos`, cláusulas 4 e 6 ([termos.html](../src/integracao/web/termos.html)) |
| Divulgação clara antes da contratação | `/contratar` mostra o plano inteiro de [planos.json](../src/integracao/planos.json) antes das caixas de aceite |
| Caminho simples para cancelar | `/cancelar` (colar a chave e confirmar) ou `POST /v1/cancelar`, com efeito imediato e protocolo |
| Aprovação de uso do conteúdo | janela antes da primeira pergunta; o servidor recusa com 428 sem ela |
| Dados sensíveis e remoção | [dados_sensiveis.py](../src/integracao/dados_sensiveis.py), na API, antes do motor |
| Guardar só a aprovação no banco | tabela `lexia_aprovacoes` no Postgres ([aprovacoes.py](../src/integracao/aprovacoes.py)) |

## Aprovação de uso

### Na página

A autorização aparece num **balão flutuante** no canto da tela, no lugar do balão da avaliação. Ele não cobre a página, mas nada é enviado sem a autorização. São três momentos, cada um com a sua finalidade (consentimento por finalidade, art. 8º, § 4º):

| Momento | Balão | Finalidades |
|---|---|---|
| Ao entrar na página | "Sua privacidade": Termos, Política e uma caixa em destaque para o envio ao provedor de IA nos EUA (art. 33, VIII) e o uso das informações de saúde do trabalho que ficam na pergunta (art. 11, I) | `responder_perguntas`, `transferencia_internacional`, `dados_saude_trabalho` |
| Primeiro uso da consulta processual (ao abrir o card ou ao mandar um número CNJ) | "Consulta processual": envio do número ao DataJud (CNJ) | `consulta_processual` |
| Primeiro envio de documento (ao escolher o arquivo) | "Leitura de documento": leitura no próprio servidor, inclusive de dados de saúde (art. 11, I) | `ler_documentos` |

1. **Ao entrar:** a página lê `GET /saude`. Com a aprovação ligada, ele traz `aprovacao: {exigida, versao, finalidades, por_uso}`, e o balão de entrada aparece.
2. **Concordo:** chama `POST /api/aprovacao`, que devolve `{id, finalidades}`.
3. **Autorizo (consulta ou documento):** chama `POST /api/aprovacao/{id}/finalidades`, que acrescenta a finalidade na mesma linha do banco, sem criar outra.
4. **No navegador:** a página guarda `{id, versao, finalidades}` no `localStorage` (`lexo_aprovacao`) e manda o `id` no cabeçalho `X-Aprovacao`.
5. **Recusa do servidor (428):** o cabeçalho `X-Aprovacao-Finalidade` diz o que falta (`entrada`, `consulta_processual` ou `ler_documentos`). A página mostra o balão certo e reenvia o pedido uma vez.

Cada autorização é pedida uma vez. Ela vale até ser revogada ou até a versão dos textos mudar. "Agora não" ou × fecham o balão. Depois, a pergunta, a consulta ou o documento não saem, e a página explica por quê (art. 9º, § 3º). Ler as páginas não exige aceite.

### No servidor

- **Exigência:** `X-Aprovacao` precisa existir, ser do tipo `uso_pagina`, não estar revogada, ser da versão em vigor e ter a finalidade do uso:
  - `/api/perguntar` pede `responder_perguntas`;
  - `/api/consultar_processo` pede `consulta_processual`;
  - `/api/documento` pede `ler_documentos`.
- **Sem aprovação válida:** a resposta é **428**, com `X-Aprovacao-Versao` e `X-Aprovacao-Finalidade`. A conferência vem antes dos limites, então não gasta a cota da pessoa.
- **Banco fora do ar:** a resposta é 503. O pedido não segue sem a conferência.
- **API dos escritórios:** `/v1/perguntar` não usa o cabeçalho. A aprovação do escritório é a da contratação.
- **Versão:** vem da `<meta name="versao">` de `termos.html` e de `privacidade.html`, no formato `termos-AAAA-MM-DD.politica-AAAA-MM-DD`.
  - Mudou o texto de um jeito que afete o tratamento? Mude a data da meta. Todo mundo aprova de novo na próxima pergunta.
  - Correção de digitação não precisa mudar a versão. O SHA-256 gravado mostra qual texto exato a pessoa aceitou.
- **Revogação:** o botão da Política chama `DELETE /api/aprovacao/{id}` e apaga o `localStorage`. Vale na hora (art. 8º, § 5º).

### O que o banco guarda

Tabela `lexia_aprovacoes`, criada sozinha no Postgres do serviço (o mesmo da busca):

| Coluna | Conteúdo |
|---|---|
| `id` | `ap_`, `ct_` ou `cn_` + 22 caracteres aleatórios |
| `tipo` | `uso_pagina`, `contratacao_api` ou `cancelamento_api` |
| `versao`, `termos_sha256`, `politica_sha256` | qual texto foi aceito |
| `finalidades` | lista fechada de `aprovacoes.FINALIDADES` |
| `referencia` | na API, o id da chave (o escritório está no arquivo de chaves); na página, vazio |
| `criado_em`, `revogado_em` | datas |

Não há IP, pergunta, resposta, nome nem e-mail. Um teste confere que a tabela não tem essas colunas, e outro que a linha gravada não tem o texto nem o IP. O código da página não é gravado nos registros técnicos, então não liga a aprovação a uma pergunta.

`LEXIA_APROVACOES` controla o armazenamento:
- `postgres`, o padrão;
- `memoria`, que perde tudo ao reiniciar e serve só para testar;
- `0`, que desliga a exigência.

Se o Postgres não abre, o serviço não sobe. Ele não segue sem a aprovação.

## Dados sensíveis

`dados_sensiveis.limpar(pergunta)` roda em `/api/perguntar` e `/v1/perguntar` antes do motor. Por isso, nem a v3.6 congelada nem o motor de agentes mudam. Ela troca o dado específico por uma expressão geral que ainda permite a resposta, seguindo o princípio da necessidade (art. 6º, III):

| Categoria | Exemplo | Vira |
|---|---|---|
| `saude` | CID F32.1; HIV, câncer, esquizofrenia, alcoolismo; depressão, burnout; diabetes; autismo | `[CID]`; "doença grave" (mantém a Súmula 443 do TST); "um problema de saúde mental"; "uma doença"; "deficiência" |
| `religiao` | evangélica, católico, testemunha de Jeová | `[religião]` |
| `orientacao_sexual` | gay, lésbica, bissexual | `[orientação sexual]` |
| `identidade_genero` | mulher trans, travesti, não binário | `mulher [identidade de gênero]` |
| `raca_cor` | "por ser negro", "minha cor" (só em contexto pessoal) | `por ser [raça ou cor]` |
| `opiniao_politica` | "filiado ao PT", "votei no …" | `filiado a [opinião política]` |
| `genetico` | exame de DNA, teste genético | `[dado genético]` |

**O que fica de propósito**, porque a resposta trabalhista depende disso:
- gravidez e gestante;
- acidente e doença do trabalho;
- afastamento, atestado e INSS;
- deficiência;
- sindicato;
- ponto biométrico;
- "lista negra", "preto e branco", "Espírito Santo";
- as palavras de risco (suicídio, violência, assédio sexual). Um teste confere que a Triagem ainda reconhece o risco depois da limpeza.

**Aviso à pessoa:**
- **Na página:** um evento `dados_sensiveis` antes da resposta mostra a caixa "Para proteger você, retiramos da pergunta o que identificava dado de saúde…". Ela só diz a categoria, nunca o termo.
- **Na API:** a resposta traz `dados_sensiveis_removidos`, com a lista de categorias.

**Onde o dado não vai:** o texto original fica só na memória do pedido. Não vai para a LLM, para o registro técnico, para o hash da avaliação nem para os traces.

**Métricas:** `lexia_dados_sensiveis_total{categoria}` usa os 7 rótulos fixos. `lexia_aprovacoes_total{tipo,acao}` conta as aprovações dadas, as revogadas e as faltantes (428).

**Limite:** o reconhecimento é por expressões. Um dado escrito de outro jeito passa, e por isso a página continua pedindo que a pessoa não escreva dados sensíveis.

## Termos de Uso

[termos.html](../src/integracao/web/termos.html) tem 13 cláusulas:
- **1:** a Lexo.AI não é consultoria jurídica.
- **4:** responsabilidade pelo conteúdo enviado.
- **5:** usos proibidos.
- **6:** remoção de conteúdo e suspensão pelo serviço:
  - recusar ou não processar um pedido;
  - retirar dados;
  - remover conteúdo ou resposta;
  - limitar uma origem com abuso;
  - suspender ou revogar a chave da API.

  Quando for possível, o motivo é avisado, e há pedido de nova análise.
- **8:** API dos escritórios:
  - o escritório é controlador dos dados dos clientes dele, e a Lexo.AI é operadora;
  - cancelamento;
  - arrependimento em 7 dias.
- **12:** foro do domicílio do consumidor.

A suspensão de uma chave pela Lexo.AI é feita com `python scripts/chaves_api.py revogar <id>`. O registro da chave passa a ter `motivo_revogacao: pela_lexo_ai`.

## Contratação e cancelamento da API

### Divulgação antes da contratação

- **O que a página mostra:** `GET /contratar`, montado no servidor, mostra o plano inteiro antes das caixas de aceite: preço, periodicidade, renovação, cotas, cancelamento, arrependimento, dados depois do cancelamento e suspensão.
- **Conferência dos planos:** `contratacao.carregar_planos` recusa um plano sem algum desses campos. Também recusa um plano pago que não explique a renovação.
- **Plano de hoje:** só o **piloto gratuito**, sem renovação automática.
- **Preço:** nenhum preço foi inventado. Um plano pago entra em `planos.json` depois da revisão, com nova `versao`.
- **Aceites:** o botão "Contratar" só libera com o convite e as 4 caixas marcadas:
  - plano;
  - Termos (com a cláusula 6);
  - Política;
  - transferência internacional.
- **No servidor:** ele confere de novo os 4 aceites e a versão dos planos e dos textos que a página mostrou. Se a versão mudou no meio, responde 409.

### Fluxo

1. A Lexo.AI cria o convite: `python scripts/chaves_api.py convidar "Escritório X" --plano piloto`. Ele é de uso único e vale 14 dias. O arquivo `.env.convites_api.json`, fora do Git, guarda só o SHA-256.
2. O escritório abre `/contratar`, lê, marca e cola o convite. `POST /api/contratacao` faz quatro coisas:
   - cria a chave com as cotas do plano;
   - grava a aprovação `contratacao_api`, que vira o protocolo;
   - marca o convite como usado;
   - devolve a chave uma vez só.
3. **Cancelar ou desistir (até 7 dias):** em `/cancelar`, colar a chave, marcar "Quero cancelar" e confirmar. A página chama `POST /v1/cancelar` (Bearer), que faz quatro coisas:
   - revoga a chave na hora (`motivo_revogacao: pelo_cliente`);
   - grava `cancelamento_api`;
   - marca a aprovação da contratação como revogada;
   - devolve o protocolo.

   Quem perdeu a chave cancela pelo e-mail de contato.

## Pendências

Para o advogado revisor:
1. **Identificação do controlador** (art. 9º, III, e art. 41): hoje o texto diz "a pessoa que mantém a Lexo.AI". Falta decidir se entra o nome (pessoa física ou CNPJ) e se é preciso um encarregado. A Resolução CD/ANPD 2/2022 dispensa o agente de pequeno porte do encarregado, desde que haja um canal de comunicação, que hoje é o e-mail de contato. Conferir o enquadramento.
2. **Bases legais:** conferir a escolha do consentimento (art. 7º, I) para responder, em vez de execução de contrato ou procedimentos preliminares (art. 7º, V), e do consentimento específico (art. 11, I) para as informações de saúde que ficam.
3. **Transferência internacional:** o consentimento específico (art. 33, VIII) foi a base usada. Conferir também as cláusulas-padrão da Resolução CD/ANPD 19/2024 e os termos do Groq.
4. **Prazos:**
   - incidente: hoje "no prazo da regulamentação da ANPD". Conferir se cabe citar os 3 dias úteis da Resolução CD/ANPD 15/2024;
   - resposta ao titular: 15 dias (art. 19, II).
5. **Adolescentes** (art. 14): a regra "a partir de 14 anos, com conhecimento do responsável".
6. **Lista de dados sensíveis:** o que sai e o que fica. Em especial, deficiência e sindicato, que ficam.
7. **Termos:** a limitação de responsabilidade (cláusula 10) frente ao CDC, art. 25 e art. 51, I, e o foro (cláusula 12).
8. **Planos:** o texto de arrependimento e de cancelamento antes de um plano pago. No pago, faltam o meio de pagamento, a nota fiscal e o reembolso proporcional.
9. **Google Fonts:** a página carrega as fontes do Google antes do aceite, o que leva o IP ao Google. A Política diz isso. A alternativa é servir as fontes do próprio servidor.

Técnicas:
- **Docker e Oracle:** montar `.env.convites_api.json` e o arquivo de chaves no contêiner. A tabela de aprovações usa o mesmo `LEXIA_DATABASE_URL`.
- **Versões anteriores dos textos:** a Política promete que a versão anterior fica para consulta. Hoje ela fica no histórico do Git. Falta uma página `/privacidade/AAAA-MM-DD` quando a primeira mudança acontecer.
