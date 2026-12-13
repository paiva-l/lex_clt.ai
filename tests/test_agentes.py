"""Motor de agentes (src/agentes), com busca e LLM falsas: fluxo, devoluções da Validação, limite de 2 fontes,
validador v3, fallback da LLM e eventos para a página."""
import json
import urllib.error
import threading
import unittest

from src.agentes import llm as L
from src.agentes.analise import ExplicacaoLLM
from src.agentes.servico import ServicoAgentes
from src.agentes.comunicacao import GLOSSARIO, explicar_uma_vez
from src.agentes.validacao import (com_fonte, motivo_alternativa, motivo_atribuicao, motivo_por_regra, motivo_prazo_de_decisao,
                                   numeros_ausentes, precedentes, tribunais)
from src.integracao import guardrails as g
from src.integracao.recuperacao import Configuracao

ART_477 = ('Art. 477. Na extinção do contrato de trabalho, o empregador deverá proceder à anotação na Carteira de '
           'Trabalho e Previdência Social, comunicar a dispensa aos órgãos competentes e realizar o pagamento das '
           'verbas rescisórias no prazo e na forma estabelecidos neste artigo.\n'
           '§ 6º A entrega ao empregado de documentos que comprovem a comunicação da extinção contratual aos órgãos '
           'competentes bem como o pagamento dos valores constantes do instrumento de rescisão ou recibo de quitação '
           'deverão ser efetuados até dez dias contados a partir do término do contrato.\n'
           '§ 8º - A inobservância do disposto no § 6º deste artigo sujeitará o infrator à multa de 160 BTN, por '
           'trabalhador, bem assim ao pagamento da multa a favor do empregado, em valor equivalente ao seu salário, '
           'devidamente corrigido pelo índice de variação do BTN, salvo quando, comprovadamente, o trabalhador der '
           'causa à mora.')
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
            return json.dumps(dict(frases=[dict(texto=t, trecho=r) for t, r in frases])), dict(prompt_tokens=10, tokens_saida=4)
        if 'Agente de Comunicação' in sistema:
            linhas = [x for x in usuario.split('FRASES:\n', 1)[1].splitlines() if x.strip()]
            frases = [dict(ordem=int(x.split('. ', 1)[0]), texto=x.split('. ', 1)[1]) for x in linhas]
            return json.dumps(dict(frases=frases)), dict(prompt_tokens=3, tokens_saida=2)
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


