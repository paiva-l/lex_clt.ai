"""Classificador do tipo da pergunta (processual × material) e rota da busca para os artigos de processo."""
import json
import math
import unittest
from unittest import mock

import numpy as np

from src.integracao import recuperacao as rc
from src.integracao import tipo_pergunta as tp

CLT, CPC = tp.CLT, tp.CPC


class TestModeloGravado(unittest.TestCase):
    def test_modelo_do_repositorio_abre_e_tem_o_formato_do_servico(self):
        dados = json.loads(tp.MODELO.read_text(encoding='utf-8'))
        self.assertEqual(dados['modelo'], 'bge_lr')
        self.assertTrue(dados['encoder'].startswith(f'{rc.MODELO}@{rc.REVISAO}'))
        self.assertEqual(len(dados['pesos']), 1024)
        self.assertGreaterEqual(dados['limiar'], 0.5)
        self.assertLess(dados['limiar'], 1.0)
        self.assertIsNotNone(tp.carregar())


class TestClassificador(unittest.TestCase):
    def modelo(self, limiar=0.6):
        return tp.Classificador(dict(versao='teste', limiar=limiar, encoder='x', pesos=[2.0, -1.0], intercepto=0.5))

    def test_probabilidade_e_a_logistica_do_produto_escalar(self):
        p = self.modelo().probabilidade(np.array([1.0, 0.5], dtype=np.float32))
        self.assertAlmostEqual(p, 1 / (1 + math.exp(-(0.5 + 2.0 - 0.5))), places=6)

    def test_so_roteia_acima_do_limiar(self):
        m = self.modelo(limiar=0.9)
        self.assertEqual(m.tipo([3.0, 0.0])[0], 'processual')     # z = 6.5
        self.assertIsNone(m.tipo([0.0, 0.0])[0])                   # z = 0.5 → 0.62, abaixo de 0.9

    def test_vetor_de_outro_tamanho_e_recusado(self):
        with self.assertRaises(ValueError):
            self.modelo().probabilidade([1.0, 2.0, 3.0])


class TestArtigoDeProcesso(unittest.TestCase):
    def test_partes_da_clt_e_cpc(self):
        self.assertTrue(tp.artigo_de_processo(dict(caminho_relativo=CLT, artigo_ref='Art. 897-A')))
        self.assertTrue(tp.artigo_de_processo(dict(caminho_relativo=CLT, artigo_ref='Art. 643')))
        self.assertTrue(tp.artigo_de_processo(dict(caminho_relativo=CPC, artigo_ref='Art. 1.003')))
        self.assertFalse(tp.artigo_de_processo(dict(caminho_relativo=CLT, artigo_ref='Art. 477')))
        self.assertFalse(tp.artigo_de_processo(dict(caminho_relativo=CLT, artigo_ref='Art. 911')))
        self.assertTrue(tp.artigo_de_processo(dict(caminho_relativo=CLT, artigo_ref='Art. 625-D')))
        self.assertFalse(tp.artigo_de_processo(dict(caminho_relativo=CLT, artigo_ref='Art. 625')))
        self.assertFalse(tp.artigo_de_processo(dict(caminho_relativo='leis/lei-8036-1990.md', artigo_ref='Art. 18')))
        self.assertFalse(tp.artigo_de_processo(None))


class _Falso(rc.Recuperador):
    """Recuperador sem banco: devolve 4 artigos, dois de direito material na frente."""
    ARTIGOS = [('a477', CLT, 'Art. 477'), ('a59', CLT, 'Art. 59'), ('a895', CLT, 'Art. 895'), ('c1003', CPC, 'Art. 1.003')]

    def __init__(self):
        self.reranker = None

    def vetor(self, pergunta):
        return np.array([1.0, 0.0], dtype=np.float32) if 'prazo' in pergunta else np.array([0.0, 1.0], dtype=np.float32)

    def candidatos_fonte(self, fonte, pergunta, config, vetor=None):
        return [dict(fonte=fonte, chunk_id=i, rrf=1.0 / i) for i in range(1, len(self.ARTIGOS) + 1)]

    def conteudo(self, candidatos):
        return [dict(c, texto='t', unidade=self.ARTIGOS[c['chunk_id'] - 1][0],
                     metadata=dict(caminho_relativo=self.ARTIGOS[c['chunk_id'] - 1][1],
                                   artigo_ref=self.ARTIGOS[c['chunk_id'] - 1][2])) for c in candidatos]

    def artigos(self, ids):
        return {}


def _config(**k):
    return rc.Configuracao(fontes=('legislacao',), usar_reranker=False, expandir_sinonimos=False,
                           entrega_por_fonte={'legislacao': 3}, **k)


class TestRotaDaBusca(unittest.TestCase):
    MODELO = tp.Classificador(dict(versao='teste', limiar=0.9, encoder='x', pesos=[5.0, -5.0], intercepto=0.0))

    def entregues(self, pergunta, **k):
        with mock.patch.object(tp, 'carregar', return_value=self.MODELO):
            unidades, diag = _Falso().buscar(pergunta, _config(**k))
        return [u['unidade'] for u in unidades], diag

    def test_sem_rota_a_ordem_e_a_do_ranking(self):
        ids, diag = self.entregues('qual o prazo do recurso?')
        self.assertEqual(ids, ['a477', 'a59', 'a895'])
        self.assertIsNone(diag['tipo_pergunta'])

    def test_auto_com_pergunta_processual_poe_os_artigos_de_processo_na_frente(self):
        ids, diag = self.entregues('qual o prazo do recurso?', extras={'priorizar_legislacao': 'auto'})
        self.assertEqual(ids, ['a895', 'c1003', 'a477'])
        self.assertEqual(diag['tipo_pergunta']['tipo'], 'processual')

    def test_auto_com_pergunta_material_nao_muda_nada(self):
        ids, diag = self.entregues('tenho direito a hora extra?', extras={'priorizar_legislacao': 'auto'})
        self.assertEqual(ids, ['a477', 'a59', 'a895'])
        self.assertIsNone(diag['tipo_pergunta']['tipo'])

    def test_auto_sem_modelo_nao_muda_nada(self):
        with mock.patch.object(tp, 'carregar', return_value=None):
            unidades, diag = _Falso().buscar('qual o prazo do recurso?', _config(extras={'priorizar_legislacao': 'auto'}))
        self.assertEqual([u['unidade'] for u in unidades], ['a477', 'a59', 'a895'])
        self.assertIsNone(diag['tipo_pergunta'])


if __name__ == '__main__':
    unittest.main()
