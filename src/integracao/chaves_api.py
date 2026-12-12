"""Chaves da API para escritórios de advocacia (2026-12-11; piloto fechado, docs/api_advogados.md).

Cada escritório recebe uma chave `lx_...`, mostrada uma vez só na criação. O arquivo guarda apenas o SHA-256 da
chave, com o nome do escritório e as cotas por hora. Ele fica fora do Git (`.env.*`/LEXIA_CHAVES_API) e é relido
quando muda, então revogar ou mudar uma cota vale sem reiniciar o serviço.

  python scripts/chaves_api.py criar "Escritório Exemplo" --perguntas-por-hora 60 --tokens-por-hora 120000
  python scripts/chaves_api.py listar
  python scripts/chaves_api.py revogar <id>
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
from datetime import date
from pathlib import Path

PREFIXO = 'lx_'
PERGUNTAS_POR_HORA = 60
TOKENS_POR_HORA = 120_000


def resumo(chave: str) -> str:
    return hashlib.sha256(chave.encode('utf-8')).hexdigest()


def _ler(caminho: Path) -> list[dict]:
    if not caminho.exists():
        return []
    return json.loads(caminho.read_text(encoding='utf-8') or '[]')


def _gravar(caminho: Path, chaves: list[dict]):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_suffix('.tmp')
    temporario.write_text(json.dumps(chaves, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(temporario, caminho)


def criar(caminho, escritorio: str, perguntas_por_hora=PERGUNTAS_POR_HORA, tokens_por_hora=TOKENS_POR_HORA,
          hoje=None) -> tuple[str, dict]:
    """(chave em claro, registro). A chave em claro não é gravada em lugar nenhum."""
    caminho = Path(caminho)
    chaves = _ler(caminho)
    chave = PREFIXO + secrets.token_urlsafe(32)
    registro = dict(id=secrets.token_hex(4), escritorio=escritorio.strip(), sha256=resumo(chave),
                    criada=(hoje or date.today()).isoformat(), perguntas_por_hora=int(perguntas_por_hora),
                    tokens_por_hora=int(tokens_por_hora), ativa=True)
    chaves.append(registro)
    _gravar(caminho, chaves)
    return chave, registro


def revogar(caminho, id_chave: str) -> bool:
    caminho = Path(caminho)
    chaves = _ler(caminho)
    achou = False
    for c in chaves:
        if c['id'] == id_chave and c.get('ativa', True):
            c['ativa'], achou = False, True
    if achou:
        _gravar(caminho, chaves)
    return achou


def listar(caminho) -> list[dict]:
    return [{k: v for k, v in c.items() if k != 'sha256'} for c in _ler(Path(caminho))]


class ChavesAPI:
    """Confere a chave do cabeçalho `Authorization: Bearer lx_...`; relê o arquivo quando ele muda."""

    def __init__(self, caminho):
        self.caminho = Path(caminho)
        self.trava = threading.Lock()
        self._mtime, self._por_resumo = None, {}

    def _atualizar(self):
        try:
            mtime = self.caminho.stat().st_mtime_ns
        except FileNotFoundError:
            mtime = None
        if mtime != self._mtime:
            self._por_resumo = {c['sha256']: c for c in _ler(self.caminho) if c.get('ativa', True)} if mtime else {}
            self._mtime = mtime

    def autenticar(self, cabecalho: str | None) -> dict | None:
        """Registro da chave (sem o resumo) ou None se faltar, estiver errada ou revogada."""
        if not cabecalho or not cabecalho.lower().startswith('bearer '):
            return None
        chave = cabecalho[7:].strip()
        if not chave.startswith(PREFIXO) or len(chave) > 100:
            return None
        with self.trava:
            self._atualizar()
            registro = self._por_resumo.get(resumo(chave))
        if registro is None:
            return None
        return {k: v for k, v in registro.items() if k != 'sha256'}

    def ativas(self) -> int:
        with self.trava:
            self._atualizar()
            return len(self._por_resumo)
