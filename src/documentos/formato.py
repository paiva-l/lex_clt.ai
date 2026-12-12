"""Conferência barata do arquivo enviado, feita na API antes de pôr na fila: tamanho e assinatura (os primeiros bytes).

Sem dependências: a API não abre o PDF nem decodifica a imagem (isso é no worker, isolado).
"""
from __future__ import annotations

MAX_BYTES = 10 * 1024 * 1024
ASSINATURAS = {b'%PDF-': 'pdf', b'\xff\xd8\xff': 'jpg', b'\x89PNG\r\n\x1a\n': 'png', b'RIFF': 'webp',
               b'II*\x00': 'tiff', b'MM\x00*': 'tiff'}


class ArquivoInvalido(ValueError):
    """Formato não aceito, vazio, grande demais, com páginas demais ou grandes demais (400/413/415)."""

    def __init__(self, mensagem, codigo=400):
        super().__init__(mensagem)
        self.codigo = codigo


def formato(dados: bytes) -> str | None:
    for assinatura, nome in ASSINATURAS.items():
        if dados.startswith(assinatura) and (nome != 'webp' or dados[8:12] == b'WEBP'):
            return nome
    return None


def conferir(dados: bytes) -> str:
    """Formato do arquivo, ou ArquivoInvalido (vazio 400, grande 413, formato 415)."""
    if not dados:
        raise ArquivoInvalido('O arquivo está vazio.')
    if len(dados) > MAX_BYTES:
        raise ArquivoInvalido(f'O arquivo passa de {MAX_BYTES // (1024 * 1024)} MB.', 413)
    tipo = formato(dados)
    if tipo is None:
        raise ArquivoInvalido('Envie um PDF ou uma foto (JPG, PNG, WEBP ou TIFF).', 415)
    return tipo
