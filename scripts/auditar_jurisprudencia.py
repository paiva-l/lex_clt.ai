"""Audita somente os vinte arquivos fornecidos, sem modificar os originais."""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.jurisprudencia.audit import FILES, run


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--origem', type=Path, default=Path.home()/'Downloads')
    args = parser.parse_args()
    folder, summary, _ = run(ROOT, [args.origem/name for name in FILES])
    print('Relatórios:', folder)
    print('Registros legíveis:', summary['registros_lidos'])
    print('Arquivos com problemas:', summary['arquivos_com_falha_ou_leitura_parcial'])
