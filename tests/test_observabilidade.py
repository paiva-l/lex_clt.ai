"""Métricas (src/integracao/metricas.py), traces (src/integracao/rastreio.py) e as configurações da pilha de
observabilidade (observabilidade/: Prometheus, Alertmanager, Grafana, Loki, Alloy, Jaeger)."""
import json
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from src.integracao import chaves_api as ca
from src.integracao import metricas as mt
from src.integracao.api import criar_app

ROOT = Path(__file__).resolve().parents[1]
EXPORTADOR = InMemorySpanExporter()


def setUpModule():
    # O provedor global só pode ser trocado uma vez por processo; se outro teste já pôs um, acrescenta o exportador.
    atual = trace.get_tracer_provider()
    if not isinstance(atual, TracerProvider):
        atual = TracerProvider()
        trace.set_tracer_provider(atual)
    atual.add_span_processor(SimpleSpanProcessor(EXPORTADOR))


def valor(nome, **rotulos):
    return mt.REGISTRO.get_sample_value(nome, rotulos) or 0.0


class ServicoAgentesFalso:
    versao = 'agentes-v1'

    def responder(self, pergunta, publico=None):
        yield dict(tipo='final', texto='ok', status='aprovada', fontes=[], versao='agentes-v1', segundos=2.0,
                   tokens=100, avaliar=False, fontes_detalhe=[])


