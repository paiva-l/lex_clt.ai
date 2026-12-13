"""Aprovações de uso (LGPD e Termos de Uso; 2026-12-12; docs/lgpd.md).

O banco guarda **só a aprovação**: um código aleatório, o tipo, a versão e o SHA-256 dos textos aceitos, as
finalidades, a data e, se houver, a data da revogação. Sem IP, sem pergunta, sem resposta, sem nome. Na contratação
da API, `referencia` é o id da chave (que já identifica o escritório no arquivo de chaves).

Tipos:
  uso_pagina        a pessoa aceitou os Termos e a Política no balão de entrada da página (código no localStorage).
                    A consulta processual e a leitura de documento têm autorização própria, pedida no balão na hora
                    do primeiro uso: a finalidade entra na mesma linha (`acrescentar`), sem linha nova
  contratacao_api   o escritório aceitou o plano, os Termos e a Política em /contratar
  cancelamento_api  o escritório cancelou em /cancelar (protocolo do cancelamento)

Dois armazenamentos com a mesma interface: `AprovacoesPostgres` (tabela `lexia_aprovacoes`, criada se não existir)
e `AprovacoesMemoria` (testes e uso local sem banco).
"""
from __future__ import annotations

import hashlib
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

WEB = Path(__file__).with_name('web')
TERMOS = WEB / 'termos.html'
POLITICA = WEB / 'privacidade.html'
TIPOS = ('uso_pagina', 'contratacao_api', 'cancelamento_api')
# Prazo de guarda depois que a aprovação deixa de valer (revogada, ou da página e substituída por versão nova): o
# necessário para comprovar o consentimento (art. 8º, § 2º) e responder a uma reclamação de consumo (CDC, art. 27:
# 5 anos). A conferir pelo advogado revisor (docs/lgpd.md, "Prazos de guarda").
ANOS_GUARDA = 5
FINALIDADES = ('responder_perguntas', 'ler_documentos', 'consulta_processual', 'transferencia_internacional',
               'dados_saude_trabalho', 'api_escritorios')
_META_VERSAO = re.compile(r'<meta\s+name="versao"\s+content="([^"]+)"', re.I)


def documentos_vigentes(termos: Path = TERMOS, politica: Path = POLITICA) -> dict:
    """Versão (as duas datas das páginas, na meta `versao`) e o SHA-256 dos textos que a pessoa aceita."""
    saida = {}
    for nome, caminho in (('termos', termos), ('politica', politica)):
        dados = Path(caminho).read_bytes()
        m = _META_VERSAO.search(dados.decode('utf-8'))
        if not m:
            raise ValueError(f'{Path(caminho).name} sem <meta name="versao" content="...">')
        saida[f'{nome}_versao'], saida[f'{nome}_sha256'] = m.group(1), hashlib.sha256(dados).hexdigest()
    saida['versao'] = f"termos-{saida['termos_versao']}.politica-{saida['politica_versao']}"
    return saida


def _agora():
    return datetime.now(timezone.utc)


def novo_id(tipo):
    return {'uso_pagina': 'ap_', 'contratacao_api': 'ct_', 'cancelamento_api': 'cn_'}[tipo] + secrets.token_urlsafe(16)


def _conferir(tipo, finalidades):
    if tipo not in TIPOS:
        raise ValueError(f'tipo inválido: {tipo!r}')
    ruins = [f for f in finalidades if f not in FINALIDADES]
    if ruins:
        raise ValueError(f'finalidade inválida: {ruins[0]!r}')


