"""Pré-cálculo paralelo em staging; não escreve no SQLite usado pelo processo principal."""
from pathlib import Path
import sys,os,json,sqlite3,time,hashlib
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
import numpy as np,pyarrow.parquet as pq
from src.jurisprudencia import piloto_bge,audit

def main():
    import argparse
    parser=argparse.ArgumentParser();parser.add_argument('identidade');parser.add_argument('--mesclar',action='store_true');args=parser.parse_args()
    data=ROOT/'data/chunks/jurisprudencia/finalistas'/args.identidade;report=ROOT/'reports/jurisprudencia/finalistas'/args.identidade
    stage=data/'precalculo_paralelo';stage.mkdir(parents=True,exist_ok=True)
    dbpath=ROOT/'data/chunks/jurisprudencia/cache_bge'/(piloto_bge.REVISION+'_float32_8192.sqlite')
    if args.mesclar:
        db=sqlite3.connect(dbpath);records=[]
        for p in stage.glob('*.npz'):
            with np.load(p,allow_pickle=False) as item:
                vector=item['vector'];key=str(item['key']);view=json.loads(str(item['view']))
            assert vector.shape==(1024,) and np.isfinite(vector).all() and abs(np.linalg.norm(vector)-1)<1e-5
            old=db.execute('SELECT vector,view FROM embeddings WHERE hash=?',(key,)).fetchone()
            if old:
                assert np.allclose(np.frombuffer(old[0],dtype=np.float32),vector,atol=1e-5)
                assert json.loads(old[1])==view
            else:db.execute('INSERT INTO embeddings VALUES(?,?,?)',(key,vector.astype(np.float32).tobytes(),json.dumps(view)))
            records.append(dict(texto_sha256=key,vetor_sha256=hashlib.sha256(vector.tobytes()).hexdigest(),cache_preexistente=old is not None))
        db.commit();db.close();audit.write_json(report/'precalculo_paralelo_manifesto.json',dict(modelo=piloto_bge.MODEL,revisao=piloto_bge.REVISION,
            dtype='float32',threads_por_processo=4,normalizados=True,codigo_sha256=audit.hash_file(__file__),vetores=records))
        print('Vetores conferidos e mesclados:',len(records),flush=True);return
    import torch
    from sentence_transformers import SentenceTransformer
    torch.set_num_threads(4)
    rows=pq.read_table(data/'fixa_5000_o0.parquet').to_pylist()
    db=sqlite3.connect(dbpath);rows=[r for r in rows if r['tokens']>=4000 and db.execute('SELECT 1 FROM embeddings WHERE hash=?',(r['texto_sha256'],)).fetchone() is None];db.close()
    rows.sort(key=lambda r:r['texto_sha256']);model=SentenceTransformer(piloto_bge.MODEL,revision=piloto_bge.REVISION,local_files_only=True,device='cpu');model.max_seq_length=8192
    start=time.monotonic();done=0
    for r in rows:
        if (stage/'parar').exists():break
        path=stage/(r['texto_sha256']+'.npz')
        if path.exists():continue
        v=model.encode([r['texto']],batch_size=1,normalize_embeddings=True,convert_to_numpy=True,show_progress_bar=False)[0]
        assert v.shape==(1024,) and np.isfinite(v).all() and abs(np.linalg.norm(v)-1)<1e-5
        view=piloto_bge.encoder_view(r['texto'],model.tokenizer)
        np.savez_compressed(path,vector=v.astype(np.float32),key=np.array(r['texto_sha256']),view=np.array(json.dumps(view)))
        done+=1;audit.write_json(report/'progresso_precalculo.json',dict(total=len(rows),concluidos=done,segundos=time.monotonic()-start))
        print('Pré-cálculo longo:',done,'/',len(rows),flush=True)
    print('Staging concluído. Mesclar somente com o encoder principal parado.',flush=True)

if __name__=='__main__':main()
