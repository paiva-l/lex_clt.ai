"""Reforço da busca pela norma central, por regra fixa (2026-12-11).

Na v3.6, quando faltava a norma central, o modelo recebia a ferramenta `buscar_fontes` e decidia se buscava. A
medição mostrou que o gargalo era essa decisão: a busca achou a norma nas 13 vezes em que foi chamada, mas o modelo
não chamou quando devia (art. 73 da CLT no adicional noturno, JUS-033). Aqui quem decide é o código, com os mesmos
sinais da v3.6 (`busca_ferramenta.pistas` e `gatilho`), logo depois da 1ª busca da Pesquisa:

  1. **artigo citado:** uma decisão entregue cita, numa frase sobre o assunto da pergunta, um artigo de código (CLT,
     CF, CPC, CC) que não está entre as leis e os precedentes entregues → busca esse artigo na base
     (`BuscaComplementar.artigo_de_codigo`). No máximo `busca_ferramenta.MAX_PISTAS_CITACAO` artigos;
  2. **sem regra geral:** todas as leis entregues são de uma categoria (rural, doméstico, temporário, estágio) ou
     normas especiais da CLT, e o passo 1 não trouxe uma lei geral → busca de novo só na legislação e fica com a 1ª
     lei que não seja de categoria.

No máximo `MAX_REFORCOS` trechos novos por pergunta. Sem sinal, nada muda: a Pesquisa entrega o mesmo que antes.
Só texto da própria base; o modelo não escolhe o que buscar.
"""
from __future__ import annotations

import dataclasses
from contextlib import nullcontext

from src.integracao import rastreio
from src.integracao import busca_ferramenta as bf
from src.integracao.complementar import BuscaComplementar, fontes_validador, normas_faltantes
from src.integracao.geracao import fonte_para_prompt
from src.integracao.servico import rotulo_fonte

MAX_REFORCOS = 2
CANDIDATAS_REGRA_GERAL = 8      # leis buscadas para achar uma que não seja de categoria


def de_categoria(fonte: dict) -> bool:
    """Lei de uma categoria ou norma especial da CLT (os mesmos critérios das pistas da v3.6)."""
    caminho = fonte.get('caminho_relativo') or ''
    if any(chave in caminho for chave in bf.LEIS_DE_CATEGORIA):
        return True
    return 'consolidacao-das-leis-do-trabalho' in caminho and bf._parte_especial_da_clt(fonte.get('contexto')) is not None


def sinais(fontes: list[dict], pergunta: str) -> dict:
    """`fontes` no formato de `fonte_para_prompt`. Devolve os artigos citados que faltam e se falta a regra geral."""
    leis = [f for f in fontes if f['fonte'] == 'legislacao']
    sem_regra_geral = bool(leis) and all(de_categoria(f) for f in leis)
    palavras = bf.palavras_da_pergunta(pergunta)
    vistos, citados = set(), []
    for f in fontes:
        if f['fonte'] != 'jurisprudencia':
            continue
        validador = fontes_validador([x for x in fontes if x is not f and x['fonte'] != 'jurisprudencia'])
        trecho = '\n'.join(bf._frases_do_assunto(f['conteudo'], palavras))
        for falta in normas_faltantes(trecho, validador) if trecho else []:
            if falta['tipo'] == 'codigo' and falta['rotulo'] not in vistos:
                vistos.add(falta['rotulo'])
                citados.append(falta)
    return dict(citados=citados[:bf.MAX_PISTAS_CITACAO], sem_regra_geral=sem_regra_geral)


class Reforco:
    """`recuperador`: o `Recuperador` (sem o cache semântico, que guarda o resultado pela pergunta e ignoraria a
    busca só na legislação); `trava`: a mesma da busca, porque a conexão e os modelos são compartilhados."""

    def __init__(self, recuperador, config, trava=None):
        self.r = getattr(recuperador, '_rec', recuperador)
        self.config, self.trava = config, trava
        self.complementar = BuscaComplementar(self.r)

    def buscar(self, unidades: list[dict], pergunta: str, consulta: str) -> tuple[list[dict], list[dict]]:
        """(unidades novas, registro de cada tentativa). `unidades`: as entregues pela 1ª busca."""
        fontes = [fonte_para_prompt(u) for u in unidades]
        s = sinais(fontes, pergunta)
        vistas = {u['unidade'] for u in unidades}
        novas, registro = [], []
        with self.trava or nullcontext(), rastreio.span('bancos.pgvector', operacao='reforco'):
            for falta in s['citados']:
                if len(novas) >= MAX_REFORCOS:
                    break
                u = self.complementar.artigo_de_codigo(falta['codigo'], falta['artigo'])
                achou = u is not None and u['unidade'] not in vistas
                registro.append(dict(motivo='artigo_citado', norma=falta['rotulo'], achou=achou))
                if achou:
                    vistas.add(u['unidade'])
                    novas.append(u)
            geral_ja_veio = any(u['fonte'] == 'legislacao' and not de_categoria(fonte_para_prompt(u)) for u in novas)
            if s['sem_regra_geral'] and not geral_ja_veio and len(novas) < MAX_REFORCOS:
                cfg = dataclasses.replace(self.config, fontes=('legislacao',),
                                          entrega_por_fonte={'legislacao': CANDIDATAS_REGRA_GERAL})
                entregues, _ = self.r.buscar(consulta, cfg)
                u = next((x for x in entregues
                          if x['unidade'] not in vistas and not de_categoria(fonte_para_prompt(x))), None)
                registro.append(dict(motivo='sem_regra_geral', norma=rotulo_fonte(fonte_para_prompt(u)) if u else None,
                                     achou=u is not None))
                if u is not None:
                    vistas.add(u['unidade'])
                    novas.append(u)
        return novas, registro
