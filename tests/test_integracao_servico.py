"""Serviço do LexIA (src/integracao/servico.py): streaming, troca no fim, segunda passada, fallback e registro."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from src.integracao import geracao as ger
from src.integracao.clientes_llm import ClienteOllama, ClienteOpenAI, FiltroThink
from src.integracao.prompt_juridico import build_rag_prompt
from src.integracao.servico import Servico, converter_duas_etapas

HOJE = '2026-11-30'
FONTES = [
    dict(fonte='legislacao', unidade='L1', artigo_ref='Art. 73', contexto=None,
         caminho_relativo='codigos/consolidacao-das-leis-do-trabalho-decreto-lei-5452-1943.md',
         conteudo='Art. 73. O trabalho noturno terá remuneração superior à do diurno e, para esse efeito, sua '
                  'remuneração terá um acréscimo de 20% (vinte por cento), pelo menos, sobre a hora diurna.'),
    dict(fonte='precedentes', unidade='P1', nome_citacao='Súmula 60 do TST', tipo_precedente='súmula', situacao='vigente',
         artigo_ref=None, conteudo='O adicional noturno, pago com habitualidade, integra o salário do empregado para '
                                   'todos os efeitos.'),
    dict(fonte='jurisprudencia', unidade='J1', tribunal='TRT-2', processo='0000001-02.2020.5.02.0001',
         data_julgamento='2021-05-10', artigo_ref=None, conteudo='Decisão sobre horas extras habituais.'),
]
APROVADA = ('O trabalho noturno urbano tem acréscimo de pelo menos 20% sobre a hora diurna [Fonte 1]. Quando pago '
            'com habitualidade, o adicional integra o salário [Fonte 2].')
BLOQUEADA = ('O trabalho noturno tem acréscimo de 20% sobre a hora diurna [Fonte 1], como garante o art. 7º, IX, da CF.')
PERGUNTA = 'Quanto é o adicional noturno?'


def pedido_v3(pergunta, acao='responder'):
    sistema, usuario = build_rag_prompt(pergunta, FONTES, versao='v3', data_atual=HOJE)
    return dict(pergunta_id='servico', acao=acao, sinais=[], motivo='', pergunta_sanitizada=pergunta, intencao='DUVIDA',
                fatos_extraidos={}, precisa_llm=True, fontes=FONTES, formato=ger.FORMATO_SAIDA,
                mensagens=[dict(role='system', content=sistema), dict(role='user', content=usuario + '\nCOMPLEMENTO\n')])


def montar(pergunta, hoje):
    return converter_duas_etapas(pedido_v3(pergunta), hoje)


class Falso:
    """Cliente falso: `escolha` é o JSON da etapa 1; `redacoes`, a fila de respostas (texto, done_reason) ou exceções."""

    def __init__(self, modelo, redacoes, escolha='{"fontes": [1, 2], "nao_coberto": ""}', erro_escolha=None):
        self.modelo, self.redacoes, self.escolha, self.erro_escolha = modelo, list(redacoes), escolha, erro_escolha
        self.pedidos = []

    def chat(self, mensagens, opcoes, formato=None):
        if self.erro_escolha:
            raise self.erro_escolha
        return self.escolha, {}

    def chat_stream(self, mensagens, opcoes):
        self.pedidos.append(dict(mensagens=mensagens, opcoes=opcoes))
        item = self.redacoes.pop(0)
        if isinstance(item, Exception):
            yield 'texto parcial '
            raise item
        texto, done = item if isinstance(item, tuple) else (item, 'stop')
        for i in range(0, len(texto), 20):
            yield texto[i:i + 20]
        return dict(done_reason=done)


class BuscaFalsa:
    def __init__(self):
        self.chamadas = 0

    def buscar(self, pergunta, faltantes, ja_entregues=(), limite=2):
        self.chamadas += 1
        return [(f, None) for f in faltantes]


def rodar(servico, pergunta=PERGUNTA):
    eventos = list(servico.responder(pergunta))
    return eventos, eventos[-1], [e['tipo'] for e in eventos]


class TestServico(unittest.TestCase):
    def setUp(self):
        self.registros = []

    def servico(self, principal, fallback=None, busca=None, montar_=montar):
        return Servico(principal, montar_, fallback=fallback, busca_complementar=busca, registrar=self.registros.append,
                       hoje=lambda: HOJE)

    def test_aprovada_em_streaming(self):
        eventos, final, tipos = rodar(self.servico(Falso('qwen', [APROVADA])))
        self.assertEqual(final['status'], 'aprovada')
        self.assertNotIn('descartar', tipos)
        self.assertEqual(''.join(e['delta'] for e in eventos if e['tipo'] == 'texto'), APROVADA)
        self.assertIn('não substitui', final['texto'])        # aviso legal acrescentado pelo validador
        self.assertEqual([f['rotulo'] for f in final['fontes']], ['Art. 73 da CLT', 'Súmula 60 do TST'])
        self.assertEqual([e['etapa'] for e in eventos if e['tipo'] == 'etapa'], ['busca', 'escolha', 'redacao'])

    def test_bloqueada_descarta_e_revisa(self):
        busca = BuscaFalsa()
        principal = Falso('qwen', [BLOQUEADA, APROVADA])
        eventos, final, tipos = rodar(self.servico(principal, busca=busca))
        self.assertEqual(final['status'], 'revisada')
        self.assertEqual(busca.chamadas, 1)
        i = tipos.index('descartar')
        self.assertEqual(eventos[i + 1]['etapa'], 'revisao')
        self.assertIn('REVISÃO DA RESPOSTA ANTERIOR', principal.pedidos[1]['mensagens'][1]['content'])
        self.assertEqual(self.registros[0]['etapas'][1]['codigos'], ['norma_fora_das_fontes'])

    def test_revisao_bloqueada_vai_para_fallback(self):
        eventos, final, tipos = rodar(self.servico(Falso('qwen', [BLOQUEADA, BLOQUEADA]), Falso('llama', [APROVADA]),
                                                   BuscaFalsa()))
        self.assertEqual((final['status'], final['modelo']), ('fallback', 'llama'))
        self.assertEqual(tipos.count('descartar'), 2)

    def test_nada_passa_resposta_segura_com_fontes(self):
        eventos, final, tipos = rodar(self.servico(Falso('qwen', [BLOQUEADA, BLOQUEADA]), Falso('llama', [BLOQUEADA]),
                                                   BuscaFalsa()))
        self.assertEqual(final['status'], 'resposta_segura')
        self.assertEqual(final['texto'], ger.RESPOSTA_SEGURA)
        self.assertEqual(len(final['fontes']), 2)
        self.assertEqual(tipos[-2], 'descartar')

    def test_falha_tecnica_pula_revisao(self):
        busca = BuscaFalsa()
        eventos, final, tipos = rodar(self.servico(Falso('qwen', [RuntimeError('caiu')]), Falso('llama', [APROVADA]), busca))
        self.assertEqual(final['status'], 'fallback')
        self.assertEqual(busca.chamadas, 0)
        self.assertIn('falhou', eventos[tipos.index('descartar')]['mensagem'])

    def test_cortada_refaz_com_limite_maior(self):
        principal = Falso('qwen', [(APROVADA[:90], 'length'), APROVADA])
        eventos, final, tipos = rodar(self.servico(principal))
        self.assertEqual(final['status'], 'aprovada')
        self.assertEqual([p['opcoes']['num_predict'] for p in principal.pedidos], [1200, 2400])
        self.assertEqual(tipos.count('descartar'), 1)

    def test_escolha_usa_fallback_se_principal_falhar(self):
        principal = Falso('qwen', [APROVADA], erro_escolha=RuntimeError('fora do ar'))
        eventos, final, _ = rodar(self.servico(principal, Falso('llama', [])))
        self.assertEqual(final['status'], 'aprovada')
        self.assertEqual(self.registros[0]['etapas'][0]['modelo'], 'llama')

    def test_resposta_fixa_sem_llm(self):
        fixa = lambda pergunta, hoje: dict(acao='fora_escopo', precisa_llm=False, fontes=[],
                                           resposta_fixa=ger.RESPOSTAS_FIXAS['fora_escopo'])
        principal = Falso('qwen', [])
        eventos, final, tipos = rodar(self.servico(principal, montar_=fixa), 'Qual a capital da França?')
        self.assertEqual((final['status'], tipos), ('fixa', ['etapa', 'final']))
        self.assertEqual(principal.pedidos, [])

    def test_registro_sem_texto_da_pergunta_nem_da_resposta(self):
        rodar(self.servico(Falso('qwen', [APROVADA])))
        bruto = json.dumps(self.registros[0], ensure_ascii=False)
        self.assertNotIn(PERGUNTA, bruto)
        self.assertNotIn('trabalho noturno', bruto)
        self.assertEqual(self.registros[0]['versao'], 'v3.5')


class TestFiltroThink(unittest.TestCase):
    def test_marcas_partidas(self):
        f = FiltroThink()
        saida = ''.join(f.alimentar(p) for p in ['Olá <thi', 'nk>pensando</th', 'ink> mundo <', 'b>']) + f.terminar()
        self.assertEqual(saida, 'Olá  mundo <b>')


class _Servidor(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        corpo = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.recebidos.append((self.path, dict(self.headers), corpo))
        self.send_response(200)
        self.end_headers()
        if self.path == '/api/chat':
            for parte in ['Olá', ' mundo']:
                self.wfile.write(json.dumps(dict(message=dict(content=parte), done=False)).encode() + b'\n')
            self.wfile.write(json.dumps(dict(message=dict(content=''), done=True, done_reason='stop',
                                             prompt_eval_count=10, eval_count=2)).encode() + b'\n')
        elif corpo.get('stream'):
            for parte in ['<think>x</think>Olá', ' mundo']:
                self.wfile.write(b'data: ' + json.dumps(dict(choices=[dict(delta=dict(content=parte))])).encode() + b'\n\n')
            self.wfile.write(b'data: ' + json.dumps(dict(choices=[dict(delta={}, finish_reason='length')],
                                                         usage=dict(prompt_tokens=10, completion_tokens=2))).encode() + b'\n\n')
            self.wfile.write(b'data: [DONE]\n\n')
        else:
            self.wfile.write(json.dumps(dict(choices=[dict(message=dict(content='{"fontes": [1]}'), finish_reason='stop')],
                                             usage={})).encode())


class TestClientes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(('127.0.0.1', 0), _Servidor)
        cls.srv.recebidos = []
        cls.url = f'http://127.0.0.1:{cls.srv.server_address[1]}'
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()

    @staticmethod
    def consumir(gerador):
        partes = []
        while True:
            try:
                partes.append(next(gerador))
            except StopIteration as fim:
                return ''.join(partes), fim.value

    def test_ollama_stream(self):
        texto, info = self.consumir(ClienteOllama('qwen3:8b', self.url).chat_stream([], dict(temperature=0, num_ctx=16384)))
        self.assertEqual((texto, info['done_reason'], info['tokens_saida']), ('Olá mundo', 'stop', 2))
        _, _, corpo = self.srv.recebidos[-1]
        self.assertEqual((corpo['think'], corpo['stream'], corpo['options']['num_ctx']), (False, True, 16384))

    def test_openai_stream_e_escolha(self):
        cliente = ClienteOpenAI('qwen/qwen3-8b', self.url + '/v1', 'chave-teste', corpo_extra=dict(provider=dict(sort='price')))
        texto, info = self.consumir(cliente.chat_stream([], dict(temperature=0, seed=42, num_predict=1200, num_ctx=16384)))
        self.assertEqual((texto, info['done_reason'], info['tokens_saida']), ('Olá mundo', 'length', 2))
        caminho, cabecalhos, corpo = self.srv.recebidos[-1]
        self.assertEqual(caminho, '/v1/chat/completions')
        self.assertEqual(cabecalhos['Authorization'], 'Bearer chave-teste')
        self.assertEqual((corpo['max_tokens'], corpo['seed'], corpo['provider']), (1200, 42, dict(sort='price')))
        self.assertNotIn('num_ctx', corpo)
        texto, _ = cliente.chat([], dict(temperature=0), formato=dict(type='object'))
        self.assertEqual(texto, '{"fontes": [1]}')
        self.assertEqual(self.srv.recebidos[-1][2]['response_format']['type'], 'json_schema')


if __name__ == '__main__':
    unittest.main()
