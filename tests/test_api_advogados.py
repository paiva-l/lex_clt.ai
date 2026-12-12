"""API dos escritórios: chaves (src/integracao/chaves_api.py) e POST /v1/perguntar (src/integracao/api.py)."""
import json
import os
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from src.integracao import chaves_api as ca
from src.integracao.abuso import RegistroAbuso
from src.integracao.api import TOKENS_SEM_FINAL, criar_app

DETALHE = [dict(numero=1, tipo='legislacao', rotulo='Art. 477 da CLT', artigo='Art. 477', lei='CLT',
                trecho='O pagamento das verbas rescisórias...')]


class ServicoAgentesFalso:
    versao = 'agentes-v1'

    def __init__(self, tokens=6000, falha=False):
        self.tokens, self.falha, self.publicos = tokens, falha, []

    def responder(self, pergunta, publico=None):
        self.publicos.append(publico)
        yield dict(tipo='etapa', etapa='busca', mensagem='Buscando…')
        if self.falha:
            raise RuntimeError('provedor fora do ar')
        yield dict(tipo='final', texto='O prazo é de 10 dias [Fonte 1].', status='aprovada',
                   fontes=[dict(numero=1, tipo='legislacao', rotulo='Art. 477 da CLT')], modelo='m', versao='agentes-v1',
                   segundos=2.0, tokens=self.tokens, avaliar=True, fontes_detalhe=DETALHE)


class ServicoV36Falso:
    versao = 'v3.6'

    def responder(self, pergunta):
        yield dict(tipo='final', texto='x', status='aprovada', fontes=[], versao='v3.6', segundos=1.0)


