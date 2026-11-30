"""Verifica artefatos concluídos e registra ambiente/modelos locais sem exibir textos."""
from pathlib import Path
from importlib.metadata import version
import json
import sys


def main():
    root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
    import pyarrow.parquet as pq
    from src.jurisprudencia import audit
    path=root/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb'
    book=json.loads(path.read_text(encoding='utf-8'))
    if book.get('metadata',{}).get('lexia_chunking_version')==3:
        import pandas as pd
        from src.jurisprudencia import chunking_avancado as advanced,perguntas_csv,cobertura_metricas
        pointer=json.loads((root/'reports/jurisprudencia/chunking_avancado/ativa.json').read_text(encoding='utf-8'))
        report=root/pointer['pasta_relatorios'];summary=json.loads((report/'resumo.json').read_text(encoding='utf-8'));config=summary['configuracao']
        assert config['codigo_avancado_sha256']==audit.hash_file(advanced.__file__)
        assert config['codigo_cobertura_sha256']==audit.hash_file(cobertura_metricas.__file__)
        assert config['codigo_sha256']==audit.hash_file(root/'src/jurisprudencia/chunking_suporte.py')
        queries,manifest=perguntas_csv.load(root);assert config['csv_perguntas_sha256']==manifest['original_sha256']
        code=[c for c in book['cells'] if c['cell_type']=='code']
        assert len({c['id'] for c in book['cells']})==len(book['cells'])
        assert all(c['execution_count'] is not None for c in code)
        assert not any(o.get('output_type')=='error' for c in code for o in c.get('outputs',[]))
        parts=config['divisao_perguntas'];allowed={r['query_id'] for r in parts if r['particao']==summary['particao_executada']}
        assert len(parts)==len(queries) and len({r['query_id'] for r in parts})==len(queries)
        assert summary['perguntas_particao_executada']==len(allowed)
        assert len(summary['resultados'])==6
        corpus=json.loads((report/'manifesto_corpus.json').read_text(encoding='utf-8'))
        assert audit.hash_file(root/corpus['arquivo'])==corpus['sha256']
        documents={r['registro_id']:r for r in pq.read_table(root/corpus['arquivo']).to_pylist()}
        for result in summary['resultados']:
            p=root/result['parquet'];assert audit.hash_file(p)==result['parquet_sha256']
            rows=pq.read_table(p).to_pylist();assert len(rows)==result['chunks']
            groups={}
            for row in rows:groups.setdefault(row['registro_id'],[]).append(row)
            assert set(groups)==set(documents)
            for ident,group in groups.items():
                assert ''.join(r['texto'] for r in sorted(group,key=lambda r:r['inicio']))==documents[ident]['texto']
            searches=json.loads((report/(result['versao']+'_buscas_csv.json')).read_text(encoding='utf-8'))
            assert {q['query_id'] for q in searches}==allowed
        curves=pd.read_csv(report/'suporte_por_pergunta_orcamento.csv')
        assert curves.tokens_utilizados.le(curves.orcamento).all()
        assert curves.suporte_fracao.dropna().between(0,1).all()
        assert curves.cobertura_T.equals(curves.suporte_fracao)
        primary=pd.read_csv(report/'cobertura_2500_resumo.csv')
        assert primary.orcamento.eq(2500).all()
        expected=curves[curves.orcamento.eq(2500)].groupby(['escopo','versao']).suporte_fracao.mean()
        observed=primary.set_index(['escopo','versao']).cobertura_media_2500
        pd.testing.assert_series_equal(observed.sort_index(),expected.sort_index(),check_names=False,check_dtype=False)
        evidence=json.loads((report/'fragmentacao_unidades_truncamento.json').read_text(encoding='utf-8'))
        assert all(row['taxa_truncamento_encoder_real'] is None for row in evidence)
        scope='jurisprudencia_ajuste' if summary['particao_executada']=='ajuste' else 'jurisprudencia_teste_final'
        assert set(curves[curves.escopo.eq(scope)].query_id)==allowed
        assert len(curves[curves.escopo.eq(scope)])==len(allowed)*6*4
        paired=pd.read_csv(report/'comparacao_pareada_bootstrap.csv')
        if not summary['perguntas_com_suporte']:assert paired[paired.escopo.eq(scope)].n.eq(0).all()
        valid=paired[paired.n.gt(0)]
        assert (valid.vitorias+valid.empates+valid.derrotas).eq(valid.n).all()
        assert all(r['vetores_gerados']==0 for r in summary['auditoria_unidades'])
        figures=sum('image/png' in o.get('data',{}) for c in code for o in c.get('outputs',[]))
        result=dict(status='aprovado',versao=3,notebook_sha256=audit.hash_file(path),celulas_executadas=len(code),
                    graficos_incorporados=figures,estrategias=6,documentos=len(documents),
                    perguntas_csv_total=len(queries),perguntas_ajuste_ou_final_executadas=len(allowed),
                    particao=summary['particao_executada'],teste_final_executado=summary['teste_final_executado'],
                    perguntas_reais_com_suporte=summary['perguntas_com_suporte'],linhas_curva=len(curves),
                    bootstrap_seed=summary['bootstrap_seed'],vetores_gerados_bm25=0)
        if any(c.get('id')=='v4_bge_resultados' for c in code):
            from src.jurisprudencia import piloto_bge
            pilot_pointer=json.loads((root/'reports/jurisprudencia/piloto_bge/ativa.json').read_text(encoding='utf-8'))
            pilot_report=root/pilot_pointer['pasta_relatorios']
            pilot_config=json.loads((pilot_report/'configuracao.json').read_text(encoding='utf-8'))
            assert pilot_config['codigo_sha256']==audit.hash_file(piloto_bge.__file__)
            pilot_gold=pilot_report/'gabarito_snapshot.jsonl'
            assert pilot_config['gabarito_sha256']==audit.hash_file(pilot_gold if pilot_gold.exists() else root/'data/evaluation/jurisprudencia/perguntas_suporte.jsonl')
            held=piloto_bge.freeze_guard(root,queries)
            assert not held.intersection(pilot_config['perguntas_avaliadas'])
            assert pilot_config['teste_final_executado'] is False
            for f in json.loads((pilot_report/'manifesto_resultados.json').read_text(encoding='utf-8'))['arquivos']:
                assert audit.hash_file(pilot_report/f['arquivo'])==f['sha256']
            vectors=json.loads((pilot_report/'manifesto_vetores.json').read_text(encoding='utf-8'))
            enc=json.loads((pilot_report/'execucao_encoder.json').read_text(encoding='utf-8'))
            assert len(vectors['entradas'])==enc['entradas_unicas']
            assert len({r['texto_sha256'] for r in vectors['entradas']})==len(vectors['entradas'])
            assert set(enc['consultas_codificadas'])==set(pilot_config['perguntas_avaliadas'])
            assert enc['reserva_codificada'] is False
            curve=pd.read_csv(pilot_report/'cobertura_por_pergunta.csv')
            assert curve.cobertura.between(0,1).all() and (curve.tokens_utilizados<=curve.orcamento).all()
            assert not set(curve.query_id)&held
            actual=json.loads((root/'reports/jurisprudencia/controles_dificeis/encoder_real/resultado.json').read_text(encoding='utf-8'))
            assert actual['input_ids_reais_conferidos'] and actual['input_ids_shape']==[1,8192]
            assert actual['truncado'] and actual['cobertura_apos_encoder']<actual['cobertura_antes']
            result['piloto_bge']=dict(status='aprovado',documentos=len(pilot_config['documentos']),
                perguntas_com_gabarito=curve.query_id.nunique(),entradas_vetorizadas_unicas=len(vectors['entradas']),
                consultas_codificadas=len(enc['consultas_codificadas']),dimensao=enc['dimensao'],
                reserva_codificada=False,truncamento_real_controle_confirmado=True)
        audit.write_json(report/'verificacao_execucao.json',result);print(json.dumps(result,ensure_ascii=False));return
    if book.get('metadata',{}).get('lexia_chunking_version')==2:
        pointer=json.loads((root/'reports/jurisprudencia/chunking_suporte/ativa.json').read_text(encoding='utf-8'))
        report=root/pointer['pasta_relatorios'];summary=json.loads((report/'resumo.json').read_text(encoding='utf-8'))
        assert summary['configuracao']['codigo_sha256']==audit.hash_file(root/'src/jurisprudencia/chunking_suporte.py')
        from src.jurisprudencia import perguntas_csv
        queries,query_manifest=perguntas_csv.load(root)
        assert summary['perguntas_csv_fornecidas']==len(queries)
        assert summary['configuracao']['codigo_leitura_csv_sha256']==audit.hash_file(perguntas_csv.__file__)
        code=[c for c in book['cells'] if c['cell_type']=='code']
        assert len({c['id'] for c in book['cells']})==len(book['cells'])
        assert all(c['execution_count'] is not None for c in code)
        assert not any(o.get('output_type')=='error' for c in code for o in c.get('outputs',[]))
        assert len(summary['resultados'])==3
        documents=[]
        for result in summary['resultados']:
            p=root/result['parquet'];assert audit.hash_file(p)==result['parquet_sha256']
            table=pq.read_table(p,columns=['registro_id','tokens'])
            assert table.num_rows==result['chunks']
            documents.append(set(table['registro_id'].to_pylist()))
            assert (report/(result['versao']+'.png')).is_file()
            if result['versao']=='janela_500':assert max(table['tokens'].to_pylist())<=500
            if not summary['perguntas_reais']:assert result['metricas_reais']['hit_suporte_5'] is None
            searches=json.loads((report/(result['versao']+'_buscas_csv.json')).read_text(encoding='utf-8'))
            assert len(searches)==len(queries)
            assert {q['query_id'] for q in queries}=={q['query_id'] for q in searches}
        assert documents[0]==documents[1]==documents[2]
        figures=sum('image/png' in o.get('data',{}) for c in code for o in c.get('outputs',[]))
        result=dict(status='aprovado',versao=2,notebook_sha256=audit.hash_file(path),
                    celulas_executadas=len(code),graficos_incorporados=figures,estrategias=3,
                    documentos=len(documents[0]),perguntas_reais_com_suporte=summary['perguntas_reais'],
                    perguntas_csv_consultadas=len(queries),
                    perguntas_legislacao_permitidas=summary['configuracao']['perguntas_legislacao_permitidas'],
                    ambiente={name:version(name) for name in ['numpy','pandas','pyarrow','matplotlib','transformers']})
        audit.write_json(report/'verificacao_execucao.json',result)
        print(json.dumps(result,ensure_ascii=False));return
    pointer=json.loads((root/'reports/jurisprudencia/chunking/ativa.json').read_text(encoding='utf-8'))
    report=root/pointer['pasta_relatorios']
    summary=json.loads((report/'resumo.json').read_text(encoding='utf-8'))
    path=root/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb'
    book=json.loads(path.read_text(encoding='utf-8'))
    code=[c for c in book['cells'] if c['cell_type']=='code']
    assert all(c['execution_count'] is not None for c in code)
    assert not any(o.get('output_type')=='error' for c in code for o in c.get('outputs',[]))
    calculation_source=report/'codigo_experimentos_executado.py'
    if not calculation_source.exists():calculation_source=root/'src/jurisprudencia/chunking.py'
    assert audit.hash_file(calculation_source)==summary['configuracao']['codigo_sha256']
    for result in summary['resultados']:
        p=root/result['parquet']
        assert audit.hash_file(p)==result['parquet_sha256']
        assert pq.ParquetFile(p).metadata.num_rows==result['chunks']
        assert (report/(result['estrategia']+'.png')).is_file()
    models=[]
    cache=Path.home()/'.cache/huggingface/hub'
    for name,weights in [('BAAI/bge-m3',False),('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2',True)]:
        repo=cache/('models--'+name.replace('/','--'))
        revision=(repo/'refs/main').read_text().strip()
        snapshot=repo/'snapshots'/revision
        assets=[]
        for p in sorted(snapshot.rglob('*')):
            if not p.is_file():continue
            if p.suffix=='.json' or p.name in ('sentencepiece.bpe.model','vocab.txt','tokenizer.model') or (weights and p.suffix in ('.safetensors','.bin')):
                assets.append(dict(arquivo=str(p.relative_to(snapshot)),sha256=audit.hash_file(p)))
        models.append(dict(modelo=name,revisao_local=revision,artefatos=assets))
    figures=sum('image/png' in o.get('data',{}) for c in code for o in c.get('outputs',[]))
    result=dict(notebook_sha256=audit.hash_file(path),celulas_executadas=len(code),graficos_incorporados=figures,
                estrategias=len(summary['resultados']),documentos_amostra=summary['documentos_amostra'],
                ambiente={name:version(name) for name in ['numpy','pandas','pyarrow','matplotlib','transformers','sentence-transformers','torch']},
                modelos_locais=models,status='aprovado')
    audit.write_json(report/'verificacao_execucao.json',result)
    print(json.dumps({k:result[k] for k in ('celulas_executadas','graficos_incorporados','estrategias','documentos_amostra','status')},ensure_ascii=False))


if __name__=='__main__':main()