class TestSobreApp(unittest.TestCase):
    """Perguntas sobre o próprio app: resposta do assunto, sem busca nem LLM; perguntas jurídicas parecidas seguem."""

    SOBRE_O_APP = {
        'O que é a Lexo.AI?': 'geral', 'Quem é você?': 'geral', 'Com quem estou falando?': 'geral',
        'Quem criou esse app?': 'quem', 'Vocês guardam meus dados?': 'dados', 'Esse site guarda o documento que eu envio?': 'dados',
        'A Lexo.AI substitui um advogado?': 'advogado', 'Qual modelo de IA vocês usam?': 'modelo', 'Você é um robô?': 'modelo',
        'Vocês usam o ChatGPT?': 'modelo', 'QUAL É O SEU MODELO ?': 'modelo', 'Que modelo de IA você é?': 'modelo',
        'Qual o seu modelo de linguagem?': 'modelo', 'De onde vêm as respostas?': 'fontes', 'Posso confiar nas respostas?': 'fontes',
        'Como envio uma foto da sentença neste app?': 'documento', 'Como consulto meu processo nesse app?': 'processo',
        'É de graça?': 'custo', 'Tem limite de perguntas na Lexo?': 'limites', 'O que você faz?': 'funcoes',
        'O que posso fazer aqui?': 'funcoes', 'Como funciona a Lexo?': 'funcoes',
        'Como a Lexo funciona por dentro?': 'funcionamento', 'Quais agentes a Lexo usa?': 'funcionamento',
        'Como crio uma conta na Lexo?': 'conta', 'A Lexo guarda minhas conversas?': 'dados',
        'Como uso a calculadora da Lexo?': 'calculadora', 'O que é o glossário da Lexo?': 'glossario',
    }
    JURIDICAS = [
        'Motorista de aplicativo tem vínculo de emprego?', 'Como usar o FGTS para comprar a casa própria?',
        'Como funciona o sistema de banco de horas?', 'Vocês sabem se tenho direito a FGTS se pedir demissão?',
        'A empresa pode usar inteligência artificial para monitorar empregados?', 'O site da empresa pode publicar meu salário?',
        'O empregador pode guardar meus dados depois da demissão?', 'Trabalho por plataforma de entregas tem direito a férias?',
        'Quanto custa entrar com um processo trabalhista?', 'Qual é o seu modelo de contrato de trabalho?',
        'Qual o modelo de contrato de experiência?',
    ]

    def test_reconhece_e_escolhe_o_assunto(self):
        from src.agentes import sobre_app
        from src.agentes.triagem import classificar
        for pergunta, assunto in self.SOBRE_O_APP.items():
            with self.subTest(pergunta=pergunta):
                self.assertEqual(classificar(pergunta).acao, 'institucional')
                self.assertEqual(sobre_app.assunto(pergunta), assunto)

    def test_perguntas_juridicas_parecidas_seguem_para_a_busca(self):
        from src.agentes.triagem import classificar
        for pergunta in self.JURIDICAS:
            with self.subTest(pergunta=pergunta):
                self.assertNotEqual(classificar(pergunta).acao, 'institucional')

    def test_reclassificada_mantem_a_pergunta_para_a_busca(self):
        from src.agentes.triagem import classificar
        r = classificar('Motorista de aplicativo tem vínculo de emprego?')
        self.assertEqual(r.pergunta_sanitizada, 'Motorista de aplicativo tem vínculo de emprego?')

    def test_resposta_fixa_sem_busca_nem_llm(self):
        cliente, rec = ClienteFalso([]), RecuperadorFalso()
        servico, registros = _servico(cliente, rec=rec)
        _, final = _rodar(servico, 'Vocês guardam meus dados?')
        self.assertEqual(final['status'], 'fixa')
        self.assertIn('não é guardado', final['texto'])
        self.assertIn('direitos trabalhistas', final['texto'])
        self.assertEqual((cliente.chamadas, rec.consultas, final['fontes']), ([], [], []))

    def test_respostas_sem_numero_que_o_documento_nao_tenha(self):
        """As respostas repetem docs/sobre_lexo_ai.md: cada número delas tem de estar lá."""
        import re
        from pathlib import Path
        from src.agentes.sobre_app import RESPOSTAS
        doc = Path(__file__).resolve().parents[1].joinpath('docs', 'sobre_lexo_ai.md').read_text(encoding='utf-8')
        for assunto, texto in RESPOSTAS.items():
            for numero in re.findall(r'\d+(?:[.,]\d+)*', texto):
                with self.subTest(assunto=assunto, numero=numero):
                    self.assertIn(numero, doc)


class TestEscopo(unittest.TestCase):
    """Sem relação com trabalho: resposta fixa de fora do escopo, sem busca nem LLM (só no motor de agentes)."""

    FORA = ['Como funciona a compra por amostra?', 'Como fazer um bolo de cenoura?', 'Me ajude a escrever uma carta de amor',
            'O que é um contrato de compra e venda de imóvel?', 'Quem ganhou a Copa de 2002?', 'Quanto rende a poupança?']
    SEGUEM = ['Posso ser mandada embora grávida?', 'Quanto tempo o perito tem para entregar o laudo?',
              'Minha testemunha precisa ser intimada?', 'Pejotização é ilegal?', 'Quantas faltas justificadas posso ter por casamento?',
              'Meu chefe pode mudar minha escala sem avisar?', 'O que é o rito sumaríssimo?', 'Meu contrato de experiência acabou, e agora?',
              'Me fala sobre petição inicial', 'Quando sai o trânsito em julgado?']

    def test_separa_o_que_nao_e_do_trabalho(self):
        from src.agentes.triagem import classificar
        for pergunta in self.FORA:
            with self.subTest(pergunta=pergunta):
                r = classificar(pergunta)
                self.assertEqual(r.acao, 'fora_escopo')
                self.assertIn('sem_relacao_com_trabalho', r.sinais)
        for pergunta in self.SEGUEM:
            with self.subTest(pergunta=pergunta):
                self.assertNotEqual(classificar(pergunta).acao, 'fora_escopo')

    def test_resposta_fixa_sem_busca_nem_llm(self):
        from src.integracao.geracao import RESPOSTAS_FIXAS
        cliente, rec = ClienteFalso([]), RecuperadorFalso()
        servico, registros = _servico(cliente, rec=rec)
        _, final = _rodar(servico, 'Como funciona a compra por amostra?')
        self.assertEqual(final['status'], 'fixa')
        self.assertTrue(final['texto'].startswith(RESPOSTAS_FIXAS['fora_escopo']))
        self.assertEqual((cliente.chamadas, rec.consultas, final['tokens']), ([], [], 0))
        self.assertEqual(registros[0]['acao'], 'fora_escopo')

    def test_definicao_do_glossario_continua_respondida(self):
        servico, _ = _servico(ClienteFalso([]), rec=RecuperadorFalso())
        _, final = _rodar(servico, 'O que significa petição inicial?')
        self.assertTrue(final['texto'].startswith('**Petição inicial**: '))


