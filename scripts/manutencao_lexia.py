"""Manutenção dos prazos de guarda (docs/lgpd.md), para rodar sozinha todo dia (Airflow: DAG lexia_manutencao).

  python scripts/manutencao_lexia.py prazos    # aprovações, convites, chaves revogadas e registros técnicos
  python scripts/manutencao_lexia.py emails    # e-mails "[Lexo.AI]" com mais de 90 dias para a lixeira do Gmail

É a mesma limpeza que o serviço faz na partida (scripts/servir_lexia.py), sem depender de reiniciar o serviço.
Imprime só contagens. Sem banco ou sem as credenciais do Gmail, a etapa é pulada com aviso (código 0).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

REGISTROS = ('lexia_registro', 'abuso', 'api_uso', 'avaliacoes', 'consulta_processual', 'documentos')


def podar_prazos(anos: int, dias: int, logs: Path, url_banco: str | None) -> dict:
    from src.integracao import aprovacoes as ap
    from src.integracao import chaves_api as ca
    from src.integracao.contratacao import Convites
    from src.integracao.retencao import podar

    saida = dict(aprovacoes=None, convites=0, chaves=0, registros={})
    if url_banco:
        try:
            saida['aprovacoes'] = ap.AprovacoesPostgres(url_banco).podar(anos)
        except Exception as erro:
            print(f'aprovações: banco indisponível ({type(erro).__name__}); pulado', flush=True)
    convites = Path(os.environ.get('LEXIA_CONVITES_API') or ROOT / '.env.convites_api.json')
    if convites.exists():
        saida['convites'] = Convites(convites).podar(anos)
    chaves = Path(os.environ.get('LEXIA_CHAVES_API') or ROOT / '.env.chaves_api.json')
    if chaves.exists():
        saida['chaves'] = ca.podar(chaves, anos)
    import time
    for nome in REGISTROS:
        caminho = logs / f'{nome}.jsonl'
        if not caminho.exists():
            continue
        # O serviço grava nesses arquivos (e poda ao gravar). Mexido há menos de 1 min: fica para amanhã, para a
        # reescrita daqui não cruzar com uma linha sendo gravada.
        if time.time() - caminho.stat().st_mtime < 60:
            saida['registros'][nome] = 'em_uso_agora'
            continue
        saida['registros'][nome] = podar(caminho, dias)
    return saida


def main():
    from scripts.servir_lexia import carregar_env_local
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('etapa', choices=('prazos', 'emails'))
    ap.add_argument('--logs', default=str(ROOT / 'logs'))
    args = ap.parse_args()
    carregar_env_local()
    dias = int(os.environ.get('LEXIA_RETENCAO_DIAS') or 90)
    if args.etapa == 'prazos':
        from src.integracao.aprovacoes import ANOS_GUARDA
        from src.storage.pgvector_store import load_database_url
        anos = int(os.environ.get('LEXIA_GUARDA_APROVACOES_ANOS') or ANOS_GUARDA)
        url = os.environ.get('LEXIA_DATABASE_URL')
        if not url:
            try:
                url = load_database_url(ROOT / '.env.pgvector.local')
            except Exception:
                url = None
        print(json.dumps(podar_prazos(anos, dias, Path(args.logs), url), ensure_ascii=False), flush=True)
        return
    usuario, senha = os.environ.get('LEXIA_SMTP_USUARIO'), os.environ.get('LEXIA_SMTP_SENHA')
    if not usuario or not senha:
        print('e-mails: sem LEXIA_SMTP_USUARIO/LEXIA_SMTP_SENHA; pulado', flush=True)
        return
    from scripts.podar_emails import podar
    n = podar(usuario, senha, dias, True, os.environ.get('LEXIA_IMAP_HOST') or 'imap.gmail.com')
    print(json.dumps(dict(emails_para_lixeira=n, dias=dias)), flush=True)


if __name__ == '__main__':
    main()
