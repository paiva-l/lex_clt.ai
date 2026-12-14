# Estado da integração (03_integracao)

Este é o documento de passagem para retomar o trabalho em outra sessão ou máquina. Atualizado em 2026-12-03.

**Versão congelada: v3.6 (2026-12-03).** Substituiu a v3.5 (2026-11-24), cujo registro continua em `src/integracao/versao_congelada_v3_5.json`. Registro em `src/integracao/versao_congelada.json`; o teste `tests/test_integracao_versao_congelada.py` falha se um prompt, a busca, a legislação ou o validador mudar. Uma versão nova só se o juiz 27B ou o advogado revisor apontarem um erro concreto (decisão da usuária). Notebook 07, seções 13 e 14.

**Próximos passos, em ordem:**
1. **Avaliar a v3.5 congelada:**
   - **juiz Gemma 3 27B** nas respostas da v3.5 (`output/kaggle/geracao_v3_5_efetivos` e a segunda passada em `geracao_v3_5_efetivos_revisao`): feito pela usuária, à parte;
   - **advogado revisor:** respostas da v3.5 e `reports/precedentes/lei_posterior/lista_para_revisao_advogado.csv`;
   - o que sobra no validador (7 de 111): dispositivo inconsistente (3, parte é falso positivo de número por extenso), norma fora das fontes (2) e respostas sem [Fonte N] (2);
   - a Súmula 45 (`FAQ26`) não é escolhida;
   - decidir, depois do juiz, se algum alerta de precedente passa a bloquear.
2. **Feito pela usuária, à parte:** juiz Gemma 3 27B nas respostas v3 e v3.1. Não rodar.
3. **Testes num conjunto maior de perguntas, decididos pela usuária para depois:**
   - EC 141/2026 e regra 24 (jornada, repouso e domésticos);
   - diagnóstico da busca por jornada semanal (a pergunta FAQ40 não recebe o art. 7º da CF);
   - normalização do índice de palavras na legislação e na jurisprudência;
   - cotas de entrega (2+2 × 3+3 × 5+5);
   - básico + decisões × híbrido nas 111 perguntas.
4. **Correções que ficaram em aberto:**
   - critérios novos do juiz, detectáveis por regra;
   - ação quando o validador bloqueia: fallback para o Llama ou nova geração com o motivo do bloqueio;
   - o alerta "lei sustentada só por decisão", que subiu na v3.
5. **Para a v3.6 (só se ela for aberta):** fechar as lacunas da conferência de conteúdo de memória (seção de 2026-11-30 abaixo):
   - bloquear quando a resposta cita norma e não tem nenhuma fonte (`alertas_v3` hoje retorna vazio sem fontes);
   - alerta para percentual, prazo ou número de horas que não aparece nas fontes, aceitando número por extenso e números da própria pergunta;
   - levar JUS-032 e FAQ26 ao advogado como exemplos;
   - busca: o art. 73 da CLT não vem para "adicional noturno" (vêm os artigos do rural, da mulher e do doméstico); ver a seção do serviço de produção.
   - **Serviço de produção:** pronto e testado localmente (`docs/servico_producao.md`). Falta escolher a hospedagem e o provedor da API e cumprir a lista "Antes de abrir ao público".
6. **Pendências de fonte, que dependem da usuária:**
   - livro oficial de súmulas e OJs do TST de 2026, ou a resolução dos cancelamentos, para confirmar os 22 enunciados em quarentena;
   - ~~divisor 220 da LC 150~~: decidido em 2026-11-23 (opção B, nota que só informa).
7. **MLflow (2026-12-12):** registro das versões do motor (`lexo-ai-motor`: v3.5 `anterior`, v3.6 `em-uso`) e histórico das avaliações, local (`docs/mlflow.md`). Uma versão nova entra como `candidato`, passa a `aprovado` depois do juiz e da aprovação da usuária, e só então `promover`.
8. **Airflow (2026-12-12):** as mesmas 5 rotinas da equipe (femathrl0/Lexai), adaptadas (`docs/airflow.md`, `compose.airflow.yaml`, UI em 127.0.0.1:18080): manutenção diária (prazos da LGPD, e-mails, hash dos prompts), monitoramento diário (deriva e lote de revisão, idade do motor em uso), avaliação semanal da busca de reforço com portão de regressão, ciclo do motor (v3.6 × agentes nas perguntas novas, aprovação na tela, promoção no MLflow, smoke e rollback) e corpus de legislação (regressão do Recall@3 e aprovação da curadoria). Nenhuma rotina troca o motor nem a versão da legislação do serviço: isso continua à mão.
9. **Candidato para a v3.7, adiado:** melhoria automática do harness com o harness2 (google-research). Ver a seção de 2026-12-12 abaixo.

## Atualização de 2026-12-12: harness2 (melhoria automática do harness), avaliado e adiado