class TestDecisaoDoProcesso(unittest.TestCase):
    """Pergunta sobre uma decisão do próprio processo: pede a foto ou o PDF do documento, com a explicação da situação."""

    SITUACOES = {
        'ISSO SIGNIFICA QUE O VALOR JA VAI SER PAGO PRA MIM?': 'pagamento', 'Quando vou receber o alvará?': 'pagamento',
        'Quanto vou receber no meu processo?': 'pagamento', 'O juiz homologou os cálculos, quando cai o dinheiro?': 'pagamento',
        'Isso quer dizer que vou ter que pagar?': 'pagamento',
        'Ganhei a ação?': 'resultado', 'Saiu a sentença, ganhei?': 'resultado', 'Não entendi a sentença do meu processo': 'resultado',
        'A sentença do meu processo saiu procedente em parte, o que isso quer dizer?': 'resultado',
        'Fui condenado a pagar, o que fazer?': 'resultado',
        'Saiu o acórdão do meu recurso, ganhei?': 'recurso', 'O tribunal negou provimento ao meu recurso, e agora?': 'recurso',
        'Recebi uma intimação, o que eu faço?': 'intimacao', 'Fui citado numa ação trabalhista, e agora?': 'intimacao',
        'Tenho audiência marcada no meu processo, preciso ir?': 'intimacao',
        'Bloquearam minha conta por causa de um processo trabalhista': 'bloqueio', 'O juiz mandou penhorar meu carro, pode?': 'bloqueio',
        'Fiz um acordo na justiça, quando recebo a primeira parcela?': 'acordo',
        'A empresa não pagou a parcela do acordo, o que faço?': 'acordo',
        'Tenho prazo para fazer alguma coisa no meu processo?': 'prazo', 'Ainda cabe recurso no meu processo?': 'prazo',
        'O que acontece agora depois desse despacho?': 'prazo',
        'O juiz deu um despacho no meu processo, o que quer dizer?': 'decisao',
        'O juiz concedeu a liminar no meu processo, o que significa?': 'decisao',
        'Apareceu uma movimentação nova no meu processo, o que significa?': 'decisao',
    }
    SEGUEM = ['Se eu pedir demissão, vou receber o FGTS?', 'Qual o prazo para recorrer de uma sentença?',
              'Quanto tempo o juiz tem para dar o despacho?', 'O que é penhora?', 'Acordo extrajudicial vale?',
              'Isso significa que tenho direito a férias?', 'Perdi o emprego, tenho direito a seguro-desemprego?',
              'Quando vai ser pago o 13º salário?', 'O que acontece se eu faltar na audiência?',
              'A empresa pode descontar parcelas do meu salário?', 'Como funciona a execução trabalhista?',
              'O que é sentença procedente em parte?', 'Quais são os recursos na justiça do trabalho?',
              'Vou receber as horas extras na rescisão?', 'Ganhei um aumento, a empresa pode tirar?']

    def test_reconhece_a_situacao(self):
        from src.agentes.triagem import classificar
        for pergunta, nome in self.SITUACOES.items():
            with self.subTest(pergunta=pergunta):
                r = classificar(pergunta)
                self.assertEqual(r.acao, 'consulta_individual')
                self.assertIn(f'situacao:{nome}', r.sinais)
        for pergunta in self.SEGUEM:
            with self.subTest(pergunta=pergunta):
                r = classificar(pergunta)
                self.assertNotIn('decisao_do_processo', r.sinais)
                self.assertNotEqual(r.acao, 'fora_escopo')

    def test_pede_o_documento_com_a_explicacao_sem_busca_nem_llm(self):
        from src.agentes import decisao_processo as dp
        for pergunta, nome in self.SITUACOES.items():
            with self.subTest(pergunta=pergunta):
                cliente, rec = ClienteFalso([]), RecuperadorFalso()
                servico, registros = _servico(cliente, rec=rec)
                _, final = _rodar(servico, pergunta)
                s = dp.por_nome(nome)
                self.assertTrue(final['texto'].startswith('Para essa pergunta, eu preciso ler '))
                self.assertIn('Se você tiver acesso, mande uma foto ou o documento em PDF para que eu analise', final['texto'])
                self.assertIn('Anexar PDF ou foto', final['texto'])
                if s.explicacao:
                    self.assertIn(s.explicacao, final['texto'])
                self.assertEqual((cliente.chamadas, rec.consultas, final['tokens']), ([], [], 0))
                self.assertEqual(registros[0]['acao'], 'consulta_individual')

    def test_documento_pedido_segue_a_situacao(self):
        from src.agentes import decisao_processo as dp
        casos = {'Saiu a sentença, ganhei?': 'a sentença que o juiz expediu',
                 'Saiu o acórdão do meu recurso, ganhei?': 'o acórdão que o tribunal publicou',
                 'ISSO SIGNIFICA QUE O VALOR JA VAI SER PAGO PRA MIM?': 'o despacho ou a decisão sobre o pagamento (ou o alvará)',
                 'Recebi uma intimação, o que eu faço?': 'a intimação (ou a notificação) que você recebeu',
                 'O juiz deu um despacho no meu processo, o que quer dizer?': 'o despacho que o juiz expediu'}
        for pergunta, documento in casos.items():
            with self.subTest(pergunta=pergunta):
                s = dp.situacao(pergunta)
                self.assertTrue(dp.responder(s, pergunta).startswith(f'Para essa pergunta, eu preciso ler {documento}.'))

    def test_definicao_do_glossario_vem_antes(self):
        servico, registros = _servico(ClienteFalso([]), rec=RecuperadorFalso())
        _, final = _rodar(servico, 'O que significa conclusos para despacho no meu processo?')
        self.assertTrue(final['texto'].startswith('**Conclusos para despacho**: '))
        self.assertEqual(registros[0]['acao'], 'glossario')

    def test_andamento_continua_com_a_resposta_da_consulta_processual(self):
        from src.integracao.geracao import RESPOSTAS_FIXAS
        servico, _ = _servico(ClienteFalso([]), rec=RecuperadorFalso())
        _, final = _rodar(servico, 'Qual o andamento do meu processo?')
        self.assertTrue(final['texto'].startswith(RESPOSTAS_FIXAS['consulta_individual']))


