"""Executa o notebook de experimentos com saídas e figuras, sem chamadas externas."""
from pathlib import Path
import base64
import io
import json
import sys
from contextlib import redirect_stdout


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    root=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(root))
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import IPython.display as ipd
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--retomar-relatorios',help='Pasta de experimentos completos para revalidar e consolidar.')
    parser.add_argument('--teste-final',action='store_true',help='Avaliar uma única vez a partição final; exige gabarito e protocolo congelado.')
    parser.add_argument('--congelar-protocolo',action='store_true',help='Congelar o protocolo após uma execução completa de ajuste.')
    parser.add_argument('--somente-prefixo',help='Executar somente células independentes cujos IDs começam com este prefixo.')
    parser.add_argument('--ignorar-prefixo',help='Preservar as saídas das células cujos IDs começam com este prefixo.')
    args=parser.parse_args()
    if args.teste_final and args.congelar_protocolo:parser.error('Congele após o ajuste; execute o teste final em outro comando.')
    if args.retomar_relatorios:
        from src.jurisprudencia import chunking,chunking_resume
        from types import SimpleNamespace
        # Substituições somente no namespace do notebook; o módulo original permanece intacto.
        api=SimpleNamespace(**{k:getattr(chunking,k) for k in dir(chunking) if not k.startswith('__')})
        api.prepare=lambda root,max_docs:chunking_resume.prepare(root,args.retomar_relatorios)
        api.experiment=chunking_resume.experiment
    path=root/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb'
    original=path.read_bytes(); nb=json.loads(original); namespace={'__name__':'__main__','AVALIAR_TESTE_FINAL':args.teste_final}
    if (args.teste_final or args.congelar_protocolo) and nb.get('metadata',{}).get('lexia_chunking_version')!=3:
        raise ValueError('O congelamento e a reserva final exigem o protocolo avançado do notebook.')
    if args.retomar_relatorios and nb.get('metadata',{}).get('lexia_chunking_version') in (2,3):
        raise ValueError('A versão de suporte usa outro protocolo; não reutilize relatórios das estratégias anteriores.')
    display_original,show_original=ipd.display,plt.show
    try:
        count=max((c.get('execution_count') or 0 for c in nb['cells']),default=0) if args.somente_prefixo else 0
        for cell in nb['cells']:
            if cell['cell_type']!='code': continue
            if args.somente_prefixo and not cell['id'].startswith(args.somente_prefixo):continue
            if args.ignorar_prefixo and cell['id'].startswith(args.ignorar_prefixo):continue
            count+=1; outputs=[]
            def display(*items,**kwargs):
                for value in items:
                    data={'text/plain':str(value)}
                    if type(value).__name__=='Markdown': data['text/markdown']=value.data
                    elif hasattr(value,'_repr_png_') and value._repr_png_():
                        png=value._repr_png_()
                        data['image/png']=base64.b64encode(png).decode() if isinstance(png,bytes) else png
                    elif hasattr(value,'_repr_html_'):
                        html=value._repr_html_()
                        if html:data['text/html']=html
                    outputs.append(dict(output_type='display_data',data=data,metadata={}))
            def show(*args,**kwargs):
                for n in plt.get_fignums():
                    buf=io.BytesIO();plt.figure(n).savefig(buf,format='png',dpi=110)
                    outputs.append(dict(output_type='display_data',metadata={},data={'image/png':base64.b64encode(buf.getvalue()).decode(),'text/plain':'Gráfico do experimento de chunking'}))
                plt.close('all')
            ipd.display,plt.show=display,show
            stream=io.StringIO(); print('Executando:',cell['id'],flush=True)
            with redirect_stdout(stream): exec(compile(''.join(cell['source']),cell['id'],'exec'),namespace)
            if args.retomar_relatorios and cell['id']=='imports_chunking':namespace['chunking']=api
            if stream.getvalue(): outputs.insert(0,dict(output_type='stream',name='stdout',text=stream.getvalue()))
            cell.update(execution_count=count,outputs=outputs)
            if path.read_bytes()!=original:raise RuntimeError('Notebook editado durante a execução; versão atual preservada.')
            from src.jurisprudencia.notebook_preservation import save_notebook
            save_notebook(path,nb,mode='execution')
            original=path.read_bytes()
        # Não sobrescrever edições realizadas durante a execução.
        if path.read_bytes()!=original: raise RuntimeError('Notebook editado durante a execução; resultados não sobrescritos.')
        from src.jurisprudencia.notebook_preservation import save_notebook
        save_notebook(path,nb,mode='execution')
        print('Notebook salvo:',path,flush=True)
        if args.congelar_protocolo:
            from src.jurisprudencia.chunking_avancado import freeze
            print('Protocolo congelado:',freeze(namespace['STATE']),flush=True)
    finally: ipd.display,plt.show=display_original,show_original


if __name__=='__main__': main()
