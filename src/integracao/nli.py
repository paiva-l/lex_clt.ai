"""Checagem NLI das frases da resposta contra as fontes que elas citam (2026-12-09).

Complementa o validador v3 (`guardrails.alertas_v3`), que confere a CITAÇÃO (a norma citada está nas fontes? o
dispositivo existe? há [Fonte N]?), com uma conferência do SENTIDO: o trecho citado sustenta a frase? A ideia e o
modelo vêm do Agente de Validação do repositório da equipe (`worker/evidencia/verificador.py`): cross-encoder NLI
`MoritzLaurer/mDeBERTa-v3-base-mnli-xnli`, premissa = trecho da fonte, hipótese = frase.

Como é feito aqui:
  - só as frases com [Fonte N] são conferidas, cada uma contra as fontes que ela cita (as sem citação já são
    tratadas por `afirmacao_sem_fonte` e `sem_marcacao_fonte`);
  - a frase vai sem as marcações [Fonte N] e sem markdown; frases com menos de `MIN_PALAVRAS` palavras são puladas;
  - cada fonte é cortada em janelas de frases (`janelas`); as `MAX_JANELAS` janelas com mais palavras em comum com a
    frase vão ao modelo (a "janela lexical" da calibração da equipe), para o custo não crescer com o tamanho da fonte;
  - nota da frase = maior probabilidade de "entailment" entre as janelas. Abaixo de `limiar`: `nli_nao_sustentada`;
    se, além disso, alguma janela contradiz com probabilidade >= `limiar_contradiz`: `nli_contradiz`.
Os alertas são informativos: só bloqueiam a resposta se o serviço for configurado assim (LEXIA_NLI=bloquear em
scripts/servir_lexia.py). Desligado por padrão, a v3.6 congelada não muda.
"""
from __future__ import annotations

import re
import threading
import unicodedata

from . import guardrails as g

MODELO = 'MoritzLaurer/mDeBERTa-v3-base-mnli-xnli'
# Commit do modelo no Hugging Face baixado em 2026-12-09 (o mesmo nome na equipe usa a revisão mais recente).
REVISAO = '8adb042d524ecd5c26d3e3ba0e3fbcf7e2d0864c'
LIMIAR = 0.55               # calibração da equipe (105 pares-ouro); recalibrar com scripts/avaliar_nli_validador.py
LIMIAR_CONTRADIZ = 0.8
MIN_PALAVRAS = 6
FRASES_POR_JANELA = 3
MAX_CARACTERES_JANELA = 900
MAX_JANELAS = 2
MAX_TOKENS = 256
PALAVRA = re.compile(r'\w{4,}')
MARKDOWN = re.compile(r'[*_`#>]+')


def _palavras(texto):
    t = unicodedata.normalize('NFKD', texto.lower())
    return set(PALAVRA.findall(''.join(c for c in t if not unicodedata.combining(c))))


def limpar_frase(frase):
    """Frase sem [Fonte N], sem markdown e sem marcador de lista."""
    texto = MARKDOWN.sub('', g.CITACAO.sub('', frase))
    return re.sub(r'\s+', ' ', re.sub(r'^\s*(?:[-•]|\d+[.)])\s+', '', texto)).strip(' :;')


def janelas(texto, frases_por_janela=FRASES_POR_JANELA, max_caracteres=MAX_CARACTERES_JANELA):
    """Janelas de até `frases_por_janela` frases seguidas (passo de 1 frase), cortadas em `max_caracteres`."""
    partes = [p.strip() for p in re.split(r'(?<=[.;:!?])\s+|\n+', texto or '') if p.strip()]
    if len(partes) <= frases_por_janela:
        return [' '.join(partes)[:max_caracteres]] if partes else []
    return [' '.join(partes[i:i + frases_por_janela])[:max_caracteres]
            for i in range(len(partes) - frases_por_janela + 1)]


def melhores_janelas(frase, texto, n=MAX_JANELAS):
    """As `n` janelas da fonte com mais palavras (4+ letras) em comum com a frase, na ordem do texto."""
    alvo = _palavras(frase)
    todas = janelas(texto)
    ordem = sorted(range(len(todas)), key=lambda i: (-len(alvo & _palavras(todas[i])), i))[:n]
    return [todas[i] for i in sorted(ordem)]


