# Agente de Consulta Processual

Criado em 2026-12-03. Recebe a pergunta da pessoa sobre o próprio processo, consulta o DataJud (CNJ) pelo [servidor MCP do repositório](datajud_mcp.md) e entrega ao agente que escreve a resposta um objeto com os dados selecionados e o registro da consulta.

**Situação:** desde 2026-12-03, a página do LexIA tem um campo **Consulta processual**, separado do campo de perguntas. O fluxo de perguntas (v3.6 congelada) não consulta processos. Perguntas sobre "meu processo" continuam com a resposta fixa de consulta individual, que agora indica esse campo.

## Regras (guardrails)

Decisão da usuária (2026-12-03), em `src/integracao/guardrails.py` (`REGRAS_CONSULTA_PROCESSUAL` e `verificar_consulta_processual`). O agente e o campo aplicam essas regras antes de qualquer chamada ao DataJud:

1. Só consulta com o número completo: os 20 dígitos do padrão CNJ e o dígito verificador correto. Um número incompleto ou digitado errado não passa.
2. Sem o número completo, pede o número e não chama o DataJud.
3. Não existe busca por nome, por parte ou por pedaço do número.
4. Só processos da Justiça do Trabalho (2026-12-09): o segmento J do número tem de ser 5 (TST e TRT1 a TRT24). Um número de outro ramo (Justiça Estadual, Federal, Eleitoral, Militar, STF, STJ) é recusado sem chamar o DataJud.

Processo com sigilo (2026-12-09): se o DataJud devolve o processo com nível de sigilo maior que zero, em qualquer grau, nenhum dado dele é mostrado nem explicado. A pessoa recebe só a orientação de falar com o advogado ou consultar o tribunal (ora_do_alcance, motivo processo_sigiloso).

Os motivos de recusa são `numero_ausente`, `numero_invalido` (incompleto, pedaço do número ou dígito errado), `varios_numeros` e `busca_nao_permitida` (pedido por nome, CPF, CNPJ, OAB, parte ou empresa).

## Etapas

| Etapa | Como é feita |
|---|---|
| Entender o pedido | Regras em Python identificam `ultima_movimentacao`, `listar_movimentacoes` (com a quantidade pedida, padrão 10, no máximo 50) ou `dados_processo` (classe, assuntos, órgão julgador, tribunal, grau, datas, sistema, formato, sigilo). Só quando as regras não decidem, o LLM do projeto classifica, com saída em JSON (`classificador_llm`). Pedidos que o DataJud não atende (partes, advogados, valores, texto de decisões, previsões) não geram consulta. |
| Preparar a consulta | Aplica as regras acima (`verificar_consulta_processual`). Se o pedido não passar, devolve um esclarecimento sem consultar. Depois deduz o tribunal pelo segmento J.TR do número. |
| Chamar o MCP | Chama a ferramenta `buscar_processo` do servidor `datajud` (subprocesso stdio) e registra fonte, filtros, status, erro e duração. |
| Selecionar a evidência | Junta as movimentações de todos os registros devolvidos (o DataJud tem um por grau) e as ordena pela data. Na última movimentação, fica a de maior data, e as empatadas vão à parte. |
| Entregar | O `status` distingue os casos descritos na tabela abaixo. |

| `status` | Quando |
|---|---|
| `dados_encontrados` | A consulta trouxe o que foi pedido |
| `dados_insuficientes` | O processo existe, mas falta o dado pedido (sem movimentações com data, campo vazio) |
| `sem_resultados` | A ferramenta respondeu, sem registro para o número |
| `falha_ferramenta` | Servidor MCP ou DataJud falhou. O registro guarda `motivo_falha`: `limite` (HTTP 429 depois das novas tentativas; a tela pede para esperar cerca de 1 minuto), `chave` (HTTP 401/403) ou `indisponivel` (demais falhas). Fora do limite, a tela mostra a mensagem geral de falha |
| `esclarecimento` | Falta o número, o número não confere, há mais de um número ou o pedido não está claro |
| `fora_do_alcance` | O DataJud não tem o dado, o número não é da Justiça do Trabalho (`fora_da_justica_do_trabalho`) ou o processo tem sigilo (`processo_sigiloso`) |

## Objeto entregue ao agente de resposta

Campos: `versao`, `status`, `intencao`, `processo`, `evidencia`, `orientacao` (motivo e mensagem, nos esclarecimentos e fora do alcance), `limitacoes` e `registro`. Exemplo real (2026-12-03), resumido:

