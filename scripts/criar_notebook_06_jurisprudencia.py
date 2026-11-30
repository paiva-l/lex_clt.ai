from pathlib import Path
import sys,json
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.jurisprudencia.notebook_preservation import save_notebook


def main():
    path=ROOT/'notebooks/02_jurisprudencia/06_embeddings_indexacao_jurisprudencia.ipynb'
    if path.exists():raise RuntimeError('Notebook já existe; não sobrescrever edições atuais.')
    cells=[]
    def add(kind,ident,text):
        c=dict(cell_type=kind,id=ident,metadata={},source=text.strip().splitlines(keepends=True))
        if kind=='code':c.update(execution_count=None,outputs=[])
        cells.append(c)
    add('markdown','emb06_intro','''# 06 — Embeddings e indexação da jurisprudência

Preparação da coleção vetorial de jurisprudência com o **mesmo backbone BGE-M3 da legislação**, mantendo a janela de 500 tokens com 100 de sobreposição. A geração integral só pode começar após a auditoria global do notebook 05; nenhuma saída parcial é promovida a corpus completo.

Legislação e jurisprudência mantêm seus tratamentos e suas coleções separados. Esta etapa não altera os notebooks, caches ou tabelas de legislação, nem executa LLM ou novo teste de chunking.''')
    add('markdown','emb06_imports_text','''## 1. Importação de bibliotecas e parâmetros

Modelo BAAI/bge-m3 no snapshot local identificado por hash, vetores densos de 1.024 dimensões em float32 e normalização L2. O limite do encoder é 8.192 tokens; cada chunk deste corpus tem no máximo 500 tokens de texto e 502 com os especiais. Não se adiciona prefixo nem se aplica truncamento ao corpus.''')
    add('code','emb06_imports','''from pathlib import Path
import sys,json,subprocess
import pandas as pd
from IPython.display import display,Markdown
ROOT=next(p for p in (Path.cwd(),*Path.cwd().parents) if (p/'src/jurisprudencia').exists())
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from src.jurisprudencia import embeddings_relatorio as painel
from src.jurisprudencia import embeddings_definitivos,proxima_etapa
from src.storage import jurisprudencia_pgvector
print('Backbone: BAAI/bge-m3; dimensão: 1024; dtype: float32; normalização L2.')''')
    add('markdown','emb06_preflight_text','''## 2. Compatibilidade com legislação e custo computacional

O pré-flight confere os arquivos do modelo e tokenizador e compara três vetores de prova com o cache congelado de legislação. A chave e a ordem originais são lidas do manifesto preservado; não se reconstrói a chave antiga a partir de bibliotecas atuais nem se sobrescrevem os vetores existentes.

O benchmark usa oito textos artificiais de aproximadamente 500 tokens, apenas para estimar custo. A duração por milhão é uma extrapolação, não previsão garantida: hardware, tamanho dos lotes e repetições alteram o tempo real. A geração em escala depende da escolha entre CPU local de longa duração e o recurso de GPU informado pela pessoa usuária. Não se contrata serviço externo automaticamente.''')
    add('code','emb06_preflight','ESTADO_EMBEDDINGS=painel.show_preflight(ROOT)')
    add('markdown','emb06_guard_text','''## 3. Entrada validada e encadeamento após o notebook 05

O executor exige `concluido.json` com `chunking_validado`, o manifesto integral dos lotes e o hash do tokenizador usado no chunking. O acompanhamento aguarda a atualização e a verificação finais do notebook 05 e mantém a versão do corpus fixada.

`politica_execucao.json` registra o recurso escolhido. Enquanto essa definição estiver pendente, o encadeamento não inicia a geração em escala. A opção abaixo permanece desativada para que “Executar tudo” seja leitura dos estados e não abra um segundo escritor.''')
    add('code','emb06_guard','''EXECUTAR_ETAPA_06=False
if EXECUTAR_ETAPA_06:
    proxima_etapa.run(ROOT)
ESTADO_EMBEDDINGS=painel.show_progress(ROOT)''')
    add('markdown','emb06_cache_text','''## 4. Geração em lotes, cache e retomada

Cada texto único é codificado em lote de até oito entradas. O cache SQLite é separado por impressão digital do backbone e confirma a correspondência entre hash do texto e vetor; lotes já fechados são relidos e conferidos na retomada. Uma interrupção preserva os vetores já calculados, inclusive os do lote ainda em andamento.

As saídas são um arquivo NumPy float32 e um Parquet de mapeamento por lote. Cada posição possui `chunk_id`, `registro_id`, hash do texto e hash do vetor. Os caminhos e hashes dos chunks de entrada são fixados no checkpoint. Identidade do texto não elimina suas diferentes proveniências.''')
    add('code','emb06_cache','''display(pd.DataFrame([
    {'artefato':'vetores_<lote>.npy','finalidade':'Matriz float32, uma linha por chunk'},
    {'artefato':'mapeamento_<lote>.parquet','finalidade':'Posição, IDs e hashes do texto e vetor'},
    {'artefato':'vetores.sqlite','finalidade':'Cache por texto e backbone para retomada'},
    {'artefato':'manifesto_embeddings.json','finalidade':'Lista completa de lotes após concluir'},
    {'artefato':'concluido.json','finalidade':'Estado embeddings_validados, somente após todo o corpus'}
]))''')
    add('markdown','emb06_tests_text','''## 5. Validação dos embeddings e dos vínculos

Verificações: shape, dtype, dimensão, valores finitos, norma L2, ordem das linhas, IDs e hashes. A releitura confronta o vetor com o texto no cache, e um vetor permutado ou um arquivo alterado deve ser rejeitado. Os testes abaixo usam dados artificiais e não iniciam a vetorização da base real.''')
    add('code','emb06_tests','''TESTES_EMBEDDINGS=subprocess.run([sys.executable,'-m','unittest','discover','-s',str(ROOT/'tests'),
    '-p','test_embeddings_jurisprudencia.py'],cwd=ROOT,capture_output=True,text=True)
print(TESTES_EMBEDDINGS.stdout+TESTES_EMBEDDINGS.stderr)
assert TESTES_EMBEDDINGS.returncode==0''')
    add('markdown','emb06_pgvector_text','''## 6. Indexação em coleção própria no pgvector

Somente os embeddings integralmente validados podem ser importados. O esquema **`lex_jurisprudencia`** mantém datasets, embeddings e checkpoints separados das tabelas de legislação em `lex_clt`. Cada lote é confirmado em transação e relido para verificar vetor, texto e metadados; o dataset só recebe estado `validado` ao reconciliar a contagem global.

A conexão existente é lida localmente sem registrar credenciais. Se indisponível, o encadeamento pode tentar iniciar o serviço Docker já configurado em localhost:15432, reutilizando o volume, sem baixar imagens ou apagar dados. Falhas preservam os vetores e são registradas para retomada. Não se cria índice aproximado nesta etapa.''')
    add('code','emb06_pgvector','ESTADO_EMBEDDINGS=painel.show_progress(ROOT)')
    add('markdown','emb06_plots_text','''## 7. Gráfico de progresso

Antes do término do notebook 05, não há total definitivo de chunks para esta etapa. Depois do início da vetorização, o painel mostra quantos chunks foram fechados e quantos restam, sem confundir resultados parciais com conclusão integral.''')
    add('code','emb06_plots','painel.plots(ROOT)')
    add('markdown','emb06_diagnosis_text','''## 8. Diagnóstico, limites e próxima integração

A existência de um vetor não demonstra correção jurídica. Os textos continuam sendo a derivada protegida do notebook 03; o mascaramento de CPF não equivale a anonimização integral. A etapa seguinte, após a coleção estar validada, será avaliar a recuperação e integrar legislação e jurisprudência no mesmo RAG, mantendo fontes identificadas e seus próprios métodos de chunking.''')
    add('code','emb06_diagnosis','painel.diagnosis(ROOT)')
    book=dict(cells=cells,metadata=dict(kernelspec=dict(display_name='Python (.venv)',language='python',name='python3'),
        language_info=dict(name='python'),lexia_stage='embeddings_jurisprudencia'),nbformat=4,nbformat_minor=5)
    save_notebook(path,book);print('Notebook 06 criado:',path)

if __name__=='__main__':main()
