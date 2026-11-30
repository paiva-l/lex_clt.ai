"""Verifica fonte, intervalos entregues, orçamento, pareamento e isolamento da reserva."""
from pathlib import Path
import sys,json
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import numpy as np,pandas as pd,pyarrow.parquet as pq
from transformers import AutoTokenizer
from src.jurisprudencia import audit,chunking,chunking_suporte as base,chunking_avancado as adv
from src.jurisprudencia import contexto_centrado,experimento_orcamento as exp,relatorio_orcamento as reporting,piloto_bge,perguntas_csv

def main():
    report,data=reporting.locate(ROOT);config=json.loads((report/'configuracao.json').read_text(encoding='utf-8'))
    assert config['codigo_sha256']==audit.hash_file(exp.__file__)
    assert config['contexto_codigo_sha256']==audit.hash_file(contexto_centrado.__file__)
    assert config['gabarito_sha256']==audit.hash_file(report/'gabarito_snapshot.jsonl')
    for item in json.loads((report/'manifesto_resultados.json').read_text(encoding='utf-8'))['arquivos']:
        assert audit.hash_file(report/item['arquivo'])==item['sha256']
    manifest=json.loads((report/'manifesto_corpus.json').read_text(encoding='utf-8'))
    assert audit.hash_file(ROOT/manifest['arquivo'])==manifest['sha256']
    docs={d['registro_id']:dict(d,texto_principal_campo=d['campo_texto']) for d in pq.read_table(data/'documentos_base.parquet').to_pylist()}
    for d in config['documentos']:assert base.sha(docs[d['registro_id']]['texto'])==d['sha256']
    gold=[json.loads(x) for x in (report/'gabarito_snapshot.jsonl').read_text(encoding='utf-8').splitlines() if x.strip()]
    base.validate_questions(gold,docs);gold={q['query_id']:q for q in gold}
    queries,_=perguntas_csv.load(ROOT);held=piloto_bge.freeze_guard(ROOT,queries)
    assert len(held)==7 and not held.intersection(config['consultas_executadas'])
    curve=pd.read_csv(report/'cobertura.csv');assert curve.query_id.nunique()==23
    assert not set(curve.query_id)&held and set(curve.orcamento)==set(adv.BUDGETS)
    assert curve.groupby(['query_id','recuperador','versao']).size().eq(4).all()
    assert (curve.tokens_utilizados<=curve.orcamento).all() and curve.cobertura.dropna().between(0,1).all()
    assert set(curve.loc[curve.cobertura.notna(),'query_id'])==set(gold)
    assert curve.groupby(['recuperador','versao','orcamento']).cobertura.count().eq(17).all()
    tokenizer=AutoTokenizer.from_pretrained('BAAI/bge-m3',revision=piloto_bge.REVISION,local_files_only=True,use_fast=True)
    parts=pd.read_csv(report/'intervalos_contexto_2500.csv');checks=0
    primary=curve[curve.orcamento==2500].set_index(['query_id','recuperador','versao'])
    for key,g in parts.groupby(['query_id','recuperador','versao'],sort=False):
        selected=[];seen={};texts=[]
        for r in g.itertuples():
            assert 0<=r.inicio<r.fim<=len(docs[r.registro_id]['texto'])
            ranges=seen.setdefault(r.registro_id,[])
            assert all(max(a,r.inicio)>=min(b,r.fim) for a,b in ranges)
            ranges.append((r.inicio,r.fim));text=docs[r.registro_id]['texto'][r.inicio:r.fim];texts.append(text)
            selected.append(dict(registro_id=r.registro_id,campo_texto=docs[r.registro_id]['campo_texto'],inicio=r.inicio,fim=r.fim))
        used=chunking.token_count('\n\n'.join(texts),tokenizer)
        assert used==primary.loc[key,'tokens_utilizados'] and used<=2500
        if key[0] in gold:assert abs(adv.support_fraction(gold[key[0]],selected)-primary.loc[key,'cobertura'])<1e-10
        checks+=1
    paired=pd.read_csv(report/'bootstrap_pareado.csv')
    assert (paired.vitorias+paired.empates+paired.derrotas==paired.n).all()
    assert set(paired.n)=={8,17} and paired.seed.eq(adv.SEED).all() and paired.replicas.eq(2000).all()
    trunc=pd.read_csv(report/'truncamento_secao_real.csv')
    long=trunc[trunc.escopo=='auditoria_ampla_secoes_longas']
    assert len(long)==7 and long.truncado.all() and long.tokens_encoder.eq(8192).all()
    assert (long.inicio_descartado>long.inicio).all() and (long.inicio_descartado<long.fim).all()
    # Este relatório é uma fotografia do ajuste; uma avaliação reservada posterior não o invalida.
    notebook=ROOT/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb'
    book=json.loads(notebook.read_text(encoding='utf-8'));code=[c for c in book['cells'] if c['cell_type']=='code']
    assert all(c['execution_count'] is not None for c in code)
    assert not any(o.get('output_type')=='error' for c in code for o in c.get('outputs',[]))
    preserved=json.loads((ROOT/'reports/jurisprudencia/orcamento_centrado/preservacao_notebook.json').read_text(encoding='utf-8'))
    assert base.sha(json.dumps(book['cells'][0],ensure_ascii=False))==preserved['primeira_celula_sha256']
    result=dict(status='aprovado',consultas_ajuste=23,gabaritos=17,reservadas=7,corpus_documentos=len(docs),
        configuracoes=13,contextos_2500_reconstruidos=checks,secoes_longas_codificadas=7,
        contexto_usa_mais_de_cinco_unidades=int(curve[curve.orcamento==2500].unidades_distintas.gt(5).sum()),
        intervalos_sem_sobreposicao=True,bootstrap_pareado_conferido=True,primeira_celula_preservada=True,
        celulas_executadas=len(code),graficos=sum('image/png' in o.get('data',{}) for c in code for o in c.get('outputs',[])),
        notebook_sha256=audit.hash_file(notebook),teste_final_executado=False,
        estado_atual_reserva='avaliacao_final_iniciada' if (ROOT/'data/evaluation/jurisprudencia/teste_final_iniciado.json').exists() else 'reservada')
    audit.write_json(report/'verificacao_execucao.json',result);print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
