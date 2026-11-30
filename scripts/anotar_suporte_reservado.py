"""Materializa sete anotações explícitas após o congelamento e antes da primeira busca final."""
from pathlib import Path
import json,re,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pyarrow.parquet as pq,pyarrow as pa
from src.jurisprudencia import teste_final_chunking as final,chunking_avancado as adv,chunking_suporte as base,audit

def reference(doc,spec):
    text=doc['texto'];start=spec['inicio'];end=spec['fim']
    if isinstance(start,int):a=start;b=end
    else:
        after=spec.get('apos',0)
        if isinstance(after,str):after=text.index(after)+len(after)
        before=spec.get('antes',len(text))
        if isinstance(before,str):before=text.index(before,after)
        pat=lambda s:r'\s+'.join(re.escape(x) for x in s.split())
        matches=list(re.finditer(pat(start),text[after:before]));assert len(matches)==1,(start,len(matches))
        a=after+matches[0].start();last=re.search(pat(end),text[a:before]);assert last,end
        b=a+last.end()
    return adv.original_reference(doc,a,b,spec.get('secao'))

def main():
    if (ROOT/'data/evaluation/jurisprudencia/teste_final_iniciado.json').exists():raise RuntimeError('Teste iniciado; gabaritos reservados não podem ser alterados.')
    frozen=final.load_protocol(ROOT);p=frozen['protocolo'];queries=final.reserved_for_annotation(ROOT);byid={q['query_id']:q for q in queries}
    declarations=ROOT/'data/evaluation/jurisprudencia/curadoria_teste_final/anotacoes.json'
    specs=json.loads(declarations.read_text(encoding='utf-8'));assert {s['query_id'] for s in specs}==set(byid) and len(specs)==7
    corpus={d['registro_id']:d for d in pq.read_table(ROOT/p['arquivo_corpus']).to_pylist()}
    index=p['indices'][next(i for i,f in enumerate(p['indices']) if f['indice']=='_paragrafo_index')]
    assert audit.hash_file(ROOT/index['arquivo'])==index['sha256']
    metadata={r['registro_id']:r for r in pq.read_table(ROOT/index['arquivo']).to_pylist()}
    docs={};gold=[];verified=set()
    def get_document(item):
        ident=item['registro_id'];field=item.get('campo_texto','inteiro_teor')
        if ident in docs:
            assert docs[ident]['texto_principal_campo']==field,'Não misture espaços de offsets de campos diferentes.'
            return docs[ident]
        if ident in corpus:
            d=dict(corpus[ident],texto_principal_campo=corpus[ident]['campo_texto'])
            for key in ('parent_arquivo','parent_sha256','tribunal','arquivo_id'):d[key]=metadata[ident][key]
        else:
            source=next(f for f in p['fontes_referencia'] if f['arquivo']==item['parent_arquivo'])
            if source['arquivo'] not in verified:
                assert audit.hash_file(ROOT/source['arquivo'])==source['sha256'];verified.add(source['arquivo'])
            rows=pq.read_table(ROOT/source['arquivo'],filters=[('registro_id','=',ident)]).to_pylist();assert len(rows)==1
            r=rows[0];text=r[field];assert isinstance(text,str) and text.strip()
            d=dict(registro_id=ident,texto=text,campo_texto=field,texto_principal_campo=field,
                parent_arquivo=source['arquivo'],parent_sha256=source['sha256'],tribunal=r.get('tribunal'),arquivo_id=source['arquivo_id'])
        assert d['texto_principal_campo']==field
        docs[ident]=d;return d
    for s in specs:
        q=byid[s['query_id']];mode=s.get('avaliacao','suporte_intervalos');groups=[]
        if mode=='suporte_intervalos':
            for group in s['alternativas']:
                groups.append([reference(get_document(item),item) for item in group])
            assert groups
        gold.append(dict(query_id=q['query_id'],pergunta=q['pergunta'],origem='jurisprudencia_real',avaliacao=mode,
            alternativas_suporte=groups,resposta_esperada=s['resposta_esperada'],
            curadoria='Referência anotada após congelar parâmetros/corpus e antes de executar as finalistas; fontes externas não são inseridas no índice.',
            limite=s.get('limite','Resposta circunscrita ao julgamento e ao recorte temporal da fonte, sem garantia universal.')))
    base.validate_questions([q for q in gold if q['avaliacao']=='suporte_intervalos'],docs)
    path=ROOT/'data/evaluation/jurisprudencia/perguntas_suporte_teste_final.jsonl'
    if path.exists():
        backup=declarations.parent/('gabarito_antes_'+audit.hash_file(path)+'.jsonl')
        if not backup.exists():backup.write_bytes(path.read_bytes())
    path.write_text(''.join(json.dumps(q,ensure_ascii=False)+'\n' for q in gold),encoding='utf-8')
    refpath=ROOT/'data/evaluation/jurisprudencia/referencias_teste_final.parquet'
    if docs:
        pq.write_table(pa.Table.from_pylist([{k:d.get(k) for k in ('registro_id','texto','campo_texto','texto_principal_campo','parent_arquivo','parent_sha256','tribunal','arquivo_id')} for d in docs.values()]),refpath,compression='zstd')
    else:
        schema=pa.schema([(k,pa.string()) for k in ('registro_id','texto','campo_texto','texto_principal_campo','parent_arquivo','parent_sha256','tribunal','arquivo_id')])
        pq.write_table(pa.Table.from_pylist([],schema=schema),refpath,compression='zstd')
    audit.write_json(declarations.parent/'manifesto_anotacao.json',dict(protocolo_sha256=frozen['sha256'],gabarito_sha256=audit.hash_file(path),
        perguntas=7,com_intervalos=sum(q['avaliacao']=='suporte_intervalos' for q in gold),referencias=len(docs),
        referencias_fora_indice=sum(ident not in corpus for ident in docs),referencias_sha256=audit.hash_file(refpath) if refpath.exists() else None))
    print('Sete perguntas anotadas; referências externas permanecem fora do índice.',flush=True)

if __name__=='__main__':main()
