"""Testes do Agente de Consulta Processual, sem rede: chamador falso e servidor MCP em processo."""
import importlib.util
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for caminho in (ROOT, ROOT / 'scripts'):
    if str(caminho) not in sys.path:
        sys.path.insert(0, str(caminho))

from src.consulta_processual import agente as ag  # noqa: E402
from src.consulta_processual import resposta as rp  # noqa: E402
from src.consulta_processual.ponte_mcp import ChamadorMCP, ErroFerramenta  # noqa: E402
from src.consulta_processual.servico import ServicoConsultaProcessual  # noqa: E402
from src.datajud.cliente import digito_verificador, formatar_numero  # noqa: E402
from src.integracao import guardrails as g  # noqa: E402
from src.integracao.geracao import RESPOSTAS_FIXAS  # noqa: E402

TEM_MCP = importlib.util.find_spec('mcp') is not None


def numero(sequencial='0001234', ano='2024', j='5', tr='02', origem='0001'):
    return formatar_numero(sequencial + digito_verificador(sequencial, ano, j, tr, origem) + ano + j + tr + origem)


NUM = numero()                                  # TRT-2
NUM_STF = numero(j='1', tr='00', origem='0000')
NUM_TJSP = numero(j='8', tr='26', origem='0100')           # Justiça Estadual
NUM_TRF3 = numero(j='4', tr='03', origem='6100')           # Justiça Federal
NUM_TST = numero(j='5', tr='00', origem='0000')
NUM_TRT24 = numero(j='5', tr='24', origem='0001')


def mov(data, nome, codigo=1):
    return {'data': data, 'codigo': codigo, 'nome': nome, 'complementos': []}


def processo(grau='G1', movimentos=(), **extra):
    base = {'numero': NUM, 'tribunal': 'TRT2', 'grau': grau,
            'classe': {'codigo': 985, 'nome': 'Ação Trabalhista - Rito Ordinário'},
            'assuntos': [{'codigo': 1, 'nome': 'Horas Extras'}],
            'orgao_julgador': {'codigo': 7, 'nome': '10ª Vara do Trabalho de São Paulo'},
            'data_ajuizamento': '2024-03-01T00:00:00.000Z', 'ultima_atualizacao': '2026-11-26T08:00:00.000Z',
            'sistema': 'PJe', 'formato': 'Eletrônico', 'nivel_sigilo': 0,
            'total_movimentos': len(movimentos), 'movimentos': list(movimentos)}
    return base | extra


class ChamadorFalso:
    nome_servidor = 'datajud'

    def __init__(self, processos=(), erro=None):
        self.processos, self.erro, self.chamadas = list(processos), erro, []

    def chamar(self, ferramenta, argumentos):
        self.chamadas.append((ferramenta, argumentos))
        if self.erro:
            raise ErroFerramenta(self.erro)
        return {'tribunal_consultado': argumentos['tribunal'], 'numero': argumentos['numero'],
                'encontrados': len(self.processos), 'processos': self.processos}


AGORA = lambda: datetime(2026, 12, 3, 14, 0, tzinfo=timezone.utc)  # noqa: E731


def agente(chamador, classificar=None):
    return ag.AgenteConsultaProcessual(chamador, classificar=classificar, agora=AGORA)


class TestIntencao(unittest.TestCase):
    def tipo(self, pergunta):
        return ag.intencao_por_regras(pergunta)['tipo']

    def test_ultima_movimentacao(self):
        for pergunta in ('Qual foi a última movimentação do meu processo?', 'Como está meu processo?',
                         'Teve alguma novidade no processo?', 'qual o andamento atual?', 'Qual a decisão mais recente?'):
            self.assertEqual(self.tipo(pergunta), 'ultima_movimentacao', pergunta)

    def test_listar_com_e_sem_quantidade(self):
        i = ag.intencao_por_regras('Quero ver as últimas 5 movimentações')
        self.assertEqual((i['tipo'], i['quantidade']), ('listar_movimentacoes', 5))
        i = ag.intencao_por_regras('Me mostra o histórico de andamentos')
        self.assertEqual((i['tipo'], i['quantidade']), ('listar_movimentacoes', ag.LISTA_PADRAO))
        self.assertEqual(ag.intencao_por_regras('as últimas três movimentações')['quantidade'], 3)
        self.assertEqual(ag.intencao_por_regras('as 500 movimentações mais recentes')['quantidade'], ag.LISTA_MAXIMA)

    def test_dados_do_processo(self):
        i = ag.intencao_por_regras('Em que vara está e quando foi ajuizado?')
        self.assertEqual((i['tipo'], i['campos']), ('dados_processo', ['orgao_julgador', 'data_ajuizamento']))
        self.assertEqual(ag.intencao_por_regras('Quais os dados do meu processo?')['campos'], list(ag.CAMPOS_GERAIS))

    def test_fora_do_alcance_e_combinado(self):
        i = ag.intencao_por_regras('Quem é o advogado da empresa e quanto vou receber?')
        self.assertEqual((i['tipo'], i['nao_atendidos']), ('fora_do_alcance', ['advogados', 'valores']))
        i = ag.intencao_por_regras('Qual a última movimentação e quem é o advogado?')
        self.assertEqual((i['tipo'], i['nao_atendidos']), ('ultima_movimentacao', ['advogados']))

    def test_indefinida(self):
        self.assertEqual(self.tipo(f'Processo {NUM}'), 'indefinida')


