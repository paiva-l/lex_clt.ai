"""Postgres do Neon pela API HTTPS dele (porta 443), com o jeito do psycopg que as contas e as aprovações usam.

Para onde só a porta 443 sai (Spaces grátis do Hugging Face bloqueiam a 5432). Cada `execute` vira um POST em
`https://<host do banco>/sql`, com a URL de conexão no cabeçalho `Neon-Connection-String`: o TLS da própria HTTPS
protege a senha e os dados no caminho. Só o que `AprovacoesPostgres` e `ContasPostgres` precisam:

    conexao = connect(url); with conexao.cursor() as cur: cur.execute(sql, (a, b)); cur.fetchone() / fetchall() / rowcount

Parâmetros `%s` viram `$1, $2...` e vão como texto (o Postgres converte pelo tipo da coluna, como no psql); os valores
voltam como texto e são convertidos pelo tipo da coluna (data e hora, número, booleano, lista, JSON). Vários comandos
num texto só (as tabelas criadas na partida) vão juntos, numa transação. Erro de rede é `OperationalError` (as classes
tentam de novo); e-mail repetido é `errors.UniqueViolation`, como no psycopg.
"""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime


class Error(Exception):
    pass


class DatabaseError(Error):
    pass


class OperationalError(DatabaseError):
    pass


class _Erros:
    class UniqueViolation(DatabaseError):
        pass


errors = _Erros

_PARAMETRO = re.compile(r'%s')
# tipos do Postgres (pg_type.oid) que voltam convertidos; o resto fica texto
_INTEIROS, _REAIS, _BOOL, _JSON = {20, 21, 23, 26}, {700, 701, 1700}, {16}, {114, 3802}
_DATAS = {1114, 1184}
_LISTAS_TEXTO = {1009, 1015, 1014}


def endereco(url: str) -> str:
    """`https://<host>/sql` da URL `postgresql://usuario:senha@host/banco`."""
    partes = urllib.parse.urlsplit(url)
    if partes.scheme not in ('postgres', 'postgresql') or not partes.hostname:
        raise ValueError('a URL do banco deve ser postgresql://usuario:senha@host/banco')
    return f'https://{partes.hostname}/sql'


def connect(url: str, connect_timeout: float = 10, autocommit: bool = True, abrir=urllib.request.urlopen):
    return Conexao(url, connect_timeout, abrir)


def comandos(sql: str) -> list[str]:
    """Separa um texto em comandos pelo `;`, fora de aspas e sem as linhas de comentário `--`."""
    sem_comentarios = '\n'.join(l for l in sql.splitlines() if not l.lstrip().startswith('--'))
    saida, atual, aspas = [], [], False
    for c in sem_comentarios:
        if c == "'":
            aspas = not aspas
        if c == ';' and not aspas:
            saida.append(''.join(atual).strip())
            atual = []
        else:
            atual.append(c)
    saida.append(''.join(atual).strip())
    return [s for s in saida if s]


def _texto(valor):
    """Valor do Python no texto que o Postgres entende (o que o psycopg faria)."""
    if valor is None:
        return None
    if isinstance(valor, bool):
        return 'true' if valor else 'false'
    if isinstance(valor, (datetime, date)):
        return valor.isoformat()
    if isinstance(valor, dict):
        return json.dumps(valor, ensure_ascii=False)
    if isinstance(valor, (list, tuple)):
        itens = []
        for item in valor:
            if item is None:
                itens.append('NULL')
            else:
                t = str(_texto(item))
                itens.append('"' + t.replace('\\', '\\\\').replace('"', '\\"') + '"')
        return '{' + ','.join(itens) + '}'
    if isinstance(valor, (bytes, bytearray, memoryview)):
        return '\\x' + bytes(valor).hex()
    return str(valor)


