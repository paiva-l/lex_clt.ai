"""Contas da página: política de senha, hash Argon2id, código por e-mail, sem enumeração de contas, redefinição de
uso único, sessão por cookie (com expiração por falta de uso e "sair dos outros dispositivos"), verificação em duas
etapas, proteção progressiva da entrada, HTTPS e as rotas (src/integracao/contas.py e contas_rotas.py)."""
import base64
import hashlib
import re
import secrets
import unittest
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from src.documentos.cifra import Cifra
from src.integracao import contas as cn
from src.integracao import contas_rotas as cr
from src.integracao.api import criar_app
from tests.test_lgpd import ServicoFalso

EMAIL, NOME, SENHA = 'maria.souza@exemplo.com', 'Maria Souza', 'cavalo bateria grampo verde'
HASHER = cn.novo_hasher(rapido=True)


class Relogio:
    def __init__(self):
        self.agora = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.agora

    def andar(self, **kw):
        self.agora += timedelta(**kw)


def montar(com_2fa=True):
    enviados, relogio = [], Relogio()
    contas = cn.Contas(cn.ContasMemoria(), lambda d, a, c: enviados.append(dict(para=d, assunto=a, corpo=c)),
                       'https://lexo.exemplo', versao_documentos=lambda: 'termos-x.politica-y', relogio=relogio,
                       hasher=HASHER, cifra=Cifra(secrets.token_bytes(32)) if com_2fa else None)
    return contas, enviados, relogio


def codigo_de(enviados):
    return re.search(r'\b(\d{6})\b', enviados[-1]['corpo']).group(1)


def token_de(enviados):
    return re.search(r'#t=([\w-]+)', enviados[-1]['corpo']).group(1)


def segredo_de(inicio):
    b32 = inicio['segredo'].replace(' ', '')
    return base64.b32decode(b32 + '=' * (-len(b32) % 8))


def codigo_totp(segredo, quando, desvio=0):
    return cn.totp(segredo, cn.passo_totp(quando) + desvio)


class TestSenha(unittest.TestCase):
    def test_recusa_o_que_e_facil_de_adivinhar(self):
        for senha in ('curta', '123456789012', 'abcdefghijkl', 'qwertyuiop12', 'flamengo2024!', 'senha12345678',
                      'aaaaaaaaaaaaaaa', '987654321098', 'x' * 129):
            self.assertTrue(cn.problemas_senha(senha, EMAIL, NOME), senha)

    def test_recusa_nome_e_email_dentro_da_senha(self):
        self.assertTrue(cn.problemas_senha('souza-minha-casa-azul', EMAIL, NOME))
        self.assertTrue(cn.problemas_senha('maria e o mar azul', 'outra@exemplo.com', NOME))

    def test_aceita_frase_sem_regras_artificiais(self):
        for senha in (SENHA, 'minha-cachorra-come-pão', 'Tr0mb0ne vermelho', 'café com leite às 7h'):
            self.assertEqual(cn.problemas_senha(senha, EMAIL, NOME), [], senha)

    def test_hash_argon2id_com_sal_e_conferencia(self):
        a, b = cn.hash_senha(SENHA, HASHER), cn.hash_senha(SENHA, HASHER)
        self.assertTrue(a.startswith('$argon2id$'))
        self.assertNotEqual(a, b)
        self.assertNotIn(SENHA, a)
        self.assertTrue(cn.conferir_senha(SENHA, a, HASHER))
        self.assertFalse(cn.conferir_senha(SENHA + 'x', a, HASHER))
        self.assertFalse(cn.conferir_senha(SENHA, 'lixo', HASHER))

    def test_parametros_da_owasp(self):
        h = cn.novo_hasher()
        self.assertIn('m=19456,t=2,p=1', h.hash('x'))

    def test_hash_antigo_scrypt_confere_e_e_refeito_na_entrada(self):
        sal = secrets.token_bytes(16)
        feito = hashlib.scrypt(SENHA.encode(), salt=sal, n=2 ** 4, r=8, p=1, dklen=32)
        antigo = f'scrypt${2 ** 4}$8$1${base64.b64encode(sal).decode()}${base64.b64encode(feito).decode()}'
        self.assertTrue(cn.conferir_senha(SENHA, antigo))
        self.assertFalse(cn.conferir_senha('outra coisa qualquer', antigo))
        contas, enviados, _ = montar()
        contas.cadastrar(NOME, EMAIL, SENHA)
        conta = contas.confirmar(EMAIL, codigo_de(enviados))
        contas.db.atualizar(conta['id'], senha_hash=antigo)
        contas.entrar(EMAIL, SENHA)
        self.assertTrue(contas.db.por_id(conta['id'])['senha_hash'].startswith('$argon2id$'))


