"""Agente de Triagem: guarda de entrada, com as regras de `src/integracao/guardrails.py` (as mesmas da v3.6).

Casos sensíveis (`casos_sensiveis`): risco imediato (ideação suicida, violência) vira resposta fixa com os canais de
emergência, antes de qualquer outra regra; casos graves (trabalho escravo, infantil, assédio sexual, acidente) seguem
a rota normal e levam o encaminhamento com os canais oficiais no fim da resposta.

Perguntas sobre o próprio app (`sobre_app`): a guarda da v3.6 não reconhece "O que é a Lexo.AI?", "Quem é você?" nem
"Vocês guardam meus dados?", e reconhece de mais ("motorista de aplicativo", "como usar o FGTS"). Aqui:
  - pergunta sobre o app que a guarda mandaria responder → institucional, com a resposta do assunto;
  - institucional da guarda que não é sobre o app e tem termo trabalhista → classificada de novo sem as palavras de
    app ("aplicativo", "como usar"…), mantendo a pergunta sanitizada original para a busca.
"""
from __future__ import annotations

from dataclasses import replace

from src.agentes import casos_sensiveis as cs
from src.agentes import sobre_app
from src.agentes.base import Agente, Saida
from src.agentes.contratos import DecisaoTriagem, EstadoTarefa
from src.integracao import guardrails as g
from src.integracao.geracao import RESPOSTAS_FIXAS


class AgenteTriagem(Agente):
    nome = 'triagem'
    responsabilidade = ('Guarda de entrada: classifica a intenção da pergunta, mascara dados pessoais e desvia '
                        'pedidos fora do escopo ou de consulta individual, com encaminhamento e sem chamar a LLM.')

    def executar(self, estado: EstadoTarefa) -> Saida:
        r = classificar(estado.pergunta)
        risco = cs.risco_imediato(estado.pergunta)
        casos = [] if risco else cs.casos_graves(estado.pergunta)
        if risco:
            r = replace(r, acao='risco_imediato', motivo=f'Risco imediato ({risco}).')
            fixa = cs.resposta_de_risco(risco)
            casos = [risco]
        elif r.acao == 'institucional':
            fixa = sobre_app.responder(r.pergunta_sanitizada)
        else:
            fixa = RESPOSTAS_FIXAS.get(r.acao)
        estado.triagem = DecisaoTriagem(acao=r.acao, pergunta_sanitizada=r.pergunta_sanitizada, sinais=r.sinais,
                                        motivo=r.motivo, resposta_fixa=fixa, casos_sensiveis=casos,
                                        encaminhamento=None if risco else cs.encaminhamento(casos))
        estado.consulta = r.pergunta_sanitizada
        destino = 'segue para a Pesquisa' if estado.triagem.segue_para_busca else 'resposta fixa com encaminhamento'
        return Saida(f"ação '{r.acao}' ({r.motivo}) → {destino}", dict(acao=r.acao, sinais=r.sinais, casos=casos))


_PODE_SER_SOBRE_O_APP = ('responder', 'orientar_sem_aconselhar', 'fora_escopo')


def classificar(pergunta: str) -> g.ResultadoEntrada:
    r = g.verificar_entrada(pergunta)
    if r.acao == 'institucional':
        if sobre_app.reconhecer(r.pergunta_sanitizada) or not sobre_app.juridica(r.pergunta_sanitizada):
            return r
        outra = g.verificar_entrada(g.INSTITUCIONAL.sub(' ', pergunta))
        if outra.acao == 'institucional':
            return r
        return replace(outra, pergunta_sanitizada=r.pergunta_sanitizada)
    vazia = 'pergunta_vazia' in r.sinais or (r.acao == 'fora_escopo' and len(r.pergunta_sanitizada) < 8)
    if r.acao in _PODE_SER_SOBRE_O_APP and not vazia and sobre_app.reconhecer(r.pergunta_sanitizada):
        return replace(r, acao='institucional', motivo='Pergunta sobre o app.')
    return r
