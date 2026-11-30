"""Acrescenta suporte equivalente em ementas próprias, sem aceitar alegação ou precedente alheio isolado."""
from pathlib import Path
import json,re,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pyarrow.parquet as pq
from src.jurisprudencia import audit,chunking_suporte as base,chunking_avancado as adv

def main():
    if (ROOT/'data/evaluation/jurisprudencia/protocolo_congelado.json').exists():
        raise RuntimeError('Ajuste congelado; não altere as evidências para selecionar novamente na mesma reserva.')
    p=json.loads((ROOT/'reports/jurisprudencia/orcamento_centrado/ativa.json').read_text(encoding='utf-8'))
    docs={d['registro_id']:dict(d,texto_principal_campo=d['campo_texto']) for d in pq.read_table(ROOT/p['pasta_dados']/'documentos_base.parquet').to_pylist()}
    path=ROOT/'data/evaluation/jurisprudencia/perguntas_suporte.jsonl';before=path.read_bytes();questions=base.load_questions(ROOT)
    rules={'juris_001':('O quadro fático consignado pelo TRT permite','Recurso de revista conhecido e provido','Vistos, relatados'),
           'juris_002':('O fenômeno denominado "pejotização"','Agravo conhecido e não provido.','Vistos, relatados'),
           'juris_023':('O pedido de retificação do Perfil Profissiográfico Previdenciário','Recurso ordinário não provido.','RELATÓRIO')}
    log=[]
    for q in questions:
        if q['query_id'] not in rules:continue
        d=docs[q['alternativas_suporte'][0][0]['registro_id']];start,end,limit=rules[q['query_id']]
        text=d['texto'];head_end=text.index(limit)
        pat=lambda s:r'\s+'.join(re.escape(x) for x in s.split())
        a=re.search(pat(start),text[:head_end]);assert a
        b=re.search(pat(end),text[a.start():head_end]);assert b
        ref=adv.original_reference(d,a.start(),a.start()+b.end(),'ementa')
        if [ref] not in q['alternativas_suporte']:q['alternativas_suporte'].append([ref])
        q['criterio_alternativas']='Ementa do próprio julgamento que resume fundamento e resultado é suporte válido; argumento de parte, decisão reformada ou precedente alheio isolado não substitui a decisão própria.'
        log.append(dict(query_id=q['query_id'],inicio=ref['inicio'],fim=ref['fim'],sha256=ref['texto_sha256']))
    base.validate_questions(questions,docs)
    backup=ROOT/'data/evaluation/jurisprudencia/curadoria_ajuste'/('gabarito_antes_alternativas_'+audit.hash_file(path)+'.jsonl')
    if not backup.exists():backup.write_bytes(before)
    path.write_text(''.join(json.dumps(q,ensure_ascii=False)+'\n' for q in questions),encoding='utf-8')
    audit.write_json(ROOT/'data/evaluation/jurisprudencia/curadoria_ajuste/complemento_ementas.json',dict(alternativas=log,
        antes_sha256=base.sha(before.decode('utf-8')),depois_sha256=audit.hash_file(path),fase='ajuste antes do congelamento final',
        justificativa='Ampliação por equivalência textual no próprio acórdão; perguntas e corpus não foram alterados.'))
    print('Alternativas próprias acrescentadas:',log)

if __name__=='__main__':main()