**O que é:** [google-research/harness2](https://github.com/google-research/harness2), "Recursive Agent Harnessing for an Open World" (arXiv 2610.14224, v1 de 2026-10-09). É código de pesquisa sob Apache-2.0, "not an officially supported Google product".

**Como funciona:**
- **O que muda:** só o harness em volta do modelo, nunca os pesos: prompt de sistema, guardrails, memória, orientação de ferramentas, subagentes, skills, scripts e plugins.
- **Em cada tarefa:** o ciclo Propose-Probe-Compose propõe edições, testa cada uma na mesma tarefa e monta um harness melhor a partir do contraste entre as execuções, sem gabarito.
- **Entre tarefas:** um "improvement harness" persistente guarda os harnesses adotados e as lições.
- **Resultados declarados:** até +11,5 no WorkBuddy-Bench, +4,5 no JobBench e +11,8 p.p. no LAB, com GLM-5 e Gemini 3.5 Flash.

**Por que combina:** o motor de agentes (`src/agentes`: triagem, pesquisa, reforço, análise, comunicação, validação) é exatamente um harness.

**Decisão da usuária:** só implementar se for **gratuito**. Hoje não há caminho gratuito viável:

| Opção | Por que não serve agora |
|---|---|
| Vertex AI (a configuração padrão: Gemini como executor e juiz; Claude ou Gemini como improver) | é pago |
| Plano gratuito de API (Groq, Gemini grátis) | as 111 perguntas protegidas não vão para planos gratuitos; o Gemini grátis pode usar o conteúdo para melhorar os produtos do Google; os limites por minuto travam as muitas execuções por tarefa |
| Kaggle | parado na fila: o kernel `lexia-treino-lora-fp16-v3-6b` ficou em QUEUED de 2026-12-09 a 2026-12-12; a versão 3, reenviada em 2026-12-12 sem a imagem Docker fixada, também ficou em QUEUED |
| CPU deste computador | o Qwen 8B leva minutos por resposta, então uma rodada pequena levaria dias |
| Só perguntas públicas, sem as 111 | ele proporia mudanças, mas sem o juiz Gemma 3 27B nas 111 perguntas não há como conferir se melhoram |

**Quando retomar:** quando o Kaggle sair da fila, ou quando existir a VM gratuita da Oracle (4 OCPU/24 GB ARM), se a usuária liberar o uso dela. A instalação na VM ainda está proibida.

**Cuidados para o piloto:**
1. **Rodar isolado,** no Kaggle ou num contêiner próprio, nunca na VM de produção. O README avisa: "Executor network access is unrestricted, and Codex runs with its sandbox disabled."
2. **Não editar o que está congelado:** `guardrails.py` e `geracao.RESPOSTAS_FIXAS` (v3.6). Liberar só os prompts do motor (`prompts/agentes/*`) e as regras do reforço (`src/agentes/reforco.py`).
3. **Porta de entrada:** o contraste entre execuções serve para propor; para adotar, uma mudança precisa melhorar nas 111 perguntas com o juiz Gemma 3 27B sem piorar nenhuma categoria. A versão aprovada vira a v3.7, congelada, e a usuária aprova antes de entrar no ar.
4. **LGPD:** só o conjunto de avaliação, nunca perguntas reais de usuários. A Política diz que as perguntas não são usadas para treinar nem melhorar modelos.
5. **Executor próprio:** o harness2 fala com o executor pela Responses API (`HARNESS2_CODEX_BASE_URL`). Falta conferir se o Qwen servido no Kaggle aceita esse formato.

**Ainda não lido:** o corpo do artigo (o PDF não abriu), `docs/EXPERIMENTS.md` e `docs/BENCHMARKS.md`.

## Atualização de 2026-12-03: congelamento da v3.6

**Decisão da usuária:** a v3.6 com insistência substitui a v3.5 como versão congelada e de produção. Foi a melhor das variantes da v3.6.

| Variante | Aprovadas, 111 perguntas | Aprovadas, `externo_01` |
|---|---|---|
| v3.5 | 96 | 19 |
| v3.6 ferramentas (instrução 2 em todas) | 93 | 16 |
| v3.6 gatilho + limpeza | 94 | 19 |
| **v3.6 insistência (congelada)** | **96** | **19** |

- **O que é a v3.6:** a v3.5 com a escolha da seção abaixo. Isso inclui o gatilho, a instrução 2 com as pistas, a insistência e a limpeza do `nao_coberto`. Sem gatilho, o pedido é o da v3.5, byte a byte.
- **O que se sabe:** empata com a v3.5 no validador, na 1ª passada. A ferramenta foi chamada em 13 das 111 perguntas e trouxe 5 fontes novas que o modelo escolheu.
- **O que falta:**
  - **juiz 27B:** `laisapaiva93/lexia-juiz-gemma3-27b-v3-6-fontes-novas`, ainda na fila do Kaggle no congelamento;
  - **segunda passada e fallback** com a v3.6, que não foram medidos;
  - **revisão do advogado.**
  - A congelação foi feita antes do juiz, por decisão da usuária. Se o juiz ou o advogado apontarem erro, a regra de descongelar continua valendo.
- **Registro:** `src/integracao/versao_congelada.json`, com peças da v3.5 e da ferramenta e hashes dos pedidos e respostas das duas rodadas. Gerado por `scripts/registrar_versao_congelada.py`.
- **Teste:** `tests/test_integracao_versao_congelada.py` confere as duas versões. A v3.5 continua reproduzível: o serviço sem o executor de ferramentas (`LEXIA_FERRAMENTAS=0`) é a v3.5.
- **Serviço:** `VERSAO = 'v3.6'`, e o `LEXIA_FERRAMENTAS` agora vem ligado por padrão.

## Atualização de 2026-12-01: experimento da v3.6, tool calling na escolha

A pedido da usuária, foi implementado como experimento, sem mudar a v3.5 congelada. Na escolha, o modelo pode chamar a ferramenta `buscar_fontes(consulta, base, referencia?)` quando faltar a regra do ponto central. O código busca na base e acrescenta até 3 fontes. Código: `src/integracao/ferramentas.py` e `busca_ferramenta.py`. Serviço: `LEXIA_FERRAMENTAS=1`. Medição no Kaggle: `scripts/geracao_ferramentas.py`, em duas rodadas. Detalhes em `docs/servico_producao.md`. Os pacotes da rodada 1 estão em `output/kaggle/{geracao,externo_01}_v3_6_ferramentas/rodada1`, ainda não rodados.

**Primeiro teste local (qwen3:8b q4 no Ollama, base real, pergunta do adicional noturno):**
- **O modelo não chamou a ferramenta.** Ele achou as fontes suficientes e escolheu o art. 381 da CLT (mulheres) e o art. 7º da Lei 5.889 (rural). A resposta disse "20% para o trabalho noturno das mulheres em geral". O validador aprovou.
- **A mecânica funciona:**
  - num pedido simples, o mesmo modelo chama a ferramenta;
  - o executor encontra o art. 73 da CLT pela referência ("art. 73 da CLT");
  - sem referência, o executor também encontra o art. 73, pela consulta "adicional noturno trabalhador urbano 20% hora diurna", em 2º lugar.
- **Conclusão:** o gargalo é a decisão de chamar a ferramenta, não a busca. A instrução atual não basta para o Qwen3 8B perceber que faltou a regra geral.

**Instrução 2 (padrão desde 2026-12-01), mesma máquina e mesmo modelo:**
- **Verificação em passos no prompt da escolha:** a quem se aplica cada lei; se a pergunta é geral e só há regras de categorias, chamar a ferramenta.
- **Pistas tiradas das próprias fontes,** no fim da mensagem, por `busca_ferramenta.pistas`:
  - leis de categoria: rural, doméstico, temporário, estágio;
  - normas especiais da CLT (Título III: mulher, menor, profissões);
  - resumo "nenhuma das leis entregues é a regra geral", quando todas são de categoria;
  - até 2 artigos de código (CLT, CF, CPC, CC) citados por decisões, se não estiverem entre as fontes e se a citação estiver numa frase sobre o assunto da pergunta.
- **A instrução 1 continua disponível** (`instrucao=1`).
- **Executor:** se o modelo põe a norma na consulta ("art. 145 da CLT") e não na referência, ela vale como referência. Antes disso, a busca por texto trouxe o art. 145 da CF.

| Pergunta | Esperado | Resultado |
|---|---|---|
| noturno, busca ao vivo (sem o art. 73) | chamar | chamou com `referencia: "art. 73 da CLT"`; o executor trouxe o art. 73 |
| FAQ20 (pagamento das férias) | chamar | chamou pelo art. 145 da CLT; o executor trouxe o art. 145 da CLT |
| juris_011 (rescisão indireta) | chamar | chamou pelo art. 483; o executor trouxe o art. 483 da CLT |
| JUS-001 (noturno; o art. 73 já estava nas fontes) | não chamar | não chamou |
| JUS-009 (doméstica gestante) | não chamar | não chamou |
| q_test_04 (pergunta sobre o próprio art. 391-A) | não chamar | não chamou |
| JUS-039 (controle) | não chamar | não chamou |

**Fluxo completo do noturno com a instrução 2** (543 s nesta máquina sem GPU):
- **O que melhorou:** a resposta passou a se apoiar no art. 73 da CLT (20% e das 22h às 5h), e não mais nas regras do rural e da mulher. O validador aprovou.
- **Problemas que continuam, da escolha e da redação (não da ferramenta):**
  - a segunda fonte foi uma decisão do TST, e não a Súmula 60, que estava entre as fontes;
  - a resposta atribuiu à decisão a OJ 97 e a Súmula 60;
  - uma "observação" diz que um adicional de 50% da convenção "complementa" os 20% legais, o que está juridicamente errado.

**Defeito do validador v3, que já existe na v3.5, para a v3.6:** o aviso legal só é acrescentado se a resposta não contiver "não substitui" (`guardrails.verificar_saida`). Na resposta acima, a frase "esse valor não substitui o acréscimo legal" bastou para o aviso não entrar. A correção é procurar o próprio aviso, e não o trecho.

**Pistas nas gerações de origem:** 76 das 111 perguntas e 13 das 20 do `externo_01`.

**Medição no Kaggle (2026-12-01, instrução 2, T4, Qwen3 8B q8_0, as mesmas fontes da v3.5).** Script: `scripts/geracao_ferramentas.py` (`preparar`, `continuar`, `importar`, `comparar`). Comparação pergunta a pergunta em `reports/integracao/ferramentas/comparacao_*.csv`. O validador é o do serviço, na 1ª passada, sem a segunda passada nem o fallback.

| | 111 perguntas | `externo_01` (20) |
|---|---|---|
| Chamaram a ferramenta | 3 (JUS-013, FAQ20, juris_011) | 1 (ext_19) |
| Fonte nova encontrada | 3 (arts. 4º, 145 e 483 da CLT) | 1 (arts. 59-A e 60; as horas in itinere estão no art. 58, § 2º) |
| Fonte nova escolhida | 1 (JUS-013) | 0 |
| Aprovadas na 1ª passada, v3.5 → v3.6 | 96 → 93 | 19 → 16 |
| Mesmo pedido de redação da v3.5 | 57 (veredito mudou em 1) | 13 (veredito mudou em 0) |
| Pedido de redação diferente | 54: aprovadas 44 → 40 | 7: aprovadas 6 → 3 |

**Leitura:**
- **O ruído entre execuções é pequeno.** Com o pedido idêntico, a resposta mudou de texto em 18 de 57, mas o veredito só em 1.
- **A queda vem da instrução 2.** O prompt maior e as pistas mudaram a escolha das fontes em cerca de metade das perguntas, inclusive nas que não chamaram a ferramenta. Nelas, o resultado piorou um pouco: 44 → 40 e 6 → 3.
- **A ferramenta foi pouco usada.** Ela acertou a norma nas 3 das 111, e as 3 continuaram aprovadas. A falta do caso do art. 73 aparece na busca ao vivo, não nas 111 perguntas (na JUS-001, o art. 73 já estava entre as fontes).
- **Aprovação no validador não é qualidade.** Para saber se as respostas com a fonte nova ficaram melhores, falta o juiz 27B ou o advogado.

**Próximo passo sugerido, se o experimento continuar:** oferecer a ferramenta e a instrução 2 só quando houver pista de falta, isto é, o resumo "nenhuma regra geral" ou um artigo citado por uma decisão sobre o assunto. Nas demais perguntas, a escolha fica idêntica à da v3.5. Assim, a v3.6 só mexe onde há indício de falta.

**Gatilho e limpeza do `nao_coberto` (2026-12-02).** O passo acima foi implementado e medido de novo.
- **Gatilho** (`busca_ferramenta.gatilho`): a ferramenta e a instrução 2 só entram quando há o resumo "nenhuma regra geral" ou um artigo de código citado por uma decisão numa frase sobre o assunto. Sem gatilho, o pedido é byte a byte o da v3.5 e a resposta é reaproveitada (`preparar` grava `sem_gatilho.json`; `importar` junta as respostas da v3.5).
- **`limpar_nao_coberto`** (`ferramentas.py`): tira do `nao_coberto` as frases que nomeiam norma ou fonte antes da redação. Na 1ª medição com gatilho, 8 dos 12 bloqueios novos nomeavam na resposta a norma da pista, que vazava da escolha para a redação pelo `nao_coberto`.
- **Reaproveitamento sem GPU:** o subcomando `compor` monta as rodadas com as respostas de uma execução anterior quando o hash do pedido confere.

| | 111 perguntas | `externo_01` (20) |
|---|---|---|
| Perguntas com gatilho | 55 | 8 |
| Aprovadas, v3.5 → gatilho, sem limpeza | 96 → 92 | 19 → 17 |
| Aprovadas, v3.5 → gatilho com limpeza | **96 → 94** | **19 → 19** |
| Só as perguntas com gatilho (com limpeza) | 46 → 44 | 7 → 7 |
| Chamaram a ferramenta | 3 (JUS-013, FAQ20, juris_011), as 3 aprovadas | 1 (ext_19, já bloqueada na v3.5) |

**Leitura:**
- **A limpeza acabou com o vazamento.** Nenhum `norma_fora_das_fontes` novo. FAQ33 e q_dev_03 passaram a ser aprovadas.
- **Bloqueios novos (111 perguntas):** 4 `sem_marcacao_fonte` (JUS-033, JUS-047, FAQ17, FAQ46). A causa ainda não foi investigada. Pode ser a escolha diferente ou o ruído entre execuções.
- **Saldo:** o gatilho deixa 56 das 111 e 12 das 20 perguntas idênticas à v3.5. Nas demais, a v3.6 ainda fica 2 aprovações abaixo nas 111 e empata no `externo_01`. A ferramenta trouxe a norma certa nas 3 vezes em que foi chamada, mas o ganho de qualidade só o juiz 27B ou o advogado podem dizer. A v3.5 continua congelada como a versão de produção.
- **Comparações:** `reports/integracao/ferramentas/comparacao_{geracao,externo_01}_v3_6_gatilho{,2}.csv`.

**Por que os 4 bloqueios novos (análise de 2026-12-02).** Nenhum é a LLM recusando com o trecho certo. A instrução 2 levou a escolha a escrever no `nao_coberto` que "a regra geral não está coberta" (na v3.5, vazio nas 4). A redação recusou e citou artigos sem [Fonte N].
- **JUS-033** (vínculo sem carteira para o INSS): a regra está na base (art. 55, § 3º da Lei 8.213/1991), mas a busca não a trouxe.
- **JUS-047** (não volta das férias): a Súmula 32 do TST (abandono) veio como Fonte 9, mas o modelo não a escolheu, nem na v3.5.
- **FAQ17 e FAQ46** (simulador do aplicativo): não estão na base. A recusa está certa no conteúdo, e a v3.5 é que forçava uma resposta.
- O modelo não chamou a ferramenta em nenhuma das 4, embora ela fosse oferecida.

**Insistência (2026-12-02).** Se a escolha declara algo em `nao_coberto` sem chamar a ferramenta, o modelo recebe a própria resposta e um pedido para buscar o que falta antes de concluir, uma vez só (`ferramentas.primeira_chamada`, campo `insistir` do pedido). O turno extra vai para o histórico da continuação (`previas`).

| | 111 perguntas | `externo_01` (20) |
|---|---|---|
| Insistência aplicada / chamaram depois | 18 / 9 | 1 / 0 |
| Chamaram a ferramenta (total) | 13 (antes: 3) | 1 |
| Fonte nova encontrada / escolhida | 13 / 5 | 1 / 0 |
| Aprovadas na 1ª passada, v3.5 → v3.6 | **96 → 96** | **19 → 19** |

**Leitura:**
- **Primeiro empate com a v3.5.** Ganhou JUS-046 (com a fonte nova, art. 456 da CLT), FAQ33 e q_dev_03. Perdeu JUS-033, FAQ17 e FAQ46, todas sem chamar a ferramenta.
- **A busca encontrou a norma pedida em todas as 13 chamadas**, nenhuma ficou sem resultado. O que falha é a decisão de buscar (JUS-033 não buscou nem com insistência), a escolha e às vezes a norma pedida (art. 790 da CLT para piso salarial, na JUS-035).
- **As 13 que chamaram** terminaram aprovadas, exceto FAQ21, que já era bloqueada na v3.5.
- Falta o juiz 27B ou o advogado para dizer se as 5 respostas com fonte nova ficaram melhores. A v3.5 continua a versão de produção.
- **Comparações:** `comparacao_{geracao,externo_01}_v3_6_insistencia.csv`.

## Atualização de 2026-11-30: serviço de produção (v3.5, uma pergunta por vez, streaming)

Decisões da usuária: subir a v3.5 como está, para o **público em geral**, e atualizar por versões. Hospedagem proposta: Oracle Cloud gratuita para o banco, a busca e o serviço, com o LLM por API paga por uso (ainda não escolhida). Na resposta bloqueada, tentar outro modelo (Llama). Streaming **com troca no fim**: o texto aparece enquanto é escrito e, se for bloqueado, some. Tudo descrito em `docs/servico_producao.md`.

**O que foi feito:**
- `src/integracao/servico.py` (fluxo da v3.5 com eventos), `clientes_llm.py` (Ollama e API compatível com a da OpenAI, com streaming), `api.py` (FastAPI com SSE, limite por IP por hora e por perguntas simultâneas), `web/index.html` (página) e `scripts/servir_lexia.py`.
- **Equivalência com a v3.5:** nas 20 perguntas do `externo_01`, os pedidos de escolha e de redação do serviço são idênticos aos do Kaggle (mensagens, hash e fontes). O validador do serviço dá o mesmo resultado: 19 aprovadas e a `ext_19` bloqueada.
- **Testes:** `tests/test_integracao_servico.py` e `tests/test_integracao_api.py`; os 159 testes de integração passam.
- **Ponta a ponta local** (banco local, `qwen3:8b` q4 no Ollama sem GPU, fallback desligado): "Quem trabalha à noite tem direito a adicional? De quanto?" foi **aprovada** em 174 s (busca 34 s, escolha 83 s, redação 58 s, 286 pedaços de texto). O registro técnico saiu sem o texto da pergunta.

**Falha encontrada nesse teste, para a v3.6 (busca, não modelo):** os 3 artigos de lei entregues foram o art. 7º da Lei 5.889 (rural), o art. 381 da CLT (mulheres) e o art. 14 da LC 150 (domésticos). O **art. 73 da CLT**, que traz a regra geral, não veio; aparece só citado numa decisão do TRT-17. A resposta acertou os 20%, mas fundamentou nos artigos de categorias específicas e generalizou ("aplicam-se ao trabalho noturno em geral"), contra a regra 20. O validador aprovou. É o caso "norma central ausente" do diagnóstico do advogado.

**Antes de abrir ao público** (lista completa em `docs/servico_producao.md`): medir a v3.5 pela API nas 111 perguntas e no `externo_01`; confirmar saída estruturada e como desligar o raciocínio do Qwen3 no provedor; medir a busca no ARM da Oracle; revisão do advogado; HTTPS.

## Atualização de 2026-11-30: o modelo responde de memória? (conferência da v3.5, para a v3.6)

Nada mudou no código: a v3.5 continua congelada. Esta seção registra o que corrigir se a v3.6 for aberta.

**Onde a regra está:**
- `SYSTEM_PROMPT_LEGAL`: "Utilize exclusivamente as evidências fornecidas no contexto recuperado".
- `REGRAS_V3`: a regra 17 diz "Não complete com normas de memória"; as regras 16 e 22 exigem `[Fonte N]` que contenha a informação.
- `duas_etapas.py`: a regra 26 diz "as fontes consultadas não tratam deste ponto", sem completar de memória; a observação da etapa de escolha repete "sem responder de memória".

**Como é conferida:** o validador v3 (`alertas_v3` em `src/integracao/guardrails.py`) bloqueia norma citada pelo número que não está nas fontes entregues (`norma_fora_das_fontes`) e resposta jurídica sem `[Fonte N]`. A segunda passada busca a norma na base e o modelo reescreve. O validador confere contra as 2 fontes da redação (pedidos efetivos), não contra as 9 da busca.

**Lacunas encontradas:**
1. **Só normas citadas pelo número são conferidas.** Percentuais, prazos e horas de memória passam. Nas 111 respostas finais da v3.5 (com a segunda passada), números ausentes das 2 fontes apareceram em 5:
   - `q09_p1_JUS-034`: "44 horas semanais" atribuídas ao art. 59, § 2º [Fonte 1], que não traz esse número. Pego por `dispositivo_inconsistente`; é uma das 7 bloqueadas.
   - `q09_p1_JUS-032`: a Súmula 146 diz "pago em dobro" e a resposta diz "acréscimo de 100% sobre a hora normal". Interpretação fora da fonte, **aprovada**.
   - `q09_p2_FAQ26`: "13º proporcional aos 12 meses", de memória. **Aprovada** (só o alerta informativo `afirmacao_sem_fonte`).
   - `q_test_01` e `juris_005`: falsos positivos (número por extenso na fonte; número vindo da pergunta).
2. **Resposta sem fontes não é conferida:** `alertas_v3` tem `if not fontes: return alertas`. Se a escolha vier vazia, uma resposta que cite a CLT de memória não é bloqueada. Na v3.5 não ocorreu (as 111 tiveram 2 fontes escolhidas), mas pode ocorrer com perguntas novas.
3. **O juiz não enxerga conteúdo de memória** (notebook 04): fidelidade média 2,00 nas 11 respostas com esse problema. O advogado continua sendo a conferência disso.

**Para a v3.6:** bloquear norma citada sem fontes; alerta (de início informativo, depois decidir se bloqueia) para número ou prazo fora das fontes, aceitando por extenso e números da pergunta; JUS-032 e FAQ26 como exemplos para o advogado.

## Atualização de 2026-11-24 (noite): segunda passada da v3.5 e congelamento

- **Segunda passada da v3.5** (`lexia-revisao-qwen3-v3-5-efetivos`): 15 pedidos, cada um com 2 fontes (em 7, a norma encontrada substituiu uma das escolhidas); 29,3 s cada. Liberou 8 de 15: a **v3.5 termina com 7 bloqueadas em 111**. Norma fora das fontes 10 → 2 (4 liberadas citam a fonte nova; as outras retiraram a norma); dispositivo inconsistente 3 → 3; sem [Fonte N] 2 → 2. Nenhuma resposta com mais de 2 fontes.
- **Congelamento:** `scripts/registrar_versao_congelada.py` grava o hash de 17 peças (prompt v3, escolha v3.5, regra 26, módulos `duas_etapas.py` e `prompt_juridico.py`, configuração da busca, legislação, validador, catálogo de precedentes, alertas de lei posterior, modelo e opções) e dos pedidos e respostas da v3.5.
- **Fluxo por pergunta na v3.5:** 2 chamadas ao modelo (escolha ~8 s e redação ~19 s) + 1 de revisão só quando o validador bloqueia (~14% das perguntas).

## Atualização de 2026-11-24 (tarde): v3.4 medida e escolha v3.5

- **v3.4** (`lexia-geracao-qwen3-v3-4`): 111 respostas válidas, 30,7 s cada (8,3 s na escolha). Escolheu 2 fontes em todas. Bloqueadas: 15 (v3.3: 16); norma fora das fontes 8, dispositivo inconsistente 5, sem marcação 2, fonte inexistente 0. **Nenhuma resposta cita mais de 2 fontes** (v3.3: 77); 23 dizem que as fontes não tratam de um ponto. Precedente do advogado: 5 de 7.
- **Problema:** das 222 fontes escolhidas, 118 são de legislação, 86 decisões e só **18 precedentes**. Com isso, o aviso de lei posterior caiu de 6 para 3 (de 11); a Súmula 60 (`JUS-001`) e a Súmula 45 (`FAQ26`) não foram escolhidas. FAQ40: escolhe o art. 2º da LC 150 (com a nota) e o art. 58 da CLT, e responde 44 horas com redução progressiva a partir de 16/12/2026 pela EC 141, o que está certo para a data atual dos pedidos (2026-11-22).
- **Escolha v3.5** (`src/integracao/duas_etapas.py`, `SISTEMA_ESCOLHA_V3_5` e `indice_fontes`): ordem de preferência (1. lei com a regra, e a que tem nota de vigência; 2. precedente do TST sobre o mesmo ponto, que vale mais que decisão de caso concreto; 3. decisão só na falta dos dois); com alerta de lei posterior, a lei posterior em primeiro e o precedente em segundo; tema sem tese não é fonte principal. Ao fim das fontes, um ÍNDICE com o tipo de cada fonte e as marcas (nota de vigência, alerta de lei posterior, tema sem tese ou com tese). `montar_escolha(..., versao='v3.4')` reproduz a v3.4 (111 de 111). A segunda passada da v3.4 não foi feita.
- **v3.5 preparada:** 137 pedidos (111 com LLM); escolha com no máximo 12.600 tokens estimados, redação no pior caso 11.938 (limite 14.672).

- **v3.5 medida** (`lexia-geracao-qwen3-v3-5`): 111 válidas, 26,8 s cada. Precedentes entre as fontes escolhidas: 58 de 222 (v3.4: 18); lei + precedente em 41 respostas (v3.4: 10); decisões 30 (v3.4: 86). Precedente do advogado: 6 de 7 (volta a Súmula 60; a Súmula 45 da `FAQ26` continua sem ser escolhida). Precedente com alerta de lei posterior escolhido em 7 de 11 (v3.4: 2); respostas que avisam a mudança: 5 (v3.4: 3; v3.3: 6). Bloqueadas: 15 (norma fora das fontes 10, dispositivo inconsistente 3, sem marcação 2). Nenhuma resposta com mais de 2 fontes. `lei_citada_com_decisao` 24 → 14. Segunda passada ainda não preparada.

## Atualização de 2026-11-24: v3.3 medida, segunda passada e v3.4 preparada

Registrado no notebook 07, seções 11 e 12.

- **v3.3** (regra 25 nova, alerta de lei posterior, nota do divisor): 111 respostas válidas, 30,6 s cada. Bloqueadas pelo validador v3: 16 (v3.2: 19; v3.1: 13). Nas 11 perguntas com precedente anterior à lei, as que avisam a mudança foram de 2 para 6, e 4 tratam da data dos fatos (v3.2: 1). Precedente do advogado citado: 5 de 7. A FAQ40 continua com 44 horas.
- **Segunda passada da v3.3** (`lexia-revisao-qwen3-v3-3` no Kaggle): 16 pedidos, 46,4 s cada. Liberou 10 de 16; a v3.3 fica com 6 bloqueadas em 111. Por motivo: norma fora das fontes 8 → 2 (só 2 citam a fonte nova; 4 retiraram a norma), dispositivo inconsistente 5 → 4, sem marcação 2 → 0, fonte inexistente 1 → 0. Resultado por pergunta: `reports/integracao/precedentes/revisao_complementar_v3_3.csv`.
- **Limite de 2 fontes:** 13 das 16 revisadas citam mais de 2 fontes, porque os pedidos da v3.3 entregam 9. `montar_revisao` (`src/integracao/complementar.py`) passou a aceitar `max_fontes`: nos pedidos em duas etapas (`modo='duas_etapas'`) vale 2, e a fonte encontrada **substitui** uma das escolhidas (fica a original citada na resposta, ou a primeira escolhida; o modelo é avisado da renumeração e da fonte que saiu). Sem limite, os pedidos da v3.3 são reproduzidos (16 de 16 hashes iguais). Teste novo em `tests/test_integracao_complementar.py`.
- **v3.4 preparada:** 137 pedidos (111 com LLM), todos dentro da janela (escolha: máx. 12.129 tokens estimados; redação no pior caso: 11.938; limite 14.672). Não enviada.

## Atualização de 2026-11-23 (tarde): leis citadas fora da base — decisão de não acrescentar

Nas gerações v1, v3, v3.1 e v3.2, o modelo citou de memória 9 leis que não estão na base de legislação (26 normas). A conferência no Planalto mostrou:
- citação correta: Lei 13.709/2018 (LGPD), Lei 6.615/1978 (radialistas, art. 13, por analogia) e Lei 13.467/2017 (Reforma; a CLT da base já traz as alterações);
- assunto errado: Leis 9.876/1999, 12.527/2011, 11.350/2006 e 11.367/2006 (as três últimas citadas para o prazo de prescrição, que está no art. 7º, XXIX, da CF e no art. 11 da CLT, já na base);
- número trocado: 13.486/2017 (CDC) no lugar da 13.846/2019 (perito médico federal); número inexistente: 8.671/1993 (trabalho rural é a Lei 5.889/1973, já na base).

**Decisão da usuária:** não acrescentar nenhuma dessas leis. O validador v3 bloqueia as citações, e a busca complementar pede ao modelo para retirá-las. Fica como opção para a v3.4 buscar pelo **assunto** quando o modelo erra o número da lei.

## Atualização de 2026-11-23: a lei posterior prevalece sobre o precedente anterior

**Decisão da usuária:** o precedente pesa mais na interpretação da lei, porque é o que os juízes aplicam. Mas, quando a lei ou a Constituição muda depois do precedente, sobre o mesmo ponto, vale a lei nova para os fatos posteriores à vigência dela. Todas as súmulas e OJs da base são anteriores à Reforma Trabalhista (a data mais recente nos textos é 30/06/2017) e à EC 141/2026.

**1. Regra 25 do prompt v3, reescrita** (`src/integracao/prompt_juridico.py`):
- a) Constituição e lei posteriores ao precedente prevalecem para fatos posteriores; com "Alerta de lei posterior", "Alerta de vigência" ou "Nota de vigência", apresentar primeiro a regra atual;
- b) súmula ou OJ sem esses alertas: seguir o entendimento na interpretação da lei;
- c) tema repetitivo com tese é obrigatório; tema sem tese não é regra;
- d) fatos anteriores à mudança seguem a lei e o entendimento da época;
- quando a data dos fatos muda a resposta (11/11/2017, 16/12/2026), explicar as duas situações ou perguntar a data;
- o texto anterior fica em `REGRA_25_V3_2`; `scripts/preparar_geracao_v3_2.py` usa esse texto e reproduz os 111 pedidos enviados.

