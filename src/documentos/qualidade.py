"""Checagem de qualidade da foto antes do OCR (Eng. de dados, semana 5; manual: "Leitor").

Foto ruim encerra a tarefa com um pedido de nova foto que diz o que deu errado (manual, "Como a resposta volta",
passo 2). Os limiares foram calibrados no conjunto sintético de `avaliacao/multimodal/` (fotos simuladas a partir
de PDFs) e devem ser revistos com as fotos reais do grupo.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

LADO_MENOR_MIN = 800      # px; abaixo disso as letras de corpo 11–12 ficam com ~8 px e o OCR erra acentos
NITIDEZ_MIN = 60.0        # mediana da variância do laplaciano nos blocos com texto (imagem com 1000 px de largura)
BRANCO_MIN = 110          # p90 do cinza (nível do papel): abaixo disso a foto está escura
CONTRASTE_MIN = 60        # papel (p90) − tinta (p5 dos blocos com texto)
INCLINACAO_MAX = 20.0     # graus; até aqui o leitor corrige, acima pede nova foto

MENSAGEM = {
    "resolucao": "a foto está pequena demais para ler as letras; aproxime o celular ou use a resolução máxima",
    "desfocada": "a foto está desfocada; apoie o celular, espere focar e tire de novo",
    "escura": "a foto está escura; tire perto de uma janela ou com mais luz, sem flash direto",
    "contraste": "a foto está sem contraste (muito clara, com reflexo ou apagada); evite reflexo e sombra sobre o papel",
    "inclinada": "a folha está muito torta na foto; enquadre a página reta, de cima",
    "cortada": "parte do texto ficou fora da foto; enquadre a página inteira, com as quatro bordas visíveis",
    "pouco_texto": "não encontrei texto suficiente na foto; confira se é a página do documento e se está nítida",
    "confianca": "a leitura ficou incerta em muitas palavras; tire outra foto mais nítida e com mais luz",
    "formato": "não consigo abrir este formato; envie PDF, JPG ou PNG",
}


@dataclass
class Qualidade:
    legivel: bool
    motivos: list[str] = field(default_factory=list)  # chaves de MENSAGEM que impedem a leitura
    angulo: float = 0.0  # inclinação estimada do texto, em graus (positivo = anti-horário)
    metricas: dict[str, float] = field(default_factory=dict)

    @property
    def mensagem(self) -> str | None:
        return "; ".join(MENSAGEM[m] for m in self.motivos) or None


def _cinza(img: np.ndarray) -> np.ndarray:
    import cv2

    return img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)


def _blocos_com_tinta(cinza: np.ndarray, bloco: int = 64) -> tuple[np.ndarray, list[tuple[int, int]]]:
    """Imagem com 1000 px de largura e os blocos que têm texto (maior desvio-padrão), ignorando margens e mesa."""
    import cv2

    escala = 1000 / cinza.shape[1]
    reduzida = cv2.resize(cinza, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
    h, w = reduzida.shape
    posicoes = [(y, x) for y in range(0, h - bloco + 1, bloco) for x in range(0, w - bloco + 1, bloco)]
    if not posicoes:
        return reduzida, []
    desvios = np.array([reduzida[y:y + bloco, x:x + bloco].std() for y, x in posicoes])
    # Blocos com tinta: desvio-padrão ≥ 12 (papel liso ou mesa ficam abaixo). Página curta tem poucos, e tudo bem.
    ordem = np.argsort(-desvios)
    n = max(4, int((desvios >= 12).sum()))
    return reduzida, [posicoes[i] for i in ordem[:n]]


def nitidez(cinza: np.ndarray, bloco: int = 64) -> float:
    """Mediana da variância do laplaciano nos blocos com tinta: página curta não parece desfocada."""
    import cv2

    reduzida, blocos = _blocos_com_tinta(cinza, bloco)
    if not blocos:
        return 0.0
    lap = cv2.Laplacian(reduzida, cv2.CV_64F)
    return float(np.median([lap[y:y + bloco, x:x + bloco].var() for y, x in blocos]))


def contraste(cinza: np.ndarray, bloco: int = 64) -> float:
    """Diferença entre o papel (p90 da imagem) e a tinta (p5 dos blocos com texto)."""
    reduzida, blocos = _blocos_com_tinta(cinza, bloco)
    if not blocos:
        return 0.0
    tinta = np.concatenate([reduzida[y:y + bloco, x:x + bloco].ravel() for y, x in blocos])
    return float(np.percentile(reduzida, 90) - np.percentile(tinta, 5))


def estimar_inclinacao(cinza: np.ndarray, limite: float = 45.0) -> float:
    """Ângulo que deixa as linhas de texto horizontais (perfil de projeção: maximiza a variância das somas das linhas)."""
    import cv2

    escala = 800 / max(cinza.shape)
    img = cv2.resize(cinza, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
    # Limiar local: marca só traços finos (letras). Com Otsu, a mesa escura em volta da folha virava "tinta" e a
    # borda do papel dominava o perfil.
    binaria = cv2.adaptiveThreshold(img, 1, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 15, 12)
    h, w = binaria.shape
    centro = (w / 2, h / 2)

    def pontuar(angulo: float) -> float:
        m = cv2.getRotationMatrix2D(centro, angulo, 1.0)
        girada = cv2.warpAffine(binaria, m, (w, h), flags=cv2.INTER_NEAREST, borderValue=0)
        return float(girada.sum(axis=1, dtype=np.float64).var())

    grossos = np.arange(-limite, limite + 0.01, 1.0)
    melhor = max(grossos, key=pontuar)
    finos = np.arange(melhor - 1.0, melhor + 1.01, 0.1)
    return round(float(max(finos, key=pontuar)), 1)


def endireitar(img: np.ndarray, angulo: float) -> tuple[np.ndarray, np.ndarray]:
    """Gira sem cortar os cantos; devolve também o contorno da foto original na imagem girada (teste de corte)."""
    import cv2

    h, w = img.shape[:2]
    cantos = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    if abs(angulo) < 0.5:
        return img, cantos
    h, w = img.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angulo, 1.0)
    cos, sen = abs(m[0, 0]), abs(m[0, 1])
    nw, nh = int(h * sen + w * cos), int(h * cos + w * sen)
    m[0, 2] += nw / 2 - w / 2
    m[1, 2] += nh / 2 - h / 2
    girada = cv2.warpAffine(img, m, (nw, nh), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
    return girada, cv2.transform(cantos[None], m)[0].astype(np.float32)


def avaliar_imagem(img: np.ndarray) -> Qualidade:
    """Checagem antes do OCR: resolução, nitidez, luz, contraste e inclinação. Barata (~0,1 s)."""
    cinza = _cinza(img)
    h, w = cinza.shape
    m = dict(largura=float(w), altura=float(h), nitidez=round(nitidez(cinza), 1),
             branco=float(np.percentile(cinza, 90)), contraste=round(contraste(cinza), 1))
    motivos = []
    if min(h, w) < LADO_MENOR_MIN:
        motivos.append("resolucao")
    if m["branco"] < BRANCO_MIN:
        motivos.append("escura")
    elif m["contraste"] < CONTRASTE_MIN:
        motivos.append("contraste")
    if m["nitidez"] < NITIDEZ_MIN and not motivos:  # escura ou sem contraste já explica a nitidez baixa
        motivos.append("desfocada")
    angulo = estimar_inclinacao(cinza) if not motivos else 0.0
    if abs(angulo) > INCLINACAO_MAX:
        motivos.append("inclinada")
    m["angulo"] = angulo
    return Qualidade(legivel=not motivos, motivos=motivos, angulo=angulo, metricas=m)
