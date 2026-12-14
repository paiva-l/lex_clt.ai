# Airflow no lex_clt.ai

O Airflow roda as rotinas do projeto na hora certa, uma tarefa depois da outra, e guarda o histórico de cada execução. São os mesmos 5 DAGs da equipe (femathrl0/Lexai, `orquestracao/`), adaptados ao que o lex_clt.ai tem.

Tudo é local e de graça:
- Apache Airflow 3.1.8 em `airflow standalone` (LocalExecutor), num contêiner;
- os metadados ficam no banco `airflow` do Postgres do pgvector;
- a tela fica em http://127.0.0.1:18080, só neste computador.

```bash
docker compose -f compose.pgvector.yaml up -d          # o Postgres precisa estar no ar
docker compose -f compose.airflow.yaml up -d --build
docker compose -f compose.airflow.yaml exec airflow cat /opt/airflow/simple_auth_manager_passwords.json.generated
docker compose -f compose.airflow.yaml exec airflow python -m orquestracao.checar_dags
```

O usuário da tela é `admin`. A senha é gerada no primeiro início e lida com o terceiro comando acima.

## Como está montado

O arranjo é o mesmo da equipe: o Airflow fica no Python da imagem oficial, e o projeto num ambiente separado.
- **Ambiente do projeto:** `/opt/lexia-venv`, com Python 3.14 como o serviço, torch CPU, `requirements-docker.txt`, `requirements-mlflow.txt` e langgraph.
- **Comandos:** as tarefas chamam os scripts do projeto por esse ambiente.
- **Código:** não entra na imagem. O repositório é montado em `/opt/lexia/app`, então os DAGs, os scripts, `logs/`, `output/` e o `mlflow.db` são os do computador.
- **Modelos de busca:** bge-m3 e o reranker vêm do cache do Hugging Face do computador, montado só para leitura (`HF_HUB_OFFLINE=1`).

| Arquivo | O que é |
|---|---|
| `orquestracao/dags/*.py` | os 5 DAGs |
| `orquestracao/etapas.py` | o comando de cada tarefa (sem importar o Airflow) |
| `orquestracao/decisoes.py` | os portões, em funções puras: regressão, escolha do motor, corpus |
| `orquestracao/motor_mlflow.py` | registra o motor vencedor como `candidato` no MLflow |
| `orquestracao/avisos.py` | falha de tarefa: uma linha em `output/airflow/falhas.jsonl` (só ids e o tipo do erro) |
| `Dockerfile.airflow`, `compose.airflow.yaml`, `deploy/airflow/entrada.py` | a imagem e o contêiner |

Cada execução grava em `output/airflow/<dag>/<run_id>/`, fora do Git.

## As 5 rotinas

| DAG | Quando (UTC) | O que faz |
|---|---|---|
| `lexia_manutencao` | todo dia, 6h30 | prazos de guarda da LGPD; e-mails antigos; hash dos prompts |
| `lexia_monitoramento` | todo dia, 9h | deriva das respostas e lote de revisão; idade do motor em uso |
| `lexia_treino_avaliacao` | segunda, 4h | medição da busca de reforço, portão de regressão, MLflow; estado do treino no Kaggle |
| `lexia_motor` | quando os prompts ou o corpus mudam, ou à mão | v3.6 × agentes, portão, aprovação, promoção no MLflow, smoke, rollback |
| `lexia_corpus` | à mão | versão nova da legislação, regressão do Recall@3, aprovação da curadoria, registro, smoke |

### `lexia_manutencao`

- **`podar_prazos`** roda `scripts/manutencao_lexia.py prazos` e poda:
  - as aprovações vencidas no Postgres;
  - os convites e as chaves da API vencidos;
  - as linhas velhas dos registros em `logs/`, com os prazos de [lgpd.md](lgpd.md).

  O serviço já poda quando escreve. Esta tarefa garante a poda nos dias sem tráfego. Ela pula o arquivo que mudou no último minuto, para não brigar com o serviço.
- **`podar_emails`** apaga da caixa de saída os e-mails "[Lexo.AI]" antigos. Sem a senha do SMTP, só avisa e passa.
- **`checar_prompts`** compara o hash de `prompts/agentes/` e do `versao_congelada.json` com a Variable `lexia_prompts_sha256`. Se mudou, emite o Asset `lexia://prompts`, que dispara o `lexia_motor`. Na primeira execução, só grava o hash.

### `lexia_monitoramento`

- **`relatorio_deriva`** compara o último dia com os 30 dias anteriores, a partir de `logs/lexia_registro.jsonl` e `logs/avaliacoes.jsonl`, e só usa contagens.

  Alerta, com pelo menos 20 respostas no dia:
  - aprovadas caem mais de 10 pontos;
  - respostas ruins (resposta segura, fallback, erro) sobem mais de 10 pontos;
  - o tempo p95 passa de 1,5 vez o de antes;
  - os votos "não" sobem mais de 15 pontos, com pelo menos 5 votos.
