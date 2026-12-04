"""Testes do Agente de Explicação Processual (src/consulta_processual/explicacao.py), sem rede."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.consulta_processual import explicacao as ex  # noqa: E402
from src.consulta_processual.servico import ServicoConsultaProcessual  # noqa: E402
from tests.test_consulta_processual import NUM, ChamadorFalso, agente, mov, processo  # noqa: E402

HISTORICO = [   # na ordem em que chegam do DataJud (qualquer ordem: o agente de consulta ordena)
    mov('2024-03-01T09:00:00Z', 'Distribuição', 26) | {'complementos': ['sorteio']},
    mov('2024-03-02T10:00:00Z', 'Audiência', 970) | {'complementos': ['designada', 'Inicial']},
    mov('2024-03-10T10:00:00Z', 'Juntada', 85) | {'complementos': ['Petição']},
    mov('2024-04-05T10:00:00Z', 'Audiência', 970) | {'complementos': ['redesignada', 'Inicial']},
    mov('2024-06-20T10:00:00Z', 'Audiência', 970) | {'complementos': ['realizada', 'Inicial']},
    mov('2024-07-01T10:00:00Z', 'Conclusão', 51) | {'complementos': ['para julgamento']},
    mov('2024-08-15T10:00:00Z', 'Procedência em Parte', 221),
    mov('2024-08-30T10:00:00Z', 'Recurso Ordinário', 1),
    mov('2024-09-10T10:00:00Z', 'Remessa', 123) | {'complementos': ['em grau de recurso']},
    mov('2026-11-25T10:00:00Z', 'Juntada', 85) | {'complementos': ['Petição']},
]


def consultar(movimentos, tipo='ultima_movimentacao', cliente=None):
    obj = agente(ChamadorFalso([processo(movimentos=movimentos)])).consultar(NUM, intencao={'tipo': tipo, 'campos': []})
    return obj, ex.explicar(obj, cliente)


class TestCatalogo(unittest.TestCase):
    def cat(self, nome, *complementos):
        return ex.classificar({'nome': nome, 'complementos': list(complementos)})[0]

    def test_categorias(self):
        casos = {('Audiência', 'designada', 'Una'): 'audiencia_designada', ('Audiência', 'redesignada'): 'audiencia_redesignada',
                 ('Audiência', 'não-realizada'): 'audiencia_nao_realizada', ('Audiência', 'realizada'): 'audiencia_realizada',
                 ('Audiência designada',): 'audiencia_designada', ('Sentença proferida',): 'sentenca',
                 ('Procedência em Parte',): 'sentenca', ('Improcedência',): 'sentenca',
                 ('Extinção da execução ou do cumprimento da sentença',): 'execucao',
                 ('Transitado em Julgado',): 'transito_em_julgado', ('Homologação de Transação',): 'acordo',
                 ('Não-Provimento',): 'acordao', ('Recurso Ordinário',): 'recurso', ('Conclusão',): 'conclusao',
                 ('Baixa Definitiva',): 'baixa', ('Definitivo',): 'arquivamento', ('Desarquivamento',): 'desarquivamento',
                 ('Expedição de alvará',): 'alvara', ('Juntada', 'Petição'): 'juntada', ('Qualquer coisa',): 'outro'}
        for (nome, *compl), esperado in casos.items():
            self.assertEqual(self.cat(nome, *compl), esperado, nome)

    def test_formato_real_do_trt2(self):
        """Amostra real (TRT-2, 2026-12-03): o tipo da audiência vem no nome e a situação no complemento."""
        def aud(nome, codigo, situacao):
            return {'nome': nome, 'codigo': codigo, 'complementos': ['Juiz(a)', situacao], 'situacao_audiencia': situacao}
        self.assertEqual(ex.classificar(aud('de Instrução', 12749, 'designada'))[:2],
                         ('audiencia_designada', 'Audiência de instrução designada'))
        self.assertEqual(ex.classificar(aud('Inicial', 12747, 'cancelada'))[:2], ('audiencia_cancelada', 'Audiência inicial cancelada'))
        self.assertEqual(ex.classificar(aud('de Julgamento', 12751, 'realizada'))[0], 'audiencia_realizada')
        self.assertNotEqual(ex.classificar({'nome': 'de Julgamento', 'codigo': 12751, 'complementos': []})[0], 'sentenca')
        for nome, esperado in (('A depender do julgamento de outra causa, de outro juízo ou declaração incidente', 'suspensao'),
                               ('Sem efeito suspensivo', 'efeito_recurso'), ('Cumprimento de Levantamento da Suspensão', 'retomada'),
                               ('Remessa para o CEJUSC ou Centros de Conciliação/Mediação', 'envio_conciliacao'),
                               ('Não-Acolhimento de Embargos de Declaração', 'embargos_julgados'),
                               ('Outras Decisões', 'decisao'), ('Gratuidade da Justiça', 'gratuidade'),
                               ('Ato ordinatório', 'ato_ordinatorio'), ('Julgamento em Diligência', 'julgamento_em_diligencia'),
                               ('Prescrição intercorrente (art. 921, § 4º, CPC)', 'sentenca'), ('Mero expediente', 'despacho'),
                               ('Disponibilização no Diário da Justiça Eletrônico', 'publicacao'), ('Decurso de Prazo', 'prazo')):
            self.assertEqual(self.cat(nome), esperado, nome)

    def test_relacoes_por_tipo_de_audiencia_no_formato_real(self):
        def aud(data, nome, codigo, situacao):
            return mov(data, nome, codigo) | {'complementos': ['Juiz(a)', situacao]}
        movs = [aud('2024-03-02T10:00:00Z', 'Inicial', 12747, 'designada'),
                aud('2024-04-10T10:00:00Z', 'Inicial', 12747, 'realizada'),
                aud('2024-04-10T11:00:00Z', 'de Instrução', 12749, 'designada'),
                aud('2024-06-01T10:00:00Z', 'de Instrução', 12749, 'cancelada'),
                aud('2024-06-02T10:00:00Z', 'de Instrução', 12749, 'designada')]
        processos = [processo(movimentos=movs)]
        for p in processos:      # o cliente do DataJud traz o tipo de cada complemento
            for m in p['movimentos']:
                m['complementos_detalhados'] = [{'tipo': 'dirigida_por', 'nome': 'Juiz(a)'},
                                                {'tipo': 'situacao_da_audiencia', 'nome': m['complementos'][1]}]
        obj = agente(ChamadorFalso(processos)).consultar(NUM, intencao={'tipo': 'ultima_movimentacao', 'campos': []})
        textos = [r['texto'] for r in ex.explicar(obj)['relacoes']]
        self.assertEqual(textos[0], 'A audiência inicial marcada no registro de 02/03/2024 foi realizada (registro de 10/04/2024).')
        self.assertEqual(textos[1], 'A audiência de instrução marcada no registro de 10/04/2024 foi cancelada (registro de 01/06/2024).')
        self.assertTrue(textos[2].startswith('Há uma audiência de instrução marcada (registro de 02/06/2024)'))

    def test_conclusao_nao_e_fim_do_processo(self):
        self.assertIn('não quer dizer que o processo terminou', ex.classificar({'nome': 'Conclusão', 'complementos': []})[2])


class TestExplicacao(unittest.TestCase):
    def setUp(self):
        self.obj, self.e = consultar(HISTORICO)
        self.ids = {m['id']: m for m in self.obj['evidencia']['historico']}

    def ref(self, rid):
        m = self.ids[rid]
        return m['nome'], m['data_exibicao']

    def test_ultima_movimentacao(self):
        u = self.e['ultima']
        self.assertEqual((u['id'], u['data_exibicao'], u['nome'], u['categoria']), ('M10', '25/11/2026', 'Juntada', 'juntada'))
        self.assertIn('anexado', u['significado'])

    def test_linha_do_tempo_so_com_eventos_relevantes_em_ordem(self):
        rotulos = [x['rotulo'] for x in self.e['linha_do_tempo']]
        self.assertEqual(rotulos, ['Distribuição', 'Audiência designada', 'Audiência redesignada', 'Audiência realizada',
                                   'Sentença', 'Recurso', 'Remessa'])
        self.assertEqual(self.e['linha_do_tempo'][1]['nome'], 'Audiência (designada, Inicial)')

    def test_designada_e_redesignada_viram_alteracao_de_agendamento(self):
        alteracao = self.e['relacoes'][0]
        self.assertIn('teve o agendamento alterado', alteracao['texto'])
        self.assertIn('nova data não consta', alteracao['texto'])
        self.assertEqual([self.ref(r)[0] for r in alteracao['refs']], ['Audiência', 'Audiência'])
        self.assertEqual([self.ref(r)[1] for r in alteracao['refs']], ['02/03/2024', '05/04/2024'])
        self.assertIn('foi realizada', self.e['relacoes'][1]['texto'])

    def test_nova_data_quando_consta(self):
        movs = [mov('2024-03-02T10:00:00Z', 'Audiência') | {'complementos': ['designada']},
                mov('2024-04-05T10:00:00Z', 'Audiência') | {'complementos': ['redesignada', 'para 12/05/2024 às 10h']}]
        _, e = consultar(movs)
        self.assertIn('A nova data informada é 12/05/2024', e['relacoes'][0]['texto'])
        self.assertIn('para 12/05/2024', e['relacoes'][1]['texto'])         # e continua pendente

    def test_sentenca_com_resultado_pelo_nome_e_recurso_depois(self):
        sentenca = next(a for a in self.e['permitem_concluir'] if a['texto'].startswith('Houve uma sentença'))
        self.assertIn('procedente em parte', sentenca['texto'])
        self.assertIn('é preciso ler a sentença', sentenca['texto'])
        self.assertEqual(self.ref(sentenca['refs'][0]), ('Procedência em Parte', '15/08/2024'))
        self.assertTrue(any('houve registro de recurso' in r['texto'] for r in self.e['relacoes']))
        self.assertTrue(any('sem registro posterior do julgamento' in a['texto'] for a in self.e['permitem_concluir']))

    def test_sentenca_sem_resultado_no_nome(self):
        _, e = consultar([mov('2024-08-15T10:00:00Z', 'Sentença proferida')])
        texto = e['permitem_concluir'][0]['texto']
        self.assertIn('Houve uma sentença', texto)
        self.assertIn('Para saber o resultado ou os fundamentos, é preciso o conteúdo da decisão', texto)

    def test_sem_sentenca_e_conclusao_recente(self):
        _, e = consultar([mov('2024-03-01T09:00:00Z', 'Distribuição'), mov('2024-04-01T09:00:00Z', 'Conclusão')])
        textos = [a['texto'] for a in e['permitem_concluir']]
        self.assertTrue(any('aguarda uma providência' in t for t in textos))
        self.assertIn('Não consta sentença nem acordo entre as movimentações retornadas.', textos)

    def test_toda_afirmacao_aponta_para_movimentacoes_existentes(self):
        afirmacoes = self.e['resumo'] + self.e['relacoes'] + self.e['permitem_concluir']
        for a in afirmacoes:
            for r in a['refs']:
                self.assertIn(r, self.ids)
                # a data da movimentação citada aparece na afirmação ou na própria movimentação ligada
            self.assertTrue(a['refs'] or a['texto'].startswith('Não consta'), a['texto'])

    def test_sem_historico_nao_ha_explicacao(self):
        obj = agente(ChamadorFalso([])).consultar(NUM, intencao={'tipo': 'ultima_movimentacao', 'campos': []})
        self.assertIsNone(ex.explicar(obj))
        obj = agente(ChamadorFalso(erro='HTTP 504')).consultar(NUM, intencao={'tipo': 'ultima_movimentacao', 'campos': []})
        self.assertIsNone(ex.explicar(obj))


class Cliente:
    modelo = 'falso'

    def __init__(self, texto):
        self.texto, self.mensagens = texto, None

    def chat(self, mensagens, opcoes, formato=None):
        self.mensagens = mensagens
        return self.texto, {'done_reason': 'stop'}


class TestResumoLLM(unittest.TestCase):
    def test_resumo_do_llm_aceito_com_referencias(self):
        c = Cliente('A movimentação mais recente, em 25/11/2026, foi a juntada de um documento [M10]. Houve uma sentença em '
                    '15/08/2024, e pelo nome do registro o pedido foi julgado procedente em parte [M7]. Depois houve recurso '
                    '[M7][M8].')
        _, e = consultar(HISTORICO, cliente=c)
        self.assertEqual(e['origem_resumo'], 'llm', e.get('problemas_resumo_llm'))
        self.assertEqual([f['refs'] for f in e['resumo']], [['M10'], ['M7'], ['M7', 'M8']])
        self.assertNotIn('[M', e['resumo'][0]['texto'])
        self.assertIn('AFIRMAÇÕES', c.mensagens[1]['content'])

    def test_resumo_do_llm_recusado(self):
        casos = {'Você ganhou a causa [M7].': 'resultado_fora_dos_dados',
                 'Houve sentença em 16/08/2024 [M7].': 'data_fora_dos_dados',
                 'Houve sentença [M99].': 'referencia_inexistente',
                 'Houve sentença em 15/08/2024.': 'sem_referencias',
                 'O processo vai terminar em breve [M10].': 'previsao'}
        for texto, problema in casos.items():
            _, e = consultar(HISTORICO, cliente=Cliente(texto))
            self.assertEqual(e['origem_resumo'], 'regras', texto)
            self.assertIn(problema, e['problemas_resumo_llm'], texto)

    def test_llm_fora_do_ar(self):
        class Quebrado:
            def chat(self, *a, **k):
                raise ConnectionError('fora')
        _, e = consultar(HISTORICO, cliente=Quebrado())
        self.assertEqual(e['origem_resumo'], 'regras')
        self.assertIn('ConnectionError', e['erro_resumo_llm'])


class TestCampo(unittest.TestCase):
    def test_tela_recebe_explicacao_e_dados_originais(self):
        registros = []
        s = ServicoConsultaProcessual(agente(ChamadorFalso([processo(movimentos=HISTORICO)])), registrar=registros.append)
        r = s.consultar(NUM, 'ultima_movimentacao')
        self.assertEqual(r['status'], 'dados_encontrados')
        self.assertEqual(len(r['movimentacoes']), 10)
        self.assertEqual(r['movimentacoes'][0], {'id': 'M10', 'data': '2026-11-25T10:00:00Z', 'data_exibicao': '25/11/2026',
                                                 'nome': 'Juntada', 'codigo': 85, 'complementos': ['Petição'], 'grau': 'G1',
                                                 'orgao_julgador': '10ª Vara do Trabalho de São Paulo'})
        self.assertEqual(r['explicacao']['ultima']['id'], 'M10')
        self.assertEqual(r['consulta']['via'], 'MCP')
        json.dumps(r)
        self.assertEqual(registros[0]['explicacao']['origem_resumo'], 'regras')
        self.assertNotIn(NUM, json.dumps(registros))

    def test_falha_ou_vazio_sem_explicacao(self):
        for chamador, status in ((ChamadorFalso(erro='HTTP 504'), 'falha_ferramenta'), (ChamadorFalso([]), 'sem_resultados')):
            r = ServicoConsultaProcessual(agente(chamador)).consultar(NUM)
            self.assertEqual((r['status'], r['explicacao'], r['movimentacoes']), (status, None, []))
            self.assertTrue(r['texto'])


if __name__ == '__main__':
    unittest.main()