```json
{
  "status": "dados_encontrados",
  "intencao": {"tipo": "ultima_movimentacao", "origem": "regras"},
  "processo": {"numero": "0606576-20.2026.6.26.0000", "tribunal": "tre-sp"},
  "evidencia": {
    "movimentacao": {"nome": "Baixa Definitiva", "data_exibicao": "28/09/2026", "grau": "G2"},
    "empatadas": [{"nome": "Definitivo", "data_exibicao": "28/09/2026"}],
    "movimentacoes_consideradas": 26
  },
  "registro": {
    "fonte": {"nome": "DataJud — API Pública do CNJ", "via": "MCP", "servidor": "datajud", "ferramenta": "buscar_processo"},
    "filtros": {"numero": "0606576-20.2026.6.26.0000", "tribunal": "tre-sp", "max_movimentos": 200},
    "status_chamada": "sucesso", "duracao_ms": 15362, "registros_retornados": 1, "movimentacoes_retornadas": 26,
    "selecao": "Movimentação de data mais recente entre as retornadas, depois de juntar os registros de todos os graus e ordenar pela data. Outras 1 têm a mesma data e hora."
  }
}
```

**Datas:** ficam como o tribunal as registrou, sem conversão de fuso. O DataJud marca muitas com `Z`, mas vários tribunais gravam o horário local.

**Log:** `registro_para_log(objeto)` tira a evidência e troca o número do processo pelo hash SHA-256 dos dígitos.

## Agente de resposta

Fica em `src/consulta_processual/resposta.py`, com `responder(pergunta, objeto, cliente)`:

- **Esclarecimento, fora do alcance, falha e sem resultados:** texto fixo, sem LLM. Sem resultados, a resposta é a escolhida pela usuária em 2026-12-03: *"Não encontrei esse processo na base pública. Ele pode estar em segredo de justiça. Procure o seu advogado para informações do andamento processual."* Ela não afirma a causa, porque o DataJud não informa por que o processo falta. O objeto guarda, em `limitacoes`, as outras causas possíveis (processo recente, dados ainda não enviados ao CNJ).
- **Dados encontrados ou insuficientes:** o LLM do projeto (`clientes_llm`) redige a partir do objeto, e `conferir` verifica o texto.
  - Toda data e todo número de processo do texto precisam estar no objeto.
  - Na última movimentação, o nome e a data selecionados precisam aparecer.
  - O texto não pode ter `[Fonte N]` nem previsão de resultado.
  - Se o texto falhar na conferência, ou sem cliente, vale o modelo fixo. Para a última movimentação, ele dá: *A movimentação mais recente disponível na consulta foi “Juntada de petição”, em 25/11/2026. Consultei o DataJud pelo número do processo e selecionei a movimentação de data mais recente entre as retornadas.*
- **Nota final:** toda resposta com dados termina com uma nota. Ela diz que o DataJud pode estar atrasado em relação ao tribunal e que, para entender o efeito de uma movimentação, a pessoa deve falar com o advogado, a Defensoria ou o sindicato.

