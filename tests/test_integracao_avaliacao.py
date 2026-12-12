"""Avaliação das respostas (src/integracao/avaliacao.py e POST /api/avaliacao): código de uso único, registro e
e-mail sem texto nem IP."""
import json
import unittest
from datetime import date

from fastapi.testclient import TestClient

from src.integracao.api import criar_app
from src.integracao.avaliacao import Avaliacoes, EnviadorEmail, montar_email

PERGUNTA = dict(pergunta='Meu CPF é 123.456.789-09. Tenho direito a férias proporcionais?')


class Servico:
    versao = 'agentes-v1'

    def __init__(self, avaliar=True):
        self.avaliar = avaliar

    def responder(self, pergunta):
        yield dict(tipo='final', texto='Resposta com 30 dias [Fonte 1].', status='aprovada', versao='agentes-v1',
                   segundos=1.0, fontes=[dict(numero=1, tipo='legislacao', rotulo='Art. 130 da CLT')], tokens=10,
                   avaliar=self.avaliar)


class EnviadorFalso:
    def __init__(self):
        self.enviados = []

    def enviar_depois(self, reg):
        self.enviados.append(reg)


def _final(c):
    r = c.post('/api/perguntar', json=PERGUNTA)
    return [json.loads(b[6:]) for b in r.text.split('\n\n') if b.startswith('data: ')][-1]


def _app(**kw):
    registros, enviador = [], EnviadorFalso()
    return TestClient(criar_app(Servico(**kw), registrar_avaliacao=registros.append, enviador=enviador)), registros, enviador


class TestRota(unittest.TestCase):
    def test_voto_registrado_e_enviado_sem_texto_nem_ip(self):
        c, registros, enviador = _app()
        final = _final(c)
        self.assertNotIn('avaliar', final)
        r = c.post('/api/avaliacao', json=dict(resposta=final['avaliacao'], voto='nao', motivo='incompleta'))
        self.assertEqual(r.json(), dict(ok=True))
        reg = registros[0]
        self.assertEqual((reg['voto'], reg['motivo'], reg['status'], reg['fontes']),
                         ('nao', 'incompleta', 'aprovada', ['Art. 130 da CLT']))
        self.assertEqual(len(reg['pergunta_sha256']), 64)
        gravado = json.dumps(registros + enviador.enviados, ensure_ascii=False)
        for proibido in ('123.456', 'férias', '30 dias', 'testclient'):
            self.assertNotIn(proibido, gravado)
        self.assertEqual(enviador.enviados[0]['voto'], 'nao')

    def test_codigo_vale_uma_vez(self):
        c, registros, _ = _app()
        codigo = _final(c)['avaliacao']
        self.assertEqual(c.post('/api/avaliacao', json=dict(resposta=codigo, voto='sim')).status_code, 200)
        self.assertEqual(c.post('/api/avaliacao', json=dict(resposta=codigo, voto='sim')).status_code, 404)
        self.assertEqual(c.post('/api/avaliacao', json=dict(resposta='f' * 32, voto='sim')).status_code, 404)
        self.assertEqual(len(registros), 1)

    def test_voto_ou_motivo_fora_da_lista(self):
        c, _, _ = _app()
        codigo = _final(c)['avaliacao']
        self.assertEqual(c.post('/api/avaliacao', json=dict(resposta=codigo, voto='talvez')).status_code, 400)
        self.assertEqual(c.post('/api/avaliacao', json=dict(resposta=codigo, voto='nao', motivo='<b>x</b>')).status_code, 400)

    def test_motivo_so_no_nao(self):
        c, registros, _ = _app()
        c.post('/api/avaliacao', json=dict(resposta=_final(c)['avaliacao'], voto='sim', motivo='errada'))
        self.assertIsNone(registros[0]['motivo'])

    def test_resposta_de_risco_nao_pede_avaliacao(self):
        c, _, _ = _app(avaliar=False)
        self.assertNotIn('avaliacao', _final(c))


class TestCodigos(unittest.TestCase):
    def test_vence_depois_da_validade(self):
        agora = [0.0]
        a = Avaliacoes(validade=10, relogio=lambda: agora[0])
        codigo = a.emitir(dict(status='aprovada'))
        agora[0] = 11
        self.assertIsNone(a.usar(codigo))


class SmtpFalso:
    enviados, logins = [], []

    def __init__(self, host, porta, timeout):
        self.host = host

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self):
        pass

    def login(self, usuario, senha):
        SmtpFalso.logins.append(usuario)

    def send_message(self, msg):
        SmtpFalso.enviados.append(msg)


class TestEmail(unittest.TestCase):
    REG = dict(evento='avaliacao', voto='nao', motivo='errada', data='2026-12-11', versao='agentes-v1',
               status='aprovada', fontes=['Art. 130 da CLT'], pergunta_sha256='a' * 64)

    def setUp(self):
        SmtpFalso.enviados, SmtpFalso.logins = [], []

    def test_conteudo(self):
        msg = montar_email(self.REG, 'lexo@exemplo.com', 'digital.forensics.tracing@gmail.com')
        self.assertEqual(msg['To'], 'digital.forensics.tracing@gmail.com')
        self.assertIn('Não ajudou', msg['Subject'])
        corpo = msg.get_content()
        self.assertIn('Parece errada', corpo)
        self.assertIn('Art. 130 da CLT', corpo)
        self.assertIn('a' * 64, corpo)

    def test_limite_por_dia_e_falha_sem_senha_no_aviso(self):
        avisos = []
        e = EnviadorEmail('smtp.exemplo.com', 587, 'lexo@exemplo.com', 'senha-secreta', max_por_dia=2,
                          aviso=avisos.append, hoje=lambda: date(2026, 12, 11), smtp=SmtpFalso)
        self.assertEqual([e.enviar(self.REG) for _ in range(3)], [True, True, False])
        self.assertEqual(len(SmtpFalso.enviados), 2)

        def quebra(*a, **k):
            raise OSError('falhou com senha-secreta')
        e2 = EnviadorEmail('smtp.exemplo.com', 587, 'u', 'senha-secreta', aviso=avisos.append, smtp=quebra)
        self.assertFalse(e2.enviar(self.REG))
        self.assertNotIn('senha-secreta', ' '.join(avisos))


if __name__ == '__main__':
    unittest.main()
