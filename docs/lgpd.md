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
  - Segunda versão no mesmo dia: a data com uma letra no fim (`2026-12-12b`, depois `c`…). Foi o caso da Política de 12/12/2026, que ganhou a conta opcional (`src/integracao/contas.py`) na versão `2026-12-12b`.
  - Correção de digitação não precisa mudar a versão. O SHA-256 gravado mostra qual texto exato a pessoa aceitou.
- **Revogação:** o botão da Política chama `DELETE /api/aprovacao/{id}` e apaga o `localStorage`. Vale na hora (art. 8º, § 5º).
- **O código é a chave:** `GET` e `DELETE /api/aprovacao/{id}` não pedem login; quem tem o código consegue ver e revogar a aprovação. O código é aleatório, com 128 bits, e não dá para adivinhar, mas vale como uma senha: fica só no navegador da pessoa e não deve ser compartilhado. A aprovação não liga a nenhum dado pessoal (ver abaixo), então ver o código não revela quem é a pessoa. **Pendente:** dizer isso na Política de Privacidade, com revisão do advogado e versão nova.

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

### Conversas guardadas (opcional, desde a Política 2026-12-12f)

Na conta, a opção "Guardar minhas conversas por 30 dias" vem **desligada**. Só com ela ligada, e só em perguntas feitas com a sessão aberta, `/api/perguntar` grava na tabela `lexia_conversas` a pergunta (já sem os dados sensíveis de `dados_sensiveis.limpar`) e a resposta, as duas passadas por `guardrails.mascarar` (CPF, e-mail, telefone, endereço e outros números viram marcas; o número de uma decisão citada como fonte fica). O conteúdo vai cifrado com AES-256-GCM (chave `LEXIA_CHAVE_CONTAS`, dado associado `conta|conversa`). Sem a chave, a opção não aparece.

- **Prazo:** 30 dias depois da última mensagem. A leitura já ignora as vencidas, e a poda diária apaga.
- **Limites:** 50 conversas por conta (a mais antiga sai) e 30 perguntas por conversa.
- **Não grava:** respostas a risco imediato (`avaliar` falso). O histórico também não vai ao modelo.
- **Apagar:** uma conversa ou todas. Desligar a opção apaga tudo, e excluir a conta apaga em cascata.
- **Exportação:** as conversas entram no arquivo de "Baixar os meus dados".
- **Base legal:** consentimento (art. 7º, I), retirado ao desligar.
- **Código:** `src/integracao/contas.py` e `contas_rotas.py`; testes em `tests/test_conversas.py`.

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

## Registros e casos sensíveis

Os registros técnicos usam legítimo interesse (art. 7º, IX), e essa base não serve para dado sensível (art. 11). Por isso, desde 2026-12-12, nenhum registro tem dado sensível:
- **Tipo do caso:** o risco imediato (ideação suicida, violência) e os casos graves (trabalho escravo, trabalho infantil, assédio sexual, acidente) não ficam mais no `logs/lexia_registro.jsonl`. No risco imediato, a `acao` gravada é só `caso_sensivel`.
- **Contagem:** cada tipo vira só uma contagem somada, na métrica `lexia_casos_sensiveis_total{caso}`, sem hash, data por pergunta nem trace. Ela aparece no Grafana, na linha "Privacidade (LGPD)".
- **Painel local:** `scripts/painel_observabilidade.py` não mostra mais os casos por tipo.

## Treino de modelos

Treinar ou fazer fine-tuning de modelos com dados de quem usa o serviço é outra finalidade, com base própria. A Lexo.AI **não faz isso**:
- **Não teria como:** o texto das perguntas, das respostas e dos documentos não é guardado.
- **O que ajusta os modelos:** o ajuste no Kaggle usa só a base própria do projeto (leis, súmulas e decisões públicas).
- **Onde isso está escrito:**
  - na Política (seção "Treino de modelos", e no resumo);
  - nos Termos (cláusula 7, e na 8 para a API).
- **Se um dia mudar:** só com nova base legal (consentimento destacado, ou legítimo interesse com teste de legítimo interesse documentado), aviso, nova versão dos textos e novo aceite. Dado sensível, nunca sem consentimento específico.

