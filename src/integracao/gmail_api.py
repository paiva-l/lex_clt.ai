"""E-mail pela API do Gmail (HTTPS, porta 443), para onde o SMTP (587) e o IMAP (993) não saem.

Mesma conta Gmail que já manda as avaliações e os códigos das contas; em vez da senha de app, um token de
atualização OAuth autorizado uma vez por `scripts/autorizar_gmail.py`. Escopo `gmail.modify`: mandar e mandar para
a lixeira os e-mails "[Lexo.AI]" antigos (scripts/podar_emails.py). Não lê o corpo de nenhum e-mail: a poda pede
só o cabeçalho Subject.

    LEXIA_GMAIL_CLIENT_ID, LEXIA_GMAIL_CLIENT_SECRET, LEXIA_GMAIL_REFRESH_TOKEN   (.env.servico.local ou segredos)
"""
from __future__ import annotations

import base64
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage

TOKEN = 'https://oauth2.googleapis.com/token'
API = 'https://gmail.googleapis.com/gmail/v1/users/me'
ESCOPO = 'https://www.googleapis.com/auth/gmail.modify'


class ErroGmail(Exception):
    pass


class Gmail:
    def __init__(self, client_id: str, client_secret: str, refresh_token: str, abrir=urllib.request.urlopen,
                 relogio=time.time):
        self.client_id, self.client_secret, self.refresh_token = client_id, client_secret, refresh_token
        self.abrir, self.relogio = abrir, relogio
        self._token, self._vence = None, 0.0
        self.trava = threading.Lock()

    @classmethod
    def do_ambiente(cls, ambiente) -> 'Gmail | None':
        campos = [ambiente.get(f'LEXIA_GMAIL_{n}') for n in ('CLIENT_ID', 'CLIENT_SECRET', 'REFRESH_TOKEN')]
        return cls(*campos) if all(campos) else None

    def _pedir(self, url, corpo=None, forma='json', metodo=None, autenticar=True):
        cabecalhos = {}
        dados = None
        if corpo is not None:
            if forma == 'json':
                dados, cabecalhos['Content-Type'] = json.dumps(corpo).encode(), 'application/json'
            else:
                dados = urllib.parse.urlencode(corpo).encode()
                cabecalhos['Content-Type'] = 'application/x-www-form-urlencoded'
        if autenticar:
            cabecalhos['Authorization'] = f'Bearer {self.token()}'
        pedido = urllib.request.Request(url, data=dados, headers=cabecalhos, method=metodo or ('POST' if dados else 'GET'))
        try:
            with self.abrir(pedido, timeout=20) as r:
                texto = r.read().decode()
                return json.loads(texto) if texto else {}
        except urllib.error.HTTPError as erro:
            raise ErroGmail(f'Gmail respondeu {erro.code}') from None     # sem token nem corpo na mensagem
        except (urllib.error.URLError, TimeoutError, OSError) as erro:
            raise ErroGmail(f'sem acesso ao Gmail ({type(erro).__name__})') from None

    def token(self) -> str:
        with self.trava:
            if self._token and self.relogio() < self._vence - 60:
                return self._token
            r = self._pedir(TOKEN, {'client_id': self.client_id, 'client_secret': self.client_secret,
                                    'refresh_token': self.refresh_token, 'grant_type': 'refresh_token'},
                            forma='form', autenticar=False)
            self._token, self._vence = r['access_token'], self.relogio() + float(r.get('expires_in') or 3600)
            return self._token

    def enviar(self, msg: EmailMessage) -> str:
        bruto = base64.urlsafe_b64encode(msg.as_bytes()).decode()
        return self._pedir(f'{API}/messages/send', {'raw': bruto}).get('id', '')

    def procurar(self, consulta: str) -> list[str]:
        ids, pagina = [], None
        while True:
            q = {'q': consulta, 'maxResults': 500, 'includeSpamTrash': 'false'}
            if pagina:
                q['pageToken'] = pagina
            r = self._pedir(f'{API}/messages?{urllib.parse.urlencode(q)}')
            ids += [m['id'] for m in r.get('messages') or []]
            pagina = r.get('nextPageToken')
            if not pagina:
                return ids

    def assunto(self, id_msg: str) -> str:
        q = urllib.parse.urlencode({'format': 'metadata', 'metadataHeaders': 'Subject'})
        r = self._pedir(f'{API}/messages/{urllib.parse.quote(id_msg)}?{q}')
        for cab in (r.get('payload') or {}).get('headers') or []:
            if cab.get('name', '').lower() == 'subject':
                return cab.get('value') or ''
        return ''

    def lixeira(self, id_msg: str) -> None:
        self._pedir(f'{API}/messages/{urllib.parse.quote(id_msg)}/trash', {}, metodo='POST')
