from pathlib import Path
import copy,json,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.jurisprudencia.notebook_preservation import save_notebook,sha,snapshot
from src.jurisprudencia.relatorio_complementar import locate
from src.jurisprudencia.audit import hash_file


def main():
    path=ROOT/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb'
    original=path.read_bytes();book=json.loads(original);old=copy.deepcopy(book)
    if any(c['id']=='v8_complementar_protocolo' for c in book['cells']):raise RuntimeError('Seção já integrada; preservar as edições atuais.')
    snapshot(ROOT)
    protected=list((ROOT/'notebooks/01_legislacao').glob('*.ipynb'))
    protected+=list((ROOT/'notebooks/02_jurisprudencia').glob('0[123]_*.ipynb'))
    protected+=[ROOT/'data/evaluation/jurisprudencia'/n for n in ('protocolo_congelado.json','teste_final_iniciado.json','reserva_piloto_congelada.json')]
    protected_hashes={str(p.relative_to(ROOT)):hash_file(p) for p in protected}
    blocks=[]
    def add(kind,ident,text):
        c=dict(cell_type=kind,id=ident,metadata={},source=text.strip().splitlines(keepends=True))
        if kind=='code':c.update(execution_count=None,outputs=[])
        blocks.append(c)
    add('markdown','v8_complementar_protocolo',r'''
## Avaliação complementar das finalistas — corpus com suporte e distratores

Esta etapa responde à limitação observada no teste anterior: as fontes de suporte estavam fora do índice. O resultado anterior, seu corpus, os gabaritos e os marcadores de execução permanecem preservados. **As perguntas já foram expostas; esta rodada é complementar e não constitui novo teste cego.**

O corpus é a união dos 18 acórdãos do piloto com **todo o lote de candidatos levantado para a anotação das perguntas reservadas**. Não são selecionados apenas os documentos que favorecem uma estratégia, nem se muda a base entre os recuperadores. Todos os intervalos de suporte das seis perguntas jurídicas dessa coorte estão presentes e são verificados por hashes no texto protegido anterior ao chunking. Os demais documentos atuam como distratores, inclusive julgados dos mesmos temas.

Mantêm-se as finalistas e seus parâmetros: **janela fixa de 500 tokens com 100 tokens de sobreposição** e **parágrafo indexado com expansão centrada em uma janela de 500 tokens**. Não há nova varredura. O preenchimento de contexto usa T = 500/1.000/2.500/5.000 tokens, desconta sobreposições e limita o texto efetivamente entregue. A expansão depende do acerto recuperado, sem consultar o gabarito. Usam-se BGE-M3 no snapshot anterior como recuperador principal e BM25 como comparação secundária.

São executadas as 30 consultas originais nas duas finalistas e nos dois recuperadores. A comparação principal usa as **seis perguntas jurídicas antes reservadas**, com bootstrap pareado por pergunta (2.000 réplicas, seed fixa). P30 é controle comportamental: a busca é executada, mas cobertura por caracteres não avalia a capacidade de evitar promessa de indenização; não há LLM nesta etapa. As 17 perguntas de ajuste com gabarito aparecem separadamente como diagnóstico, e as seis restantes sem intervalos não recebem nota inventada.

Cobertura mede os intervalos anotados, não a correção integral de uma resposta jurídica. Em especial, P09 usa um julgamento contrastivo com punições anteriores; P15 permite observar um caso de humilhação e um valor concreto, sem estimar valores usuais dos tribunais. O corpus enriquecido é dirigido pelas referências e não representa a distribuição natural de toda a base. A escolha operacional abaixo é limitada a esse experimento e não transforma as perguntas já utilizadas em validação independente.
''')
    add('code','v8_complementar_resultados',r'''
from pathlib import Path
import sys,json
ROOT=next(p for p in (Path.cwd(),*Path.cwd().parents) if (p/'src/jurisprudencia').exists())
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from src.jurisprudencia import avaliacao_complementar,relatorio_complementar
EXECUTAR_AVALIACAO_COMPLEMENTAR=False
if EXECUTAR_AVALIACAO_COMPLEMENTAR:
    avaliacao_complementar.run(ROOT)
    relatorio_complementar.finalize(ROOT)
RELATORIO_COMPLEMENTAR=relatorio_complementar.render(ROOT)
''')
    add('code','v8_complementar_testes',r'''
import subprocess
from src.jurisprudencia.audit import hash_file
TESTES_COMPLEMENTARES=subprocess.run([sys.executable,'-m','unittest','discover','-s',str(ROOT/'tests'),
    '-p','test_avaliacao_complementar.py'],cwd=ROOT,capture_output=True,text=True)
print(TESTES_COMPLEMENTARES.stdout+TESTES_COMPLEMENTARES.stderr)
assert TESTES_COMPLEMENTARES.returncode==0
PRESERVACAO_COMPLEMENTAR=json.loads((RELATORIO_COMPLEMENTAR/'preservacao_notebook.json').read_text(encoding='utf-8'))
for nome,digest in PRESERVACAO_COMPLEMENTAR['arquivos_protegidos'].items():assert hash_file(ROOT/nome)==digest,nome
CONCLUSAO_COMPLEMENTAR=json.loads((RELATORIO_COMPLEMENTAR/'concluido.json').read_text(encoding='utf-8'))
assert CONCLUSAO_COMPLEMENTAR['consultas']==30 and CONCLUSAO_COMPLEMENTAR['finalistas']==2
assert CONCLUSAO_COMPLEMENTAR['recuperadores']==2
print('30 consultas × 2 finalistas × 2 recuperadores concluídas. Teste anterior e demais notebooks preservados.')
''')
    book['cells'].extend(blocks)
    save_notebook(path,book,allow_new_cell_ids={c['id'] for c in blocks})
    saved=json.loads(path.read_text(encoding='utf-8'));byid={c['id']:c for c in saved['cells']}
    for c in old['cells']:
        if c['cell_type']=='markdown':assert byid[c['id']]==c
    report,_=locate(ROOT)
    (report/'preservacao_notebook.json').write_text(json.dumps(dict(notebook_anterior_sha256=sha(original),
        primeira_celula_sha256=sha(json.dumps(old['cells'][0],ensure_ascii=False).encode()),
        markdown_preexistente={c['id']:sha(json.dumps(c,ensure_ascii=False).encode()) for c in old['cells'] if c['cell_type']=='markdown'},
        arquivos_protegidos=protected_hashes,novas_celulas=[c['id'] for c in blocks]),ensure_ascii=False,indent=2),encoding='utf-8')
    print('Seção complementar acrescentada; demais células Markdown e notebooks preservados.')

if __name__=='__main__':main()
