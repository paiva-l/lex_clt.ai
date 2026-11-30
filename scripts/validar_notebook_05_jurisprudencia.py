"""Valida saídas do notebook 05 sem confundir lotes parciais com corpus concluído."""
from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.jurisprudencia import audit,chunking_definitivo as pipeline,chunking_definitivo_relatorio as panel


def main():
    state=panel.load(ROOT);c=state['config'];p=state['progress']
    assert c['codigo_sha256']==audit.hash_file(pipeline.__file__)
    assert c['splitter_sha256']==audit.hash_file(pipeline.chunking.__file__)
    assert audit.hash_file(ROOT/c['indice_arquivo'])==c['indice_sha256']
    assert c['tamanho_tokens']==500 and c['sobreposicao_tokens']==100
    assert c['documentos_esperados']==456750 and c['corpus_entrada']==609872
    assert not p['embeddings_gerados'] and not p['indexacao_vetorial_executada']
    cp=[json.loads(f.read_text(encoding='utf-8')) for f in state['report'].glob('lote_*.json')]
    assert all(s['configuracao_sha256']==state['identity'] and s['tokens_max']<=500 for s in cp)
    assert sum(s['documentos'] for s in cp)>=p['documentos_processados']
    verified=panel.verify_samples(ROOT,limit=3)
    path=ROOT/'notebooks/02_jurisprudencia/05_chunking_definitivo_jurisprudencia.ipynb'
    book=json.loads(path.read_text(encoding='utf-8'));codes=[s for s in book['cells'] if s['cell_type']=='code']
    assert len(codes)==8 and all(s['execution_count'] is not None for s in codes)
    assert not any(o.get('output_type')=='error' for s in codes for o in s['outputs'])
    assert any('image/png' in o.get('data',{}) for s in codes for o in s['outputs'])
    assert any('EXECUTAR_PROCESSAMENTO=False' in ''.join(s['source']) for s in codes)
    decision=json.loads((ROOT/'reports/jurisprudencia/decisao_chunking_verificacao.json').read_text(encoding='utf-8'))
    assert audit.hash_file(ROOT/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb')==decision['notebook_atual_sha256']
    if (state['report']/'concluido.json').exists():
        assert p['status']=='chunking_validado' and p['documentos_restantes']==0
        assert p['ids_documentos_unicos']==456750 and p['reconstrucao_integral_aprovada']
        assert p['grupos_atravessando_splits']==0
        assert (state['report']/'manifesto_lotes.json').exists()
    result=dict(status='aprovado',estado_corpus=p['status'],documentos_processados=p['documentos_processados'],
        documentos_esperados=p['documentos_esperados'],chunks=p['chunks'],lotes_reverificados=len(verified),
        celulas_executadas=len(codes),notebook_sha256=audit.hash_file(path),notebook_04_preservado=True,
        corpus_completo=p['status']=='chunking_validado')
    pipeline.atomic_json(state['report']/'verificacao_notebook_05.json',result)
    print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