class TestChaves(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.caminho = Path(self.tmp.name) / 'chaves.json'

    def tearDown(self):
        self.tmp.cleanup()

    def test_arquivo_guarda_so_o_resumo(self):
        chave, reg = ca.criar(self.caminho, 'Escritório A')
        self.assertTrue(chave.startswith('lx_'))
        conteudo = self.caminho.read_text(encoding='utf-8')
        self.assertNotIn(chave, conteudo)
        self.assertIn(ca.resumo(chave), conteudo)
        self.assertNotIn('sha256', ca.listar(self.caminho)[0])

    def test_autenticar_e_revogar_sem_reiniciar(self):
        chave, reg = ca.criar(self.caminho, 'Escritório A', perguntas_por_hora=5)
        chaves = ca.ChavesAPI(self.caminho)
        cliente = chaves.autenticar(f'Bearer {chave}')
        self.assertEqual((cliente['id'], cliente['perguntas_por_hora']), (reg['id'], 5))
        self.assertNotIn('sha256', cliente)
        for errado in (None, chave, 'Bearer lx_errada', 'Bearer ' + chave[:-1], 'Basic ' + chave):
            self.assertIsNone(chaves.autenticar(errado), errado)
        self.assertTrue(ca.revogar(self.caminho, reg['id']))
        os.utime(self.caminho, ns=(1, 1))      # garante mtime diferente mesmo no mesmo instante
        self.assertIsNone(chaves.autenticar(f'Bearer {chave}'))
        self.assertFalse(ca.revogar(self.caminho, reg['id']))

    def test_sem_arquivo_ninguem_entra(self):
        self.assertIsNone(ca.ChavesAPI(self.caminho).autenticar('Bearer lx_qualquer'))


class TestRotaV1(unittest.TestCase):
    PERGUNTA = dict(pergunta='Qual o prazo para pagar as verbas rescisórias?')

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        caminho = Path(self.tmp.name) / 'chaves.json'
        self.chave, self.reg = ca.criar(caminho, 'Escritório A', perguntas_por_hora=3, tokens_por_hora=15000)
        self.chave_b, _ = ca.criar(caminho, 'Escritório B', perguntas_por_hora=3, tokens_por_hora=15000)
        self.chaves = ca.ChavesAPI(caminho)
        self.abuso, self.uso = [], []

    def tearDown(self):
        self.tmp.cleanup()

    def _cliente(self, servico=None, **kw):
        self.servico = servico or ServicoAgentesFalso()
        return TestClient(criar_app(self.servico, chaves=self.chaves, registrar_api=self.uso.append,
                                    abuso=RegistroAbuso(self.abuso.append, aviso=lambda m: None), **kw))

    def _post(self, c, chave=None, **corpo):
        return c.post('/v1/perguntar', json={**self.PERGUNTA, **corpo},
                      headers={'Authorization': f'Bearer {chave or self.chave}'})

    def test_resposta_json_com_fontes_estruturadas(self):
        c = self._cliente()
        r = self._post(c)
        self.assertEqual(r.status_code, 200)
        dados = r.json()
        self.assertEqual((dados['status'], dados['publico'], dados['versao']), ('aprovada', 'advogado', 'agentes-v1'))
        self.assertEqual(dados['fontes'], DETALHE)
        for privado in ('tokens', 'avaliar', 'avaliacao', 'fontes_detalhe'):
            self.assertNotIn(privado, dados)
        self.assertEqual(self.servico.publicos, ['advogado'])
        self._post(c, publico='leigo')
        self.assertEqual(self.servico.publicos[-1], 'leigo')

    def test_uso_registrado_sem_texto(self):
        c = self._cliente()
        self._post(c)
        [u] = self.uso
        self.assertEqual((u['chave'], u['status'], u['tokens'], u['publico']), (self.reg['id'], 'aprovada', 6000, 'advogado'))
        self.assertNotIn(self.PERGUNTA['pergunta'], json.dumps(u, ensure_ascii=False))

    def test_sem_chave_ou_chave_errada(self):
        c = self._cliente()
        self.assertEqual(c.post('/v1/perguntar', json=self.PERGUNTA).status_code, 401)
        r = self._post(c, chave='lx_inventada')
        self.assertEqual((r.status_code, r.headers.get('www-authenticate')), (401, 'Bearer'))
        self.assertEqual([a['evento'] for a in self.abuso], ['chave_invalida', 'chave_invalida'])

    def test_cota_de_perguntas_por_chave(self):
        c = self._cliente(ServicoAgentesFalso(tokens=100))
        self.assertEqual([self._post(c).status_code for _ in range(4)], [200, 200, 200, 429])
        self.assertEqual(self._post(c, chave=self.chave_b).status_code, 200)     # cada escritório tem a sua
        self.assertEqual(self.abuso[-1]['chave'], self.reg['id'])

    def test_cota_de_tokens_por_chave(self):
        c = self._cliente(ServicoAgentesFalso(tokens=8000))
        self.assertEqual([self._post(c).status_code for _ in range(3)], [200, 200, 429])  # 8.000 + 8.000 > 15.000
        self.assertIn('tokens', self._post(c).json()['detail'])

    def test_falha_cobra_o_gasto_estimado(self):
        c = self._cliente(ServicoAgentesFalso(falha=True))
        # cada falha desconta TOKENS_SEM_FINAL (6.000): 0, 6.000 e 12.000 cabem em 15.000; com 18.000, não
        self.assertEqual(3 * TOKENS_SEM_FINAL, 18000)
        self.assertEqual([self._post(c).status_code for _ in range(3)], [500, 500, 500])
        r = self._post(c)
        self.assertEqual(r.status_code, 429)
        self.assertIn('tokens', r.json()['detail'])

    def test_publico_invalido_e_tamanho(self):
        c = self._cliente()
        self.assertEqual(self._post(c, publico='juiz').status_code, 400)
        self.assertEqual(self._post(c, pergunta='oi').status_code, 400)

    def test_sem_chaves_configuradas_a_rota_nao_existe(self):
        c = TestClient(criar_app(ServicoAgentesFalso()))
        self.assertEqual(c.post('/v1/perguntar', json=self.PERGUNTA).status_code, 404)

    def test_motor_v36_nao_tem_api_dos_escritorios(self):
        c = self._cliente(ServicoV36Falso())
        self.assertEqual(self._post(c).status_code, 501)

    def test_pagina_nao_recebe_as_fontes_detalhadas(self):
        c = self._cliente()
        texto = c.post('/api/perguntar', json=self.PERGUNTA).text
        self.assertIn('"tipo": "final"', texto)
        self.assertNotIn('fontes_detalhe', texto)
        self.assertNotIn('trecho', texto)


if __name__ == '__main__':
    unittest.main()
