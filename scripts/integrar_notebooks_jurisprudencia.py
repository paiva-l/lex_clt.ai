"""Integração solicitada dos notebooks atuais 04/05 ao 03; originais arquivados."""
from pathlib import Path
from datetime import datetime,timezone
import json,sys,shutil,time,uuid,copy


def main():
    root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
    from src.jurisprudencia.notebook_preservation import NAMES,snapshot,sha,save_notebook
    from src.jurisprudencia.notebook_integration import TARGET,load_state,compose,rewrite_references
    directory=root/'notebooks/02_jurisprudencia'
    if load_state(root):print('A integração já está registrada:',directory/TARGET);return
    backup,manifest=snapshot(root)
    hashes={e['arquivo']:e['sha256'] for e in manifest['arquivos']}
    originals={name:(directory/name).read_bytes() for name in NAMES}
    if any(sha(data)!=hashes[name] for name,data in originals.items()):raise RuntimeError('Edição concorrente detectada.')
    books={name:json.loads(originals[name].decode('utf-8-sig')) for name in NAMES[2:]}
    integrated,trace=compose(books)
    # Toda célula original tem correspondência, incluindo explicações corrigidas.
    if len(trace)!=sum(len(b['cells']) for b in books.values()):raise ValueError('Conteúdo de origem não mapeado.')
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    archive=(directory/'historico'/('pre_integracao_'+stamp)).resolve()
    if not archive.is_relative_to(directory.resolve()/'historico'):raise ValueError('Destino histórico inválido.')
    archive.mkdir(parents=True,exist_ok=False)
    save_notebook(directory/TARGET,integrated,integration_source_sha256=hashes[TARGET])
    links_changed=[]
    for name in NAMES[:2]:
        path=directory/name;nb=json.loads(originals[name].decode('utf-8-sig'));changed=False
        for c in nb['cells']:
            if c['cell_type']=='markdown':
                before=''.join(c['source']) if isinstance(c['source'],list) else c['source']
                after=rewrite_references(before,name)
                if before!=after:c['source']=after.splitlines(keepends=True);changed=True
            for output in c.get('outputs',[]):
                for key in ('text/markdown','text/plain','text/html'):
                    value=output.get('data',{}).get(key)
                    if isinstance(value,str):
                        after=rewrite_references(value,name)
                        if after!=value:output['data'][key]=after;changed=True
        if changed:
            tmp=path.with_name(path.name+'.integracao.'+uuid.uuid4().hex+'.tmp')
            tmp.write_text(json.dumps(nb,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            for attempt in range(20):
                if sha(path.read_bytes())!=hashes[name]:raise RuntimeError('Arquivo editado durante a atualização de links.')
                try:tmp.replace(path);break
                except PermissionError:
                    if attempt==19:raise
                    time.sleep(.5)
            links_changed.append(name)
    historical={}
    for name in NAMES[3:]:
        source=(directory/name).resolve();destination=(archive/name).resolve()
        if source.parent!=directory.resolve() or destination.parent!=archive or not source.is_file() or destination.exists():raise ValueError('Movimentação fora do escopo autorizado.')
        if sha(source.read_bytes())!=hashes[name]:raise RuntimeError('Origem editada durante a integração.')
        shutil.move(str(source),str(destination))
        if sha(destination.read_bytes())!=hashes[name]:raise ValueError('Histórico diverge do original.')
        historical[name]=str(destination.relative_to(root))
    report=root/'reports/jurisprudencia/integracao_notebooks'/stamp;report.mkdir(parents=True,exist_ok=False)
    details=dict(integrado_em_utc=datetime.now(timezone.utc).isoformat(),destino=TARGET,
        backup_pre_integracao=str(backup.relative_to(root)),hashes_origem=hashes,historico=historical,
        celulas=trace,celulas_novas=['roteiro_integrado','ancora_ori05','ancora_rev04'],links_ajustados=links_changed,
        politica='Todos os corpos Markdown e códigos atuais preservados; títulos numerados e referências locais ajustados para integração.')
    (report/'manifesto.json').write_text(json.dumps(details,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    state=dict(estado='concluido',destino=TARGET,historico=historical,manifesto=str((report/'manifesto.json').relative_to(root)),prefixos={NAMES[3]:'rev04_',NAMES[4]:'ori05_'})
    (directory/'integracao.json').write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print('Integrado:',directory/TARGET)
    print('Células preservadas:',len(trace),'| células de código:',sum(c['cell_type']=='code' for c in integrated['cells']))
    print('Originais:',archive)
    print('Manifesto:',report/'manifesto.json')


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8');main()
