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
    def _post(self, efeitos):
        dormidas, pedidos = [], []

        def urlopen(req, timeout=None):
            pedidos.append(req)
            efeito = efeitos.pop(0)
            if isinstance(efeito, Exception):
                raise efeito
            return efeito
        with mock.patch.object(cl.urllib.request, 'urlopen', urlopen):
            try:
                return cl._post('https://x/chat/completions', {}, {}, 10, dormir=dormidas.append), dormidas, pedidos
            except urllib.error.HTTPError as e:
                return e, dormidas, pedidos

    def test_user_agent_proprio(self):
        _, _, pedidos = self._post(['ok'])
        self.assertEqual(pedidos[0].get_header('User-agent'), cl.USER_AGENT)

    def test_429_espera_e_tenta_de_novo(self):
        r, dormidas, _ = self._post([_erro(429, x_ratelimit_reset_tokens='5.72s'), 'ok'])
        self.assertEqual(r, 'ok')
        self.assertAlmostEqual(dormidas[0], 6.22)

    def test_429_desiste_depois_de_duas_esperas(self):
        r, dormidas, _ = self._post([_erro(429, retry_after='3')] * 3)
        self.assertEqual(r.code, 429)
        self.assertEqual(len(dormidas), 2)

    def test_429_longo_ou_outro_erro_sobe_na_hora(self):
        r, dormidas, _ = self._post([_erro(429, retry_after='3600')])
        self.assertEqual((r.code, dormidas), (429, []))
        r, dormidas, _ = self._post([_erro(403)])
        self.assertEqual((r.code, dormidas), (403, []))

    def test_leitura_dos_tempos(self):
        self.assertEqual(cl._segundos('1m26.4s'), 86.4)
        self.assertEqual(cl._segundos('120ms'), 0.12)
        self.assertEqual(cl._segundos('7'), 7.0)
        self.assertIsNone(cl._segundos('logo'))
        self.assertIsNone(cl.espera_429({}))


if __name__ == '__main__':
    unittest.main()