class TestCadastro(unittest.TestCase):
    def setUp(self):
        self.contas, self.enviados, self.relogio = montar()

    def test_cadastro_confirmado_pelo_codigo(self):
        self.contas.cadastrar(NOME, ' Maria.Souza@Exemplo.com ', SENHA)
        self.assertEqual(self.enviados[-1]['para'], EMAIL)
        with self.assertRaises(cn.ErroConta):
            self.contas.entrar(EMAIL, SENHA)                     # ainda sem confirmar
        conta = self.contas.confirmar(EMAIL, codigo_de(self.enviados))
        self.assertIsNotNone(conta['confirmado_em'])
        self.assertEqual(self.contas.entrar(EMAIL, SENHA)['nome'], NOME)
        guardada = self.contas.db.por_email(EMAIL)
        self.assertNotIn(SENHA, str(guardada))
        self.assertFalse(any(codigo_de(self.enviados) in str(c) for c in self.contas.db.codigos.values()))

    def test_erros_de_validacao(self):
        for nome, email, senha in (('', EMAIL, SENHA), (NOME, 'sem-arroba', SENHA), (NOME, EMAIL, 'fraca')):
            with self.assertRaises(cn.ErroConta):
                self.contas.cadastrar(nome, email, senha)
        self.assertEqual(self.enviados, [])

    def test_email_ja_cadastrado_nao_e_revelado(self):
        self.contas.cadastrar(NOME, EMAIL, SENHA)
        self.contas.confirmar(EMAIL, codigo_de(self.enviados))
        self.contas.cadastrar('Outra Pessoa', EMAIL, 'girassol na janela azul')   # não levanta erro
        self.assertIn('Tentativa de cadastro', self.enviados[-1]['assunto'])
        self.assertTrue(self.contas.entrar(EMAIL, SENHA))                          # a senha não mudou

    def test_codigo_vence_e_tem_tentativas_limitadas(self):
        self.contas.cadastrar(NOME, EMAIL, SENHA)
        certo = codigo_de(self.enviados)
        errado = '000000' if certo != '000000' else '111111'
        for _ in range(cn.CODIGO_TENTATIVAS):
            with self.assertRaises(cn.ErroConta):
                self.contas.confirmar(EMAIL, errado)
        with self.assertRaises(cn.ErroConta):
            self.contas.confirmar(EMAIL, certo)                                    # bloqueado depois de 5 erros
        self.relogio.andar(seconds=cn.REENVIO_SEGUNDOS + 1)
        self.contas.reenviar(EMAIL)
        novo = codigo_de(self.enviados)
        self.relogio.andar(minutes=cn.CODIGO_MINUTOS + 1)
        with self.assertRaises(cn.ErroConta):
            self.contas.confirmar(EMAIL, novo)                                     # vencido

    def test_reenvio_espera_um_minuto_e_nao_existe_nao_envia(self):
        self.contas.cadastrar(NOME, EMAIL, SENHA)
        self.contas.reenviar(EMAIL)
        self.assertEqual(len(self.enviados), 1)
        self.contas.reenviar('ninguem@exemplo.com')
        self.contas.esqueci('ninguem@exemplo.com')
        self.assertEqual(len(self.enviados), 1)

    def test_entrada_com_erro_unico(self):
        self.contas.cadastrar(NOME, EMAIL, SENHA)
        self.contas.confirmar(EMAIL, codigo_de(self.enviados))
        mensagens = set()
        for email, senha in ((EMAIL, 'senha errada qualquer'), ('ninguem@exemplo.com', SENHA)):
            with self.assertRaises(cn.ErroConta) as ctx:
                self.contas.entrar(email, senha)
            mensagens.add(str(ctx.exception))
        self.assertEqual(mensagens, {'E-mail ou senha incorretos.'})

    def test_sem_confirmar_a_senha_certa_pede_o_codigo(self):
        self.contas.cadastrar(NOME, EMAIL, SENHA)
        self.relogio.andar(seconds=cn.REENVIO_SEGUNDOS + 1)
        with self.assertRaises(cn.PrecisaConfirmar):
            self.contas.entrar(EMAIL, SENHA)
        self.assertEqual(len(self.enviados), 2)

    def test_poda_conta_nao_confirmada(self):
        self.contas.cadastrar(NOME, EMAIL, SENHA)
        self.relogio.andar(days=cn.PENDENTE_DIAS + 1)
        self.assertGreater(self.contas.podar(), 0)
        self.assertIsNone(self.contas.db.por_email(EMAIL))


