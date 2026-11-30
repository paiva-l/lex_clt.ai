"""Retoma apenas a apresentação de experimentos completos, com verificação independente."""
import ast
import copy
import json
from pathlib import Path
import pandas as pd
import pyarrow.parquet as pq
from . import audit, chunking


def prepare(root, report):
    root=Path(root).resolve(); report=(root/report).resolve()
    if not report.is_relative_to(root/'reports/jurisprudencia/chunking'):
        raise ValueError('Pasta de retomada inválida.')
    config=json.loads((report/'configuracao.json').read_text(encoding='utf-8'))
    archived=report/'codigo_experimentos_executado.py'
    if audit.hash_file(archived)!=config['codigo_sha256']:
        raise ValueError('Código original não confere.')
    # A correção pode alterar somente a consolidação, nunca os cálculos já executados.
    def calculation_ast(path):
        tree=ast.parse(path.read_text(encoding='utf-8'))
        tree.body=[n for n in tree.body if not isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) or n.name!='finish']
        return ast.dump(tree,include_attributes=False)
    if calculation_ast(archived)!=calculation_ast(Path(chunking.__file__)):
        raise ValueError('Cálculos mudaram; não é permitido reaproveitar os resultados.')
    # A preparação seleciona e valida as mesmas entradas, sem gerar novos chunks.
    state=chunking.prepare(root,config['max_documentos'])
    for key in config:
        if key!='codigo_sha256' and state['config'].get(key)!=config[key]:
            raise ValueError('Entrada ou configuração diferente: '+key)
    state.update(config=copy.deepcopy(config),identity=report.name,report=report,
                 data=root/'data/chunks/jurisprudencia/experimentos'/report.name)
    return state


def experiment(state,strategy):
    result=json.loads((state['report']/(strategy+'.json')).read_text(encoding='utf-8'))
    path=state['root']/result['parquet']
    if audit.hash_file(path)!=result['parquet_sha256']:
        raise ValueError('Parquet de experimento alterado.')
    frame=pq.read_table(path).to_pandas()
    if len(frame)!=result['chunks'] or frame.chunk_id.duplicated().any():
        raise ValueError('Contagem/IDs inconsistentes na retomada.')
    documents={d['registro_id']:d for d in state['sample']}
    if set(frame.registro_id)!=set(documents):raise ValueError('Documentos diferentes.')
    for ident,group in frame.groupby('registro_id',sort=False):
        doc=documents[ident]; text=doc['texto']
        spans=[(int(r.inicio),int(r.fim)) for r in group.itertuples()]
        chunking.validate_spans(text,spans,state['tokenizer'],result['limite_tokens'])
        for row in group.itertuples():
            if text[row.inicio:row.fim]!=row.texto or chunking.digest(row.texto)!=row.texto_sha256:
                raise ValueError('Texto/offset divergente.')
            if row.split_proposto!=doc['split_proposto'] or row.grupo_avaliacao!=doc['grupo_avaliacao']:
                raise ValueError('Partição ou grupo divergente.')
    if strategy=='parent_child':
        path=state['data']/'pais_parent_child.parquet'
        if audit.hash_file(path)!=result['pais_sha256']:raise ValueError('Pais alterados.')
        parents={r['parent_id']:r for r in pq.read_table(path).to_pylist()}
        for row in frame.itertuples():
            parent=parents[row.parent_id]; doc=documents[row.registro_id]
            if not parent['inicio']<=row.inicio<row.fim<=parent['fim']:raise ValueError('Filho fora do pai.')
            if parent['texto']!=doc['texto'][parent['inicio']:parent['fim']]:raise ValueError('Texto pai divergente.')
            if parent['tokens']>1024:raise ValueError('Pai acima do limite.')
    state['results'].append(result)
    audit.write_json(state['report']/'retomada_apresentacao.json',dict(
        motivo='Correção da união de colunas no CSV comparativo, sem alteração nos algoritmos dos experimentos.',
        codigo_calculos_executado_sha256=state['config']['codigo_sha256'],
        codigo_consolidacao_sha256=audit.hash_file(chunking.__file__),
        codigo_verificacao_retomada_sha256=audit.hash_file(__file__),
        criterio='AST de todos os cálculos idêntica; hashes e invariantes dos seis artefatos revalidados.'))
    return frame.drop(columns=['texto']),result
