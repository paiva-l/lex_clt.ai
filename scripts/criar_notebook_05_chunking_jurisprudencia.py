from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.jurisprudencia.notebook_preservation import save_notebook


def main():
    path=ROOT/'notebooks/02_jurisprudencia/05_chunking_definitivo_jurisprudencia.ipynb'
    if path.exists():raise RuntimeError('Notebook já existe; preserve as edições atuais.')
    cells=[]
    def add(kind,ident,text):
        c=dict(cell_type=kind,id=ident,metadata={},source=text.strip().splitlines(keepends=True))
        if kind=='code':c.update(execution_count=None,outputs=[])
        cells.append(c)
    add('markdown','def05_intro','''# 05 — Chunking definitivo da jurisprudência

Aplicação da decisão do notebook 04 à base limpa, protegida e consolidada pelo notebook 03: **janela fixa de 500 tokens, com sobreposição-alvo de 100 tokens (20%)**, usando o tokenizador do BGE-M3 no snapshot dos experimentos. Não há classificação de seção ou tema.

“Definitivo” identifica a configuração escolhida, não garante que uma execução parcial já represente toda a base. As células mostram o andamento real e distinguem lotes concluídos de corpus integral validado. Os experimentos e os notebooks anteriores permanecem preservados.

Esta etapa gera chunks e metadados; embeddings e armazenamento no pgvector pertencem à etapa seguinte.''')
    add('markdown','def05_imports_text','''## 1. Importação de bibliotecas e configuração

Leitura local dos relatórios e uso do tokenizador BGE-M3 já disponível. Não há chamada a LLM, download de modelo ou geração de vetores. A execução é incremental, com esquema Parquet fixo e um checkpoint por lote de até 128 registros de entrada.''')
    add('code','def05_imports','''from pathlib import Path
import sys,json,subprocess
import pandas as pd
from IPython.display import display,Markdown
ROOT=next(p for p in (Path.cwd(),*Path.cwd().parents) if (p/'src/jurisprudencia').exists())
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from src.jurisprudencia import chunking_definitivo as pipeline
from src.jurisprudencia import chunking_definitivo_relatorio as painel
print('Estratégia:',pipeline.NAME)
print('Tokenizador:',pipeline.piloto_bge.MODEL)
print('Revisão:',pipeline.piloto_bge.REVISION)''')
    add('markdown','def05_input_text','''## 2. Importação da base tratada e definição do recorte

A entrada é a versão pós-PLN do notebook 03, com 609.872 registros. O recorte usa **`candidato_consolidado`**, sem nova triagem por perguntas ou resultados: 456.750 documentos, aproximadamente 10,4 bilhões de caracteres. Os candidatos de TRT/TST e STF foram definidos pelas regras automáticas já registradas.

Lê-se o campo principal indicado em cada registro, mantendo a distinção entre ementa e inteiro teor. Os originais e o CSV tratado não são regravados. A contagem dos candidatos não é uma garantia de integralidade jurídica ou representatividade da jurisprudência.''')
    add('code','def05_input','ESTADO_CHUNKING=painel.show_scope(ROOT)')
    add('markdown','def05_execution_text','''## 3. Geração dos chunks — execução por lotes e retomada

O processamento integral foi iniciado pelo executor abaixo, fora do kernel de leitura deste notebook, para não bloquear suas células de análise. Cada lote só recebe checkpoint após fechar os Parquets e calcular seus hashes. A retomada verifica os lotes existentes e continua sem duplicá-los; um bloqueio impede dois escritores na mesma versão.

Para iniciar ou retomar após a execução anterior terminar ou ser interrompida, execute no terminal da raiz do projeto:

```powershell
.venv\\Scripts\\python.exe -u scripts/run_chunking_definitivo_jurisprudencia.py
```

Sem `--max-lotes`, o executor percorre todo o recorte e faz a auditoria global ao final. A opção `--max-lotes N` é apenas uma parada controlada para verificação técnica. Ela não transforma o lote em corpus completo.

O parâmetro abaixo fica desativado para que “Executar tudo” não abra um segundo processamento enquanto o executor já trabalha. As demais células leem os resultados existentes e podem ser atualizadas durante a execução.''')
    add('code','def05_execution','''EXECUTAR_PROCESSAMENTO=False
MAX_LOTES=None
if EXECUTAR_PROCESSAMENTO:
    estado_execucao,progresso_execucao=pipeline.run(ROOT,max_lotes=MAX_LOTES)
    if progresso_execucao['documentos_restantes']==0:pipeline.finalize(estado_execucao)
ESTADO_CHUNKING=painel.show_progress(ROOT)''')
    add('markdown','def05_schema_text','''## 4. Estrutura dos chunks e vínculos com os documentos

Cada chunk recebe ID estável, hash próprio, hash do documento-base, campo de origem, ordem e intervalos de caracteres `[inicio, fim)`. Preservam-se tribunal, processo, datas distintas, classe, proveniência, grupo de avaliação e split proposto. `parent_arquivo` e seu SHA-256 apontam para o Parquet protegido que contém o documento completo.

As unidades respeitam até 500 tokens de texto, além dos dois tokens especiais do encoder. A sobreposição é alvo de 100 tokens: a retokenização nas bordas e a preservação do marcador de CPF podem produzir pequenas diferenças no valor observado. Não se cortam nem removem silenciosamente o final do documento ou marcadores de proteção.''')
    add('code','def05_schema','painel.show_schema(ROOT)')
    add('markdown','def05_integrity_text','''## 5. Testes de integridade, reconstrução e preservação das partições

Durante a geração, cada documento é reconstruído pela união dos intervalos, descontando a sobreposição, e confrontado com o texto de entrada. São verificados limites, hashes, IDs e marcadores de CPF. Abaixo há releitura de lotes já fechados e testes automatizados; isso não substitui a auditoria global de todo o recorte.

Ao concluir, o executor relê todos os lotes, reconstrói os hashes documentais, confere a unicidade dos IDs em SQLite e verifica grupos e splits. Cópias textuais são contabilizadas sem apagar seus vínculos de origem. Só depois são emitidos `manifesto_lotes.json` e `concluido.json`.''')
    add('code','def05_integrity','''display(painel.verify_samples(ROOT,limit=3))
TESTES_CHUNKING_DEFINITIVO=subprocess.run([sys.executable,'-m','unittest','discover','-s',str(ROOT/'tests'),
    '-p','test_chunking_definitivo.py'],cwd=ROOT,capture_output=True,text=True)
print(TESTES_CHUNKING_DEFINITIVO.stdout+TESTES_CHUNKING_DEFINITIVO.stderr)
assert TESTES_CHUNKING_DEFINITIVO.returncode==0''')
    add('markdown','def05_plots_text','''## 6. Análise e avaliação dos resultados — andamento por arquivo

Os gráficos mostram documentos e chunks efetivamente gravados em lotes fechados. A base contém fontes de tamanhos diferentes; os primeiros arquivos não determinam o custo dos próximos. Durante o processamento, essas figuras são fotografias parciais, não resultados finais de toda a base.

Execute novamente esta célula para atualizar a visualização. A distribuição global de tokens e as contagens finais por tribunal e partição são publicadas apenas após a auditoria integral.''')
    add('code','def05_plots','ANDAMENTO_POR_ARQUIVO=painel.show_plots(ROOT)')
    add('markdown','def05_save_text','''## 7. SALVANDO O DATASET DE CHUNKS E O MANIFESTO VERSIONADO

O processamento grava Parquet por lote para permitir leitura incremental de milhões de unidades. A identidade da versão fixa fontes, índice de candidatos, regra de chunking, tokenizador, código e a célula de decisão do notebook 04. CSVs agregados facilitam a inspeção das contagens, sem duplicar todo o texto jurídico em uma nova exportação gigante.

As saídas ficam em `data/chunks/jurisprudencia/definitivo/<versão>/`; os relatórios, em `reports/jurisprudencia/chunking_definitivo/<versão>/`. O ponteiro `ativa.json` localiza a execução atual. Um consumidor da próxima etapa deve exigir o estado **`chunking_validado`**, não apenas a presença de arquivos Parquet.''')
    add('code','def05_save','painel.show_outputs(ROOT)')
    add('markdown','def05_diagnosis_text','''## 8. Diagnóstico e observações — proteção de dados pessoais e integração

O painel abaixo informa o estado observado, os limites da proteção e o ponto de passagem para embeddings. Não se recalculam EDA, limpeza ou testes de estratégias nesta etapa. A presença de um chunk não implica validação da interpretação jurídica do documento nem suficiência para responder a uma pergunta.''')
    add('code','def05_diagnosis','painel.show_diagnosis(ROOT)')
    book=dict(cells=cells,metadata=dict(kernelspec=dict(display_name='Python (.venv)',language='python',name='python3'),
        language_info=dict(name='python',version='3.13'),lexia_stage='chunking_definitivo_jurisprudencia'),nbformat=4,nbformat_minor=5)
    save_notebook(path,book)
    print('Notebook criado:',path)

if __name__=='__main__':main()
