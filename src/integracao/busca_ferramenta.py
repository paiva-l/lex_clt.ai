"""Executor da ferramenta `buscar_fontes` do experimento da v3.6 (ver `ferramentas.py`), 2026-12-01.

Para cada chamada do modelo:
  1. com `referencia` ("art. 73 da CLT", "Súmula 60 do TST", "Lei 8.036/1990"): busca a norma exata, com a mesma
     busca da segunda passada (`complementar.BuscaComplementar`): o artigo do código, o artigo da lei mais próximo
     da consulta ou o precedente pelo número;
  2. sem referência, ou se a norma não estiver na base: busca a `consulta` só na `base` pedida, com a mesma busca da
     v3.5 (semântica + palavras + reranker), e fica com as melhores unidades que ainda não foram entregues.
No máximo `MAX_FONTES_POR_CHAMADA` fontes por chamada e `MAX_FONTES_NOVAS` no total. Nada vem de fora da base.
"""
from __future__ import annotations

import dataclasses
import re

from . import duas_etapas as de
from . import ferramentas as fe
from .complementar import BuscaComplementar, fontes_validador, normas_faltantes
from .geracao import fonte_para_prompt

# Leis que valem só para uma categoria (pistas da instrução 2 da escolha v3.6).
LEIS_DE_CATEGORIA = {'lei-5889-1973': 'do trabalhador rural', 'lcp-150-2015': 'do empregado doméstico',
                     'lei-6019-1974': 'do trabalho temporário e da terceirização', 'lei-11788-2008': 'do estágio'}
MAX_PISTAS_CITACAO = 2


def _parte_especial_da_clt(contexto):
    """Nome do capítulo (ou da seção, no capítulo I) do Título III da CLT, das normas especiais; senão, None."""
    if not contexto or 'NORMAS ESPECIAIS DE TUTELA' not in contexto.upper():
        return None
    partes = [p.strip() for p in contexto.strip('[]').split('>')]
    capitulo = next((p for p in partes if p.upper().startswith('CAPÍTULO')), '')
    secao = next((p for p in partes if p.upper().startswith('SEÇÃO') and '—' in p), '')
    nome = secao if capitulo.upper().startswith('CAPÍTULO I ') and secao else capitulo
    nome = re.sub(r'^(CAPÍTULO|SEÇÃO)\s+[IVXLA-]+\s*—\s*', '', nome, flags=re.I).strip()
    return nome.capitalize() if nome else 'normas especiais de tutela do trabalho'


GENERICAS = {'trabalho', 'trabalha', 'trabalhar', 'trabalhador', 'trabalhadora', 'empregado', 'empregada', 'empregador', 'empresa', 'direito',
             'direitos', 'contrato', 'pode', 'posso', 'quais', 'qual', 'quando', 'como', 'quanto', 'sobre', 'legislacao',
             'trabalhista', 'trabalhistas', 'justica', 'regras', 'valem', 'existe', 'tenho', 'devo', 'deve', 'preciso',
             'receber', 'pagar', 'paga', 'pago', 'outra', 'outro', 'mesmo', 'mesma', 'ainda', 'depois', 'antes', 'durante'}


def _sem_acento(texto):
    import unicodedata
    return ''.join(c for c in unicodedata.normalize('NFD', texto.lower()) if unicodedata.category(c) != 'Mn')


# Palavras da pergunta que aparecem com outra forma nas fontes ("noite" na pergunta, "noturno" na decisão). Não vão
# para sinonimos.py, que é da busca congelada da v3.5.
RELACIONADAS = {'noite': ('noturno', 'noturna'), 'madrugada': ('noturno', 'noturna'), 'gravida': ('gestante',),
                'demitido': ('dispensa',), 'demitida': ('dispensa',), 'mandado': ('dispensa',), 'carteira': ('registro', 'ctps')}


def _radicais(texto):
    """Primeiras 6 letras das palavras de 5 letras ou mais ("adicional" e "adicionais" contam como a mesma)."""
    return {p[:6] for p in re.findall(r'[a-z]{5,}', _sem_acento(texto or ''))}


def palavras_da_pergunta(pergunta):
    """Radicais que identificam o assunto da pergunta: as palavras dela (sem as genéricas do Direito do Trabalho), os
    sinônimos jurídicos da busca e as formas de `RELACIONADAS`."""
    from .sinonimos import expandir
    palavras = {p for p in re.findall(r'[a-z]{5,}', _sem_acento(pergunta or '')) if p not in GENERICAS}
    palavras |= {r for p in palavras for r in RELACIONADAS.get(p, ())}
    extras = _sem_acento(expandir(pergunta or ''))[len(_sem_acento(pergunta or '')):]
    palavras |= {p for p in re.findall(r'[a-z]{5,}', extras) if p not in GENERICAS}
    return {p[:6] for p in palavras}


def _frases_do_assunto(texto, palavras):
    """Frases do texto que têm alguma palavra do assunto da pergunta (para achar as citações que importam)."""
    # Quebra só antes de maiúscula: "art. 73" e "Súmula n. 60" não podem virar duas frases.
    frases = re.split(r'(?<=[.;:])\s+(?=[A-ZÁÉÍÓÚÂÊÔÃÕÇ])|\n+', texto)
    return [f for f in frases if palavras & _radicais(f)]


