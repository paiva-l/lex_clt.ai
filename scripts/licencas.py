"""Licenças das bibliotecas que vão na imagem do serviço (requirements-docker.txt) e de tudo de que elas dependem.

Lê os metadados dos pacotes instalados no ambiente atual (rode com o .venv do projeto) e marca o que pede atenção:
copyleft forte (GPL/AGPL), copyleft fraco (LGPL/MPL/EPL) e licença não declarada. Saída em Markdown.

  python scripts/licencas.py            # tabela no terminal
  python scripts/licencas.py --conferir # sai com erro se aparecer GPL/AGPL ou licença desconhecida
"""
from __future__ import annotations

import argparse
import re
import sys
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

RAIZ = Path(__file__).resolve().parents[1]
FORTE = re.compile(r'\b(A?GPL|GNU (Affero )?General Public)', re.I)
FRACO = re.compile(r'\b(LGPL|Lesser General|MPL|Mozilla Public|EPL|Eclipse Public)', re.I)


def diretas(arquivo: Path) -> list[str]:
    nomes = []
    for linha in arquivo.read_text(encoding='utf-8').splitlines():
        linha = linha.split('#')[0].strip()
        if linha:
            nomes.append(Requirement(linha).name)
    return nomes


def licenca(dist) -> str:
    m = dist.metadata
    expressao = m.get('License-Expression')
    if expressao:
        return expressao.strip()
    classificadores = [c.split(' :: ')[-1] for c in m.get_all('Classifier') or [] if c.startswith('License ::')]
    classificadores = [c for c in classificadores if c != 'OSI Approved']
    texto = (m.get('License') or '').strip()
    if classificadores:
        return ' / '.join(dict.fromkeys(classificadores))
    if texto and len(texto) < 80 and '\n' not in texto:
        return texto
    if texto:                                          # o texto inteiro da licença no campo: pega o nome
        primeira = texto.splitlines()[0].strip()
        return primeira[:80] or 'texto da licença no pacote'
    return ''


def fechamento(nomes: list[str]) -> dict[str, metadata.Distribution]:
    vistos, faltando, fila = {}, [], [canonicalize_name(n) for n in nomes]
    while fila:
        nome = fila.pop()
        if nome in vistos:
            continue
        try:
            dist = metadata.distribution(nome)
        except metadata.PackageNotFoundError:
            faltando.append(nome)
            continue
        vistos[nome] = dist
        for req in dist.requires or []:
            r = Requirement(req)
            if r.marker and not r.marker.evaluate({'extra': ''}):
                continue
            fila.append(canonicalize_name(r.name))
    return vistos, sorted(set(faltando))


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--requisitos', default=str(RAIZ / 'requirements-docker.txt'))
    p.add_argument('--conferir', action='store_true')
    args = p.parse_args()
    diretos = {canonicalize_name(n) for n in diretas(Path(args.requisitos))}
    pacotes, faltando = fechamento(sorted(diretos))
    linhas, alertas = [], []
    for nome in sorted(pacotes):
        dist = pacotes[nome]
        lic = licenca(dist)
        if not lic:
            marca = '❓ não declarada'
        elif FORTE.search(lic) and not FRACO.search(lic):
            marca = '⚠️ copyleft forte'
        elif FRACO.search(lic):
            marca = 'ℹ️ copyleft fraco'
        else:
            marca = '✅'
        if marca.startswith(('⚠️', '❓')):
            alertas.append(f'{dist.metadata["Name"]} ({lic or "?"})')
        linhas.append(f'| {dist.metadata["Name"]} | {dist.version} | {"direta" if nome in diretos else "dependência"} '
                      f'| {lic or "?"} | {marca} |')
    print('| Pacote | Versão | Tipo | Licença | Situação |\n|---|---|---|---|---|')
    print('\n'.join(linhas))
    print(f'\n{len(pacotes)} pacotes ({len(diretos)} diretos).')
    if faltando:
        print('Não instalados neste ambiente (conferir na imagem): ' + ', '.join(faltando))
    if alertas:
        print('Pedem atenção: ' + '; '.join(alertas))
    if args.conferir and alertas:
        sys.exit(1)


if __name__ == '__main__':
    main()
