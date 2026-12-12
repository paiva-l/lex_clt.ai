"""Consumo de tokens: resumo por dia (scripts/resumo_tokens.py) e soma das etapas da v3.6 (servico.tokens_das_etapas)."""
import importlib.util
import json
import unittest
from datetime import date
from pathlib import Path

from src.integracao.servico import tokens_das_etapas

_spec = importlib.util.spec_from_file_location('resumo_tokens', Path(__file__).resolve().parents[1] / 'scripts/resumo_tokens.py')
resumo_tokens = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(resumo_tokens)


class TestResumoTokens(unittest.TestCase):
    def test_por_dia_com_linhas_antigas_e_quebradas(self):
        linhas = [json.dumps(r) for r in (
            dict(versao='agentes-v1', data='2026-12-10', tokens=6000),
            dict(versao='agentes-v1', data='2026-12-10', tokens=4000),
            dict(versao='agentes-v1', data='2026-12-10', status='fixa', tokens=0),
            dict(versao='v3.6', data='2026-12-11'),                       # antes do campo tokens
            dict(versao='agentes-v1', data='2026-12-01', tokens=9999),     # fora do período
        )] + ['não é json']
        dias = resumo_tokens.resumir(linhas, dias=7, hoje=date(2026, 12, 11))
        self.assertEqual(dias, [dict(data='2026-12-10', perguntas=3, com_llm=2, tokens=10000, mediana=5000, maior=6000),
                                dict(data='2026-12-11', perguntas=1, com_llm=0, tokens=0, mediana=0, maior=0)])

    def test_soma_das_etapas_da_v36(self):
        etapas = [dict(etapa='escolha', prompt_tokens=3000, tokens_saida=40), dict(etapa='ferramenta'),
                  dict(etapa='redacao', prompt_tokens=2500, tokens_saida=None)]
        self.assertEqual(tokens_das_etapas(etapas), 5540)


if __name__ == '__main__':
    unittest.main()
