"""OCR local: modelos PP-OCRv6 (PaddleOCR) rodando em ONNX pelo RapidOCR, com o reconhecedor de português.

Por que não o pacote `paddleocr`: o `paddlepaddle` não tem versão para o Python 3.14 (decisão 0007 do Lexai).
Os modelos são os mesmos (detecção PP-OCRv6 small + reconhecimento `pt`); o RapidOCR os baixa na primeira
execução (~20 MB; a imagem do worker já os traz) e depois roda sem rede, na CPU.

LEXIA_OCR_THREADS: quantas threads o onnxruntime usa. Sem ela, ele abre uma por núcleo que enxerga, e num
contêiner com cota de CPU (compose.worker.yaml) as threads disputam a cota: medido com 1,5 CPU numa máquina de
12 núcleos, a foto de uma página levou 14 s com 12 threads e 4,4 s com 2.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

import numpy as np

IDIOMA = "pt"
RELER_ABAIXO = 0.90  # linhas com confiança menor são relidas num recorte com folga vertical
_MOTOR = None


@dataclass(frozen=True)
class Linha:
    texto: str
    confianca: float
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def altura(self) -> float:
        return self.y1 - self.y0


def motor():
    global _MOTOR
    if _MOTOR is None:
        import logging

        from rapidocr import RapidOCR

        params = {"Rec.lang_type": IDIOMA}
        threads = int(os.environ.get("LEXIA_OCR_THREADS") or 0)
        if threads > 0:
            params |= {"EngineConfig.onnxruntime.intra_op_num_threads": threads,
                       "EngineConfig.onnxruntime.inter_op_num_threads": 1}
        _MOTOR = RapidOCR(params=params)
        logging.getLogger("RapidOCR").setLevel(logging.WARNING)
    return _MOTOR


def versao() -> str:
    try:
        from importlib.metadata import version

        return f"rapidocr-{version('rapidocr')}:PP-OCRv6-small:{IDIOMA}"
    except Exception:  # noqa: BLE001
        return f"rapidocr:PP-OCRv6-small:{IDIOMA}"


def _reler(img: np.ndarray, x0: float, y0: float, x1: float, y1: float) -> tuple[str, float] | None:
    """Relê a linha num recorte retangular com folga de 20% da altura, sem a detecção.

    Em linha justificada com espaços largos, a caixa da detecção às vezes sai torta ou estreita e o reconhecedor
    devolve lixo ("AN RS Po Ro d or", confiança 0,6); o mesmo trecho relido assim volta certo (0,98).
    """
    h, w = img.shape[:2]
    folga = 0.2 * (y1 - y0)
    recorte = img[max(0, int(y0 - folga)):min(h, int(y1 + folga)), max(0, int(x0 - folga)):min(w, int(x1 + folga))]
    if recorte.size == 0:
        return None
    r = motor()(recorte, use_det=False, use_cls=False, use_rec=True)
    if not r.txts:
        return None
    return r.txts[0].strip(), float(r.scores[0])


def reconhecer(img: np.ndarray) -> list[Linha]:
    """Linhas de texto com caixa e confiança, na ordem de leitura de cima para baixo."""
    r = motor()(img, use_det=True, use_cls=True, use_rec=True)  # explícito: a releitura muda o padrão do motor
    if r.boxes is None or not r.txts:
        return []
    linhas = []
    for caixa, texto, conf in zip(r.boxes, r.txts, r.scores, strict=True):
        xs, ys = caixa[:, 0], caixa[:, 1]
        x0, y0, x1, y1 = float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max())
        texto, conf = texto.strip(), float(conf)
        if conf < RELER_ABAIXO and (x1 - x0) > 3 * (y1 - y0):
            relida = _reler(img, x0, y0, x1, y1)
            if relida and relida[1] > conf:
                texto, conf = relida
        if texto:
            linhas.append(Linha(texto, conf, x0, y0, x1, y1))
    return linhas
