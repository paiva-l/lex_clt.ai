"""Campo Consulta processual da página do LexIA (2026-12-03).

Fluxo de um clique em Consultar:
  1. regras da consulta processual dos guardrails (`verificar_consulta_processual`): só o número completo;
  2. Agente de Consulta Processual: chama o DataJud pelo MCP e organiza as movimentações (`agente.py`);
  3. agente de resposta: o texto curto do pedido escolhido (`resposta.py`);
  4. Agente de Explicação Processual: o que aconteceu e o que os dados permitem concluir, com as referências às
     movimentações (`explicacao.py`). Só roda quando há movimentações.
A tela recebe o texto, a explicação e os dados originais (as movimentações, com data, nome e complementos como
vieram do DataJud). Se a busca falhar ou voltar vazia, recebe só o status e o texto que informa isso.
O registro gravado vem de `registro_para_log`: sem a evidência e com o número do processo trocado pelo hash.
"""
from __future__ import annotations

from . import explicacao as ex
from . import resposta as rp
from .agente import LISTA_PADRAO, registro_para_log

TIPOS = {
    'ultima_movimentacao': 'última movimentação',
    'listar_movimentacoes': 'últimas movimentações',
    'dados_processo': 'dados do processo',
}
CAMPOS_ORIGINAIS = ('id', 'data', 'data_exibicao', 'nome', 'codigo', 'complementos', 'grau', 'orgao_julgador')


class ServicoConsultaProcessual:
    """`agente`: `AgenteConsultaProcessual`. `cliente`: LLM que redige o texto e o resumo da explicação (sem ele, os
    dois saem das regras). `registrar(dict)`: grava o registro de cada consulta."""

    def __init__(self, agente, cliente=None, registrar=None):
        self.agente, self.cliente, self.registrar = agente, cliente, registrar

    def consultar(self, numero, tipo='ultima_movimentacao', quantidade=None):
        if tipo not in TIPOS:
            raise ValueError(f'Pedido desconhecido: {tipo!r}.')
        intencao = {'tipo': tipo, 'campos': [],
                    'quantidade': (quantidade or LISTA_PADRAO) if tipo == 'listar_movimentacoes' else None}
        objeto = self.agente.consultar(str(numero or ''), intencao=intencao)
        saida = rp.responder(f'Pedido feito no campo Consulta processual: {TIPOS[tipo]}.', objeto, self.cliente)
        explicacao = ex.explicar(objeto, self.cliente)
        historico = (objeto.get('evidencia') or {}).get('historico') or []
        if self.registrar:
            try:
                self.registrar(dict(registro_para_log(objeto), texto_origem=saida['origem'],
                                    texto_problemas=saida['problemas'],
                                    explicacao=None if explicacao is None else dict(
                                        origem_resumo=explicacao['origem_resumo'],
                                        problemas_resumo_llm=explicacao.get('problemas_resumo_llm'),
                                        itens_linha_do_tempo=len(explicacao['linha_do_tempo']))))
            except Exception:
                pass
        registro = objeto['registro']
        return dict(
            status=objeto['status'], texto=saida['texto'], origem=saida['origem'],
            processo=objeto.get('processo') and {k: objeto['processo'][k] for k in ('numero', 'tribunal')},
            registros=(objeto.get('evidencia') or {}).get('registros') or [],
            explicacao=explicacao,
            movimentacoes=[{k: m.get(k) for k in CAMPOS_ORIGINAIS} for m in historico],
            limitacoes=objeto.get('limitacoes') or [],
            consulta=dict(fonte=registro['fonte']['nome'], via=registro['fonte']['via'],
                          data=registro['data_consulta_exibicao'], status_chamada=registro['status_chamada']),
        )
