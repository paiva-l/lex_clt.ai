"""Motor de agentes (src/agentes), com busca e LLM falsas: fluxo, devoluções da Validação, limite de 2 fontes,
validador v3, fallback da LLM e eventos para a página."""
import json
import threading
import unittest

from src.agentes import llm as L
from src.agentes.analise import ExplicacaoLLM
from src.agentes.servico import ServicoAgentes
from src.agentes.validacao import com_fonte, motivo_por_regra, numeros_ausentes
from src.integracao.recuperacao import Configuracao

ART_477 = ('Art. 477. Na extinção do contrato de trabalho, o empregador deverá proceder à anotação na Carteira de '
           'Trabalho e Previdência Social, comunicar a dispensa aos órgãos competentes e realizar o pagamento das '
           'verbas rescisórias no prazo e na forma estabelecidos neste artigo.\n'
           '§ 6º A entrega ao empregado de documentos que comprovem a comunicação da extinção contratual aos órgãos '
           'competentes bem como o pagamento dos valores constantes do instrumento de rescisão ou recibo de quitação '
           'deverão ser efetuados até dez dias contados a partir do término do contrato.')
ART_487 = ('Art. 487. Não havendo prazo estipulado, a parte que, sem justo motivo, quiser rescindir o contrato deverá '
           'avisar a outra da sua resolução com a antecedência mínima de trinta dias aos que perceberem por quinzena '
           'ou mês, ou que tenham mais de 12 (doze) meses de serviço na empresa.')
SUMULA = 'Súmula 462 do TST. A circunstância de a relação de emprego ter sido reconhecida apenas em juízo não tem o condão de afastar a incidência da multa prevista no art. 477, § 8º, da CLT.'
EMENTA = 'EMENTA. VERBAS RESCISÓRIAS. ATRASO NO PAGAMENTO. Devida a multa do art. 477 da CLT quando as verbas rescisórias são pagas fora do prazo legal.'


def _unidades():
    clt = 'leis/consolidacao-das-leis-do-trabalho-clt.md'
    return [
        dict(fonte='legislacao', unidade='clt-477', texto=ART_477, escore=0.95,
             metadata=dict(artigo_ref='Art. 477', caminho_relativo=clt)),
        dict(fonte='legislacao', unidade='clt-487', texto=ART_487, escore=0.80,
             metadata=dict(artigo_ref='Art. 487', caminho_relativo=clt)),
        dict(fonte='jurisprudencia', unidade='trt10-1', texto=EMENTA, escore=0.70,
             metadata=dict(tribunal='TRT-10', processo_cnj='00001234520245100001', data_julgamento='2024-01-01')),
        dict(fonte='precedentes', unidade='sum-462', texto=SUMULA, escore=0.60,
             metadata=dict(nome_citacao='Súmula 462 do TST', tipo='sumula', situacao='vigente')),
    ]


class RecuperadorFalso:
    def __init__(self, vazio_na_primeira=False):
        self.consultas, self.vazio_na_primeira = [], vazio_na_primeira

    def buscar(self, pergunta, config=None):
        self.consultas.append(pergunta)
        if self.vazio_na_primeira and len(self.consultas) == 1:
            return [], {}
        return [dict(u) for u in _unidades()], {}


class ClienteFalso:
    """Responde pela primeira linha do prompt de sistema: Análise (uma resposta por chamada, na ordem), Comunicação
    (devolve as frases iguais) ou reformulação da consulta."""

    def __init__(self, analises, modelo='falso/principal', falha=None):
        self.analises, self.modelo, self.falha = list(analises), modelo, falha
        self.chamadas = []

    def chat(self, mensagens, opcoes, formato=None):
        sistema, usuario = mensagens[0]['content'], mensagens[1]['content']
        self.chamadas.append(sistema.split('\n', 1)[0][:40])
        if self.falha:
            raise self.falha
        if 'Agente de Análise' in sistema:
            frases = self.analises.pop(0)
            return json.dumps(dict(frases=[dict(texto=t, trecho=r) for t, r in frases])), dict(prompt_tokens=10)
        if 'Agente de Comunicação' in sistema:
            linhas = [x for x in usuario.split('FRASES:\n', 1)[1].splitlines() if x.strip()]
            frases = [dict(ordem=int(x.split('. ', 1)[0]), texto=x.split('. ', 1)[1]) for x in linhas]
            return json.dumps(dict(frases=frases)), {}
        return json.dumps(dict(consulta='verbas rescisórias prazo art. 477 CLT')), {}