class AprovacoesMemoria:
    def __init__(self, documentos: dict | None = None, relogio=_agora):
        self.documentos = documentos or documentos_vigentes()
        self.relogio = relogio
        self.trava = threading.Lock()
        self.linhas: dict[str, dict] = {}

    @property
    def versao(self):
        return self.documentos['versao']

    def registrar(self, tipo: str, finalidades=(), referencia: str | None = None, id_aprovacao=None) -> dict:
        _conferir(tipo, finalidades)
        agora = self.relogio()
        linha = dict(id=id_aprovacao or novo_id(tipo), tipo=tipo, versao=self.versao, termos_sha256=self.documentos['termos_sha256'],
                     politica_sha256=self.documentos['politica_sha256'], finalidades=list(finalidades),
                     referencia=referencia, criado_em=agora, revogado_em=None,
                     finalidades_em={f: agora.isoformat() for f in finalidades})
        with self.trava:
            self.linhas[linha['id']] = linha
        return dict(linha)

    def obter(self, id_aprovacao: str) -> dict | None:
        with self.trava:
            linha = self.linhas.get(id_aprovacao)
            return dict(linha, finalidades_em=dict(linha['finalidades_em'])) if linha else None

    def revogar(self, id_aprovacao: str) -> bool:
        with self.trava:
            linha = self.linhas.get(id_aprovacao)
            if not linha or linha['revogado_em'] is not None:
                return False
            linha['revogado_em'] = self.relogio()
            return True

    def valida(self, id_aprovacao: str | None, tipo='uso_pagina', finalidade: str | None = None) -> bool:
        """Existe, é do tipo, não foi revogada, é da versão em vigor dos Termos e da Política e, com `finalidade`,
        autoriza esse uso."""
        if not id_aprovacao or len(id_aprovacao) > 64:
            return False
        linha = self.obter(id_aprovacao)
        return bool(linha and linha['tipo'] == tipo and linha['revogado_em'] is None and linha['versao'] == self.versao
                    and (finalidade is None or finalidade in linha['finalidades']))

    def acrescentar(self, id_aprovacao: str, finalidade: str) -> list[str] | None:
        """Autorização de mais um uso na mesma aprovação. Devolve as finalidades, ou None se ela não vale mais."""
        _conferir('uso_pagina', [finalidade])
        with self.trava:
            linha = self.linhas.get(id_aprovacao)
            if not linha or linha['revogado_em'] is not None or linha['versao'] != self.versao:
                return None
            if finalidade not in linha['finalidades']:
                linha['finalidades'].append(finalidade)
                linha['finalidades_em'][finalidade] = self.relogio().isoformat()   # data e hora de cada autorização
            return list(linha['finalidades'])

    def podar(self, anos: int = ANOS_GUARDA, agora=None) -> int:
        """Apaga as aprovações que deixaram de valer há mais de `anos`. Devolve quantas saíram."""
        agora = agora or self.relogio()
        limite = agora - timedelta(days=365 * anos + anos // 4)
        with self.trava:
            saem = [i for i, l in self.linhas.items() if _venceu(l, limite, self.versao)]
            for i in saem:
                del self.linhas[i]
        return len(saem)

    def fechar(self):
        pass


def _venceu(linha, limite, versao_atual):
    if linha['revogado_em'] is not None:
        return linha['revogado_em'] < limite
    # da página, substituída por uma versão nova dos textos; contratação ativa só sai depois do cancelamento
    return linha['tipo'] == 'uso_pagina' and linha['versao'] != versao_atual and linha['criado_em'] < limite


CRIAR_TABELA = """
CREATE TABLE IF NOT EXISTS lexia_aprovacoes (
    id              text PRIMARY KEY,
    tipo            text NOT NULL CHECK (tipo IN ('uso_pagina', 'contratacao_api', 'cancelamento_api')),
    versao          text NOT NULL,
    termos_sha256   char(64) NOT NULL,
    politica_sha256 char(64) NOT NULL,
    finalidades     text[] NOT NULL DEFAULT '{}',
    referencia      text,
    criado_em       timestamptz NOT NULL DEFAULT now(),
    revogado_em     timestamptz,
    finalidades_em  jsonb NOT NULL DEFAULT '{}'
);
-- data e hora em que cada finalidade foi autorizada (a de entrada é a de criado_em; as outras, quando a pessoa autoriza)
ALTER TABLE lexia_aprovacoes ADD COLUMN IF NOT EXISTS finalidades_em jsonb NOT NULL DEFAULT '{}';
COMMENT ON TABLE lexia_aprovacoes IS
    'Só a aprovação dos Termos e da Política (LGPD): sem IP, sem pergunta, sem nome. docs/lgpd.md';
"""
COLUNAS = ('id', 'tipo', 'versao', 'termos_sha256', 'politica_sha256', 'finalidades', 'referencia', 'criado_em',
           'revogado_em', 'finalidades_em')


class AprovacoesPostgres(AprovacoesMemoria):
    """Mesma interface, na tabela `lexia_aprovacoes` do Postgres do serviço. Uma conexão, com trava e reconexão."""

    def __init__(self, database_url: str, documentos: dict | None = None, driver=None):
        if driver is None:          # ou src.integracao.neon_http, onde só a porta 443 sai
            import psycopg as driver
        self._psycopg = driver
        self.url = database_url
        self.documentos = documentos or documentos_vigentes()
        self.trava = threading.Lock()
        self.conexao = None
        self._executar(CRIAR_TABELA)

    def _conectar(self):
        if self.conexao is None or self.conexao.closed:
            self.conexao = self._psycopg.connect(self.url, connect_timeout=10, autocommit=True)
        return self.conexao

    def _executar(self, sql, parametros=(), uma=False):
        with self.trava:
            for tentativa in (1, 2):
                try:
                    with self._conectar().cursor() as cur:
                        cur.execute(sql, parametros)
                        if uma:
                            return cur.fetchone()
                        return cur.rowcount
                except self._psycopg.OperationalError:
                    self.conexao = None
                    if tentativa == 2:
                        raise

    def registrar(self, tipo, finalidades=(), referencia=None, id_aprovacao=None):
        _conferir(tipo, finalidades)
        linha = self._executar(
            'INSERT INTO lexia_aprovacoes (id, tipo, versao, termos_sha256, politica_sha256, finalidades, referencia, '
            'finalidades_em) VALUES (%s, %s, %s, %s, %s, %s, %s, '
            "(SELECT coalesce(jsonb_object_agg(f, now()), '{}'::jsonb) FROM unnest(%s::text[]) AS f)) "
            f'RETURNING {", ".join(COLUNAS)}',
            (id_aprovacao or novo_id(tipo), tipo, self.versao, self.documentos['termos_sha256'], self.documentos['politica_sha256'],
             list(finalidades), referencia, list(finalidades)), uma=True)
        return dict(zip(COLUNAS, linha))

    def obter(self, id_aprovacao):
        linha = self._executar(f'SELECT {", ".join(COLUNAS)} FROM lexia_aprovacoes WHERE id = %s', (id_aprovacao,),
                               uma=True)
        return dict(zip(COLUNAS, linha)) if linha else None

    def acrescentar(self, id_aprovacao, finalidade):
        _conferir('uso_pagina', [finalidade])
        linha = self._executar(
            'UPDATE lexia_aprovacoes SET finalidades_em = CASE WHEN %s = ANY(finalidades) THEN finalidades_em '
            'ELSE finalidades_em || jsonb_build_object(%s::text, now()) END, '
            'finalidades = CASE WHEN %s = ANY(finalidades) THEN finalidades '
            'ELSE array_append(finalidades, %s) END WHERE id = %s AND revogado_em IS NULL AND versao = %s '
            'RETURNING finalidades', (finalidade, finalidade, finalidade, finalidade, id_aprovacao, self.versao), uma=True)
        return list(linha[0]) if linha else None

    def revogar(self, id_aprovacao):
        return self._executar('UPDATE lexia_aprovacoes SET revogado_em = now() WHERE id = %s AND revogado_em IS NULL',
                              (id_aprovacao,)) == 1

    def podar(self, anos: int = ANOS_GUARDA, agora=None) -> int:
        return self._executar(
            "DELETE FROM lexia_aprovacoes WHERE (revogado_em IS NOT NULL AND revogado_em < now() - make_interval(years => %s)) "
            "OR (revogado_em IS NULL AND tipo = 'uso_pagina' AND versao <> %s "
            "AND criado_em < now() - make_interval(years => %s))", (anos, self.versao, anos))

    def fechar(self):
        if self.conexao is not None:
            self.conexao.close()
