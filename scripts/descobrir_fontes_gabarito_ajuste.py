"""Descoberta de candidatos, não criação automática de gabarito por score."""
from pathlib import Path
import heapq,json,sys,re

root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
from src.jurisprudencia import light_nlp,automatic_review,audit
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

patterns={
 'juris_002':[r'pejotiza|pessoa jur.dica',r'subordina',r'v.nculo',r'fraude|primazia da realidade|reconhec'],
 'juris_019':[r'equipara..o salarial',r'perfei..o t.cnica|identidade de fun..|mesma fun..|trabalho de igual valor'],
 'juris_023':[r'prescri..o bienal',r'dois anos',r'extin..o|t.rmino do contrato'],
}
_,review=automatic_review.load(root);_,pln=light_nlp.load(root)
index=pq.read_table(root/review['indice'],columns=['registro_id','candidato_consolidado','split_proposto']).to_pylist()
allowed={r['registro_id'] for r in index if r['candidato_consolidado'] and r['split_proposto']!='teste'}
heaps={q:[] for q in patterns};count=0
for f in pln['arquivos']:
 p=root/f['arquivo']
 if audit.hash_file(p)!=f['sha256']:raise ValueError('Shard alterado.')
 for batch in pq.ParquetFile(p).iter_batches(batch_size=128,columns=['registro_id','tribunal','inteiro_teor','texto_principal_campo'],use_threads=False):
  text=pc.fill_null(batch.column(2),'');low=pc.utf8_lower(text);n=pc.utf8_length(text)
  masks={}
  for q,regexes in patterns.items():
   mask=pc.and_(pc.greater_equal(n,1500),pc.less_equal(n,90000))
   for regex in regexes:mask=pc.and_(mask,pc.match_substring_regex(low,regex))
   if q=='juris_023':mask=pc.and_(mask,pc.invert(pc.match_substring_regex(low,r'microssistema|liquida..o individual|execu..o individual|prescri..o intercorrente')))
   masks[q]=mask.to_pylist()
  for i,ident in enumerate(batch.column(0).to_pylist()):
   if ident not in allowed or batch.column(3)[i].as_py()!='inteiro_teor':continue
   for q,mask in masks.items():
    if not mask[i]:continue
    content=text[i].as_py();lower=content.casefold()
    counts=sum(len(re.findall(regex,lower)) for regex in patterns[q])
    # Favorecer acórdãos compactos e com múltiplas evidências lexicais; ainda exige leitura.
    score=counts/(1+len(content)/18000)
    item=(score,ident,dict(query_id=q,registro_id=ident,tribunal=batch.column(1)[i].as_py(),arquivo_id=f['arquivo_id'],
          parent_arquivo=f['arquivo'],parent_sha256=f['sha256'],texto=content,caracteres=len(content)))
    if len(heaps[q])<6:heapq.heappush(heaps[q],item)
    elif item[:2]>heaps[q][0][:2]:heapq.heapreplace(heaps[q],item)
  count+=batch.num_rows
 print('Fonte',f['arquivo_id'],'registros lidos',count,'candidatos',{q:len(v) for q,v in heaps.items()},flush=True)
folder=root/'data/evaluation/jurisprudencia/curadoria_ajuste';folder.mkdir(parents=True,exist_ok=True)
rows=[item[2] for q,h in heaps.items() for item in sorted(h,reverse=True)]
(folder/'candidatos_prioritarios.jsonl').write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf-8')
audit.write_json(folder/'manifesto_descoberta.json',dict(codigo_sha256=audit.hash_file(__file__),indice_sha256=review['indice_sha256'],
    base_pln_sha256=pln['csv_sha256'],consultas=list(patterns),perguntas_finais_consultadas=False,
    observacao='Candidatos lexicais para leitura, não rótulos de relevância automáticos.'))
print('Candidatos gravados:',len(rows),flush=True)
