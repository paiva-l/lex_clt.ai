"""Leitor de documentos: PDF ou foto -> DocumentoLido, guardando página e posição de cada bloco.

Vem do `worker/leitura/leitor_multimodal.py` da equipe (femathrl0/Lexai, 2026-12-11). Lá ele ainda é candidato: o
leitor em uso usa a PaddleOCR, que não tem versão para o Python 3.14 deste serviço. Este usa os mesmos modelos
(PP-OCRv6, reconhecedor `pt`) pelo RapidOCR, recusa a foto ruim dizendo o que corrigir e foi o avaliado no conjunto
sintético da equipe (avaliacao/multimodal, v4). Os limiares ainda não foram medidos em fotos reais de celular (#88).

- PDF com texto nativo (o PDF do PJe): PyMuPDF, bloco a bloco.
- Página de PDF sem texto nativo (escaneada): vira imagem a 200 dpi e segue o caminho da foto.
- Foto ou print (JPG, PNG, WEBP, TIFF; HEIC se `pillow-heif` estiver instalado): checagem de qualidade
  (`qualidade.py`), correção de inclinação e OCR (`ocr.py`). Foto ruim não passa: o leitor devolve o motivo
  e o Agente de Leitura pede uma nova foto.

Nos dois caminhos: remove cabeçalho e rodapé repetidos em todas as páginas e desfaz a hifenização de fim de linha.
Cada arquivo pode vir como caminho ou como `bytes`: o serviço lê o envio direto da memória, sem gravar em disco.
"""
from __future__ import annotations

import io
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median

import numpy as np

from .contratos import Bloco, DocumentoLido, Pagina, Posicao

from . import qualidade as q

EXTENSOES_IMAGEM = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".heic", ".heif"}
LIMIAR_CONFIANCA = 0.80      # confiança média do OCR abaixo disso: pede nova foto
MIN_CARACTERES = 150         # numa foto (ou no conjunto das fotos), menos texto que isso não é documento legível
MIN_CARACTERES_PAGINA = 30   # uma página isolada pode ser curta (assinatura); abaixo disso está vazia ou ilegível
MIN_CARACTERES_NATIVOS = 40  # página de PDF com menos texto nativo que isso é tratada como escaneada
DPI_ESCANEADO = 200
LADO_MAXIMO = 2400           # fotos maiores são reduzidas antes do OCR (velocidade; o texto continua com >20 px)
BORDA = 0.012                # fração da largura/altura: linha encostada na borda indica texto cortado
CORTADA_MIN = 0.25           # fração das linhas encostadas na borda para recusar…
CORTADA_LINHAS = 3           # …e no mínimo 3 linhas (página curta com rodapé perto da borda não é corte)


@dataclass
class Leitura:
    """DocumentoLido + o que o Agente de Leitura precisa para decidir se segue ou pede nova foto."""

    documento: DocumentoLido
    legivel: bool
    motivos: list[str] = field(default_factory=list)        # bloqueiam (chaves de qualidade.MENSAGEM)
    observacoes: list[str] = field(default_factory=list)    # não bloqueiam, mas viram aviso de incerteza
    metricas: dict = field(default_factory=dict)
    paginas_recusadas: list[int] = field(default_factory=list)

    @property
    def mensagem(self) -> str | None:
        return self.documento.motivo_baixa_qualidade


def limpar_texto(texto: str) -> str:
    """Desfaz hifenização de fim de linha ("contra-\\nto" -> "contrato") e junta as linhas do bloco."""
    texto = re.sub(r"(\w)-\s*\n\s*([a-záéíóúâêôãõàç])", r"\1\2", texto)
    return re.sub(r"\s+", " ", texto).strip()


def _chave_repeticao(texto: str) -> str:
    """Só as letras: o OCR troca "·" por "-" e erra números de página de uma foto para outra."""
    import unicodedata

    t = unicodedata.normalize("NFKD", texto.lower())
    return re.sub(r"[^a-z]", "", "".join(c for c in t if not unicodedata.combining(c)))[:100]


