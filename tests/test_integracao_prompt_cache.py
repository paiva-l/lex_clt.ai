"""Prompt caching (src/integracao/prompt_cache.py): prefixo fixo estável, corpo dos pedidos e registro do serviço."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from src.integracao import duas_etapas as de
from src.integracao import ferramentas as fe
from src.integracao import geracao as ger
from src.integracao import prompt_cache as pc
from src.integracao.clientes_llm import ClienteOllama, ClienteOpenAI
from src.integracao.prompt_juridico import build_rag_prompt
from src.integracao.servico import Servico, converter_duas_etapas

PERGUNTA = 'Quanto é o adicional noturno?'
FONTES = [
    dict(fonte='legislacao', unidade='L1', artigo_ref='Art. 73', contexto=None,
         caminho_relativo='codigos/consolidacao-das-leis-do-trabalho-decreto-lei-5452-1943.md',
         conteudo='Art. 73. O trabalho noturno terá remuneração superior à do diurno e, para esse efeito, sua '
                  'remuneração terá um acréscimo de 20% (vinte por cento), pelo menos, sobre a hora diurna.'),
    dict(fonte='precedentes', unidade='P1', nome_citacao='Súmula 60 do TST', tipo_precedente='súmula', situacao='vigente',
         artigo_ref=None, conteudo='O adicional noturno, pago com habitualidade, integra o salário do empregado para '
                                   'todos os efeitos.'),
]
APROVADA = ('O trabalho noturno urbano tem acréscimo de pelo menos 20% sobre a hora diurna [Fonte 1]. Quando pago '
            'com habitualidade, o adicional integra o salário [Fonte 2].')


def montar(pergunta, hoje):
    sistema, usuario = build_rag_prompt(pergunta, FONTES, versao='v3', data_atual=hoje)
    pedido = dict(pergunta_id='cache', acao='responder', sinais=[], motivo='', pergunta_sanitizada=pergunta,
                  intencao='DUVIDA', fatos_extraidos={}, precisa_llm=True, fontes=FONTES, formato=ger.FORMATO_SAIDA,
                  mensagens=[dict(role='system', content=sistema), dict(role='user', content=usuario)])
    return converter_duas_etapas(pedido, hoje)


class Falso:
    """Cliente falso que informa tokens de cache, como uma API compatível com a da OpenAI."""
    modelo = 'qwen'

    def chat(self, mensagens, opcoes, formato=None):
        return '{"fontes": [1, 2], "nao_coberto": ""}', dict(prompt_tokens=3000, tokens_cache=2048)

    def chat_stream(self, mensagens, opcoes):
        yield APROVADA
        return dict(done_reason='stop', prompt_tokens=1800, tokens_cache=1024)

OUTRAS_FONTES = [
    dict(fonte='legislacao', unidade='L9', artigo_ref='Art. 130', contexto=None,
         caminho_relativo='codigos/consolidacao-das-leis-do-trabalho-decreto-lei-5452-1943.md',
         conteudo='Art. 130. Após cada período de 12 meses de vigência do contrato de trabalho, o empregado terá '
                  'direito a férias.'),
    dict(fonte='jurisprudencia', unidade='J9', tribunal='TRT-4', processo='0000009-02.2021.5.04.0001',
         data_julgamento='2022-03-01', artigo_ref=None, conteudo='Decisão sobre férias em dobro.'),
]


class TestPrefixoEstavel(unittest.TestCase):
    """O cache só funciona se as mensagens de sistema não dependem da pergunta, da data nem das fontes."""

    def casos(self):
        return [(PERGUNTA, FONTES, '2026-11-30'), ('Quantos dias de férias eu tenho?', OUTRAS_FONTES, '2026-12-25')]

    def test_escolha_v3_5(self):
        prefixos = {pc.prefixo_sha256(de.montar_escolha(p, f, d)[0]) for p, f, d in self.casos()}
        self.assertEqual(len(prefixos), 1)
        self.assertIsNotNone(prefixos.pop())

    def test_redacao_v3_5(self):
        prefixos = {pc.prefixo_sha256(de.montar_redacao(p, f, [1, 2], d, nao_coberto='x')[0]) for p, f, d in self.casos()}
        self.assertEqual(len(prefixos), 1)

    def test_escolha_com_ferramentas_v3_6(self):
        prefixos = {pc.prefixo_sha256(fe.montar_escolha(p, f, d)[0]) for p, f, d in self.casos()}
        self.assertEqual(len(prefixos), 1)

    def test_etapas_diferentes_tem_prefixos_diferentes(self):
        p, f, d = self.casos()[0]
        self.assertNotEqual(pc.prefixo_sha256(de.montar_escolha(p, f, d)[0]),
                            pc.prefixo_sha256(de.montar_redacao(p, f, [1], d)[0]))


class TestFuncoes(unittest.TestCase):
    MENSAGENS = [dict(role='system', content='regras'), dict(role='user', content='pergunta')]

    def test_sem_sistema(self):
        self.assertIsNone(pc.prefixo_sha256([dict(role='user', content='p')]))
        self.assertIsNone(pc.chave_cache([]))

    def test_chave_depende_so_do_prefixo(self):
        outra = [self.MENSAGENS[0], dict(role='user', content='outra pergunta')]
        self.assertEqual(pc.chave_cache(self.MENSAGENS), pc.chave_cache(outra))
        self.assertNotEqual(pc.chave_cache(self.MENSAGENS), pc.chave_cache([dict(role='system', content='x')]))
        self.assertTrue(pc.chave_cache(self.MENSAGENS).startswith('lexia-'))

    def test_marcar_preserva_texto(self):
        marcadas = pc.marcar_sistema(self.MENSAGENS)
        self.assertEqual(marcadas[0]['content'], [dict(type='text', text='regras', cache_control=dict(type='ephemeral'))])
        self.assertEqual(marcadas[1], self.MENSAGENS[1])
        self.assertEqual(self.MENSAGENS[0]['content'], 'regras')          # original intacta

    def test_aplicar(self):
        self.assertEqual(pc.aplicar(dict(messages=self.MENSAGENS), self.MENSAGENS, pc.MODO_IMPLICITO),
                         dict(messages=self.MENSAGENS))
        self.assertIn('prompt_cache_key', pc.aplicar({}, self.MENSAGENS, pc.MODO_CHAVE))
        with self.assertRaises(ValueError):
            pc.aplicar({}, self.MENSAGENS, 'outro')

    def test_tokens_em_cache(self):
        self.assertEqual(pc.tokens_em_cache(dict(prompt_tokens_details=dict(cached_tokens=1500))), 1500)
        self.assertEqual(pc.tokens_em_cache(dict(cache_read_input_tokens=7)), 7)
        self.assertEqual(pc.tokens_em_cache(dict(prompt_cache_hit_tokens=3)), 3)
        self.assertIsNone(pc.tokens_em_cache(dict(prompt_tokens=10)))
        self.assertIsNone(pc.tokens_em_cache(None))


class _Servidor(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        corpo = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.recebidos.append(corpo)
        self.send_response(200)
        self.end_headers()
        if self.path == '/api/chat':
            self.wfile.write(json.dumps(dict(message=dict(content='ok'), done=True, done_reason='stop')).encode())
        else:
            self.wfile.write(json.dumps(dict(
                choices=[dict(message=dict(content='ok'), finish_reason='stop')],
                usage=dict(prompt_tokens=2000, completion_tokens=5, prompt_tokens_details=dict(cached_tokens=1536)))).encode())


class TestClientes(unittest.TestCase):
    MENSAGENS = [dict(role='system', content='regras'), dict(role='user', content='pergunta')]

    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(('127.0.0.1', 0), _Servidor)
        cls.srv.recebidos = []
        cls.url = f'http://127.0.0.1:{cls.srv.server_address[1]}'
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    def test_ollama_keep_alive(self):
        ClienteOllama('qwen3:8b', self.url, keep_alive='30m').chat(self.MENSAGENS, dict(num_ctx=16384))
        self.assertEqual(self.srv.recebidos[-1]['keep_alive'], '30m')
        self.assertEqual(self.srv.recebidos[-1]['messages'], self.MENSAGENS)
        ClienteOllama('qwen3:8b', self.url).chat(self.MENSAGENS, {})
        self.assertNotIn('keep_alive', self.srv.recebidos[-1])

    def test_openai_implicito_le_tokens_em_cache(self):
        _, info = ClienteOpenAI('qwen/qwen3-8b', self.url, 'k').chat(self.MENSAGENS, dict(temperature=0))
        self.assertEqual((info['prompt_tokens'], info['tokens_cache']), (2000, 1536))
        corpo = self.srv.recebidos[-1]
        self.assertEqual(corpo['messages'], self.MENSAGENS)
        self.assertNotIn('prompt_cache_key', corpo)

    def test_openai_chave_e_marcado(self):
        ClienteOpenAI('m', self.url, 'k', cache='chave').chat(self.MENSAGENS, {})
        self.assertEqual(self.srv.recebidos[-1]['prompt_cache_key'], pc.chave_cache(self.MENSAGENS))
        ClienteOpenAI('m', self.url, 'k', cache='marcado').chat(self.MENSAGENS, {})
        self.assertEqual(self.srv.recebidos[-1]['messages'][0]['content'][0]['cache_control'], dict(type='ephemeral'))

    def test_openai_modo_invalido(self):
        with self.assertRaises(ValueError):
            ClienteOpenAI('m', self.url, 'k', cache='sempre')


class TestRegistro(unittest.TestCase):
    def test_etapas_registram_prefixo_e_tokens(self):
        registros = []
        servico = Servico(Falso(), montar, registrar=registros.append, hoje=lambda: '2026-11-30')
        list(servico.responder(PERGUNTA))
        escolha, redacao = registros[0]['etapas']
        for etapa in (escolha, redacao):
            self.assertEqual(len(etapa['prefixo_sha256']), 64)
            self.assertIn('tokens_cache', etapa)
        self.assertEqual((escolha['tokens_cache'], redacao['tokens_cache']), (2048, 1024))
        self.assertNotEqual(escolha['prefixo_sha256'], redacao['prefixo_sha256'])
        self.assertNotIn(PERGUNTA, json.dumps(registros[0], ensure_ascii=False))


if __name__ == '__main__':
    unittest.main()
