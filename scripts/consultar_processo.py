"""Agente de Consulta Processual pela linha de comando (2026-12-03).

Consulta o DataJud pelo servidor MCP do repositório e mostra o objeto entregue ao agente de resposta. Com
--responder, mostra também o texto do agente de resposta.

  python scripts/consultar_processo.py --pergunta "Qual foi a última movimentação do processo 0000000-00.0000.0.00.0000?"
  python scripts/consultar_processo.py --pergunta "..." --responder           # LLM do LexIA (LEXIA_LLM etc.)
  python scripts/consultar_processo.py --pergunta "..." --responder --sem-llm # só o modelo fixo

Precisa de DATAJUD_API_KEY (docs/datajud_mcp.md) e do pacote mcp (requirements-mcp-datajud.txt). O LLM é configurado
pelas mesmas variáveis do serviço (scripts/servir_lexia.py): LEXIA_LLM, LEXIA_LLM_URL, LEXIA_LLM_CHAVE e
LEXIA_CONSULTA_MODELO (o modelo só da consulta processual).
Sem --sem-llm, o mesmo LLM também classifica o pedido quando as regras não o identificam.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for caminho in (ROOT, ROOT / 'scripts'):
    if str(caminho) not in sys.path:
        sys.path.insert(0, str(caminho))

from src.consulta_processual import resposta as rp  # noqa: E402
from src.consulta_processual.agente import AgenteConsultaProcessual, classificador_llm  # noqa: E402
from src.consulta_processual.ponte_mcp import ChamadorMCP  # noqa: E402


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--pergunta', required=True)
    p.add_argument('--responder', action='store_true', help='mostra também a resposta para a pessoa')
    p.add_argument('--sem-llm', action='store_true', help='não usa LLM (classificação e resposta só por regras)')
    args = p.parse_args(argv)
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')

    cliente = None
    if not args.sem_llm:
        from servir_lexia import cliente_consulta
        cliente = cliente_consulta()
    agente = AgenteConsultaProcessual(ChamadorMCP(), classificar=classificador_llm(cliente) if cliente else None)
    objeto = agente.consultar(args.pergunta)
    print(json.dumps(objeto, ensure_ascii=False, indent=2))
    if args.responder:
        saida = rp.responder(args.pergunta, objeto, cliente)
        print('\n--- resposta (' + saida['origem'] + (f', problemas: {saida["problemas"]}' if saida['problemas'] else '')
              + (f', erro: {saida["erro"]}' if saida['erro'] else '') + ') ---\n' + saida['texto'])
    return 0 if objeto['status'] != 'falha_ferramenta' else 2


if __name__ == '__main__':
    raise SystemExit(main())
