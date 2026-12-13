"""Banco pela API HTTPS do Neon e e-mail pela API do Gmail (deploy no Hugging Face, só porta 443)."""
import io
import json
import sys
import unittest
import urllib.error
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.integracao import gmail_api, neon_http  # noqa: E402
from src.integracao.avaliacao import EnviadorEmail  # noqa: E402

URL = 'postgresql://usuario:senha@ep-x-123.sa-east-1.aws.neon.tech/neondb?sslmode=require'


class _Resposta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class FalsoNeon:
    def __init__(self, respostas=(), erro=None):
        self.respostas, self.erro, self.pedidos = list(respostas), erro, []

    def __call__(self, pedido, timeout):
        self.pedidos.append(pedido)
        if self.erro:
            raise self.erro
        return _Resposta(json.dumps(self.respostas.pop(0)).encode())


class TestNeonHttp(unittest.TestCase):
    def test_endereco_e_cabecalhos(self):
        falso = FalsoNeon([{'fields': [], 'rows': [], 'rowCount': 1}])
        with neon_http.connect(URL, abrir=falso).cursor() as cur:
            cur.execute('DELETE FROM t WHERE id = %s AND x IS DISTINCT FROM %s', ('a', None))
        pedido = falso.pedidos[0]
        self.assertEqual(pedido.full_url, 'https://ep-x-123.sa-east-1.aws.neon.tech/sql')
        self.assertEqual(pedido.headers['Neon-connection-string'], URL)
        corpo = json.loads(pedido.data)
        self.assertEqual(corpo, {'query': 'DELETE FROM t WHERE id = $1 AND x IS DISTINCT FROM $2', 'params': ['a', None]})
        self.assertEqual(cur.rowcount, 1)

    def test_url_invalida(self):
        with self.assertRaises(ValueError):
            neon_http.endereco('https://exemplo.com')

    def test_parametros_como_texto(self):
        quando = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)
        self.assertEqual(neon_http._texto(True), 'true')
        self.assertEqual(neon_http._texto(7), '7')
        self.assertEqual(neon_http._texto(quando), '2026-12-13T10:00:00+00:00')
        self.assertEqual(neon_http._texto(['a', 'b"c', None]), '{"a","b\\"c",NULL}')
        self.assertEqual(json.loads(neon_http._texto({'x': 1})), {'x': 1})

    def test_valores_convertidos_pelo_tipo(self):
        falso = FalsoNeon([{'fields': [{'dataTypeID': t} for t in (25, 1184, 20, 16, 1009, 3802, 1184)],
                            'rows': [['ana', '2026-12-13 10:00:00.5+00', '42', 't', '{a,"b c",NULL}', '{"k": 1}', None]],
                            'rowCount': 1}])
        with neon_http.connect(URL, abrir=falso).cursor() as cur:
            cur.execute('SELECT 1')
            linha = cur.fetchone()
        self.assertEqual(linha, ('ana', datetime(2026, 12, 13, 10, 0, 0, 500000, tzinfo=timezone.utc), 42, True,
                                 ['a', 'b c', None], {'k': 1}, None))
        self.assertEqual(neon_http._lista('{}'), [])

    def test_varios_comandos_vao_numa_transacao(self):
        sql = "-- comentário; com ponto e vírgula\nCREATE TABLE a (x text);\nCOMMENT ON TABLE a IS 'um; dois';\n"
        self.assertEqual(neon_http.comandos(sql), ['CREATE TABLE a (x text)', "COMMENT ON TABLE a IS 'um; dois'"])
        falso = FalsoNeon([{'results': [{'rowCount': None}, {'rowCount': None}]}])
        with neon_http.connect(URL, abrir=falso).cursor() as cur:
            cur.execute(sql)
        self.assertEqual(len(json.loads(falso.pedidos[0].data)['queries']), 2)

    def test_erros_como_no_psycopg(self):
        def http(codigo, corpo):
            return urllib.error.HTTPError(URL, codigo, 'x', {}, io.BytesIO(json.dumps(corpo).encode()))
        casos = [(http(400, {'code': '23505', 'message': 'duplicate key'}), neon_http.errors.UniqueViolation),
                 (http(503, {}), neon_http.OperationalError),
                 (urllib.error.URLError('sem rede'), neon_http.OperationalError),
                 (http(400, {'code': '42601', 'message': 'syntax error'}), neon_http.DatabaseError)]
        for erro, classe in casos:
            with self.subTest(classe=classe.__name__):
                with self.assertRaises(classe) as ctx:
                    neon_http.connect(URL, abrir=FalsoNeon(erro=erro)).cursor().execute('SELECT 1')
                self.assertNotIn('senha', str(ctx.exception))
        self.assertFalse(issubclass(neon_http.errors.UniqueViolation, neon_http.OperationalError))

    def test_conexao_fechada(self):
        conexao = neon_http.connect(URL, abrir=FalsoNeon())
        conexao.close()
        self.assertTrue(conexao.closed)
        with self.assertRaises(neon_http.OperationalError):
            conexao.cursor().execute('SELECT 1')


