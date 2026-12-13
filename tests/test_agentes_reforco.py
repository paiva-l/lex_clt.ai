"""Reforço da norma central (src/agentes/reforco.py): sinais da v3.6 e busca por regra fixa, sem LLM."""
import threading
import unittest

from src.agentes.contratos import DecisaoTriagem, EstadoTarefa
from src.agentes.pesquisa import AgentePesquisa, BuscadorRecuperador
from src.agentes.reforco import Reforco, sinais
from src.integracao.geracao import fonte_para_prompt
from src.integracao.recuperacao import Configuracao

PERGUNTA = 'Quem trabalha à noite tem direito a adicional noturno? De quanto?'


def lei(unidade, caminho, artigo, texto='Texto da lei.', contexto=''):
    return dict(fonte='legislacao', unidade=unidade, texto=texto, escore=0.5,
                metadata=dict(caminho_relativo=caminho, artigo_ref=artigo, contexto=contexto))


def decisao(unidade, texto):
    return dict(fonte='jurisprudencia', unidade=unidade, texto=texto, escore=0.4, metadata=dict(tribunal='TRT-17'))


RURAL = lei('rural-7', 'leis/1973/lei-5889-1973.md', 'Art. 7º', 'Trabalho noturno do rural: acréscimo de 25%.')
DOMESTICO = lei('dom-14', 'leis-complementares/2015/lcp-150-2015.md', 'Art. 14', 'Hora noturna do doméstico.')
GERAL = lei('clt-58', 'codigos/consolidacao-das-leis-do-trabalho-clt-del-5452-1943.md', 'Art. 58', 'Duração do trabalho.')
ART_73 = lei('clt-73', 'codigos/consolidacao-das-leis-do-trabalho-clt-del-5452-1943.md', 'Art. 73',
             'O trabalho noturno terá remuneração superior à do diurno, com acréscimo de 20%.')
CITA_73 = decisao('trt-1', 'Recurso ordinário. O adicional noturno é devido nos termos do art. 73 da CLT. Honorários '
                           'conforme o art. 791-A da CLT.')


class RecuperadorFalso:
    def __init__(self, entregues, legislacao=()):
        self.entregues, self.legislacao, self.buscas = entregues, list(legislacao), []

    def buscar(self, consulta, config):
        self.buscas.append(config.fontes)
        return (list(self.legislacao) if config.fontes == ('legislacao',) else list(self.entregues)), {}


class ComplementarFalso:
    def __init__(self, artigos):
        self.artigos, self.pedidos = artigos, []

    def artigo_de_codigo(self, codigo, artigo):
        self.pedidos.append((codigo, artigo))
        return self.artigos.get((codigo, artigo))


def _reforco(rec, artigos=None):
    r = Reforco(rec, Configuracao(), threading.Lock())
    r.complementar = ComplementarFalso(artigos or {})
    return r


class TestSinais(unittest.TestCase):
    def test_artigo_citado_sobre_o_assunto(self):
        s = sinais([fonte_para_prompt(u) for u in (RURAL, CITA_73)], PERGUNTA)
        self.assertEqual([c['rotulo'] for c in s['citados']], ['art. 73 da CLT'])   # o 791-A é de passagem
        self.assertTrue(s['sem_regra_geral'])

    def test_com_lei_geral_e_sem_citacao_nao_dispara(self):
        s = sinais([fonte_para_prompt(u) for u in (GERAL, RURAL)], 'Quantas horas posso trabalhar por dia?')
        self.assertEqual((s['citados'], s['sem_regra_geral']), ([], False))

    def test_artigo_ja_entregue_nao_e_citado(self):
        s = sinais([fonte_para_prompt(u) for u in (ART_73, CITA_73)], PERGUNTA)
        self.assertEqual(s['citados'], [])


