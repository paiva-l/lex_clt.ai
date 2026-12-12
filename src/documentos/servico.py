"""Leitura de um documento enviado pelo público: roda no worker (src/documentos/tarefas.py, scripts/worker_documentos.py),
nunca no processo da API, porque abrir um PDF ou uma imagem maliciosa já é o ataque.

Fluxo: bytes do arquivo, só na memória -> `leitor.ler` (PDF nativo, PDF escaneado ou foto, com checagem de qualidade)
-> `analise.analisar` (regras) -> resposta para a página. O arquivo não é gravado em disco: a PyMuPDF e a Pillow leem
direto dos bytes (antes havia um arquivo temporário, mas no Windows a PyMuPDF segurava o arquivo aberto quando o PDF
dava erro, e ele não podia ser apagado).

O que volta:
  status    'ok'; 'nova_foto' (leitura ruim: `mensagem` diz o que corrigir); 'sem_texto' (não há texto de documento)
  mensagem  o que fazer quando não deu para ler
  documento {modalidade, origem, paginas, qualidade, tipo, nome_tipo}
  frases    [{texto, trecho, fonte}]: fatos lidos no documento, cada um com o trecho (mascarado) de onde saiu
  avisos    incertezas que não impedem a leitura (tipo não reconhecido, inclinação corrigida, duas páginas na foto)
  perguntas uma por pedido, "O que a legislação trabalhista diz sobre <pedido>?" (mascaradas e sem as quantidades do
            caso), para a página oferecer como botões que mandam a pergunta a /api/perguntar
  segundos  tempo da leitura
Nada do documento é gravado: nem o arquivo, nem o texto. O registro de uso (`registrar`) só leva contagens.

Limites, conferidos antes de qualquer página ser desenhada ou decodificada (um arquivo de poucos KB pode declarar uma
página de 5 m x 5 m, que a 200 dpi viraria ~5 GB de memória, ou uma imagem PNG branca de 12.000 x 12.000 pixels):
  MAX_BYTES 10 MB · MAX_PAGINAS 30 · MAX_LADO_PAGINA 1.700 pt (60 cm; A3 tem 42 cm) · MAX_PIXELS 60 milhões
O worker ainda tem o prazo por leitura e o teto de memória do contêiner (compose.worker.yaml).
"""
from __future__ import annotations

import time
import uuid

from . import analise as a
from . import extracao, tipo_documento
from .formato import MAX_BYTES, ArquivoInvalido, conferir, formato  # noqa: F401 (reexportados)
from .leitor import ler

MAX_PAGINAS = 30
MAX_LADO_PAGINA = 1700          # pontos (1/72 pol.): ~60 cm
MAX_PIXELS = 60_000_000         # uma foto de 50 MP de celular passa; a de 200 MP não (e também passaria de 10 MB)
AVISOS = {'duas_paginas': 'A foto tem duas páginas lado a lado; li a da esquerda e depois a da direita.',
          'inclinacao_corrigida': 'A foto estava torta; endireitei antes de ler.',
          'pdf_escaneado': 'O PDF é escaneado (imagem); li o texto por reconhecimento de caracteres e pode haver erros.'}
NOMES_TIPO = {**tipo_documento.NOMES, 'sentenca': 'sentença'}


def _conferir_pdf(dados: bytes) -> None:
    """Número de páginas e tamanho de cada uma, sem desenhar nada."""
    import pymupdf

    try:
        doc = pymupdf.open(stream=dados, filetype='pdf')
    except Exception:
        doc = None
    if doc is None:
        raise ArquivoInvalido('Não consegui abrir este PDF. Ele pode estar corrompido ou protegido por senha.')
    with doc:
        if doc.needs_pass:
            raise ArquivoInvalido('O PDF está protegido por senha. Envie uma cópia sem senha.')
        if doc.page_count > MAX_PAGINAS:
            raise ArquivoInvalido(f'O PDF tem {doc.page_count} páginas; envie no máximo {MAX_PAGINAS}.', 413)
        for n, pagina in enumerate(doc, start=1):
            if max(pagina.rect.width, pagina.rect.height) > MAX_LADO_PAGINA:
                raise ArquivoInvalido(f'A página {n} do PDF é grande demais (mais de 60 cm). Envie o documento em '
                                      'tamanho A4.', 413)