class TestGuardrailConsultaProcessual(unittest.TestCase):
    """Regras da consulta processual em src/integracao/guardrails.py."""

    def verificar(self, texto):
        return g.verificar_consulta_processual(texto)

    def test_regras_documentadas(self):
        self.assertEqual(len(g.REGRAS_CONSULTA_PROCESSUAL), 4)
        self.assertIn('20 dígitos', g.REGRAS_CONSULTA_PROCESSUAL[0])
        self.assertIn('não chama o DataJud', g.REGRAS_CONSULTA_PROCESSUAL[1])
        self.assertIn('por nome, por parte ou por pedaço do número', g.REGRAS_CONSULTA_PROCESSUAL[2])
        self.assertIn('Justiça do Trabalho', g.REGRAS_CONSULTA_PROCESSUAL[3])

    def test_regra_4_so_justica_do_trabalho(self):
        for num in (NUM_TST, NUM, NUM_TRT24):
            self.assertEqual(self.verificar(f'processo {num}').motivo, 'numero_completo', num)
        for num in (NUM_TJSP, NUM_TRF3, NUM_STF, numero(j='5', tr='25')):
            r = self.verificar(f'processo {num}')
            self.assertEqual((r.permitida, r.numero, r.motivo), (False, None, 'fora_da_justica_do_trabalho'), num)
            self.assertIn('só abrange processos da Justiça do Trabalho', r.mensagem)

    def test_regra_1_so_numero_completo_e_valido(self):
        digitos = NUM.replace('-', '').replace('.', '')
        for texto in (f'processo {NUM}.', f'nº {digitos}', f'repetido {NUM} e {digitos}', NUM.replace('.', ' ')):
            r = self.verificar(texto)
            self.assertEqual((r.permitida, r.numero, r.motivo), (True, digitos, 'numero_completo'), texto)
        errado = NUM[:8] + ('0' if NUM[8] != '0' else '1') + NUM[9:]
        for texto in (f'processo {errado}', 'processo 12345678901234567', NUM[:-1], NUM[:15]):
            r = self.verificar(texto)
            self.assertEqual((r.permitida, r.motivo), (False, 'numero_invalido'), texto)

    def test_regra_2_sem_numero_pede_o_numero(self):
        r = self.verificar('qual a última movimentação?')
        self.assertEqual((r.permitida, r.motivo), (False, 'numero_ausente'))
        self.assertIn('número completo', r.mensagem)
        self.assertEqual(self.verificar('cpf? não, tel 11-98765-4321').motivo, 'numero_ausente')

    def test_regra_3_sem_busca_por_nome_parte_ou_pedaco(self):
        for texto in ('Quero ver meus processos pelo CPF', 'busca pelo nome João da Silva',
                      'processos contra a empresa Acme', 'só tenho o começo do número: 0001234',
                      'meu CPF é 123.456.789-09', 'quais processos da empresa X?'):
            r = self.verificar(texto)
            self.assertEqual((r.permitida, r.motivo), (False, 'busca_nao_permitida'), texto)
            self.assertIn('não busca por nome', r.mensagem)
        self.assertEqual(self.verificar('o número é 0001234-56').motivo, 'numero_invalido')
        self.assertEqual(self.verificar('o número é 0001234-56.2024').motivo, 'numero_invalido')

    def test_varios_numeros(self):
        outro = numero(sequencial='0009999')
        r = self.verificar(f'{NUM} ou {outro}?')
        self.assertEqual((r.permitida, r.motivo, r.candidatos), (False, 'varios_numeros', [NUM, outro]))

    def test_resposta_fixa_de_consulta_individual_indica_o_campo_e_passa_no_validador(self):
        fixa = RESPOSTAS_FIXAS['consulta_individual']
        self.assertIn('campo Consulta processual', fixa)
        self.assertIn('número completo', fixa)
        entrada = g.verificar_entrada('Qual o andamento do meu processo?')
        self.assertEqual(entrada.acao, 'consulta_individual')
        for versao in ('v1', 'v3'):
            codigos = {a['codigo'] for a in g.verificar_saida(fixa, [], entrada, versao=versao).alertas}
            self.assertFalse(codigos & {'consulta_individual_sem_ressalva', 'consulta_individual_pede_dados'}, codigos)


