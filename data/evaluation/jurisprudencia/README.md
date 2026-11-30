# Perguntas e evidências de jurisprudência

O notebook de chunking lê `perguntas_suporte.jsonl` nesta pasta quando existir. Cada linha deve seguir [o esquema](schema_perguntas_suporte.json). Não há preenchimento fictício para representar perguntas reais.

Cada referência aponta para `registro_id`, campo `inteiro_teor` e intervalo `[inicio, fim)` no texto protegido ativo. `texto_sha256` é o SHA-256 UTF-8 da fatia exata. Alternativas são conjuntos: basta uma alternativa completamente coberta; dentro dela, todos os intervalos são necessários. O carregador valida IDs, campo, limites e hashes antes das métricas. Uma sobreposição parcial não basta.

O conjunto CSV de 30 perguntas fornecido pela pessoa usuária é selecionado por `perguntas_ativas.json`. O original e a normalização JSONL ficam em `conjuntos/<SHA-256>/`, preservados localmente sem alterar o arquivo de Downloads. Não são importadas perguntas, gabaritos ou referências do conjunto de legislação. Os controles fictícios permanecem separados.

Para importar uma nova versão, execute `python scripts/importar_perguntas_chunking.py CAMINHO_DO_CSV --quantidade 30`. São validados UTF-8, cabeçalhos, quantidade de campos, IDs, perguntas únicas e correspondência por hash. Os IDs usados no avaliador são `juris_001` a `juris_030`. Os demais campos do CSV são metadados, não instruções executáveis.

As 30 perguntas são consultadas nas três versões mesmo quando as referências esperadas estão vazias. `*_buscas_csv.json` registra cada execução, quantidade de resultados e custo em tokens; `*_ranking_csv.json` registra os cinco primeiros resultados, IDs, offsets e hashes, sem texto real. Resultados recuperados não são automaticamente suporte correto. O avaliador principal continua lendo as referências de `perguntas_suporte.jsonl`, com os mesmos IDs/enunciados do CSV ativo.

Os quatro controles fictícios são definidos separadamente em `src/jurisprudencia/chunking_suporte.py`. Não representam decisões judiciais reais e não entram nas métricas reais. A falta de perguntas com evidências produz métrica indefinida, nunca acurácia de 0% nem vitória de uma configuração.

O protocolo avançado usa `texto_base_sha256` e `espaco_offsets: documento_base_protegido`; o helper `src.jurisprudencia.chunking_avancado.original_reference` cria referências nesse espaço. Offsets do bruto pré-PLN não são aceitos como posições da derivada protegida. O rótulo opcional `secao_esperada` permite avaliar erros de classificação de seção.

Os relatórios da execução atual ficam em `reports/jurisprudencia/chunking_avancado/ativa.json`. O corpus é amostral: um resultado nele não mede recuperação em todo o acervo. A divisão por família temática reserva parte das perguntas para teste; por padrão, apenas ajuste é consultado. O histórico de exposição prévia das 30 perguntas é registrado, sem alegar teste cego inédito.
