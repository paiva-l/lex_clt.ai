"""Valida resultados já concluídos, sem codificar perguntas nem executar novas buscas."""
from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import numpy as np,pandas as pd,pyarrow.parquet as pq
from transformers import AutoTokenizer
from src.jurisprudencia import audit,chunking,chunking_suporte as base,chunking_avancado as adv
from src.jurisprudencia import finalistas_chunking as adjustment,teste_final_chunking as final,relatorio_finalistas as reporting

def main():
    report,pointer=reporting.locate(ROOT,'finalistas');reporting.verify_manifest(report)
    cfg=json.loads((report/'configuracao.json').read_text(encoding='utf-8'));assert cfg['codigo_sha256']==audit.hash_file(adjustment.__file__)
    assert cfg['gabarito_sha256']==audit.hash_file(report/'gabarito_ajuste_snapshot.jsonl')
    curve=pd.read_csv(report/'cobertura_ajuste.csv');assert curve.query_id.nunique()==23 and curve.versao.nunique()==14
    assert curve.groupby(['recuperador','versao','orcamento']).cobertura.count().eq(17).all()
    assert (curve.tokens_utilizados<=curve.orcamento).all()
    selected=json.loads((report/'finalistas_selecionadas.json').read_text(encoding='utf-8'))
    summary=pd.read_csv(report/'resumo_2500.csv')
    for family,prefix in [('fixa','fixa_'),('paragrafo_janela','paragrafo_janela_')]:
        expected=summary[(summary.recuperador=='BGE-M3')&summary.versao.str.startswith(prefix)].sort_values(
            ['cobertura_2500','vetores_indice','versao'],ascending=[False,True,True]).iloc[0]
        actual=next(s for s in selected if s['familia']==family)
        assert actual['versao']==expected.versao and abs(actual['cobertura_2500']-expected.cobertura_2500)<1e-12
    frozen=final.load_protocol(ROOT);p=frozen['protocolo'];assert p['finalistas']==selected
    assert not set(cfg['query_ids_ajuste'])&set(p['query_ids'])
    for f in p['indices']:
        assert audit.hash_file(ROOT/f['arquivo'])==f['sha256']
        assert final.document_vector_fingerprint(ROOT,pq.read_table(ROOT/f['arquivo']).to_pylist())==f['vetores_sha256']
    finalreport,_=reporting.locate(ROOT,'teste_final');reporting.verify_manifest(finalreport)
    fcfg=json.loads((finalreport/'configuracao.json').read_text(encoding='utf-8'));lock=json.loads((ROOT/'data/evaluation/jurisprudencia/teste_final_iniciado.json').read_text(encoding='utf-8'))
    assert fcfg['protocolo_sha256']==lock['protocolo_sha256']==frozen['sha256']
    assert audit.hash_file(finalreport/'gabarito_snapshot.jsonl')==lock['gabarito_sha256']==fcfg['gabarito_sha256']
    finalcurve=pd.read_csv(finalreport/'cobertura.csv');assert len(finalcurve)==7*2*4
    assert set(finalcurve.query_id)==set(p['query_ids']) and set(finalcurve.versao)=={s['versao'] for s in selected}
    assert finalcurve.groupby(['query_id','versao']).size().eq(4).all()
    assert (finalcurve.tokens_utilizados<=finalcurve.orcamento).all()
    assert len(list(finalreport.glob('consulta_*.json')))==14
    enc=json.loads((finalreport/'execucao_encoder.json').read_text(encoding='utf-8'))
    assert set(enc['consultas_codificadas'])==set(p['query_ids']) and enc['reserva_codificada'] is True
    assert audit.hash_file(ROOT/p['arquivo_corpus'])==p['corpus_sha256']
    docs={d['registro_id']:d for d in pq.read_table(ROOT/p['arquivo_corpus']).to_pylist()}
    gold=[json.loads(x) for x in (finalreport/'gabarito_snapshot.jsonl').read_text(encoding='utf-8').splitlines() if x.strip()];gold={q['query_id']:q for q in gold}
    refs=pq.read_table(ROOT/'data/evaluation/jurisprudencia/referencias_teste_final.parquet').to_pylist()
    reference_docs={i:dict(d,texto_principal_campo=d['campo_texto']) for i,d in docs.items()}
    reference_docs.update({d['registro_id']:dict(d,texto_principal_campo=d['campo_texto']) for d in refs})
    base.validate_questions([q for q in gold.values() if q.get('avaliacao','suporte_intervalos')=='suporte_intervalos'],reference_docs)
    tokenizer=AutoTokenizer.from_pretrained(p['modelo'],revision=p['revisao'],local_files_only=True,use_fast=True)
    contexts=pd.read_csv(finalreport/'contextos_2500.csv');primary=finalcurve[finalcurve.orcamento==2500].set_index(['query_id','versao'])
    checks=0
    for key,g in contexts.groupby(['query_id','versao'],sort=False):
        texts=[];rows=[];seen={}
        for r in g.itertuples():
            text=docs[r.registro_id]['texto'];assert 0<=r.inicio<r.fim<=len(text)
            intervals=seen.setdefault(r.registro_id,[])
            assert all(max(a,r.inicio)>=min(b,r.fim) for a,b in intervals)
            intervals.append((r.inicio,r.fim));texts.append(text[r.inicio:r.fim])
            rows.append(dict(registro_id=r.registro_id,campo_texto=docs[r.registro_id]['campo_texto'],inicio=r.inicio,fim=r.fim))
        assert chunking.token_count('\n\n'.join(texts),tokenizer)==primary.loc[key,'tokens_utilizados']
        q=gold[key[0]]
        if q.get('avaliacao','suporte_intervalos')=='suporte_intervalos':
            assert abs(adv.support_fraction(q,rows)-primary.loc[key,'cobertura'])<1e-10
            assert bool(primary.loc[key,'documento_suporte_no_corpus'])==final.source_available(q,docs)
        else:assert pd.isna(primary.loc[key,'cobertura'])
        checks+=1
    pairs=pd.read_csv(finalreport/'bootstrap_final.csv')
    if len(pairs):assert (pairs.vitorias+pairs.empates+pairs.derrotas==pairs.n).all() and pairs.seed.eq(adv.SEED).all()
    bookpath=ROOT/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb';book=json.loads(bookpath.read_text(encoding='utf-8'))
    code=[c for c in book['cells'] if c['cell_type']=='code'];assert all(c['execution_count'] is not None for c in code)
    assert not any(o.get('output_type')=='error' for c in code for o in c.get('outputs',[]))
    preservation=json.loads((ROOT/'reports/jurisprudencia/finalistas/preservacao_notebook.json').read_text(encoding='utf-8'))
    assert base.sha(json.dumps(book['cells'][0],ensure_ascii=False))==preservation['primeira_celula_sha256']
    result=dict(status='aprovado',configuracoes_fixas=7,configuracoes_paragrafo=7,perguntas_ajuste=23,gabaritos_ajuste=17,
        perguntas_teste_executadas=7,finalistas=2,checkpoints_teste=14,contextos_finais_reconstruidos=checks,
        corpus_documentos=len(docs),corpus_preservado=True,protocolo_sha256=frozen['sha256'],
        primeira_celula_preservada=True,celulas_executadas=len(code),
        graficos=sum('image/png' in o.get('data',{}) for c in code for o in c.get('outputs',[])),notebook_sha256=audit.hash_file(bookpath))
    audit.write_json(finalreport/'verificacao_execucao.json',result);print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