class TestDatas(unittest.TestCase):
    def test_formatos(self):
        self.assertEqual(ag.interpretar_data('2026-11-25T10:00:00.000Z'), datetime(2026, 11, 25, 10))
        self.assertEqual(ag.interpretar_data('20261125103000'), datetime(2026, 11, 25, 10, 30))
        self.assertEqual(ag.interpretar_data('20261125'), datetime(2026, 11, 25))
        self.assertIsNone(ag.interpretar_data('ontem'))
        self.assertIsNone(ag.interpretar_data(None))


class TestAgente(unittest.TestCase):
    def test_ultima_movimentacao_junta_graus_e_ordena_por_data(self):
        g1 = processo('G1', [mov('2026-10-01T10:00:00.000Z', 'Conclusão'), mov('20261120090000', 'Despacho')])
        g2 = processo('G2', [mov('2026-11-25T15:30:00.000Z', 'Juntada de petição'), mov('sem data', 'Estranha')])
        chamador = ChamadorFalso([g1, g2])
        obj = agente(chamador).consultar(f'Qual foi a última movimentação do meu processo {NUM}?')
        self.assertEqual(obj['status'], 'dados_encontrados')
        m = obj['evidencia']['movimentacao']
        self.assertEqual((m['nome'], m['data_exibicao'], m['grau']), ('Juntada de petição', '25/11/2026', 'G2'))
        self.assertEqual(obj['evidencia']['movimentacoes_consideradas'], 3)
        self.assertEqual(chamador.chamadas, [('buscar_processo', {'numero': NUM, 'tribunal': 'trt2', 'max_movimentos': 200})])
        r = obj['registro']
        self.assertEqual((r['status_chamada'], r['registros_retornados'], r['movimentacoes_retornadas']), ('sucesso', 2, 4))
        self.assertEqual((r['fonte']['via'], r['fonte']['servidor'], r['fonte']['ferramenta']), ('MCP', 'datajud', 'buscar_processo'))
        self.assertIn('data mais recente', r['selecao'])
        self.assertTrue(any('sem data válida' in lim for lim in obj['limitacoes']))
        json.dumps(obj)     # o objeto é serializável

    def test_empate_na_data_mais_recente(self):
        p = processo('G1', [mov('2026-11-25T10:00:00Z', 'A'), mov('2026-11-25T10:00:00Z', 'B'), mov('2026-11-01T10:00:00Z', 'C')])
        obj = agente(ChamadorFalso([p])).consultar(f'última movimentação de {NUM}')
        self.assertEqual([e['nome'] for e in obj['evidencia']['empatadas']], ['B'])

    def test_listar_respeita_quantidade(self):
        movs = [mov(f'2026-11-{d:02d}T10:00:00Z', f'M{d}') for d in range(1, 13)]
        obj = agente(ChamadorFalso([processo(movimentos=movs)])).consultar(f'as últimas 3 movimentações de {NUM}')
        self.assertEqual([m['nome'] for m in obj['evidencia']['movimentacoes']], ['M12', 'M11', 'M10'])

    def test_dados_do_processo_e_campos_ausentes(self):
        p = processo(sistema=None)
        obj = agente(ChamadorFalso([p])).consultar(f'Em que vara e em que sistema corre o {NUM}?')
        self.assertEqual(obj['status'], 'dados_encontrados')
        self.assertEqual(obj['evidencia']['valores'][0]['orgao_julgador'], '10ª Vara do Trabalho de São Paulo')
        self.assertEqual(obj['evidencia']['campos_ausentes'], ['sistema'])
        obj = agente(ChamadorFalso([p])).consultar(f'Qual o sistema do {NUM}?')
        self.assertEqual(obj['status'], 'dados_insuficientes')

    def test_sem_movimentacoes_e_dados_insuficientes(self):
        obj = agente(ChamadorFalso([processo()])).consultar(f'última movimentação de {NUM}')
        self.assertEqual((obj['status'], obj['evidencia']['falta']), ('dados_insuficientes', 'movimentacoes'))

    def test_sem_resultados(self):
        obj = agente(ChamadorFalso([])).consultar(f'última movimentação de {NUM}')
        self.assertEqual((obj['status'], obj['registro']['status_chamada'], obj['registro']['registros_retornados']),
                         ('sem_resultados', 'sucesso', 0))

    def test_falha_da_ferramenta(self):
        obj = agente(ChamadorFalso(erro='HTTP 504')).consultar(f'última movimentação de {NUM}')
        self.assertEqual((obj['status'], obj['registro']['status_chamada'], obj['registro']['erro']),
                         ('falha_ferramenta', 'falha', 'HTTP 504'))
        self.assertEqual(obj['registro']['motivo_falha'], 'indisponivel')
        self.assertEqual(rp.texto_fixo(obj), rp.FALHA)

    def test_limite_de_pedidos_tem_mensagem_propria(self):
        erro = 'O DataJud não respondeu depois de 3 tentativas (HTTP 429). A API pública limita a taxa de pedidos.'
        obj = agente(ChamadorFalso(erro=erro)).consultar(f'última movimentação de {NUM}')
        self.assertEqual((obj['status'], obj['registro']['motivo_falha']), ('falha_ferramenta', 'limite'))
        self.assertEqual(rp.texto_fixo(obj), rp.LIMITE)
        self.assertEqual(rp.responder('p', obj, cliente=object())['texto'], rp.LIMITE)   # sem LLM na falha
        obj = agente(ChamadorFalso(erro='O DataJud recusou a chave (HTTP 401).')).consultar(f'última movimentação de {NUM}')
        self.assertEqual((obj['registro']['motivo_falha'], rp.texto_fixo(obj)), ('chave', rp.FALHA))

    def test_esclarecimentos_nao_chamam_a_ferramenta(self):
        casos = {'Qual foi a última movimentação do meu processo?': 'numero_ausente',
                 f'Processo {NUM}': 'intencao_indefinida',
                 f'{NUM} ou {numero(sequencial="0009999")}: última movimentação?': 'varios_numeros',
                 'Qual a última movimentação dos processos pelo meu CPF?': 'busca_nao_permitida'}
        for pergunta, motivo in casos.items():
            chamador = ChamadorFalso([processo()])
            obj = agente(chamador).consultar(pergunta)
            self.assertEqual((obj['status'], obj['orientacao']['motivo']), ('esclarecimento', motivo), pergunta)
            self.assertEqual((chamador.chamadas, obj['registro']['status_chamada']), ([], 'nao_realizada'))

    def test_fora_do_alcance(self):
        chamador = ChamadorFalso([processo()])
        obj = agente(chamador).consultar(f'Quem é o advogado no processo {NUM}?')
        self.assertEqual((obj['status'], obj['orientacao']['motivo']), ('fora_do_alcance', 'dado_nao_disponivel'))
        self.assertIn('os advogados', obj['orientacao']['mensagem'])
        for num in (NUM_STF, NUM_TJSP, NUM_TRF3):
            obj = agente(chamador).consultar(f'última movimentação do {num}')
            self.assertEqual((obj['status'], obj['orientacao']['motivo']), ('fora_do_alcance', 'fora_da_justica_do_trabalho'))
            self.assertEqual(rp.texto_fixo(obj), g.MENSAGENS_CONSULTA['fora_da_justica_do_trabalho'])
        self.assertEqual(chamador.chamadas, [])

    def test_processo_com_sigilo_nao_mostra_dados(self):
        registros = []
        p = processo(nivel_sigilo=1, movimentos=[mov('2026-11-25T10:00:00Z', 'Juntada de petição')])
        obj = agente(ChamadorFalso([p])).consultar(f'última movimentação de {NUM}')
        self.assertEqual((obj['status'], obj['orientacao']['motivo']), ('fora_do_alcance', 'processo_sigiloso'))
        self.assertIsNone(obj['evidencia'])
        self.assertEqual(obj['registro']['status_chamada'], 'sucesso')
        texto = rp.responder('p', obj, cliente=object())['texto']      # texto fixo, sem LLM
        self.assertEqual(texto, ag.MENSAGENS['processo_sigiloso'])
        self.assertNotIn('Juntada', texto)
        s = ServicoConsultaProcessual(agente(ChamadorFalso([p])), registrar=registros.append)
        r = s.consultar(NUM, 'listar_movimentacoes')
        self.assertEqual(r['status'], 'fora_do_alcance')
        self.assertNotIn('Juntada', json.dumps(r, ensure_ascii=False) + json.dumps(registros, ensure_ascii=False))
        # sigilo em só um dos graus também bloqueia
        obj = agente(ChamadorFalso([processo('G1'), processo('G2', nivel_sigilo=5)])).consultar(f'Quais os dados do meu processo {NUM}?')
        self.assertEqual(obj['orientacao']['motivo'], 'processo_sigiloso')

    def test_classificador_llm_so_quando_regras_nao_decidem(self):
        pedidos = []

        def classificar(pergunta):
            pedidos.append(pergunta)
            return {'tipo': 'listar_movimentacoes', 'quantidade': 2, 'campos': []}
        movs = [mov('2026-11-0%dT10:00:00Z' % d, f'M{d}') for d in range(1, 5)]
        obj = agente(ChamadorFalso([processo(movimentos=movs)]), classificar).consultar(f'O que rolou no {NUM}?')
        self.assertEqual((obj['intencao']['origem'], len(obj['evidencia']['movimentacoes'])), ('llm', 2))
        agente(ChamadorFalso([processo(movimentos=movs)]), classificar).consultar(f'última movimentação {NUM}')
        self.assertEqual(len(pedidos), 1)

    def test_classificador_com_erro_vira_esclarecimento(self):
        def quebra(_):
            raise ConnectionError('sem LLM')
        obj = agente(ChamadorFalso(), quebra).consultar(f'O que rolou no {NUM}?')
        self.assertEqual((obj['status'], obj['orientacao']['motivo']), ('esclarecimento', 'intencao_indefinida'))
        self.assertIn('ConnectionError', obj['intencao']['erro_classificador'])

    def test_classificador_llm_usa_o_cliente(self):
        class Cliente:
            def chat(self, mensagens, opcoes, formato=None):
                self.formato = formato
                return '{"tipo": "dados_processo", "quantidade": null, "campos": []}', {}
        c = Cliente()
        self.assertEqual(ag._validar_intencao_llm(ag.classificador_llm(c)('x'))['campos'], list(ag.CAMPOS_GERAIS))
        self.assertEqual(c.formato, ag.INTENCAO_SCHEMA)

    def test_pedido_combinado_registra_o_que_falta(self):
        p = processo(movimentos=[mov('2026-11-25T10:00:00Z', 'Juntada de petição')])
        obj = agente(ChamadorFalso([p])).consultar(f'Qual a última movimentação do {NUM} e quem é o advogado?')
        self.assertTrue(any('os advogados' in lim for lim in obj['limitacoes']))

    def test_registro_para_log_sem_numero_nem_evidencia(self):
        p = processo(movimentos=[mov('2026-11-25T10:00:00Z', 'Juntada de petição')])
        obj = agente(ChamadorFalso([p])).consultar(f'última movimentação de {NUM}')
        log = json.dumps(ag.registro_para_log(obj), ensure_ascii=False)
        self.assertNotIn(NUM, log)
        self.assertNotIn(NUM.replace('-', '').replace('.', ''), log)
        self.assertNotIn('Juntada', log)
        self.assertIn('numero_sha256', log)
        self.assertIn(NUM, json.dumps(obj))       # o original não muda