def _lista(texto: str) -> list:
    """`{a,"b c",NULL}` -> ['a', 'b c', None] (listas de uma dimensão, como as de texto das tabelas)."""
    corpo = texto[1:-1]
    if not corpo:
        return []
    itens, atual, aspas, escapa, citado = [], [], False, False, False
    for c in corpo:
        if escapa:
            atual.append(c)
            escapa = False
        elif c == '\\':
            escapa = True
        elif c == '"':
            aspas, citado = not aspas, True
        elif c == ',' and not aspas:
            t = ''.join(atual)
            itens.append(None if (t == 'NULL' and not citado) else t)
            atual, citado = [], False
        else:
            atual.append(c)
    t = ''.join(atual)
    itens.append(None if (t == 'NULL' and not citado) else t)
    return itens


def _data(texto: str) -> datetime:
    t = texto.replace(' ', 'T', 1)
    if re.search(r'[+-]\d\d$', t):          # "+00" -> "+00:00"
        t += ':00'
    return datetime.fromisoformat(t)


def converter(valor, tipo: int):
    if valor is None or not isinstance(valor, str):
        return valor
    if tipo in _INTEIROS:
        return int(valor)
    if tipo in _REAIS:
        return float(valor)
    if tipo in _BOOL:
        return valor in ('t', 'true')
    if tipo in _JSON:
        return json.loads(valor)
    if tipo in _DATAS:
        return _data(valor)
    if tipo in _LISTAS_TEXTO:
        return _lista(valor)
    return valor


def para_dolar(sql: str) -> str:
    n = 0

    def troca(_):
        nonlocal n
        n += 1
        return f'${n}'
    return _PARAMETRO.sub(troca, sql)


class Conexao:
    def __init__(self, url: str, tempo: float, abrir):
        self.url, self.tempo, self.abrir = url, tempo, abrir
        self.endereco = endereco(url)
        self.closed = False

    def cursor(self):
        return Cursor(self)

    def close(self):
        self.closed = True

    def _post(self, corpo: dict) -> dict:
        pedido = urllib.request.Request(
            self.endereco, data=json.dumps(corpo).encode(), method='POST',
            headers={'Content-Type': 'application/json', 'Neon-Connection-String': self.url,
                     'Neon-Raw-Text-Output': 'true', 'Neon-Array-Mode': 'true'})
        try:
            with self.abrir(pedido, timeout=self.tempo) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as erro:
            try:
                detalhe = json.loads(erro.read().decode())
            except Exception:
                detalhe = {}
            if detalhe.get('code') == '23505':
                raise errors.UniqueViolation(detalhe.get('message') or 'valor repetido') from None
            if erro.code >= 500 and not detalhe.get('code'):
                raise OperationalError(f'banco respondeu {erro.code}') from None
            # o texto do Postgres não leva a URL nem os parâmetros
            raise DatabaseError(detalhe.get('message') or f'banco respondeu {erro.code}') from None
        except (urllib.error.URLError, TimeoutError, OSError) as erro:
            raise OperationalError(f'sem acesso ao banco ({type(erro).__name__})') from None


class Cursor:
    def __init__(self, conexao: Conexao):
        self.conexao = conexao
        self.linhas, self.rowcount = [], -1

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def execute(self, sql: str, parametros=()):
        if self.conexao.closed:
            raise OperationalError('conexão fechada')
        partes = comandos(sql) if not parametros else [sql]
        if len(partes) > 1:
            resposta = self.conexao._post({'queries': [{'query': p, 'params': []} for p in partes]})
            resultado = (resposta.get('results') or [{}])[-1]
        else:
            resultado = self.conexao._post({'query': para_dolar(partes[0] if partes else sql),
                                            'params': [_texto(v) for v in parametros]})
        tipos = [c.get('dataTypeID') for c in resultado.get('fields') or []]
        self.linhas = [tuple(converter(v, t) for v, t in zip(linha, tipos)) for linha in resultado.get('rows') or []]
        contagem = resultado.get('rowCount')
        self.rowcount = int(contagem) if contagem is not None else len(self.linhas)

    def fetchone(self):
        return self.linhas[0] if self.linhas else None

    def fetchall(self):
        return list(self.linhas)
