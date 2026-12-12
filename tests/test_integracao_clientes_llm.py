"""Cliente HTTP dos LLMs (src/integracao/clientes_llm.py): User-Agent próprio e espera no 429 (limite por minuto)."""
import io
import unittest
import urllib.error
from email.message import Message
from unittest import mock

from src.integracao import clientes_llm as cl


def _erro(codigo, **cabecalhos):
    msg = Message()
    for k, v in cabecalhos.items():
        msg[k.replace('_', '-')] = v
    return urllib.error.HTTPError('https://x/chat/completions', codigo, 'erro', msg, io.BytesIO(b''))


class TestPost(unittest.TestCase):
    def _post(self, efeitos, **kw):
        dormidas, pedidos = [], []

        def urlopen(req, timeout=None):
            pedidos.append(req)
            efeito = efeitos.pop(0)
            if isinstance(efeito, Exception):
                raise efeito
            return efeito
        with mock.patch.object(cl.urllib.request, 'urlopen', urlopen):
            try:
                return cl._post('https://x/chat/completions', {}, {}, 10, dormir=dormidas.append, **kw), dormidas, pedidos
            except urllib.error.HTTPError as e:
                return e, dormidas, pedidos

    def test_user_agent_proprio(self):
        _, _, pedidos = self._post(['ok'])
        self.assertEqual(pedidos[0].get_header('User-agent'), cl.USER_AGENT)

    def test_429_espera_e_tenta_de_novo(self):
        r, dormidas, _ = self._post([_erro(429, x_ratelimit_reset_tokens='5.72s'), 'ok'])
        self.assertEqual(r, 'ok')
        self.assertAlmostEqual(dormidas[0], 6.22)

    def test_resposta_informa_quanto_esperou(self):
        class Resposta:
            pass
        r, _, _ = self._post([_erro(429, retry_after='3'), _erro(429, retry_after='2'), Resposta()])
        self.assertEqual(r.espera_429, 6.0)                       # (3 + 0,5) + (2 + 0,5)
        r, _, _ = self._post([Resposta()])
        self.assertEqual(r.espera_429, 0.0)

    def test_429_desiste_depois_de_duas_esperas(self):
        r, dormidas, _ = self._post([_erro(429, retry_after='3')] * 3)
        self.assertEqual(r.code, 429)
        self.assertEqual(len(dormidas), 2)

    def test_429_longo_ou_outro_erro_sobe_na_hora(self):
        r, dormidas, _ = self._post([_erro(429, retry_after='3600')])
        self.assertEqual((r.code, dormidas), (429, []))
        r, dormidas, _ = self._post([_erro(403)])
        self.assertEqual((r.code, dormidas), (403, []))

    def test_teto_do_transbordo(self):
        # com transbordo, o principal só espera 429 curtos; o longo sobe na hora para ir ao modelo de reserva
        r, dormidas, _ = self._post([_erro(429, retry_after='2'), 'ok'], max_espera=5)
        self.assertEqual((r, dormidas), ('ok', [2.5]))
        r, dormidas, _ = self._post([_erro(429, retry_after='20')], max_espera=5)
        self.assertEqual((r.code, dormidas), (429, []))

    def test_leitura_dos_tempos(self):
        self.assertEqual(cl._segundos('1m26.4s'), 86.4)
        self.assertEqual(cl._segundos('120ms'), 0.12)
        self.assertEqual(cl._segundos('7'), 7.0)
        self.assertIsNone(cl._segundos('logo'))
        self.assertIsNone(cl.espera_429({}))



class TestTetoDeSaida(unittest.TestCase):
    def test_corpo_extra_define_o_teto_do_modelo_que_raciocina(self):
        normal = cl.ClienteOpenAI('qwen/qwen3.8-27b', 'https://x', 'k', corpo_extra={'reasoning_effort': 'none'})
        self.assertEqual(normal._corpo([dict(role='user', content='a')], dict(num_predict=1500), False)['max_tokens'], 1500)
        oss = cl.ClienteOpenAI('openai/gpt-oss-120b', 'https://x', 'k',
                               corpo_extra={'reasoning_effort': 'low', 'max_tokens': 6000})
        self.assertEqual(oss._corpo([dict(role='user', content='a')], dict(num_predict=1500), False)['max_tokens'], 6000)


class TestModoJsonObjeto(unittest.TestCase):
    ESQUEMA = {'type': 'object', 'properties': {'frases': {'type': 'array'}}, 'required': ['frases']}
    MSGS = [dict(role='system', content='Agente X.'), dict(role='user', content='pergunta')]

    def test_objeto_manda_json_object_e_o_esquema_no_sistema(self):
        c = cl.ClienteOpenAI('openai/gpt-oss-120b', 'https://x', 'k', corpo_extra={'modo_json': 'objeto', 'reasoning_effort': 'low'})
        corpo = c._corpo(self.MSGS, {}, False, self.ESQUEMA)
        self.assertEqual(corpo['response_format'], {'type': 'json_object'})
        self.assertNotIn('modo_json', corpo)                       # opção nossa, não vai ao provedor
        self.assertIn('"frases"', corpo['messages'][0]['content'])
        self.assertTrue(corpo['messages'][0]['content'].startswith('Agente X.'))
        self.assertEqual(self.MSGS[0]['content'], 'Agente X.')     # não altera as mensagens de quem chamou
        self.assertNotIn('response_format', c._corpo(self.MSGS, {}, False))   # sem formato, nada muda

    def test_padrao_continua_esquema_estrito(self):
        c = cl.ClienteOpenAI('qwen/qwen3.8-27b', 'https://x', 'k')
        corpo = c._corpo(self.MSGS, {}, False, self.ESQUEMA)
        self.assertEqual(corpo['response_format']['type'], 'json_schema')
        self.assertEqual(corpo['messages'][0]['content'], 'Agente X.')
        with self.assertRaises(ValueError):
            cl.ClienteOpenAI('m', 'https://x', 'k', corpo_extra={'modo_json': 'xml'})


if __name__ == '__main__':
    unittest.main()