## Fotos e biometria

A leitura de fotos só reconhece as letras do documento:
- não há reconhecimento facial nem análise de rosto ou de digital;
- uma foto da carteira de trabalho ou do RG mostra um rosto, mas nada é extraído dele;
- nenhum dado biométrico é gerado (art. 5º, II). A Política diz isso na seção do documento.

## Princípios do art. 6º aplicados à IA

### Finalidade e necessidade: guardar só o necessário

O texto da pergunta e o da resposta são dados pessoais quando identificam alguém. Por isso, nenhum dos dois é gravado. A Política diz isso em "O que acontece com a sua pergunta".

| O quê | Onde | Prazo | Como é apagado |
|---|---|---|---|
| Texto da pergunta e da resposta | memória do processo | enquanto a resposta é escrita | não é gravado |
| IP | memória (limites por hora) | até 1 h | não é gravado. O **log de acesso do uvicorn está desligado** (`access_log=False`), porque ele punha o IP de cada pedido no log do contêiner |
| Documento | Redis | 10 min na fila; resultado 5 min | TTL do Redis |
| Registros técnicos (`logs/*.jsonl`) | disco | 90 dias (`LEXIA_RETENCAO_DIAS`) | poda diária do `Registrador` |
| Cópia dos registros no Loki | volume `loki_dados` | 90 dias (`retention_period: 2160h`) | compactador do Loki |
| Métricas no Prometheus | volume `prometheus_dados` | 90 dias (`--storage.tsdb.retention.time`) | o próprio Prometheus |
| Traces no Jaeger | volume `jaeger_dados` | **48 h** | TTL do Badger |
| Log dos contêineres (erros) | Docker | até 30 MB por contêiner (3 arquivos de 10 MB) | rotação do `json-file` |
| E-mails de avaliação e de alerta | Gmail | 90 dias | `scripts/podar_emails.py --apagar`, ou todo dia com `LEXIA_PODAR_EMAILS=1` (vão para a lixeira, que o Gmail esvazia em 30 dias) |
| Aprovações | Postgres | enquanto valer, mais 5 anos depois de revogada ou substituída | poda na partida do serviço (`LEXIA_GUARDA_APROVACOES_ANOS`) |
| Pedidos do titular (`/direitos`) | Gmail, assunto `[Lexo.AI titular]` | 5 anos depois do pedido | à mão. A poda de 90 dias procura `[Lexo.AI]` com o colchete logo depois e **não** pega esses e-mails |
| Chaves revogadas e convites usados | `.env.chaves_api.json`, `.env.convites_api.json` | 5 anos depois do cancelamento ou do uso; convite vencido sem uso sai na hora | poda na partida do serviço |

Os e-mails não têm dado pessoal: só o voto, o motivo, as fontes e o hash da pergunta, ou os números do alerta. Mesmo assim, têm prazo.

Os 5 anos vêm de dois pontos: comprovar o consentimento (art. 8º, § 2º) e o prazo do CDC para a reclamação de consumo (art. 27). O advogado precisa conferir.

### Transparência: a pessoa sabe que fala com uma IA

- **Na página:**
  - a faixa de baixo diz "Você está conversando com uma inteligência artificial, não com uma pessoa";
  - o balão de entrada começa com "A Lexo.AI é uma inteligência artificial";
  - cada resposta termina com "Resposta gerada por inteligência artificial (modelo …)". O nome do modelo vem do evento final, então muda sozinho se o modelo mudar. Uma resposta fixa diz que não veio de um modelo.
- **Na Política:** a seção "Você está conversando com uma inteligência artificial" tem uma tabela de **qual dado vai para qual modelo**, e se ele é usado em treino:
  - pergunta: busca local (BGE-M3 e o reordenador) e resposta pelo qwen/qwen3.8-27b no Groq, com a reserva gpt-oss-120b;
  - documento: nenhum modelo de linguagem;
  - número do processo: DataJud.
- **Nos Termos:** a cláusula 1 diz que a Lexo.AI é uma IA e que nenhum humano revisa a resposta antes.
- **Na API:** o campo `modelo` vem em toda resposta.

