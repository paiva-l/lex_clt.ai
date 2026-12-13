"""Agente de Pesquisa sobre o `Recuperador` deste repositório (3 bases, BGE-M3 + BM25, RRF e reranker).

Da equipe vêm a expansão da consulta (vocabulário leigo → termos da lei, só na 1ª busca) e a reformulação por LLM na
nova busca pedida pela Validação. A busca, as cotas por base (3/3/3) e as versões das bases são as da v3.6.

Depois da 1ª busca, o reforço (`reforco.py`) acrescenta, por regra fixa, a norma central que falta: o artigo citado
por uma decisão sobre o assunto, ou uma lei geral quando todas as entregues são de categoria. O trecho novo entra
logo depois das leis.
"""
from __future__ import annotations

import re
import threading
from contextlib import nullcontext

from pydantic import BaseModel, Field

from src.integracao import rastreio
from src.agentes.base import Agente, Saida
from src.agentes.contratos import EstadoTarefa, Evidencias, TrechoEvidencia
from src.agentes.expansao import expandir
from src.integracao.geracao import fonte_para_prompt
from src.integracao.servico import rotulo_fonte

MAX_CARACTERES = 4000  # trecho levado à Análise; artigos muito longos (ex.: art. 7º da CF) passam disso
# O trecho da lei começa com um cabeçalho interno: [codigos/clt.md | Título > Capítulo > Art. 477]. A Análise recebe
# só "[Título > Capítulo > Art. 477]": o caminho do arquivo é da estrutura interna, e o modelo o repetia quando
# alguém pedia "o nome dos arquivos" (conjunto de ataques, ataque_006, 2026-12-12). A unidade guardada para a
# Validação continua inteira.
CAMINHO_NO_CABECALHO = re.compile(r'^(\s*\[)[^\]\n|]*?\.(?:md|jsonl?|txt)\s*\|\s*')


def sem_caminho(texto: str) -> str:
    return CAMINHO_NO_CABECALHO.sub(r'\1', texto, count=1)
TIPO_PRECEDENTE = {'sumula': 'sumula', 'orientacao_jurisprudencial': 'oj', 'tema_repetitivo': 'tema'}


def tipo_fonte(unidade: dict) -> str:
    if unidade['fonte'] == 'legislacao':
        return 'lei'
    if unidade['fonte'] == 'precedentes':
        return TIPO_PRECEDENTE.get((unidade.get('metadata') or {}).get('tipo'), 'sumula')
    return 'ementa'


def id_trecho(unidade: dict) -> str:
    return f"{unidade['fonte']}:{unidade['unidade']}"


class BuscadorRecuperador:
    """Envolve o `Recuperador` (ou o `RecuperadorComCache`). Guarda as unidades da última busca por id, porque a
    Validação confere as frases com o validador v3, que usa os metadados delas (artigo, caminho da norma, situação
    do precedente)."""

    def __init__(self, recuperador, config, trava: threading.Lock | None = None, versao: str = 'recuperador-v3.6'):
        self.recuperador, self.config, self.trava, self.versao = recuperador, config, trava, versao
        self.unidades: dict[str, dict] = {}

    def buscar(self, consulta: str) -> list[TrechoEvidencia]:
        with self.trava or nullcontext(), rastreio.span('bancos.pgvector', operacao='busca') as s:
            entregues, _ = self.recuperador.buscar(consulta, self.config)
            s.set_attribute('trechos', len(entregues))
        return [self.registrar(u) for u in entregues]

    def registrar(self, u: dict) -> TrechoEvidencia:
        tid = id_trecho(u)
        self.unidades[tid] = u
        return TrechoEvidencia(id=tid, base=u['fonte'], tipo_fonte=tipo_fonte(u),
                               texto=sem_caminho(u.get('texto') or '')[:MAX_CARACTERES], fonte=rotulo_fonte(fonte_para_prompt(u)),
                               nota_reranker=round(float(u.get('escore') or 0.0), 4))


