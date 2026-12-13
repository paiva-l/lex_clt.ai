"""Cabeçalhos de segurança (src/integracao/cabecalhos.py): CSP com a impressão digital dos scripts e no-store na API."""
import base64
import hashlib
import re
import unittest

from fastapi.testclient import TestClient

from src.integracao.api import criar_app
from src.integracao.cabecalhos import csp, impressoes
from tests.test_lgpd import ServicoFalso

PAGINAS = ('/', '/classico', '/privacidade', '/termos', '/cancelar', '/advogados', '/calculadora', '/direitos',
           '/contratar')


def _sha(texto):
    return "'sha256-" + base64.b64encode(hashlib.sha256(texto.encode()).digest()).decode() + "'"


class TestImpressoes(unittest.TestCase):
    def test_so_os_scripts_embutidos_entram(self):
        html = b'<script>a()</script><script src="/x.js"></script><SCRIPT type="module">b()</SCRIPT><script>a()</script>'
        self.assertEqual(impressoes(html), [_sha('a()'), _sha('b()')])

    def test_politica_fecha_o_resto(self):
        p = csp(b'<script>a()</script>')
        self.assertIn(f"script-src 'self' {_sha('a()')}", p)
        for diretiva in ("default-src 'self'", "object-src 'none'", "base-uri 'none'", "frame-ancestors 'none'",
                         "connect-src 'self'", "form-action 'self'"):
            self.assertIn(diretiva, p)
        self.assertNotIn("'unsafe-inline'", p.split('script-src')[1].split(';')[0])
        self.assertNotIn('unsafe-eval', p)


class TestRespostas(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = TestClient(criar_app(ServicoFalso()))

    def test_cada_pagina_libera_exatamente_os_seus_scripts(self):
        for caminho in PAGINAS:
            r = self.c.get(caminho)
            if r.status_code == 404:
                continue
            self.assertEqual(r.status_code, 200, caminho)
            politica = r.headers['content-security-policy']
            scripts = re.findall(r'<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>', r.text, re.S | re.I)
            for corpo in scripts:          # o que o navegador vai conferir: o texto exato que saiu na página
                self.assertIn(_sha(corpo), politica, caminho)
            self.assertEqual(int(r.headers['content-length']), len(r.content), caminho)
            self.assertEqual(r.headers['x-content-type-options'], 'nosniff')

    def test_script_injetado_nao_estaria_liberado(self):
        politica = self.c.get('/').headers['content-security-policy']
        self.assertNotIn(_sha('alert(1)'), politica)

    def test_api_nunca_fica_gravada_no_navegador(self):
        for metodo, caminho in (('get', '/api/documento/' + '0' * 32), ('get', '/saude'), ('post', '/api/perguntar')):
            r = getattr(self.c, metodo)(caminho, **({'json': {}} if metodo == 'post' else {}))
            if caminho.startswith('/api/'):
                self.assertEqual(r.headers['cache-control'], 'no-store', caminho)
            self.assertNotIn('content-security-policy', r.headers)   # JSON não precisa de CSP

    def test_pagina_continua_sem_no_store(self):
        self.assertEqual(self.c.get('/').headers['cache-control'], 'no-cache')


if __name__ == '__main__':
    unittest.main()
