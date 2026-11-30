"""Reconstrói contextos/métricas salvos sem repetir busca nem codificação."""
from pathlib import Path
from collections import defaultdict
import json,sys
import numpy as np,pandas as pd
import pyarrow.parquet as pq
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.jurisprudencia import audit,chunking,chunking_suporte as base,chunking_avancado as adv
from src.jurisprudencia import avaliacao_complementar as mod,relatorio_complementar as rendering
from src.jurisprudencia import teste_final_chunking as final
from src.jurisprudencia.notebook_preservation import sha
from transformers import AutoTokenizer


def main():
    report,data=rendering.locate(ROOT)
    cfg=json.loads((report/'configuracao.json').read_text(encoding='utf-8'))
    completed=json.loads((report/'concluido.json').read_text(encoding='utf-8'))
    protocol=json.loads((report/'protocolo_complementar.json').read_text(encoding='utf-8'))
    assert completed['protocolo_sha256']==audit.hash_file(report/'protocolo_complementar.json')
    assert protocol['configuracao_sha256']==audit.hash_file(report/'configuracao.json')
    assert protocol['gabarito_sha256']==audit.hash_file(report/'gabarito_snapshot.jsonl')
    assert protocol['corpus_sha256']==audit.hash_file(data/'documentos_base.parquet')
    for n,h in cfg['codigos'].items():assert audit.hash_file(ROOT/'src/jurisprudencia'/n)==h
    for n,h in protocol['indices'].items():assert audit.hash_file(data/(n+'.parquet'))==h
    oldprotocol=final.load_protocol(ROOT)
    assert oldprotocol['sha256']==cfg['protocolo_anterior_sha256']
    assert audit.hash_file(ROOT/'data/evaluation/jurisprudencia/teste_final_iniciado.json')==cfg['marcador_teste_anterior_sha256']
    assert cfg['finalistas']==oldprotocol['protocolo']['finalistas']
    assert audit.hash_file(ROOT/oldprotocol['protocolo']['arquivo_corpus'])==oldprotocol['protocolo']['corpus_sha256']
    for index in oldprotocol['protocolo']['indices']:
        oldrows=pq.read_table(ROOT/index['arquivo']).to_pylist()
        assert final.document_vector_fingerprint(ROOT,oldrows)==index['vetores_sha256']
    assert audit.hash_file(ROOT/'data/evaluation/jurisprudencia/perguntas_suporte.jsonl')==cfg['gabarito_ajuste_sha256']
    assert audit.hash_file(ROOT/'data/evaluation/jurisprudencia/perguntas_suporte_teste_final.jsonl')==cfg['gabarito_reservado_sha256']
    docs={d['registro_id']:d for d in pq.read_table(data/'documentos_base.parquet').to_pylist()}
    assert len(docs)==cfg['documentos_total']==35
    gold={q['query_id']:q for q in mod.read_jsonl(report/'gabarito_snapshot.jsonl')}
    eligible=[q for q in gold.values() if q.get('avaliacao','suporte_intervalos')=='suporte_intervalos']
    base.validate_questions(eligible,docs)
    assert len(eligible)==23
    for q in eligible:assert final.source_available(q,docs)
    tokenizer=AutoTokenizer.from_pretrained(cfg['modelo'],revision=cfg['revisao'],local_files_only=True,use_fast=True)
    assert base.sha(tokenizer.backend_tokenizer.to_str())==cfg['tokenizador_sha256']
    unitmap={}
    for index in protocol['indices']:
        rows=pq.read_table(data/(index+'.parquet')).to_pylist()
        mod.audit_units(rows,docs,tokenizer)
        unitmap[index]={r['chunk_id']:r for r in rows}
    frame=pd.read_csv(report/'cobertura.csv');parts=pd.read_csv(report/'contextos.csv')
    assert len(frame)==480 and frame.query_id.nunique()==30
    assert not frame.duplicated(['query_id','versao','recuperador','orcamento']).any()
    assert set(frame.orcamento)==set(adv.BUDGETS)
    assert set(frame.versao)=={'fixa_500_o100','paragrafo_janela_500'}
    assert len(list(report.glob('consulta_*.json')))==120
    grouped={k:v for k,v in parts.groupby(['query_id','versao','recuperador','orcamento'],sort=False)}
    checked=0
    for row in frame.to_dict('records'):
        key=(row['query_id'],row['versao'],row['recuperador'],row['orcamento'])
        chosen=[];text=[];seen=defaultdict(list)
        index='fixa_500_o100' if row['versao']=='fixa_500_o100' else '_paragrafo_index'
        for piece in grouped.get(key,pd.DataFrame()).to_dict('records'):
            d=docs[piece['registro_id']];a=int(piece['inicio']);b=int(piece['fim'])
            assert 0<=a<b<=len(d['texto'])
            assert all(b<=x or a>=y for x,y in seen[piece['registro_id']])
            seen[piece['registro_id']].append((a,b))
            unit=unitmap[index][piece['chunk_id']]
            assert unit['registro_id']==piece['registro_id']
            if index=='fixa_500_o100':assert unit['inicio']<=a<b<=unit['fim']
            text.append(d['texto'][a:b]);chosen.append(dict(piece,campo_texto=d['campo_texto']))
        used=chunking.token_count('\n\n'.join(text),tokenizer)
        assert used==row['tokens_utilizados'] and used<=row['orcamento']
        q=gold.get(row['query_id'])
        if q is not None and q.get('avaliacao','suporte_intervalos')=='suporte_intervalos':
            assert np.isclose(adv.support_fraction(q,chosen),row['cobertura'],atol=1e-12)
        else:assert pd.isna(row['cobertura'])
        checked+=1
    assert frame[frame.query_id.eq('juris_030')].cobertura.isna().all()
    pairs=mod.compare(frame,cfg['coorte_primaria']).sort_values(['coorte','recuperador']).reset_index(drop=True)
    saved=pd.read_csv(report/'bootstrap.csv').sort_values(['coorte','recuperador']).reset_index(drop=True)
    pd.testing.assert_frame_equal(pairs,saved,check_dtype=False,atol=1e-12)
    assert pairs[pairs.coorte.eq('reserva_ja_exposta')].n.eq(6).all()
    assert pairs[pairs.coorte.eq('ajuste_anterior')].n.eq(17).all()
    sensitivity=json.loads((report/'sensibilidade_equivalentes.json').read_text(encoding='utf-8'))
    assert not sensitivity['busca_reexecutada'] and not sensitivity['encoder_reexecutado'] and not sensitivity['corpus_alterado']
    assert sensitivity['gabarito_original_sha256']==protocol['gabarito_sha256']
    sgold={q['query_id']:q for q in mod.read_jsonl(report/'gabarito_sensibilidade_equivalentes.jsonl')}
    base.validate_questions([q for q in sgold.values() if q.get('avaliacao','suporte_intervalos')=='suporte_intervalos'],docs)
    sframe=pd.read_csv(report/'sensibilidade_equivalentes_cobertura.csv')
    for row in sframe[sframe.query_id.isin(sensitivity['perguntas_ampliadas'])].to_dict('records'):
        key=(row['query_id'],row['versao'],row['recuperador'],row['orcamento'])
        selected=[dict(piece,campo_texto=docs[piece['registro_id']]['campo_texto']) for piece in grouped.get(key,pd.DataFrame()).to_dict('records')]
        assert np.isclose(adv.support_fraction(sgold[row['query_id']],selected),row['cobertura'],atol=1e-12)
    for qid in set(gold)-set(sensitivity['perguntas_ampliadas']):assert gold[qid]==sgold[qid]
    preservation=json.loads((report/'preservacao_notebook.json').read_text(encoding='utf-8'))
    for n,h in preservation['arquivos_protegidos'].items():assert audit.hash_file(ROOT/n)==h
    book=json.loads((ROOT/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb').read_text(encoding='utf-8'))
    byid={c['id']:c for c in book['cells']}
    for ident,h in preservation['markdown_preexistente'].items():assert sha(json.dumps(byid[ident],ensure_ascii=False).encode())==h
    codes=[c for c in book['cells'] if c['cell_type']=='code']
    assert all(c['execution_count'] is not None for c in codes)
    assert not any(o.get('output_type')=='error' for c in codes for o in c['outputs'])
    plots=sum('image/png' in o.get('data',{}) for c in codes for o in c['outputs'])
    manifest=json.loads((report/'manifesto_resultados.json').read_text(encoding='utf-8'))
    for n,h in manifest['arquivos'].items():assert audit.hash_file(report/n)==h
    enc=json.loads((report/'execucao_encoder.json').read_text(encoding='utf-8'))
    assert enc['particao']=='complementar_pos_teste' and len(enc['consultas_codificadas'])==30
    result=dict(status='aprovado',corpus_documentos=len(docs),consultas=30,finalistas=2,recuperadores=2,
        checkpoints=120,contextos_reconstruidos=checked,gabaritos=23,gabaritos_coorte_principal=6,
        celulas_executadas=len(codes),graficos=plots,markdown_preservado=True,teste_anterior_preservado=True,
        notebook_sha256=audit.hash_file(ROOT/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb'))
    audit.write_json(report/'verificacao_execucao.json',result)
    print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
