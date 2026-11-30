"""Localiza candidatos para leitura, sem anotar e sem consultar perguntas reservadas."""
from pathlib import Path
import sys,json,re,heapq
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pyarrow.parquet as pq
import pyarrow.compute as pc
from src.jurisprudencia import light_nlp,automatic_review,audit

def main():
    _,pln=light_nlp.load(ROOT);_,review=automatic_review.load(ROOT)
    allowed={r['registro_id'] for r in pq.read_table(ROOT/review['indice'],columns=['registro_id','candidato_consolidado','split_proposto']).to_pylist() if r['candidato_consolidado'] and r['split_proposto']!='teste'}
    patterns={
     '010':[r'rescis.o indireta',r'atraso.{0,30}salar|sal.ri.{0,30}atras'],
     '011':[r'rescis.o indireta',r'FGTS'],
     '012':[r'estabilidade',r'gravidez|gestante',r'desconhec|ci.ncia'],
     '013':[r'estabilidade',r'acident',r'118|378'],
     '014':[r'dispensa discriminat.ria',r'doen.a|443'],
     '017':[r'revista',r'bolsas|pertences|sacolas'],
     '026':[r'dispens',r'retalia..o'],
     '006':[r'teletrabalho|home.office',r'mensagem|whatsapp']}
    heaps={q:[] for q in patterns}
    for f in pln['arquivos']:
        # Fontes regionais privilegiam o próprio mérito. FGTS/TST será procurado também nas fontes TST.
        if f['arquivo_id'] not in ('f07','f08','f09','f10','f13','f15','f19'):continue
        for batch in pq.ParquetFile(ROOT/f['arquivo']).iter_batches(batch_size=128,columns=['registro_id','tribunal','inteiro_teor','texto_principal_campo']):
            text=pc.fill_null(batch.column(2),'');low=pc.utf8_lower(text);length=pc.utf8_length(text)
            for number,regexes in patterns.items():
                if f['arquivo_id'] in ('f13','f15','f19') and number!='011':continue
                mask=pc.and_(pc.greater_equal(length,1800),pc.less_equal(length,28000))
                for pat in regexes:mask=pc.and_(mask,pc.match_substring_regex(low,pat.lower()))
                for i,ok in enumerate(mask.to_pylist()):
                    if not ok:continue
                    ident=batch.column(0)[i].as_py()
                    if ident not in allowed or batch.column(3)[i].as_py()!='inteiro_teor':continue
                    t=text[i].as_py();score=sum(len(re.findall(p,t,re.I)) for p in regexes)/(1+len(t)/5000)
                    row=dict(query_id='juris_'+number,registro_id=ident,tribunal=batch.column(1)[i].as_py(),arquivo_id=f['arquivo_id'],
                        parent_arquivo=f['arquivo'],parent_sha256=f['sha256'],texto=t,texto_principal_campo='inteiro_teor')
                    item=(score,ident,row);h=heaps[number]
                    if len(h)<3:heapq.heappush(h,item)
                    elif item[:2]>h[0][:2]:heapq.heapreplace(h,item)
        print('Candidatos, fonte',f['arquivo_id'],flush=True)
    out=ROOT/'data/evaluation/jurisprudencia/curadoria_ajuste/candidatos_ampliacao.jsonl'
    out.write_text(''.join(json.dumps(x[2],ensure_ascii=False)+'\n' for h in heaps.values() for x in sorted(h,reverse=True)),encoding='utf-8')
    print('Candidatos por pergunta:',{q:len(h) for q,h in heaps.items()},flush=True)

if __name__=='__main__':main()
