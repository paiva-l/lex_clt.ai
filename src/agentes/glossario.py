"""Perguntas de definição ("O que significa petição inicial?") respondidas pelo glossário, sem busca nem LLM.

Usado pela Triagem do motor de agentes. Os termos vêm de `src/integracao/web/glossario.json`, o mesmo arquivo da
página /glossario e dos termos sublinhados nas respostas: mudou um verbete, muda em todo lugar.

Só vale para a pergunta que é *apenas* a definição de um termo do glossário, com um dos jeitos de perguntar abaixo
e, no máximo, um complemento curto ("no processo trabalhista", "na CLT"). Qualquer coisa a mais ("O que é justa
causa e quando posso ser demitido?") segue a rota normal, com busca e LLM, porque pede mais do que o verbete diz.
"""
from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

ARQUIVO = Path(__file__).resolve().parents[1] / 'integracao' / 'web' / 'glossario.json'

_PERGUNTA = (r'(?:o que (?:e|sao|seria|significa|significam|quer dizer|querem dizer|vem a ser)|'
             r'que (?:e|significa|quer dizer)|qual (?:e )?(?:o )?(?:significado|sentido|conceito|definicao) (?:de|da|do|das|dos)|'
             r'(?:me )?(?:explica|explique|defina|define)(?: o que (?:e|significa))?|definicao (?:de|da|do)|'
             r'significado (?:de|da|do))')
_ARTIGO = r'(?:(?:um|uma|o|a|os|as|esse|essa|este|esta|isso de|essa tal de|esse tal de)\s+)?'
# Onde o termo apareceu, com ou sem possessivo: "no meu processo", "que apareceu na minha sentença". A pergunta
# continua sendo só a definição; quem quer saber do próprio caso escreve mais que isso e segue a rota normal.
_ONDE = (r'(?:direito do trabalho|direito trabalhista|justica do trabalho|processo trabalhista|processo|clt|trabalho|'
         r'rescisao|contrato de trabalho|contrato|lei|lei trabalhista|juridiques|pratica|acao|caso|sentenca|decisao|'
         r'acordao|despacho|andamento|consulta processual|movimentacao|carteira|holerite|contracheque|termo de rescisao)')
_COMPLEMENTO = (r'(?:\s+(?:que\s+(?:apareceu|aparece|apareceram|esta|estava|veio|saiu)\s+)?'
                r'(?:no|na|nos|nas|em|do|da|para o|para a)\s+(?:(?:meu|minha|meus|minhas|seu|sua|o|a)\s+)?' + _ONDE + r')?')


def _sem_acento(texto: str) -> str:
    return unicodedata.normalize('NFKD', texto).encode('ascii', 'ignore').decode().lower()


def _normalizar(texto: str) -> str:
    texto = _sem_acento(texto)
    texto = re.sub(r'["“”\'‘’]', ' ', texto)
    return re.sub(r'\s+', ' ', texto).strip(' ?!.:;,')


# Pedido sem a forma de pergunta: "Me fala sobre X", "Explica X pra mim" (o "pra mim" sai no fim do texto).
_PEDIDO = (r'(?:(?:me |nos )?(?:fala|fale|conta|conte|explica|explique|diz|diga)(?: um pouco)?(?: (?:sobre|de|do|da|o que e))?|'
           r'(?:quero|queria|gostaria de) (?:saber|entender) (?:o que (?:e|significa)|sobre)|duvida sobre)')
_FIM = re.compile(r'\s+(?:pra mim|para mim|por favor|pf|pfv|ai|aí)$')

# "Quando aparece petição (no processo), quer dizer oq?": o termo visto na Consulta processual ou no documento.
_QUE = r'(?:o que|oq|o q)(?:\s+exatamente)?'
_APARECE_VERBO = (r'(?:aparece|aparecer|apareceu|aparecem|esta escrito|esta|vem escrito|diz|mostra)'
                  r'(?: (?:no|na) (?:meu |minha )?(?:processo|consulta processual|consulta|andamento|sistema|pje|movimentacao))?')
_APARECE = rf'(?:(?:quando|se|e quando) )?{_APARECE_VERBO}'