- **`houve_alerta`** para a execução aqui quando não houve alerta.
- **`lote_revisao`** lista as respostas não aprovadas e os votos "não" do dia (hash, status, versão, sem texto) para a revisão humana.
- **`idade_modelos`** roda em paralelo e avisa quando a versão `em-uso` do MLflow passou de 90 dias.

### `lexia_treino_avaliacao`

- **`medir_reforco`** mede a busca de reforço, local e sem LLM: as 111 perguntas da curadoria mais as 20 externas. As protegidas não saem do computador. Leva cerca de 70 minutos.
- **`portao_regressao`** falha quando `trouxe_norma`, ou o acerto quando o reforço dispara, cai em relação a `reports/integracao/reforco/medicao.json`.
- **`registrar_mlflow`** grava só as métricas no experimento `lexo-ai-avaliacao`.
- **`kaggle_status`** mostra o estado do treino LoRA no Kaggle, se a credencial estiver montada. O treino em si roda lá, na T4.

### `lexia_motor`

1. **`avaliar`** avalia `v36` e `agentes` com `scripts/avaliar_motor.py`, um motor de cada vez. Usa as perguntas novas, escritas pelo modelo e fora das 111 protegidas; só elas podem ir à Groq. A Variable `lexia_limite_motor` define quantas usar (padrão 40, cerca de 80 respostas da Groq por execução).
2. **`portao`** escolhe o motor:
   - motor com erro é vetado;
   - vence a maior taxa de aprovadas;
   - o desafiante só tira o motor em uso se aprovar 2 pontos a mais.

   O motor em uso é o `em-uso` do MLflow.
3. **`precisa_promover`** para a execução se o vencedor já está em uso.
4. **`registrar_candidato`** registra a versão vencedora como `candidato` em `lexo-ai-motor`. O nome é `versão@hash dos prompts`, por exemplo `agentes-v1@1a2b3c4d`.
5. **`aprovacao_laisa`** mostra a tabela dos dois motores na tela do Airflow (menu "Required actions"). Rejeitar pula o resto, sem falha.
6. **`promover_em_uso`** passa a versão a `aprovado` e depois a `em-uso`. A versão que estava em uso vira `anterior`.
7. **`smoke`** roda `scripts/smoke_lexia.py`:
   - confere `/saude`;
   - faz uma pergunta genérica ao serviço no ar e espera o evento final aprovado.

   O endereço vem da Variable `lexia_smoke_api` (padrão `http://host.docker.internal:8000`).
8. **`rollback`** roda se o smoke falhar: a versão `anterior` volta a `em-uso`. Só desfaz se a versão em uso é a que esta execução promoveu.

**Promover muda o registro no MLflow, não o serviço.** Trocar o motor continua sendo trocar `LEXIA_MOTOR` e reiniciar, porque a v3.6 está congelada. O aviso da partida do serviço (`LEXIA_MLFLOW_URI`) compara só o que vem antes do `@`.

### `lexia_corpus`

Parâmetros:
- **`versao_candidata`**, uma das versões de `VERSOES_LEGISLACAO`;
- **`atualizar`**, opcional: um dos scripts `scripts/atualizar_legislacao_*.py` da lista fechada de `orquestracao/etapas.py`.

O parâmetro nunca vira comando livre.

1. **`ingerir`** roda o script de atualização, se foi pedido.
2. **`regressao`** roda `scripts/regressao_corpus.py`: o Recall@3 da candidata contra a versão em uso, nas perguntas públicas de legislação (`data/evaluation/legislacao`, dev e test).
3. **`regressao_ok`** só deixa seguir se a candidata não perde nenhuma pergunta e o Recall@3 não cai.
4. **`aprovacao_curadoria`** pede a aprovação na tela.
5. **`promover`** grava a decisão no MLflow e emite o Asset `lexia://corpus/legislacao`, que dispara o `lexia_motor`.
6. **`smoke`** confere o serviço no ar.

A troca de fato (`VERSAO_LEGISLACAO` em `src/integracao/recuperacao.py`) continua num commit à mão.

## O que fica de fora, de propósito

- **Treino na GPU.** Não roda aqui: o Kaggle é quem tem a T4 de graça.
- **Avisos externos.** Nada sai do computador: a falha vira uma linha em `falhas.jsonl`, sem e-mail nem issue.
- **Oracle.** O Airflow não sobe na VM da Oracle enquanto o deploy não for liberado.

## Testes

`tests/test_orquestracao.py` roda sem o Airflow. Ele cobre:
- os portões;
- os comandos;
- as listas fechadas;
- a forma dos 5 DAGs (ids, agendas e tarefas, lidos por AST).

Os DAGs carregam de verdade com `python -m orquestracao.checar_dags`, dentro do contêiner.