# Rodapé do PJe e de documento assinado ("Assinado eletronicamente por: ...", "Num. 123 - Pág. 1", "Página 1 de 2").
# Com uma página só (uma foto), a repetição não acusa o rodapé, e ele colava no último item do dispositivo.
RODAPE = re.compile(r"\bp[áa]g(?:ina|\.)?\s*\d+\s*(?:de|/)\s*\d+\b|\bnum\.\s*\d+\s*-\s*p[áa]g\.\s*\d+|"
                    r"\bassinado eletronicamente\b|\bdocumento assinado digitalmente\b", re.I)


def remover_rodape(paginas: list[list[Bloco]]) -> tuple[list[list[Bloco]], int]:
    """Blocos curtos (menos de 250 caracteres) com a marca de rodapé ou de assinatura eletrônica."""
    saida = [[b for b in blocos if len(b.texto) >= 250 or not RODAPE.search(b.texto)] for blocos in paginas]
    return saida, sum(len(a) - len(b) for a, b in zip(paginas, saida, strict=True))


def remover_repetidos(paginas: list[list[Bloco]]) -> tuple[list[list[Bloco]], int]:
    """Cabeçalho e rodapé: blocos curtos que se repetem (a menos dos números) em ≥60% das páginas e, em qualquer
    número de páginas, os blocos curtos com marca de rodapé (`remover_rodape`)."""
    paginas, rodapes = remover_rodape(paginas)
    if len(paginas) < 2:
        return paginas, rodapes
    contagem: dict[str, int] = {}
    for blocos in paginas:
        for chave in {_chave_repeticao(b.texto) for b in blocos if len(b.texto) < 250}:
            contagem[chave] = contagem.get(chave, 0) + 1
    minimo = max(2, int(0.6 * len(paginas) + 0.999))
    repetidas = {k for k, n in contagem.items() if n >= minimo}
    saida = [[b for b in blocos if len(b.texto) >= 250 or _chave_repeticao(b.texto) not in repetidas]
             for blocos in paginas]
    return saida, rodapes + sum(len(a) - len(b) for a, b in zip(paginas, saida, strict=True))


# --- foto ----------------------------------------------------------------------------------------------------

def carregar_imagem(caminho: str | Path | bytes) -> np.ndarray:
    """BGR, já girada pela orientação do EXIF (foto de celular deitada)."""
    from PIL import Image, ImageOps

    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except ImportError:
        pass
    with Image.open(io.BytesIO(caminho) if isinstance(caminho, bytes) else caminho) as im:
        if im.format == "JPEG":  # decodifica já reduzida (1/2, 1/4, 1/8) quando a foto passa do dobro do LADO_MAXIMO
            im.draft("RGB", (LADO_MAXIMO, LADO_MAXIMO))
        rgb = np.asarray(ImageOps.exif_transpose(im).convert("RGB"))
    return np.ascontiguousarray(rgb[:, :, ::-1])


def _reduzir(img: np.ndarray) -> np.ndarray:
    import cv2

    lado = max(img.shape[:2])
    if lado <= LADO_MAXIMO:
        return img
    f = LADO_MAXIMO / lado
    return cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)


def _agrupar_em_linhas(linhas):
    """O OCR às vezes parte uma linha em duas caixas; junta caixas na mesma altura, da esquerda para a direita."""
    from .ocr import Linha

    linhas = sorted(linhas, key=lambda li: (li.y0 + li.y1) / 2)
    grupos: list[list] = []
    for li in linhas:
        centro = (li.y0 + li.y1) / 2
        if grupos:
            ult = grupos[-1]
            c = sum((x.y0 + x.y1) / 2 for x in ult) / len(ult)
            if abs(centro - c) < 0.5 * median(x.altura for x in ult):
                ult.append(li)
                continue
        grupos.append([li])
    saida = []
    for g in grupos:
        g.sort(key=lambda li: li.x0)
        n = sum(len(x.texto) for x in g)
        saida.append(Linha(" ".join(x.texto for x in g), sum(x.confianca * len(x.texto) for x in g) / max(n, 1),
                           min(x.x0 for x in g), min(x.y0 for x in g), max(x.x1 for x in g), max(x.y1 for x in g)))
    return saida


