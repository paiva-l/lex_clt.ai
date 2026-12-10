"""Campos extras do modelo de fallback na API (scripts/servir_lexia.py): o 'reasoning' do Qwen3 não vai ao Llama."""
import importlib.util
import os
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('servir_lexia', ROOT / 'scripts/servir_lexia.py')
servir = importlib.util.module_from_spec(spec)
spec.loader.exec_module(servir)

EXTRA = ('{"reasoning":{"enabled":false},"provider":{"order":["DeepInfra"],"quantizations":["fp8","bf16"],'
         '"require_parameters":true}}')
AMBIENTE = dict(LEXIA_LLM='openai', LEXIA_LLM_CHAVE='chave-teste', LEXIA_MODELO='qwen/qwen3-14b', LEXIA_CORPO_EXTRA=EXTRA)


class TestFallback(unittest.TestCase):
    def test_fallback_sem_reasoning_e_com_o_provedor(self):
        with mock.patch.dict(os.environ, AMBIENTE, clear=True):
            principal, fallback = servir.clientes()
        self.assertIn('reasoning', principal.corpo_extra)
        self.assertNotIn('reasoning', fallback.corpo_extra)
        self.assertEqual(fallback.corpo_extra['provider'], principal.corpo_extra['provider'])
        self.assertEqual(fallback.modelo, servir.PADROES['openai']['fallback'])

    def test_variavel_propria_do_fallback(self):
        with mock.patch.dict(os.environ, dict(AMBIENTE, LEXIA_CORPO_EXTRA_FALLBACK='{"provider":{"sort":"price"}}'),
                             clear=True):
            _, fallback = servir.clientes()
        self.assertEqual(fallback.corpo_extra, {'provider': {'sort': 'price'}})

    def test_fallback_desligado(self):
        with mock.patch.dict(os.environ, dict(AMBIENTE, LEXIA_MODELO_FALLBACK='nenhum'), clear=True):
            self.assertIsNone(servir.clientes()[1])

    def test_ollama_continua_igual(self):
        with mock.patch.dict(os.environ, dict(LEXIA_LLM='ollama'), clear=True):
            principal, fallback = servir.clientes()
        self.assertEqual(fallback.modelo, servir.PADROES['ollama']['fallback'])


if __name__ == '__main__':
    unittest.main()
