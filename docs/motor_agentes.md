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
| Pesquisa | `src/agentes/pesquisa.py`, `expansao.py` | Expansão leigo → termos da lei (regras da equipe, só na 1ª busca); busca do `Recuperador` daqui (legislação EC 141, decisões, precedentes do TST; cotas 3/3/3; reranker); reformulação por LLM na nova busca |
| Análise | `src/agentes/analise.py`, `prompts/agentes/analise_v3.md` | De 3 a 7 frases em JSON, cada uma ligada ao trecho que a sustenta. Prompt `analise/v2` da equipe com a regra 14 (no máximo 2 trechos diferentes), a regra 15 (prazo, valor e percentual vêm da lei ou da súmula, não de decisão) e a regra 8 refeita (nomear o tribunal da própria fonte). Cada decisão chega marcada como "aplica a lei da época do caso" |
| Comunicação | `src/agentes/comunicacao.py`, `prompts/agentes/comunicacao_v3.md` | Adapta as frases a leigo ou advogado (`LEXIA_PUBLICO`), com o glossário da Curadoria; frase perdida volta à versão da Análise. A explicação de um termo fica só na primeira frase em que ele aparece (`explicar_uma_vez` tira as repetidas) |
| Validação | `src/agentes/validacao.py` | Ver abaixo |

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
