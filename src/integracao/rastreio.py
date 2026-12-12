"""Traces com OpenTelemetry, exportados por OTLP para o Jaeger (2026-12-12; docs/observabilidade.md).

Nomes dos spans, por camada (os mesmos quando o serviço crescer):
  gateway        cada pedido HTTP (rota, método, código)
  auth.*         chave da API dos escritórios e limites por IP ou por chave
  pedidos.*      a pergunta inteira e cada agente (pedidos.triagem, pedidos.pesquisa…), e as chamadas ao modelo (llm)
  pagamentos.*   onde a cobrança vai entrar: hoje só a cota de tokens de cada escritório (pagamentos.cota)
  bancos.*       pgvector (busca) e Redis (fila de documentos)

Privacidade: nenhum span leva o texto da pergunta ou da resposta, nem o IP. O detalhe do pedido (id da chave,
modelo, tokens, status) fica nos atributos, e não em rótulos de métrica.

Sem LEXIA_OTLP_URL, o tracer é o "no-op" do OpenTelemetry: os spans não custam quase nada e não vão a lugar nenhum.
"""
from __future__ import annotations

from contextlib import contextmanager

from opentelemetry import context as otel_context
from opentelemetry import trace

NOME_SERVICO = 'lexo-ai'
_configurado = {'url': None}


def configurar(url: str | None, versao: str = '', ambiente: str = 'local'):
    """Liga a exportação OTLP/HTTP para `url` (ex.: http://127.0.0.1:4318). Sem url, não faz nada."""
    if not url or _configurado['url']:
        return False
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
    provedor = TracerProvider(resource=Resource.create({'service.name': NOME_SERVICO, 'service.version': versao,
                                                        'deployment.environment': ambiente}))
    provedor.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=url.rstrip('/') + '/v1/traces')))
    trace.set_tracer_provider(provedor)
    _configurado['url'] = url
    return True


def tracer():
    return trace.get_tracer('lexia')


@contextmanager
def span(nome: str, **atributos):
    """Span filho do atual, com atributos simples (None é ignorado)."""
    with tracer().start_as_current_span(nome) as s:
        for k, v in atributos.items():
            if v is not None:
                s.set_attribute(k, v)
        yield s


def id_do_trace(s=None) -> str | None:
    """trace_id em hexadecimal (o que o Jaeger mostra), para ligar a linha do registro ao trace."""
    s = s or trace.get_current_span()
    ctx = s.get_span_context()
    return format(ctx.trace_id, '032x') if ctx.is_valid else None


def contexto_atual():
    return otel_context.get_current()


@contextmanager
def no_contexto(ctx):
    """Usa `ctx` como contexto atual nesta thread (para levar o trace a uma thread nova)."""
    token = otel_context.attach(ctx)
    try:
        yield
    finally:
        otel_context.detach(token)


def contexto_com(s):
    return trace.set_span_in_context(s)
