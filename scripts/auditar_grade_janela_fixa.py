"""Confere tamanho, sobreposição medida e reconstrução por união dos intervalos."""
from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import numpy as np,pandas as pd,pyarrow.parquet as pq
from transformers import AutoTokenizer
from src.jurisprudencia import audit,chunking,chunking_avancado as adv

def main():
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('identidade');args=parser.parse_args()
    report=ROOT/'reports/jurisprudencia/finalistas'/args.identidade;data=ROOT/'data/chunks/jurisprudencia/finalistas'/args.identidade
    cfg=json.loads((report/'configuracao.json').read_text(encoding='utf-8'));source=ROOT/cfg['origem_dados']/'documentos_base.parquet'
    assert audit.hash_file(source)==cfg['corpus_sha256']
    docs={d['registro_id']:d['texto'] for d in pq.read_table(source).to_pylist()}
    tokenizer=AutoTokenizer.from_pretrained('BAAI/bge-m3',revision=cfg['revisao'],local_files_only=True,use_fast=True)
    records=[]
    for params in cfg['grade']:
        size=params['tamanho'];overlap=params['sobreposicao'];version=f'fixa_{size}_o{overlap}'
        rows=pq.read_table(data/(version+'.parquet')).to_pylist();measured=[]
        assert set(r['registro_id'] for r in rows)==set(docs)
        for ident,text in docs.items():
            pieces=sorted((r for r in rows if r['registro_id']==ident),key=lambda r:r['inicio'])
            assert adv.merge_ranges([(r['inicio'],r['fim']) for r in pieces])==[(0,len(text))]
            for r in pieces:
                assert r['texto']==text[r['inicio']:r['fim']]
                assert chunking.token_count(r['texto'],tokenizer)==r['tokens']<=size
            for a,b in zip(pieces,pieces[1:]):measured.append(chunking.token_count(text[b['inicio']:a['fim']],tokenizer) if b['inicio']<a['fim'] else 0)
        records.append(dict(versao=version,tamanho_alvo=size,sobreposicao_alvo=overlap,vetores_indice=len(rows),
            textos_unicos=len({r['texto_sha256'] for r in rows}),tokens_maximo=max(r['tokens'] for r in rows),
            sobreposicao_mediana=float(np.median(measured)),sobreposicao_p90=float(np.quantile(measured,.9)),
            sobreposicao_maxima=max(measured),reconstrucao_por_uniao='aprovada',
            razao_caracteres_indexados=sum(len(r['texto']) for r in rows)/sum(map(len,docs.values()))))
    frame=pd.DataFrame(records);frame.to_csv(report/'auditoria_grade.csv',index=False);audit.write_json(report/'auditoria_grade.json',records)
    print(frame.to_string(index=False))

if __name__=='__main__':main()