**Ao trocar de modelo:** atualizar a tabela da Política e mudar a versão dela, porque o destino dos dados mudou.

## Direitos do titular

O rodapé da página principal tem um espaço próprio (`nav.rodape-lgpd`) com três links: Termos de Uso, Política de Privacidade e **Seus direitos (LGPD): acesso, correção, eliminação, portabilidade e revogação**. A Política (seção "Seus direitos") e os Termos (cláusulas 11 e 13) também levam a `/direitos`.

A página [direitos.html](../src/integracao/web/direitos.html) (`GET /direitos`) faz quatro coisas:

| Direito (art. 18) | Como |
|---|---|
| Acesso (I e II) | lê o código da aprovação guardado no navegador e mostra o que o banco tem: `GET /api/aprovacao/{id}` devolve código, tipo, versão, finalidades, hashes dos textos, datas e se ainda vale. Não há outro dado ligado à pessoa |
| Portabilidade (V) | botão "Baixar os meus dados", que gera um JSON com esse mesmo conteúdo |
| Revogação do consentimento (IX) | botão "Revogar", o mesmo `DELETE /api/aprovacao/{id}` da Política. Vale na hora |
| Correção, eliminação, informação, oposição e outros | formulário: `POST /api/direitos` com tipo, mensagem (até 2000 caracteres), e-mail para resposta (opcional) e o código da aprovação (opcional, marcado por padrão) |

**O pedido:**
- vai por e-mail ao contato de privacidade, pelo mesmo `EnviadorEmail` das avaliações (`enviar_mensagem`), com assunto `[Lexo.AI titular] <tipo> · <protocolo>` e `Reply-To` no e-mail da pessoa;
- não fica em nenhum arquivo nem banco do servidor; o e-mail é a prova, guardada por 5 anos;
- recebe protocolo `LGPD-AAAAMMDD-XXXXXX` e prazo de resposta de 15 dias (art. 19, II), que a página mostra;
- limite de 5 pedidos por hora por origem (429). Sem `LEXIA_GMAIL_*` configurado, ou se o envio falhar, responde 503 e a página manda escrever para o e-mail de contato;
- a métrica `lexia_aprovacoes_total{tipo="titular",acao=<tipo>}` conta os pedidos, sem conteúdo.

**Atender:** acesso e portabilidade de quem não tem o código no navegador não têm como ser atendidos, porque não há cadastro nem IP gravado. A resposta diz isso. Eliminação de uma aprovação: `revogar` e, se a pessoa pedir, apagar a linha (`DELETE FROM lexia_aprovacoes WHERE id = …`), avaliando antes se a prova do consentimento precisa ficar (art. 16).

### Versões anteriores dos textos

Cada versão dos Termos e da Política fica em `src/integracao/web/versoes/<nome>-<AAAA-MM-DD>.html` e é servida em `/termos/AAAA-MM-DD` e `/privacidade/AAAA-MM-DD`. A data vem da `<meta name="versao">`. A página `/direitos` mostra o link exato da versão que a pessoa aceitou.

**Ao mudar um texto:** mudar a data da `meta` (com uma letra no fim, se já houver versão no mesmo dia), editar e copiar o arquivo final para `versoes/`. O teste `test_toda_versao_vigente_tem_copia_guardada` falha se a cópia da versão vigente faltar ou for diferente. As cópias antigas nunca são editadas.

## Segurança

Medidas do art. 46, descritas para o público na Política (seção "Segurança"):

