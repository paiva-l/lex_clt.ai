"""Contratação e cancelamento da API dos escritórios (2026-12-12; docs/lgpd.md, docs/api_advogados.md).

Divulgação antes da contratação: `planos.json` tem, para cada plano, preço, periodicidade, renovação, cotas,
cancelamento, arrependimento (7 dias), o que acontece com os dados depois e a cláusula de suspensão. A página
/contratar mostra tudo isso antes das caixas de aceite, e o servidor só aceita a contratação com a versão dos planos
e dos textos que a pessoa viu (`plano_versao`, `documentos_versao`).

Convites: a contratação só acontece com um convite de uso único, criado pela Lexo.AI
(`python scripts/chaves_api.py convidar "Escritório" --plano piloto`). O arquivo guarda o SHA-256 do convite, não o
convite em claro, e fica fora do Git (`.env.convites_api.json` ou LEXIA_CONVITES_API).
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
from datetime import date, timedelta
from pathlib import Path

PLANOS = Path(__file__).with_name('planos.json')
CAMPOS_OBRIGATORIOS = ('nome', 'preco', 'periodicidade', 'renovacao', 'cotas', 'cancelamento', 'arrependimento',
                       'dados_apos_cancelamento', 'suspensao')
PREFIXO_CONVITE = 'cv_'
DIAS_CONVITE = 14


def carregar_planos(caminho: Path = PLANOS) -> dict:
    """Planos ativos, conferidos: nenhum plano sem os campos da divulgação."""
    dados = json.loads(Path(caminho).read_text(encoding='utf-8'))
    for p in dados['planos']:
        faltam = [c for c in CAMPOS_OBRIGATORIOS if not str(p.get(c) or '').strip()]
        if faltam:
            raise ValueError(f"plano {p.get('id')!r} sem {', '.join(faltam)} (divulgação obrigatória)")
        if p.get('preco_centavos', 0) and 'renov' not in p['renovacao'].lower():
            raise ValueError(f"plano pago {p['id']!r} precisa dizer como funciona a renovação")
    dados['planos'] = [p for p in dados['planos'] if p.get('ativo', True)]
    return dados


def _resumo(codigo):
    return hashlib.sha256(codigo.encode('utf-8')).hexdigest()


class Convites:
    def __init__(self, caminho):
        self.caminho = Path(caminho)
        self.trava = threading.Lock()

    def _ler(self):
        return json.loads(self.caminho.read_text(encoding='utf-8') or '[]') if self.caminho.exists() else []

    def _gravar(self, convites):
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        temporario = self.caminho.with_suffix('.tmp')
        temporario.write_text(json.dumps(convites, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(temporario, self.caminho)

    def criar(self, escritorio: str, plano: str, dias=DIAS_CONVITE, hoje=None) -> tuple[str, dict]:
        """(convite em claro, registro). O convite em claro não é gravado."""
        hoje = hoje or date.today()
        codigo = PREFIXO_CONVITE + secrets.token_urlsafe(18)
        registro = dict(id=secrets.token_hex(4), escritorio=escritorio.strip(), plano=plano, sha256=_resumo(codigo),
                        criado=hoje.isoformat(), expira=(hoje + timedelta(days=dias)).isoformat(), usado=None)
        with self.trava:
            convites = self._ler()
            convites.append(registro)
            self._gravar(convites)
        return codigo, registro

    def conferir(self, codigo: str, hoje=None) -> dict | None:
        """Registro do convite válido (não usado, não vencido) ou None."""
        if not codigo or not codigo.startswith(PREFIXO_CONVITE) or len(codigo) > 80:
            return None
        hoje = (hoje or date.today()).isoformat()
        with self.trava:
            for c in self._ler():
                if c['sha256'] == _resumo(codigo) and c.get('usado') is None and c['expira'] >= hoje:
                    return {k: v for k, v in c.items() if k != 'sha256'}
        return None

    def usar(self, id_convite: str, id_chave: str, hoje=None) -> bool:
        with self.trava:
            convites = self._ler()
            for c in convites:
                if c['id'] == id_convite and c.get('usado') is None:
                    c['usado'], c['chave'] = (hoje or date.today()).isoformat(), id_chave
                    self._gravar(convites)
                    return True
        return False

    def podar(self, anos: int = 5, hoje=None) -> int:
        """Convites vencidos sem uso saem na hora; os usados, `anos` depois do uso (prova da contratação)."""
        hoje = hoje or date.today()
        limite = (hoje - timedelta(days=365 * anos + anos // 4)).isoformat()
        with self.trava:
            convites = self._ler()
            ficam = [c for c in convites if (c.get('usado') and c['usado'] >= limite) or
                     (not c.get('usado') and c['expira'] >= hoje.isoformat())]
            if len(ficam) != len(convites):
                self._gravar(ficam)
        return len(convites) - len(ficam)

    def listar(self) -> list[dict]:
        with self.trava:
            return [{k: v for k, v in c.items() if k != 'sha256'} for c in self._ler()]
