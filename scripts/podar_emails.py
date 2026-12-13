"""Prazo de guarda dos e-mails da Lexo.AI (avaliações e alertas): 90 dias, como os registros (docs/lgpd.md).

Os e-mails não têm dado pessoal (nem texto de pergunta nem IP), mas ficam na caixa do Gmail de quem mantém o
serviço, fora da poda automática dos registros. Este script procura, pela conta de LEXIA_SMTP_USUARIO (a mesma senha
de app do envio, por IMAP), os e-mails com assunto "[Lexo.AI]" enviados por ela mesma há mais de N dias e os
manda para a lixeira do Gmail, que os apaga de vez em 30 dias.

Os pedidos do titular ("[Lexo.AI titular] ...") ficam 5 anos e nunca entram aqui. A busca do Gmail por assunto
ignora a pontuação e acharia esses também; por isso o assunto de cada e-mail achado é conferido antes de apagar.

  python scripts/podar_emails.py              # só conta (padrão)
  python scripts/podar_emails.py --apagar     # manda para a lixeira
  python scripts/podar_emails.py --dias 90 --apagar
"""
from __future__ import annotations

import argparse
import email
import email.policy
import imaplib
import os
import re
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

ASSUNTO = '[Lexo.AI]'
MESES = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split()


def data_imap(d: date) -> str:
    return f'{d.day:02d}-{MESES[d.month - 1]}-{d.year}'


def pasta_com(imap, atributo: str) -> str:
    """Nome da pasta do Gmail com o atributo (\\All, \\Trash), que muda com o idioma da conta."""
    _, linhas = imap.list()
    for linha in linhas or []:
        texto = linha.decode('utf-8', 'replace')
        if atributo in texto:
            return re.search(r'"([^"]+)"\s*$', texto).group(1) if texto.endswith('"') else texto.rsplit(' ', 1)[-1]
    raise SystemExit(f'pasta {atributo} não encontrada (a conta é do Gmail?)')


def procurar(imap, usuario: str, dias: int, hoje: date | None = None) -> list[bytes]:
    antes = data_imap((hoje or date.today()) - timedelta(days=dias))
    imap.select(f'"{pasta_com(imap, chr(92) + "All")}"')
    _, dados = imap.uid('SEARCH', None, f'(FROM "{usuario}" SUBJECT "{ASSUNTO}" BEFORE {antes})')
    uids = dados[0].split() if dados and dados[0] else []
    return [u for u, assunto in assuntos(imap, uids) if entra_na_poda(assunto)]


def entra_na_poda(assunto: str) -> bool:
    """Só avaliações e alertas: assunto começando com "[Lexo.AI]" exato (não "[Lexo.AI titular]")."""
    return assunto.strip().startswith(ASSUNTO)


def assuntos(imap, uids: list[bytes]):
    """(uid, assunto já decodificado) de cada e-mail, sem marcar como lido."""
    for i in range(0, len(uids), 200):
        _, partes = imap.uid('FETCH', b','.join(uids[i:i + 200]).decode(), '(UID BODY.PEEK[HEADER.FIELDS (SUBJECT)])')
        for parte in partes or []:
            if not isinstance(parte, tuple):
                continue
            uid = re.search(rb'UID (\d+)', parte[0])
            if uid:
                msg = email.message_from_bytes(parte[1], policy=email.policy.default)
                yield uid.group(1), str(msg.get('Subject') or '')


def podar(usuario: str, senha: str, dias: int, apagar: bool, host: str = 'imap.gmail.com') -> int:
    """Quantos e-mails passaram do prazo (e, com `apagar`, foram para a lixeira)."""
    imap = imaplib.IMAP4_SSL(host)
    try:
        imap.login(usuario, senha)
        uids = procurar(imap, usuario, dias)
        if uids and apagar:
            for i in range(0, len(uids), 500):
                imap.uid('STORE', b','.join(uids[i:i + 500]).decode(), '+X-GM-LABELS', '(\\Trash)')
        return len(uids)
    finally:
        try:
            imap.logout()
        except Exception:
            pass


def podar_gmail(gmail, usuario: str, dias: int, apagar: bool, hoje: date | None = None) -> int:
    """O mesmo pela API HTTPS do Gmail (src/integracao/gmail_api.py), onde o IMAP não sai."""
    antes = ((hoje or date.today()) - timedelta(days=dias)).strftime('%Y/%m/%d')
    ids = [i for i in gmail.procurar(f'from:{usuario} subject:"{ASSUNTO}" before:{antes}')
           if entra_na_poda(gmail.assunto(i))]
    if apagar:
        for i in ids:
            gmail.lixeira(i)
    return len(ids)


def main():
    from scripts.servir_lexia import carregar_env_local
    ap = argparse.ArgumentParser()
    ap.add_argument('--dias', type=int, default=int(os.environ.get('LEXIA_RETENCAO_DIAS') or 90))
    ap.add_argument('--apagar', action='store_true', help='manda para a lixeira (sem isso, só conta)')
    args = ap.parse_args()
    carregar_env_local()
    usuario, senha = os.environ.get('LEXIA_SMTP_USUARIO'), os.environ.get('LEXIA_SMTP_SENHA')
    from src.integracao.gmail_api import Gmail
    gmail = Gmail.do_ambiente(os.environ)
    if gmail is not None and usuario:
        n = podar_gmail(gmail, usuario, args.dias, args.apagar)
        print(f'{n} e-mails "{ASSUNTO}" com mais de {args.dias} dias (API do Gmail)')
        return
    if not usuario or not senha:
        raise SystemExit('defina LEXIA_SMTP_USUARIO e LEXIA_SMTP_SENHA (os mesmos do envio das avaliações)')
    n = podar(usuario, senha, args.dias, args.apagar, os.environ.get('LEXIA_IMAP_HOST') or 'imap.gmail.com')
    print(f'{n} e-mails "{ASSUNTO}" com mais de {args.dias} dias')
    if n and args.apagar:
        print('enviados para a lixeira do Gmail (apagados de vez em 30 dias)')


if __name__ == '__main__':
    main()
