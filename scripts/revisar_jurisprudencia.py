"""Executa a triagem, diagnostica quarentena e propõe partições locais."""
from pathlib import Path
import sys

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
    from src.jurisprudencia.automatic_review import run
    folder,result=run(root)
    from src.jurisprudencia.automated_checks import verify_partitions,serialized_json
    import shutil
    shutil.copyfile(root/'src/jurisprudencia/automatic_review.py',folder/'codigo_automatico_executado.py')
    verify_partitions(root);serialized_json(root)
    print('Relatórios:',folder)
    print('Registros:',result['registros'],'| Candidatos pelos critérios automáticos:',result['candidatos_rag_criterios_automaticos'])
