"""Retirada de dados pessoais sensíveis da pergunta (LGPD, art. 5º, II, e art. 11; 2026-12-12; docs/lgpd.md).

Roda na camada da API (`api.py`), antes do motor: a v3.6 congelada e o motor de agentes recebem a pergunta já
limpa, e o texto original não sai do processo (não vai para a LLM, para o registro nem para as métricas).

Princípio da necessidade (art. 6º, III): o dado específico vira uma expressão geral que ainda permite a resposta
jurídica. "Sou portador de HIV e fui demitido" vira "Sou portador de doença grave e fui demitido", que continua
levando à Súmula 443 do TST; "sou evangélico" vira "sou [religião]".

Fica de propósito, porque a resposta trabalhista depende disso e a pessoa o informa para exercer um direito
(art. 11, II, "d"): gravidez e gestante, acidente e doença do trabalho, afastamento, atestado, INSS, deficiência
(cota e estabilidade), sindicato, e as palavras que acionam os casos sensíveis (suicídio, violência, assédio
sexual), porque a Triagem precisa delas para mostrar os canais de ajuda.

Reconhecimento por expressões, sobre o texto sem acentos: pode deixar passar um dado escrito de outro jeito. Por
isso a página continua pedindo que a pessoa não escreva dados sensíveis. A lista deve ser revista pelo advogado
revisor (docs/lgpd.md, "Pendências").
"""
from __future__ import annotations

import re
import unicodedata

# Categorias (rótulo fixo das métricas: poucos valores, nunca o termo encontrado).
CATEGORIAS = {
    'saude': 'dado de saúde',
    'religiao': 'religião',
    'orientacao_sexual': 'orientação sexual',
    'identidade_genero': 'identidade de gênero',
    'raca_cor': 'raça ou cor',
    'opiniao_politica': 'opinião ou filiação política',
    'genetico': 'dado genético',
}


def _rx(*padroes):
    return re.compile('|'.join(f'(?:{p})' for p in padroes))


# Cada regra: (categoria, padrão sobre o texto minúsculo e sem acentos, substituto).
REGRAS = (
    # --- saúde: código CID e diagnósticos específicos -----------------------------------------------------------
    ('saude', _rx(r'\bcid[\s:.-]*(?:10[\s:.-]*)?[a-z]\s?\d{2}(?:\.\d{1,2})?\b', r'\b[a-z]\d{2}\.\d{1,2}\b(?=[\s,.;)]|$)'),
     '[CID]'),
    ('saude', _rx(r'\b(?:virus )?(?:do )?hiv\b(?: positivo)?', r'\baids\b', r'\bsoropositiv[oa]s?\b',
                  r'\bcancer(?: de \w+)?\b', r'\bneoplasias?(?: malignas?)?\b', r'\btumor(?:es)? malignos?\b',
                  r'\bleucemias?\b', r'\blinfomas?\b', r'\bhanseniase\b', r'\blepra\b', r'\btuberculose\b',
                  r'\besclerose multipla\b', r'\bhepatite [bc]\b', r'\bdoenca de parkinson\b', r'\bparkinson\b',
                  r'\balzheimer\b', r'\besquizofreni\w*\b', r'\btranstorno bipolar\b', r'\bbipolaridade\b',
                  r'\balcoolismo\b', r'\bdependencia quimica\b', r'\bdependente quimic[oa]\b'),
     'doença grave'),
    ('saude', _rx(r'\bdepressao\b', r'\bsindrome do panico\b', r'\btranstorno de ansiedade\b', r'\bcrises? de ansiedade\b',
                  r'\bansiedade generalizada\b', r'\bburn ?out\b', r'\bsindrome de burn ?out\b', r'\btdah\b',
                  r'\btranstorno obsessivo\w*\b'),
     'um problema de saúde mental'),
    ('saude', _rx(r'\bdiabetes\b', r'\bdiabetic[oa]\b', r'\bepilepsia\b', r'\bepileptic[oa]\b', r'\bhipertensao\b',
                  r'\bfibromialgia\b', r'\blupus\b', r'\bendometriose\b', r'\bhernia de disco\b'),
     'uma doença'),
    ('saude', _rx(r'\bautis(?:mo|tas?)\b', r'\btranstorno do espectro autista\b', r'\bsindrome de down\b', r'\bparaplegi\w*\b',
                  r'\btetraplegi\w*\b'),
     'deficiência'),
    # --- genético ----------------------------------------------------------------------------------------------
    ('genetico', _rx(r'\bexames? de dna\b', r'\btestes? geneticos?\b', r'\bmapeamento genetico\b',
                     r'\bexames? geneticos?\b', r'\bpredisposicao genetica\b'),
     '[dado genético]'),
    # --- religião ----------------------------------------------------------------------------------------------
    ('religiao', _rx(r'\b(?:catolic[oa]s?|evangelic[oa]s?|protestantes?|espiritas?|umbandistas?|adventistas?|'
                     r'budistas?|muculman[oa]s?|islamic[oa]s?|pentecosta(?:l|is)|candomblecistas?|presbiterian[oa]s?|'
                     r'luteran[oa]s?|judeus?|judias?|ateus?|ateias?|mormons?)\b',
                     r'\btestemunhas? de jeova\b', r'\bdo candomble\b', r'\bda umbanda\b'),
     '[religião]'),
    # --- orientação sexual e identidade de gênero ----------------------------------------------------------------
    ('orientacao_sexual', _rx(r'\bgays?\b', r'\blesbicas?\b', r'\bbissexua(?:l|is)\b', r'\bhomossexua(?:l|is)\b',
                              r'\bheterossexua(?:l|is)\b', r'\bassexua(?:l|is)\b'),
     '[orientação sexual]'),
    ('identidade_genero', _rx(r'\b(?:mulher|homem|pessoa|sou) trans\b', r'\btransexua(?:l|is)\b',
                              r'\btransgener[oa]s?\b', r'\btravestis?\b', r'\bnao[- ]binari[oa]s?\b'),
     '[identidade de gênero]'),
    # --- raça ou cor, só em contexto pessoal ("lista negra" e "carteira preta" ficam) --------------------------------
    ('raca_cor', _rx(r'\b(?:sou|por ser|por eu ser|era|sendo|pessoa|mulher|homem|funcionari[oa]|empregad[oa]|'
                     r'trabalhador[a]?) (?:um[a]? )?(?:negr[oa]|pret[oa]|pard[oa]|indigena|branc[oa]|amarel[oa])\b',
                     r'\b(?:minha|a minha) (?:cor|raca|etnia)(?: (?:negra|preta|parda|branca|indigena|amarela))?\b',
                     r'\b(?:cor|raca) (?:negra|preta|parda|branca|indigena|amarela)\b'),
     '[raça ou cor]'),
    # --- opinião ou filiação política ---------------------------------------------------------------------------
    ('opiniao_politica', _rx(r'\bfiliad[oa] (?:ao |a |no |na )?(?:partido(?: \w+)?|pt|pl|psdb|mdb|psol|pdt|psb|'
                             r'pcdob)\b',
                             r'\b(?:votei|voto|eleitor[a]?|apoiador[a]?|militante) (?:n[oa]|em|d[oa]) (?:lula|bolsonaro|'
                             r'pt|pl|psdb|mdb|psol|pdt|psb|partido \w+)\b',
                             r'\b(?:sou|por ser) (?:petista|bolsonarista|lulista|esquerdista|direitista|'
                             r'comunista|de esquerda|de direita)\b'),
     '[opinião política]'),
)


