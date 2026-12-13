"""Tipo da pergunta para a rota da busca: dúvida sobre o processo ("processual") ou sobre direitos ("material").

Etapa 2 do roteamento (2026-12-13). Pergunta como "Quanto tempo o juiz tem para dar o despacho?" ou "Quantos dias
tenho para recorrer?" é respondida pela parte de processo da CLT (arts. 643 a 910) e pelo CPC; na busca geral, as
decisões e os artigos de direito material, que falam muito de "prazo" e de "juiz", tomam o lugar desses artigos.
Quando o classificador tem confiança alta de que a pergunta é processual, a busca põe os artigos de processo na
frente (`Configuracao(extras={'priorizar_legislacao': 'auto'})` em src/integracao/recuperacao.py). Na dúvida, nada muda.

O modelo é escolhido por `scripts/classificador_tipo.py`, que compara no MLflow TF-IDF + regressão logística, SVM
linear, os dois juntos, embedding BGE-M3 + regressão logística, híbrido e XGBoost. Venceu o embedding + regressão
logística (cobre mais perguntas de processo com precisão ≥ 0,95). Ele fica em JSON (`MODELO`): pesos e limiar. JSON e
não pickle: abrir o arquivo não executa código, e a diferença entre versões aparece no Git. `preparar` e `_ngramas`
ficam aqui porque o script os usa nos candidatos com TF-IDF.
"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path

MODELO = Path(__file__).resolve().parents[2] / 'data' / 'modelos' / 'tipo_pergunta_v1.json'
CLT = 'codigos/consolidacao-das-leis-do-trabalho-clt-del-5452-1943.md'
CPC = 'codigos/codigo-de-processo-civil-lei-13105-2015.md'
ARTIGOS_DE_PROCESSO = (643, 910)        # CLT, Título VIII (Justiça do Trabalho) ao X (processo judiciário)
# Comissões de Conciliação Prévia (CLT, arts. 625-A a 625-H): passo antes da ação, perguntado como processo.
_CCP = re.compile(r'art\.\s*625-[a-h]\b')

# Radical em português (versão curta do RSLP, sem dependência): plural, depois sufixos comuns. Basta que formas da
# mesma palavra ("recorrer", "recorri", "recurso" não; "despacho", "despachar", "despachou" sim) caiam juntas.
_SUFIXOS = ('amentos', 'imentos', 'amento', 'imento', 'acoes', 'icoes', 'mente', 'acao', 'icao', 'idades', 'idade',
            'ancia', 'encia', 'ando', 'endo', 'indo', 'aram', 'eram', 'iram', 'avam', 'ados', 'idos', 'adas', 'idas',
            'ado', 'ido', 'ada', 'ida', 'ava', 'ou', 'ar', 'er', 'ir', 'ei', 'ia', 'os', 'as', 'es', 'o', 'a', 'e')


def sem_acento(texto: str) -> str:
    return unicodedata.normalize('NFKD', texto).encode('ascii', 'ignore').decode().lower()


def radical(palavra: str) -> str:
    if len(palavra) <= 4:
        return palavra
    for s in _SUFIXOS:
        if palavra.endswith(s) and len(palavra) - len(s) >= 4:
            return palavra[:-len(s)]
    return palavra


def preparar(texto: str) -> str:
    """Minúsculas, sem acento, números como <n>, palavras reduzidas ao radical. As palavras de pergunta ("o que",
    "quanto", "qual") ficam: aqui elas são sinal ("quanto tempo" → processo; "o que significa" → definição)."""
    texto = re.sub(r'\d+', ' 0 ', sem_acento(texto))
    return ' '.join(radical(p) for p in re.findall(r'[a-z0-9]+', texto))


def _ngramas(texto: str, palavras: tuple, letras: tuple) -> Counter:
    tokens = texto.split()
    c = Counter()
    for n in range(palavras[0], palavras[1] + 1):
        c.update('p:' + ' '.join(tokens[i:i + n]) for i in range(len(tokens) - n + 1))
    bruto = f' {texto} '
    for n in range(letras[0], letras[1] + 1):
        c.update('l:' + bruto[i:i + n] for i in range(len(bruto) - n + 1))
    return c


class Classificador:
    """Regressão logística sobre o embedding BGE-M3 da pergunta: o mesmo vetor que a busca já calcula (com os
    sinônimos acrescentados), então classificar custa um produto escalar."""

    def __init__(self, dados: dict):
        self.versao, self.limiar, self.encoder = dados['versao'], dados['limiar'], dados['encoder']
        self.pesos, self.intercepto = [float(x) for x in dados['pesos']], float(dados['intercepto'])

    def probabilidade(self, vetor) -> float:
        """P(processual) para o vetor (normalizado) da pergunta."""
        if len(vetor) != len(self.pesos):
            raise ValueError(f'vetor com {len(vetor)} dimensões; o modelo espera {len(self.pesos)}')
        z = self.intercepto + sum(float(a) * b for a, b in zip(vetor, self.pesos))
        return 1 / (1 + math.exp(-z))

    def tipo(self, vetor) -> tuple[str | None, float]:
        """('processual', p) com confiança acima do limiar; (None, p) na dúvida ou quando é sobre direitos."""
        p = self.probabilidade(vetor)
        return ('processual' if p >= self.limiar else None), p


@lru_cache(maxsize=4)
def carregar(caminho: str | None = None) -> Classificador | None:
    arquivo = Path(caminho) if caminho else MODELO
    if not arquivo.exists():
        return None
    return Classificador(json.loads(arquivo.read_text(encoding='utf-8')))


def artigo_de_processo(metadata: dict | None) -> bool:
    caminho = (metadata or {}).get('caminho_relativo')
    if caminho == CPC:
        return True
    if caminho != CLT:
        return False
    ref = str((metadata or {}).get('artigo_ref') or '').lower()
    if _CCP.match(ref):
        return True
    m = re.match(r'art\.\s*(\d+)', ref)
    return bool(m) and ARTIGOS_DE_PROCESSO[0] <= int(m.group(1)) <= ARTIGOS_DE_PROCESSO[1]
