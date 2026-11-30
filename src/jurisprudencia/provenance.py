"""Correspondência de bytes por SHA-256 e tamanho; nomes não confirmam origem."""

def match_files(entry, candidates):
    return [c for c in candidates if c.get('sha256') == entry['sha256']
            and c.get('bytes') == entry['bytes']]


def candidates(info, tree, manifest=None):
    repo=info['id'];revision=info['sha'];license_name=info.get('cardData',{}).get('license')
    scope=('Seleção, organização, normalização, metadados e documentação; conforme README.'
           if repo=='efaraneda/repojus' else 'Licença declarada pelo publicador; não substitui revisão de privacidade.')
    result=[]
    for f in tree:
        sha=f.get('lfs',{}).get('oid')
        if sha:
            result.append(dict(dataset=repo,commit_consultado=revision,caminho_original=f['path'],
                sha256=sha,bytes=f['size'],licenca_declarada=license_name,escopo_licenca=scope,
                evidencia='API oficial LFS',registros_remotos=None))
    for f in (manifest or {}).get('files',[]):
        if not f.get('sha256'):continue
        row=dict(dataset=repo,commit_consultado=revision,caminho_original=f['path'],
            sha256=f['sha256'],bytes=f['bytes'],licenca_declarada=license_name,escopo_licenca=scope,
            evidencia='snapshot-manifest.json',registros_remotos=f.get('rows'))
        # O manifesto acrescenta a contagem e o snapshot; conserva uma única linha por caminho.
        result=[r for r in result if r['caminho_original']!=f['path']]
        result.append(row)
    return result