class TestSessoes(unittest.TestCase):
    def setUp(self):
        self.contas, self.enviados, self.relogio = montar()
        self.contas.cadastrar(NOME, EMAIL, SENHA)
        self.conta = self.contas.confirmar(EMAIL, codigo_de(self.enviados))

    def test_sessao_vence_e_sai(self):
        token = self.contas.nova_sessao(self.conta['id'])
        self.assertEqual(self.contas.conta_da_sessao(token)['email'], EMAIL)
        self.assertNotIn(token, self.contas.db.sessoes)                            # guarda só o hash
        self.contas.sair(token)
        self.assertIsNone(self.contas.conta_da_sessao(token))
        token = self.contas.nova_sessao(self.conta['id'])
        for _ in range(cn.SESSAO_DIAS // 5 + 1):                                   # usada sempre, vence nos 30 dias
            self.relogio.andar(days=5)
            self.contas.conta_da_sessao(token)
        self.assertIsNone(self.contas.conta_da_sessao(token))

    def test_sessao_parada_vence_antes(self):
        token = self.contas.nova_sessao(self.conta['id'])
        self.relogio.andar(days=cn.SESSAO_PARADA_DIAS - 1)
        self.assertIsNotNone(self.contas.conta_da_sessao(token))                   # o uso renova a contagem
        self.relogio.andar(days=cn.SESSAO_PARADA_DIAS - 1)
        self.assertIsNotNone(self.contas.conta_da_sessao(token))
        self.relogio.andar(days=cn.SESSAO_PARADA_DIAS + 1)
        self.assertIsNone(self.contas.conta_da_sessao(token))
        self.assertGreater(self.contas.podar(), 0)

    def test_sair_dos_outros_dispositivos(self):
        aqui, celular, outro = (self.contas.nova_sessao(self.conta['id']) for _ in range(3))
        self.assertEqual(self.contas.sessoes_abertas(self.conta), 3)
        self.contas.sair_dos_outros(self.conta, aqui)
        self.assertEqual(self.contas.sessoes_abertas(self.conta), 1)
        self.assertIsNotNone(self.contas.conta_da_sessao(aqui))
        self.assertIsNone(self.contas.conta_da_sessao(celular))
        self.assertIsNone(self.contas.conta_da_sessao(outro))


class TestDoisFatores(unittest.TestCase):
    def setUp(self):
        self.contas, self.enviados, self.relogio = montar()
        self.contas.cadastrar(NOME, EMAIL, SENHA)
        self.conta = self.contas.confirmar(EMAIL, codigo_de(self.enviados))

    def _ligar(self, token_atual=None):
        inicio = self.contas.iniciar_2fa(self.conta, SENHA)
        segredo = segredo_de(inicio)
        conta = self.contas.db.por_id(self.conta['id'])
        recuperacao = self.contas.ativar_2fa(conta, codigo_totp(segredo, self.relogio()), token_atual)
        return segredo, recuperacao

    def test_iniciar_pede_a_senha_e_o_segredo_vai_cifrado(self):
        with self.assertRaises(cn.ErroConta):
            self.contas.iniciar_2fa(self.conta, 'senha errada qualquer')
        inicio = self.contas.iniciar_2fa(self.conta, SENHA)
        self.assertTrue(inicio['uri'].startswith('otpauth://totp/Lexo.AI:'))
        self.assertIn('<svg', base64.b64decode(inicio['qr']).decode())
        guardado = self.contas.db.por_id(self.conta['id'])
        b32 = inicio['segredo'].replace(' ', '')
        self.assertNotIn(b32, str(guardado))
        self.assertNotIn(segredo_de(inicio).hex(), str(guardado))
        self.assertIsNone(guardado['totp_segredo'])                                # só liga depois do código

    def test_ativar_com_codigo_errado_nao_liga(self):
        self.contas.iniciar_2fa(self.conta, SENHA)
        with self.assertRaises(cn.ErroConta):
            self.contas.ativar_2fa(self.contas.db.por_id(self.conta['id']), '000000')
        self.assertIsNone(self.contas.db.por_id(self.conta['id'])['totp_segredo'])

    def test_entrada_pede_o_codigo_e_nao_aceita_repetido(self):
        segredo, _ = self._ligar()
        with self.assertRaises(cn.PrecisaSegundoFator) as ctx:
            self.contas.entrar(EMAIL, SENHA)
        token = ctx.exception.token
        self.relogio.andar(seconds=30)
        codigo = codigo_totp(segredo, self.relogio())
        self.assertEqual(self.contas.entrar_segundo_fator(token, codigo)['email'], EMAIL)
        with self.assertRaises(cn.ErroConta):
            self.contas.entrar_segundo_fator(token, codigo)                         # o passo é de uso único
        with self.assertRaises(cn.PrecisaSegundoFator) as ctx:
            self.contas.entrar(EMAIL, SENHA)
        with self.assertRaises(cn.ErroConta):
            self.contas.entrar_segundo_fator(ctx.exception.token, codigo)           # o código já foi usado

    def test_passo_intermediario_vence_e_tem_tentativas_limitadas(self):
        segredo, _ = self._ligar()
        with self.assertRaises(cn.PrecisaSegundoFator) as ctx:
            self.contas.entrar(EMAIL, SENHA)
        for _ in range(cn.CODIGO_TENTATIVAS):
            with self.assertRaises(cn.ErroConta):
                self.contas.entrar_segundo_fator(ctx.exception.token, '000000')
        self.relogio.andar(seconds=30)
        with self.assertRaises(cn.ErroConta):
            self.contas.entrar_segundo_fator(ctx.exception.token, codigo_totp(segredo, self.relogio()))
        with self.assertRaises(cn.PrecisaSegundoFator) as ctx:
            self.contas.entrar(EMAIL, SENHA)
        self.relogio.andar(minutes=cn.SEGUNDO_FATOR_MINUTOS + 1)
        with self.assertRaises(cn.ErroConta):
            self.contas.entrar_segundo_fator(ctx.exception.token, codigo_totp(segredo, self.relogio()))

    def test_codigo_de_recuperacao_vale_uma_vez(self):
        _, recuperacao = self._ligar()
        self.assertEqual(len(recuperacao), cn.RECUPERACAO_QTD)
        self.assertNotIn(recuperacao[0], str(self.contas.db.por_id(self.conta['id'])))
        with self.assertRaises(cn.PrecisaSegundoFator) as ctx:
            self.contas.entrar(EMAIL, SENHA)
        self.assertTrue(self.contas.entrar_segundo_fator(ctx.exception.token, recuperacao[0].upper()))
        with self.assertRaises(cn.PrecisaSegundoFator) as ctx:
            self.contas.entrar(EMAIL, SENHA)
        with self.assertRaises(cn.ErroConta):
            self.contas.entrar_segundo_fator(ctx.exception.token, recuperacao[0])
        self.assertEqual(len(self.contas.db.por_id(self.conta['id'])['recuperacao']), cn.RECUPERACAO_QTD - 1)

    def test_ativar_derruba_as_outras_sessoes(self):
        aqui, outro = self.contas.nova_sessao(self.conta['id']), self.contas.nova_sessao(self.conta['id'])
        self._ligar(aqui)
        self.assertIsNotNone(self.contas.conta_da_sessao(aqui))
        self.assertIsNone(self.contas.conta_da_sessao(outro))

    def test_desativar_e_excluir_pedem_senha_e_codigo(self):
        segredo, _ = self._ligar()
        conta = self.contas.db.por_id(self.conta['id'])
        self.relogio.andar(seconds=30)
        with self.assertRaises(cn.ErroConta):
            self.contas.desativar_2fa(conta, SENHA, '000000')
        with self.assertRaises(cn.ErroConta):
            self.contas.excluir(conta, SENHA)
        self.contas.desativar_2fa(conta, SENHA, codigo_totp(segredo, self.relogio()))
        self.assertEqual(self.contas.entrar(EMAIL, SENHA)['email'], EMAIL)        # sem 2FA de novo

    def test_codigo_com_relogio_um_pouco_fora(self):
        segredo = secrets.token_bytes(20)
        agora = datetime(2026, 12, 12, 12, 0, 15, tzinfo=timezone.utc)
        for desvio in (-1, 0, 1):
            self.assertIsNotNone(cn.conferir_totp(segredo, codigo_totp(segredo, agora, desvio), agora, None))
        self.assertIsNone(cn.conferir_totp(segredo, codigo_totp(segredo, agora, 3), agora, None))

    def test_vetor_da_rfc_6238(self):
        self.assertEqual(cn.totp(b'12345678901234567890', 59 // 30, digitos=8), '94287082')

    def test_sem_chave_a_2fa_fica_indisponivel(self):
        contas, enviados, _ = montar(com_2fa=False)
        self.assertFalse(contas.dois_fatores_disponivel)
        contas.cadastrar(NOME, EMAIL, SENHA)
        conta = contas.confirmar(EMAIL, codigo_de(enviados))
        with self.assertRaises(cn.ErroConta):
            contas.iniciar_2fa(conta, SENHA)


class TestRedefinicao(unittest.TestCase):
    def setUp(self):
        self.contas, self.enviados, self.relogio = montar()
        self.contas.cadastrar(NOME, EMAIL, SENHA)
        self.conta = self.contas.confirmar(EMAIL, codigo_de(self.enviados))

    def test_link_de_uso_unico_derruba_as_sessoes(self):
        sessao = self.contas.nova_sessao(self.conta['id'])
        self.contas.esqueci(EMAIL)
        self.assertIn('https://lexo.exemplo/redefinir#t=', self.enviados[-1]['corpo'])
        token = token_de(self.enviados)
        self.contas.redefinir(token, 'outra frase longa e minha')
        self.assertIsNone(self.contas.conta_da_sessao(sessao))
        self.assertTrue(self.contas.entrar(EMAIL, 'outra frase longa e minha'))
        with self.assertRaises(cn.ErroConta):
            self.contas.redefinir(token, 'mais uma frase longa aqui')             # uso único

    def test_link_vence_e_senha_fraca_nao_gasta_o_link(self):
        self.contas.esqueci(EMAIL)
        token = token_de(self.enviados)
        with self.assertRaises(cn.ErroConta):
            self.contas.redefinir(token, '123456789012')
        self.relogio.andar(minutes=cn.LINK_MINUTOS + 1)
        with self.assertRaises(cn.ErroConta):
            self.contas.redefinir(token, 'outra frase longa e minha')

    def test_excluir_pede_a_senha(self):
        with self.assertRaises(cn.ErroConta):
            self.contas.excluir(self.conta, 'senha errada qualquer')
        self.contas.excluir(self.conta, SENHA)
        self.assertIsNone(self.contas.db.por_email(EMAIL))


class TestProtecaoEntrada(unittest.TestCase):
    def setUp(self):
        self.t = [1000.0]
        self.p = cr.ProtecaoEntrada(relogio=lambda: self.t[0])

    def test_desafio_depois_de_tres_erros_e_de_uso_unico(self):
        for _ in range(cr.DESAFIO_APOS):
            self.assertEqual(self.p.bits_exigidos(EMAIL, '1.1.1.1'), 0)
            self.p.errou(EMAIL, '1.1.1.1')
        bits = self.p.bits_exigidos(EMAIL, '9.9.9.9')                               # vale para qualquer IP
        self.assertEqual(bits, cr.DESAFIO_BITS_MIN)
        d = self.p.novo_desafio(EMAIL, bits)
        resposta = cr.resolver_desafio(d['token'], d['bits'])
        self.assertFalse(self.p.conferir('outra@exemplo.com', d['token'], resposta, bits))   # é deste e-mail
        self.assertFalse(self.p.conferir(EMAIL, d['token'], 'nada', bits))
        self.assertTrue(self.p.conferir(EMAIL, d['token'], resposta, bits))
        self.assertFalse(self.p.conferir(EMAIL, d['token'], resposta, bits))                 # uso único

    def test_desafio_assinado_e_com_validade(self):
        d = self.p.novo_desafio(EMAIL, cr.DESAFIO_BITS_MIN)
        forjado = d['token'].replace(f'.{cr.DESAFIO_BITS_MIN}.', '.1.', 1)
        self.assertFalse(self.p.conferir(EMAIL, forjado, cr.resolver_desafio(forjado, 1), 1))
        resposta = cr.resolver_desafio(d['token'], d['bits'])
        self.t[0] += cr.DESAFIO_SEGUNDOS + 1
        self.assertFalse(self.p.conferir(EMAIL, d['token'], resposta, d['bits']))

    def test_dificuldade_sobe_e_tem_teto(self):
        for _ in range(cr.BLOQUEIO_APOS - 1):
            self.p.errou(EMAIL, '1.1.1.1')
        bits = self.p.bits_exigidos(EMAIL, '1.1.1.1')
        self.assertGreater(bits, cr.DESAFIO_BITS_MIN)
        self.assertLessEqual(bits, cr.DESAFIO_BITS_MAX)

    def test_bloqueio_temporario_e_acerto_zera(self):
        for _ in range(cr.BLOQUEIO_APOS):
            self.p.errou(EMAIL, '1.1.1.1')
        self.assertTrue(self.p.bloqueado(EMAIL))
        self.t[0] += cr.BLOQUEIO_MINUTOS * 60 + 1
        self.assertFalse(self.p.bloqueado(EMAIL))
        self.p.errou('b@exemplo.com', '2.2.2.2')
        self.p.errou('b@exemplo.com', '2.2.2.2')
        self.p.acertou('b@exemplo.com')
        self.p.errou('b@exemplo.com', '2.2.2.2')
        self.assertEqual(self.p.bits_exigidos('b@exemplo.com', '3.3.3.3'), 0)


class TestRotas(unittest.TestCase):
    def setUp(self):
        self.contas, self.enviados, self.relogio = montar()
        self.c = TestClient(criar_app(ServicoFalso(), contas=self.contas))

    def _cadastrar_e_confirmar(self, cliente=None):
        c = cliente or self.c
        r = c.post('/api/conta/cadastro', json=dict(nome=NOME, email=EMAIL, senha=SENHA, aceite=True))
        self.assertEqual(r.status_code, 202, r.text)
        r = c.post('/api/conta/confirmar', json=dict(email=EMAIL, codigo=codigo_de(self.enviados)))
        self.assertEqual(r.status_code, 200, r.text)
        return r

    def test_saude_diz_que_tem_contas(self):
        self.assertTrue(self.c.get('/saude').json()['contas'])

    def test_fluxo_completo_com_cookie_httponly(self):
        r = self._cadastrar_e_confirmar()
        cookie = r.headers['set-cookie']
        self.assertIn('lexo_sessao=', cookie)
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=lax', cookie)
        eu = self.c.get('/api/conta')
        self.assertEqual(eu.json(), dict(nome=NOME, email=EMAIL, dois_fatores=False, dois_fatores_disponivel=True,
                                         sessoes=1, avisar_entrada=True, email_pendente=None,
                                         guardar_conversas=False, conversas_disponivel=True,
                                         versao_documentos='termos-x.politica-y'))
        self.assertEqual(eu.headers['cache-control'], 'no-store')
        self.assertEqual(self.c.post('/api/conta/sair').status_code, 204)
        self.assertEqual(self.c.get('/api/conta').status_code, 401)
        r = self.c.post('/api/conta/entrar', json=dict(email=EMAIL, senha=SENHA))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.c.get('/api/conta').status_code, 200)

    def test_cadastro_exige_aceite(self):
        r = self.c.post('/api/conta/cadastro', json=dict(nome=NOME, email=EMAIL, senha=SENHA))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.enviados, [])

    def test_mesma_resposta_exista_ou_nao_o_email(self):
        self._cadastrar_e_confirmar()
        novo = self.c.post('/api/conta/cadastro', json=dict(nome=NOME, email='nova@exemplo.com', senha=SENHA, aceite=True))
        repetido = self.c.post('/api/conta/cadastro', json=dict(nome=NOME, email=EMAIL, senha=SENHA, aceite=True))
        self.assertEqual((novo.status_code, novo.json()), (repetido.status_code, repetido.json()))
        a = self.c.post('/api/conta/esqueci', json=dict(email=EMAIL))
        b = self.c.post('/api/conta/esqueci', json=dict(email='ninguem@exemplo.com'))
        self.assertEqual((a.status_code, a.json()), (b.status_code, b.json()))
        x = self.c.post('/api/conta/entrar', json=dict(email=EMAIL, senha='senha errada qualquer'))
        y = self.c.post('/api/conta/entrar', json=dict(email='ninguem@exemplo.com', senha=SENHA))
        self.assertEqual((x.status_code, x.json()), (y.status_code, y.json()))

    def test_pedido_de_outro_site_e_recusado(self):
        r = self.c.post('/api/conta/entrar', json=dict(email=EMAIL, senha=SENHA), headers={'Origin': 'https://outro.site'})
        self.assertEqual(r.status_code, 403)

    def _entrar(self, senha, email=EMAIL):
        """Entra resolvendo o desafio quando a rota pede (como faz a página)."""
        r = self.c.post('/api/conta/entrar', json=dict(email=email, senha=senha))
        if r.status_code == 428:
            d = r.json()['detail']['desafio']
            r = self.c.post('/api/conta/entrar', json=dict(email=email, senha=senha, desafio=d['token'],
                                                           resposta=cr.resolver_desafio(d['token'], d['bits'])))
        return r

    def test_protecao_progressiva_na_rota(self):
        self._cadastrar_e_confirmar()
        self.c.post('/api/conta/sair')
        for _ in range(cr.DESAFIO_APOS):
            self.assertEqual(self.c.post('/api/conta/entrar', json=dict(email=EMAIL, senha='errada qualquer x')
                                         ).status_code, 401)
        r = self.c.post('/api/conta/entrar', json=dict(email=EMAIL, senha=SENHA))
        self.assertEqual(r.status_code, 428)                                       # nem a senha certa passa sem o desafio
        self.assertEqual(r.json()['detail']['desafio']['bits'], cr.DESAFIO_BITS_MIN)
        self.assertEqual(self._entrar(SENHA).status_code, 200)                     # com o desafio, entra
        self.c.post('/api/conta/sair')
        self.assertEqual(self.c.post('/api/conta/entrar', json=dict(email=EMAIL, senha=SENHA)).status_code, 200)

    def test_bloqueio_temporario_tambem_para_email_sem_conta(self):
        protecao = self.c.app.state.protecao_contas
        for email in (EMAIL, 'ninguem@exemplo.com'):
            for _ in range(cr.BLOQUEIO_APOS):
                protecao.errou(email, '5.5.5.5')
            r = self.c.post('/api/conta/entrar', json=dict(email=email, senha=SENHA))
            self.assertEqual(r.status_code, 429)
            self.assertIn('15 minutos', r.json()['detail'])

    def test_2fa_pelas_rotas(self):
        self._cadastrar_e_confirmar()
        outro = TestClient(self.c.app)
        self.assertEqual(outro.post('/api/conta/entrar', json=dict(email=EMAIL, senha=SENHA)).status_code, 200)
        self.assertEqual(self.c.get('/api/conta').json()['sessoes'], 2)
        inicio = self.c.post('/api/conta/2fa/iniciar', json=dict(senha=SENHA))
        self.assertEqual(inicio.status_code, 200, inicio.text)
        segredo = segredo_de(inicio.json())
        r = self.c.post('/api/conta/2fa/ativar', json=dict(codigo=codigo_totp(segredo, self.relogio())))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(len(r.json()['recuperacao']), cn.RECUPERACAO_QTD)
        self.assertEqual(outro.get('/api/conta').status_code, 401)                 # o outro dispositivo saiu
        self.assertTrue(self.c.get('/api/conta').json()['dois_fatores'])
        self.c.post('/api/conta/sair')
        r = self.c.post('/api/conta/entrar', json=dict(email=EMAIL, senha=SENHA))
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('set-cookie', r.headers)                                  # sem sessão antes do código
        token = r.json()['segundo_fator']
        self.relogio.andar(seconds=30)
        r = self.c.post('/api/conta/entrar/2fa', json=dict(token=token, codigo=codigo_totp(segredo, self.relogio())))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn('lexo_sessao=', r.headers['set-cookie'])
        self.assertEqual(self.c.get('/api/conta').status_code, 200)

    def test_encerrar_outras_sessoes_pela_rota(self):
        self._cadastrar_e_confirmar()
        outro = TestClient(self.c.app)
        outro.post('/api/conta/entrar', json=dict(email=EMAIL, senha=SENHA))
        r = self.c.post('/api/conta/sessoes/encerrar-outras')
        self.assertEqual(r.json()['sessoes'], 1)
        self.assertEqual(outro.get('/api/conta').status_code, 401)
        self.assertEqual(self.c.get('/api/conta').status_code, 200)

    def test_redefinir_pela_rota_e_pagina_sem_referrer(self):
        self._cadastrar_e_confirmar()
        self.c.post('/api/conta/esqueci', json=dict(email=EMAIL))
        r = self.c.post('/api/conta/redefinir', json=dict(token=token_de(self.enviados), senha='outra frase longa e minha'))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.c.get('/api/conta').status_code, 401)               # a sessão antiga caiu
        pagina = self.c.get('/redefinir')
        self.assertEqual(pagina.headers['referrer-policy'], 'no-referrer')
        self.assertIn('Criar uma senha nova', pagina.text)

    def test_excluir_pela_rota(self):
        self._cadastrar_e_confirmar()
        self.assertEqual(self.c.post('/api/conta/excluir', json=dict(senha='senha errada qualquer')).status_code, 401)
        self.assertEqual(self.c.post('/api/conta/excluir', json=dict(senha=SENHA)).status_code, 200)
        self.assertIsNone(self.contas.db.por_email(EMAIL))

    def test_controle_pelas_rotas(self):
        self._cadastrar_e_confirmar()
        self.assertEqual(self.c.post('/api/conta/nome', json=dict(nome='Maria Lima')).json()['nome'], 'Maria Lima')
        r = self.c.post('/api/conta/preferencias', json=dict(avisar_entrada=False))
        self.assertFalse(r.json()['avisar_entrada'])
        self.assertFalse(self.c.get('/api/conta').json()['avisar_entrada'])
        r = self.c.post('/api/conta/email', json=dict(senha=SENHA, email='nova@exemplo.com'))
        self.assertEqual(r.status_code, 202, r.text)
        self.assertEqual(self.c.get('/api/conta').json()['email_pendente'], 'nova@exemplo.com')
        r = self.c.post('/api/conta/email/confirmar', json=dict(codigo=codigo_de(self.enviados)))
        self.assertEqual(r.json()['email'], 'nova@exemplo.com')
        r = self.c.post('/api/conta/senha', json=dict(atual=SENHA, nova='girassol na janela azul'))
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.c.get('/api/conta').status_code, 200)                # esta sessão continua
        r = self.c.get('/api/conta/dados')
        self.assertIn('attachment', r.headers['content-disposition'])
        self.assertEqual(r.json()['email'], 'nova@exemplo.com')
        self.assertEqual(self.c.post('/api/conta/nome', json=dict(nome='X'), headers={'Origin': 'https://outro.site'}
                                     ).status_code, 403)

    def test_entrada_manda_aviso_por_email(self):
        self._cadastrar_e_confirmar()
        self.c.post('/api/conta/sair')
        self.c.post('/api/conta/entrar', json=dict(email=EMAIL, senha=SENHA))
        self.assertIn('Nova entrada', self.enviados[-1]['assunto'])

    def test_botao_entrar_ja_vem_visivel_da_pagina(self):
        self.assertIn('id="entrarBtn">', self.c.get('/').text)
        self.assertIn('id="entrarBtn" hidden', TestClient(criar_app(ServicoFalso())).get('/').text)

    def test_sem_contas_as_rotas_nao_existem(self):
        c = TestClient(criar_app(ServicoFalso()))
        self.assertFalse(c.get('/saude').json()['contas'])
        self.assertEqual(c.post('/api/conta/entrar', json=dict(email=EMAIL, senha=SENHA)).status_code, 404)


