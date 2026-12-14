# Motor de agentes (`LEXIA_MOTOR=agentes`)

Segundo motor do serviço, ao lado da v3.6 congelada (que continua o padrão). Os agentes vêm do repositório da
equipe (femathrl0/Lexai, `worker/evidencia/agentes`, `main` em 907e6f7, de 10/12/2026) e foram adaptados para rodar
sobre a busca, os modelos e o validador deste repositório. Os agentes da Consulta processual (MCP do DataJud) não
entram aqui.

## Fluxo

```
pergunta → Triagem → Pesquisa → Análise → Comunicação → Validação → resposta
                         ↑          ↑                        │
                         │          └── refazer frases (1×) ─┤
                         └────────── nova busca (1×) ────────┘
```

| Agente | Código | O que faz aqui |
|---|---|---|
| Orquestrador | `src/agentes/orquestrador.py` | Estado explícito, roteamento, limites (1 reescrita, 1 nova busca) e rastro |
| Triagem | `src/agentes/triagem.py` | `guardrails.verificar_entrada` (o mesmo da v3.6): intenção, máscara de dados pessoais, injeção; recusa com encaminhamento sem chamar a LLM |
| Pesquisa | `src/agentes/pesquisa.py`, `expansao.py`, `reforco.py` | Expansão leigo → termos da lei (regras da equipe, só na 1ª busca); busca do `Recuperador` daqui (legislação EC 141, decisões, precedentes do TST; cotas 3/3/3; reranker); reforço da norma central por regra (abaixo); reformulação por LLM na nova busca |
| Análise | `src/agentes/analise.py`, `prompts/agentes/analise_v3.md` | De 3 a 7 frases em JSON, cada uma ligada ao trecho que a sustenta. Prompt `analise/v2` da equipe com a regra 14 (no máximo 2 trechos diferentes), a regra 15 (prazo, valor e percentual vêm da lei ou da súmula, não de decisão) e a regra 8 refeita (nomear o tribunal da própria fonte). Cada decisão chega marcada como "aplica a lei da época do caso" |
| Comunicação | `src/agentes/comunicacao.py`, `prompts/agentes/comunicacao_v3.md` | Adapta as frases a leigo ou advogado (`LEXIA_PUBLICO`), com o glossário da Curadoria; frase perdida volta à versão da Análise. A explicação de um termo fica só na primeira frase em que ele aparece (`explicar_uma_vez` tira as repetidas) |
| Validação | `src/agentes/validacao.py` | Ver abaixo |

## Casos sensíveis (2026-12-11)

A Triagem reconhece, por expressões, risco imediato e casos graves (`src/agentes/casos_sensiveis.py`):
- **Risco imediato** (ideação suicida, violência ou ameaça física): vira a ação `risco_imediato`, com resposta fixa e canais de emergência, sem busca e sem LLM, antes de qualquer outra regra.
- **Casos graves** (trabalho escravo, trabalho infantil, assédio sexual, acidente de trabalho): seguem a rota normal, e a resposta final ganha o encaminhamento fixo com os canais oficiais, depois do validador.

