"""Teste de fumaça do serviço no ar: /saude responde e uma pergunta genérica chega ao evento final.

  python scripts/smoke_lexia.py --api http://127.0.0.1:8000 [--versao agentes-v1]

Usado pelos DAGs lexia_motor e lexia_corpus depois de promover. A pergunta é genérica (não é uma das 111
protegidas nem tem dado de ninguém) e gasta uma resposta do provedor do serviço. Se o serviço pede aprovação,
o teste cria uma (uso_pagina), como a página faz; ela some no prazo normal (scripts/manutencao_lexia.py prazos).

Sai com 0 se deu certo e 1 se não, com uma linha JSON só de status, versão e tempo (sem a resposta).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request

PERGUNTA = 'Como funciona o aviso prévio quando o empregador dispensa o empregado sem justa causa?'
BONS = ('aprovada', 'revisada', 'fixa')


def pedir(url, dados=None, cabecalhos=None, tempo=30):
    corpo = json.dumps(dados).encode() if dados is not None else None
    req = urllib.request.Request(url, data=corpo, method='POST' if corpo else 'GET',
                                 headers={'Content-Type': 'application/json', **(cabecalhos or {})})
    return urllib.request.urlopen(req, timeout=tempo)


def eventos_sse(resposta):
    for linha in resposta:
        linha = linha.decode('utf-8').strip()
        if linha.startswith('data: '):
            yield json.loads(linha[6:])


def fumaca(api: str, versao: str | None = None, tempo: int = 180) -> dict:
    inicio = time.monotonic()
    saude = json.load(pedir(f'{api}/saude'))
    if not saude.get('ok'):
        return dict(ok=False, motivo='saude sem ok')
    resultado = dict(versao_servico=saude.get('versao'))
    if versao and saude.get('versao', '').split('@')[0] != versao.split('@')[0]:
        return dict(resultado, ok=False, motivo=f'o serviço carregou {saude.get("versao")}, esperado {versao}')
    cabecalhos = {}
    aprovacao = saude.get('aprovacao')
    if aprovacao and aprovacao.get('exigida'):
        dada = json.load(pedir(f'{api}/api/aprovacao', dict(versao=aprovacao['versao'],
                                                             finalidades=aprovacao['finalidades'])))
        cabecalhos['X-Aprovacao'] = dada['id']
    final = None
    for ev in eventos_sse(pedir(f'{api}/api/perguntar', dict(pergunta=PERGUNTA), cabecalhos, tempo)):
        if ev.get('tipo') == 'erro':
            return dict(resultado, ok=False, motivo='evento erro')
        if ev.get('tipo') == 'final':
            final = ev
    if final is None:
        return dict(resultado, ok=False, motivo='sem evento final')
    ok = final.get('status') in BONS
    return dict(resultado, ok=ok, status=final.get('status'), versao_resposta=final.get('versao'),
                fontes=len(final.get('fontes') or []), segundos=round(time.monotonic() - inicio, 1),
                **({} if ok else dict(motivo=f'status {final.get("status")}')))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--api', default='http://127.0.0.1:8000')
    ap.add_argument('--versao', help='versão que o serviço deve ter carregado (o que vem antes de @ basta)')
    ap.add_argument('--tempo', type=int, default=180)
    args = ap.parse_args()
    try:
        resultado = fumaca(args.api.rstrip('/'), args.versao, args.tempo)
    except (urllib.error.URLError, OSError, ValueError) as erro:
        resultado = dict(ok=False, motivo=f'{type(erro).__name__}: {str(erro)[:200]}')
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    sys.exit(0 if resultado['ok'] else 1)


if __name__ == '__main__':
    main()
