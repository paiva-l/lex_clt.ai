"""Chamada às ferramentas do servidor MCP do DataJud a partir do Python (2026-12-03).

O agente de consulta não fala com a API do CNJ: ele chama o servidor MCP do repositório (`scripts/mcp_datajud.py`),
o mesmo registrado no Claude Code. Por padrão, cada chamada sobe o servidor como subprocesso (transporte stdio),
chama uma ferramenta e encerra. Nos testes, `servidor` pode ser o próprio `MCPServer`, conectado em processo: a
chamada passa pelo protocolo MCP sem subprocesso e sem rede.

Requer o pacote `mcp` 2.x (`requirements-mcp-datajud.txt`), importado só na primeira chamada.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT_SERVIDOR = ROOT / 'scripts' / 'mcp_datajud.py'
NOME_SERVIDOR = 'datajud'
TIMEOUT = 180   # o cliente do DataJud faz até 3 tentativas de 45 s, com esperas de 3 e 8 s


class ErroFerramenta(RuntimeError):
    """A ferramenta MCP não devolveu dados: servidor fora do ar, tempo esgotado, erro do DataJud ou resposta inválida."""


def parametros_stdio(python=None, chave=None):
    """Parâmetros para subir o servidor do repositório. A chave vem de `chave` ou de DATAJUD_API_KEY."""
    from mcp.client.stdio import StdioServerParameters
    chave = chave or os.environ.get('DATAJUD_API_KEY')
    if not chave:
        raise ErroFerramenta('Defina DATAJUD_API_KEY com a chave pública do DataJud (ver docs/datajud_mcp.md).')
    return StdioServerParameters(command=python or sys.executable, args=[str(SCRIPT_SERVIDOR)], cwd=str(ROOT),
                                 env={'DATAJUD_API_KEY': chave, 'PYTHONIOENCODING': 'utf-8'})


class ChamadorMCP:
    """`chamar(ferramenta, argumentos)` devolve o conteúdo estruturado (dict) ou levanta `ErroFerramenta`.

    `servidor`: `StdioServerParameters` (padrão: `parametros_stdio()`), um `MCPServer` em processo ou a URL de um
    servidor HTTP. O servidor do DataJud devolve {'erro': ...} quando a API falha; isso também vira `ErroFerramenta`.
    """

    nome_servidor = NOME_SERVIDOR

    def __init__(self, servidor=None, timeout=TIMEOUT):
        self._servidor, self.timeout = servidor, timeout

    def chamar(self, ferramenta, argumentos):
        import anyio
        try:
            return anyio.run(self._chamar, ferramenta, dict(argumentos))
        except ErroFerramenta:
            raise
        except TimeoutError:
            raise ErroFerramenta(f'O servidor MCP não respondeu em {self.timeout} s.') from None
        except Exception as erro:       # subprocesso, protocolo, transporte
            raise ErroFerramenta(f'Falha ao chamar o servidor MCP: {type(erro).__name__}: {str(erro)[:200]}') from None

    async def _chamar(self, ferramenta, argumentos):
        import anyio
        from mcp import Client
        servidor = self._servidor if self._servidor is not None else parametros_stdio()
        with anyio.fail_after(self.timeout):
            async with Client(servidor) as cliente:
                resultado = await cliente.call_tool(ferramenta, argumentos)
        texto = ' '.join(getattr(c, 'text', '') for c in resultado.content or []).strip()
        if resultado.is_error:
            raise ErroFerramenta(f'A ferramenta {ferramenta} falhou: {texto[:300] or "sem detalhe"}')
        dados = resultado.structured_content
        if not isinstance(dados, dict):
            raise ErroFerramenta(f'A ferramenta {ferramenta} não devolveu conteúdo estruturado.')
        if dados.get('erro'):
            raise ErroFerramenta(str(dados['erro'])[:300])
        return dados