class TestControleDaPessoa(unittest.TestCase):
    def setUp(self):
        self.contas, self.enviados, self.relogio = montar()
        self.contas.cadastrar(NOME, EMAIL, SENHA)
        self.conta = self.contas.confirmar(EMAIL, codigo_de(self.enviados))

    def test_trocar_o_nome(self):
        self.assertEqual(self.contas.atualizar_nome(self.conta, '  Maria   S. Lima ')['nome'], 'Maria S. Lima')
        with self.assertRaises(cn.ErroConta):
            self.contas.atualizar_nome(self.conta, '   ')

    def test_trocar_a_senha_pede_a_atual_e_derruba_os_outros(self):
        aqui, outro = self.contas.nova_sessao(self.conta['id']), self.contas.nova_sessao(self.conta['id'])
        with self.assertRaises(cn.ErroConta):
            self.contas.trocar_senha(self.conta, 'senha errada qualquer', 'girassol na janela azul', aqui)
        with self.assertRaises(cn.ErroConta):
            self.contas.trocar_senha(self.conta, SENHA, '123456789012', aqui)
        with self.assertRaises(cn.ErroConta):
            self.contas.trocar_senha(self.conta, SENHA, SENHA, aqui)
        self.contas.trocar_senha(self.conta, SENHA, 'girassol na janela azul', aqui)
        self.assertIn('senha foi trocada', self.enviados[-1]['assunto'])
        self.assertIsNotNone(self.contas.conta_da_sessao(aqui))
        self.assertIsNone(self.contas.conta_da_sessao(outro))
        self.assertTrue(self.contas.entrar(EMAIL, 'girassol na janela azul'))

    def test_trocar_o_email_com_codigo_no_novo_e_aviso_no_antigo(self):
        with self.assertRaises(cn.ErroConta):
            self.contas.pedir_troca_email(self.conta, 'senha errada qualquer', 'nova@exemplo.com')
        self.contas.pedir_troca_email(self.conta, SENHA, ' Nova@Exemplo.com ')
        self.assertEqual(self.enviados[-1]['para'], 'nova@exemplo.com')
        codigo = codigo_de(self.enviados)
        conta = self.contas.db.por_id(self.conta['id'])
        self.assertEqual(conta['email'], EMAIL)                                     # ainda não mudou
        with self.assertRaises(cn.ErroConta):
            self.contas.confirmar_troca_email(conta, '000000' if codigo != '000000' else '111111')
        conta = self.contas.confirmar_troca_email(conta, codigo)
        self.assertEqual(conta['email'], 'nova@exemplo.com')
        self.assertEqual(self.enviados[-1]['para'], EMAIL)                          # aviso no e-mail antigo
        self.assertTrue(self.contas.entrar('nova@exemplo.com', SENHA))

    def test_email_de_outra_conta_nao_e_revelado_nem_usado(self):
        self.contas.cadastrar('Outra Pessoa', 'outra@exemplo.com', 'girassol na janela azul')
        self.contas.confirmar('outra@exemplo.com', codigo_de(self.enviados))
        antes = len(self.enviados)
        self.contas.pedir_troca_email(self.conta, SENHA, 'outra@exemplo.com')        # sem erro
        self.assertEqual(len(self.enviados), antes + 1)
        self.assertIsNone(re.search(r'\b\d{6}\b', self.enviados[-1]['corpo']))    # sem código
        self.assertIsNone(self.contas.db.por_id(self.conta['id'])['email_pendente'])

    def test_aviso_de_entrada_pode_ser_desligado(self):
        self.contas.avisar_entrada(self.conta)
        self.assertIn('Nova entrada', self.enviados[-1]['assunto'])
        self.assertIn('horário de Brasília', self.enviados[-1]['corpo'])
        conta = self.contas.preferencias(self.conta, False)
        antes = len(self.enviados)
        self.contas.avisar_entrada(conta)
        self.assertEqual(len(self.enviados), antes)

    def test_exportar_sem_hash_nem_segredo(self):
        dados = self.contas.exportar(self.contas.db.por_id(self.conta['id']))
        self.assertEqual((dados['nome'], dados['email']), (NOME, EMAIL))
        self.assertEqual(dados['versao_dos_termos_e_da_politica_aceitos'], 'termos-x.politica-y')
        self.assertNotIn('argon2', str(dados))