def _ordenar_colunas(linhas, largura: float) -> tuple[list, bool]:
    """Duas páginas lado a lado na mesma foto: lê a da esquerda inteira e depois a da direita.

    O vão entre as folhas raramente fica no meio da foto (mesa, perspectiva): procura, entre 30% e 70% da largura,
    a posição vertical cruzada pelo menor número de linhas.
    """
    if len(linhas) < 10:
        return linhas, False
    candidatos = np.linspace(0.3 * largura, 0.7 * largura, 41)
    cruzam = [sum(li.x0 < x < li.x1 for li in linhas) for x in candidatos]
    corte = float(candidatos[int(np.argmin(cruzam))])
    esq = [li for li in linhas if li.x1 <= corte]
    dir_ = [li for li in linhas if li.x0 >= corte]
    if len(esq) >= 5 and len(dir_) >= 5 and min(cruzam) <= 0.1 * len(linhas):
        resto = [li for li in linhas if li.x0 < corte < li.x1]
        return sorted(esq + resto, key=lambda li: li.y0) + sorted(dir_, key=lambda li: li.y0), True
    return linhas, False


TITULO = re.compile(r"^\s*(?:[IVX]+\s*[-–.]\s*)?[A-ZÁÉÍÓÚÂÊÔÃÕÇ][A-ZÁÉÍÓÚÂÊÔÃÕÇ\s/-]{2,60}$")


def _paragrafos(linhas, pagina: int) -> list[Bloco]:
    """Junta linhas em parágrafos (o segmentador procura os títulos no início de cada bloco).

    Quebra quando: o espaço até a linha anterior passa do espaço típico entre linhas + 1/4 de linha; a linha
    anterior é curta (fim de parágrafo); a linha é um título em maiúsculas; ou y volta para cima (outra coluna).
    """
    if not linhas:
        return []
    altura = median(li.altura for li in linhas)
    espacos = [b.y0 - a.y1 for a, b in zip(linhas, linhas[1:], strict=False) if b.y0 >= a.y0]
    espaco_tipico = median(espacos) if espacos else 0.0
    largura = median(li.x1 - li.x0 for li in linhas)
    blocos, atual = [], [linhas[0]]
    for ant, li in zip(linhas, linhas[1:], strict=False):
        quebra = (li.y0 < ant.y0 or li.y0 - ant.y1 > espaco_tipico + 0.25 * altura
                  or (ant.x1 - ant.x0) < 0.7 * largura or TITULO.match(li.texto) or TITULO.match(ant.texto))
        if quebra:
            blocos.append(atual)
            atual = []
        atual.append(li)
    blocos.append(atual)
    saida = []
    for i, b in enumerate(blocos):
        texto = limpar_texto("\n".join(li.texto for li in b))
        if texto:
            saida.append(Bloco(id=f"p{pagina}b{i}", texto=texto,
                               posicao=Posicao(pagina=pagina, x0=min(li.x0 for li in b), y0=min(li.y0 for li in b),
                                               x1=max(li.x1 for li in b), y1=max(li.y1 for li in b))))
    return saida


def _encosta_na_borda(li, contorno: np.ndarray, tolerancia: float) -> bool:
    """Linha a menos de `tolerancia` px da borda da foto original (já girada): texto provavelmente cortado."""
    import cv2

    poligono = contorno.reshape(-1, 1, 2)
    return any(cv2.pointPolygonTest(poligono, (float(x), float(y)), True) < tolerancia
               for x, y in ((li.x0, li.y0), (li.x1, li.y0), (li.x1, li.y1), (li.x0, li.y1)))


