"""Gera, a partir dos 4 documentos fictícios da equipe (avaliacao/multimodal/documentos do femathrl0/Lexai), o PDF
nativo, o PDF escaneado e fotos simuladas usados nos testes da leitura de documentos. Nenhum documento real.

O PDF segue o `gerar_conjunto.gerar_pdf_nativo` da equipe (A4, fonte de 10,5 pt e rodapé repetido em todas as
páginas, que o leitor deve tirar).
"""
from __future__ import annotations

import html
import json
from pathlib import Path

import numpy as np

PASTA = Path(__file__).resolve().parent
DOCUMENTOS = sorted(p.stem for p in PASTA.glob('*.txt'))
RODAPE = 'Documento fictício criado para testes do Lexai · Assinado eletronicamente · Página {n} de {total}'


def gabarito() -> dict:
    return json.loads((PASTA / 'gabarito.json').read_text(encoding='utf-8'))


def texto(nome: str) -> str:
    return (PASTA / f'{nome}.txt').read_text(encoding='utf-8')


def _html(texto: str) -> str:
    partes = []
    for par in texto.strip().split('\n\n'):
        corpo = '<br/>'.join(html.escape(li) for li in par.splitlines())
        titulo = par.isupper() and len(par) < 400
        partes.append(f'<p style="text-align:{"center" if titulo else "justify"};'
                      f'font-weight:{"bold" if titulo else "normal"}">{corpo}</p>')
    return ''.join(partes)


def pdf_nativo(nome: str, destino: Path) -> Path:
    import pymupdf

    css = '* {font-family: sans-serif; font-size: 10.5pt; line-height: 1.35} p {margin: 0 0 7pt 0}'
    story = pymupdf.Story(html=_html(texto(nome)), user_css=css)
    escritor = pymupdf.DocumentWriter(str(destino))
    a4 = pymupdf.paper_rect('a4')
    area = a4 + (62, 60, -62, -70)
    mais = True
    while mais:
        dispositivo = escritor.begin_page(a4)
        mais, _ = story.place(area)
        story.draw(dispositivo)
        escritor.end_page()
    escritor.close()
    with pymupdf.open(destino) as doc:
        for n, pagina in enumerate(doc, start=1):
            pagina.insert_text((62, a4.height - 36), RODAPE.format(n=n, total=len(doc)), fontsize=7.5, color=(0.3, 0.3, 0.3))
        doc.saveIncr()
    return destino


def paginas_imagem(pdf: Path, dpi: int = 200) -> list[np.ndarray]:
    """Páginas do PDF como imagem BGR (o "escaneado" e a base das fotos)."""
    import pymupdf

    saida = []
    with pymupdf.open(pdf) as doc:
        for p in doc:
            pix = p.get_pixmap(dpi=dpi)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)[:, :, :3]
            saida.append(np.ascontiguousarray(img[:, :, ::-1]))
    return saida


def pdf_escaneado(pdf: Path, destino: Path) -> Path:
    """PDF só com imagens das páginas (sem texto nativo), como o de um scanner."""
    import cv2
    import pymupdf

    doc = pymupdf.open()
    for img in paginas_imagem(pdf):
        ok, png = cv2.imencode('.png', cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
        pagina = doc.new_page(width=595, height=842)
        pagina.insert_image(pagina.rect, stream=png.tobytes())
    doc.save(destino)
    return destino


def foto(img: np.ndarray, destino: Path, desfoque: int = 0, angulo: float = 0.0, escura: bool = False) -> Path:
    """Foto simulada: rotação, desfoque gaussiano e pouca luz."""
    import cv2

    saida = img.copy()
    if angulo:
        h, w = saida.shape[:2]
        m = cv2.getRotationMatrix2D((w / 2, h / 2), angulo, 1.0)
        saida = cv2.warpAffine(saida, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
    if desfoque:
        saida = cv2.GaussianBlur(saida, (0, 0), desfoque)
    if escura:
        saida = (saida.astype(np.float32) * 0.3).astype(np.uint8)
    cv2.imwrite(str(destino), saida, [cv2.IMWRITE_JPEG_QUALITY, 90])
    return destino