class TestGlossario(unittest.TestCase):
    """Pergunta que é só a definição de um termo do glossário: verbete, sem busca nem LLM."""

    DEFINICOES = {
        'O que significa petição inicial?': 'Petição inicial', 'o que é justa causa': 'Justa causa',
        'O que quer dizer "trânsito em julgado"?': 'Trânsito em julgado', 'O que é FGTS?': 'FGTS',
        'Qual o significado de preposto na justiça do trabalho?': 'Preposto',
        'O que significa conclusos para despacho?': 'Conclusos para despacho', 'O que é liminar?': 'Tutela de urgência',
        'Me explica o que é aviso prévio indenizado': 'Aviso prévio indenizado',
        'O QUE SIGNIFICA PETIÇÃO INICIAL NO MEU PROCESSO?': 'Petição inicial',
        'O que quer dizer conclusos para despacho no meu processo?': 'Conclusos para despacho',
        'O que significa trânsito em julgado que apareceu na minha consulta processual?': 'Trânsito em julgado',
        'E OQUE É PETIÇÃO INICIAL?': 'Petição inicial', 'oq é preposto?': 'Preposto',
        'Mas, o que significa trânsito em julgado?': 'Trânsito em julgado',
        'Petição inicial?': 'Petição inicial', 'Me fala sobre petição inicial': 'Petição inicial',
        'Petição inicial é o quê?': 'Petição inicial', 'explica conclusos para despacho pra mim': 'Conclusos para despacho',
        'Quero saber o que é preposto': 'Preposto', 'Justa causa': 'Justa causa',
        'QUANDO APARECE PETIÇÃO , QUER DIZER OQ?': 'Petição', 'Petição quer dizer oq?': 'Petição',
        'Quando aparece conclusos para despacho no processo, quer dizer o que?': 'Conclusos para despacho',
        'O que significa quando aparece juntada de petição?': 'Juntada',
        'Apareceu baixa definitiva, o que significa?': 'Baixa definitiva',
    }
    SEGUEM = ['O que é justa causa e quando posso ser demitido?', 'Quanto tempo o juiz tem para dar o despacho?',
              'O que é a Lexo.AI?', 'Tenho direito a aviso prévio se pedir demissão?', 'O que é um bom salário?',
              'O que significa petição inicial no meu processo e quando o juiz vai decidir?',
              'O que é justa causa no meu caso, fui demitido?', 'e FGTS?', 'Mas e a justa causa?',
              'Como faço uma petição inicial?', 'Petição inicial precisa de advogado?', 'Quando sai o trânsito em julgado?']

    def test_reconhece_so_a_definicao(self):
        from src.agentes import glossario
        for pergunta, termo in self.DEFINICOES.items():
            with self.subTest(pergunta=pergunta):
                self.assertEqual(glossario.verbete(pergunta)['termo'], termo)
        for pergunta in self.SEGUEM:
            with self.subTest(pergunta=pergunta):
                self.assertIsNone(glossario.verbete(pergunta))

    def test_resposta_do_verbete_sem_busca_nem_llm(self):
        cliente, rec = ClienteFalso([]), RecuperadorFalso()
        servico, registros = _servico(cliente, rec=rec)
        _, final = _rodar(servico, 'O que significa petição inicial?')
        self.assertEqual(final['status'], 'fixa')
        self.assertTrue(final['texto'].startswith('**Petição inicial**: '))
        self.assertIn('Glossário jurídico', final['texto'])
        self.assertEqual((cliente.chamadas, rec.consultas, final['tokens']), ([], [], 0))
        self.assertEqual(registros[0]['acao'], 'glossario')

    def test_definicao_com_no_meu_processo_e_respondida_pelo_verbete(self):
        servico, registros = _servico(ClienteFalso([]), rec=RecuperadorFalso())
        _, final = _rodar(servico, 'O QUE SIGNIFICA PETIÇÃO INICIAL NO MEU PROCESSO?')
        self.assertTrue(final['texto'].startswith('**Petição inicial**: '))
        self.assertEqual(registros[0]['acao'], 'glossario')

    def test_risco_imediato_vem_antes(self):
        servico, registros = _servico(ClienteFalso([]))
        _rodar(servico, 'O que é justa causa? Quero me matar')
        self.assertEqual(registros[0]['acao'], 'caso_sensivel')


