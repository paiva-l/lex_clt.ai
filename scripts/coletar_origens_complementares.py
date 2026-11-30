"""Salva metadados públicos oficiais, em revisão fixa, sem acessar dados restritos."""
from pathlib import Path
import json,sys
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from urllib.parse import quote

REPOS=['efaraneda/repojus','CEIA-COREJUR/processos','zeraulalmeida/Jurisprudencia_TRT_13','costadev00/stf-acordaos']

def get(url):
    with urlopen(Request(url,headers={'User-Agent':'lex-clt-provenance/1.0'}),timeout=45) as r:
        return r.read(),r.headers.get('Link','')

def main():
    root=Path(__file__).resolve().parents[1]
    folder=root/'reports/jurisprudencia/origens_huggingface/complementares';folder.mkdir(parents=True,exist_ok=True)
    for repo in REPOS:
        print('Consultando:',repo,flush=True)
        target=folder/repo.replace('/','__');target.mkdir(exist_ok=True)
        if (target/'tree.json').exists() and (target/'README.md').exists():
            print('Evidências já salvas; preservadas.',flush=True);continue
        endpoint='https://huggingface.co/api/datasets/'+repo
        if repo=='zeraulalmeida/Jurisprudencia_TRT_13':endpoint+='/revision/c75af60e9435d8d6b183f936c68a1d4d797d81b9'
        try:
            raw,_=get(endpoint)
        except HTTPError as e:
            (target/'acesso_erro.json').write_text(json.dumps({'status_http':e.code,'endpoint':endpoint,'observacao':'Não acessado com credenciais; não se infere versão ou licença.'}),encoding='utf-8')
            print('Metadados indisponíveis HTTP',e.code,flush=True);continue
        info=json.loads(raw)
        (target/'info.json').write_bytes(raw);revision=info['sha']
        url=f'https://huggingface.co/api/datasets/{repo}/tree/{revision}?recursive=true&limit=1000'
        tree=[]
        while url:
            raw,link=get(url);tree.extend(json.loads(raw));url=''
            for piece in link.split(','):
                if 'rel="next"' in piece:url=piece.split('<',1)[1].split('>',1)[0]
        (target/'tree.json').write_text(json.dumps(tree,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        for name in ['README.md','snapshot-manifest.json']:
            if not any(x.get('path')==name for x in tree):continue
            try:
                raw,_=get(f'https://huggingface.co/datasets/{repo}/resolve/{revision}/{quote(name)}')
                (target/name).write_bytes(raw)
            except HTTPError as e:
                (target/(name+'.erro.json')).write_text(json.dumps({'status_http':e.code,'arquivo':name}),encoding='utf-8')
        print('Arquivos listados:',len(tree),'revisão:',revision,flush=True)

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8');main()