def ler_pagina_imagem(img: np.ndarray, pagina: int = 1, forcar: bool = False) -> tuple[list[Bloco], q.Qualidade, dict]:
    """Checagem -> endireitar -> OCR -> blocos. Se a checagem reprovar, não roda o OCR.

    `forcar=True` (só na avaliação) roda o OCR mesmo assim, para medir o erro que a recusa evitou.
    """
    from .ocr import reconhecer

    t0 = time.perf_counter()
    img = _reduzir(img)
    qual = q.avaliar_imagem(img)
    m = dict(qual.metricas)
    if not qual.legivel and not forcar:
        m["ms"] = round((time.perf_counter() - t0) * 1000)
        return [], qual, m
    if forcar and not qual.legivel:
        qual.angulo = q.estimar_inclinacao(q._cinza(img))
    img, contorno = q.endireitar(img, qual.angulo)
    h, w = img.shape[:2]
    linhas = _agrupar_em_linhas(reconhecer(img))
    linhas, duas_colunas = _ordenar_colunas(linhas, w)
    caracteres = sum(len(li.texto) for li in linhas)
    conf = sum(li.confianca * len(li.texto) for li in linhas) / caracteres if caracteres else 0.0
    na_borda = sum(_encosta_na_borda(li, contorno, BORDA * max(h, w)) for li in linhas)
    m.update(linhas=len(linhas), caracteres=caracteres, confianca=round(conf, 4), duas_colunas=duas_colunas,
             linhas_na_borda=na_borda)
    if na_borda >= CORTADA_LINHAS and na_borda / len(linhas) >= CORTADA_MIN:
        qual.motivos.append("cortada")
    if caracteres < MIN_CARACTERES_PAGINA:
        qual.motivos.append("pouco_texto")
    elif conf < LIMIAR_CONFIANCA:
        qual.motivos.append("confianca")
    qual.legivel = not qual.motivos
    m["ms"] = round((time.perf_counter() - t0) * 1000)
    return _paragrafos(linhas, pagina), qual, m


def ler_imagens(tarefa_id: str, caminhos: list[str | Path | bytes], forcar: bool = False) -> Leitura:
    """Uma foto por página, na ordem enviada. Se uma página reprovar, a mensagem diz qual refazer."""
    paginas, confs, metricas, recusadas, motivos, obs = [], [], [], [], [], []
    for n, caminho in enumerate(caminhos, start=1):
        try:
            img = carregar_imagem(caminho)
        except Exception:  # noqa: BLE001 — formato que o Pillow não abre (ex.: HEIC sem pillow-heif)
            blocos, qual, m = [], q.Qualidade(legivel=False, motivos=["formato"]), {}
        else:
            blocos, qual, m = ler_pagina_imagem(img, n, forcar=forcar)
        paginas.append(blocos)
        confs.append(m.get("confianca", 0.0))
        metricas.append(m)
        if not qual.legivel:
            recusadas.append((n, list(qual.motivos)))
            motivos.extend(x for x in qual.motivos if x not in motivos)
        if m.get("duas_colunas") and "duas_paginas" not in obs:
            obs.append("duas_paginas")
        if qual.legivel and abs(qual.angulo) >= 0.5 and "inclinacao_corrigida" not in obs:
            obs.append("inclinacao_corrigida")
    paginas, removidos = remover_repetidos(paginas)
    if not recusadas and sum(len(b.texto) for p in paginas for b in p) < MIN_CARACTERES:
        recusadas.append((1, ["pouco_texto"]))
        motivos.append("pouco_texto")
    nota = min(confs) if confs else 0.0
    mensagem = mensagem_paginas(recusadas, len(caminhos))
    doc = DocumentoLido(tarefa_id=tarefa_id, modalidade="imagem", origem="ocr",
                        qualidade_leitura=round(nota if not recusadas else min(nota, 0.5), 4),
                        motivo_baixa_qualidade=mensagem,
                        paginas=[Pagina(numero=i, blocos=b, origem="ocr", confianca_ocr=round(c, 4) if c else None)
                                 for i, (b, c) in enumerate(zip(paginas, confs, strict=True), start=1)])
    return Leitura(doc, not recusadas, motivos, obs, dict(paginas=metricas, repetidos_removidos=removidos),
                   paginas_recusadas=[n for n, _ in recusadas])


def mensagem_paginas(recusadas: list[tuple[int, list[str]]], total: int) -> str | None:
    if not recusadas:
        return None
    partes = []
    for n, motivos in recusadas:
        texto = "; ".join(q.MENSAGEM[m] for m in motivos)
        partes.append(f"página {n}: {texto}" if total > 1 else texto)
    return " | ".join(partes)


def ler_imagem(tarefa_id: str, caminho: str | Path | bytes) -> Leitura:
    return ler_imagens(tarefa_id, [caminho])