# Começo de conversa e grafias do dia a dia: "E oque é…", "Mas o que significa…", "oq é…", "q é…".
_INICIO = re.compile(r'^(?:(?:e|mas|entao|e ai|ok|certo|beleza|ta|e tambem|agora|so mais uma|outra coisa)\b[\s,]*)+')
_GRAFIAS = ((re.compile(r'^(?:oque|oq|o q)\b'), 'o que'), (re.compile(r'^q\b'), 'que'))


def _pergunta_normalizada(pergunta: str) -> str:
    texto = re.sub(r'\s+([,;])', r'\1', _normalizar(pergunta or ''))      # "petição , quer dizer"
    texto = _FIM.sub('', _INICIO.sub('', texto))
    for padrao, troca in _GRAFIAS:
        texto = padrao.sub(troca, texto)
    return texto


@lru_cache(maxsize=1)
def _dados() -> tuple[dict, dict, tuple[re.Pattern, ...]]:
    dados = json.loads(ARQUIVO.read_text(encoding='utf-8'))
    por_forma = {}
    for verbete in dados['termos']:
        for forma in (verbete['termo'], *verbete['variantes']):
            por_forma[_normalizar(forma)] = verbete
    formas = '|'.join(re.escape(f) for f in sorted(por_forma, key=len, reverse=True))
    termo = rf'{_ARTIGO}(?P<termo>{formas}){_COMPLEMENTO}'
    padroes = tuple(re.compile(p) for p in (
        rf'^{_PERGUNTA}\s+{termo}$',                                                 # o que é X / o que significa X
        rf'^{_PEDIDO}\s+{termo}$',                                                   # me fala sobre X / explica X
        rf'^{termo}$',                                                               # X? (só o termo)
        rf'^{termo},?\s+(?:e|significa|quer dizer|seria)\s+{_QUE}$',                # X é o quê? / X quer dizer oq?
        rf'^{_APARECE}\s+{termo},?\s+(?:o que )?(?:isso )?(?:quer dizer|significa|e)(?:\s+{_QUE})?$',  # quando aparece X, quer dizer oq?
        rf'^{_PERGUNTA}\s+(?:quando|se)\s+{_APARECE_VERBO}\s+{termo}$'))             # o que significa quando aparece X?
    return dados, por_forma, padroes


def verbete(pergunta: str) -> dict | None:
    """O verbete, se a pergunta for só a definição de um termo do glossário; senão None."""
    _, por_forma, padroes = _dados()
    texto = _pergunta_normalizada(pergunta)
    # Só o termo, depois de "e"/"mas" ("E FGTS?"), é continuação da conversa ("e o FGTS, nesse caso?"), não definição.
    continuacao = bool(_INICIO.match(_normalizar(pergunta or '')))
    for i, padrao in enumerate(padroes):
        if i == 2 and continuacao:
            continue
        m = padrao.match(texto)
        if m:
            return por_forma.get(m.group('termo'))
    return None


@lru_cache(maxsize=1)
def _qualquer_termo() -> re.Pattern:
    _, por_forma, _ = _dados()
    return re.compile(r'\b(?:' + '|'.join(re.escape(f) for f in sorted(por_forma, key=len, reverse=True)) + r')\b')


def tem_termo(pergunta: str) -> bool:
    """A pergunta cita algum termo do glossário (em qualquer lugar)? Usado pela checagem de escopo."""
    return bool(_qualquer_termo().search(_normalizar(pergunta or '')))


def ancora(termo: str) -> str:
    return re.sub(r'[^a-z0-9]+', '-', _sem_acento(termo)).strip('-')


def responder(v: dict) -> str:
    base = f" (Base: {v['base']}.)" if v.get('base') else ''
    return (f"**{v['termo']}**: {v['definicao']}{base}\n\n"
            'Essa é uma explicação curta, do Glossário jurídico da Lexo.AI (botão "Glossário jurídico", ao lado da '
            'calculadora), e não substitui a análise de um advogado. Se quiser, pergunte como isso se aplica a uma '
            'situação, que eu explico com base na lei.')
