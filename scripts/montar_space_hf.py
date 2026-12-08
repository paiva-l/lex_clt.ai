"""Monta a pasta do Space do Hugging Face com o serviço do LexIA (v3.6). Ver docs/hospedagem_hf_spaces.md.

Copia para output/hf_space/ (fora do Git):
  - deploy/hf_space/{Dockerfile, iniciar.sh, README.md}, com o dataset do dump e o SHA-256 preenchidos no Dockerfile;
  - os arquivos de src/ que estão no Git (git ls-files: nada fora do Git vai para o Space), scripts/servir_lexia.py,
    scripts/mcp_datajud.py e requirements-docker.txt.
Não copia dados, dumps, .env nem logs. O dump vai para um dataset privado à parte (passo 2 do guia).

Uso:  python scripts/montar_space_hf.py --dataset USUARIO/lexia-banco [--sha256-arquivo CAMINHO/lex_clt.dump.sha256]
"""
import argparse
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELO = ROOT / 'deploy/hf_space'
DESTINO = ROOT / 'output/hf_space'
SHA_PADRAO = Path.home() / 'lexia_backup/lex_clt.dump.sha256'
AVULSOS = ['scripts/servir_lexia.py', 'scripts/mcp_datajud.py', 'requirements-docker.txt']


def ler_sha256(caminho):
    texto = Path(caminho).read_text(encoding='utf-8').strip()
    m = re.match(r'([0-9a-f]{64})\b', texto)
    if not m:
        raise SystemExit(f'{caminho}: não achei um SHA-256 no começo do arquivo (nada gravado)')
    return m.group(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--dataset', required=True, help='dataset privado com o dump, por exemplo usuario/lexia-banco')
    ap.add_argument('--sha256-arquivo', type=Path, default=SHA_PADRAO)
    args = ap.parse_args()
    if not re.fullmatch(r'[\w.-]+/[\w.-]+', args.dataset):
        raise SystemExit('--dataset deve ser USUARIO/NOME (nada gravado)')
    sha = ler_sha256(args.sha256_arquivo)

    arquivos = subprocess.run(['git', 'ls-files', 'src'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    if DESTINO.exists():
        shutil.rmtree(DESTINO)
    for rel in arquivos + AVULSOS:
        alvo = DESTINO / rel
        alvo.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, alvo)

    dockerfile = (MODELO / 'Dockerfile').read_text(encoding='utf-8')
    dockerfile = dockerfile.replace('=__DATASET__', '=' + args.dataset).replace('=__SHA256__', '=' + sha)
    for nome, texto in (('Dockerfile', dockerfile),
                        ('iniciar.sh', (MODELO / 'iniciar.sh').read_text(encoding='utf-8')),
                        ('README.md', (MODELO / 'README.md').read_text(encoding='utf-8'))):
        # Quebras de linha do Linux: o iniciar.sh com CRLF não roda no container.
        (DESTINO / nome).write_text(texto.replace('\r\n', '\n'), encoding='utf-8', newline='\n')

    print(f'{len(arquivos) + len(AVULSOS) + 3} arquivos em {DESTINO.relative_to(ROOT)}')
    print(f'dataset do dump: {args.dataset} · SHA-256: {sha[:12]}…')


if __name__ == '__main__':
    main()
