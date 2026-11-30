# Diagnóstico da recuperação de jurisprudência (2026-11-18)

Ponto de partida: com o gabarito de 17 perguntas (`data/evaluation/jurisprudencia/perguntas_suporte.jsonl`), a
configuração padrão tem Hit@10 = 0,29 e MRR = 0,13; sem o reranker, o MRR sobe para 0,21.

Script: `scripts/diagnosticar_recuperacao_jurisprudencia.py`. Tabelas: `profundidade.csv`, `reranker.csv`,
`reranker_resumo.csv`, `so_inicio_do_acordao.csv`.

## O que foi descartado

- **Índice aproximado:** não há índice vetorial; a busca semântica é exata sobre os 303.257 trechos.
- **Gabarito fora do índice:** as 17 decisões estão indexadas e o trecho de suporte anotado está contido num
  trecho indexado em todas.
- **Ementa ausente:** nos acórdãos do TST a ementa está no início do inteiro teor (trecho de ordem 0). Buscar só
  nos trechos iniciais piorou (Hit@10 0,12), porque o suporte anotado fica no corpo da decisão.

## O que foi encontrado

1. **O gabarito mede pouco.** Cada pergunta tem uma única decisão relevante entre 20.000, mas as perguntas são
   genéricas ("salário atrasado dá rescisão indireta?"). Em 13 das 17, há mais de 10 trechos mais parecidos com a
   pergunta do que o melhor trecho da decisão do gabarito. Lidos à mão, os primeiros resultados de duas perguntas
   que "erraram" (juris_005, juris_022) tratam do mesmo tema. O juiz Gemma 3 27B, nas 111 respostas geradas,
   considerou pertinentes 91% das decisões entregues que avaliou (222 de 243; ainda sem validação humana).

2. **A decisão do gabarito está funda no ranking** (posição da decisão, contando decisões distintas):

   | Busca | Recall@10 | @50 | @100 | @300 | @1000 |
   |---|---|---|---|---|---|
   | Semântica | 0,29 | 0,41 | 0,53 | 0,59 | 0,71 |
   | Lexical (IDF) | 0,29 | 0,29 | 0,35 | 0,65 | 0,65 |
   | RRF | 0,29 | 0,35 | 0,47 | 0,71 | 0,82 |

   Ampliar o corte de candidatos (cota de 10) não resolve: de 10 para 50 candidatos, só uma pergunta a mais entra.

3. **O reranker piora em relação ao gabarito, e piora mais com mais candidatos.** Ele só reordena; o Hit@10 com
   10 candidatos é o mesmo do RRF.

   | Candidatos | Sem reranker (MRR) | Reranker 256 tokens | Reranker 512 tokens | Tempo (256 / 512) |
   |---|---|---|---|---|
   | 10 | 0,211 | 0,125 | 0,116 | 7 s / 15 s |
   | 30 | 0,211 | 0,088 | 0,097 | 21 s / 46 s |
   | 50 | 0,211 | 0,074 | 0,088 | 37 s / 77 s |

   Os trechos têm 500 tokens (97% passam de 240): com 256, o reranker lê só a primeira metade. Ler 512 quase não
   muda o resultado. Ressalva: a comparação depende de só 5 perguntas em que a decisão do gabarito entra entre os
   candidatos; o reranker pode estar trocando o gabarito por outras decisões igualmente pertinentes.

4. **Os trechos misturam partes do acórdão.** O chunking é de janela fixa (500 tokens, sobreposição de 100), sem
   respeitar relatório, depoimentos, fundamentação e dispositivo. Vários primeiros resultados são transcrições de
   depoimento ou detalhes do caso, com nomes de testemunhas; um deles trata do tema mas conclui o contrário
   (terceirização não comprovada).

## Recomendações

1. **Trocar a métrica antes de ajustar o sistema.** Avaliar a pertinência por agrupamento (pooling): juntar as
   5 primeiras decisões de cada configuração (RRF, RRF + reranker, semântica), julgar a pertinência de cada par
   pergunta–decisão com o juiz 27B no Kaggle e numa amostra revisada por pessoa, e medir precisão@3 e nDCG@5. Sem
   isso, nenhuma escolha de configuração da jurisprudência é defensável com 17 perguntas de gabarito único.
2. **Reranker na jurisprudência:** a evidência atual (fraca) é contra; ele custa 7 s por pergunta. Decidir com a
   métrica do item 1. A legislação continua com reranker (Hit@3 = 1,00).
3. **Chunking por seção do acórdão** (ementa, fundamentação, dispositivo) e descarte ou rebaixamento de trechos
   de depoimento: mudança maior, exige reindexar; avaliar depois do item 1.
4. **Privacidade:** os trechos entregues ao gerador trazem nomes de testemunhas e partes; só o CPF é mascarado.