class TestResposta(unittest.TestCase):
    def objeto(self, movimentos=None, pergunta=None):
        p = processo(movimentos=movimentos or [mov('2026-11-25T10:00:00Z', 'Juntada de petição'),
                                               mov('2026-11-01T10:00:00Z', 'Conclusão')])
        return agente(ChamadorFalso([p])).consultar(pergunta or f'Qual foi a última movimentação do meu processo {NUM}?')

    def test_texto_fixo_da_ultima_movimentacao(self):
        texto = rp.texto_fixo(self.objeto())
        self.assertTrue(texto.startswith('A movimentação mais recente disponível na consulta foi “Juntada de petição”, '
                                         'em 25/11/2026 (G1). Consultei o DataJud pelo número do processo e selecionei a '
                                         'movimentação de data mais recente entre as retornadas.'))
        self.assertEqual(rp.conferir(texto, self.objeto()), [])

    def test_textos_fixos_dos_outros_status(self):
        self.assertIn('Tente de novo', rp.texto_fixo(agente(ChamadorFalso(erro='x')).consultar(f'última movimentação {NUM}')))
        self.assertEqual(rp.texto_fixo(agente(ChamadorFalso()).consultar(f'última movimentação {NUM}')), rp.SEM_RESULTADOS)
        self.assertIn('20 dígitos', rp.texto_fixo(agente(ChamadorFalso()).consultar('última movimentação?')))
        lista = rp.texto_fixo(self.objeto(pergunta=f'liste as movimentações do {NUM}'))
        self.assertIn('- 25/11/2026: “Juntada de petição”', lista)
        dados = rp.texto_fixo(self.objeto(pergunta=f'em que vara está o {NUM}?'))
        self.assertIn('órgão julgador: 10ª Vara do Trabalho de São Paulo', dados)

    def test_conferir_pega_data_numero_e_movimentacao_inventados(self):
        obj = self.objeto()
        self.assertIn('data_fora_do_resultado', rp.conferir('Foi “Juntada de petição”, em 27/11/2026.', obj))
        self.assertIn('movimentacao_ausente', rp.conferir('Houve uma sentença em 25/11/2026.', obj))
        self.assertIn('numero_fora_do_resultado',
                      rp.conferir(f'“Juntada de petição” em 25/11/2026 no {numero(sequencial="0009999")}.', obj))
        self.assertIn('previsao', rp.conferir('“Juntada de petição” em 25/11/2026; você vai ganhar.', obj))

    def test_responder_com_llm_e_queda_para_o_modelo_fixo(self):
        class Cliente:
            modelo = 'falso'

            def __init__(self, texto):
                self.texto, self.mensagens = texto, None

            def chat(self, mensagens, opcoes, formato=None):
                self.mensagens = mensagens
                return self.texto, {'modelo': 'falso', 'done_reason': 'stop'}
        obj = self.objeto()
        bom = Cliente('A última movimentação foi “Juntada de petição”, em 25/11/2026. Consultei o DataJud.')
        saida = rp.responder('pergunta', obj, bom)
        self.assertEqual((saida['origem'], saida['problemas']), ('llm', []))
        self.assertIn('RESULTADO DA CONSULTA', bom.mensagens[1]['content'])
        saida = rp.responder('pergunta', obj, Cliente('Foi uma sentença em 30/11/2026.'))
        self.assertEqual(saida['origem'], 'modelo_fixo')
        self.assertEqual(set(saida['problemas']), {'data_fora_do_resultado', 'movimentacao_ausente'})
        self.assertIn('“Juntada de petição”', saida['texto'])
        # esclarecimento não chama o LLM
        cliente = Cliente('qualquer')
        rp.responder('x', agente(ChamadorFalso()).consultar('última movimentação?'), cliente)
        self.assertIsNone(cliente.mensagens)


