# MLflow no lex_clt.ai

O MLflow guarda duas coisas:
- o **registro das versões do motor**, com o estágio de cada uma;
- o **histórico comparável das avaliações**.

Ele roda local e de graça: o banco fica em `mlflow.db` e os artefatos em `mlruns/`, os dois fora do Git. O desenho segue a [decisão 0018](https://github.com/femathrl0/Lexai/blob/main/docs/decisoes/0018-mlflow-como-centro.md) da equipe (femathrl0/Lexai), com duas diferenças:
- o acompanhamento de cada resposta em produção continua no Prometheus, Grafana, Loki e Jaeger ([observabilidade.md](observabilidade.md)), e não no tracing do MLflow;
- o serviço não carrega o motor pelo MLflow.

```bash
pip install -r requirements-mlflow.txt
python scripts/mlflow_lexia.py importar     # v3.5 e v3.6 no registro e as medições já feitas
python scripts/mlflow_lexia.py status
python scripts/mlflow_lexia.py ui           # http://127.0.0.1:5000, só neste computador
```

## Registro de modelos: `lexo-ai-motor`

Cada versão congelada (`src/integracao/versao_congelada*.json`) vira uma versão de `lexo-ai-motor`. O arquivo congelado vai como artefato, com o commit e o SHA-256 do arquivo. Os apelidos fazem o ciclo:

| Apelido | Quando |
|---|---|
| `candidato` | versão nova congelada, ainda sem medição completa |
| `aprovado` | passou nas 111 perguntas com o juiz Gemma 3 27B, e a usuária aprovou |
| `em-uso` | a versão do serviço |
| `anterior` | a que saiu de uso: é para onde se volta |

```bash
python scripts/mlflow_lexia.py registrar src/integracao/versao_congelada.json --apelido candidato
python scripts/mlflow_lexia.py apelidar v3.7 aprovado
python scripts/mlflow_lexia.py promover v3.7     # v3.6 vira anterior; v3.7 vira em-uso
```

`promover` recusa a versão que não está `aprovado`.

**Quem manda no serviço continua sendo o `versao_congelada.json`.** O MLflow registra a decisão; trocar a versão do serviço ainda é trocar o arquivo e reiniciar.

Com `LEXIA_MLFLOW_URI=sqlite:///mlflow.db`, a partida do serviço avisa quando o apelido `em-uso` não é a versão carregada. É o que acontece hoje neste computador, que roda o motor de agentes (`agentes-v1`) enquanto o `em-uso` é a v3.6. O motor de agentes ainda não tem versão congelada.

## Avaliações: `lexo-ai-avaliacao`

Cada medição vira uma execução com:
- **parâmetros:** a versão do motor, o conjunto e o commit;
- **etiqueta:** o SHA-256 do arquivo de origem;
- **métricas:** as contagens numéricas do relatório, com as chaves em pontos (`curadoria.perguntas`, `primeira_redacao.aprovadas`…).

Repetir o mesmo arquivo não duplica a execução.

```bash
python scripts/mlflow_lexia.py avaliacao reforco-v2 reports/integracao/reforco/medicao.json \
  --motor agentes-v1 --conjunto curadoria_111+externo_01
```

**Já importadas** (`AVALIACOES` em `src/integracao/mlflow_lexia.py`):
- a medição do reforço da busca;
- as métricas das 99 perguntas novas na v3.6;
- o resumo da geração v3 no Kaggle.

## O que nunca entra

Texto de pergunta, de resposta ou de documento, nome, CPF, e-mail ou contato. Vale pela LGPD e porque as 111 perguntas protegidas não podem ser publicadas.

- **A trava:** `mlflow_lexia.conferir` recusa, antes de gravar, campos de texto com esses nomes e qualquer texto com mais de 250 caracteres. Números passam, porque não carregam texto.
- **O que pode entrar:** relatórios em JSON só com contagens, ids e hashes. Os CSVs de comparação e do juiz **têm** o texto das perguntas e por isso não são importados.
- **Antes de acrescentar um relatório a `AVALIACOES`:** conferir o conteúdo. O teste `test_relatorios_do_historico_nao_tem_texto` recusa um relatório com texto longo.

O `mlflow.db` e o `mlruns/` ficam neste computador e não vão para o Git nem para fora.
