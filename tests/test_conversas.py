"""Conversas guardadas na conta (opcional, desligado por padrão): só com a guarda ligada, textos mascarados e
cifrados, prazo de 30 dias, limites, uma conta não vê a conversa da outra, desligar apaga tudo, exportação e as
rotas (src/integracao/contas.py, contas_rotas.py e a gravação em /api/perguntar)."""
import json
import unittest

from fastapi.testclient import TestClient

from src.integracao import contas as cn
from src.integracao.api import criar_app
from tests.test_contas import EMAIL, NOME, SENHA, codigo_de, montar

CPF = '123.456.789-09'


class ServicoEco:
    versao = 'agentes-teste'

    def __init__(self, texto='Resposta. Veja o processo 0001234-56.2024.5.02.0001. Fale com joao@exemplo.com.',
                 avaliar=True):
        self.texto, self.avaliar, self.perguntas = texto, avaliar, []

    def responder(self, pergunta, publico=None):
        self.perguntas.append(pergunta)
        yield dict(tipo='final', texto=self.texto, status='aprovada', versao='agentes-teste', segundos=0.1, tokens=10,
                   avaliar=self.avaliar,
                   fontes=[dict(numero=1, tipo='jurisprudencia', rotulo='TRT-2, processo 0001234-56.2024.5.02.0001')])


def eventos(resposta):
    return [json.loads(b[6:]) for b in resposta.text.split('\n\n') if b.startswith('data: ')]


def conta_confirmada(contas, enviados):
    contas.cadastrar(NOME, EMAIL, SENHA)
    return contas.confirmar(EMAIL, codigo_de(enviados))


class TestRegras(unittest.TestCase):
    def setUp(self):
        self.contas, self.enviados, self.relogio = montar()
        self.conta = conta_confirmada(self.contas, self.enviados)

    def ligar(self):
        self.conta = self.contas.preferencias(self.conta, guardar_conversas=True)

    def test_desligado_por_padrao_nao_guarda(self):
        self.assertFalse(self.conta['guardar_conversas'])
        self.assertIsNone(self.contas.anotar_conversa(self.conta, None, 'pergunta', 'resposta', []))
        self.assertEqual(self.contas.listar_conversas(self.conta), [])

    def test_guarda_cifrado_e_junta_na_mesma_conversa(self):
        self.ligar()
        a = self.contas.anotar_conversa(self.conta, None, 'Tenho direito a férias?', 'Sim, 30 dias.', ['CLT, art. 130'])
        b = self.contas.anotar_conversa(self.conta, a, 'E o terço?', 'Também.', [])
        self.assertEqual(a, b)
        bruto = self.contas.db.conversas[a]['dados']
        self.assertNotIn('férias', bruto)
        self.assertNotIn('Sim, 30', bruto)
        [item] = self.contas.listar_conversas(self.conta)
        self.assertEqual((item['titulo'], item['trocas']), ('Tenho direito a férias?', 2))
        aberta = self.contas.abrir_conversa(self.conta, a)
        self.assertEqual([m['pergunta'] for m in aberta['mensagens']], ['Tenho direito a férias?', 'E o terço?'])

    def test_outra_conta_nao_ve_nem_escreve(self):
        self.ligar()
        a = self.contas.anotar_conversa(self.conta, None, 'minha pergunta', 'resposta', [])
        self.contas.cadastrar('Outra Pessoa', 'outra@exemplo.com', SENHA)
        outra = self.contas.preferencias(self.contas.confirmar('outra@exemplo.com', codigo_de(self.enviados)),
                                         guardar_conversas=True)
        self.assertIsNone(self.contas.abrir_conversa(outra, a))
        self.assertFalse(self.contas.apagar_conversa(outra, a))
        nova = self.contas.anotar_conversa(outra, a, 'tentativa', 'x', [])       # id alheio: começa outra conversa
        self.assertNotEqual(nova, a)
        self.assertEqual(self.contas.abrir_conversa(self.conta, a)['mensagens'][-1]['pergunta'], 'minha pergunta')

    def test_cifra_amarrada_a_conta_e_a_conversa(self):
        self.ligar()
        a = self.contas.anotar_conversa(self.conta, None, 'p1', 'r1', [])
        b = self.contas.anotar_conversa(self.conta, None, 'p2', 'r2', [])
        db = self.contas.db.conversas
        db[a]['dados'], db[b]['dados'] = db[b]['dados'], db[a]['dados']        # trocar o conteúdo não funciona
        with self.assertRaises(Exception):
            self.contas.abrir_conversa(self.conta, a)
        self.assertEqual(self.contas.listar_conversas(self.conta), [])

    def test_prazo_de_30_dias_depois_da_ultima_mensagem(self):
        self.ligar()
        a = self.contas.anotar_conversa(self.conta, None, 'p', 'r', [])
        self.relogio.andar(days=29)
        self.contas.anotar_conversa(self.conta, a, 'p2', 'r2', [])
        self.relogio.andar(days=29)
        self.assertIsNotNone(self.contas.abrir_conversa(self.conta, a))
        self.relogio.andar(days=2)
        self.assertIsNone(self.contas.abrir_conversa(self.conta, a))
        self.assertEqual(self.contas.listar_conversas(self.conta), [])
        self.contas.podar()
        self.assertEqual(self.contas.db.conversas, {})

    def test_limites(self):
        self.ligar()
        a = self.contas.anotar_conversa(self.conta, None, 'p', 'r', [])
        for _ in range(cn.TROCAS_MAX - 1):
            self.assertEqual(self.contas.anotar_conversa(self.conta, a, 'p', 'r', []), a)
        self.assertNotEqual(self.contas.anotar_conversa(self.conta, a, 'p', 'r', []), a)   # cheia: começa outra
        for i in range(cn.CONVERSAS_MAX + 5):
            self.relogio.andar(seconds=1)
            self.contas.anotar_conversa(self.conta, None, f'p{i}', 'r', [])
        self.assertEqual(len(self.contas.listar_conversas(self.conta)), cn.CONVERSAS_MAX)

    def test_desligar_apaga_tudo(self):
        self.ligar()
        self.contas.anotar_conversa(self.conta, None, 'p', 'r', [])
        self.conta = self.contas.preferencias(self.conta, guardar_conversas=False)
        self.assertEqual(self.contas.db.conversas, {})

    def test_sem_chave_fica_indisponivel(self):
        contas, enviados, _ = montar(com_2fa=False)
        conta = conta_confirmada(contas, enviados)
        self.assertFalse(contas.conversas_disponivel)
        with self.assertRaises(cn.ErroConta):
            contas.preferencias(conta, guardar_conversas=True)

    def test_exportar_e_excluir_conta(self):
        self.ligar()
        self.contas.anotar_conversa(self.conta, None, 'p', 'r', [])
        dados = self.contas.exportar(self.conta)
        self.assertTrue(dados['guardar_conversas'])
        self.assertEqual(dados['conversas_guardadas'][0]['mensagens'][0]['pergunta'], 'p')
        self.contas.excluir(self.conta, SENHA)
        self.assertEqual(self.contas.db.conversas, {})


