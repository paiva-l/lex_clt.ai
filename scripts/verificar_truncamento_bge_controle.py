"""Executa um controle longo no encoder e verifica os tokens efetivamente recebidos."""
from pathlib import Path
import os,sys,json
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ['HF_HUB_OFFLINE']='1';os.environ['TRANSFORMERS_OFFLINE']='1'
import numpy as np
import torch
from sentence_transformers import SentenceTransformer
from src.jurisprudencia import audit,chunking_avancado as adv,chunking_suporte as base
from src.jurisprudencia import controles_chunking_dificeis as controls,piloto_bge as pilot

def main():
    torch.set_num_threads(4)
    docs,questions=controls.cases();q=next(q for q in questions if q['desafio']=='evidencia_apos_8192')
    d=next(d for d in docs if d['registro_id']==q['alternativas_suporte'][0][0]['registro_id'])
    model=SentenceTransformer(pilot.MODEL,revision=pilot.REVISION,local_files_only=True,device='cpu');model.max_seq_length=8192
    # A unidade longa é um parágrafo inteiro; a evidência está no final do próprio parágrafo.
    rows=adv.build_chunks(d,'paragrafo',model.tokenizer)
    row=next(r for r in rows if r['tokens']>8192)
    view=pilot.encoder_view(row['texto'],model.tokenizer)
    expected=model.preprocess([row['texto']])['input_ids'].detach().cpu()
    received=[]
    original_forward=model[0].auto_model.forward
    def capture(*args,**kwargs):
        received.append(kwargs['input_ids'].detach().cpu().clone())
        return original_forward(*args,**kwargs)
    # SentenceTransformers pode chamar .forward diretamente; um hook de __call__ não o captura.
    model[0].auto_model.forward=capture
    try:vector=model.encode([row['texto']],normalize_embeddings=True,show_progress_bar=False)
    finally:model[0].auto_model.forward=original_forward
    assert len(received)==1 and torch.equal(received[0],expected), f'Entrada recebida: {[list(x.shape) for x in received]}, preparada: {list(expected.shape)}'
    assert view['truncado'] and received[0].shape[1]==8192 and np.isfinite(vector).all()
    retained=dict(row,fim=row['inicio']+view['fim_retido'])
    before=adv.support_fraction(q,[row]);after=adv.support_fraction(q,[retained]);assert before>after
    output=ROOT/'reports/jurisprudencia/controles_dificeis/encoder_real';output.mkdir(parents=True,exist_ok=True)
    np.save(output/'vetor_controle_longo.npy',vector)
    audit.write_json(output/'resultado.json',dict(origem='controle_ficticio_autoral; não é gabarito real',
        modelo=pilot.MODEL,revisao=pilot.REVISION,registro_id=d['registro_id'],chunk_id=row['chunk_id'],
        unidade_inicio=row['inicio'],unidade_fim=row['fim'],inicio_descartado=retained['fim'],
        input_ids_reais_conferidos=True,input_ids_shape=list(received[0].shape),
        input_ids_sha256=audit.hashlib.sha256(received[0].numpy().tobytes()).hexdigest() if hasattr(audit,'hashlib') else base.sha(str(received[0].tolist())),
        cobertura_antes=before,cobertura_apos_encoder=after,**view,
        vetor_sha256=audit.hash_file(output/'vetor_controle_longo.npy'),codigo_sha256=audit.hash_file(__file__)))
    print(json.dumps(json.loads((output/'resultado.json').read_text()),ensure_ascii=False),flush=True)

if __name__=='__main__':main()