def pistas(fontes, pergunta=None):
    """Pistas para a verificação da escolha v3.6, tiradas só do texto e dos metadados das fontes entregues:
    leis que valem para uma categoria e artigos de código (CLT, CF, CPC, CC) citados por decisões que não estão entre
    as fontes. A citação só vira pista se estiver numa frase com uma palavra do assunto da `pergunta`: decisões citam
    muitas normas de passagem (processo, prova, honorários). Números de lei e precedentes citados ficam de fora: nas
    111 perguntas da v3.5, eram quase sempre remissões de passagem ou números lidos errado."""
    palavras = palavras_da_pergunta(pergunta)
    saida, leis, especiais = [], 0, 0
    for n, f in enumerate(fontes, 1):
        if f['fonte'] != 'legislacao':
            continue
        leis += 1
        caminho = f.get('caminho_relativo') or ''
        nome = ' '.join(x for x in (f.get('artigo_ref'), de._nome_lei(caminho)) if x)
        categoria = next((c for chave, c in LEIS_DE_CATEGORIA.items() if chave in caminho), None)
        if categoria:
            especiais += 1
            saida.append(f'A Fonte {n} ({nome}) é regra {categoria}, não a regra geral dos empregados.')
        elif 'consolidacao-das-leis-do-trabalho' in caminho and _parte_especial_da_clt(f.get('contexto')):
            especiais += 1
            saida.append(f'A Fonte {n} ({nome}) é norma especial da CLT: «{_parte_especial_da_clt(f.get("contexto"))}».')
    if leis and especiais == leis:
        saida.append('Nenhuma das leis entregues é a regra geral dos empregados: todas são de uma categoria ou normas '
                     'especiais.')
    # A norma citada "está entre as fontes" só se vier na lei entregue ou em outro precedente: o validador também
    # aceita a menção no texto de qualquer fonte, e aí a própria decisão que cita a norma a esconderia.
    vistas, citacoes = set(), []
    for n, f in enumerate(fontes, 1):
        if f['fonte'] != 'jurisprudencia':
            continue
        validador = fontes_validador([x for x in fontes if x is not f and x['fonte'] != 'jurisprudencia'])
        trecho = '\n'.join(_frases_do_assunto(f['conteudo'], palavras))
        for falta in normas_faltantes(trecho, validador) if trecho else []:
            if falta['tipo'] == 'codigo' and falta['rotulo'] not in vistas:
                vistas.add(falta['rotulo'])
                citacoes.append(f'A Fonte {n} (decisão) cita {falta["rotulo"]}, que não está entre as fontes.')
    return saida + citacoes[:MAX_PISTAS_CITACAO]


PISTA_SEM_REGRA_GERAL = 'Nenhuma das leis entregues é a regra geral dos empregados'
MARCA_CITACAO = ' (decisão) cita '


def gatilho(lista_pistas):
    """A escolha recebe a ferramenta? Só com indício de que falta a norma central: nenhuma lei entregue é a regra
    geral, ou uma decisão cita, numa frase sobre o assunto, um artigo de código que não está entre as fontes. Sem
    indício, o pedido fica idêntico ao da v3.5 (medição de 2026-12-01: a instrução 2 em todas as perguntas mudou a
    escolha onde não precisava e baixou as aprovações de 96 para 93 e de 19 para 16)."""
    return any(p.startswith(PISTA_SEM_REGRA_GERAL) or MARCA_CITACAO in p for p in lista_pistas or [])


class ExecutorFerramentas:
    """`recuperador`: `recuperacao.Recuperador`; `config`: `recuperacao.Configuracao` da busca inicial."""

    def __init__(self, recuperador, config, busca_complementar=None):
        self.r, self.config = recuperador, config
        self.complementar = busca_complementar or BuscaComplementar(recuperador)

    def por_referencia(self, referencia, consulta, vistas):
        faltantes = normas_faltantes(referencia, [])
        if not faltantes:
            return []
        achadas = self.complementar.buscar(consulta or referencia, faltantes[:1], ja_entregues=vistas, limite=1)
        return [f for _, f in achadas if f is not None]

    def por_consulta(self, consulta, base, vistas, quantas):
        cfg = dataclasses.replace(self.config, fontes=(base,), entrega_por_fonte={base: quantas + len(vistas)})
        entregues, _ = self.r.buscar(consulta, cfg)
        return [fonte_para_prompt(u) for u in entregues if u['unidade'] not in vistas][:quantas]

    def __call__(self, pedido, chamadas):
        vistas = {f['unidade'] for f in pedido['fontes']}
        total, resultados = 0, []
        for c in chamadas:
            consulta, base, referencia, erro = fe.validar_argumentos(c)
            if erro:
                resultados.append(dict(fontes=[], aviso=erro, origem=None))
                continue
            vagas = min(fe.MAX_FONTES_POR_CHAMADA, fe.MAX_FONTES_NOVAS - total)
            if vagas <= 0:
                resultados.append(dict(fontes=[], aviso=f'limite de {fe.MAX_FONTES_NOVAS} fontes novas atingido', origem=None))
                continue
            novas, origem = [], None
            if not referencia and normas_faltantes(consulta, []):
                referencia = consulta      # o modelo pôs a norma ("art. 145 da CLT") na consulta, não na referência
            if referencia:
                novas, origem = self.por_referencia(referencia, consulta, vistas)[:vagas], 'referencia'
            if not novas and consulta:
                novas, origem = self.por_consulta(consulta, base, vistas, vagas), 'consulta'
            for f in novas:
                vistas.add(f['unidade'])
            total += len(novas)
            aviso = None if novas else ('a norma não está na base e a consulta não trouxe fonte nova' if referencia
                                        else 'a consulta não trouxe fonte nova')
            resultados.append(dict(fontes=novas, aviso=aviso, origem=origem if novas else None))
        return resultados
