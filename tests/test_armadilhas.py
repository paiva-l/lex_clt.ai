"""Armadilhas (honeytokens): caminhos-isca e chave-isca do /.env falso."""
import threading
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from src.integracao.abuso import RegistroAbuso
from src.integracao.api import criar_app
from src.integracao.armadilhas import Armadilhas
from tests.test_lgpd import ServicoFalso

ISCA = 'lx_' + 'i' * 43
WEB = Path(__file__).resolve().parents[1] / 'src' / 'integracao' / 'web'


class Enviador:
    def __init__(self):
        self.mensagens, self.chegou = [], threading.Event()

    def enviar_mensagem(self, assunto, corpo, responder_para=None):
        self.mensagens.append((assunto, corpo))
        self.chegou.set()
        return True


def _app(chave_isca=ISCA, enviador=None):
    eventos = []
    abuso = RegistroAbuso(registrar=eventos.append, aviso=lambda m: None)
    return TestClient(criar_app(ServicoFalso(), abuso=abuso, enviador=enviador, chave_isca=chave_isca)), eventos


class TestCaminhosIsca(unittest.TestCase):
    def test_varredura_recebe_404_e_vira_evento_sem_ip(self):
        c, eventos = _app()
        for caminho in ('/.git/config', '/wp-login.php', '/wp-admin/', '/ADMIN', '/phpmyadmin'):
            r = c.get(caminho)
            self.assertEqual(r.status_code, 404, caminho)
            self.assertEqual(r.json(), {'detail': 'Not Found'})
        self.assertEqual([e['evento'] for e in eventos], ['armadilha_caminho'] * 5)
        self.assertNotIn('testclient', str(eventos))            # a origem é o código diário, nunca o IP
        self.assertEqual(c.get('/saude').status_code, 200)      # caminhos de verdade seguem normais

    def test_env_falso_so_existe_com_a_isca_e_nao_tem_segredo_real(self):
        c, _ = _app()
        r = c.get('/.env')
        self.assertEqual(r.status_code, 200)
        self.assertIn(f'LEXIA_API_KEY={ISCA}', r.text)
        for real in ('LEXIA_CHAVE_CONTAS', 'GROQ', 'SMTP', 'DATAJUD'):
            self.assertNotIn(real, r.text)
        c, _ = _app(chave_isca=None)
        self.assertEqual(c.get('/.env').status_code, 404)


class TestNavegacaoForcada(unittest.TestCase):
    def test_admin_e_variacoes_dao_404_igual_a_pagina_inexistente_e_ficam_anotados(self):
        c, eventos = _app()
        inexistente = c.get('/pagina-que-nao-existe')
        for caminho in ('/admin', '/admin/', '/Admin', '/admin/login', '/admin/../admin', '/admin.php', '/administrador',
                        '/painel', '/dashboard', '/wp-admin/install.php', '/.git/HEAD', '/adminer'):
            r = c.get(caminho)
            self.assertEqual((r.status_code, r.json()), (inexistente.status_code, inexistente.json()), caminho)
        self.assertEqual(sum(e['evento'] == 'armadilha_caminho' for e in eventos), 12)

    def test_paginas_de_verdade_nao_viram_isca(self):
        for caminho in ('/', '/advogados', '/calculadora', '/direitos', '/api/conta', '/api/perguntar', '/privacidade'):
            self.assertFalse(Armadilhas.caminho_isca(caminho), caminho)

    def test_mapa_das_rotas_e_documentacao_nao_ficam_a_mostra(self):
        c, _ = _app()
        for caminho in ('/openapi.json', '/docs', '/redoc', '/docs/oauth2-redirect'):
            self.assertEqual(c.get(caminho).status_code, 404, caminho)


class TestChaveIsca(unittest.TestCase):
    def test_quem_usa_a_isca_recebe_401_comum_e_o_contato_e_avisado(self):
        enviador = Enviador()
        c, eventos = _app(enviador=enviador)
        r = c.post('/v1/perguntar', json={'pergunta': 'teste'}, headers={'Authorization': f'Bearer {ISCA}'})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.json()['detail'], 'Chave da API ausente, inválida ou revogada.')
        self.assertEqual(r.headers['www-authenticate'], 'Bearer')
        self.assertTrue(enviador.chegou.wait(2))
        assunto, corpo = enviador.mensagens[0]
        self.assertIn('chave-isca', assunto)
        self.assertIn('/v1/perguntar', corpo)
        self.assertNotIn(ISCA, corpo)                           # o alerta não repete a isca
        self.assertEqual(eventos[-1]['evento'], 'armadilha_chave')

    def test_chave_comum_errada_nao_dispara(self):
        enviador = Enviador()
        c, eventos = _app(enviador=enviador)
        c.post('/v1/cancelar', headers={'Authorization': 'Bearer lx_outra'})
        self.assertFalse(any(e['evento'] == 'armadilha_chave' for e in eventos))
        self.assertEqual(enviador.mensagens, [])

    def test_alertas_seguidos_ficam_em_silencio_no_intervalo(self):
        avisos, agora = [], [0.0]
        a = Armadilhas(ISCA, lambda ev, req: None, lambda s, c: avisos.append(s), intervalo_alerta=600,
                       relogio=lambda: agora[0])

        class Pedido:
            class url:
                path = '/v1/perguntar'
        for t in (0, 100, 599, 601):
            agora[0] = t
            a.caiu_na_chave(Pedido())
        self.assertEqual(len(avisos), 2)

    def test_isca_curta_ou_vazia_fica_desligada(self):
        for isca in (None, '', 'lx_curta'):
            self.assertFalse(Armadilhas(isca, lambda *a: None).chave_usada(f'Bearer {isca}'))


class TestFrontLimpo(unittest.TestCase):
    def test_nenhuma_pagina_tem_chave_ou_isca(self):
        import re
        padrao = re.compile(r'lx_[A-Za-z0-9_-]{20,}|gsk_|sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,}|ghp_|'
                            r'-----BEGIN [A-Z ]*PRIVATE KEY|LEXIA_ISCA_CHAVE|api[_-]?key\s*[:=]\s*["\'][^"\']{8,}', re.I)
        for arquivo in WEB.rglob('*'):
            if arquivo.suffix in ('.html', '.js', '.css', '.json', '.webmanifest'):
                self.assertIsNone(padrao.search(arquivo.read_text(encoding='utf-8')), arquivo.name)


if __name__ == '__main__':
    unittest.main()