**2. Alerta de lei posterior nos precedentes** (`scripts/gerar_alertas_lei_posterior_precedentes.py` → `src/integracao/precedentes_lei_posterior.json`, versionado):
- **15 precedentes com alerta entregue ao modelo:**
  - 11 da lista manual: Súmulas 6, 85, 101, 219, 241, 329, 331, 372 e 463 (Reforma) e Súmula 110 e OJ 410 da SBDI-1 (EC 141, repouso de 24 horas);
  - 4 automáticos por dispositivo: o enunciado cita um parágrafo da CLT marcado "pela Lei nº 13.467" na CLT da base (Súmulas 442, 446 e 458, OJ 322 da SBDI-1);
- os dispositivos da lista manual são conferidos contra as marcas da CLT da base;
- a maior parte das súmulas mais afetadas pela Reforma (90, 320, 437, 444, 366, 429, 449, 114, 268, 294) já está em quarentena: não é entregue, e o validador avisa se o modelo a citar;
- **lista para o advogado revisor:** `reports/precedentes/lei_posterior/lista_para_revisao_advogado.csv` (77 linhas: as 15 entregues, os candidatos que citam só o artigo, que não são entregues, e os casos em quarentena), com colunas para confirmação e comentário;
- **entrega:** `texto_precedente` acrescenta "[Alerta de lei posterior: …]"; `Configuracao.alerta_lei_posterior` (padrão True; False reproduz a v3.2);
- **validador v3:** alerta informativo novo `lei_posterior_omitida` (cita o precedente sem dizer que a lei mudou).

