"""Consolida as evidências salvas das seis referências informadas."""
from pathlib import Path
from datetime import datetime,timezone
from collections import Counter
import json,sys


def main():
    root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
    from src.jurisprudencia import audit,provenance
    from src.jurisprudencia.report import load
    folder=root/'reports/jurisprudencia/origens_huggingface'
    all_candidates=[];datasets=[]
    def add(info,tree,manifest=None):
        all_candidates.extend(provenance.candidates(info,tree,manifest))
        datasets.append(dict(dataset=info['id'],commit_consultado=info['sha'],
            licenca_declarada=info.get('cardData',{}).get('license'),gated=info.get('gated'),
            snapshot=(manifest or {}).get('snapshot'),schema_version=(manifest or {}).get('schema_version'),
            gerado_em=(manifest or {}).get('generated_at')))
    for prefix in ('hf_full','hf'):
        add(json.loads((folder/(prefix+'_info.json')).read_text(encoding='utf-8-sig')),
            json.loads((folder/(prefix+'_tree.json')).read_text(encoding='utf-8-sig')))
    for sub in sorted((folder/'complementares').iterdir()):
        if not (sub/'info.json').exists():
            datasets.append(dict(dataset=sub.name.replace('__','/'),status='API_HTTP_401',
                commit_consultado=None,licenca_declarada=None,versao_informada_pessoa_usuaria='2.1.0'))
            continue
        manifest=json.loads((sub/'snapshot-manifest.json').read_text()) if (sub/'snapshot-manifest.json').exists() else None
        add(json.loads((sub/'info.json').read_text()),json.loads((sub/'tree.json').read_text()),manifest)
    audit_folder,_,profiles=load(root)
    profiles={p['arquivo_id']:p for p in profiles}
    inventory=json.loads((audit_folder/'inventario.json').read_text(encoding='utf-8'))
    rows=[];csv_rows=[]
    for e in inventory:
        if audit.hash_file(Path(e['caminho_original']))!=e['sha256']:raise ValueError('Fonte local alterada: '+e['arquivo'])
        matches=provenance.match_files(e,all_candidates)
        for m in matches:
            if m['registros_remotos'] is not None and profiles[e['arquivo_id']]['status_leitura']=='concluido':
                if m['registros_remotos']!=profiles[e['arquivo_id']]['registros_lidos']:raise ValueError('Contagem diverge do manifesto.')
        status='confirmado_sha256_tamanho' if matches else 'sem_correspondencia_nas_revisoes_consultadas'
        rows.append(dict(arquivo_id=e['arquivo_id'],arquivo=e['arquivo'],sha256_local=e['sha256'],bytes_local=e['bytes'],
            origem_declarada=True,status=status,correspondencias=matches))
        for m in matches or [{}]:
            csv_rows.append(dict(arquivo_id=e['arquivo_id'],arquivo_local=e['arquivo'],sha256_local=e['sha256'],
                bytes_local=e['bytes'],status=status,**{k:m.get(k) for k in ('dataset','caminho_original','commit_consultado',
                'licenca_declarada','escopo_licenca','evidencia','registros_remotos')}))
    count=sum(bool(r['correspondencias']) for r in rows)
    summary=dict(verificado_em_utc=datetime.now(timezone.utc).isoformat(),arquivos_recebidos=len(rows),
        arquivos_locais_com_hash_confirmado=count,arquivos_locais_sem_correspondencia=len(rows)-count,
        arquivos_por_dataset=dict(Counter(m['dataset'] for r in rows for m in r['correspondencias'])),
        arquivos_train_recebidos=[r['arquivo'] for r in rows if r['arquivo'].startswith('train-')],
        inventario_remoto_celsowm_shards=16,datasets=datasets,
        observacao='Os 16 shards são o inventário remoto; somente quatro train-* constam do lote local auditado. Commit consultado com bytes idênticos não prova o commit histórico do download.',
        base_canonica_alterada=False,anonimizacao_concluida=False)
    audit.write_json(folder/'rastreabilidade_atual.json',rows)
    audit.write_csv(folder/'rastreabilidade_atual.csv',csv_rows)
    audit.write_json(folder/'rastreabilidade_atual_resumo.json',summary)
    source=root/'data/raw/jurisprudencia/origens_declaradas.json';declaration=json.loads(source.read_text(encoding='utf-8'))
    declaration.update(links_dos_datasets=['https://huggingface.co/datasets/'+d['dataset'] for d in datasets],
        nomes_autor_dataset=[d['dataset'] for d in datasets],
        versoes_ou_commits=[{k:d.get(k) for k in ('dataset','commit_consultado','snapshot','schema_version','versao_informada_pessoa_usuaria')} for d in datasets],
        licencas=[dict(dataset=d['dataset'],licenca_declarada=d.get('licenca_declarada'),evidencia='API/README na revisão consultada' if d.get('commit_consultado') else 'Não verificada; API HTTP 401') for d in datasets],
        atualizado_em_utc=summary['verificado_em_utc'],status_rastreabilidade=f'{count} de {len(rows)} arquivos confirmados por SHA-256 e tamanho; ver rastreabilidade_atual.json',
        observacao=summary['observacao']+' As novas referências são candidatas até haver correspondência individual; não se atribui licença por nome ou tribunal.')
    audit.write_json(source,declaration)
    print(json.dumps(summary,ensure_ascii=False,indent=2))

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8');main()