class TestCampoConsultaProcessual(unittest.TestCase):
    def servico(self, processos=(), registros=None):
        chamador = ChamadorFalso(processos)
        return ServicoConsultaProcessual(agente(chamador), registrar=registros.append if registros is not None else None), chamador

    def test_campo_com_numero_completo(self):
        registros = []
        p = processo(movimentos=[mov('2026-11-25T10:00:00Z', 'Juntada de petição')])
        s, chamador = self.servico([p], registros)
        r = s.consultar(NUM, 'ultima_movimentacao')
        self.assertEqual((r['status'], r['origem']), ('dados_encontrados', 'modelo_fixo'))
        self.assertIn('“Juntada de petição”, em 25/11/2026', r['texto'])
        self.assertEqual(len(chamador.chamadas), 1)
        self.assertEqual(registros[0]['intencao']['origem'], 'campo')
        self.assertNotIn(NUM, json.dumps(registros))

    def test_campo_aplica_as_regras(self):
        for numero_digitado, motivo in ((NUM[:-2], 'numero_invalido'), ('', 'numero_ausente'), ('João da Silva', 'numero_ausente'),
                                        ('123.456.789-09', 'busca_nao_permitida')):
            s, chamador = self.servico([processo()])
            r = s.consultar(numero_digitado, 'dados_processo')
            self.assertEqual(r['status'], 'esclarecimento', numero_digitado)
            self.assertEqual(chamador.chamadas, [], numero_digitado)
        with self.assertRaises(ValueError):
            self.servico()[0].consultar(NUM, 'partes')
        s, chamador = self.servico([processo()])
        r = s.consultar(NUM_TJSP, 'ultima_movimentacao')
        self.assertEqual((r['status'], chamador.chamadas), ('fora_do_alcance', []))
        self.assertIn('Justiça do Trabalho', r['texto'])

    def test_rota_da_api(self):
        from fastapi.testclient import TestClient
        from src.integracao.api import criar_app

        class Servico:
            def responder(self, pergunta):
                yield {}
        p = processo(movimentos=[mov('2026-11-25T10:00:00Z', 'Juntada de petição')])
        c = TestClient(criar_app(Servico(), consulta=self.servico([p])[0]))
        self.assertTrue(c.get('/saude').json()['consulta_processual'])
        r = c.post('/api/consultar_processo', json={'numero': NUM, 'tipo': 'listar_movimentacoes'})
        self.assertEqual(r.status_code, 200)
        self.assertIn('- 25/11/2026: “Juntada de petição”', r.json()['texto'])
        self.assertEqual(c.post('/api/consultar_processo', json={'numero': NUM, 'tipo': 'partes'}).status_code, 400)
        sem = TestClient(criar_app(Servico()))
        self.assertEqual(sem.post('/api/consultar_processo', json={'numero': NUM}).status_code, 503)
        self.assertIn('Consulta processual', sem.get('/').text)