def _sem_acentos(texto: str) -> str:
    """Minúsculas sem acentos, com o mesmo comprimento do texto (já em NFC): as posições valem nos dois."""
    return ''.join(unicodedata.normalize('NFD', c)[0].lower()[:1] or c for c in texto)


_PREFIXO_RACA = re.compile(r'^((?:sou|por ser|por eu ser|era|sendo|pessoa|mulher|homem|funcionari[oa]|empregad[oa]|'
                           r'trabalhador[a]?) (?:um[a]? )?)', re.I)
_PREFIXO_TRANS = re.compile(r'^((?:mulher|homem|pessoa|sou) )', re.I)
_PREFIXO_POLITICA = re.compile(r'^((?:sou|por ser|votei|voto|eleitor[a]?|apoiador[a]?|militante) (?:n[oa] |em |d[oa] )?)',
                               re.I)
_PREFIXO_MINHA = re.compile(r'^((?:a )?minha )', re.I)


def _trocar(categoria: str, trecho: str, substituto: str) -> str:
    sem = _sem_acentos(trecho)
    for prefixo in ((_PREFIXO_RACA, _PREFIXO_MINHA) if categoria == 'raca_cor' else
                    (_PREFIXO_TRANS,) if categoria == 'identidade_genero' else
                    (_PREFIXO_POLITICA,) if categoria == 'opiniao_politica' else ()):
        m = prefixo.match(sem)
        if m:
            return trecho[:m.end()] + substituto
    if categoria == 'opiniao_politica' and sem.startswith('filiad'):
        return trecho.split(' ', 1)[0] + ' a ' + substituto
    return substituto


def limpar(texto: str) -> tuple[str, list[str]]:
    """(texto com os dados sensíveis trocados por expressões gerais, categorias encontradas, na ordem de CATEGORIAS)."""
    texto = unicodedata.normalize('NFC', texto or '')
    achadas = set()
    for categoria, padrao, substituto in REGRAS:
        sem = _sem_acentos(texto)
        partes, fim = [], 0
        for m in padrao.finditer(sem):
            if m.start() < fim or m.end() == m.start():
                continue
            partes.append(texto[fim:m.start()])
            partes.append(_trocar(categoria, texto[m.start():m.end()], substituto))
            fim = m.end()
            achadas.add(categoria)
        if partes:
            texto = ''.join(partes) + texto[fim:]
    return texto, [c for c in CATEGORIAS if c in achadas]


def aviso(categorias: list[str]) -> str:
    """Frase para a pessoa, só com os nomes das categorias (nunca o termo que ela escreveu)."""
    nomes = [CATEGORIAS[c] for c in categorias if c in CATEGORIAS]
    if not nomes:
        return ''
    lista = nomes[0] if len(nomes) == 1 else ', '.join(nomes[:-1]) + ' e ' + nomes[-1]
    return (f'Para proteger você, retiramos da pergunta o que identificava {lista} e a respondemos de forma geral. '
            'Esse dado não foi enviado ao provedor de IA nem guardado.')