class ChecagemNLI:
    """Chamável `(frases, fontes) -> alertas`, no formato dos alertas de `guardrails.verificar_saida`.

    `fontes`: as do validador (lista na ordem das [Fonte N], cada uma com 'texto'). O modelo é carregado na primeira
    chamada; uma trava deixa uma inferência por vez (o serviço responde perguntas em paralelo)."""

    def __init__(self, limiar=LIMIAR, limiar_contradiz=LIMIAR_CONTRADIZ, modelo=MODELO, revisao=REVISAO,
                 device='cpu', max_tokens=MAX_TOKENS):
        self.limiar, self.limiar_contradiz = limiar, limiar_contradiz
        self.modelo, self.revisao, self.device, self.max_tokens = modelo, revisao, device, max_tokens
        self._rede = None
        self._trava = threading.Lock()

    def _carregar(self):
        if self._rede is None:
            import torch
            from transformers import AutoModelForSequenceClassification, AutoTokenizer
            self._torch = torch
            self._tok = AutoTokenizer.from_pretrained(self.modelo, revision=self.revisao)
            rede = AutoModelForSequenceClassification.from_pretrained(self.modelo, revision=self.revisao).eval()
            rotulos = {i: r.lower() for i, r in rede.config.id2label.items()}
            self._indice = {nome: next(i for i, r in rotulos.items() if r.startswith(prefixo))
                            for nome, prefixo in (('sustenta', 'entail'), ('nao_trata', 'neutral'), ('contradiz', 'contrad'))}
            self._rede = rede.to(self.device)

    def probabilidades(self, frase, trechos, lote=16):
        """Uma lista de {sustenta, nao_trata, contradiz} por trecho (premissa = trecho, hipótese = frase)."""
        if not trechos:
            return []
        with self._trava:
            self._carregar()
            saida = []
            for i in range(0, len(trechos), lote):
                parte = trechos[i:i + lote]
                x = self._tok(parte, [frase] * len(parte), truncation='only_first', max_length=self.max_tokens,
                              padding=True, return_tensors='pt').to(self.device)
                with self._torch.no_grad():
                    ps = self._torch.softmax(self._rede(**x).logits, dim=-1).tolist()
                saida += [{k: round(p[c], 4) for k, c in self._indice.items()} for p in ps]
            return saida

    def conferir(self, frases, fontes):
        """Um registro por frase conferida: frase, fontes citadas, maior 'sustenta' e maior 'contradiz'."""
        registros = []
        for frase in frases:
            citadas = sorted({int(n) for n in g.CITACAO.findall(frase) if 1 <= int(n) <= len(fontes)})
            limpa = limpar_frase(frase)
            if not citadas or len(limpa.split()) < MIN_PALAVRAS:
                continue
            trechos = [j for n in citadas for j in melhores_janelas(limpa, fontes[n - 1].get('texto') or '')]
            probs = self.probabilidades(limpa, trechos)
            if not probs:
                continue
            registros.append(dict(frase=frase, fontes=citadas, sustenta=max(p['sustenta'] for p in probs),
                                  contradiz=max(p['contradiz'] for p in probs)))
        return registros

    def alertas(self, registros):
        alertas = []
        for r in registros:
            if r['sustenta'] >= self.limiar:
                continue
            fontes = ', '.join(f'Fonte {n}' for n in r['fontes'])
            inicio = limpar_frase(r['frase'])[:60]     # no detalhe: a deduplicação do validador usa (código, detalhe)
            if r['contradiz'] >= self.limiar_contradiz:
                alertas.append(dict(codigo='nli_contradiz', frase=r['frase'].strip()[:200],
                                    detalhe=f'{fontes} contradiz "{inicio}…" (contradiz {r["contradiz"]:.2f})'))
            else:
                alertas.append(dict(codigo='nli_nao_sustentada', frase=r['frase'].strip()[:200],
                                    detalhe=f'{fontes} não sustenta "{inicio}…" (sustenta {r["sustenta"]:.2f})'))
        return alertas

    def __call__(self, frases, fontes):
        return self.alertas(self.conferir(frases, fontes))