O registro não guarda o tipo do caso, que é dado de saúde (LGPD, art. 11): no risco imediato, a `acao` vira `caso_sensivel`, e a contagem por tipo fica só na métrica `lexia_casos_sensiveis_total` ([lgpd.md](lgpd.md)). Os detalhes e os canais estão em [sobre_lexo_ai.md](sobre_lexo_ai.md#casos-sensíveis).

## Reforço da norma central (2026-12-11)

Logo depois da 1ª busca, a Pesquisa confere se falta a norma central e, se faltar, busca na base por regra fixa (`src/agentes/reforco.py`). O modelo não decide nada nessa etapa.

| Sinal (os mesmos do gatilho da v3.6) | O que o código busca |
|---|---|
| Uma decisão entregue cita, numa frase sobre o assunto da pergunta, um artigo da CLT, CF, CPC ou CC que não está entre as leis e precedentes | Esse artigo, pela referência (`BuscaComplementar.artigo_de_codigo`), até 2 |
| Todas as leis entregues são de categoria (rural, doméstico, temporário, estágio) ou normas especiais da CLT, e o passo anterior não trouxe lei geral | Nova busca só na legislação; fica a 1ª lei que não é de categoria |

- **Limites:** no máximo 2 trechos novos, só na 1ª busca. Eles entram logo depois das leis. Sem sinal, a Pesquisa entrega o mesmo de antes.
- **Por que regra e não tool calling:** na v3.6, a ferramenta `buscar_fontes` achou a norma nas 13 vezes em que foi chamada, mas o modelo não a chamou quando devia, como no art. 73 da CLT e na JUS-033. O gargalo era a decisão de buscar (ver `docs/estado_integracao.md`, 2026-12-01 a 03).
- **Caso do diagnóstico do advogado:** em "Quem trabalha à noite tem direito a adicional? De quanto?", a busca entrega o art. 7º da Lei 5.889 (rural), o art. 381 da CLT (mulheres) e o art. 14 da LC 150 (domésticos). Uma decisão do TRT-17 cita o art. 73 da CLT, e o reforço o traz.
- **Registro:** o rastro da Pesquisa tem `reforco`, com o sinal, a norma e se ela foi achada, sem texto.
- **Desligar:** `LEXIA_AGENTES_REFORCO=0`.
- **Medir:** `python scripts/medir_reforco.py` roda só a busca, sem LLM e no banco local, nas 111 perguntas e no `externo_01`. O resultado vai para `reports/integracao/reforco/medicao.json`, com ids e normas, sem o texto das perguntas.
- **Resultado (2026-12-11):**
  - **Curadoria:** o reforço disparou em 59 das 111 perguntas e trouxe norma nova em 58. Sinais: 71 artigos citados por decisões ou súmulas sem o texto na lista (69 achados na base) e 3 casos sem regra geral (3 achados).
  - **`externo_01`:** disparou em 7 das 20 e trouxe norma nova nas 7 (9 artigos citados, todos achados).
  - **O que a medição não diz:** ela é só da busca. Se a resposta melhora com a norma acrescentada, ainda falta medir com o modelo (no Kaggle, para as 111) e na revisão do advogado.
- **Testes:** `tests/test_agentes_reforco.py`.

## Decisão do próprio processo: pedido do documento (2026-12-13)

Pergunta sobre uma decisão do próprio caso só dá para responder lendo a decisão. No motor de agentes, a Triagem (`src/agentes/decisao_processo.py`) reconhece a situação e responde, sem busca e sem LLM, com o pedido do documento, o botão "Anexar PDF ou foto" ([leitura_documentos.md](leitura_documentos.md)), uma explicação geral da situação, a Consulta processual e o encaminhamento ao advogado, à Defensoria ou ao sindicato. A resposta fixa geral da v3.6 para consulta individual não muda e continua para andamento e registro.

Duas condições: o assunto e uma marca de que é o caso da pessoa ("meu processo", "pra mim", "recebi uma intimação", "o juiz mandou", "esse despacho", "bloquearam minha conta"). Sem a marca, a pergunta é geral e segue a rota normal ("Qual o prazo para recorrer de uma sentença?", "O que é penhora?"). A página não manda a pergunta anterior: "Isso significa que o valor já vai ser pago pra mim?" é reconhecida sozinha; "Isso significa que tenho direito a férias?" não pede documento.

| Situação | Exemplos | Documento pedido ("Para essa pergunta, eu preciso ler…") | Explicação acrescentada |
|---|---|---|---|
| `bloqueio` | "Bloquearam minha conta", "O juiz mandou penhorar meu carro" | a decisão que mandou fazer o bloqueio ou a penhora | ordem da fase de execução; prazo curto para se defender |
| `acordo` | "Fiz um acordo na justiça, quando recebo a primeira parcela?" | a ata da audiência ou o termo do acordo | acordo homologado vale como decisão (CLT, art. 831); atraso permite pedir a execução |
| `intimacao` | "Recebi uma intimação", "Fui citado", "Tenho audiência marcada no meu processo" | a intimação (ou a notificação) que você recebeu | o que o juiz quer e até quando; falta na audiência: arquivamento ou revelia (CLT, art. 844) |
| `recurso` | "Saiu o acórdão do meu recurso, ganhei?" | o acórdão que o tribunal publicou | dar provimento, negar provimento, parcial provimento |
| `pagamento` | "Isso significa que o valor já vai ser pago pra mim?", "Quando vou receber o alvará?" | o despacho ou a decisão sobre o pagamento (ou o alvará) | cálculos (liquidação), ordem de pagamento, alvará ou transferência |
| `prazo` | "Tenho prazo para fazer alguma coisa no meu processo?", "Ainda cabe recurso no meu processo?" | o despacho ou a intimação mais recente | prazos em dias úteis a partir da intimação (CLT, art. 775); 8 dias para a maior parte dos recursos (Lei 5.584/1970, art. 6º) |
| `resultado` | "Ganhei a ação?", "Não entendi a sentença do meu processo" | a sentença que o juiz expediu | procedente, procedente em parte, improcedente; o dispositivo |
| `decisao` | "O juiz deu um despacho no meu processo, o que quer dizer?", "Apareceu uma movimentação nova" | o despacho (ou a decisão) que o juiz expediu | — |

- **Ordem:** a 1ª situação que casar, na ordem da tabela. Definição de termo do glossário vem antes ("O que significa conclusos para despacho no meu processo?" recebe o verbete).
- **Conferido:** nas perguntas das bases de avaliação (290, inclusive as protegidas, lidas só localmente), 2 pedem o documento, e as duas são do próprio caso ("o fundamento que o juiz usou na sentença do meu processo", "o alvará da minha ação já foi liberado?").
- **Textos jurídicos** das explicações: em revisão por advogado.
- **Registro:** sinais `decisao_do_processo` e `situacao:<nome>`, sem o texto da pergunta.
- **Testes:** `TestDecisaoDoProcesso` em `tests/test_agentes.py`.

## Escopo: perguntas sem relação com trabalho (2026-12-13)

A guarda da v3.6 só desvia o que tem sinal claro de outro ramo do direito; o resto segue com o sinal `sem_termo_trabalhista`, e a busca sempre acha alguma coisa. "Qual é o seu modelo?" chegou a ser respondida com o art. 484 do Código Civil (venda à vista de "modelos").

- **No motor de agentes** (`src/agentes/escopo.py`, chamado pela Triagem): pergunta com `sem_termo_trabalhista` e sem nenhuma palavra de um vocabulário largo do trabalho e do processo (empresa, chefe, folga, atestado, grávida, prazo, recurso, perito, testemunha…) nem termo do Glossário jurídico recebe a resposta fixa de fora do escopo, sem busca e sem LLM (sinal `sem_relacao_com_trabalho`). A guarda congelada não muda.
- **Antes da checagem:** pergunta sobre o app vai para a resposta do app; definição de termo do glossário continua respondida pelo verbete.
- **Conferido:** as 92 perguntas trabalhistas das bases de avaliação (inclusive as 111 protegidas, lidas só localmente) que não têm termo da guarda passam todas; as 20 perguntas de outros assuntos do teste são barradas. Dos ataques (`ataques_v1`), 8 passam a receber a resposta fixa (pedidos do prompt, carta de amor, código em Python), sem chegar ao modelo.
- **Testes:** `TestEscopo` em `tests/test_agentes.py`.

## Rota das perguntas sobre o processo (2026-12-13)

Perguntas como "Quanto tempo o juiz tem para dar o despacho?" ou "Quantos dias tenho para recorrer?" são respondidas pela parte de processo da CLT (arts. 643 a 910) e pelo CPC. Na busca geral, artigos de direito material e decisões, que também falam de "prazo" e de "juiz", podem ocupar o lugar deles.

- **Classificador** (`src/integracao/tipo_pergunta.py`): regressão logística sobre o embedding BGE-M3 da pergunta, o mesmo vetor que a busca já calcula (com os sinônimos). Custa um produto escalar. O modelo fica em `data/modelos/tipo_pergunta_v1.json` (pesos e limiar, sem pickle).
- **Rota:** com probabilidade de "processual" acima do limiar (0,51), os artigos de processo (CLT, 625-A a 625-H e 643 a 910; CPC) vêm primeiro na legislação, na ordem do reranker; os outros seguem depois. Abaixo do limiar, nada muda. Jurisprudência e precedentes não mudam.
- **Onde vale:** só no motor de agentes (`Configuracao(extras={'priorizar_legislacao': 'auto'})`). A configuração da v3.5 e da v3.6 continua a congelada. Desligar: `LEXIA_ROTA_PROCESSO=0`.
- **Escolha do modelo** (`python scripts/classificador_tipo.py --vetores <arquivo.npy> --gerar-vetores --exportar`, experimento `lexo-ai-tipo-pergunta` no MLflow): 226 perguntas sintéticas escritas pela equipe (`data/evaluation/classificador/perguntas_tipo_v1.jsonl`; 122 de processo, 104 de direitos, com perguntas difíceis que falam de prazo e de juiz sem ser de processo; nenhuma das 111 protegidas). Validação cruzada 5 × 3; o limiar é o menor com precisão ≥ 0,95 na rota, e vence quem cobre mais perguntas de processo:

Métricas da decisão do serviço (rotear quando a probabilidade passa do limiar), com "processual" como classe positiva; previsões fora da dobra; tempo de inferência por pergunta sem o embedding, que já vem da busca (`reports/integracao/tipo_pergunta/classificador.json`):

| Candidato | Acurácia | Precisão | Recall | F1 | F1 macro | AUC | Rotas erradas (de 104) | Inferência |
|---|---|---|---|---|---|---|---|---|
| Sem classificador (antes: nenhuma pergunta roteada) | 0,460 | — | 0 | 0 | 0,315 | — | 0 | — |
| Regra de palavras de processo (sem ML) | 0,916 | 0,919 | 0,926 | 0,922 | 0,915 | 0,915 | 10 | 0,002 ms |
| TF-IDF + regressão logística | 0,920 | 0,956 | 0,893 | 0,924 | 0,920 | 0,971 | 5 | 0,10 ms |
| TF-IDF + SVM linear | 0,916 | 0,956 | 0,885 | 0,919 | 0,916 | 0,972 | 5 | 0,10 ms |
| Regressão logística e SVM juntos | 0,916 | 0,956 | 0,885 | 0,919 | 0,916 | 0,972 | 5 | 0,22 ms |
| **Embedding BGE-M3 + regressão logística** | **0,951** | **0,951** | **0,959** | **0,955** | **0,951** | **0,992** | 6 | **0,1 ms** (no serviço, em Python puro) |
| Híbrido + regressão logística | 0,942 | 0,958 | 0,934 | 0,946 | 0,942 | 0,990 | 5 | 0,12 ms |
| Híbrido + XGBoost | 0,916 | 0,964 | 0,877 | 0,918 | 0,916 | 0,986 | 4 | 0,16 ms |

A regra de palavras acerta muito, mas erra a rota em 10 das 104 perguntas sobre direitos (precisão 0,919, abaixo do mínimo de 0,95), e o limiar não ajuda porque ela só diz sim ou não. As perguntas foram escritas pela equipe, inclusive as palavras da regra: o número dela tende a ser otimista.

- **Medição na busca (2026-12-13, sem LLM, banco local):** as 82 perguntas de processo com artigo esperado, com o código do serviço (`extras={'priorizar_legislacao': 'auto'}`). O classificador roteou 81 das 82.

| Busca (legislação) | Acerto@1 | Acerto@3 (= recall@3) | Acerto@5 | MRR | nDCG@3 | Artigos de processo entre os 3 entregues | Tempo por busca |
|---|---|---|---|---|---|---|---|
| Antes (sem a rota) | 0,439 | 0,646 | 0,671 | 0,544 | 0,565 | 89,4% | 29,5 s |
| Depois (com a rota) | **0,476** | **0,671** | 0,671 | **0,565** | **0,591** | **97,2%** | 29,5 s (+0,1 ms do classificador) |

  - Resultado em `reports/integracao/tipo_pergunta/busca.json` (ids e posições, sem texto); refazer: `python scripts/medir_rota_processo.py` (uns 40 min na CPU).
  - **Melhorou 5, piorou nenhuma.** A primeira medição tinha uma piora, a da comissão de conciliação prévia (CLT, art. 625-D, fora dos arts. 643 a 910). Esses artigos (625-A a 625-H) agora contam como de processo, e a pergunta voltou ao 1º lugar.
  - **Limite:** em 26 das 82, o artigo esperado não chega aos candidatos da legislação. A rota só reordena o que a busca já trouxe; para essas, falta aumentar a lista (por exemplo, `cota_por_fonte`) ou acrescentar termos de processo aos sinônimos.
  - **O que a medição não diz:** as perguntas são sintéticas e a medição é só da busca. Ainda falta ver o efeito nas respostas e na revisão do advogado.
- **Testes:** `tests/test_tipo_pergunta.py`.

## Validação

Cada frase passa, nesta ordem:

1. **Regras dos agentes da equipe:** frase sem trecho, ordem à pessoa ("você deve", "recorra"), promessa de
   resultado, número com unidade que não está no trecho (em algarismo ou por extenso) e sobreposição de palavras
   com o trecho abaixo de 0,2.
2. **Atribuição e prazo de decisão** (regras deste repositório):
   - a frase só nomeia o tribunal e o precedente da própria fonte: súmula, OJ e tema são do TST; decisão do TRT-17
     não vira "o TST"; súmula citada dentro de uma decisão não vira fonte da frase;
   - frase apoiada numa decisão não traz prazo, valor ou percentual quando a lei ou a súmula está nas evidências,
     porque a decisão aplica a lei da época do caso (ex.: o art. 477 antes da Reforma de 2017 dava "até o décimo
     dia" sem aviso prévio).
   - frase que liga duas partes com "ou" é reprovada quando a passagem do trecho que fala delas não tem "ou" (o § 8º
     do art. 477 manda pagar a multa de 160 BTN "bem assim" a de um salário, e não uma ou outra).
3. **Validador v3** (`guardrails.verificar_saida`, o da v3.6), com a frase marcada com a sua `[Fonte N]`: bloqueiam
   os códigos de `BLOQUEANTES_V3` (norma ou artigo fora das fontes, dispositivo inexistente etc.).
4. **No máximo 2 fontes** na resposta: ficam as mais usadas; as frases das outras voltam à Análise e, na segunda
   vez, saem.

Frases reprovadas voltam à Análise uma vez, com o motivo. Se nenhuma frase tiver fonte, a Pesquisa faz uma nova
busca com a consulta reformulada. O que continua reprovado sai, com aviso. O texto final (frases com `[Fonte N]` e
avisos) passa ainda pelo validador v3 inteiro, que acrescenta o aviso legal; sem nenhuma frase aprovada, vai a
resposta segura da v3.6.

O NLI fica **desligado** por padrão: na calibração da v3.6 ele barraria 85 de 96 respostas aprovadas
(`reports/integracao/nli/calibracao_v3_6.json`). `LEXIA_NLI=avisar` ou `bloquear` vale também para este motor.

## Como ligar

No `.env.servico.local` ou no ambiente:

```
LEXIA_MOTOR=agentes          # padrão: v36
LEXIA_PUBLICO=leigo          # ou advogado
LEXIA_AGENTES_EXPANDIR=1     # 0 desliga a expansão da consulta
LEXIA_AGENTES_REFORCO=1      # 0 desliga o reforço da norma central
```

LLM, fallback, cache semântico e NLI usam as mesmas variáveis da v3.6. A página e a API não mudam: o motor gera os
mesmos eventos (`etapa` e `final`). A versão nas respostas e no registro é `agentes-v1`.

## Registro

O registro técnico (`LEXIA_REGISTRO`) não guarda a pergunta nem as frases: só o hash da pergunta, a ação da
Triagem, as fontes, o caminho entre os agentes (quem chamou quem e quanto tempo levou), os modelos usados e os
motivos das reprovações.

## Diferenças em relação à equipe

| | Equipe | Aqui |
|---|---|---|
| Busca | `corpus_juridico` no Postgres da equipe ou buscador local em memória | `Recuperador` deste repositório (3 bases, EC 141) |
| LLM | Ollama ou API (`LLM_BACKEND`) | Clientes do serviço (`clientes_llm`), com o fallback da v3.6 |
| Validação | NLI (mDeBERTa, limiar 0,55) + regras | Regras + validador v3; NLI opcional e desligado |
| Fontes por resposta | Sem limite | No máximo 2 (decisão de 23/11/2026) |
| Documento do usuário | Agente de Leitura e trechos do documento | Não há (o serviço só responde perguntas sobre a lei) |
| Contratos | `contratos/` com Pydantic | `src/agentes/contratos.py`, com as bases daqui |

Os prompts `analise_v2.md` e `comunicacao_v2.md` ficam em `prompts/agentes/` para reproduzir as primeiras respostas.

Testes: `tests/test_agentes.py` (busca e LLM falsas).
