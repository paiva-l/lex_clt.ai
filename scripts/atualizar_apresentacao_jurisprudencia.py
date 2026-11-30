"""Sincroniza a narrativa dos notebooks 01–03 com os relatórios 04 e 05."""
from pathlib import Path
import sys,json

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
    from src.jurisprudencia.presentation import update_notebook,context
    context(root)  # Verifica linhagem entre os relatórios antes de atualizar os notebooks.
    for path in sorted((root/'notebooks/02_jurisprudencia').glob('0[123]*.ipynb')):
        update_notebook(path)
        for c in json.loads(path.read_text(encoding='utf-8'))['cells']:
            if c['cell_type']=='code':compile(''.join(c['source']),c['id'],'exec')
        print('Atualizado:',path.name)
