"""Sensibilidade pós-inspeção: não altera corpus, ranking, gabarito ou métrica primária."""
from pathlib import Path
import copy,json,re,sys
import pandas as pd,pyarrow.parquet as pq
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.jurisprudencia import audit,chunking_suporte as base,chunking_avancado as adv
from src.jurisprudencia import avaliacao_complementar as experiment,relatorio_complementar as rendering


def main():
    report,data=rendering.locate(ROOT)
    assert (report/'concluido.json').exists()
    docs={d['registro_id']:d for d in pq.read_table(data/'documentos_base.parquet').to_pylist()}
    original=experiment.read_jsonl(report/'gabarito_snapshot.jsonl');gold={q['query_id']:copy.deepcopy(q) for q in original}
    def ref(prefix,start,end):
        doc=next(d for i,d in docs.items() if i.startswith(prefix))
        pattern=lambda s:r'\s+'.join(re.escape(x) for x in s.split())
        matches=list(re.finditer(pattern(start),doc['texto']));assert len(matches)==1
        a=matches[0].start();m=re.search(pattern(end),doc['texto'][a:]);assert m,end
        return adv.original_reference(doc,a,a+m.end(),'fundamentacao')
    additions={
        'juris_016':[[ref('9a53b','Restou comprovado, outrossim, que havia uma cobrança excessiva',
            'práticas humilhantes e vexatórias para o trabalhador.')]],
        'juris_021':[
            [ref('fb742','Os reflexos das comissões sobre 13ºsalários, férias e FGTS já foram deferidos',
                 'conforme inteligência da OJ 394 do C. TST.')],
            [ref('fb742','Como visto no capítulo 2.2.1, o Juízo',
                 'bem como os reflexos em aviso prévio, 13º salários e férias + 1/3, FGTS e multa fundiária de 40%.')]
        ]}
    for qid,groups in additions.items():gold[qid]['alternativas_suporte'].extend(groups)
    base.validate_questions([q for q in gold.values() if q.get('avaliacao','suporte_intervalos')=='suporte_intervalos'],docs)
    path=report/'gabarito_sensibilidade_equivalentes.jsonl'
    path.write_text(''.join(json.dumps(gold[q['query_id']],ensure_ascii=False)+'\n' for q in original),encoding='utf-8')
    curves=pd.read_csv(report/'cobertura.csv');parts=pd.read_csv(report/'contextos.csv')
    grouped={key:g for key,g in parts.groupby(['query_id','versao','recuperador','orcamento'])}
    changed=[]
    for row in curves.to_dict('records'):
        qid=row['query_id'];r=dict(row,cobertura_gabarito_original=row['cobertura'])
        if qid in additions:
            selected=[]
            key=(qid,row['versao'],row['recuperador'],row['orcamento'])
            for s in grouped.get(key,pd.DataFrame()).to_dict('records'):
                selected.append(dict(s,campo_texto=docs[s['registro_id']]['campo_texto']))
            r['cobertura']=adv.support_fraction(gold[qid],selected)
        changed.append(r)
    frame=pd.DataFrame(changed);frame.to_csv(report/'sensibilidade_equivalentes_cobertura.csv',index=False)
    cfg=json.loads((report/'configuracao.json').read_text(encoding='utf-8'))
    primary=frame[(frame.coorte=='reserva_ja_exposta')&frame.orcamento.eq(2500)&frame.cobertura.notna()]
    primary.groupby(['recuperador','versao']).agg(cobertura_2500=('cobertura','mean'),perguntas=('query_id','size')).reset_index().to_csv(report/'sensibilidade_equivalentes_resumo.csv',index=False)
    experiment.compare(frame,cfg['coorte_primaria']).to_csv(report/'sensibilidade_equivalentes_bootstrap.csv',index=False)
    audit.write_json(report/'sensibilidade_equivalentes.json',dict(tipo='análise pós-inspeção; não pré-especificada; não é novo teste',
        perguntas_ampliadas=list(additions),novas_alternativas=3,
        motivo='As perguntas são genéricas e o corpus inclui outros acórdãos relevantes. Gabarito de um documento não é julgamento exaustivo de relevância.',
        ressalva='As alternativas confirmam o núcleo jurídico; datas e fatos específicos da resposta exemplificativa original não se transferem para outro processo.',
        gabarito_original_sha256=audit.hash_file(report/'gabarito_snapshot.jsonl'),
        gabarito_sensibilidade_sha256=audit.hash_file(path),codigo_sha256=audit.hash_file(__file__),
        busca_reexecutada=False,encoder_reexecutado=False,corpus_alterado=False))
    print(pd.read_csv(report/'sensibilidade_equivalentes_resumo.csv').to_string(index=False))

if __name__=='__main__':main()