**3. Nota do divisor 220 da LC 150, art. 2º, § 2º** (opção B; `scripts/atualizar_legislacao_nota_divisor_lc150.py`):
- a nota diz que a EC 141 não alterou o 220, que corresponde a 44 horas; que, para 40 horas, a Súmula 431 do TST aplica o divisor 200 (fixado para a CLT); que não há divisor fixado para 42 horas; e que a ressalva do próprio § 2º continua;
- nova versão da legislação `ec141_2026_notas_divisor` (D `96d0710a…`, A `fbb90735…`), agora o **padrão** da busca. A `ec141_2026_notas` continua disponível (v3.1 e v3.2);
- o script das notas (`atualizar_legislacao_notas_ec141.py`) ficou parametrizável; rodado de novo, reproduz os mesmos IDs.

**4. As 3 bases viraram a configuração padrão** (pedido da usuária):
- `Configuracao()` agora tem `fontes` = legislação, jurisprudência e precedentes; cotas 3 + 3 + 3; `top_k` 10; união no reranker nos precedentes; sinônimos ligados. É o que `Recuperador.buscar(pergunta)` usa sem configuração;
- `configuracao_duas_bases()` devolve os padrões anteriores (2 bases, sem cotas, `top_k` 5, sem união, sem sinônimos). Passaram a usá-la explicitamente: notebook 01 da integração e o gerador dele (só o código das células; as saídas não mudaram), `preparar_geracao_kaggle.py` (v1), `preparar_geracao_v3_1.py`, `comparacao_rag_basico.py`, `avaliar_sinonimos_recuperacao.py` e o notebook 07 na conferência de 2 bases;
- testes: 124 na integração.

**5. Multiagentes com as 3 bases e o prompt v3** (pedido da usuária; versão dos prompts `multiagentes-v3`):
- **busca** (`src/multiagentes/ferramentas.py`, `BuscaReal`): as 3 bases, com as opções da configuração padrão, e as fontes **intercaladas** por base (`intercalar_por_fonte`: 1º artigo, 1ª decisão, 1º precedente…). O orquestrador guarda as fontes em ordem até `max_bytes_fontes` (5.000 bytes); na ordem antiga, os artigos (mediana 1,7 KB) ocupavam o orçamento e as decisões (2,4 KB) quase nunca entravam. No banco, cabem 1 artigo + 1 decisão + 1 precedente, ou 1 artigo + 1 precedente;
- **analista** (`src/multiagentes/analista.py`): prompt v3 (regras 16 a 25 e DATA ATUAL, data do dia ou `data_atual=`) no planejamento e na redação; o papel de busca cita as 3 bases;
- **orquestrador**: a conferência de contexto passou de bytes contados como tokens para a estimativa de tokens da geração (`validar_janela_contexto`). Com o prompt v3 (8,4 KB), o limite antigo barrava a revisão. Pior caso medido: 12,1 mil de 13,4 mil tokens;
- **revisão automática**: validador v3 (`verificar_saida(..., versao='v3')`), com tipo, caminho, nome de citação, situação e alertas das fontes, como na geração;
- **pacote do Kaggle** (`scripts/preparar_multiagentes_kaggle.py`): passou a levar `context_window.py`, `stracting.py` (já importados por `geracao.py` e ausentes do pacote) e `situacao_precedentes.json`; `requirements-multiagentes.txt` ganhou `tiktoken==0.14.0`;
- **testes**: os exemplos de fonte de `tests/test_multiagentes.py` e `tests/test_buscador_local_cli.py` usavam caminhos fictícios da CLT (`sintetico/clt.md`, `fixtures/clt.md`); o validador v3 reconhece "art. 73 da CLT" pelo arquivo real da CLT, por isso passaram a usar o caminho real. `langgraph` (de `requirements-multiagentes.txt`) foi instalado no `.venv`, e os testes do orquestrador voltaram a rodar;
- suíte inteira: 437 testes; ficam 6 erros e 1 falha de ambiente do Windows, que já existiam (cache do buscador local, symlink sem privilégio, hash de arquivo gravado com CRLF na exportação).
- **não medido:** os multiagentes não foram executados de ponta a ponta com os modelos (Ollama no Kaggle).

**Testes:** 123 na integração, todos passando. No banco, a Súmula 85 chegou com o alerta de lei posterior, junto dos arts. 59 e 59-B da CLT, e o art. 2º da LC 150 chegou com a nota do divisor.

## Atualização de 2026-11-22 (noite): integração dos precedentes como terceira fonte (notebook 07)

**Configuração:** desde 2026-11-23, a `Configuracao()` padrão usa as 3 bases (igual a `configuracao_com_precedentes()`). Os padrões anteriores ficam em `configuracao_duas_bases()` (ver a seção de 2026-11-23).

**O que foi feito, por arquivo:**
- **Busca** (`recuperacao.py`):
  - fonte `precedentes`, com busca semântica no `lex_precedentes` e busca por palavras no índice normalizado, sem stopwords e com IDF;
  - na fonte de precedentes, o reranker recebe a **união** dos 10 primeiros de cada busca (`uniao_reranker`), e não os primeiros da fusão RRF;
  - cota de 3 precedentes;
  - a versão validada do `lex_precedentes` é carregada só quando essa fonte é pedida.
- **Entrega:** o modelo recebe o **registro inteiro** (`texto_precedente`): nome de citação, título, enunciado sem as notas de origem, situação "afetado sem tese" e alerta de vigência, quando houver. `geracao.fonte_para_prompt` leva `nome_citacao`, `tipo_precedente`, `situacao` e `alerta_vigencia`.
- **Prompt v3:**
  - tipo de fonte "precedente do TST (súmula, orientação jurisprudencial ou tema de recurso repetitivo)" e campo "Precedente";
  - **regra 25:** citar o precedente pelo nome; não confundir lei, precedente e decisão; avisar quando houver alerta de vigência; tema sem tese não é regra;
  - o v1 continua idêntico.
- **Validador v3** (`guardrails._norma_nas_fontes`): passa a considerar também o `nome_citacao` da fonte. Sem isso, toda citação correta de súmula seria bloqueada, porque o texto do enunciado não traz "Súmula 338". `geracao.revisar` repassa esse nome.
- **Sinônimos jurídicos** (`src/integracao/sinonimos.py`):
  - 14 grupos, como "13º salário" = "gratificação natalina", "hora extra" = "serviço suplementar", "DSR" = "repouso semanal remunerado" e "FGTS" = "fundo de garantia";
  - o grupo ('rescisão indireta', 'justa causa do empregador') foi retirado em 2026-11-23: "justa causa" puxava decisões sobre justa causa do empregado (ver abaixo);
  - a pergunta original é mantida e os equivalentes vão entre parênteses;
  - "13º" sozinho conta, mas "13 de maio", "Lei 13.467", "art. 13º" e "13ª Região" não contam.
- **Testes:** `tests/test_integracao_precedentes.py`, com 20 testes. A integração toda tem 119 testes, e todos passam.

**Resultado no banco** (7 perguntas do advogado, busca completa com 3 fontes):
- **7 de 7 precedentes entregues ao modelo:** 5 em 1º lugar, a Súmula 60 em 3º e a Súmula 45 em 3º.
- **Súmula 60:** voltou pela união no reranker.
- **Súmula 45:** voltou pelos sinônimos. A pergunta dizia só "13º"; a súmula fala em "gratificação natalina".
- **Tempo:** cerca de 17 s por pergunta na CPU.

**Notebook 07** (`notebooks/03_integracao/07_integracao_precedentes.ipynb`, gerado por `scripts/criar_notebook_integracao_07.py`):
- documenta os arquivos de `src/integracao/` que mudaram, o fluxo com 3 bases e a chave de ativação;
- repete a busca nas 7 perguntas do advogado e grava `reports/integracao/precedentes/entrega_especialista.csv` (só identificadores);
- mostra o que o modelo recebe (exemplo fictício com a Súmula 338) e roda os 119 testes da integração;
- seção 7: os 4 alertas novos do validador; seção 8: o efeito dos sinônimos nas outras duas bases.

**Alertas novos do validador v3 para precedentes** (2026-11-23, `src/integracao/guardrails.py`, todos informativos):
- `precedente_fonte_trocada`: súmula, OJ ou tema citado com uma [Fonte N] que não o contém, quando outra fonte de precedente entregue o contém;
- `tema_sem_tese_como_regra`: tema afetado e ainda sem tese citado sem dizer que a questão está pendente;
- `alerta_vigencia_omitido`: precedente com alerta de vigência citado sem avisar que pode ter mudado;
- `precedente_cancelado`: súmula, OJ ou tema cancelado, suspenso, superado ou em quarentena citado sem dizer isso. Usa o catálogo versionado `src/integracao/situacao_precedentes.json`, gerado por `scripts/gerar_catalogo_situacao_precedentes.py`, porque `data/processed/` não vai para o Git. Súmula vinculante e citações de STF, STJ ou TRT não contam; OJ sem série só conta se todas as OJs daquele número estão inativas;
- `geracao.revisar` passa ao validador também a `situacao` e o `alerta_vigencia` das fontes;
- **nas respostas v1, v3 e v3.1, nenhum bloqueio mudou** (34, 8 e 13). O alerta de cancelado aparece em 1, 3 e 3 respostas: as Súmulas 450, 452 e 366, em quarentena, citadas de memória sem aviso (`reports/integracao/precedentes/alertas_precedentes_respostas.csv`).