## Como rodar

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-mcp-datajud.txt
$env:DATAJUD_API_KEY = "<chave pública do DataJud>"
.\.venv\Scripts\python.exe scripts\consultar_processo.py --sem-llm --responder --pergunta "Qual foi a última movimentação do processo 0606576-20.2026.6.26.0000?"
```

Sem `--sem-llm`, a CLI usa o LLM configurado pelas mesmas variáveis do serviço (`LEXIA_LLM`, `LEXIA_LLM_URL` etc.), com o modelo de `LEXIA_CONSULTA_MODELO`, tanto para classificar pedidos ambíguos quanto para redigir. A saída mostra o objeto e, com `--responder`, o texto e a origem dele (`llm` ou `modelo_fixo`).

## Arquivos

- `src/consulta_processual/agente.py`: o agente de consulta (regras, número, seleção, objeto e log).
- `src/consulta_processual/ponte_mcp.py`: `ChamadorMCP`, que chama uma ferramenta do servidor MCP (stdio ou em processo) e converte falhas em `ErroFerramenta`.
- `src/consulta_processual/resposta.py`: o agente de resposta (prompt, conferência e modelo fixo).
- `src/consulta_processual/servico.py`: o campo Consulta processual (número e tipo de pedido → agente → texto; grava o registro sem o número).
- `scripts/consultar_processo.py`: a CLI.
- `src/integracao/api.py`: rota `POST /api/consultar_processo` e `consulta_processual` em `/saude`.
- `src/integracao/web/index.html`: o campo na página, com as três regras à vista.
- `tests/test_consulta_processual.py`: testes sem rede (regras, agente, resposta, campo e rota). Os da ponte usam o servidor MCP real em processo, com um cliente DataJud falso.

## Verificação (2026-12-03)

- **Testes:** os 30 testes novos e os 15 do DataJud passam.
- **Ponta a ponta:** a CLI subiu o servidor MCP por stdio e consultou o processo real do TRE-SP acima.
  - **Primeira tentativa:** a API respondeu HTTP 429 depois das novas tentativas, e o resultado foi `falha_ferramenta` com o erro no registro.
  - **Segunda tentativa:** `dados_encontrados`, com 26 movimentações e um empate na data mais recente.
- **LLM real (2026-12-03):** testado com o `qwen3:8b` no Ollama local (`LEXIA_CONSULTA_MODELO=qwen3:8b`). A resposta passou na conferência (6 a 15 s). Com a regra de limitações sempre no prompt, o modelo acrescentava "Não há limitações relevantes"; agora a regra só entra quando há limitações. O modelo das perguntas (v3.6 congelada, `qwen3:8b-q8_0`) não muda: a consulta processual tem a variável própria `LEXIA_CONSULTA_MODELO`.

## Campo Consulta processual na página

- **Na página:** a pessoa informa o número e escolhe entre última movimentação, últimas 10 movimentações ou dados do processo. A página já recusa um número sem 20 dígitos, e o servidor aplica as três regras.
- **Rota:** `POST /api/consultar_processo` com `{"numero", "tipo"}` devolve `{"status", "texto", "origem"}`. Ela divide o limite por hora e o limite de pedidos simultâneos com as perguntas.
- **Como ligar:** `scripts/servir_lexia.py` liga o campo quando `DATAJUD_API_KEY` está definida. Sem a chave, o campo aparece como indisponível.
- **Texto da resposta:** por padrão, vem do modelo fixo. Com `LEXIA_CONSULTA_LLM=1`, um LLM redige e o texto passa pela conferência. O modelo vem de `LEXIA_CONSULTA_MODELO` (nesta máquina, `qwen3:8b`), só para a consulta processual; sem ela, usa o modelo principal. O modelo das perguntas não muda.
- **Registro:** vai para `logs/consulta_processual.jsonl` (ou `LEXIA_REGISTRO_CONSULTA`), sem a evidência e com o número do processo só como hash.
- **Resposta fixa de consulta individual:** foi atualizada em `src/integracao/geracao.py` e indica o campo. As respostas fixas não fazem parte dos hashes da v3.6 congelada. O texto novo passa no validador de saída (v1 e v3) sem os alertas de consulta individual.

## Agente de Explicação Processual

Criado em 2026-12-03, em `src/consulta_processual/explicacao.py`. Ele entra depois que a pessoa clica em Consultar e o Agente de Consulta traz as movimentações do DataJud pelo MCP. Ajuda a pessoa a entender o que aconteceu no processo e o que dá para concluir a partir dos dados. A explicação aparece na própria tela de resultado.

### Fluxo

1. **Validação:** o backend confere o número com as regras dos guardrails.
2. **Consulta:** o Agente de Consulta chama o DataJud pelo MCP e organiza as movimentações. Ele as ordena pela data e dá um identificador a cada uma (`M1` é a mais antiga).
3. **Encaminhamento:** o backend (`servico.py`) entrega ao Agente de Explicação o histórico, com as datas e os nomes originais.
4. **Tela:** mostra o texto curto, a explicação e os dados originais.
5. **Falha ou consulta vazia:** a tela recebe só o status e a mensagem, sem explicação.

### O que ele faz

| Tarefa | Como |
|---|---|
| Explicar a última movimentação | Mostra a data, o nome original (com os complementos) e o significado em linguagem simples. |
| Resumir o histórico | Monta uma linha do tempo só com os acontecimentos relevantes, quando constam do retorno: distribuição, audiências, sentença, acordo, recurso, remessa, julgamento do recurso, trânsito em julgado, execução, alvará, arquivamento e baixa. Juntadas, conclusões, despachos e publicações ficam só no histórico. |
| Relacionar movimentações | "Audiência designada" seguida de "redesignada" vira uma alteração no agendamento. A nova data só aparece se constar dos complementos; senão, a explicação diz que ela não consta. Também relaciona audiência realizada, cancelada ou não realizada, sentença seguida de recurso, recurso seguido de remessa e arquivamento seguido de desarquivamento. |
| Indicar o que dá para concluir | Uma sentença registrada permite dizer que houve sentença. O resultado só aparece quando o próprio nome do registro o indica (ex.: "Procedência em Parte"). Os fundamentos exigem ler a decisão. Há também uma lista fixa do que os dados não mostram. |
| Vincular aos registros | Cada afirmação traz `refs` com os identificadores das movimentações que a sustentam. Na tela, cada marca [M…] leva à linha do histórico original e a destaca. |

### Como o conteúdo é decidido

- **Catálogo:** o `CATALOGO` liga o nome da movimentação a uma categoria e ao significado em linguagem simples. Os complementos só contam nas audiências, onde trazem a situação (designada, redesignada…). Em outros casos, como "Conclusão (para julgamento)", eles mudariam o sentido.
- **Nome fora do catálogo:** a movimentação aparece como o tribunal registrou, com a nota de que não há explicação cadastrada.
- **Datas:** a data de "Audiência designada" é o dia em que a audiência foi marcada, não o dia da audiência. A explicação diz isso e escreve "marcada no registro de dd/mm/aaaa".
- **Atenção:** "Conclusão" não quer dizer que o processo terminou, e a explicação deixa isso claro.
- **LLM (opcional):** com `LEXIA_CONSULTA_LLM=1`, o LLM só reescreve o resumo, a partir das afirmações já prontas. O texto passa por `conferir_resumo`:
  - toda frase precisa trazer referências existentes;
  - as datas precisam estar nos dados;
  - palavras de resultado (procedente, ganhou, R$…) só valem se estiverem nos dados;
  - previsões são recusadas.
  
  Se o texto falhar, vale o resumo das regras.

### O que a tela recebe

`POST /api/consultar_processo` devolve `status`, `texto`, `processo`, `explicacao` (`resumo`, `ultima`, `linha_do_tempo`, `relacoes`, `permitem_concluir`, `nao_permitem_concluir`), `movimentacoes` (os dados originais com `id`), `limitacoes` e `consulta` (fonte, via MCP, data). O registro gravado tem só a origem do resumo e contagens, sem o histórico nem o número do processo.

### Verificação (2026-12-03)

- **Testes:** `tests/test_explicacao_processual.py` tem 16 testes, que cobrem o catálogo, as cinco tarefas e as recusas do resumo do LLM.
- **Tela:** foi aberta no Edge em modo headless com o backend real e um histórico de exemplo. A captura mostrou o resumo, a linha do tempo, as relações, as conclusões e o histórico original com as marcas.
- **Amostra real (TRT-2, classe 985, 2026-12-03):** 60 processos, com 8.703 movimentações e 64 nomes distintos.
  - **Formato das audiências:** elas vêm com o tipo no nome ("de Instrução", "Inicial", "de Julgamento", "de Conciliação") e a situação no complemento `situacao_da_audiencia` (designada, cancelada, realizada). Por isso o cliente do DataJud passou a trazer `complementos_detalhados` (tipo e nome de cada complemento), e as relações entre audiências são feitas por tipo.
  - **Erros corrigidos:** "de Julgamento" (audiência) era lido como sentença; "A depender do julgamento de outra causa" (suspensão), também como sentença; "Sem efeito suspensivo" como suspensão; "Remessa para o CEJUSC" como acordo; e o julgamento de embargos de declaração como recurso.
  - **Nomes acrescentados ao catálogo:** "Outras Decisões", "Gratuidade da Justiça", "Ato ordinatório", "Incompetência", "Prescrição intercorrente", "Julgamento em Diligência" e outros.
  - **Sem explicação cadastrada:** depois das correções, sobraram 4 nomes raros (até 3 ocorrências cada). Eles aparecem como o tribunal registrou.
- **LLM real (2026-12-03, `qwen3:8b` no Ollama local):**
  - **Resumo da explicação (4 s):** passou na conferência, com 4 frases e as referências certas.
  - **Classificação de um pedido ambíguo (1 s):** "O que rolou no processo…?" foi classificado como última movimentação.
