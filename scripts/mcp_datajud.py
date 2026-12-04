"""Servidor MCP do DataJud (API Pública do CNJ) para o Claude Code (2026-12-03).

Ferramentas (só leitura):
  - buscar_processo(numero, tribunal?, max_movimentos?): metadados e movimentações de um processo pelo número CNJ;
    o tribunal sai do próprio número (segmento J.TR), salvo se informado;
  - pesquisar_processos(tribunal, classe_codigo?, assunto_codigo?, orgao_julgador_codigo?, atualizado_desde?,
    atualizado_ate?, tamanho?, depois_de?): processos de um tribunal por códigos das Tabelas Processuais Unificadas
    do CNJ, com paginação (`proxima_pagina` → `depois_de`);
  - listar_tribunais(): os códigos aceitos.

O DataJud traz metadados e movimentações, não as partes nem o texto das decisões. A chave pública do CNJ vem da
variável DATAJUD_API_KEY (ver docs/datajud_mcp.md); o servidor não grava nada.

Uso (pelo Claude Code, transporte stdio): .venv/Scripts/python.exe scripts/mcp_datajud.py
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.types import ToolAnnotations  # noqa: E402

from src.datajud.cliente import TAMANHO_MAXIMO, TRIBUNAIS, ClienteDataJud, ErroDataJud  # noqa: E402

LEITURA = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)

servidor = MCPServer(
    name='datajud',
    title='DataJud (CNJ)',
    instructions=('Consulta a API Pública do DataJud do CNJ: metadados (classe, assuntos, órgão julgador, datas) e '
                  'movimentações de processos judiciais brasileiros. Não traz partes nem o texto das decisões. A API '
                  'limita a taxa de pedidos: evite muitas consultas seguidas.'),
)
_cliente = None


def cliente():
    global _cliente
    if _cliente is None:
        _cliente = ClienteDataJud()
    return _cliente


def _executar(funcao, *args, **kwargs) -> dict[str, Any]:
    try:
        return funcao(*args, **kwargs)
    except ErroDataJud as erro:
        return {'erro': str(erro)}


@servidor.tool(annotations=LEITURA)
def buscar_processo(numero: str, tribunal: str | None = None, max_movimentos: int = 20) -> dict[str, Any]:
    """Busca um processo pelo número CNJ (NNNNNNN-DD.AAAA.J.TR.OOOO, com ou sem pontuação).

    O tribunal é deduzido do número; informe `tribunal` (ex.: "trt2", "tst", "tjsp") só para forçar outro.
    Devolve classe, assuntos, órgão julgador, datas e as últimas `max_movimentos` movimentações (da mais recente).
    """
    return _executar(lambda: cliente().buscar_processo(numero, tribunal, max(0, min(max_movimentos, 200))))


@servidor.tool(annotations=LEITURA)
def pesquisar_processos(tribunal: str, classe_codigo: int | None = None, assunto_codigo: int | None = None,
                        orgao_julgador_codigo: int | None = None, atualizado_desde: str | None = None,
                        atualizado_ate: str | None = None, tamanho: int = 10,
                        depois_de: str | None = None) -> dict[str, Any]:
    """Pesquisa processos de um tribunal por filtros (pelo menos um).

    - classe_codigo, assunto_codigo, orgao_julgador_codigo: códigos das Tabelas Processuais Unificadas do CNJ
      (ex.: classe 985 = Ação Trabalhista - Rito Ordinário);
    - atualizado_desde / atualizado_ate: datas ISO (ex.: "2026-01-01") da última atualização do processo no DataJud;
    - tamanho: resultados por página (1 a 100);
    - depois_de: o valor de `proxima_pagina` da página anterior, para continuar.
    """
    return _executar(lambda: cliente().pesquisar_processos(
        tribunal, tamanho=max(1, min(tamanho, TAMANHO_MAXIMO)), depois_de=depois_de, classe_codigo=classe_codigo,
        assunto_codigo=assunto_codigo, orgao_julgador_codigo=orgao_julgador_codigo,
        atualizado_desde=atualizado_desde, atualizado_ate=atualizado_ate))


@servidor.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True,
                                           openWorldHint=False))
def listar_tribunais() -> dict[str, Any]:
    """Códigos dos tribunais aceitos pelas outras ferramentas, por ramo da Justiça. O STF não está no DataJud."""
    return {'tribunais': TRIBUNAIS}


if __name__ == '__main__':
    servidor.run('stdio')