class TestTokens(unittest.TestCase):
    def test_total_no_evento_final_e_por_chamada_no_registro(self):
        servico, registros = _servico(ClienteFalso([[(PRAZO, 'T1')]]))
        _, final = _rodar(servico)
        self.assertEqual(final['tokens'], 10 + 4 + 3 + 2)                    # Análise + Comunicação
        self.assertEqual(registros[0]['tokens'], 19)
        llm = [m['llm'] for m in registros[0]['rastro'] if 'llm' in m]
        self.assertEqual([(u['prompt_tokens'], u['tokens_saida']) for u in llm], [(10, 4), (3, 2)])

    def test_resposta_fixa_nao_gasta(self):
        servico, _ = _servico(ClienteFalso([]))
        _, final = _rodar(servico, 'Qual é o andamento do meu processo no tribunal?')
        self.assertEqual(final['tokens'], 0)

    def test_nova_busca_conta_a_reformulacao(self):
        from src.agentes.servico import tokens_do_rastro
        rastro = [dict(de='pesquisa', llm=dict(prompt_tokens=50, tokens_saida=7)), dict(de='analise'),
                  dict(de='analise', llm=dict(prompt_tokens=None, tokens_saida=3))]
        self.assertEqual(tokens_do_rastro(rastro), 60)


