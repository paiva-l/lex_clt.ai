"""Armadilhas (honeytokens): iscas que ninguém de boa-fé usa, para saber cedo de uma tentativa de invasão.

Duas iscas, nenhuma na página que a pessoa abre:

1. Caminhos que robôs de invasão procuram (`/.env`, `/.git/config`, `/wp-login.php`...). O serviço não tem nada
   disso; quem pede é varredura automática. O pedido vira o evento `armadilha_caminho` no registro de abuso (sem IP:
   a origem é o código diário de `abuso.py`) e recebe 404, como qualquer caminho inexistente. É ruído comum na
   internet, então não manda e-mail: aparece no resumo do abuso (scripts/resumo_abuso.py).
2. A chave-isca (`LEXIA_ISCA_CHAVE`, no formato de uma chave de verdade `lx_...`). Ela só aparece no `/.env` falso
   e não abre nada. Se alguém a usa num `Authorization: Bearer`, essa pessoa leu o arquivo falso e está tentando
   entrar: evento `armadilha_chave`, 401 igual ao de uma chave errada (quem tenta não descobre que caiu na isca) e
   e-mail de alerta ao contato, no máximo um a cada `intervalo_alerta` segundos.

A chave-isca fica só no ambiente (`.env.servico.local`, fora do Git). Sem ela, o `/.env` falso não existe (404) e
só a isca 1 funciona.
"""
from __future__ import annotations

import hmac
import threading
import time

# Caminhos que as varreduras mais pedem ("navegação forçada": digitar /admin e parecidos atrás de uma página
# escondida). Comparados em minúsculas e sem a barra final. O serviço não tem nenhuma página de administração.
CAMINHOS_ISCA = frozenset({
    '/.env', '/.env.local', '/.env.production', '/.aws/credentials', '/xmlrpc.php', '/config.json', '/config.php',
    '/backup.sql', '/dump.sql', '/server-status', '/server-info', '/.ds_store', '/id_rsa', '/admin.php',
    '/login.php', '/console', '/debug', '/actuator', '/swagger', '/swagger-ui', '/graphql', '/phpinfo.php', '/adminer', '/adminer.php',
})
# e tudo o que começa com estes (por exemplo /admin/login, /wp-admin/setup.php, /.git/HEAD)
PREFIXOS_ISCA = ('/admin', '/administrator', '/administrador', '/painel', '/dashboard', '/gerenciar', '/cpanel',
                 '/wp-', '/wordpress', '/phpmyadmin', '/pma', '/.git', '/.svn', '/.env', '/actuator/', '/swagger-ui/')


def env_falso(chave_isca: str) -> str:
    """Conteúdo do `/.env` falso: parece um arquivo esquecido, mas só a chave-isca é "verdadeira" (e não abre nada)."""
    return ('# producao\n'
            'APP_ENV=production\n'
            'LEXIA_API_URL=/v1/perguntar\n'
            f'LEXIA_API_KEY={chave_isca}\n'
            'DB_HOST=127.0.0.1\n'
            'DB_USER=lexia\n'
            'DB_PASSWORD=trocar-depois\n')


class Armadilhas:
    """`avisar(assunto, corpo)` manda o alerta (e-mail); `anotar(evento, request)` grava no registro de abuso."""

    def __init__(self, chave_isca: str | None, anotar, avisar=None, intervalo_alerta=600, relogio=time.monotonic):
        chave_isca = (chave_isca or '').strip()
        self.chave_isca = chave_isca if len(chave_isca) >= 20 else ''
        self.anotar, self.avisar = anotar, avisar
        self.intervalo_alerta, self.relogio = intervalo_alerta, relogio
        self._ultimo_alerta = None
        self._trava = threading.Lock()

    @staticmethod
    def caminho_isca(caminho: str) -> bool:
        c = (caminho or '').rstrip('/').lower()
        return c in CAMINHOS_ISCA or any(c == p.rstrip('/') or c.startswith(p if p.endswith(('/', '-')) else p + '/')
                                         or (not p.endswith(('/', '-')) and c.startswith(p + '.')) for p in PREFIXOS_ISCA)

    def chave_usada(self, cabecalho: str | None) -> bool:
        if not self.chave_isca or not cabecalho or not cabecalho.lower().startswith('bearer '):
            return False
        return hmac.compare_digest(cabecalho[7:].strip().encode(), self.chave_isca.encode())

    def caiu_no_caminho(self, request):
        self.anotar('armadilha_caminho', request)

    def caiu_na_chave(self, request):
        self.anotar('armadilha_chave', request)
        if self.avisar is None:
            return
        with self._trava:
            agora = self.relogio()
            if self._ultimo_alerta is not None and agora - self._ultimo_alerta < self.intervalo_alerta:
                return
            self._ultimo_alerta = agora
        quando = time.strftime('%d/%m/%Y %H:%M')
        self.avisar('[Lexo.AI] alerta de segurança: chave-isca usada',
                    f'Em {quando} (horário do servidor), alguém usou a chave-isca no caminho {request.url.path}.\n\n'
                    'Essa chave só existe no /.env falso: quem a usa leu o arquivo e está tentando entrar. Ela não abre '
                    'nada e a pessoa recebeu 401, como numa chave errada.\n\n'
                    'O que fazer: ver logs/abuso.jsonl (eventos armadilha_*) e scripts/resumo_abuso.py; se houver muitos '
                    'eventos da mesma origem, seguir docs/incidente_seguranca.md. Outros alertas iguais ficam '
                    f'em silêncio por {self.intervalo_alerta // 60} minutos.\n')
