from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.jurisprudencia import audit,chunking_definitivo as chunks,embeddings_relatorio as panel


def main():
    s=panel.state(ROOT);p=s['preflight']
    assert p['compatibilidade_legislacao']['status']=='compativel_na_prova_numerica'
    assert not p['compatibilidade_legislacao']['corpus_legislacao_regravado'] and not p['corpus_vetorizado']
    assert p['backbone']['dimensao']==1024 and p['backbone']['normalizacao_l2']
    assert chunks.canonical(p['backbone'])==p['backbone_sha256']
    manifest=ROOT/'reports/legislacao/pgvector/D_paragrafo_completo/manifesto_importacao.json'
    assert audit.hash_file(manifest)==p['compatibilidade_legislacao']['manifesto_legislacao_sha256']
    policy=s['politica_execucao'];assert policy['corpus_chunking']==s['chunking']['identity']
    if s['chunking']['progress']['documentos_restantes']:
        assert not s.get('configuracao'), 'Embeddings de corpus não devem iniciar antes do chunking validado.'
    path=ROOT/'notebooks/02_jurisprudencia/06_embeddings_indexacao_jurisprudencia.ipynb'
    book=json.loads(path.read_text(encoding='utf-8'));codes=[c for c in book['cells'] if c['cell_type']=='code']
    assert len(codes)==8 and all(c['execution_count'] is not None for c in codes)
    assert not any(o.get('output_type')=='error' for c in codes for o in c['outputs'])
    assert any('image/png' in o.get('data',{}) for c in codes for o in c['outputs'])
    assert any('EXECUTAR_ETAPA_06=False' in ''.join(c['source']) for c in codes)
    previous=json.loads((ROOT/'reports/jurisprudencia/decisao_chunking_verificacao.json').read_text(encoding='utf-8'))
    assert audit.hash_file(ROOT/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb')==previous['notebook_atual_sha256']
    result=dict(status='aprovado',notebook_06_sha256=audit.hash_file(path),celulas_executadas=len(codes),
        compatibilidade_legislacao=True,estado_recurso=policy['estado'],estado_05=s['chunking']['progress']['status'],
        geracao_integral_06_iniciada=bool(s.get('configuracao')),notebook_04_preservado=True)
    chunks.atomic_json(s['folder']/'verificacao_notebook_06.json',result);print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