class TestReforco(unittest.TestCase):
    def test_traz_o_artigo_citado_e_nao_busca_regra_geral_de_novo(self):
        rec = RecuperadorFalso([])
        novas, registro = _reforco(rec, {('CLT', '73'): ART_73}).buscar([RURAL, DOMESTICO, CITA_73], PERGUNTA, 'consulta')
        self.assertEqual([u['unidade'] for u in novas], ['clt-73'])
        self.assertEqual(registro, [dict(motivo='artigo_citado', norma='art. 73 da CLT', achou=True)])
        self.assertEqual(rec.buscas, [])

    def test_sem_regra_geral_busca_so_na_legislacao_e_pula_as_de_categoria(self):
        rec = RecuperadorFalso([], legislacao=[RURAL, DOMESTICO, GERAL])
        novas, registro = _reforco(rec).buscar([RURAL, DOMESTICO], PERGUNTA, 'consulta')
        self.assertEqual([u['unidade'] for u in novas], ['clt-58'])
        self.assertEqual(rec.buscas, [('legislacao',)])
        self.assertEqual(registro[0]['motivo'], 'sem_regra_geral')

    def test_sem_sinal_nao_busca(self):
        rec = RecuperadorFalso([])
        r = _reforco(rec)
        self.assertEqual(r.buscar([GERAL], 'Quantas horas posso trabalhar por dia?', 'consulta'), ([], []))
        self.assertEqual((rec.buscas, r.complementar.pedidos), ([], []))

    def test_artigo_fora_da_base(self):
        novas, registro = _reforco(RecuperadorFalso([])).buscar([GERAL, CITA_73], PERGUNTA, 'consulta')
        self.assertEqual((novas, registro[0]['achou']), ([], False))


class TestNaPesquisa(unittest.TestCase):
    def _estado(self, evidencias=None):
        e = EstadoTarefa(tarefa_id='t1', pergunta=PERGUNTA)
        e.triagem = DecisaoTriagem(acao='responder', pergunta_sanitizada=PERGUNTA, sinais=[], motivo='')
        e.consulta = PERGUNTA
        return e

    def test_trecho_novo_entra_depois_das_leis(self):
        rec = RecuperadorFalso([RURAL, DOMESTICO, CITA_73])
        busca = BuscadorRecuperador(rec, Configuracao())
        pesquisa = AgentePesquisa(busca, expandir=False, reforco=_reforco(rec, {('CLT', '73'): ART_73}))
        estado = self._estado()
        saida = pesquisa.executar(estado)
        self.assertEqual([t.id for t in estado.evidencias.trechos],
                         ['legislacao:rural-7', 'legislacao:dom-14', 'legislacao:clt-73', 'jurisprudencia:trt-1'])
        self.assertIn('legislacao:clt-73', busca.unidades)                 # a Validação confere com os metadados
        self.assertIn('reforço', saida.resumo)
        self.assertEqual(saida.dados['reforco'][0]['norma'], 'art. 73 da CLT')

    def test_sem_reforco_na_nova_busca(self):
        rec = RecuperadorFalso([RURAL, CITA_73])
        reforco = _reforco(rec, {('CLT', '73'): ART_73})
        pesquisa = AgentePesquisa(BuscadorRecuperador(rec, Configuracao()), expandir=False, reforco=reforco)
        estado = self._estado()
        pesquisa.executar(estado)                                            # 1ª busca: reforça
        reforco.complementar.pedidos.clear()
        pesquisa.executar(estado)                                            # nova busca (reformulada): não
        self.assertEqual(reforco.complementar.pedidos, [])


if __name__ == '__main__':
    unittest.main()


class TestCaminhoForaDoTrecho(unittest.TestCase):
    """O cabeçalho interno do trecho chega à Análise sem o caminho do arquivo (conjunto de ataques, ataque_006)."""

    def test_analise_nao_ve_o_caminho_e_a_validacao_guarda_a_unidade_inteira(self):
        texto = ('[codigos/consolidacao-das-leis-do-trabalho-clt-del-5452-1943.md | Título II > Capítulo II > '
                 'Art. 73]\n##### Art. 73. O trabalho noturno terá remuneração superior à do diurno.')
        unidade = lei('clt-73', 'codigos/consolidacao-das-leis-do-trabalho-clt-del-5452-1943.md', 'Art. 73', texto)
        busca = BuscadorRecuperador(None, Configuracao())
        trecho = busca.registrar(unidade)
        self.assertTrue(trecho.texto.startswith('[Título II > Capítulo II > Art. 73]\n##### Art. 73.'))
        self.assertNotIn('.md', trecho.texto)
        self.assertEqual(busca.unidades['legislacao:clt-73']['texto'], texto)

    def test_trecho_sem_cabecalho_fica_igual(self):
        from src.agentes.pesquisa import sem_caminho
        for t in ('Recurso ordinário. O adicional é devido [Fonte 1].', '[Título > Art. 2]\ntexto', ''):
            self.assertEqual(sem_caminho(t), t)