class FalsoGoogle:
    def __init__(self):
        self.pedidos, self.lixeira = [], []

    def __call__(self, pedido, timeout):
        self.pedidos.append(pedido)
        url = pedido.full_url
        if url == gmail_api.TOKEN:
            return _Resposta(json.dumps({'access_token': f'tk{len(self.pedidos)}', 'expires_in': 3600}).encode())
        if url.endswith('/messages/send'):
            return _Resposta(b'{"id": "m1"}')
        if '/messages?' in url:
            return _Resposta(json.dumps({'messages': [{'id': 'a'}, {'id': 'b'}]}).encode())
        if url.endswith('/trash'):
            self.lixeira.append(url.rsplit('/', 2)[-2])
            return _Resposta(b'{}')
        assunto = {'a': '[Lexo.AI] Avaliação: ajudou', 'b': '[Lexo.AI titular] Pedido'}[url.split('/messages/')[1].split('?')[0]]
        return _Resposta(json.dumps({'payload': {'headers': [{'name': 'Subject', 'value': assunto}]}}).encode())


class TestGmailApi(unittest.TestCase):
    def setUp(self):
        self.google, self.agora = FalsoGoogle(), [1000.0]
        self.gmail = gmail_api.Gmail('id', 'segredo', 'atualizacao', abrir=self.google, relogio=lambda: self.agora[0])

    def test_do_ambiente(self):
        self.assertIsNone(gmail_api.Gmail.do_ambiente({'LEXIA_GMAIL_CLIENT_ID': 'x'}))
        self.assertIsNotNone(gmail_api.Gmail.do_ambiente(
            {'LEXIA_GMAIL_CLIENT_ID': 'a', 'LEXIA_GMAIL_CLIENT_SECRET': 'b', 'LEXIA_GMAIL_REFRESH_TOKEN': 'c'}))

    def test_token_reaproveitado_ate_vencer(self):
        self.assertEqual(self.gmail.token(), self.gmail.token())
        self.agora[0] += 3600
        self.gmail.token()
        self.assertEqual(sum(p.full_url == gmail_api.TOKEN for p in self.google.pedidos), 2)

    def test_enviador_usa_a_api(self):
        avisos = []
        enviador = EnviadorEmail(None, 587, 'lexia@gmail.com', None, 'contato@exemplo.com', gmail=self.gmail,
                                 aviso=avisos.append, smtp=lambda *a, **k: self.fail('não deveria usar SMTP'))
        self.assertTrue(enviador.enviar_para('ana@exemplo.com', 'Código', 'corpo'))
        envio = self.google.pedidos[-1]
        self.assertEqual(envio.headers['Authorization'], 'Bearer tk1')
        import base64
        bruto = base64.urlsafe_b64decode(json.loads(envio.data)['raw']).decode()
        self.assertIn('To: ana@exemplo.com', bruto)
        self.assertIn('From: lexia@gmail.com', bruto)
        self.assertEqual(avisos, [])

    def test_falha_vira_aviso_sem_segredo(self):
        def recusa(pedido, timeout):
            raise urllib.error.HTTPError(pedido.full_url, 401, 'x', {}, io.BytesIO(b'{}'))
        avisos = []
        gmail = gmail_api.Gmail('id', 'segredo', 'atualizacao', abrir=recusa)
        enviador = EnviadorEmail(None, 587, 'lexia@gmail.com', None, gmail=gmail, aviso=avisos.append)
        msg = EmailMessage()
        msg.set_content('x')
        self.assertFalse(enviador._mandar(msg, 'conta'))
        self.assertEqual(avisos, ['[conta] e-mail não enviado: ErroGmail'])

    def test_poda_so_avaliacoes_e_alertas(self):
        from scripts.podar_emails import podar_gmail
        n = podar_gmail(self.gmail, 'lexia@gmail.com', 90, True, hoje=date(2026, 12, 13))
        self.assertEqual((n, self.google.lixeira), (1, ['a']))
        busca = next(p.full_url for p in self.google.pedidos if '/messages?' in p.full_url)
        self.assertIn('before%3A2026%2F09%2F14', busca)
        self.assertEqual(podar_gmail(self.gmail, 'lexia@gmail.com', 90, False, hoje=date(2026, 12, 13)), 1)
        self.assertEqual(self.google.lixeira, ['a'])


class TestIpAtrasDaCloudflare(unittest.TestCase):
    def pedido(self, **cab):
        from types import SimpleNamespace
        return SimpleNamespace(headers={k.replace('_', '-'): v for k, v in cab.items()},
                               client=SimpleNamespace(host='127.0.0.1'))

    def test_cf_connecting_ip_vence_o_forwarded_for_inventado(self):
        from src.integracao.api import _ip
        r = self.pedido(x_forwarded_for='1.1.1.1, 200.1.2.3', cf_connecting_ip='200.1.2.3')
        self.assertEqual(_ip(r, 'cloudflare'), '200.1.2.3')
        self.assertEqual(_ip(self.pedido(x_forwarded_for='1.1.1.1'), 'cloudflare'), '127.0.0.1')
        self.assertEqual(_ip(r, True), '1.1.1.1')
        self.assertEqual(_ip(r, False), '127.0.0.1')


if __name__ == '__main__':
    unittest.main()
