"""Prepara os segredos da pilha de observabilidade (compose.observabilidade.yaml; docs/observabilidade.md).

Cria em `observabilidade/segredos/` (fora do Git, só leitura para o dono):
  metricas_token   token que o Prometheus manda ao /metrics; também vai para LEXIA_METRICAS_TOKEN no .env.servico.local
  smtp_senha       senha de app do Gmail para o Alertmanager mandar os alertas (copiada de LEXIA_SMTP_SENHA)
  grafana_senha    senha do usuário admin do Grafana (sorteada; mostrada uma vez)

Não sobrescreve o que já existe; nada é impresso além da senha nova do Grafana.

  python scripts/preparar_observabilidade.py
"""
from __future__ import annotations

import os
import secrets
import stat
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PASTA = ROOT / 'observabilidade/segredos'
ENV = ROOT / '.env.servico.local'


def ler_env():
    env = {}
    if ENV.exists():
        for linha in ENV.read_text(encoding='utf-8').splitlines():
            if '=' in linha and not linha.lstrip().startswith('#'):
                k, v = linha.split('=', 1)
                env[k.strip()] = v.strip()
    return env


def gravar(nome, valor):
    caminho = PASTA / nome
    if caminho.exists():
        return False
    caminho.write_text(valor, encoding='utf-8')
    try:
        os.chmod(caminho, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass
    return True


def main():
    PASTA.mkdir(parents=True, exist_ok=True)
    env = ler_env()

    token = env.get('LEXIA_METRICAS_TOKEN')
    if not token:
        token = secrets.token_urlsafe(32)
        with ENV.open('a', encoding='utf-8') as f:
            f.write(f'\n# Token do /metrics para o Prometheus (scripts/preparar_observabilidade.py)\nLEXIA_METRICAS_TOKEN={token}\n')
        print('LEXIA_METRICAS_TOKEN acrescentado ao .env.servico.local')
    if (PASTA / 'metricas_token').exists() and (PASTA / 'metricas_token').read_text(encoding='utf-8') != token:
        (PASTA / 'metricas_token').unlink()            # o arquivo segue o .env.servico.local
    print('metricas_token:', 'criado' if gravar('metricas_token', token) else 'já existia')

    senha = env.get('LEXIA_SMTP_SENHA')
    if senha:
        print('smtp_senha:', 'criado' if gravar('smtp_senha', senha.replace(' ', '')) else 'já existia')
    else:
        gravar('smtp_senha', '')
        print('smtp_senha: vazio (sem LEXIA_SMTP_SENHA no .env.servico.local); os alertas não vão por e-mail')

    grafana = secrets.token_urlsafe(18)
    if gravar('grafana_senha', grafana):
        print(f'grafana_senha: criado. Usuário admin, senha: {grafana}')
    else:
        print('grafana_senha: já existia (está em observabilidade/segredos/grafana_senha)')


if __name__ == '__main__':
    main()
