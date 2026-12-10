"""Agente de Pesquisa sobre o `Recuperador` deste repositório (3 bases, BGE-M3 + BM25, RRF e reranker).

Da equipe vêm a expansão da consulta (vocabulário leigo → termos da lei, só na 1ª busca) e a reformulação por LLM na
nova busca pedida pela Validação. A busca, as cotas por base (3/3/3) e as versões das bases são as da v3.6.
"""
from __future__ import annotations

import threading
from contextlib import nullcontext

from pydantic import BaseModel, Field

from src.agentes.base import Agente, Saida
from src.agentes.contratos import EstadoTarefa, Evidencias, TrechoEvidencia
from src.agentes.expansao import expandir
from src.integracao.geracao import fonte_para_prompt
from src.integracao.servico import rotulo_fonte

MAX_CARACTERES = 4000  # trecho levado à Análise; artigos muito longos (ex.: art. 7º da CF) passam disso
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
        with self.trava or nullcontext():
            entregues, _ = self.recuperador.buscar(consulta, self.config)
        trechos = []
        for u in entregues:
            tid = id_trecho(u)
            self.unidades[tid] = u
            trechos.append(TrechoEvidencia(id=tid, base=u['fonte'], tipo_fonte=tipo_fonte(u),
                                           texto=(u.get('texto') or '')[:MAX_CARACTERES],
                                           fonte=rotulo_fonte(fonte_para_prompt(u)),
                                           nota_reranker=round(float(u.get('escore') or 0.0), 4)))
        return trechos


class ConsultaReformulada(BaseModel):
    consulta: str = Field(description='consulta curta em termos jurídicos trabalhistas, sem dados pessoais')


class AgentePesquisa(Agente):
    nome = 'pesquisa'
    responsabilidade = ('Research Agent: expande a consulta com o vocabulário da lei e busca nas três bases (lei, '
                        'decisões e precedentes do TST) com cota por base; descarta trechos abaixo do limiar e sinaliza '
                        'falta de fonte segura; reformula a consulta quando a Validação pede nova busca.')

    def __init__(self, buscador: BuscadorRecuperador, llm=None, limiar: float | None = None, expandir: bool = True):
        self.buscador, self.llm, self.limiar, self.expandir = buscador, llm, limiar, expandir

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
        if reformulou:
            estado.consulta = self._reformular(estado)
        elif self.expandir:
            estado.consulta, acrescentados = expandir(estado.consulta)
        trechos = self.buscador.buscar(estado.consulta)
        if self.limiar is not None:
            trechos = [t for t in trechos if t.nota_reranker >= self.limiar]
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
        return Saida(resumo, dict(termos_acrescentados=acrescentados, buscador=self.buscador.versao,
                                  trechos=[dict(id=t.id, nota=t.nota_reranker) for t in trechos]),
                     tipo='aviso' if not trechos else 'resultado')
