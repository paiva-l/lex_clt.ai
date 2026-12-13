"""Cabeçalhos de segurança de todas as respostas (2026-12-12).

Política de Segurança de Conteúdo (CSP) nas páginas: o navegador só roda os scripts que vieram na própria página
(pela impressão digital SHA-256 de cada `<script>` embutido, calculada da página como ela sai) e os do próprio
site. É a segunda barreira contra XSS: a primeira é a página nunca pôr na tela o texto do modelo sem escapar
(`formatar` em index.html e classico.html). Se um dia um texto passar sem escapar, o script injetado não roda,
porque a impressão digital dele não está na lista. A página também não pode ser aberta dentro de outro site
(frame-ancestors) nem mandar formulário para fora (form-action).

`style-src 'unsafe-inline'`: as páginas usam `style=` e `<style>`; estilo não executa código.
`img-src data:`: o QR code da verificação em duas etapas vem como imagem SVG em base64.

Respostas da API (`/api/...`): `Cache-Control: no-store`, para o navegador não gravar no disco respostas,
leituras de documento nem consultas de processo (computador ou celular compartilhado).
"""
from __future__ import annotations

import base64
import hashlib
import re

from starlette.responses import Response

SCRIPT_EMBUTIDO = re.compile(rb'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>', re.S | re.I)

DIRETIVAS = ("default-src 'self'", "style-src 'self' 'unsafe-inline'", "img-src 'self' data:", "font-src 'self'",
             "connect-src 'self'", "object-src 'none'", "base-uri 'none'", "form-action 'self'",
             "frame-ancestors 'none'")

GERAIS = {'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'strict-origin-when-cross-origin',
          'X-Frame-Options': 'DENY'}


def impressoes(html: bytes) -> list[str]:
    """'sha256-…' de cada script embutido, na ordem, sem repetir."""
    vistos = []
    for corpo in SCRIPT_EMBUTIDO.findall(html):
        h = "'sha256-" + base64.b64encode(hashlib.sha256(corpo).digest()).decode() + "'"
        if h not in vistos:
            vistos.append(h)
    return vistos


def csp(html: bytes) -> str:
    scripts = ' '.join(["script-src 'self'", *impressoes(html)])
    return '; '.join([DIRETIVAS[0], scripts, *DIRETIVAS[1:]])


def instalar(app):
    """Middleware de fora (registrado por último): vale também para 404, 429 e para as armadilhas."""

    @app.middleware('http')
    async def cabecalhos_seguranca(request, call_next):
        resposta = await call_next(request)
        for nome, valor in GERAIS.items():
            resposta.headers.setdefault(nome, valor)
        if request.url.path.startswith('/api/'):
            resposta.headers['Cache-Control'] = 'no-store'
        if not resposta.headers.get('content-type', '').startswith('text/html'):
            return resposta
        corpo = b''.join([pedaco async for pedaco in resposta.body_iterator])
        nova = Response(corpo, status_code=resposta.status_code)
        # raw_headers, e não um dict: preserva cabeçalhos repetidos (Set-Cookie)
        nova.raw_headers = [(k, v) for k, v in resposta.raw_headers if k.lower() != b'content-length'] + [
            (b'content-length', str(len(corpo)).encode()),
            (b'content-security-policy', csp(corpo).encode())]
        return nova
