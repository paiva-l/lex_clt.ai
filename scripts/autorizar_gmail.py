"""Autoriza uma vez a API do Gmail para a Lexo.AI mandar e-mails onde o SMTP não sai (Hugging Face).

Antes, no Google Cloud Console (projeto da conta Gmail que manda os e-mails):
  1. APIs e serviços > Biblioteca > "Gmail API" > Ativar.
  2. Tela de consentimento OAuth: tipo Externo, publicar ("Em produção"; em "Teste" o token vence em 7 dias).
  3. Credenciais > Criar credenciais > ID do cliente OAuth > tipo "App para computador" > baixar o JSON.

Depois:
  python scripts/autorizar_gmail.py C:/caminho/client_secret_....json

Abre o navegador para você entrar com a conta do LEXIA_SMTP_USUARIO e aceitar. O Google avisa que o app não foi
verificado: é o seu próprio app ("Avançado" > "Acessar"). O script grava LEXIA_GMAIL_CLIENT_ID,
LEXIA_GMAIL_CLIENT_SECRET e LEXIA_GMAIL_REFRESH_TOKEN no .env.servico.local (fora do git) e não mostra nenhum deles.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.server
import json
import secrets
import sys
import threading
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.integracao.gmail_api import ESCOPO, TOKEN  # noqa: E402

AUTORIZAR = 'https://accounts.google.com/o/oauth2/v2/auth'


def gravar_env(caminho: Path, valores: dict) -> None:
    linhas = caminho.read_text(encoding='utf-8').splitlines() if caminho.exists() else []
    linhas = [l for l in linhas if l.split('=', 1)[0].strip() not in valores]
    linhas += [f'{k}={v}' for k, v in valores.items()]
    caminho.write_text('\n'.join(linhas) + '\n', encoding='utf-8', newline='\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cliente', type=Path, help='JSON do ID do cliente OAuth (App para computador)')
    ap.add_argument('--env', type=Path, default=ROOT / '.env.servico.local')
    args = ap.parse_args()
    dados = json.loads(args.cliente.read_text(encoding='utf-8'))
    dados = dados.get('installed') or dados.get('web') or dados
    cliente_id, cliente_segredo = dados['client_id'], dados['client_secret']

    estado, verificador = secrets.token_urlsafe(24), secrets.token_urlsafe(64)
    desafio = base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest()).decode().rstrip('=')
    recebido = {}

    class Retorno(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            if q.get('state', [''])[0] == estado:
                recebido.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write('<p>Pronto. Pode fechar esta aba e voltar ao terminal.</p>'.encode())

        def log_message(self, *_):
            pass

    servidor = http.server.HTTPServer(('127.0.0.1', 0), Retorno)
    retorno = f'http://127.0.0.1:{servidor.server_port}/'
    url = AUTORIZAR + '?' + urllib.parse.urlencode({
        'client_id': cliente_id, 'redirect_uri': retorno, 'response_type': 'code', 'scope': ESCOPO,
        'access_type': 'offline', 'prompt': 'consent', 'state': estado,
        'code_challenge': desafio, 'code_challenge_method': 'S256'})
    threading.Thread(target=servidor.handle_request, daemon=True).start()
    print('Abrindo o navegador para autorizar. Se não abrir, copie este endereço:\n' + url)
    webbrowser.open(url)
    while 'code' not in recebido and 'error' not in recebido:
        threading.Event().wait(0.5)
    servidor.server_close()
    if 'error' in recebido:
        raise SystemExit(f'autorização recusada: {recebido["error"]}')

    corpo = urllib.parse.urlencode({'code': recebido['code'], 'client_id': cliente_id, 'client_secret': cliente_segredo,
                                    'redirect_uri': retorno, 'grant_type': 'authorization_code',
                                    'code_verifier': verificador}).encode()
    with urllib.request.urlopen(urllib.request.Request(TOKEN, data=corpo), timeout=20) as r:
        token = json.loads(r.read().decode())
    if not token.get('refresh_token'):
        raise SystemExit('o Google não devolveu o token de atualização; rode de novo')
    gravar_env(args.env, {'LEXIA_GMAIL_CLIENT_ID': cliente_id, 'LEXIA_GMAIL_CLIENT_SECRET': cliente_segredo,
                          'LEXIA_GMAIL_REFRESH_TOKEN': token['refresh_token']})
    print(f'Autorizado. As três chaves LEXIA_GMAIL_* foram gravadas em {args.env.name}.')


if __name__ == '__main__':
    main()
