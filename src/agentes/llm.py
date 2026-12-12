"""LLM dos agentes com saída estruturada, sobre os clientes do serviço (`src/integracao/clientes_llm.py`).

Como na equipe (`worker/evidencia/agentes/llm.py`): a saída é validada no esquema Pydantic e, se vier fora do
contrato, o pedido é refeito uma vez. Aqui há também o modelo de fallback do serviço: se o principal falhar (erro de
rede, de crédito ou saída fora do contrato duas vezes), o mesmo pedido vai para o fallback.

Os agentes só mandam à LLM texto já mascarado pela Triagem (`pergunta_sanitizada`) e trechos do corpus jurídico.
"""
from __future__ import annotations

import copy
import re
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError
from src.integracao import rastreio

M = TypeVar('M', bound=BaseModel)
# num_ctx como na v3.6 (geracao.OPCOES_GERACAO): a Análise leva até 9 trechos; o cliente da API ignora o num_ctx.
OPCOES = dict(temperature=0, seed=42, num_predict=1500, num_ctx=16384)
CERCA = re.compile(r'^\s*```(?:json)?\s*|\s*```\s*$')


class LLM(Protocol):
    modelo: str

    def gerar(self, sistema: str, usuario: str, formato: type[M]) -> M: ...


class SaidaForaDoContrato(RuntimeError):
    pass


def esquema_estrito(modelo: type[BaseModel]) -> dict:
    """JSON Schema do Pydantic no formato que o `response_format` estrito aceita: referências resolvidas, todos os
    campos obrigatórios, sem campos extras e sem limites de tamanho (o Pydantic confere os limites depois)."""
    bruto = modelo.model_json_schema()
    defs = bruto.pop('$defs', {})

    def resolver(no):
        if isinstance(no, list):
            return [resolver(x) for x in no]
        if not isinstance(no, dict):
            return no
        if '$ref' in no:
            return resolver(copy.deepcopy(defs[no['$ref'].rsplit('/', 1)[-1]]))
        saida = {k: resolver(v) for k, v in no.items()
                 if k not in ('title', 'description', 'default', 'minItems', 'maxItems', 'minLength', 'maxLength')}
        if saida.get('type') == 'object':
            saida['additionalProperties'] = False
            saida['required'] = list(saida.get('properties', {}))
        return saida

    return resolver(bruto)


def _ler(texto: str, formato: type[M]) -> M:
    return formato.model_validate_json(CERCA.sub('', texto or ''))


class LLMEstruturada:
    """`principal` e `fallback`: clientes com `chat(mensagens, opcoes, formato=None) -> (texto, info)`."""

    def __init__(self, principal, fallback=None):
        self.principal, self.fallback = principal, fallback
        self.modelo = principal.modelo
        self.uso: dict = {}

    def _tentar(self, cliente, sistema: str, usuario: str, formato: type[M], uso: dict) -> M:
        mensagens = [dict(role='system', content=sistema + '\nResponda somente com o JSON pedido.'),
                     dict(role='user', content=usuario)]
        esquema, erro = esquema_estrito(formato), None
        for _ in range(2):  # saída fora do contrato → refaz uma vez
            with rastreio.span('llm', modelo=cliente.modelo, formato=formato.__name__) as s:
                texto, info = cliente.chat(mensagens, dict(OPCOES), formato=esquema)
                for k in ('prompt_tokens', 'tokens_saida', 'espera_429'):
                    if (info or {}).get(k) is not None:
                        s.set_attribute(k, info[k])
            uso['tentativas'] += 1
            uso['prompt_tokens'] += (info or {}).get('prompt_tokens') or 0
            uso['tokens_saida'] += (info or {}).get('tokens_saida') or 0
            uso['espera_429'] = round(uso['espera_429'] + ((info or {}).get('espera_429') or 0), 1)
            uso['segundos'] = round(uso['segundos'] + ((info or {}).get('segundos') or 0), 1)
            try:
                return _ler(texto, formato)
            except ValidationError as e:
                uso['falhas_esquema'] += 1
                erro = e
        raise SaidaForaDoContrato(str(erro)[:300])

    def gerar(self, sistema: str, usuario: str, formato: type[M]) -> M:
        uso = dict(modelo=self.principal.modelo, tentativas=0, falhas_esquema=0, prompt_tokens=0, tokens_saida=0,
                   espera_429=0.0, segundos=0.0)
        self.uso = uso
        try:
            resultado = self._tentar(self.principal, sistema, usuario, formato, uso)
            self.modelo = self.principal.modelo
            return resultado
        except Exception as ex:
            if self.fallback is None:
                raise
            uso['erro_principal'] = f'{type(ex).__name__}: {str(ex)[:200]}'
            rastreio.tracer().start_span('llm.desvio', attributes=dict(
                de=self.principal.modelo, para=self.fallback.modelo, motivo=type(ex).__name__,
                transbordo=getattr(ex, 'code', None) == 429)).end()
            if getattr(ex, 'code', None) == 429:
                uso['transbordo'] = True   # principal no limite por minuto: a pergunta foi ao modelo de reserva
            uso['modelo'] = self.fallback.modelo
            resultado = self._tentar(self.fallback, sistema, usuario, formato, uso)
            self.modelo = self.fallback.modelo
            return resultado