@unittest.skipUnless(TEM_MCP, 'pacote mcp não instalado (requirements-mcp-datajud.txt)')
class TestPonteMCP(unittest.TestCase):
    """O agente chama o servidor MCP real do repositório, conectado em processo, com o cliente DataJud falso."""

    def setUp(self):
        import mcp_datajud
        self.srv = mcp_datajud
        self.anterior = mcp_datajud._cliente

    def tearDown(self):
        self.srv._cliente = self.anterior

    def test_agente_pelo_protocolo_mcp(self):
        recebidos = []

        class ClienteDataJudFalso:
            def buscar_processo(self, numero, tribunal, max_movimentos):
                recebidos.append((numero, tribunal, max_movimentos))
                return {'tribunal_consultado': tribunal, 'numero': numero, 'encontrados': 1,
                        'processos': [processo(movimentos=[mov('2026-11-25T10:00:00Z', 'Juntada de petição')])]}
        self.srv._cliente = ClienteDataJudFalso()
        obj = agente(ChamadorMCP(self.srv.servidor)).consultar(f'Qual foi a última movimentação do processo {NUM}?')
        self.assertEqual((obj['status'], obj['evidencia']['movimentacao']['nome']), ('dados_encontrados', 'Juntada de petição'))
        self.assertEqual(recebidos, [(NUM, 'trt2', 200)])

    def test_erro_do_datajud_vira_falha_da_ferramenta(self):
        from src.datajud.cliente import ErroDataJud

        class ClienteQuebrado:
            def buscar_processo(self, *a):
                raise ErroDataJud('O DataJud não respondeu depois de 3 tentativas (HTTP 429).')
        self.srv._cliente = ClienteQuebrado()
        with self.assertRaises(ErroFerramenta):
            ChamadorMCP(self.srv.servidor).chamar('buscar_processo', {'numero': NUM})
        obj = agente(ChamadorMCP(self.srv.servidor)).consultar(f'última movimentação {NUM}')
        self.assertEqual((obj['status'], obj['registro']['status_chamada']), ('falha_ferramenta', 'falha'))
        self.assertIn('HTTP 429', obj['registro']['erro'])

    def test_ferramenta_inexistente(self):
        with self.assertRaises(ErroFerramenta):
            ChamadorMCP(self.srv.servidor).chamar('nao_existe', {})


if __name__ == '__main__':
    unittest.main()