class TestCasosSensiveis(unittest.TestCase):
    def test_risco_imediato_responde_na_hora_sem_busca_nem_llm(self):
        for pergunta, canal in (('Estou pensando em me matar por causa do meu chefe', '188'),
                                ('Não aguento mais viver assim, o trabalho está me destruindo', '188'),
                                ('Meu patrão ameaçou me bater se eu reclamar', '190')):
            with self.subTest(pergunta=pergunta):
                cliente, rec = ClienteFalso([]), RecuperadorFalso()
                servico, registros = _servico(cliente, rec=rec)
                _, final = _rodar(servico, pergunta)
                self.assertEqual(final['status'], 'fixa')
                self.assertIn(canal, final['texto'])
                self.assertEqual((cliente.chamadas, rec.consultas), ([], []))
                # Dado de saúde fora do registro (LGPD, art. 11): só "caso_sensivel", sem o tipo do caso
                self.assertEqual(registros[0]['acao'], 'caso_sensivel')
                self.assertNotIn('casos_sensiveis', registros[0])
                gravado = json.dumps(registros[0], ensure_ascii=False)
                for proibido in ('chefe', 'suicid', 'violencia', 'risco_imediato'):
                    self.assertNotIn(proibido, gravado)

    def test_caso_grave_recebe_a_explicacao_e_o_encaminhamento(self):
        servico, registros = _servico(ClienteFalso([[(PRAZO, 'T1')]]))
        _, final = _rodar(servico, 'Trabalho sem salário e não me deixam sair da fazenda, recebo as verbas rescisórias?')
        self.assertEqual(final['status'], 'aprovada')
        self.assertIn('término do contrato [Fonte 1].', final['texto'])
        self.assertTrue(final['texto'].rstrip().endswith('ligue para a polícia, no 190.'))
        self.assertIn('Disque 100', final['texto'])
        self.assertNotIn('casos_sensiveis', registros[0])
        from src.integracao import metricas as mt
        self.assertIn('lexia_casos_sensiveis_total{caso="trabalho_escravo"}', mt.exportar()[0].decode())

    def test_perguntas_comuns_nao_disparam(self):
        from src.agentes import casos_sensiveis as cs
        for pergunta in ('O que é assédio moral?', 'Qual a idade mínima para ser aprendiz?', 'Meu chefe me agrediu verbalmente',
                         'Quanto tempo dura o auxílio-doença?', 'Quem trabalha com 16 anos tem direito a férias?'):
            with self.subTest(pergunta=pergunta):
                self.assertEqual((cs.risco_imediato(pergunta), cs.casos_graves(pergunta)), (None, []))

    def test_cada_caso_grave_tem_canal(self):
        from src.agentes import casos_sensiveis as cs
        esperados = {'Meu filho de 12 anos trabalha numa oficina': ('trabalho_infantil', 'Conselho Tutelar'),
                     'Meu chefe me assedia sexualmente': ('assedio_sexual', '180'),
                     'Sofri um acidente de trabalho e a empresa não quer emitir a CAT': ('acidente', '8.213/1991')}
        for pergunta, (caso, canal) in esperados.items():
            with self.subTest(pergunta=pergunta):
                self.assertEqual(cs.casos_graves(pergunta), [caso])
                self.assertIn(canal, cs.encaminhamento([caso]))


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