PRAZO = 'O pagamento das verbas rescisórias deve ser efetuado até dez dias contados a partir do término do contrato.'
AVISO = 'O aviso prévio tem antecedência mínima de trinta dias para quem recebe por mês.'


def _servico(cliente, fallback=None, rec=None, **kw):
    registros = []
    s = ServicoAgentes(cliente, rec or RecuperadorFalso(), Configuracao(), fallback=fallback, trava=threading.Lock(),
                       registrar=registros.append, hoje=lambda: '2026-12-10', **kw)
    return s, registros


def _rodar(servico, pergunta='Em quanto tempo recebo as verbas rescisórias depois da demissão?'):
    eventos = list(servico.responder(pergunta))
    return eventos, eventos[-1]


class TestFluxo(unittest.TestCase):
    def test_resposta_aprovada_com_fonte_e_aviso_legal(self):
        servico, registros = _servico(ClienteFalso([[(PRAZO, 'T1')]]))
        eventos, final = _rodar(servico)
        self.assertEqual(final['status'], 'aprovada')
        self.assertIn('término do contrato [Fonte 1].', final['texto'])
        self.assertIn('não substitui a orientação', final['texto'])
        self.assertEqual(final['fontes'], [dict(numero=1, tipo='legislacao', rotulo='Art. 477 da CLT')])
        self.assertEqual([e['etapa'] for e in eventos if e['tipo'] == 'etapa'],
                         ['busca', 'redacao', 'comunicacao', 'validacao'])
        self.assertEqual(final['versao'], 'agentes-v1')

    def test_registro_sem_a_pergunta_nem_as_frases(self):
        servico, registros = _servico(ClienteFalso([[(PRAZO, 'T1')]]))
        _rodar(servico, 'Meu CPF é 123.456.789-09, em quanto tempo recebo as verbas rescisórias?')
        gravado = json.dumps(registros[0], ensure_ascii=False)
        self.assertNotIn('123.456', gravado)
        self.assertNotIn('dez dias', gravado)
        self.assertEqual(registros[0]['fontes'], ['clt-477'])
        self.assertEqual([m['de'] for m in registros[0]['rastro']],
                         ['triagem', 'pesquisa', 'analise', 'comunicacao', 'validacao'])

    def test_expansao_da_consulta_na_primeira_busca(self):
        rec = RecuperadorFalso()
        servico, _ = _servico(ClienteFalso([[(PRAZO, 'T1')]]), rec=rec)
        _rodar(servico)
        self.assertIn('extinção do contrato trabalho rescisão', rec.consultas[0])

    def test_triagem_desvia_sem_chamar_a_llm(self):
        cliente = ClienteFalso([])
        servico, _ = _servico(cliente)
        _, final = _rodar(servico, 'Qual é o andamento do meu processo no tribunal?')
        self.assertEqual(final['status'], 'fixa')
        self.assertIn('Consulta processual', final['texto'])
        self.assertEqual(cliente.chamadas, [])


