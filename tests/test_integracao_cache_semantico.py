"""Cache semântico da busca (src/integracao/cache_semantico.py), com um recuperador falso."""
import dataclasses
import sqlite3
import unittest

import numpy as np

from src.integracao import cache_semantico as cs
from src.integracao.recuperacao import Configuracao


def _vetor(*componentes):
    v = np.zeros(8, dtype=np.float32)
    for i, x in componentes:
        v[i] = x
    return v / np.linalg.norm(v)


VETORES = {
    'Tenho direito a hora extra?': _vetor((0, 1.0)),
    'Eu tenho direito a horas extras?': _vetor((0, 1.0), (1, 0.05)),            # quase igual
    'Doméstica tem direito a hora extra?': _vetor((0, 1.0), (1, 0.04)),         # quase igual, outro regime
    'Como funcionam as férias?': _vetor((2, 1.0)),
    'Fui demitido sem justa causa, recebo multa do FGTS?': _vetor((3, 1.0)),
    'Fui demitido por justa causa, recebo multa do FGTS?': _vetor((3, 1.0), (4, 0.02)),
}


class RecuperadorFalso:
    def __init__(self):
        self.buscas = 0
        self.conexao = 'conexao-falsa'

    def vetor(self, pergunta):
        return VETORES[pergunta]

    def buscar(self, pergunta, config=None):
        self.buscas += 1
        unidade = dict(fonte='legislacao', unidade=f'art-{self.buscas}', texto='Art. 59. …', escore=0.9, posicao_chunk=1,
                       metadata=dict(artigo_ref='Art. 59', caminho_relativo='clt.md'), chunks=[dict(texto='pesado')])
        return [unidade], dict(segundos=20.0, pergunta_busca=pergunta)


class TestAssinatura(unittest.TestCase):
    def test_regimes_diferentes(self):
        self.assertNotEqual(cs.assinatura('Doméstica tem direito a hora extra?'), cs.assinatura('Tenho direito a hora extra?'))
        self.assertIn('domestico', cs.assinatura('A diarista tem direito a férias?'))

    def test_justa_causa(self):
        self.assertEqual(cs.assinatura('Fui demitido sem justa causa'), 'sem_justa_causa')
        self.assertEqual(cs.assinatura('Fui demitido por justa causa'), 'justa_causa')

    def test_numeros(self):
        self.assertNotEqual(cs.assinatura('Trabalho 6 horas por dia, tenho intervalo?'),
                            cs.assinatura('Trabalho 8 horas por dia, tenho intervalo?'))

    def test_banco_de_horas_nao_e_bancario(self):
        self.assertNotIn('bancario', cs.assinatura('Como funciona o banco de horas?'))

    def test_parafrases_da_calibracao(self):
        """Achados da calibração de 2026-12-10: estas paráfrases tinham assinaturas diferentes."""
        self.assertEqual(cs.assinatura('Quando o 13º salário deve ser pago?'),
                         cs.assinatura('Qual o prazo para pagar o décimo terceiro salário?'))
        self.assertEqual(cs.assinatura('Posso ser demitido durante as férias?'),
                         cs.assinatura('A empresa pode me demitir enquanto estou de férias?'))
        self.assertIn('pedido_demissao', cs.assinatura('Eu me demiti, recebo multa do FGTS?'))
        self.assertIn('40%', cs.assinatura('A multa é de 40% do FGTS?'))

    def test_mesma_pergunta_com_outra_grafia(self):
        self.assertEqual(cs.assinatura('Tenho direito a hora extra?'), cs.assinatura('Eu tenho direito a horas extras?'))


