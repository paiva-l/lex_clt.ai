"""Acrescenta seleção equilibrada e teste reservado preservando as edições anteriores."""
from pathlib import Path
import json,sys,copy
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.jurisprudencia.notebook_preservation import save_notebook,sha

def main():
    path=ROOT/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb'
    original=path.read_bytes();book=json.loads(original);old=copy.deepcopy(book)
    if any(c['id']=='v6_grade_equilibrada' for c in book['cells']):raise RuntimeError('Etapa já integrada; atualize seletivamente sem restaurar Markdown.')
    cells=[]
    def add(kind,ident,text):
        c=dict(cell_type=kind,id=ident,metadata={},source=text.strip().splitlines(keepends=True))
        if kind=='code':c.update(execution_count=None,outputs=[])
        cells.append(c);return c
    marker=add('markdown','v6_marcador_historico',r'''
> **Fotografia de ajuste anterior:** esta seção preserva a primeira versão dos 17 gabaritos e seus resultados. As ementas próprias equivalentes de P01/P02/P23 foram acrescentadas no ajuste seguinte. A comparação atual das finalistas e o teste reservado estão nas seções posteriores; os valores antigos não são misturados com o gabarito atualizado.
''')
    position=next(i for i,c in enumerate(book['cells']) if c['id']=='v5_protocolo_atual');book['cells'].insert(position,marker)
    blocks=[]
    def append(kind,ident,text):blocks.append(add(kind,ident,text))
    append('markdown','v6_grade_equilibrada',r'''
## Seleção das finalistas — diagnóstico e grade equilibrada

Esta etapa compara **sete configurações por família**, sobre o mesmo corpus versionado de **18 acórdãos** e as mesmas **17 perguntas com gabarito de ajuste**. As 23 perguntas de ajuste têm buscas registradas; perguntas sem referência de suporte não recebem nota inventada.

Para a janela fixa, a grade escolhida é: **256, 500, 1.000, 2.500 e 5.000 tokens sem sobreposição**, e **500 tokens com 50 ou 100 tokens de sobreposição** (10% ou 20%). A outra família mantém os sete tetos já testados para parágrafo + janela ao redor. O custo é comparado pelo contexto efetivamente entregue, com T = 500/1.000/2.500/5.000 tokens, descontando duplicações. A maior janela pode ser cortada pelo orçamento; seu tamanho não dá contexto gratuito.

P01, P02 e P23 receberam diagnóstico de documento, trecho e posição da evidência. O controle com ordenação ideal mostra se os chunks conseguem sustentar a resposta quando a evidência é priorizada; ele **não participa do ranking real**. O gabarito foi complementado com ementas próprias equivalentes, sem confundir alegações, decisão reformada e precedentes citados com o resultado do julgamento. As métricas das duas famílias foram recalculadas com esse mesmo gabarito antes de selecionar as finalistas.

Seleciona-se uma configuração de cada família pelo maior **Cobertura@2500 com BGE-M3** no ajuste. Em empate, considera-se o menor número de vetores e um desempate estável pelo nome. O bootstrap é pareado por pergunta, com 2.000 réplicas e seed fixa. Essa seleção pertence ao ajuste; a reserva não participa dela.
''')
    append('code','v6_resultados_grade',r'''
from pathlib import Path
import sys, json
import pandas as pd
from IPython.display import display, Markdown
ROOT = next(p for p in (Path.cwd(), *Path.cwd().parents) if (p / 'src/jurisprudencia').exists())
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from src.jurisprudencia import finalistas_chunking, teste_final_chunking, relatorio_finalistas
EXECUTAR_VARREDURA = False
if EXECUTAR_VARREDURA:
    if (ROOT/'data/evaluation/jurisprudencia/protocolo_congelado.json').exists():
        raise RuntimeError('A seleção foi congelada. Leia os resultados salvos para esta reserva.')
    finalistas_chunking.run(ROOT)
    relatorio_finalistas.finalize_adjustment(ROOT)
RELATORIO_FINALISTAS = relatorio_finalistas.render_adjustment(ROOT)
''')
    append('code','v6_parametros_congelados',r'''
PROTOCOLO_FINAL = teste_final_chunking.load_protocol(ROOT)
display(pd.DataFrame(PROTOCOLO_FINAL['protocolo']['finalistas']))
print('SHA-256 do protocolo:',PROTOCOLO_FINAL['sha256'])
print('Corpus congelado:',PROTOCOLO_FINAL['protocolo']['corpus_sha256'])
print('Orçamentos:',PROTOCOLO_FINAL['protocolo']['orcamentos'])
print('Congelamento realizado após o ajuste e antes da anotação e busca reservada.')
''')
    append('markdown','v7_teste_reservado_texto',r'''
## Teste reservado — sete perguntas, duas finalistas congeladas

O teste usa os parâmetros e o corpus congelados **antes da abertura das sete perguntas** nesta etapa. Os gabaritos reservados são registrados antes de executar a busca das finalistas. Fontes encontradas durante a anotação que não estejam no corpus congelado servem como referências de avaliação, sem serem acrescentadas ao índice. Isso permite distinguir falha de cobertura da base de falha de chunking/ordenação.

São executadas as sete consultas em ambas as finalistas, com os mesmos orçamentos. Cobertura por intervalo é calculada para perguntas com referência jurídica; controles comportamentais, quando presentes, têm busca registrada e cobertura indefinida. A resposta de referência exibida é um gabarito, **não uma resposta gerada por LLM**.

O teste é consumido uma vez. O marcador de início e os checkpoints por pergunta são preservados; a leitura das saídas não repete buscas. O executor desta etapa é `scripts/run_chunking_teste_final.py`. Uma retomada técnica mantém os mesmos parâmetros, fontes e gabaritos e pula checkpoints concluídos. Não há nova escolha de tamanho ou sobreposição a partir do resultado reservado.

O histórico anterior registrou exposição em buscas exploratórias antes da reserva prospectiva. Portanto, esta avaliação não deve ser apresentada como um conjunto externo completamente intocado. O resultado permanece limitado ao corpus e à pequena amostra reservada.
''')
    append('code','v7_resultados_reservados',r'''
from pathlib import Path
import sys, json
ROOT = next(p for p in (Path.cwd(), *Path.cwd().parents) if (p / 'src/jurisprudencia').exists())
if str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))
from src.jurisprudencia import teste_final_chunking, relatorio_finalistas
EXECUTAR_TESTE_RESERVADO = False
if EXECUTAR_TESTE_RESERVADO:
    teste_final_chunking.run(ROOT)
    relatorio_finalistas.finalize_final(ROOT)
RELATORIO_TESTE_FINAL = relatorio_finalistas.render_final(ROOT)
''')
    append('code','v7_testes_e_integridade',r'''
import subprocess
TESTES_RESERVA = subprocess.run([sys.executable,'-m','unittest','discover','-s',str(ROOT/'tests'),
    '-p','test_finalistas_teste_reservado.py'],cwd=ROOT,capture_output=True,text=True)
print(TESTES_RESERVA.stdout + TESTES_RESERVA.stderr)
assert TESTES_RESERVA.returncode == 0
MARCADOR_FINAL = json.loads((ROOT/'data/evaluation/jurisprudencia/teste_final_iniciado.json').read_text(encoding='utf-8'))
PROTOCOLO_FINAL = teste_final_chunking.load_protocol(ROOT)
assert MARCADOR_FINAL['protocolo_sha256'] == PROTOCOLO_FINAL['sha256']
CONCLUSAO_FINAL = json.loads((RELATORIO_TESTE_FINAL/'concluido.json').read_text(encoding='utf-8'))
assert CONCLUSAO_FINAL['consultas'] == 7 and CONCLUSAO_FINAL['finalistas'] == 2
print('Teste reservado concluído e registrado; saídas lidas sem nova execução.')
''')
    book['cells'].extend(blocks)
    save_notebook(path,book,allow_new_cell_ids={c['id'] for c in cells})
    saved=json.loads(path.read_text(encoding='utf-8'));byid={c['id']:c for c in saved['cells']}
    for c in old['cells']:
        if c['cell_type']=='markdown':assert byid[c['id']]==c
    target=ROOT/'reports/jurisprudencia/finalistas/preservacao_notebook.json'
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps(dict(notebook_anterior_sha256=sha(original),primeira_celula_sha256=sha(json.dumps(old['cells'][0],ensure_ascii=False).encode()),
        markdown_preexistente_preservado=True,novas_celulas=[c['id'] for c in cells]),ensure_ascii=False,indent=2),encoding='utf-8')
    print('Seleção e teste acrescentados; Markdown anterior preservado.')

if __name__=='__main__':main()
