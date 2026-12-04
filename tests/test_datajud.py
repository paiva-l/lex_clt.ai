"""Cliente do DataJud (src/datajud/cliente.py), sem rede: número CNJ, tribunal, consultas, resumo e novas tentativas."""
import io
import json
import os
import unittest
import urllib.error
from unittest import mock

from src.datajud import cliente as dj

# Número real devolvido pela API pública (TRE-SP, 2026), usado para conferir o dígito verificador.
REAL = '0606576-20.2026.6.26.0000'


def numero(sequencial, ano, j, tr, origem):
    return f'{sequencial}-{dj.digito_verificador(sequencial, ano, j, tr, origem)}.{ano}.{j}.{tr}.{origem}'


class TestNumero(unittest.TestCase):
    def test_digito_verificador_de_numero_real(self):
        self.assertEqual(dj.normalizar_numero(REAL), '06065762020266260000')
        self.assertEqual(dj.normalizar_numero('06065762020266260000'), '06065762020266260000')

    def test_digito_errado_ou_formato_invalido(self):
        with self.assertRaises(dj.ErroDataJud):
            dj.normalizar_numero('0606576-21.2026.6.26.0000')
        with self.assertRaises(dj.ErroDataJud):
            dj.normalizar_numero('123')

    def test_formatar(self):
        self.assertEqual(dj.formatar_numero('06065762020266260000'), REAL)

    def test_tribunal_pelo_numero(self):
        casos = {('5', '02'): 'trt2', ('5', '00'): 'tst', ('5', '24'): 'trt24', ('4', '03'): 'trf3',
                 ('8', '26'): 'tjsp', ('8', '07'): 'tjdft', ('6', '26'): 'tre-sp', ('6', '07'): 'tre-dft',
                 ('6', '00'): 'tse', ('3', '00'): 'stj', ('7', '00'): 'stm', ('9', '13'): 'tjmmg',
                 ('1', '00'): None, ('5', '25'): None}
        for (j, tr), esperado in casos.items():
            with self.subTest(j=j, tr=tr):
                digitos = dj.normalizar_numero(numero('0001234', '2024', j, tr, '0001'))
                self.assertEqual(dj.tribunal_do_numero(digitos), esperado)

    def test_todos_os_tribunais_deduzidos_existem_na_lista(self):
        for j, faixa in (('4', range(1, 7)), ('5', range(0, 25)), ('6', range(0, 28)), ('8', range(1, 28))):
            for tr in faixa:
                digitos = dj.normalizar_numero(numero('0000001', '2020', j, f'{tr:02d}', '0000'))
                self.assertIn(dj.tribunal_do_numero(digitos), dj.ALIASES)

    def test_validar_tribunal(self):
        self.assertEqual(dj.validar_tribunal(' TRT2 '), 'trt2')
        self.assertEqual(dj.validar_tribunal('api_publica_tre-sp'), 'tre-sp')
        with self.assertRaises(dj.ErroDataJud):
            dj.validar_tribunal('stf')


class TestConsultas(unittest.TestCase):
    def test_pesquisa_com_filtros_e_paginacao(self):
        corpo = dj.consulta_pesquisa(classe_codigo=985, atualizado_desde='2026-01-01', tamanho=5, depois_de='[1700000000000]')
        self.assertEqual(corpo['size'], 5)
        self.assertEqual(corpo['query']['bool']['must'], [{'match': {'classe.codigo': 985}},
                                                          {'range': {'@timestamp': {'gte': '2026-01-01'}}}])
        self.assertEqual(corpo['search_after'], [1700000000000])
        self.assertEqual(corpo['sort'], [{'@timestamp': {'order': 'asc'}}])

    def test_pesquisa_exige_filtro_e_tamanho_valido(self):
        with self.assertRaises(dj.ErroDataJud):
            dj.consulta_pesquisa()
        with self.assertRaises(dj.ErroDataJud):
            dj.consulta_pesquisa(classe_codigo=1, tamanho=1000)

    def test_resumo_ordena_e_corta_movimentos(self):
        fonte = {'numeroProcesso': '06065762020266260000', 'tribunal': 'TRE-SP', 'grau': 'G2',
                 'classe': {'codigo': 11529, 'nome': 'Classe'}, 'assuntos': [{'codigo': 1, 'nome': 'A'}],
                 'orgaoJulgador': {'codigo': 43188, 'nome': 'Órgão'}, 'nivelSigilo': 0,
                 'movimentos': [{'dataHora': '2026-09-20T14:05:16.000Z', 'codigo': 26, 'nome': 'Distribuição',
                                 'complementosTabelados': [{'nome': 'sorteio'}]},
                                {'dataHora': '2026-10-01T10:00:00.000Z', 'codigo': 51, 'nome': 'Conclusão'}]}
        r = dj.resumir_processo(fonte, max_movimentos=1)
        self.assertEqual(r['numero'], REAL)
        self.assertEqual((r['total_movimentos'], [m['nome'] for m in r['movimentos']]), (2, ['Conclusão']))
        self.assertEqual(dj.resumir_processo(fonte)['movimentos'][1]['complementos'], ['sorteio'])