class TestValidacao(unittest.TestCase):
    def test_numero_errado_volta_para_a_analise_e_a_reescrita_passa(self):
        errada = PRAZO.replace('dez dias', '30 dias')
        servico, registros = _servico(ClienteFalso([[(errada, 'T1')], [(PRAZO, 'T1')]]))
        eventos, final = _rodar(servico)
        self.assertEqual(final['status'], 'aprovada')
        self.assertIn('revisao', [e['etapa'] for e in eventos if e['tipo'] == 'etapa'])
        self.assertEqual(registros[0]['reescritas'], 1)
        devolucao = next(m for m in registros[0]['rastro'] if m['tipo'] == 'devolucao')
        self.assertIn('30 dias', devolucao['reprovadas'][0])

    def test_frase_que_segue_errada_sai_com_aviso(self):
        errada = PRAZO.replace('dez dias', '30 dias')
        servico, _ = _servico(ClienteFalso([[(PRAZO, 'T1'), (errada, 'T1')]] * 2))
        _, final = _rodar(servico)
        self.assertEqual(final['status'], 'aprovada')
        self.assertNotIn('30 dias', final['texto'])
        self.assertIn('1 frase(s) foram removidas', final['texto'])

    def test_validador_v3_barra_artigo_fora_das_fontes(self):
        fora = ('O pagamento das verbas rescisórias deve ser efetuado no prazo do art. 482 da CLT, contado a partir '
                'do término do contrato.')
        servico, registros = _servico(ClienteFalso([[(fora, 'T1')], [(PRAZO, 'T1')]]))
        _, final = _rodar(servico)
        devolucao = next(m for m in registros[0]['rastro'] if m['tipo'] == 'devolucao')
        self.assertIn('norma_fora_das_fontes', devolucao['reprovadas'][0])
        self.assertNotIn('482', final['texto'])

    def test_no_maximo_duas_fontes(self):
        sumula = 'O TST entende que a multa prevista no art. 477 incide mesmo quando a relação de emprego foi reconhecida apenas em juízo.'
        tres = [(PRAZO, 'T1'), (AVISO, 'T2'), (sumula, 'T4')]
        servico, _ = _servico(ClienteFalso([tres, tres]))
        _, final = _rodar(servico)
        self.assertEqual(len(final['fontes']), 2)
        self.assertNotIn('[Fonte 3]', final['texto'])
        self.assertIn('foram removidas', final['texto'])

    def test_sem_frase_com_fonte_faz_nova_busca(self):
        nada = [('Não encontrei fonte suficiente para responder.', None)]
        rec = RecuperadorFalso(vazio_na_primeira=True)
        cliente = ClienteFalso([nada, nada, [(PRAZO, 'T1')]])
        servico, registros = _servico(cliente, rec=rec)
        eventos, final = _rodar(servico)
        self.assertEqual(len(rec.consultas), 2)
        self.assertEqual(rec.consultas[1], 'verbas rescisórias prazo art. 477 CLT')
        self.assertEqual(registros[0]['novas_buscas'], 1)
        self.assertIn('busca_extra', [e['etapa'] for e in eventos if e['tipo'] == 'etapa'])
        self.assertEqual(final['status'], 'aprovada')

    def test_regras_dos_agentes(self):
        self.assertEqual(motivo_por_regra('Você deve entrar na Justiça.', ART_477), 'dá ordem à pessoa sobre o caso (aconselhamento)')
        self.assertEqual(motivo_por_regra(PRAZO, None), 'frase sem trecho de apoio')
        self.assertEqual(numeros_ausentes('O prazo é de 10 dias.', ART_477), [])  # "dez dias" por extenso no trecho
        self.assertEqual(numeros_ausentes('O prazo é de 5 dias.', ART_477), ['5 dias'])
        self.assertIn('sobreposição', motivo_por_regra('Ela recebe tudo junto.', ART_477))

    def test_com_fonte(self):
        self.assertEqual(com_fonte('O prazo é de 10 dias.', 2), 'O prazo é de 10 dias [Fonte 2].')
        self.assertEqual(com_fonte('O prazo é de 10 dias', 1), 'O prazo é de 10 dias [Fonte 1].')


class TestLLM(unittest.TestCase):
    def test_fallback_quando_o_principal_falha(self):
        principal = ClienteFalso([], falha=RuntimeError('HTTP 402'))
        fallback = ClienteFalso([[(PRAZO, 'T1')]], modelo='falso/fallback')
        servico, registros = _servico(principal, fallback=fallback)
        _, final = _rodar(servico)
        self.assertEqual(final['status'], 'aprovada')
        self.assertEqual(final['modelo'], 'falso/fallback')
        self.assertIn('HTTP 402', registros[0]['rastro'][2]['llm']['erro_principal'])

    def test_sem_llm_vai_a_resposta_segura(self):
        servico, registros = _servico(ClienteFalso([], falha=RuntimeError('HTTP 402')))
        _, final = _rodar(servico)
        self.assertEqual(final['status'], 'resposta_segura')
        self.assertIn('HTTP 402', registros[0]['erro'])

    def test_saida_fora_do_contrato_refaz_uma_vez(self):
        class Cliente:
            modelo, respostas = 'x', ['não é json', json.dumps(dict(frases=[dict(texto='a', trecho='T1')]))]

            def chat(self, mensagens, opcoes, formato=None):
                return self.respostas.pop(0), {}
        llm = L.LLMEstruturada(Cliente())
        self.assertEqual(llm.gerar('s', 'u', ExplicacaoLLM).frases[0].trecho, 'T1')
        self.assertEqual(llm.uso['falhas_esquema'], 1)

    def test_esquema_estrito(self):
        esquema = L.esquema_estrito(ExplicacaoLLM)
        item = esquema['properties']['frases']['items']
        self.assertFalse(esquema['additionalProperties'])
        self.assertEqual(item['required'], ['texto', 'trecho'])
        self.assertNotIn('$defs', json.dumps(esquema))
        self.assertNotIn('maxItems', json.dumps(esquema))


if __name__ == '__main__':
    unittest.main()