| Controle | Como |
|---|---|
| **Criptografia em trânsito** | HTTPS no Caddy, com HSTS ([servico_producao.md](servico_producao.md)). Painel técnico só por túnel SSH |
| **Criptografia do documento** | o arquivo enviado e o resultado da leitura ficam no Redis só cifrados com AES-256-GCM ([cifra.py](../src/documentos/cifra.py)). A chave `LEXIA_CHAVE_FILA` fica no ambiente do serviço e do worker, nunca no Redis. O id da tarefa é o dado associado, então um texto cifrado copiado para outra tarefa não abre. O Redis não grava em disco. Sem a chave, o serviço avisa na partida; worker sem a chave não lê o arquivo cifrado (`erro_cifra`) |
| **Segredos guardados só como hash** | chaves da API e convites (SHA-256). Senhas e chaves dos provedores só em arquivos fora do Git |
| **Controle de acesso** | Redis com senha (`LEXIA_REDIS_SENHA`, obrigatória no compose) e porta só em 127.0.0.1. Postgres com senha e porta só em 127.0.0.1. Grafana, Prometheus, Loki e Jaeger sem porta pública. API dos escritórios com chave Bearer, cotas e revogação |
| **Isolamento por pessoa** | não há conta, conversa nem histórico no servidor: cada pergunta vai sozinha ao motor (`TestIsolamentoEntrePessoas`). O resultado de um documento só volta com a mesma aprovação (`X-Aprovacao`) que o enviou (`DonosDasLeituras` em api.py); para qualquer outra pessoa, 404. O cache semântico, quando ligado, guarda só fontes públicas, nunca resposta nem texto de pergunta |
| **Prompt injection** | (1) não há dado de outra pessoa no contexto do modelo, então não há o que vazar; (2) o prompt de análise trata as evidências como dado, não como instrução; (3) os documentos não passam por modelo de linguagem; (4) a página escapa o HTML da resposta e não monta imagem nem link, o que fecha o vazamento por URL (`![](https://…?dados)`); (5) os dados sensíveis saem da pergunta antes do modelo |

**Trocar a chave ou a senha:** gerar valores novos (comandos no `.env.servico.example`), pôr no `--env-file` e recriar Redis, worker e serviço. As leituras em andamento se perdem.

## Incidentes

Roteiro completo em [incidente_seguranca.md](incidente_seguranca.md). Incidente com risco ou dano relevante é comunicado à ANPD e às pessoas afetadas em até **3 dias úteis** depois de se saber que afetou dados pessoais (Resolução CD/ANPD nº 15/2024, art. 6º). `python scripts/prazo_incidente.py <data e hora>` calcula o prazo. Todo incidente é registrado por pelo menos 5 anos, fora do Git.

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
   - incidente: a Política diz 3 dias úteis (Resolução CD/ANPD 15/2024). Conferir o roteiro de [incidente_seguranca.md](incidente_seguranca.md), o critério de relevância e o aviso aos titulares sem cadastro (e-mail a quem deixou contato e aviso na página);
   - resposta ao titular: 15 dias (art. 19, II).
5. **Adolescentes** (art. 14): a regra "a partir de 14 anos, com conhecimento do responsável".
6. **Lista de dados sensíveis:** o que sai e o que fica. Em especial, deficiência e sindicato, que ficam.
7. **Termos:** a limitação de responsabilidade (cláusula 10) frente ao CDC, art. 25 e art. 51, I, e o foro (cláusula 12).
8. **Planos:** o texto de arrependimento e de cancelamento antes de um plano pago. No pago, faltam o meio de pagamento, a nota fiscal e o reembolso proporcional.
9. **Treino pelo provedor de IA:** desde 2026-12-12 a organização do Groq está com o Zero Data Retention (ZDR) global ligado: as perguntas e respostas enviadas pela API não ficam guardadas, e o Batch e o Fine-tuning ficam desligados. A documentação oficial ([Your Data](https://console.groq.com/docs/your-data)) fala de retenção, não de treino; falta conferir nos termos da API se o Groq usa os dados para treinar modelos. A Política só afirma o que a Lexo.AI faz.
10. **Google Fonts:** a página carrega as fontes do Google antes do aceite, o que leva o IP ao Google. A Política diz isso. A alternativa é servir as fontes do próprio servidor.
11. **Pedidos do titular:** conferir se o formulário sem identificação basta, como confirmar a identidade de quem pede antes de entregar ou apagar dados, e se 5 anos de guarda do pedido é o prazo certo.
12. **Conversas guardadas:** conferir a base legal (consentimento, art. 7º, I) e o prazo de 30 dias. Conferir também se o mascaramento automático, que não pega nomes, basta, ou se é preciso um aviso mais forte.

Técnicas:
- **Docker e Oracle:** montar `.env.convites_api.json` e o arquivo de chaves no contêiner. A tabela de aprovações usa o mesmo `LEXIA_DATABASE_URL`.