class TestQualidade(unittest.TestCase):
    """Os três problemas vistos no teste ponta a ponta com o Ollama (10/12/2026)."""
    DECISAO = 'A multa do art. 477 da CLT é devida quando as verbas rescisórias são pagas fora do prazo legal.'

    def _devolucao(self, analises):
        servico, registros = _servico(ClienteFalso(analises))
        _, final = _rodar(servico)
        return final, next(m for m in registros[0]['rastro'] if m['tipo'] == 'devolucao')

    def test_decisao_do_trt_atribuida_ao_tst_volta_para_a_analise(self):
        final, devolucao = self._devolucao([[(PRAZO, 'T1'), ('O TST entende que ' + self.DECISAO[0].lower() + self.DECISAO[1:], 'T3')],
                                            [(PRAZO, 'T1'), ('O TRT-10 decidiu que ' + self.DECISAO[0].lower() + self.DECISAO[1:], 'T3')]])
        self.assertIn('atribui a TST', devolucao['reprovadas'][1])
        self.assertEqual(final['status'], 'aprovada')
        self.assertIn('O TRT-10 decidiu', final['texto'])
        self.assertNotIn('TST', final['texto'].split('Esta resposta')[0])

    def test_sumula_mencionada_fora_da_propria_fonte(self):
        final, devolucao = self._devolucao([[(PRAZO + ' Isso segue a Súmula nº 462.', 'T1')], [(PRAZO, 'T1')]])
        self.assertIn('súmula 462', devolucao['reprovadas'][0])
        self.assertNotIn('462', final['texto'])

    def test_prazo_tirado_de_decisao_volta_para_a_analise(self):
        antiga = ('O TRT-10 decidiu que as verbas rescisórias são pagas até o décimo dia contado da notificação, '
                  'fora do prazo legal gera multa do art. 477.')
        final, devolucao = self._devolucao([[(PRAZO, 'T1'), (antiga, 'T3')], [(PRAZO, 'T1')]])
        self.assertIn(1, devolucao['reprovadas'])
        self.assertNotIn('décimo dia', final['texto'])
        # mesmo que o número estivesse no texto da decisão, prazo não pode vir dela quando a lei está nas evidências
        self.assertIn('tirado de decisão', motivo_prazo_de_decisao(antiga, 'ementa', True))

    def test_explicacao_do_glossario_so_na_primeira_vez(self):
        termo = 'verbas rescisórias (valores pagos ao trabalhador quando o contrato termina)'
        a = PRAZO.replace('verbas rescisórias', termo)
        b = ('A multa do art. 477 incide quando as ' + termo + ' são pagas depois do prazo de dez dias contados a '
             'partir do término do contrato.')
        servico, _ = _servico(ClienteFalso([[(a, 'T1'), (b, 'T1')]]))
        _, final = _rodar(servico)
        self.assertEqual(final['texto'].count('(valores pagos'), 1)
        self.assertEqual(final['status'], 'aprovada')

    def test_ou_no_lugar_de_bem_como_volta_para_a_analise(self):
        ou = ('Se o prazo não for cumprido, o empregador paga multa de 160 BTN por trabalhador, ou um valor igual ao '
              'salário do empregado, salvo quando o trabalhador der causa à mora.')
        certa = ou.replace(', ou um valor', ' e também multa ao empregado no valor')
        final, devolucao = self._devolucao([[(PRAZO, 'T1'), (ou, 'T1')], [(PRAZO, 'T1'), (certa, 'T1')]])
        self.assertIn('"ou"', devolucao['reprovadas'][1])
        self.assertEqual(final['status'], 'aprovada')
        self.assertIn('e também multa', final['texto'])

    def test_ou_que_esta_no_trecho_passa(self):
        self.assertIsNone(motivo_alternativa('O aviso prévio é de trinta dias para quem recebe por quinzena ou mês.', ART_487))
        self.assertIsNone(motivo_alternativa('O valor é pago ou seja, quitado, em dez dias do término.', ART_477))

    def test_rotulo_da_lei_com_o_genero_certo(self):
        from src.integracao.servico import rotulo_fonte
        def rot(caminho, artigo='Art. 319'):
            return rotulo_fonte(dict(fonte='legislacao', artigo_ref=artigo, caminho_relativo=caminho))
        self.assertEqual(rot('codigos/codigo-de-processo-civil-lei-13105-2015.md'), 'Art. 319 do CPC')
        self.assertEqual(rot('codigos/codigo-civil-lei-10406-2002.md'), 'Art. 319 do Código Civil')
        self.assertEqual(rot('codigos/consolidacao-das-leis-do-trabalho-clt-del-5452-1943.md'), 'Art. 319 da CLT')
        self.assertEqual(rot('constituicao/constituicao-1988.md'), 'Art. 319 da Constituição Federal')
        self.assertEqual(rot('leis/1990/lei-8036-1990.md'), 'Art. 319 da Lei 8.036/1990')

    def test_regras_de_atribuicao(self):
        self.assertEqual(tribunais('o TRT da 17ª Região e o Tribunal Superior do Trabalho'), {'TRT-17', 'TST'})
        self.assertEqual(precedentes('Súmula nº 60 e OJ 394 da SDI-1'), {('sumula', 60), ('oj', 394)})
        self.assertIsNone(motivo_atribuicao('O TST entende que a multa é devida.', 'sumula', 'Súmula nº 462 do TST'))
        self.assertIsNone(motivo_atribuicao('O TRT-17 decidiu que vale após as 5h.', 'ementa', 'Decisão do TRT-17', 'TRT-17'))
        self.assertIn('TST', motivo_atribuicao('Conforme decisão do TST e a Súmula nº 60 do TST, vale após as 5h.',
                                               'ementa', 'Decisão do TRT-17', 'TRT-17'))
        self.assertIn('súmula 60', motivo_atribuicao('Conforme a Súmula nº 60, vale após as 5h.', 'ementa',
                                                     'Decisão do TRT-17', 'TRT-17'))
        self.assertIsNone(motivo_prazo_de_decisao('O TRT-10 decidiu que a multa é devida.', 'ementa', True))
        self.assertIsNone(motivo_prazo_de_decisao('O prazo é de dez dias.', 'ementa', False))  # só decisões nas evidências
        self.assertEqual(explicar_uma_vez(['O aviso prévio (x) vale.', 'Sem aviso prévio (x) não.'], GLOSSARIO),
                         (['O aviso prévio (x) vale.', 'Sem aviso prévio não.'], ['aviso prévio']))