class _Resposta(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _http(codigo, retry_after=None):
    cabecalhos = {'Retry-After': retry_after} if retry_after else {}
    return urllib.error.HTTPError('https://x', codigo, 'erro', cabecalhos, None)


class Abridor:
    """`urlopen` falso: devolve, em ordem, exceções ou dicionários (como JSON)."""

    def __init__(self, *respostas):
        self.respostas, self.pedidos = list(respostas), []

    def __call__(self, pedido, timeout=None):
        self.pedidos.append(pedido)
        item = self.respostas.pop(0)
        if isinstance(item, Exception):
            raise item
        return _Resposta(json.dumps(item).encode('utf-8'))


class TestCliente(unittest.TestCase):
    def novo(self, *respostas):
        self.esperas = []
        self.abridor = Abridor(*respostas)
        return dj.ClienteDataJud(chave='chave-teste', abrir=self.abridor, dormir=self.esperas.append)

    def test_sem_chave(self):
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaisesRegex(dj.ErroDataJud, 'DATAJUD_API_KEY'):
            dj.ClienteDataJud()

    def test_buscar_processo_deduz_tribunal_e_manda_chave(self):
        c = self.novo({'hits': {'hits': [{'_source': {'numeroProcesso': '06065762020266260000', 'movimentos': []}}]}})
        r = c.buscar_processo(REAL)
        pedido = self.abridor.pedidos[0]
        self.assertTrue(pedido.full_url.endswith('/api_publica_tre-sp/_search'))
        self.assertEqual(pedido.get_header('Authorization'), 'APIKey chave-teste')
        self.assertEqual(json.loads(pedido.data)['query'], {'match': {'numeroProcesso': '06065762020266260000'}})
        self.assertEqual((r['tribunal_consultado'], r['encontrados']), ('tre-sp', 1))

    def test_tenta_de_novo_no_429_e_no_504(self):
        c = self.novo(_http(429, retry_after='2'), _http(504), {'hits': {'hits': []}})
        self.assertEqual(c.buscar_processo(REAL)['encontrados'], 0)
        self.assertEqual(self.esperas, [2.0, dj.ESPERAS[1]])

    def test_desiste_depois_das_tentativas(self):
        c = self.novo(*[_http(429)] * (len(dj.ESPERAS) + 1))
        with self.assertRaisesRegex(dj.ErroDataJud, 'limita a taxa'):
            c.buscar_processo(REAL)

    def test_chave_recusada_nao_repete(self):
        c = self.novo(_http(401))
        with self.assertRaisesRegex(dj.ErroDataJud, 'DATAJUD_API_KEY'):
            c.buscar_processo(REAL)
        self.assertEqual(self.esperas, [])

    def test_pesquisa_devolve_proxima_pagina(self):
        hits = [{'_source': {'numeroProcesso': '1'}, 'sort': [10]}, {'_source': {'numeroProcesso': '2'}, 'sort': [20]}]
        c = self.novo({'hits': {'total': {'value': 10000, 'relation': 'gte'}, 'hits': hits}})
        r = c.pesquisar_processos('trt2', tamanho=2, classe_codigo=985)
        self.assertEqual((r['total'], r['total_e_minimo'], r['proxima_pagina']), (10000, True, '[20]'))


if __name__ == '__main__':
    unittest.main()