class TestMetricasHTTP(unittest.TestCase):
    def test_metrics_so_com_token(self):
        self.assertEqual(TestClient(criar_app(ServicoAgentesFalso())).get('/metrics').status_code, 404)
        c = TestClient(criar_app(ServicoAgentesFalso(), metricas_token='segredo-de-teste'))
        self.assertEqual(c.get('/metrics').status_code, 404)          # quem não tem o token nem sabe que existe
        self.assertEqual(c.get('/metrics', headers={'Authorization': 'Bearer errado'}).status_code, 404)
        r = c.get('/metrics', headers={'Authorization': 'Bearer segredo-de-teste'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('lexia_requisicoes_total', r.text)

    def test_rotulo_pela_rota_e_nao_pelo_caminho(self):
        c = TestClient(criar_app(ServicoAgentesFalso(), metricas_token='t'))
        antes_saude = valor('lexia_requisicoes_total', rota='/saude', codigo='200')
        antes_outra = valor('lexia_requisicoes_total', rota='outra', codigo='404')
        c.get('/saude')
        for i in range(5):                                   # um robô varrendo caminhos não cria séries novas
            c.get(f'/wp-admin/{i}.php')
        c.get('/api/documento/abc')                          # rota com parâmetro: o modelo, não o id
        self.assertEqual(valor('lexia_requisicoes_total', rota='/saude', codigo='200'), antes_saude + 1)
        self.assertEqual(valor('lexia_requisicoes_total', rota='outra', codigo='404'), antes_outra + 5)
        texto = c.get('/metrics', headers={'Authorization': 'Bearer t'}).text
        self.assertNotIn('wp-admin', texto)
        self.assertNotIn('/api/documento/abc', texto)
        self.assertIn('rota="/api/documento/{tarefa}"', texto)
        self.assertNotIn('testclient', texto)                # o "IP" do TestClient não vira rótulo

    def test_registro_vira_metricas(self):
        reg = dict(motor='agentes', status='aprovada', publico='advogado', segundos=30.0, rastro=[
            dict(de='pesquisa', ms=12000),
            dict(de='analise', ms=2000, llm=dict(modelo='qwen/x', prompt_tokens=4000, tokens_saida=100, espera_429=1.5)),
            dict(de='comunicacao', ms=900, llm=dict(modelo='gpt/y', prompt_tokens=500, tokens_saida=50,
                                                    transbordo=True, erro_principal='HTTPError 429'))])
        antes = (valor('lexia_respostas_total', motor='agentes', status='aprovada', publico='advogado'),
                 valor('lexia_llm_tokens_total', modelo='qwen/x', tipo='entrada'),
                 valor('lexia_llm_chamadas_total', modelo='gpt/y', resultado='transbordo'),
                 valor('lexia_llm_espera_429_segundos_total', modelo='qwen/x'),
                 valor('lexia_etapa_segundos_count', etapa='pesquisa'))
        mt.com_metricas(mt.observar_registro)(reg)
        depois = (valor('lexia_respostas_total', motor='agentes', status='aprovada', publico='advogado'),
                  valor('lexia_llm_tokens_total', modelo='qwen/x', tipo='entrada'),
                  valor('lexia_llm_chamadas_total', modelo='gpt/y', resultado='transbordo'),
                  valor('lexia_llm_espera_429_segundos_total', modelo='qwen/x'),
                  valor('lexia_etapa_segundos_count', etapa='pesquisa'))
        self.assertEqual([d - a for a, d in zip(antes, depois)], [1, 4000, 1, 1.5, 1])

    def test_valores_desconhecidos_nao_criam_rotulos(self):
        mt.observar_registro(dict(motor='x', status='inventado', publico='juiz', erro=None))
        self.assertGreaterEqual(valor('lexia_respostas_total', motor='v36', status='outro', publico='outro'), 1)
        mt.observar_registro(dict(motor='agentes', erro='RuntimeError: x'))
        self.assertGreaterEqual(valor('lexia_respostas_total', motor='agentes', status='erro', publico='leigo'), 1)

    def test_registrador_que_falha_nas_metricas_ainda_grava(self):
        gravados = []
        mt.com_metricas(lambda reg: 1 / 0, gravados.append)(dict(a=1))
        self.assertEqual(gravados, [dict(a=1)])


class TestTraces(unittest.TestCase):
    PERGUNTA = 'Em quanto tempo recebo as verbas rescisórias depois da demissão?'

    def setUp(self):
        EXPORTADOR.clear()

    def test_pergunta_vira_um_trace_com_os_agentes_e_os_bancos(self):
        from tests.test_agentes import PRAZO, ClienteFalso, _servico
        servico, registros = _servico(ClienteFalso([[(PRAZO, 'T1')]]))
        final = list(servico.responder(self.PERGUNTA))[-1]
        self.assertEqual(final['status'], 'aprovada')
        spans = EXPORTADOR.get_finished_spans()
        nomes = {s.name for s in spans}
        for esperado in ('pedidos.agentes', 'pedidos.triagem', 'pedidos.pesquisa', 'pedidos.analise',
                         'pedidos.comunicacao', 'pedidos.validacao', 'bancos.pgvector', 'llm'):
            self.assertIn(esperado, nomes)
        self.assertEqual(len({s.context.trace_id for s in spans}), 1)            # tudo no mesmo trace
        raiz = next(s for s in spans if s.name == 'pedidos.agentes')
        self.assertEqual(registros[0]['trace_id'], format(raiz.context.trace_id, '032x'))
        analise = next(s for s in spans if s.name == 'pedidos.analise')
        self.assertEqual(analise.parent.span_id, raiz.context.span_id)
        self.assertEqual(raiz.attributes['status'], 'aprovada')
        for s in spans:                                                          # sem texto da pergunta
            for v in s.attributes.values():
                self.assertNotIn('verbas rescisórias depois', str(v))

    def test_api_dos_escritorios_tem_gateway_auth_e_pagamentos(self):
        with tempfile.TemporaryDirectory() as d:
            caminho = Path(d) / 'chaves.json'
            chave, reg = ca.criar(caminho, 'Escritório A')
            c = TestClient(criar_app(ServicoAgentesFalso(), chaves=ca.ChavesAPI(caminho)))
            r = c.post('/v1/perguntar', json=dict(pergunta=self.PERGUNTA), headers={'Authorization': f'Bearer {chave}'})
        self.assertEqual(r.status_code, 200)
        spans = {s.name: s for s in EXPORTADOR.get_finished_spans()}
        self.assertIn('gateway POST /v1/perguntar', spans)
        self.assertEqual(spans['auth.chave'].attributes['chave'], reg['id'])
        self.assertEqual(spans['pagamentos.cota'].attributes['tokens'], 100)
        self.assertEqual(spans['gateway POST /v1/perguntar'].attributes['http.response.status_code'], 200)
        self.assertEqual(spans['auth.chave'].context.trace_id, spans['gateway POST /v1/perguntar'].context.trace_id)


class TestConfiguracoes(unittest.TestCase):
    """Arquivos da pilha: JSON válido, painel com as consultas das métricas que existem, regras com os alertas."""
    PASTA = ROOT / 'observabilidade'

    def test_painel_do_grafana(self):
        painel = json.loads((self.PASTA / 'grafana/paineis/lexo_ai.json').read_text(encoding='utf-8'))
        consultas = ' '.join(t.get('expr', '') for p in painel['panels'] for t in p.get('targets', []))
        regras = (self.PASTA / 'prometheus/regras.yml').read_text(encoding='utf-8')
        for gravada in set(__import__('re').findall(r'lexia:[a-z_0-9:]+', consultas)):   # regra gravada usada existe
            self.assertIn(f'record: {gravada}', regras)
        consultas += ' ' + regras
        nomes = {m.name for m in mt.REGISTRO.collect()}
        for usada in ('lexia_requisicoes', 'lexia_resposta_segundos', 'lexia_etapa_segundos', 'lexia_llm_tokens',
                      'lexia_llm_chamadas', 'lexia_recusas', 'lexia_avaliacoes'):
            self.assertIn(usada, consultas)
            self.assertIn(usada, nomes)
        self.assertIn('{arquivo=', consultas)                                  # logs no Loki

    def test_alertas_e_slos(self):
        regras = (self.PASTA / 'prometheus/regras.yml').read_text(encoding='utf-8')
        for nome in ('LexiaTaxaDeErrosAcimaDe5PorCento', 'LexiaLatenciaP95Alta', 'LexiaServicoFora',
                     'LexiaCotaDiariaDeTokens', 'LexiaQueimaRapidaDoOrcamentoDeErros', 'lexia:sli_erros:razao5m'):
            self.assertIn(nome, regras)
        self.assertIn('> 0.05', regras)

    def test_nenhum_segredo_nos_arquivos(self):
        for arquivo in self.PASTA.rglob('*'):
            if arquivo.is_file() and 'segredos' not in arquivo.parts:
                texto = arquivo.read_text(encoding='utf-8', errors='ignore')
                self.assertNotRegex(texto, r'gsk_[A-Za-z0-9]{10}|LEXIA_SMTP_SENHA=\w', str(arquivo))


if __name__ == '__main__':
    unittest.main()
