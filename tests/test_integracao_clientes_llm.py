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


class Relogio:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


class TestDisjuntor(unittest.TestCase):
    """Provedor travado ou fora do ar: depois de 3 falhas seguidas o cliente para de chamá-lo por um tempo e falha na
    hora, para o serviço ir direto ao modelo de fallback sem prender as vagas de perguntas simultâneas."""

    def _cliente(self, efeitos, relogio):
        cliente = cl.ClienteOpenAI('m', 'https://x', 'k', timeout=60, disjuntor=cl.Disjuntor(3, 60, relogio))
        chamadas = []

        def urlopen(req, timeout=None):
            chamadas.append(timeout)
            efeito = efeitos.pop(0)
            if isinstance(efeito, BaseException):
                raise efeito
            return io.BytesIO(b'{"choices":[{"message":{"content":"ok"},"finish_reason":"stop"}],"usage":{}}')
        return cliente, chamadas, mock.patch.object(cl.urllib.request, 'urlopen', urlopen)

    def test_tres_falhas_abrem_e_a_quarta_nem_chama_o_provedor(self):
        relogio = Relogio()
        cliente, chamadas, remendo = self._cliente([TimeoutError(), _erro(503), urllib.error.URLError('caiu')], relogio)
        with remendo:
            for _ in range(3):
                with self.assertRaises(Exception):
                    cliente.chat([dict(role='user', content='oi')], {})
            with self.assertRaises(cl.ProvedorEmPausa):
                cliente.chat([dict(role='user', content='oi')], {})
        self.assertEqual(len(chamadas), 3)
        self.assertEqual(chamadas[0], 60)          # o tempo limite configurado chega ao pedido
        self.assertTrue(cliente.disjuntor.aberto)

    def test_passada_a_pausa_um_teste_que_da_certo_fecha(self):
        relogio = Relogio()
        cliente, chamadas, remendo = self._cliente([TimeoutError()] * 3 + ['ok', 'ok'], relogio)
        with remendo:
            for _ in range(3):
                with self.assertRaises(TimeoutError):
                    cliente.chat([dict(role='user', content='oi')], {})
            relogio.t = 61
            self.assertEqual(cliente.chat([dict(role='user', content='oi')], {})[0], 'ok')
            self.assertEqual(cliente.chat([dict(role='user', content='oi')], {})[0], 'ok')
        self.assertFalse(cliente.disjuntor.aberto)

    def test_teste_que_falha_abre_de_novo_na_hora(self):
        relogio = Relogio()
        cliente, chamadas, remendo = self._cliente([TimeoutError()] * 4, relogio)
        with remendo:
            for _ in range(3):
                with self.assertRaises(TimeoutError):
                    cliente.chat([dict(role='user', content='oi')], {})
            relogio.t = 61
            with self.assertRaises(TimeoutError):
                cliente.chat([dict(role='user', content='oi')], {})
            with self.assertRaises(cl.ProvedorEmPausa):
                cliente.chat([dict(role='user', content='oi')], {})
        self.assertEqual(len(chamadas), 4)

    def test_erro_do_proprio_pedido_nao_conta(self):
        relogio = Relogio()
        cliente, chamadas, remendo = self._cliente([_erro(400), _erro(401), _erro(400), _erro(400)], relogio)
        with remendo:
            for _ in range(4):
                with self.assertRaises(urllib.error.HTTPError):
                    cliente.chat([dict(role='user', content='oi')], {})
        self.assertEqual(len(chamadas), 4)
        self.assertFalse(cliente.disjuntor.aberto)

    def test_sucesso_zera_a_contagem(self):
        relogio = Relogio()
        cliente, chamadas, remendo = self._cliente([TimeoutError(), TimeoutError(), 'ok', TimeoutError(), TimeoutError(),
                                                    'ok'], relogio)
        with remendo:
            for efeito_ok in (False, False, True, False, False, True):
                if efeito_ok:
                    cliente.chat([dict(role='user', content='oi')], {})
                else:
                    with self.assertRaises(TimeoutError):
                        cliente.chat([dict(role='user', content='oi')], {})
        self.assertFalse(cliente.disjuntor.aberto)

    def test_streaming_tambem_passa_pelo_disjuntor(self):
        relogio = Relogio()
        cliente, chamadas, remendo = self._cliente([TimeoutError()] * 3, relogio)
        with remendo:
            for _ in range(3):
                with self.assertRaises(TimeoutError):
                    list(cliente.chat_stream([dict(role='user', content='oi')], {}))
            with self.assertRaises(cl.ProvedorEmPausa):
                list(cliente.chat_stream([dict(role='user', content='oi')], {}))
        self.assertEqual(len(chamadas), 3)

    def test_sem_disjuntor_continua_como_antes(self):
        cliente = cl.ClienteOpenAI('m', 'https://x', 'k')
        self.assertIsNone(cliente.disjuntor)
        self.assertEqual(cliente.timeout, 600)


class TestServicoComTimeoutEDisjuntor(unittest.TestCase):
    def test_servidor_usa_60_s_e_um_disjuntor_por_cliente(self):
        import importlib.util
        import os
        from pathlib import Path
        caminho = Path(__file__).resolve().parents[1] / 'scripts' / 'servir_lexia.py'
        spec = importlib.util.spec_from_file_location('servir_lexia_teste', caminho)
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        ambiente = dict(LEXIA_LLM='openai', LEXIA_LLM_CHAVE='x', LEXIA_LLM_URL='https://x', LEXIA_MODELO='a',
                        LEXIA_MODELO_FALLBACK='b')
        with mock.patch.dict(os.environ, ambiente):
            for nome in ('LEXIA_LLM_TIMEOUT', 'LEXIA_TRANSBORDO_ESPERA'):
                os.environ.pop(nome, None)
            principal, reserva = modulo.clientes()
        self.assertEqual((principal.timeout, reserva.timeout), (60.0, 60.0))
        self.assertIsNotNone(principal.disjuntor)
        self.assertIsNot(principal.disjuntor, reserva.disjuntor)
