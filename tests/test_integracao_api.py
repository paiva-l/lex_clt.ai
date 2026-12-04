"""API web do LexIA (src/integracao/api.py): SSE, limite por hora, limite simultâneo e validação da pergunta."""
import json
import threading
import unittest

from fastapi.testclient import TestClient

from src.integracao.api import LimitePorHora, criar_app


class ServicoFalso:
    def __init__(self, trava=None):
        self.trava, self.iniciou = trava, threading.Event()

    def responder(self, pergunta):
        yield dict(tipo='etapa', etapa='busca', mensagem='Buscando…')
        if self.trava:
            self.iniciou.set()
            self.trava.wait(10)
        yield dict(tipo='texto', delta='Olá')
        yield dict(tipo='final', texto='Olá', status='aprovada', fontes=[], versao='v3.5', segundos=1.0)


def eventos(resposta):
    return [json.loads(b[6:]) for b in resposta.text.split('\n\n') if b.startswith('data: ')]


class TestApi(unittest.TestCase):
    def test_pagina_e_saude(self):
        c = TestClient(criar_app(ServicoFalso()))
        pagina = c.get('/').text
        self.assertIn('Lexo.AI', pagina)
        self.assertIn('/api/consultar_processo', pagina)
        self.assertIn('LexIA', c.get('/classico').text)
        self.assertEqual(c.get('/saude').json(), dict(ok=True, versao='v3.6', consulta_processual=False))

    def test_eventos_sse(self):
        r = TestClient(criar_app(ServicoFalso())).post('/api/perguntar', json=dict(pergunta='Tenho direito a férias?'))
        self.assertTrue(r.headers['content-type'].startswith('text/event-stream'))
        self.assertEqual([e['tipo'] for e in eventos(r)], ['etapa', 'texto', 'final'])

    def test_pergunta_curta_ou_longa(self):
        c = TestClient(criar_app(ServicoFalso(), max_caracteres=50))
        self.assertEqual(c.post('/api/perguntar', json=dict(pergunta='a ')).status_code, 400)
        self.assertEqual(c.post('/api/perguntar', json=dict(pergunta='x' * 51)).status_code, 400)

    def test_limite_por_hora(self):
        c = TestClient(criar_app(ServicoFalso(), limite_por_hora=2))
        codigos = [c.post('/api/perguntar', json=dict(pergunta='Tenho direito a férias?')).status_code for _ in range(3)]
        self.assertEqual(codigos, [200, 200, 429])

    def test_janela_desliza(self):
        agora = [0.0]
        lim = LimitePorHora(1, janela=3600, relogio=lambda: agora[0])
        self.assertEqual([lim.permitir('ip'), lim.permitir('ip'), lim.permitir('outro')], [True, False, True])
        agora[0] = 3600.0
        self.assertTrue(lim.permitir('ip'))

    def test_limite_simultaneo_e_liberacao(self):
        trava = threading.Event()
        servico = ServicoFalso(trava)
        c = TestClient(criar_app(servico, max_simultaneas=1))
        primeira = {}
        t = threading.Thread(target=lambda: primeira.setdefault('r', c.post('/api/perguntar', json=dict(pergunta='Pergunta 1'))))
        t.start()
        self.assertTrue(servico.iniciou.wait(10))  # a primeira está sendo respondida e ocupa a única vaga
        self.assertEqual(c.post('/api/perguntar', json=dict(pergunta='Pergunta 2')).status_code, 503)
        trava.set()
        t.join(10)
        self.assertEqual(primeira['r'].status_code, 200)
        self.assertEqual(c.post('/api/perguntar', json=dict(pergunta='Pergunta 3')).status_code, 200)


if __name__ == '__main__':
    unittest.main()