class TestCache(unittest.TestCase):
    def setUp(self):
        self.rec = RecuperadorFalso()
        self.relogio = [1_000_000.0]
        self.cache = cs.CacheSemantico(':memory:', limiar=0.95, agora=lambda: self.relogio[0])
        self.proxy = cs.RecuperadorComCache(self.rec, self.cache)
        self.config = Configuracao()

    def test_pergunta_parecida_reaproveita_as_fontes(self):
        primeira, _ = self.proxy.buscar('Tenho direito a hora extra?', self.config)
        self.assertFalse(self.proxy.ultimo['acerto'])
        segunda, diag = self.proxy.buscar('Eu tenho direito a horas extras?', self.config)
        self.assertTrue(diag['cache']['acerto'])
        self.assertEqual(self.rec.buscas, 1)
        self.assertEqual([u['unidade'] for u in segunda], [u['unidade'] for u in primeira])
        self.assertNotIn('chunks', segunda[0])
        self.assertEqual(segunda[0]['metadata']['artigo_ref'], 'Art. 59')

    def test_regime_diferente_faz_a_busca(self):
        self.proxy.buscar('Tenho direito a hora extra?', self.config)
        self.proxy.buscar('Doméstica tem direito a hora extra?', self.config)
        self.assertEqual(self.rec.buscas, 2)

    def test_nova_busca_na_mesma_pergunta_nao_sobrescreve_a_anterior(self):
        """Duas buscas seguidas (como uma busca reformulada na mesma pergunta) viram duas entradas: a 2ª não pode
        tomar o lugar da 1ª, senão a pergunta geral receberia as fontes da doméstica."""
        self.proxy.buscar('Tenho direito a hora extra?', self.config)          # art-1, assinatura vazia
        self.proxy.buscar('Doméstica tem direito a hora extra?', self.config)  # art-2, assinatura 'domestico'
        self.assertEqual(self.cache.tamanho(), 2)
        geral, _ = self.proxy.buscar('Eu tenho direito a horas extras?', self.config)
        domestica, _ = self.proxy.buscar('Doméstica tem direito a hora extra?', self.config)
        self.assertEqual(self.rec.buscas, 2)
        self.assertEqual([u['unidade'] for u in geral], ['art-1'])
        self.assertEqual([u['unidade'] for u in domestica], ['art-2'])

    def test_justa_causa_faz_a_busca(self):
        self.proxy.buscar('Fui demitido sem justa causa, recebo multa do FGTS?', self.config)
        self.proxy.buscar('Fui demitido por justa causa, recebo multa do FGTS?', self.config)
        self.assertEqual(self.rec.buscas, 2)

    def test_pergunta_diferente_faz_a_busca(self):
        self.proxy.buscar('Tenho direito a hora extra?', self.config)
        self.proxy.buscar('Como funcionam as férias?', self.config)
        self.assertEqual(self.rec.buscas, 2)

    def test_outra_configuracao_nao_usa_o_cache(self):
        self.proxy.buscar('Tenho direito a hora extra?', self.config)
        outra = dataclasses.replace(self.config, entrega_por_fonte={**self.config.entrega_por_fonte, 'precedentes': 2})
        self.proxy.buscar('Tenho direito a hora extra?', outra)
        self.assertEqual(self.rec.buscas, 2)

    def test_entrada_vencida(self):
        self.proxy.buscar('Tenho direito a hora extra?', self.config)
        self.relogio[0] += (cs.VALIDADE_DIAS + 1) * 86400
        self.proxy.buscar('Tenho direito a hora extra?', self.config)
        self.assertEqual(self.rec.buscas, 2)

    def test_nao_guarda_o_texto_da_pergunta(self):
        self.proxy.buscar('Tenho direito a hora extra?', self.config)
        conteudo = ' '.join(str(x) for linha in self.cache.db.execute('SELECT * FROM entradas') for x in linha)
        self.assertNotIn('hora extra', conteudo)

    def test_limite_de_entradas(self):
        cache = cs.CacheSemantico(':memory:', max_entradas=2)
        for i, pergunta in enumerate(['Tenho direito a hora extra?', 'Como funcionam as férias?',
                                      'Fui demitido sem justa causa, recebo multa do FGTS?']):
            cache.guardar(pergunta, VETORES[pergunta], cs.assinatura(pergunta), 'x', [])
        self.assertEqual(cache.tamanho(), 2)

    def test_outros_atributos_passam_ao_recuperador(self):
        self.assertEqual(self.proxy.conexao, 'conexao-falsa')


class TestImpressao(unittest.TestCase):
    def test_muda_com_a_configuracao(self):
        c = Configuracao()
        self.assertEqual(cs.impressao(c), cs.impressao(Configuracao()))
        self.assertNotEqual(cs.impressao(c), cs.impressao(dataclasses.replace(c, cota_por_fonte=20)))


if __name__ == '__main__':
    unittest.main()
