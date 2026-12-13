"""API web do LexIA (src/integracao/api.py): SSE, limite por hora, limite simultâneo e validação da pergunta."""
import json
import threading
import unittest

from fastapi.testclient import TestClient

from src.integracao.api import TOKENS_SEM_FINAL, LimitePorHora, OrcamentoTokens, criar_app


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
        self.assertEqual(c.get('/saude').json(), dict(ok=True, versao='v3.6', consulta_processual=False,
                                                     documentos=False, contas=False))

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

    def test_mesma_pessoa_nao_ocupa_todas_as_vagas(self):
        trava = threading.Event()
        servico = ServicoFalso(trava)
        c = TestClient(criar_app(servico, max_simultaneas=4, max_por_pessoa=1, confiar_proxy=True))
        ip = lambda x: {'X-Forwarded-For': x}
        primeira = {}
        t = threading.Thread(target=lambda: primeira.setdefault('r', c.post(
            '/api/perguntar', json=dict(pergunta='Pergunta 1'), headers=ip('10.0.0.1'))))
        t.start()
        self.assertTrue(servico.iniciou.wait(10))
        r = c.post('/api/perguntar', json=dict(pergunta='Pergunta 2'), headers=ip('10.0.0.1'))
        self.assertEqual(r.status_code, 429)                         # a mesma pessoa espera a primeira terminar
        self.assertIn('em andamento', r.json()['detail'])
        trava.set()
        self.assertEqual(c.post('/api/perguntar', json=dict(pergunta='Pergunta 3'), headers=ip('10.0.0.2')).status_code,
                         200)                                         # outra pessoa é atendida
        t.join(10)
        self.assertEqual(primeira['r'].status_code, 200)
        self.assertEqual(c.post('/api/perguntar', json=dict(pergunta='Pergunta 4'), headers=ip('10.0.0.1')).status_code,
                         200)                                         # terminada a primeira, a vaga volta

    def test_vagas_por_pessoa(self):
        from src.integracao.api import VagasPorPessoa
        v = VagasPorPessoa(2)
        self.assertEqual([v.pegar('a'), v.pegar('a'), v.pegar('a'), v.pegar('b')], [True, True, False, True])
        v.soltar('a')
        self.assertTrue(v.pegar('a'))
        self.assertTrue(all(VagasPorPessoa(0).pegar('a') for _ in range(10)))   # 0 desliga


class ServicoComTokens:
    versao = 'agentes-v1'

    def __init__(self, tokens=6000, falha=False):
        self.tokens, self.falha = tokens, falha

    def responder(self, pergunta):
        yield dict(tipo='etapa', etapa='busca', mensagem='Buscando…')
        if self.falha:
            raise RuntimeError('provedor fora do ar')
        yield dict(tipo='final', texto='Olá', status='aprovada', fontes=[], versao='agentes-v1', segundos=1.0,
                   tokens=self.tokens)


class TestOrcamentoTokens(unittest.TestCase):
    PERGUNTA = dict(pergunta='Tenho direito a férias?')

    def test_desconta_o_gasto_e_recusa_quando_acaba(self):
        registros = []
        from src.integracao.abuso import RegistroAbuso
        c = TestClient(criar_app(ServicoComTokens(6000), tokens_por_hora=15000,
                                 abuso=RegistroAbuso(registros.append, aviso=lambda m: None)))
        codigos = [c.post('/api/perguntar', json=self.PERGUNTA).status_code for _ in range(4)]
        self.assertEqual(codigos, [200, 200, 200, 429])              # 6.000 + 6.000 + 6.000: a 3ª começa com 12.000
        r = c.post('/api/perguntar', json=self.PERGUNTA)
        self.assertIn('limite de uso desta hora', r.json()['detail'])
        self.assertEqual(registros[-1]['evento'], 'limite_tokens')

    def test_tokens_nao_vao_para_a_pagina(self):
        r = TestClient(criar_app(ServicoComTokens(), tokens_por_hora=15000)).post('/api/perguntar', json=self.PERGUNTA)
        self.assertNotIn('tokens', eventos(r)[-1])

    def test_desligado_com_zero(self):
        c = TestClient(criar_app(ServicoComTokens(10 ** 6), tokens_por_hora=0))
        self.assertEqual({c.post('/api/perguntar', json=self.PERGUNTA).status_code for _ in range(3)}, {200})

    def test_sem_evento_final_desconta_a_estimativa(self):
        c = TestClient(criar_app(ServicoComTokens(falha=True), tokens_por_hora=TOKENS_SEM_FINAL + 1))
        self.assertEqual(eventos(c.post('/api/perguntar', json=self.PERGUNTA))[-1]['tipo'], 'erro')
        self.assertEqual(c.post('/api/perguntar', json=self.PERGUNTA).status_code, 200)   # 6.000 < 6.001
        self.assertEqual(c.post('/api/perguntar', json=self.PERGUNTA).status_code, 429)   # 12.000

    def test_janela_desliza_e_separa_por_ip(self):
        agora = [0.0]
        o = OrcamentoTokens(1000, relogio=lambda: agora[0])
        o.gastar('ip', 1000)
        self.assertEqual((o.disponivel('ip'), o.disponivel('outro')), (False, True))
        agora[0] = 3600.0
        self.assertTrue(o.disponivel('ip'))


if __name__ == '__main__':
    unittest.main()