class TestRotas(unittest.TestCase):
    def setUp(self):
        self.contas, self.enviados, self.relogio = montar()
        self.servico = ServicoEco()
        self.c = TestClient(criar_app(self.servico, contas=self.contas))
        self.c.post('/api/conta/cadastro', json=dict(nome=NOME, email=EMAIL, senha=SENHA, aceite=True))
        self.c.post('/api/conta/confirmar', json=dict(email=EMAIL, codigo=codigo_de(self.enviados)))

    def perguntar(self, texto, conversa=None, cliente=None):
        return eventos((cliente or self.c).post('/api/perguntar', json=dict(pergunta=texto, conversa=conversa)))[-1]

    def ligar(self):
        r = self.c.post('/api/conta/preferencias', json=dict(guardar_conversas=True))
        self.assertEqual(r.json()['guardar_conversas'], True)

    def test_sem_guarda_nada_e_gravado(self):
        final = self.perguntar('Tenho direito a férias?')
        self.assertNotIn('conversa', final)
        self.assertEqual(self.c.get('/api/conta/conversas').json(), dict(conversas=[]))

    def test_guarda_mascarado_e_continua_a_conversa(self):
        self.ligar()
        a = self.perguntar(f'Meu CPF é {CPF}, tenho direito a férias?')['conversa']
        self.assertEqual(self.perguntar('E o terço?', a)['conversa'], a)
        [item] = self.c.get('/api/conta/conversas').json()['conversas']
        self.assertEqual(item['trocas'], 2)
        aberta = self.c.get(f'/api/conta/conversas/{a}').json()
        texto = json.dumps(aberta, ensure_ascii=False)
        self.assertNotIn(CPF, texto)
        self.assertNotIn('123.456', texto)
        self.assertNotIn('joao@exemplo.com', texto)
        self.assertIn('[EMAIL]', aberta['mensagens'][0]['resposta'])
        self.assertIn('0001234-56.2024.5.02.0001', aberta['mensagens'][0]['resposta'])    # decisão citada é pública
        self.assertEqual(aberta['mensagens'][0]['fontes'], ['TRT-2, processo 0001234-56.2024.5.02.0001'])

    def test_risco_imediato_nao_e_guardado(self):
        self.servico.avaliar = False
        self.ligar()
        self.assertNotIn('conversa', self.perguntar('pergunta de risco'))
        self.assertEqual(self.c.get('/api/conta/conversas').json(), dict(conversas=[]))

    def test_sem_sessao_nao_guarda_e_rotas_pedem_entrada(self):
        self.ligar()
        anonimo = TestClient(self.c.app)
        self.assertNotIn('conversa', self.perguntar('pergunta anônima', cliente=anonimo))
        self.assertEqual(anonimo.get('/api/conta/conversas').status_code, 401)
        self.assertEqual(self.c.get('/api/conta/conversas').json(), dict(conversas=[]))

    def test_apagar_uma_e_todas(self):
        self.ligar()
        a = self.perguntar('primeira')['conversa']
        self.perguntar('segunda')
        self.assertEqual(self.c.delete(f'/api/conta/conversas/{a}').status_code, 204)
        self.assertEqual(self.c.get(f'/api/conta/conversas/{a}').status_code, 404)
        self.assertEqual(self.c.delete(f'/api/conta/conversas/{a}').status_code, 404)
        self.assertEqual(self.c.post('/api/conta/conversas/apagar').json()['apagadas'], 1)
        self.assertEqual(self.c.get('/api/conta/conversas').json(), dict(conversas=[]))

    def test_rotas_sem_cache_e_contra_outro_site(self):
        self.assertEqual(self.c.get('/api/conta/conversas').headers['cache-control'], 'no-store')
        r = self.c.post('/api/conta/conversas/apagar', headers={'Origin': 'https://outro.site'})
        self.assertEqual(r.status_code, 403)

    def test_conta_mostra_a_preferencia(self):
        eu = self.c.get('/api/conta').json()
        self.assertEqual((eu['guardar_conversas'], eu['conversas_disponivel']), (False, True))
        self.ligar()
        self.assertTrue(self.c.get('/api/conta').json()['guardar_conversas'])


if __name__ == '__main__':
    unittest.main()
