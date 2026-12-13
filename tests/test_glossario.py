"""Glossário trabalhista: a página /glossario e o /glossario.json (src/integracao/web/glossario.*)."""
import json
import unittest

from fastapi.testclient import TestClient

from src.integracao.api import GLOSSARIO, criar_app
from tests.test_lgpd import ServicoFalso


class TestGlossario(unittest.TestCase):
    def setUp(self):
        self.c = TestClient(criar_app(ServicoFalso()))

    def test_pagina_e_termos(self):
        r = self.c.get('/glossario')
        self.assertEqual(r.status_code, 200)
        self.assertIn('Glossário trabalhista', r.text)
        self.assertIn("script-src 'self' 'sha256-", r.headers['content-security-policy'])
        j = self.c.get('/glossario.json')
        self.assertEqual(j.status_code, 200)
        self.assertTrue(j.headers['content-type'].startswith('application/json'))
        self.assertEqual(j.json(), json.loads(GLOSSARIO.read_text(encoding='utf-8')))

    def test_cada_termo_completo(self):
        dados = json.loads(GLOSSARIO.read_text(encoding='utf-8'))
        self.assertGreaterEqual(len(dados['termos']), 60)
        for t in dados['termos']:
            self.assertTrue({'termo', 'variantes', 'categoria', 'definicao', 'base'} <= set(t), t.get('termo'))
            self.assertIn(t['categoria'], dados['categorias'], t['termo'])

    def test_links_na_pagina_principal(self):
        self.assertIn('href="/glossario"', self.c.get('/').text)


if __name__ == '__main__':
    unittest.main()