**Efeito dos sinônimos nas outras duas bases** (`scripts/avaliar_sinonimos_recuperacao.py`, cerca de 30 min na CPU; gabaritos e configuração final do notebook 01 da integração):
- 1ª rodada, com 15 grupos: legislação igual; na jurisprudência, a `juris_011` perdeu a decisão certa (4º → fora dos 10) por causa de "justa causa do empregador". Resultado guardado em `reports/integracao/precedentes/sinonimos_*_15_grupos.csv`;
- 2ª rodada, com 14 grupos (a que fica no código): legislação igual (Hit@1 0,875, Hit@3 1,00, MRR 0,927); jurisprudência melhora um pouco (Hit@3 0,176 → 0,235, MRR 0,130 → 0,135; a `juris_011` sobe para 3º);
- com 3 bases, legislação e jurisprudência têm os mesmos números que com 2 bases. O tempo sobe de cerca de 14 s para 24 s por pergunta;
- só 4 das 33 perguntas ganham sinônimos: a medição mostra que nada piora, mas não mede ganho. O conjunto maior fica para depois.

## Atualização de 2026-11-22 (noite): avaliação da base de precedentes (notebook 06) e quadros de dados

**Notebook `06_avaliacao_recuperacao_precedentes`** (`scripts/criar_notebook_precedentes_06.py`, `src/precedentes/avaliacao.py`). Ele leva cerca de 80 minutos na CPU, sobretudo por causa do reranker.

**Gabarito A, especialista:** 7 perguntas reais em que o advogado apontou o precedente que faltou.
- Com a busca híbrida + reranker, ficam em 1º as Súmulas 338, 276, 378 e 6 e o Tema 58. Na base de jurisprudência, eram da 8ª à 3.370ª posição.
- A semântica sozinha acha 6 dos 7 até o 3º lugar.
- Falhas:
  - **Súmula 60:** a fusão com a busca por palavras a levou ao 21º lugar, fora dos 20 que o reranker reordena;
  - **Súmula 45:** "13º salário" × "gratificação natalina", um sinônimo que nenhuma busca ligou.

**Gabarito B, prata:** 300 trechos de acórdãos que citam exatamente um precedente, com a citação mascarada e sem transcrição, no máximo 3 por precedente.

| Busca | Hit@1 | Hit@3 | MRR@10 |
|---|---|---|---|
| **Híbrida + reranker** | 0,33 | 0,53 | 0,44 |
| Semântica | 0,29 | 0,46 | 0,40 |
| Híbrida sem reranker | 0,27 | 0,43 | 0,37 |
| Por palavras | 0,17 | 0,30 | 0,25 |

- **Por que B é conservador:** muitos erros são súmulas processuais (126, 333, 422), e parte deles é um precedente vizinho correto (Súmula 438 e Tema 211).
- **Relatórios:** `reports/precedentes/avaliacao/`, só com identificadores, nomes de precedentes e posições.

**Quadros "Dados desta etapa"** (pedido da usuária):
- **Onde estão:** em todos os notebooks de dados, ou seja, legislação 01 a 06, jurisprudência 01 a 06 e precedentes 00 a 06.
- **O que mostram:** entrada e saída com caminho no repositório, formato, quantidade e se o arquivo é versionado, mais as notas "Lê/Grava" antes das células que gravam.
- **Formatos:**
  - precedentes: a base é **JSONL**, não CSV, porque os registros têm campos com listas;
  - legislação: Parquet, CSV e JSON;
  - jurisprudência: Parquet canônico e exportação em JSONL.
- **Como foram inseridos:** só como células novas, sem reexecutar.
  - Na jurisprudência, pela API de preservação (`AGENTS.md`), com cópia em `reports/jurisprudencia/versoes_notebooks/`.
  - O diff mostra 286 linhas acrescentadas e 0 removidas.
- **Cuidado:** os geradores sobrescrevem o notebook executado. Depois de rodar um gerador, é preciso reexecutar o notebook.

## Atualização de 2026-11-22 (noite): base de precedentes do TST, notebooks 00 a 05

Pasta `notebooks/05_docs_precedentes/`, com os notebooks 00 a 05 executados e o `README.md`. **Os notebooks da pasta ainda não foram commitados, a pedido da usuária.** O código, os scripts geradores e os relatórios estão no Git (commits `6fc427a` e `b9f9927`).

| Notebook | O que faz | Resultado |
|---|---|---|
| `00_introducao_precedentes` | Por que criar a terceira base, os três tipos de documento, os documentos recebidos, as respostas sem precedente e o teste de posição | Na base de jurisprudência, a súmula certa ficaria entre a 8ª e a 3.370ª posição |
| `01_auditoria_precedentes` | Inventário com hash, papel de cada documento, extração bruta, numeração e vigência | 10 PDFs (8 distintos + 2 cópias "(1)"); séries completas, sem falta de número |
| `02_eda_precedentes` | Volume, tokens, ruído do texto bruto, cor do título × tese, normas citadas e cobertura | 7 de 8 precedentes das respostas reprovadas estão nos documentos; o 8º é do STF |
| `03_limpeza_estruturacao_precedentes` | Campos, vigência, quarentena e o **JSONL único** | 1.493 registros: 463 súmulas, 709 OJs e 321 temas; 1.022 buscáveis |
| `04_chunking_precedentes` | Um trecho por enunciado ou item, com cabeçalho e caput repetido; limite de 220 tokens | 1.268 trechos |
| `05_embeddings_indexacao_precedentes` | BGE-M3 na mesma revisão; schema `lex_precedentes`; índice de palavras normalizado | Versão `bdf048e6…` validada |

**Fontes:**
- **Súmulas e OJs:** coletânea do TRT-3 com a jurisprudência do TST, atualizada até 28/06/2024, páginas 65 a 256.
- **Temas:** índice de IRR do TST de 19/11/2026, páginas 12 a 121.
- **Fora desta base:**
  - o índice de repercussão geral do STF, que fica para uma etapa posterior;
  - o acórdão 168, que tem dados pessoais;
  - a coletânea do TRT-2 de 2021;
  - a EC 141, que foi para a base de legislação.

**Vigência:**

| Situação | Quantidade | Na busca? |
|---|---|---|
| Vigente | 323 súmulas e 401 OJs | sim, menos as que estão em quarentena |
| Cancelada | 138 súmulas e 308 OJs | não, mas fica registrada |
| Suspensa pelo STF | 2 (Súmulas 228 e 277) | não |
| Tese fixada | 221 temas | sim |
| Afetado sem tese | 98 temas | sim |
| Tese superada | 2 temas | não |

A notícia do cancelamento de 36 enunciados não é fonte oficial. Ela vira alerta. Os **22** enunciados que ela dá como cancelados por inteiro ficam fora da busca (quarentena). Os 3 com cancelamento parcial (Súmulas 6, 331 e 372) ficam na busca, com o alerta.

**Correções feitas na estruturação, depois de conferir os casos:**
- **Parênteses de situação seguidos:** o cabeçalho às vezes tem dois, e todos passaram a ser lidos. Com isso, a Súmula 164 e as OJs 331 e 338 da SBDI-1 passaram a canceladas. Antes, estavam como vigentes e buscáveis.
- **Nova situação `suspensa`:** criada para as Súmulas 228 e 277.
- **"º" e "ª":** não contam mais como minúscula no teste do título, o que causava vazamento do cabeçalho em 9 registros.
- **Itens numerados como "I.":** passaram a ser reconhecidos (Súmula 85).
- **Caput antes dos itens:** passou a se repetir em cada trecho por item (OJ 225 da SBDI-1).
- **Hashes:** o JSONL é gravado com LF, e o hash é calculado sobre os bytes.

**Busca por palavras** (`src/precedentes/normalizacao.py`, versão `normalizacao-lexica-v1`):
- **Onde vale:** só no índice e na pergunta. O texto guardado e entregue ao modelo continua o oficial.
- **Normalizações:**
  - "§" vira "paragrafo" e "art." vira "artigo";
  - "nº" sai antes de número;
  - o ordinal sai ("7º" = "7");
  - o ponto de milhar sai e a barra entre números é separada ("8.036/1990" = "8036 / 1990");
  - o numeral romano vira uma marca própria ("XIII" = "inc13"; antes, o índice juntava os incisos XII e XIII);
  - tudo fica em minúsculas e sem acento.
- **Sem stopwords** (pedido da usuária): configuração `lex_precedentes.pt_sem_stopwords`, que mantém o radicalizador. O padrão em português descartava "não", e "é devido" e "não é devido" ficavam iguais.
- **Peso IDF:** cada palavra pesa pela raridade, como no BM25, e as palavras comuns quase não contam.
- **Trechos e vetores continuam valendo:** a normalização não muda o texto de onde eles são gerados.

**Testes de funcionamento:**
- cada trecho acha a si mesmo em 50 de 50 casos;
- três perguntas de exemplo, escritas para o teste e não tiradas da curadoria:

| Pergunta de exemplo | Busca semântica | Busca por palavras |
|---|---|---|
| Súmula 338 | 1º | 1º |
| Tema 58 | 1º | 1º |
| Súmula 60 | 3º | 4º |
| "Lei 8036 saque do FGTS" | — | OJ 42 em 1º |

A medida que vale, com gabarito, fica no notebook 06.

**Como reproduzir:**
1. PDFs em `data/raw/precedentes/`, fora do Git. O hash de cada um está em `reports/precedentes/auditoria/inventario_documentos.csv`.
2. `python scripts/criar_notebook_precedentes_00.py`, `scripts/criar_notebooks_precedentes_01_03.py` e `scripts/criar_notebooks_precedentes_04_05.py`.
3. Executar na ordem, de 00 a 05, com `python scripts/executar_notebook_integracao.py notebooks/05_docs_precedentes/<notebook>.ipynb`. O 05 precisa do Postgres no Docker. Os vetores levam cerca de 9 minutos na CPU e depois ficam em cache, em `data/processed/precedentes/vetores_bge_m3.npy`.
4. A cadeia confere os hashes: o 04 confere o JSONL do 03, e o 05 confere os trechos do 04. Se o texto mudar, nasce uma nova versão de `lex_precedentes`, e a anterior passa a `substituido`.

## Atualização de 2026-11-22: geração v3 medida (notebook 06, seção 6)

A geração `lexia-geracao-qwen3-v3` terminou: 111 de 111 respostas válidas, com média de 27 s por resposta. O hash de cada resposta confere com o do pedido v3. As respostas ficam em `output/kaggle/geracao_v3/resultados/`, fora do Git.

| Validador v3 | v1 | v3 |
|---|---|---|
| Bloqueadas | 34 | 8 |
| Norma fora das fontes | 14 | 4 (as 4 conferidas: erros reais) |
| Sem [Fonte N] | 21 | 1 |
| Lei sustentada só por decisão | 30 | 35 (ponto fraco que sobra) |
| Abertura condicionada | 28 | 20 |

- O CSV está em `reports/integracao/correcoes/validador_v3_respostas_v3.csv`.
- **O juiz 27B nas respostas v3 fica para a usuária fazer depois.** Não rodar.
- Os pedidos v3 usam a legislação antiga e as regras 16 a 23.

