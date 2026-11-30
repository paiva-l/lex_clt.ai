"""Atualiza só o diagnóstico visual a partir dos rankings já gravados."""
from pathlib import Path
import base64
import copy
import io
import json
import sys
from contextlib import redirect_stdout


def main():
    root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import pandas as pd
    from IPython.display import Markdown
    from src.jurisprudencia import audit,chunking_avancado,perguntas_csv
    from src.jurisprudencia.notebook_preservation import save_notebook,sha
    path=root/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb'
    before=path.read_bytes();book=json.loads(before)
    pointer=json.loads((root/'reports/jurisprudencia/chunking_avancado/ativa.json').read_text(encoding='utf-8'))
    report=root/pointer['pasta_relatorios'];summary=json.loads((report/'resumo.json').read_text(encoding='utf-8'))
    queries,_=perguntas_csv.load(root)
    allowed={q['query_id'] for q in summary['configuracao']['divisao_perguntas'] if q['particao']==summary['particao_executada']}
    for c in book['cells']:
        if c['id']=='buscas_csv_texto':
            s=''.join(c['source'])
            if '**Leitura do custo:**' not in s:s+='''
**Leitura do custo:** o eixo y da caixa usa escala logarítmica. A tabela registra mediana, p90 e máximo por estratégia. Outliers são definidos por Tukey (1,5×IQR), calculado nos tokens da escala original e por estratégia. Pxx identifica o ID da pergunta no CSV; a tabela associa cada ponto ao alvo de chunking e aos acórdãos recuperados, identificados por hashes e tribunal, sem expor texto ou número de processo.

Os tokens aqui são a soma das cinco unidades recuperadas, antes de expansão, deduplicação ou corte por orçamento. A curva por budgets é uma análise distinta. Valores zero permanecem nas tabelas e ficam fora do eixo logarítmico. Quando o IQR é zero, pequenas diferenças absolutas podem ser marcadas: um outlier é um sinal de investigação, não prova de defeito no acórdão ou no chunking.
'''
            c['source']=s.splitlines(keepends=True)
        if c['id']=='buscas_csv_resultados':
            s=''.join(c['source']).split('fig, ax = plt.subplots')[0]
            # Evitar acrescentar o bloco novamente caso este script seja repetido.
            s=s.split('from src.jurisprudencia.contexto_graficos import render')[0]
            s+='''from src.jurisprudencia.contexto_graficos import render
RESUMO_CONTEXTO, OUTLIERS_CONTEXTO, ACORDAOS_OUTLIERS, ALVOS_OUTLIERS = render(ROOT, STATE['report'])
display(Markdown('**Mediana, p90 e máximo dos tokens recuperados no top 5:**'))
display(RESUMO_CONTEXTO[['versao','perguntas','mediana_tokens','p90_tokens','maximo_tokens','outliers_altos','outliers_baixos','zero_tokens']].round(1))
display(Markdown('**Perguntas marcadas no gráfico e acórdão com maior contribuição em tokens:**'))
COLUNAS_OUTLIERS = ['rotulo_pergunta','query_id','versao','tokens_top5','tipo_outlier','alvo_chunking',
                   'fundamentacao_longa','acordao_dominante','tribunal','arquivo_id','maior_chunk_tokens',
                   'tokens_acordao_dominante','fracao_tokens_acordao_dominante']
display(OUTLIERS_CONTEXTO[[c for c in COLUNAS_OUTLIERS if c in OUTLIERS_CONTEXTO]].round(3))
display(Markdown('**Alvo declarado no CSV: fundamentação longa versus demais alvos:**'))
display(ALVOS_OUTLIERS.round(3))
display(Markdown('**Acórdãos associados aos outliers — frequência em perguntas distintas:**'))
display(ACORDAOS_OUTLIERS.head(15).round(3))
ALTOS_DISTINTOS = OUTLIERS_CONTEXTO[OUTLIERS_CONTEXTO.tipo_outlier.eq('alto')].drop_duplicates('query_id')
if not ALTOS_DISTINTOS.empty:
    display(Markdown(f"**Leitura dos outliers altos:** {len(ALTOS_DISTINTOS)} perguntas distintas; "
        f"{int(ALTOS_DISTINTOS.fundamentacao_longa.sum())} têm o alvo declarado 'fundamentação longa'. "
        "A classificação do alvo vem do CSV e não é uma avaliação da qualidade do acórdão."))
if not OUTLIERS_CONTEXTO.empty:
    PICO = OUTLIERS_CONTEXTO.sort_values('tokens_top5', ascending=False).iloc[0]
    display(Markdown(f"**Maior pico:** {PICO['rotulo_pergunta']} na estratégia `{PICO['versao']}`, "
        f"com {int(PICO['tokens_top5']):,} tokens. Alvo declarado: **{PICO['alvo_chunking']}**. "
        f"O acórdão `{str(PICO.get('acordao_dominante', ''))[:16]}` ({PICO.get('tribunal', '')}) "
        f"contribui com {100 * PICO.get('fracao_tokens_acordao_dominante', 0):.1f}% dos tokens. "
        "Essa concentração orienta a investigação do bloco recuperado, sem provar um defeito no documento."))
'''
            c['source']=s.splitlines(keepends=True);c.update(execution_count=None,outputs=[])
    save_notebook(path,book,editorial_source_sha256=sha(before))
    nb=json.loads(path.read_text(encoding='utf-8'));cell=next(c for c in nb['cells'] if c['id']=='buscas_csv_resultados')
    outputs=[]
    def display(*values,**kwargs):
        for value in values:
            data={'text/plain':str(value)}
            if isinstance(value,Markdown):data['text/markdown']=value.data
            elif hasattr(value,'_repr_html_'):data['text/html']=value._repr_html_()
            outputs.append(dict(output_type='display_data',metadata={},data=data))
    def show(*args,**kwargs):
        for n in plt.get_fignums():
            buf=io.BytesIO();plt.figure(n).savefig(buf,format='png',dpi=110)
            outputs.append(dict(output_type='display_data',metadata={},data={'image/png':base64.b64encode(buf.getvalue()).decode(),'text/plain':'Top 5 em escala logarítmica, com perguntas outliers identificadas'}))
        plt.close('all')
    old_show=plt.show;plt.show=show
    ns=dict(ROOT=root,STATE=dict(report=report,queries=[q for q in queries if q['query_id'] in allowed]),
            avancado=chunking_avancado,pd=pd,json=json,plt=plt,display=display,Markdown=Markdown)
    try:
        stream=io.StringIO()
        with redirect_stdout(stream):exec(compile(''.join(cell['source']),cell['id'],'exec'),ns)
        if stream.getvalue():outputs.insert(0,dict(output_type='stream',name='stdout',text=stream.getvalue()))
        count=sum(c['cell_type']=='code' for c in nb['cells'][:nb['cells'].index(cell)+1])
        cell.update(execution_count=count,outputs=outputs)
        save_notebook(path,nb,mode='execution')
    finally:plt.show=old_show
    print(json.dumps(dict(atualizacao='somente apresentação; buscas não repetidas',
        perguntas_outlier=ns['OUTLIERS_CONTEXTO'].query_id.nunique(),ocorrencias_outlier=len(ns['OUTLIERS_CONTEXTO'])),ensure_ascii=False))


if __name__=='__main__':main()