# --- PDF -----------------------------------------------------------------------------------------------------

def _blocos_nativos(pagina, n: int) -> list[Bloco]:
    return [Bloco(id=f"p{n}b{i}", texto=limpar_texto(b[4]), posicao=Posicao(pagina=n, x0=b[0], y0=b[1], x1=b[2], y1=b[3]))
            for i, b in enumerate(pagina.get_text("blocks")) if b[6] == 0 and b[4].strip()]


def ler_pdf(tarefa_id: str, caminho: str | Path | bytes) -> Leitura:
    import pymupdf  # import tardio: só o worker tem a dependência

    paginas, origens, confs, metricas, motivos, recusadas = [], [], [], [], [], []
    aberto = pymupdf.open(stream=caminho, filetype="pdf") if isinstance(caminho, bytes) else pymupdf.open(caminho)
    with aberto as doc:
        for n, pagina in enumerate(doc, start=1):
            blocos = _blocos_nativos(pagina, n)
            if sum(len(b.texto) for b in blocos) >= MIN_CARACTERES_NATIVOS:
                paginas.append(blocos)
                origens.append("nativo")
                confs.append(None)
                metricas.append(dict(origem="nativo", caracteres=sum(len(b.texto) for b in blocos)))
                continue
            pix = pagina.get_pixmap(dpi=DPI_ESCANEADO)
            img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
            img = np.ascontiguousarray(img[:, :, 2::-1] if pix.n >= 3 else img[:, :, 0])
            blocos, qual, m = ler_pagina_imagem(img, n)
            paginas.append(blocos)
            origens.append("ocr")
            confs.append(m.get("confianca"))
            metricas.append(dict(origem="ocr", **m))
            if not qual.legivel and "pouco_texto" not in qual.motivos:  # página em branco não reprova o PDF
                motivos.extend(x for x in qual.motivos if x not in motivos)
                recusadas.append((n, list(qual.motivos)))
    paginas, removidos = remover_repetidos(paginas)
    total = sum(len(b.texto) for p in paginas for b in p)
    if total < MIN_CARACTERES_NATIVOS and "pouco_texto" not in motivos:
        motivos.append("pouco_texto")
        recusadas.append((1, ["pouco_texto"]))
    origem = "nativo" if all(o == "nativo" for o in origens) else "ocr" if all(o == "ocr" for o in origens) else "misto"
    lidas = [c for c in confs if c is not None]
    nota = min(lidas) if lidas else 1.0
    if motivos:
        nota = min(nota, 0.5)
    documento = DocumentoLido(
        tarefa_id=tarefa_id, modalidade="pdf", origem=origem, qualidade_leitura=round(nota, 4),
        motivo_baixa_qualidade=mensagem_paginas(recusadas, len(paginas)),
        paginas=[Pagina(numero=i, blocos=b, origem=o, confianca_ocr=None if c is None else round(c, 4))
                 for i, (b, o, c) in enumerate(zip(paginas, origens, confs, strict=True), start=1)])
    return Leitura(documento, legivel=not motivos, motivos=motivos,
                   observacoes=["pdf_escaneado"] if "ocr" in origens else [],
                   metricas=dict(paginas=metricas, repetidos_removidos=removidos),
                   paginas_recusadas=[n for n, _ in recusadas])


def ler(tarefa_id: str, caminhos: str | Path | bytes | list[str | Path | bytes]) -> Leitura:
    """Um PDF ou uma ou mais fotos (uma por página). O tipo vem da assinatura do arquivo, não da extensão."""
    lista = [caminhos] if isinstance(caminhos, (str, Path, bytes)) else list(caminhos)
    if not lista:
        raise ValueError("nenhum arquivo")
    if isinstance(lista[0], bytes):
        inicio = lista[0][:5]
    else:
        with open(lista[0], "rb") as f:
            inicio = f.read(5)
    if inicio == b"%PDF-":
        if len(lista) > 1:
            raise ValueError("envie um PDF por vez, ou só fotos")
        return ler_pdf(tarefa_id, lista[0])
    return ler_imagens(tarefa_id, lista)