class TestHttps(unittest.TestCase):
    def setUp(self):
        self.contas, self.enviados, _ = montar()
        self.app = criar_app(ServicoFalso(), contas=self.contas, exigir_https=True)

    def test_recusa_http_fora_do_proprio_computador(self):
        c = TestClient(self.app, base_url='http://lexo.exemplo')
        r = c.post('/api/conta/entrar', json=dict(email=EMAIL, senha=SENHA))
        self.assertEqual(r.status_code, 403)
        self.assertIn('https://', r.json()['detail'])
        self.assertEqual(c.get('/redefinir').status_code, 403)
        self.assertEqual(c.get('/saude').status_code, 200)                         # o resto do site não muda

    def test_em_https_cookie_secure_e_hsts(self):
        c = TestClient(self.app, base_url='https://lexo.exemplo')
        r = c.post('/api/conta/cadastro', json=dict(nome=NOME, email=EMAIL, senha=SENHA, aceite=True))
        self.assertEqual(r.status_code, 202)
        self.assertIn('max-age=', r.headers['strict-transport-security'])
        r = c.post('/api/conta/confirmar', json=dict(email=EMAIL, codigo=codigo_de(self.enviados)))
        self.assertIn('Secure', r.headers['set-cookie'])

    def test_no_proprio_computador_funciona_sem_tls(self):
        c = TestClient(self.app, base_url='http://127.0.0.1:8000')
        r = c.post('/api/conta/entrar', json=dict(email=EMAIL, senha=SENHA))
        self.assertEqual(r.status_code, 401)


if __name__ == '__main__':
    unittest.main()
