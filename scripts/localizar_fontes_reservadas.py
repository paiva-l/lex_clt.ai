"""Busca de fontes para anotação, após congelamento; não é execução das finalistas."""
from pathlib import Path
import sys,re,json,heapq
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pyarrow.parquet as pq,pyarrow.compute as pc
from src.jurisprudencia import teste_final_chunking as final,audit

def main():
    p=final.load_protocol(ROOT)['protocolo'];final.reserved_for_annotation(ROOT)
    patterns={
      '008':[r'justa causa',r'des.dia',r'faltas',r'duas|02|2'],
      '009':[r'justa causa',r'grada..o|gradua..o',r'advert.ncia|suspens.o'],
      '015':[r'danos? mora[il]s|ass.dio moral',r'xing|palavr.o|ofens|humilha',r'indeniza..o'],
      '016':[r'ass.dio moral',r'metas',r'amea.a|abusiv|humilha'],
      '021':[r'por fora|extrafolha|extra.folha',r'fgts',r'f.rias'],
      '025':[r'in itinere',r'13.467|reforma',r'11.11.2017|11/11/2017|58']}
    heaps={k:[] for k in patterns}
    for f in p['fontes_referencia']:
        if f['arquivo_id'] not in ('f07','f08','f09','f10'):continue
        path=ROOT/f['arquivo'];assert audit.hash_file(path)==f['sha256']
        for batch in pq.ParquetFile(path).iter_batches(batch_size=128,columns=['registro_id','tribunal','inteiro_teor','texto_principal_campo']):
            text=pc.fill_null(batch.column(2),'');low=pc.utf8_lower(text);length=pc.utf8_length(text)
            for qid,regexes in patterns.items():
                mask=pc.and_(pc.greater_equal(length,2000),pc.less_equal(length,30000))
                for pat in regexes:mask=pc.and_(mask,pc.match_substring_regex(low,pat.lower()))
                for i,ok in enumerate(mask.to_pylist()):
                    if not ok or batch.column(3)[i].as_py()!='inteiro_teor':continue
                    ident=batch.column(0)[i].as_py();t=text[i].as_py()
                    score=sum(len(re.findall(pat,t,re.I)) for pat in regexes)/(1+len(t)/6000)
                    row=dict(query_id='juris_'+qid,registro_id=ident,texto=t,tribunal=batch.column(1)[i].as_py(),
                        campo_texto='inteiro_teor',parent_arquivo=f['arquivo'],parent_sha256=f['sha256'],arquivo_id=f['arquivo_id'])
                    item=(score,ident,row);h=heaps[qid]
                    if len(h)<3:heapq.heappush(h,item)
                    elif item[:2]>h[0][:2]:heapq.heapreplace(h,item)
        print('Fontes reservadas, corpus de referência:',f['arquivo_id'],flush=True)
    folder=ROOT/'data/evaluation/jurisprudencia/curadoria_teste_final';folder.mkdir(parents=True,exist_ok=True)
    (folder/'candidatos.jsonl').write_text(''.join(json.dumps(x[2],ensure_ascii=False)+'\n' for h in heaps.values() for x in sorted(h,reverse=True)),encoding='utf-8')
    print('Candidatos para leitura, não gabaritos:',{q:len(h) for q,h in heaps.items()},flush=True)

if __name__=='__main__':main()