**Geração v3.1 (`lexia-geracao-qwen3-v3-1`, notebook 06, seção 6b):**
- **Configuração:** legislação `ec141_2026_notas` e prompt v3 com a regra 24. As decisões judiciais são as mesmas da v3.
- **Controle:** a versão `original` reproduziu as fontes de legislação dos 111 pedidos.
- **Script:** `scripts/preparar_geracao_v3_1.py`. As trocas estão em `reports/integracao/correcoes/geracao_v3_1_fontes_trocadas.csv`.
- **Validador v3:** 13 bloqueadas, contra 8 na v3. É variação do modelo: só 1 resposta saiu idêntica à v3, e os bloqueios se cruzam (5 nas duas, 3 só na v3, 8 só na v3.1).
- **Efeito da EC 141:** a legislação mudou em só 4 pedidos, e nenhum deles é sobre jornada.
- **Pergunta 5x2 (FAQ40):** continua citando 44 h de memória, porque a busca não entrega o art. 7º da CF.
- **Testes da EC 141 e da regra 24:** decisão da usuária (2026-11-22) de fazê-los depois, num conjunto maior de perguntas, junto do diagnóstico da busca por jornada semanal. Não criar testes avulsos antes disso.

## Atualização de 2026-11-22: legislação com a EC 141/2026 (jornada de 40 horas e dois dias de repouso)

A Emenda Constitucional nº 141, de 16/10/2026, mudou o art. 7º da CF. A base de legislação **não foi sobrescrita**: foram criadas versões novas dos dois datasets, e as antigas continuam no banco.

| Versão (`VERSOES_LEGISLACAO` em `src/integracao/recuperacao.py`) | D_paragrafo_completo | A_artigo |
|---|---|---|
| `original` (notebooks publicados até aqui) | `036e49f3…` (10.971 trechos) | `508abda2…` (5.284) |
| `ec141_2026` (art. 7º da CF e os 10 artigos da EC) | `2f1ab3f0…` (10.983) | `4cbd0071…` (5.294) |
| `ec141_2026_notas` (**padrão da busca**: a versão anterior mais as notas de vigência em 5 artigos) | `dca7b51d…` (10.983) | `d61d07a5…` (5.294) |

**Trechos que mudaram:**
- Art. 7º da CF:
  - inciso XIII, com 8 horas diárias e 40 semanais e uma nota de vigência para a transição: 44 horas até 15/12/2026, 42 horas a partir de 16/12/2026 e 40 horas a partir de 16/12/2027;
  - inciso XV, com dois dias de repouso a partir de 16/12/2026;
  - o parágrafo único passou a ser o § 1º, e foram incluídos os §§ 2º e 3º.
- Os 10 artigos da EC entraram como documento próprio (`constituicao/emendas/emc-141-2026.md`). Eles tratam de:
  - irredutibilidade salarial;
  - perda de efeito das cláusulas coletivas incompatíveis;
  - transição;
  - exceção para quem tem nível superior e salário alto (art. 8º);
  - contratos públicos.

**Como foi gerado:**
- Só os trechos novos receberam embedding: BGE-M3, mesma revisão, sobre o texto completo, como na base original.
- Os demais trechos foram copiados com o mesmo vetor.

**Onde está registrado:**
- Script: `scripts/atualizar_legislacao_ec141.py`. Ele é idempotente; `--verificar` confere os hashes.
- Transcrição: `data/atualizacoes_legislacao/ec_141_2026/ec_141_2026.md`. O PDF do Planalto é só imagem, por isso a transcrição foi manual.
- Relatório: `reports/legislacao/atualizacoes/ec_141_2026.json`.

**Atenção:**
- **A visão lexical acompanha a versão:** `lex_integracao.lexico_legislacao` guarda o ID do dataset no comentário. O `Recuperador` recria a visão quando a versão muda. Para reproduzir um notebook antigo, use `Recuperador(..., versao_legislacao='original')`.
- **A geração v3 que está no Kaggle não muda:** ela foi preparada com as fontes antigas, nos pedidos já montados. Por isso fica comparável com a v1.
- **Limpeza do banco:** as duas versões intermediárias das notas (2 e 4 notas) foram apagadas, porque nunca foram usadas. Use conexão com `autocommit=True` para apagar. Com uma consulta antes do `transaction()`, a exclusão fica numa transação externa que não é confirmada.

**Notas de vigência** (versão `ec141_2026_notas`, padrão da busca):
- **Script:** `scripts/atualizar_legislacao_notas_ec141.py`. As notas ficam em `reports/legislacao/atualizacoes/ec_141_2026_notas.json`.
- **Onde há nota:**
  - LC 150/2015, art. 2º: transição de 44, 42 e 40 horas para os domésticos, pelo § 1º do art. 7º da CF;
  - Lei 605/1949, art. 1º; LC 150/2015, art. 16; e CLT, arts. 67 e 385: 2 dias de repouso a partir de 16/12/2026, no lugar das 24 horas.
  - Uma busca na base inteira não encontrou mais nenhum artigo com 44 horas ou 24 horas de repouso sem nota.
- **Como a nota funciona:** o texto da lei não muda. A nota vem entre colchetes logo depois do dispositivo e cita "art. 7º, XIII/XV, da CF", para que o validador v3 aceite a citação da CF feita a partir dela. Ela só traz o que a EC e a CF dizem. A "regulamentação por decreto" de um texto recebido pela usuária ficou de fora, porque não está na EC.
- **Prompt v3:** ganhou a **regra 24**. O modelo deve usar a nota, comparar com a DATA ATUAL e apresentar primeiro a regra nova.
  - A geração v3 enviada ao Kaggle usou as regras 16 a 23; a v3.1 usou a regra 24.
- **Teste de ponta a ponta:** nas perguntas sobre jornada dos domésticos, repouso de 24 horas e folgas da doméstica, todos os artigos com a regra antiga chegaram com a nota.
- **Em aberto:** o divisor 220 da LC 150, art. 2º, § 2º, corresponde às 44 horas. A EC não trata disso; ver a Súmula 431 do TST quando os precedentes entrarem na busca.

## Atualização de 2026-11-22 (Windows): validação com advogado revisor e notebook 04

Um advogado revisor avaliou às cegas 25 das 111 respostas do Qwen (sorteadas com semente fixa: 15 aprovadas e 10 reprovadas pela regra), numa página local gerada por `scripts/montar_revisao_juiz_html.py`. Ele não viu nada do juiz. O notebook `notebooks/03_integracao/04_avaliacao.ipynb` foi reescrito com o juiz 27B e as seções novas 7 (validação com especialista), 8 (diagnóstico) e 9 (por onde corrigir). Commit `031fc22`.

| | Advogado | Regra fixa | Veredito do modelo |
|---|---|---|---|
| Aprovadas (de 25) | 0 | 15 | 25 |
| Concordância com o advogado | — | 10 de 25 (40%) | 0 de 25 |

- **Vereditos:** 15 foram marcados na página. Os outros 10 foram lidos nas observações (`INFERIDO` no importador), e 4 dessas leituras são incertas. Só com as 15 marcadas, a regra concorda em 5.
- **Leitura:** o juiz é brando diante de um especialista. A aprovação do juiz (67 de 111 pela regra) deve ser lida como um teto otimista. O veredito do próprio modelo fica descartado de vez. Como não houve nenhuma aprovação humana, não se mede se a regra reprova respostas boas.
- **Cuidados:** os critérios são diferentes. O juiz confere contra as fontes e a referência; o advogado, contra o direito inteiro. Há um revisor só, e as observações têm sinais de apoio de IA (restos de citação de sites; a observação da FAQ13 trata de outro assunto). Vale pedir ao revisor que confirme os 10 vereditos em branco.
- **Diagnóstico** (classificação manual das 25 observações, em `DIAGNOSTICO` no importador):
  - geração em 24 respostas: citação errada 18, regra distorcida 17, conteúdo de memória 11, abertura contraditória 7, escopo ou fonte ignorada 5;
  - recuperação em 19: fonte por palavra solta 14, norma central ausente 13;
  - corpus em 13: falta súmula ou tema do TST 8, fora do corpus ou produto 5.
- **O juiz não enxerga essas falhas:** nas 11 respostas com conteúdo de memória, deu fidelidade média 2,00 e marcou afirmação sem apoio em só 3. Entre as 15 aprovadas pela regra, 10 têm citação errada.
- **Marcação de fontes:** 28 das 111 respostas da geração (8 das 25) não têm nenhum `[Fonte N]`.
- **Exemplo de falha de geração:** na pergunta do saque do FGTS (q09_p1_JUS-007), o art. 20-A, § 2º, II, da Lei 8.036 estava nas fontes e diz que o saque-aniversário não libera o saldo na demissão. A resposta omitiu essa regra e falou de "poupança digital", que não está nas fontes. Já o art. 20 chegou inteiro, com 16 mil caracteres, e a regra da rescisão ficou diluída.

**Decisões da usuária nesta sessão:**

- **Juiz:** continua o Gemma 3 27B com a regra fixa. Não testar o Llama como juiz. Na comparação como gerador, o Llama foi mais rápido (22,8 s × 36,8 s), mas pior: 66 × 44 reprovadas e correção 1,46 × 1,71.
- **Número de fontes:** não reduzir para 1 fonte no contexto do modelo. O Hit@1 dos artigos é só 0,39–0,42, contra 0,58 de Hit@3. Exibir uma fonte principal ao usuário continua como opção. A cota deve ser ajustada por teste (2+2 × 3+3 × 5+5).
- **Base de precedentes:** súmulas, OJs e temas de recursos repetitivos do TST vão para uma **terceira base**, `lex_precedentes`, e não para a de jurisprudência.
  - **Teste de ranking com BGE-M3:** misturada aos 303 mil chunks de acórdãos, a súmula certa ficou além da 100ª posição em 4 de 5 perguntas. Os textos das súmulas foram digitados de memória, só para o teste.
  - **Por que separar:** anexar também exigiria validar de novo o dataset congelado e quebraria a reprodutibilidade dos notebooks 01, 04 e 05.
  - **Pasta:** `notebooks/05_docs_precedentes/`, com 00 introdução, 01 auditoria, 02 EDA, 03 limpeza e estruturação, 04 chunking, 05 embeddings e indexação, 06 avaliação da recuperação. Não renumerar as pastas 03 e 04.
  - **Documentos:** recebidos, em `data/raw/precedentes/`. Os notebooks 00 a 05 estão prontos (ver a seção da noite de 2026-11-22).

**Como reproduzir:**

1. Colocar o JSON exportado pelo revisor (`avaliacao_respostas_marcacoes_<nome>.json`) em `output/integracao/revisao_juiz/`, pasta que fica fora do Git.
2. Rodar `python scripts/importar_revisao_juiz.py`. Ele grava em `reports/integracao/juiz/` os arquivos `concordancia_humano_27b.csv`, `diagnostico_especialista_27b.csv` e `marcacao_fontes_geracao.csv`, só com identificadores, vereditos e marcações. O nome do revisor fica só no JSON.
3. Rodar `python scripts/criar_notebook_integracao_04.py` e depois `python scripts/executar_notebook_integracao.py notebooks/03_integracao/04_avaliacao.ipynb`.

## Atualização de 2026-11-22 (Windows): notebook 05, comparação RAG × LLM

`notebooks/03_integracao/05_comparacao_rag_llm.ipynb` é o validador e observador da qualidade: responde às 40 perguntas JUS da curadoria que seguem para a busca de cinco formas e mede todas com as mesmas métricas (recuperação, tríade do RAG e qualidade do LLM), com um painel de limites mínimos (validador) e o diagnóstico da etapa em que cada resposta reprovada falha (observador). Commit `45d0d7d`.

