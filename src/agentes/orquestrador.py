"""Orquestrador: estado explícito, roteamento entre agentes e rastro de todas as mensagens.

Fluxo (o mesmo da equipe, `worker/evidencia/agentes/orquestrador.py`): Triagem → Pesquisa → Análise → Comunicação →
Validação → resposta, com dois laços pedidos pela Validação: "refazer frases" (volta à Análise, 1×) e "nova busca"
(volta à Pesquisa, 1×). Nenhuma frase chega ao usuário sem passar pela Validação.
"""
from __future__ import annotations

import time
import uuid
from collections.abc import Callable

from src.agentes.base import Agente, Saida
from src.agentes.contratos import EstadoTarefa, RespostaVerificada, Versoes
from src.integracao import guardrails as g
from src.integracao import rastreio

MAX_PASSOS = 12
PROXIMO = {'pesquisa': 'analise', 'analise': 'comunicacao', 'comunicacao': 'validacao'}


class Orquestrador:
    nome = 'orquestrador'
    responsabilidade = ('Coordena a tarefa: mantém o estado, chama o agente seguinte, aplica os limites de '
                        'retentativa (1 reescrita, 1 nova busca) e registra o rastro.')

    def __init__(self, triagem: Agente, pesquisa: Agente, analise: Agente, comunicacao: Agente, validacao: Agente,
                 ao_chamar: Callable[[str, EstadoTarefa], None] | None = None):
        """`ao_chamar(nome_do_agente, estado)`: avisado antes de cada agente (o serviço mostra a etapa na página)."""
        self.agentes = {a.nome: a for a in (triagem, pesquisa, analise, comunicacao, validacao)}
        self.ao_chamar = ao_chamar or (lambda nome, estado: None)

    def _chamar(self, estado: EstadoTarefa, nome: str, pedido: str) -> Saida:
        r = estado.rastro
        r.registrar('orquestrador', nome, 'pedido', pedido)
        self.ao_chamar(nome, estado)
        t0 = time.perf_counter()
        with rastreio.span(f'pedidos.{nome}', agente=nome) as s:
            saida = self.agentes[nome].executar(estado)
            s.set_attribute('saida', saida.tipo)
        ms = round((time.perf_counter() - t0) * 1000, 1)
        if saida.tipo == 'devolucao':
            r.registrar(nome, saida.devolver_para, 'devolucao', saida.resumo, dados=saida.dados, ms=ms,
                        motivo='; '.join(f'frase {k}: {v}' for k, v in estado.frases_para_refazer.items()) or None)
        else:
            r.registrar(nome, 'orquestrador', saida.tipo, saida.resumo, dados=saida.dados, ms=ms)
        return saida

    def responder(self, pergunta: str, persona: str = 'leigo', tarefa_id: str | None = None) -> EstadoTarefa:
        estado = EstadoTarefa(tarefa_id=tarefa_id or uuid.uuid4().hex[:12], pergunta=pergunta, persona=persona)
        self._chamar(estado, 'triagem', 'classificar a intenção da pergunta')
        if not estado.triagem.segue_para_busca:
            estado.resposta = RespostaVerificada(tarefa_id=estado.tarefa_id, frases=[], versoes=Versoes(),
                                                 avisos=[estado.triagem.resposta_fixa, g.AVISO_LEGAL])
            return estado

        proximo, passos = 'pesquisa', 0
        pedidos = {'pesquisa': 'buscar trechos de lei, decisões e precedentes para a consulta',
                   'analise': 'explicar a pergunta frase a frase, cada frase com o trecho que a sustenta',
                   'comunicacao': f"adaptar a explicação ao público '{persona}' sem mudar o conteúdo",
                   'validacao': 'conferir cada frase contra o trecho citado e liberar só o que for sustentado'}
        while proximo and passos < MAX_PASSOS:
            passos += 1
            saida = self._chamar(estado, proximo, pedidos[proximo])
            if proximo == 'validacao':
                proximo = saida.devolver_para  # None = resposta liberada
                if proximo == 'analise':
                    pedidos['analise'] = 'reescrever as frases reprovadas usando o motivo da Validação'
                elif proximo == 'pesquisa':
                    pedidos['pesquisa'] = 'nova busca com consulta reformulada (nenhuma frase teve fonte)'
            else:
                proximo = PROXIMO[proximo]
        return estado