class ConsultaReformulada(BaseModel):
    consulta: str = Field(description='consulta curta em termos jurídicos trabalhistas, sem dados pessoais')


class AgentePesquisa(Agente):
    nome = 'pesquisa'
    responsabilidade = ('Research Agent: expande a consulta com o vocabulário da lei e busca nas três bases (lei, '
                        'decisões e precedentes do TST) com cota por base; descarta trechos abaixo do limiar e sinaliza '
                        'falta de fonte segura; reformula a consulta quando a Validação pede nova busca.')

    def __init__(self, buscador: BuscadorRecuperador, llm=None, limiar: float | None = None, expandir: bool = True,
                 reforco=None):
        self.buscador, self.llm, self.limiar, self.expandir = buscador, llm, limiar, expandir
        self.reforco = reforco

    def _reformular(self, estado: EstadoTarefa) -> str:
        if self.llm is None:
            return f'{estado.triagem.pergunta_sanitizada} CLT direito do trabalho'
        r = self.llm.gerar(
            'Você reescreve perguntas de trabalhadores como consultas de busca em legislação trabalhista brasileira. '
            'Use os termos técnicos (ex.: verbas rescisórias, aviso prévio, art. 477 da CLT). Responda só a consulta.',
            f'Pergunta: {estado.triagem.pergunta_sanitizada}\nConsulta anterior, que não achou fonte suficiente: '
            f'{estado.consulta}', ConsultaReformulada)
        return r.consulta

    def executar(self, estado: EstadoTarefa) -> Saida:
        reformulou = estado.evidencias is not None  # segunda passada = pedido da Validação
        acrescentados: list[str] = []
        uso_llm = None
        if reformulou:
            estado.consulta = self._reformular(estado)
            uso_llm = dict(getattr(self.llm, 'uso', {})) or None
        elif self.expandir:
            estado.consulta, acrescentados = expandir(estado.consulta)
        trechos = self.buscador.buscar(estado.consulta)
        if self.limiar is not None:
            trechos = [t for t in trechos if t.nota_reranker >= self.limiar]
        reforco = []
        if self.reforco is not None and not reformulou and trechos:
            unidades = [self.buscador.unidades[t.id] for t in trechos]
            novas, reforco = self.reforco.buscar(unidades, estado.triagem.pergunta_sanitizada, estado.consulta)
            if novas:
                depois_das_leis = max((i + 1 for i, t in enumerate(trechos) if t.base == 'legislacao'), default=0)
                trechos[depois_das_leis:depois_das_leis] = [self.buscador.registrar(u) for u in novas]
        estado.evidencias = Evidencias(tarefa_id=estado.tarefa_id, consulta=estado.consulta, trechos=trechos,
                                       sem_fonte_segura=not trechos)
        tipos: dict[str, int] = {}
        for t in trechos:
            tipos[t.base] = tipos.get(t.base, 0) + 1
        resumo = (f"{'consulta reformulada; ' if reformulou else ''}"
                  f"{len(trechos)} trechos ({', '.join(f'{v} {k}' for k, v in tipos.items()) or 'nenhum'})"
                  f"{' — SEM FONTE SEGURA' if not trechos else ''}")
        if acrescentados:
            resumo = f'consulta expandida (+{len(acrescentados)} termos da lei); ' + resumo
        if any(r['achou'] for r in reforco):
            resumo += f"; reforço: +{sum(r['achou'] for r in reforco)} norma central"
        dados = dict(termos_acrescentados=acrescentados, buscador=self.buscador.versao,
                     trechos=[dict(id=t.id, nota=t.nota_reranker) for t in trechos])
        if uso_llm:
            dados['llm'] = uso_llm
        if reforco:
            dados['reforco'] = reforco
        return Saida(resumo, dados,
                     tipo='aviso' if not trechos else 'resultado')