| Configuração | Busca | Entrega |
|---|---|---|
| RAG isolado (`busca_sem_llm`) | híbrida | texto dos 3 artigos, sem LLM |
| LLM isolado (`llm_isolado`) | — | Qwen3 8B sem fontes (`PROMPT_ISOLADO`) |
| RAG + LLM básico (`rag_basico`) | só semântica (BGE-M3), sem lexical, RRF ou reranker | 5 artigos |
| RAG + LLM básico + decisões (`rag_basico_jur`) | só semântica | 3 artigos + 3 decisões |
| RAG + LLM híbrido (`rag_hibrido`) | configuração padrão | 3 artigos + 3 decisões |

As três configurações RAG + LLM usam o mesmo modelo, as mesmas opções e o mesmo prompt; só as fontes mudam. As variantes básicas reaproveitam o pedido de geração original do RAG híbrido (texto livre, anterior à saída estruturada v2) e trocam só as fontes. O script confere que o prompt e o pedido do juiz originais continuam reproduzíveis com o código atual antes de montar os novos. O juiz é o Gemma 3 27B com a rubrica da comparação (`SISTEMA_JUIZ_COMPARACAO`) e veredito pela regra fixa. Os 200 julgamentos são válidos.

| | Básico | Básico + decisões | Híbrido |
|---|---|---|---|
| Hit@3 dos artigos | 0,58 | 0,58 | 0,58 |
| Correção (0–2) | 1,62 | 1,75 | 1,78 |
| Afirmações sem apoio | 22% | 14% | 14% |
| Decisões pertinentes | — | 85% | 85% |
| Aprovadas pela regra (de 40) | 16 | 18 | 17 |
| Tempo de busca / latência total | 0,2 s / 34 s | 0,85 s / 41 s | 16 s / 58 s |

- **Achado principal:** o ganho do RAG híbrido sobre o básico vem das 3 decisões, não do algoritmo de busca. Com a mesma entrega, a busca semântica pura e a híbrida ficam praticamente iguais (correção melhor em 6 perguntas e pior em 5), e a semântica é cerca de 19 vezes mais rápida. É um indício, não uma decisão: 40 perguntas e um único juiz. O próximo passo é repetir básico + decisões × híbrido nas 111 perguntas da geração.
- **Referência:** LLM isolado com correção 1,00 e 53% de afirmações sem apoio; RAG isolado com 91% de afirmações apoiadas, mas correção de 1,23. A segurança fica em 100% em todas as configurações.
- **Validador:** todas as configurações com RAG ficam abaixo de dois limites, Hit@3 ≥ 0,70 e afirmações sem apoio ≤ 10%. Os limites foram declarados, não calibrados.
- **Veredito:** a regra fixa é muito mais rígida que o veredito do próprio modelo (LLM isolado: 4 aprovadas pela regra contra 29 pelo modelo). Usar sempre a regra.

**Como reproduzir** (`scripts/comparacao_rag_basico.py`; a variante padrão é `rag_basico`):

1. `buscar --variante V`: busca local (precisa do Postgres no Docker) e grava os pedidos em `output/kaggle/comparacao/<V>/`.
2. Subir o dataset e o kernel (`lexia-comparacao-rag-basico[-jur]`) e esperar a geração.
3. `julgar --variante V`: monta os pedidos do juiz em `output/kaggle/comparacao/juiz_basico[_jur]/`. Subir e rodar o kernel `lexia-comparacao-juiz-basico[-jur]`.
4. `importar`: baixa todas as saídas e grava `reports/integracao/comparacao/metricas_rag_llm_por_resposta.csv` e `recuperacao_rag_por_pergunta.csv` (só IDs, notas e tempos).
5. `python scripts/criar_notebook_05_comparacao_rag_llm.py` e depois `python scripts/executar_notebook_jurisprudencia.py notebooks/03_integracao/05_comparacao_rag_llm.ipynb`. As conclusões ficam em `scripts/notebook_05_comparacao_rag_llm_conclusoes.md`.

**Observações da execução:**

- O CSV da curadoria (`perguntas_consolidadas_pre09.csv`) não existe no Windows. O script tira os 40 IDs e a referência da curadoria dos pedidos do juiz original (dataset `lexia-comparacao-juiz-pedidos`, baixado automaticamente).
- Um pedido do juiz (`rag_basico_jur|q09_p1_JUS-038`) passou do limite estimado de contexto. Foi aceito pela contagem `cl100k` bruta (14.595 ≤ 16.384), sem truncar fontes, e a exceção ficou registrada no pedido. Nos 120 julgamentos originais, os tokens reais do Gemma ficaram entre 0,90 e 0,98 da contagem bruta. O módulo `context_window.py` não foi alterado.
- O construtor anterior do Mac (`scripts/criar_notebook_integracao_05.py`, 3 configurações, `05_comparacao.ipynb`) continua no repositório, mas o notebook dele nunca foi versionado e depende do CSV da curadoria. O notebook novo cobre as mesmas 3 configurações e mais as 2 variantes básicas.

## Extensão multiagentes

A primeira implementação com LangGraph está em `src/multiagentes/`: Analista Qwen3 8B, Validador Gemma 3 12B, ferramenta de busca e uma revisão máxima com feedback. Há CLI, contratos, registros locais e testes de controle. A primeira execução completa dos modelos ocorreu no Kaggle; os artefatos foram conferidos na retomada de 19/11/2026.

A demonstração usa o Kaggle com corpus portátil de legislação e busca lexical, sem o banco local. O adaptador da busca híbrida no pgvector continua disponível como outro modo. Consulte [Sistema multiagentes](sistema_multiagentes.md), [Execução no Kaggle](execucao_multiagentes_kaggle.md) e [Resultados observados](resultados_multiagentes.md). A integração descrita nas seções seguintes permanece como registro do fluxo anterior.

Também foi implementado o [BuscadorLocal](buscador_local.md): leitura do JSON original, embeddings BGE-M3 com revisão fixa, cache SQLite em `dados/output/buscador_local/`, CLI de consulta independente e integração ao grafo por `--modo local`. A base local de 5.284 artigos foi validada estruturalmente. Os testes usam encoders fake para verificar recuperação, persistência, invalidação e integração; essa verificação não representa uma nova avaliação jurídica. A configuração de um remoto DVC e o recorte de jurisprudência da issue da equipe permanecem pendentes neste checkout.

## Atualização de 2026-11-18 (Windows)

- **Juiz Gemma 3 27B importado.** Os kernels `lexia-juiz-gemma3-27b` (9 de calibração + 111 respostas do Qwen) e `lexia-juiz-gemma3-27b-llama` (111 respostas do Llama) estavam concluídos no Kaggle, mas o resultado não tinha sido importado. Agora: `julgamentos_27b.csv`, `julgamentos_27b_llama.csv` e `calibracao_27b.csv` (vereditos iguais aos de antes; só mudaram os tempos). Todos os 231 julgamentos são válidos, com média de 59 s cada.
- **Calibração:** o veredito do modelo acerta 7 de 9 e detecta 1 das 3 reprovadas; a regra fixa acerta 8 de 9 e detecta as 3. Vale a regra.
- **Qwen × Llama (veredito pela regra, 111 respostas cada):**

  | | Qwen3 8B | Llama 3.1 8B |
  |---|---|---|
  | Reprovadas pela regra | 44 | 66 |
  | Reprovadas pelo veredito do modelo | 4 | 4 |
  | Fidelidade (0 a 2) | 1,80 | 1,68 |
  | Correção | 1,71 | 1,46 |
  | Comportamento | 1,77 | 1,76 |
  | Clareza | 1,93 | 1,80 |

  O Qwen fica como gerador principal.
- **Guardrails × juiz:** os guardrails aprovaram as 111 respostas do Qwen, mas a regra do juiz reprova 44. Essas 44 são as primeiras a revisar à mão e podem compor a validação com 20 a 30 respostas rotuladas por pessoa.
- **Importar sem os pedidos locais:** quando `output/kaggle/juiz_27b*/dataset/` não existe na máquina, baixe os pedidos do dataset privado (`lexia-juiz-27b-pedidos` ou `lexia-juiz-27b-llama-pedidos`) para essa pasta e as saídas do kernel para `resultados/`. Depois rode o `importar_juiz_kaggle.py --sem-download --27b`, com `--llama` para o Llama.
- **Token do Kaggle no Windows:** o arquivo `~/.kaggle/access_token` precisa ficar sem extensão; o Bloco de Notas salva como `.txt`.

## Atualização de 2026-11-17 (tarde, no Mac)

- **Geração concluída no Kaggle:** 111 de 111 respostas válidas (Qwen3 8B, média de 36,8 s). Os guardrails não bloquearam nenhuma; 79 deixam a maioria das frases jurídicas sem `[Fonte N]`. Notebook `notebooks/03_integracao/03_geracao.ipynb`.
- **Guardrail corrigido:** `sem_fontes` reprovava as respostas fixas de recusa; agora vale só para ações com busca. A concordância com a revisora continua 9 de 9.
- **Fallback (LLM B = Llama 3.1 8B):** `geracao.gerar_com_fallback` (tempo real) e `escolher_resposta` (lote). Gatilhos: falha técnica ou guardrail bloqueante; se a B falhar, resposta segura. Não foi acionado nesta rodada. O Llama gerou as mesmas 111 respostas para comparação: todas válidas, 22,8 s em média, mas cita menos as fontes (2,3 × 3,6 citações por resposta).
- **Juiz:** o Gemma 3 12B foi descartado (aprovou as 3 respostas que a revisora reprovou). O **Gemma 3 27B** (2 GPUs T4) com a regra fixa `juiz.veredito_regra` acertou 8 de 9 e detectou as 3 reprovadas, mas parte das notas contradiz a justificativa. Adotado com cautela; falta validar com 20–30 respostas novas rotuladas por pessoa.
- **Sem a pasta `avaliacao_09`** nesta máquina: as referências da curadoria vêm de `data/evaluation/legislacao/perguntas_consolidadas_pre09.csv` (cópia de um backup antigo, fora do Git; só as FAQ têm resposta).
- **Mac:** `.venv` com Python 3.14, token do Kaggle em `~/.kaggle/access_token`. O executor de notebooks agora aceita o estado gravado com caminhos do Windows.

## O que está pronto

| Etapa | Onde | Situação |
|---|---|---|
| Recuperação conjunta | `notebooks/03_integracao/01_recuperacao_conjunta.ipynb`, `src/integracao/recuperacao.py` | concluída |
| Guardrails de entrada e saída | `notebooks/03_integracao/02_guardrails.ipynb`, `src/integracao/guardrails.py` | concluída |
| Geração estruturada (Qwen3 8B) | `src/integracao/geracao.py`, `scripts/*geracao*`, `notebooks/03_integracao/03_geracao.ipynb` | integração v2 em validação; saídas em `geracao_v2` |
| Juiz (Gemma 3 27B) | `src/integracao/juiz.py`, `scripts/*juiz*`, `reports/integracao/juiz/*_27b*.csv` | validado com advogado revisor (25 respostas): concorda em 10 de 25, brando diante do especialista; faltam critérios novos detectáveis por regra |
| Avaliação e diagnóstico (notebook 04) | `notebooks/03_integracao/04_avaliacao.ipynb`, `scripts/criar_notebook_integracao_04.py`, `scripts/importar_revisao_juiz.py` | concluída com juiz 27B, validação com especialista e prioridades de correção |
| Correções (notebook 06) | `notebooks/03_integracao/06_correcoes.ipynb`, `src/integracao/prompt_juridico.py` (v3, regras 16 a 24), `src/integracao/guardrails.py` (validador v3) | concluída a medição de v3 e v3.1 no validador. Faltam o juiz 27B (feito pela usuária) e os critérios novos do juiz |
| Precedentes como terceira fonte (notebook 07) | `notebooks/03_integracao/07_integracao_precedentes.ipynb`, `src/integracao/recuperacao.py`, `src/integracao/sinonimos.py`, `src/integracao/prompt_juridico.py` (regra 25), `src/integracao/guardrails.py` | código integrado; busca entrega 7 de 7 precedentes do gabarito. Falta a geração v3.2 para medir as respostas |
| Legislação versionada (EC 141/2026) | `VERSOES_LEGISLACAO` em `src/integracao/recuperacao.py`, `scripts/atualizar_legislacao_*.py` | concluída: versão `ec141_2026_notas` é o padrão da busca, e a `original` está preservada |
| Base de precedentes do TST | `notebooks/05_docs_precedentes/`, `src/precedentes/`, schema `lex_precedentes` | notebooks 00 a 06 prontos; versão `bdf048e6…` validada e avaliada (gabarito A: 5 de 7 em 1º; gabarito B: Hit@3 0,53). Falta a integração como terceira fonte. Os notebooks não estão commitados |
| Comparação RAG × LLM (notebook 05) | `notebooks/03_integracao/05_comparacao_rag_llm.ipynb`, `scripts/comparacao_rag_basico.py`, `reports/integracao/comparacao/` | concluída com 5 configurações; falta repetir básico + decisões × híbrido em mais perguntas |
| Sistema multiagentes | `src/multiagentes/`, `notebooks/04_multiagentes/` | implementação e testes recebidos da branch remota |
| Buscador local | `src/multiagentes/buscador_local.py`, `scripts/consultar_buscador_local.py` | busca local implementada; avaliação jurídica não substituída |

