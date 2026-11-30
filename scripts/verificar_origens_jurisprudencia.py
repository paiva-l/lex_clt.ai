"""Registra evidências oficiais já consultadas e valida cópia de recuperação."""
from pathlib import Path
import sys,json,shutil
from collections import Counter
from datetime import datetime,timezone


def main():
    import pyarrow.parquet as pq
    root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
    from src.jurisprudencia import audit
    from src.jurisprudencia.report import load
    folder=root/'reports/jurisprudencia/origens_huggingface';folder.mkdir(parents=True,exist_ok=True)
    now=datetime.now(timezone.utc).isoformat()
    infos=[json.loads((root/'tmp'/p).read_text(encoding='utf-8-sig')) for p in ['hf_full_info.json','hf_info.json']]
    trees=[json.loads((root/'tmp'/p).read_text(encoding='utf-8-sig')) for p in ['hf_full_tree.json','hf_tree.json']]
    for p in ['hf_full_info.json','hf_info.json','hf_full_tree.json','hf_tree.json','hf_full_README.md','hf_README.md']:
        shutil.copyfile(root/'tmp'/p,folder/p)
    source=root/'data/raw/jurisprudencia/origens_declaradas.json'
    declaration=json.loads(source.read_text(encoding='utf-8'))
    declaration.update(links_dos_datasets=['https://huggingface.co/datasets/'+x['id'] for x in infos],
        nomes_autor_dataset=[x['id'] for x in infos],
        versoes_ou_commits=[dict(dataset=x['id'],commit=x['sha'],tipo='revisao_consultada_nao_prova_versao_original_download') for x in infos],
        licencas=[dict(dataset=x['id'],licenca_declarada=x['cardData'].get('license'),evidencia='README e API oficiais na revisão fixada') for x in infos],
        status_rastreabilidade='Dois repositórios informados; três arquivos locais confirmados por SHA-256; demais origens individuais pendentes',
        atualizado_em_utc=now,
        observacao='Atribuição informada pela pessoa usuária. Licença declarada pelo publicador não é auditoria jurídica de dados pessoais ou direitos de terceiros. Correspondência individual é verificada por hash, não por nome. JSON/JSONL e demais Parquet sem correspondência permanecem pendentes.')
    audit.write_json(source,declaration)
    audit_folder,_,_=load(root);inventory=json.loads((audit_folder/'inventario.json').read_text(encoding='utf-8'))
    rows=[]
    for entry in inventory:
        matches=[dict(dataset=info['id'],commit=info['sha'],arquivo_remoto=x['path'],
            sha256=x['lfs']['oid'],bytes=x['size'],licenca_declarada=info['cardData'].get('license'))
            for info,tree in zip(infos,trees) for x in tree if x.get('lfs',{}).get('oid')==entry['sha256'] and x.get('size')==entry['bytes']]
        rows.append(dict(arquivo_id=entry['arquivo_id'],arquivo=entry['arquivo'],sha256_local=entry['sha256'],
            status='confirmado_por_sha256' if matches else 'sem_correspondencia_nas_revisoes_consultadas',correspondencias=matches))
    audit.write_json(folder/'correspondencias_arquivos.json',rows)
    audit.write_csv(folder/'correspondencias_arquivos.csv',[dict(arquivo_id=r['arquivo_id'],arquivo=r['arquivo'],status=r['status'],
        datasets=';'.join(sorted({x['dataset'] for x in r['correspondencias']}))) for r in rows])
    expected=next(x for x in trees[0] if x.get('path')=='train-00002.parquet')
    partial=root/'data/raw/jurisprudencia/recuperacao/train-00002.hf.parquet.partial'
    target=partial.with_suffix('')
    candidate=partial if partial.exists() else target
    if candidate.stat().st_size!=expected['size'] or audit.hash_file(candidate)!=expected['lfs']['oid']:
        raise ValueError('Download remoto não corresponde ao manifesto LFS.')
    count=0;courts=Counter()
    for batch in pq.ParquetFile(candidate).iter_batches(batch_size=512):
        count+=batch.num_rows
        courts.update(batch.column(batch.schema.get_field_index('tribunal')).to_pylist())
    if partial.exists():partial.replace(target)
    original=Path(next(e['caminho_original'] for e in inventory if e['arquivo_id']=='f05'))
    def edges(p):
        with p.open('rb') as f:
            prefix=f.read(65536);f.seek(-65536,2);suffix=f.read(65536)
        return prefix,suffix
    a,b=edges(original),edges(target)
    recovery=dict(dataset=infos[0]['id'],commit=infos[0]['sha'],arquivo_remoto=expected['path'],
        arquivo_local=str(target.relative_to(root)),sha256=audit.hash_file(target),bytes=target.stat().st_size,
        registros_lidos_integralmente=count,tribunais=dict(courts),original_alterado=False,
        prefixo_64k_igual=a[0]==b[0],sufixo_64k_igual=a[1]==b[1],
        equivalencia_com_original='nao_comprovada',incorporado_base_canonica=False,
        decisao='Cópia oficial validada por SHA-256 e leitura integral. Mantida separada: o arquivo local tem tamanho e hash distintos; mesmo nome não prova o mesmo conteúdo.')
    audit.write_json(folder/'recuperacao_shard.json',recovery)
    summary=dict(verificado_em_utc=now,arquivos_locais_com_hash_confirmado=sum(bool(r['correspondencias']) for r in rows),
        arquivos_locais_sem_correspondencia=sum(not r['correspondencias'] for r in rows),
        licenca_declarada_datasets='cc-by-4.0',datasets=[dict(dataset=x['id'],commit=x['sha']) for x in infos],
        copia_oficial_download_validado=True,original_problematico_substituido=False,base_canonica_alterada=False)
    audit.write_json(folder/'resumo_origens.json',summary)
    print(json.dumps(summary,ensure_ascii=False,indent=2));print(json.dumps(recovery,ensure_ascii=False,indent=2))


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8');main()
