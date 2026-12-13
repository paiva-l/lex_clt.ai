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


@lru_cache(maxsize=1)
def _dados() -> tuple[dict, dict, re.Pattern]:
    dados = json.loads(ARQUIVO.read_text(encoding='utf-8'))
    por_forma = {}
    for verbete in dados['termos']:
        for forma in (verbete['termo'], *verbete['variantes']):
            por_forma[_normalizar(forma)] = verbete
    formas = '|'.join(re.escape(f) for f in sorted(por_forma, key=len, reverse=True))
    padrao = re.compile(rf'^{_PERGUNTA}\s+{_ARTIGO}(?P<termo>{formas}){_COMPLEMENTO}$')
    return dados, por_forma, padrao


def verbete(pergunta: str) -> dict | None:
    """O verbete, se a pergunta for só a definição de um termo do glossário; senão None."""
    _, por_forma, padrao = _dados()
    m = padrao.match(_normalizar(pergunta or ''))
    return por_forma.get(m.group('termo')) if m else None


def ancora(termo: str) -> str:
    return re.sub(r'[^a-z0-9]+', '-', _sem_acento(termo)).strip('-')


def responder(v: dict) -> str:
    base = f" (Base: {v['base']}.)" if v.get('base') else ''
    return (f"**{v['termo']}**: {v['definicao']}{base}\n\n"
            'Essa é uma explicação curta, do Glossário jurídico da Lexo.AI (botão "Glossário jurídico", ao lado da '
            'calculadora), e não substitui a análise de um advogado. Se quiser, pergunte como isso se aplica a uma '
            'situação, que eu explico com base na lei.')