def _conferir_imagem(dados: bytes) -> None:
    """Resolução pelo cabeçalho da imagem, antes de decodificar os pixels."""
    import io
    import warnings

    from PIL import Image

    try:
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(dados)) as im:
                largura, altura = im.size
    except Image.DecompressionBombError:
        largura = altura = MAX_PIXELS
    except Exception:
        raise ArquivoInvalido('Não consegui abrir esta imagem. Envie uma foto em JPG ou PNG.', 415) from None
    if largura * altura > MAX_PIXELS:
        raise ArquivoInvalido(f'A foto tem resolução alta demais ({largura * altura / 1e6:.0f} megapixels). Envie com '
                              f'até {MAX_PIXELS // 1_000_000} megapixels; a resolução normal da câmera do celular basta.', 413)


def ler_documento(dados: bytes, registrar=None, relogio=time.monotonic) -> dict:
    tipo = conferir(dados)
    inicio = relogio()
    if tipo == 'pdf':
        _conferir_pdf(dados)
    else:
        _conferir_imagem(dados)
    leitura = ler(uuid.uuid4().hex, dados)
    resposta = _resposta(leitura, round(relogio() - inicio, 1))
    if registrar is not None:
        registrar(dict(evento='documento', status=resposta['status'], modalidade=resposta['documento']['modalidade'],
                       origem=resposta['documento']['origem'], paginas=resposta['documento']['paginas'],
                       tipo=resposta['documento']['tipo'], frases=len(resposta['frases']),
                       motivos=leitura.motivos, segundos=resposta['segundos']))
    return resposta


def _resposta(leitura, segundos: float) -> dict:
    doc = leitura.documento
    base = dict(modalidade=doc.modalidade, origem=doc.origem, paginas=len(doc.paginas),
                qualidade=doc.qualidade_leitura, tipo=None, nome_tipo=None)
    if not leitura.legivel:
        status = 'sem_texto' if leitura.motivos == ['pouco_texto'] else 'nova_foto'
        return dict(status=status, mensagem=_mensagem(leitura), documento=base, frases=[], avisos=[], perguntas=[],
                    segundos=segundos)
    resultado = a.analisar(doc)
    cls = resultado.classificacao
    avisos = [AVISOS[o] for o in leitura.observacoes if o in AVISOS]
    if cls.abstencao:
        avisos.insert(0, 'Não tenho certeza do tipo deste documento; confira no cabeçalho.')
    base.update(tipo=cls.tipo_documento, nome_tipo=NOMES_TIPO.get(cls.tipo_documento))
    nomes = extracao.nomes_rotulados(a._texto(doc))
    perguntas = [extracao.mascarar_documento(p, nomes)[0] for p in a.perguntas_sobre_pedidos(resultado)]
    frases = [dict(texto=f.texto, trecho=f.trecho_texto, fonte=f.fonte) for f in resultado.frases]
    if not frases:
        avisos.append('Li o documento, mas não encontrei nele o tipo, o resultado ou os pedidos com segurança. '
                      'Você pode perguntar sobre um trecho específico.')
    return dict(status='ok', mensagem=None, documento=base, frases=frases, avisos=avisos, perguntas=perguntas,
                segundos=segundos)


def _mensagem(leitura) -> str:
    if leitura.motivos == ['pouco_texto']:
        return ('Não encontrei texto de documento no arquivo. Confira se é a página do documento e se a foto está '
                'nítida, ou envie o PDF.')
    if leitura.motivos == ['formato']:
        return 'Não consegui abrir este arquivo. Envie um PDF ou uma foto em JPG ou PNG.'
    return f"Não consegui ler bem o documento: {leitura.mensagem or 'o texto ficou ilegível'}."
