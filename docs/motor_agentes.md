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