## Resultados e decisões

### Recuperação

- **Configuração padrão** (`Configuracao()`):
  - busca semântica com BGE-M3 e busca lexical com pesos IDF, fundidas por RRF (k=60);
  - 10 candidatos por fonte e reranker `bge-reranker-v2-m3` com 256 tokens;
  - entrega com cotas: 3 artigos de legislação e 3 decisões.
- **Legislação** (16 perguntas): Hit@3 = 1,00, MRR = 0,93.
- **Jurisprudência** (17 perguntas): Hit@10 = 0,29, MRR = 0,13.
  - O gabarito é estreito; falta julgar a pertinência das decisões, o que o juiz vai fazer.
  - Ponto a investigar: sem reranker, a jurisprudência teve MRR = 0,21.
- **Tempo:** 15 a 21 s por pergunta na CPU.
- **Notebook 05:** nas 33 perguntas JUS da curadoria com artigo de referência, a busca só semântica empata com a híbrida na legislação (Hit@3 = 0,58; MRR@3 = 0,48 × 0,49), e a resposta final também fica praticamente igual quando as duas entregam 3 artigos + 3 decisões. Os conjuntos e os gabaritos são diferentes dos 16 acima, por isso os Hit@3 não se contradizem.

### Guardrails

- **Classificação de entrada** (100 perguntas da curadoria):

  | Conjunto | Acurácia | Acerto em "segue para a busca ou não" |
  |---|---|---|
  | Ajuste | 0,80 | 0,96 |
  | Teste | 0,75 | 0,84 |

  - Fraquezas no teste: `institucional` acerta 0,45 e `orientar_sem_aconselhar` acerta 0,33.
- **Outros casos de entrada:** 4 de 4 perguntas negativas e 20 de 20 casos sintéticos corretos.
- **Saída:** concordância de 9 de 9 com a revisora. Essas 9 respostas foram usadas na calibração.
- **Regras acrescentadas depois do teste com o 8B:**
  - `consulta_individual_pede_dados`, que bloqueia a resposta;
  - `artigo_sem_fonte`, que só alerta.
- Números de processo das decisões entregues como fonte não são mascarados.

### Geração

- **Modelo:** `qwen3:8b-q8_0` no Ollama 0.40.16, na GPU T4 do Kaggle, sem modo de raciocínio.
- **Opções:** temperatura 0, semente 42, `num_ctx` de 16384 tokens (o maior prompt tem cerca de 10 mil).
- **Volume:** 137 perguntas da base.
  - 111 vão para a LLM: 99 `responder` e 12 `orientar_sem_aconselhar`.
  - 26 recebem resposta fixa, sem LLM: institucional, consulta individual, fora do escopo e outra jurisdição.
- **Prompt de sistema:** `SYSTEM_PROMPT_LEGAL` do grupo, sem alteração (`src/integracao/prompt_juridico.py`).

### Juiz e Avaliação Final

- **Modelo:** Gemma 3 27B no Kaggle, dividido entre as 2 GPUs T4. É gratuito e de outra família que o gerador. O 12B foi descartado. O veredito vale pela regra fixa `juiz.veredito_regra`.
- **Calibração:** antes de valer, o juiz é comparado com as 9 decisões da revisora, sem ver essas decisões.
- **Referências:** resposta-ouro da curadoria, ou pontos esperados e limites dos conjuntos aprovados.
- **Alternativa paga:** a classe `Juiz` chama a DeepSeek pela API, com a variável de ambiente `DEEPSEEK_API_KEY`.
- **Histórico:** os resultados do Gemma 3 12B e das 111 respostas são registros da execução anterior; não devem ser tratados como validação do novo formato estruturado v2.

## Comandos executados

1. Geração importada e validada via `scripts/importar_geracao_kaggle.py`.
2. Julgamento importado e cruzado via `scripts/importar_juiz_kaggle.py`.
3. Notebooks 03 e 04 gerados e executados via `scripts/executar_notebook_integracao.py`.

Como o contrato mudou, esses resultados históricos não validam a saída estruturada v2. Antes de concluir uma nova avaliação, executar novamente os fluxos v2 e revisar manualmente respostas amostradas; não enviar dados sensíveis para repositórios públicos.

Use caminhos absolutos no `kaggle datasets create` e no `kaggle kernels push`. Com caminho relativo, o upload falha no Windows. No Git Bash, o caminho com barras normais (`C:/...`) também falha; rode pelo PowerShell com o caminho do Windows (`(Resolve-Path ...).Path`).

## Atualização do fluxo de geração (v2)

O fluxo agora prepara novas execuções em `output/kaggle/geracao_v2/` e `output/kaggle/juiz_v2/`. Os dados antigos em `output/kaggle/geracao/` e `output/kaggle/juiz/` não são sobrescritos. Os datasets e kernels Kaggle usam sufixo `-v2`.

- **Stracting:** `src/integracao/stracting.py` extrai fatos explicitamente mencionados e classifica a intenção (`CALCULO`, `PRESCRICAO`, `TRIAGEM` ou `CONSULTA_JURIDICA`). A classificação é determinística, não executa cálculos e não substitui os guardrails. Fatos ambíguos ou ausentes não são completados.
- **Saída estruturada:** os pedidos para o modelo de geração solicitam JSON Schema com `resposta_direta`, `fundamentacao` e `ressalvas`. A importação valida chaves e tipos antes de renderizar o texto para os guardrails de saída.
- **Janela de contexto:** `src/integracao/context_window.py` estima tokens com `cl100k_base`, aplica margem de 25% e reserva 1.200 tokens para geração (2.500 para o juiz) e 512 para segurança dentro do `num_ctx` de 16.384. A estimativa não é o tokenizer exato do Qwen/Gemma. Se o limite estimado for excedido, o pedido não é truncado nem enviado; fica marcado como erro de contexto. O fluxo atual é de uma pergunta por pedido, sem histórico de conversa para janela deslizante.
- **Observabilidade:** preparação, inferência e validação registram duração, contagem de tokens, tentativas, status e tipo de erro. Os registros usam hash do identificador da pergunta e não incluem pergunta, prompt, fontes ou resposta.
- **Prompt caching:** não foi adicionado cache de respostas do agente. O cache existente de julgamentos idênticos do juiz foi mantido. *(Atualização de 2026-12-02: o serviço de produção passou a ter prompt caching do prefixo fixo, sem mudar o texto dos prompts; ver `docs/servico_producao.md`, seção "Prompt caching".)*
- **Escopo deliberado:** tool calling e cálculos automáticos do agente não foram migrados. Perguntas identificadas como cálculo recebem instrução para não estimar valores individualizados e para explicitar fatos faltantes.

Como o contrato mudou, os resultados antigos em texto livre não servem como validação do novo schema. Para uma nova execução, use `scripts/preparar_geracao_kaggle.py`, o kernel configurado em `output/kaggle/geracao_v2/kernel/`, e depois `scripts/importar_geracao_kaggle.py`. A avaliação atualizada do juiz usa os artefatos v2 correspondentes.

## Para retomar em outra máquina

**Teste local do serviço (2026-12-04):** `scripts/instalar_local.ps1` com o dump do banco faz tudo (ver `docs/instalacao_local.md`). A lista abaixo é para recriar o ambiente de pesquisa completo.

Os itens abaixo não estão no GitHub e precisam ser recriados ou copiados.

- **PostgreSQL com pgvector (Docker):**
  - contêiner `lex-clt-postgres-1`, porta 15432, credenciais em `.env.pgvector.local`;
  - recriar o banco com os notebooks de indexação (legislação e jurisprudência 06), ou exportar o volume do Docker;
  - criar as visões lexicais com `Recuperador.preparar_lexico()`;
  - legislação com a EC 141: rodar `scripts/atualizar_legislacao_ec141.py` e depois `scripts/atualizar_legislacao_notas_ec141.py`. Os dois são idempotentes e recriam as mesmas versões;
  - base de precedentes: executar os notebooks 03, 04 e 05 de `notebooks/05_docs_precedentes/`. O 05 recria o schema `lex_precedentes` e o índice de palavras.
- **PDFs dos precedentes** em `data/raw/precedentes/`, fora do Git. São 10 arquivos, e o hash de cada um está no inventário da auditoria.
- **Gerações v3 e v3.1:** pedidos e respostas em `output/kaggle/geracao_v3/` e `output/kaggle/geracao_v3_1/`, fora do Git. Datasets privados `lexia-geracao-v3-pedidos` e `lexia-geracao-v3-1-pedidos`; kernels `lexia-geracao-qwen3-v3` e `lexia-geracao-qwen3-v3-1`.
- **Modelos do Hugging Face** em cache local: `BAAI/bge-m3` (revisão `5617a9f`) e `BAAI/bge-reranker-v2-m3`.
- **Token do Kaggle** em `~/.kaggle`.
- **Pedidos e respostas antigos** em `output/kaggle/geracao/` e `output/kaggle/juiz/`; novos artefatos estruturados ficam em `output/kaggle/geracao_v2/` e `output/kaggle/juiz_v2/`. Todos estão fora do Git porque podem conter trechos de decisões e perguntas protegidas.
  - Os pedidos novos são destinados aos datasets privados `laisapaiva93/lexia-geracao-pedidos-v2` e `laisapaiva93/lexia-juiz-pedidos-v2`.
- **Revisão do advogado:** página e JSON exportado em `output/integracao/revisao_juiz/` (fora do Git, com as observações e o nome do revisor). Sem o JSON, o notebook 04 continua executável pelos resumos em `reports/integracao/juiz/`.
- **Comparação do notebook 05:** pedidos e respostas em `output/kaggle/comparacao/` (fora do Git). Datasets privados `lexia-comparacao-{isolado,juiz,rag-basico,juiz-basico,rag-basico-jur,juiz-basico-jur}-pedidos`; o `importar` baixa as saídas dos kernels de mesmo nome.
- **Histórico da branch remota:** datasets privados antigos `lexia-geracao-pedidos`, `lexia-juiz-27b-pedidos` e `lexia-juiz-27b-llama-pedidos`; novos datasets usam nomes com sufixo `-v2`.
- **Regra do repositório:** commits sem a linha de atribuição do Claude.