class TestFontesEstruturadas(unittest.TestCase):
    def test_campos_por_tipo_e_trecho_mascarado(self):
        from src.agentes.servico import fontes_estruturadas
        lei = dict(fonte='legislacao', unidade='u1', conteudo='Art. 477. O pagamento...', artigo_ref='Art. 477',
                   caminho_relativo='clt/clt.md', status_declarado=None)
        decisao = dict(fonte='jurisprudencia', unidade='u2', tribunal='TRT-2', processo='0001234-56.2023.5.02.0001',
                       orgao_julgador='1ª Turma', data_julgamento='2024-03-01',
                       conteudo='Processo 0001234-56.2023.5.02.0001. Reclamante CPF 123.456.789-09 tem razão.')
        [f1, f2] = fontes_estruturadas([lei, decisao])
        self.assertEqual((f1['numero'], f1['tipo'], f1['artigo']), (1, 'legislacao', 'Art. 477'))
        self.assertNotIn('situacao', f1)                                   # campos vazios saem
        self.assertEqual((f2['tribunal'], f2['processo']), ('TRT-2', '0001234-56.2023.5.02.0001'))
        self.assertIn('0001234-56.2023.5.02.0001', f2['trecho'])            # o número da própria decisão fica
        self.assertNotIn('123.456.789-09', f2['trecho'])
        self.assertIn('[CPF]', f2['trecho'])

    def test_lei_sem_cabecalho_interno_nem_mascara(self):
        from src.agentes.servico import fontes_estruturadas
        lei = dict(fonte='legislacao', unidade='u1', artigo_ref='Art. 477', caminho_relativo='clt/clt.md',
                   status_declarado='in_force',
                   conteudo='[codigos/clt-del-5452-1943.md | TÍTULO IV > Art. 477]\n##### Art. 477. Decreto-Lei 5.452, de 1943.')
        [f] = fontes_estruturadas([lei])
        self.assertEqual(f['situacao'], 'vigente')
        self.assertTrue(f['trecho'].startswith('Art. 477.'))
        self.assertIn('5.452', f['trecho'])

    def test_evento_final_leva_as_fontes_e_o_publico(self):
        servico, registros = _servico(ClienteFalso([[(PRAZO, 'T1')]]))
        final = list(servico.responder('Em quanto tempo recebo as verbas rescisórias?', publico='advogado'))[-1]
        self.assertEqual(final['fontes_detalhe'][0]['numero'], 1)
        self.assertIn('trecho', final['fontes_detalhe'][0])
        self.assertEqual(registros[0]['publico'], 'advogado')
        from src.agentes.servico import AVISO_ADVOGADO
        self.assertIn(AVISO_ADVOGADO, final['texto'])
        self.assertNotIn(g.AVISO_LEGAL, final['texto'])
        servico, _ = _servico(ClienteFalso([[(PRAZO, 'T1')]]))
        leigo = list(servico.responder('Em quanto tempo recebo as verbas rescisórias?'))[-1]
        self.assertIn(g.AVISO_LEGAL, leigo['texto'])
        with self.assertRaises(ValueError):
            list(servico.responder('Em quanto tempo recebo as verbas?', publico='juiz'))


class TestLLM(unittest.TestCase):
    def test_fallback_quando_o_principal_falha(self):
        principal = ClienteFalso([], falha=RuntimeError('HTTP 402'))
        fallback = ClienteFalso([[(PRAZO, 'T1')]], modelo='falso/fallback')
        servico, registros = _servico(principal, fallback=fallback)
        _, final = _rodar(servico)
        self.assertEqual(final['status'], 'aprovada')
        self.assertEqual(final['modelo'], 'falso/fallback')
        self.assertIn('HTTP 402', registros[0]['rastro'][2]['llm']['erro_principal'])

    def test_transbordo_no_limite_por_minuto(self):
        limite = urllib.error.HTTPError('https://x', 429, 'Too Many Requests', {}, None)
        principal = ClienteFalso([], falha=limite)
        fallback = ClienteFalso([[(PRAZO, 'T1')]], modelo='falso/reserva')
        servico, registros = _servico(principal, fallback=fallback)
        _, final = _rodar(servico)
        self.assertEqual((final['status'], final['modelo']), ('aprovada', 'falso/reserva'))
        self.assertTrue(registros[0]['rastro'][2]['llm']['transbordo'])
        # falha que não é limite por minuto vai ao fallback, mas não conta como transbordo
        servico, registros = _servico(ClienteFalso([], falha=RuntimeError('HTTP 402')),
                                      fallback=ClienteFalso([[(PRAZO, 'T1')]], modelo='falso/reserva'))
        _rodar(servico)
        self.assertNotIn('transbordo', registros[0]['rastro'][2]['llm'])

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
