"""Cliente da API Pública do DataJud (CNJ), só com a biblioteca padrão (2026-12-03).

A API recebe consultas no formato do Elasticsearch:
    POST https://api-publica.datajud.cnj.jus.br/api_publica_<tribunal>/_search
    Authorization: APIKey <chave pública do CNJ>
e devolve metadados dos processos: classe, assuntos, órgão julgador, datas e movimentações. Não traz as partes nem o
texto das decisões.

A chave é pública (publicada pelo CNJ na wiki do DataJud) e pode mudar; ela vem da variável de ambiente
DATAJUD_API_KEY e não fica no código. A API limita a taxa de pedidos (HTTP 429) e às vezes demora (504): o cliente
tenta de novo algumas vezes, com espera crescente, e depois devolve um erro claro.
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

URL_BASE = 'https://api-publica.datajud.cnj.jus.br'
TAMANHO_MAXIMO = 100            # resultados por página que o servidor MCP aceita pedir
ESPERAS = (3, 8)                # segundos antes da 2ª e da 3ª tentativa (429, 502, 503, 504, tempo esgotado)
REPETIR = {429, 502, 503, 504}

# Códigos TR do número CNJ na Justiça Estadual e Eleitoral (Resolução CNJ 65/2008): 01 AC ... 27 TO.
UFS = ('ac', 'al', 'ap', 'am', 'ba', 'ce', 'dft', 'es', 'go', 'ma', 'mt', 'ms', 'mg', 'pa', 'pb', 'pr', 'pe', 'pi',
       'rj', 'rn', 'rs', 'ro', 'rr', 'sc', 'se', 'sp', 'to')
TRIBUNAIS = {
    'superiores': ['tst', 'tse', 'stj', 'stm'],
    'federal': [f'trf{n}' for n in range(1, 7)],
    'estadual': ['tjdft' if uf == 'dft' else f'tj{uf}' for uf in UFS],
    'trabalho': [f'trt{n}' for n in range(1, 25)],
    'eleitoral': [f'tre-{uf}' for uf in UFS],
    'militar_estadual': ['tjmmg', 'tjmrs', 'tjmsp'],
}
ALIASES = {a for lista in TRIBUNAIS.values() for a in lista}
_MILITAR_ESTADUAL = {'13': 'tjmmg', '21': 'tjmrs', '26': 'tjmsp'}
_NUMERO = re.compile(r'^(\d{7})(\d{2})(\d{4})(\d)(\d{2})(\d{4})$')


class ErroDataJud(RuntimeError):
    """Falha ao consultar o DataJud, com mensagem para mostrar ao usuário."""


def normalizar_numero(numero):
    """'0606576-20.2026.6.26.0000' ou só dígitos → os 20 dígitos. Erro se o formato ou o dígito verificador falharem."""
    digitos = re.sub(r'\D', '', str(numero or ''))
    partes = _NUMERO.match(digitos)
    if not partes:
        raise ErroDataJud('O número do processo deve ter 20 dígitos no padrão CNJ: NNNNNNN-DD.AAAA.J.TR.OOOO.')
    sequencial, dv, ano, j, tr, origem = partes.groups()
    if dv != digito_verificador(sequencial, ano, j, tr, origem):
        raise ErroDataJud('O dígito verificador do número do processo não confere (padrão CNJ, módulo 97).')
    return digitos


def digito_verificador(sequencial, ano, j, tr, origem):
    """Dígito verificador do número CNJ (Resolução CNJ 65/2008, ISO 7064 módulo 97-10)."""
    return f'{98 - int(sequencial + ano + j + tr + origem + "00") % 97:02d}'


def formatar_numero(digitos):
    s, dv, ano, j, tr, origem = _NUMERO.match(digitos).groups()
    return f'{s}-{dv}.{ano}.{j}.{tr}.{origem}'


def tribunal_do_numero(digitos):
    """Alias do tribunal a partir do segmento J.TR do número CNJ; None se o DataJud não tiver esse ramo (STF, CNJ)."""
    _, _, _, j, tr, _ = _NUMERO.match(digitos).groups()
    n = int(tr)
    if j == '3':
        return 'stj'
    if j == '4' and 1 <= n <= 6:
        return f'trf{n}'
    if j == '5':
        return 'tst' if n == 0 else (f'trt{n}' if 1 <= n <= 24 else None)
    if j == '6':
        return 'tse' if n == 0 else (f'tre-{UFS[n - 1]}' if 1 <= n <= 27 else None)
    if j == '7':
        return 'stm'
    if j == '8' and 1 <= n <= 27:
        return 'tjdft' if UFS[n - 1] == 'dft' else f'tj{UFS[n - 1]}'
    if j == '9':
        return _MILITAR_ESTADUAL.get(tr)
    return None


def validar_tribunal(tribunal):
    alias = str(tribunal or '').strip().lower().removeprefix('api_publica_')
    if alias not in ALIASES:
        raise ErroDataJud(f'Tribunal desconhecido: {tribunal!r}. Use listar_tribunais para ver os códigos (ex.: trt2, tst, tjsp).')
    return alias


# --- consultas ------------------------------------------------------------------------------------------------------
def consulta_por_numero(digitos):
    return {'size': 10, 'query': {'match': {'numeroProcesso': digitos}}}


def consulta_pesquisa(classe_codigo=None, assunto_codigo=None, orgao_julgador_codigo=None, atualizado_desde=None,
                      atualizado_ate=None, tamanho=10, depois_de=None):
    filtros = []
    for campo, valor in (('classe.codigo', classe_codigo), ('assuntos.codigo', assunto_codigo),
                         ('orgaoJulgador.codigo', orgao_julgador_codigo)):
        if valor is not None:
            filtros.append({'match': {campo: valor}})
    if atualizado_desde or atualizado_ate:
        faixa = {k: v for k, v in (('gte', atualizado_desde), ('lte', atualizado_ate)) if v}
        filtros.append({'range': {'@timestamp': faixa}})
    if not filtros:
        raise ErroDataJud('Informe pelo menos um filtro: classe, assunto, órgão julgador ou período de atualização.')
    if not 1 <= int(tamanho) <= TAMANHO_MAXIMO:
        raise ErroDataJud(f'O tamanho da página deve ficar entre 1 e {TAMANHO_MAXIMO}.')
    corpo = {'size': int(tamanho), 'query': {'bool': {'must': filtros}}, 'sort': [{'@timestamp': {'order': 'asc'}}]}
    if depois_de:
        corpo['search_after'] = json.loads(depois_de) if isinstance(depois_de, str) else list(depois_de)
    return corpo


# --- resultados -----------------------------------------------------------------------------------------------------
def _nome(obj):
    return (obj or {}).get('nome')


def resumir_processo(fonte, max_movimentos=20):
    """Documento do DataJud → resumo: metadados e as últimas `max_movimentos` movimentações (da mais recente)."""
    movimentos = sorted(fonte.get('movimentos') or [], key=lambda m: m.get('dataHora') or '', reverse=True)
    numero = fonte.get('numeroProcesso') or ''
    return {
        'numero': formatar_numero(numero) if _NUMERO.match(numero) else numero,
        'tribunal': fonte.get('tribunal'),
        'grau': fonte.get('grau'),
        'classe': {'codigo': (fonte.get('classe') or {}).get('codigo'), 'nome': _nome(fonte.get('classe'))},
        'assuntos': [{'codigo': a.get('codigo'), 'nome': a.get('nome')} for a in fonte.get('assuntos') or []
                     if isinstance(a, dict)],
        'orgao_julgador': {'codigo': (fonte.get('orgaoJulgador') or {}).get('codigo'),
                           'nome': _nome(fonte.get('orgaoJulgador'))},
        'data_ajuizamento': fonte.get('dataAjuizamento'),
        'ultima_atualizacao': fonte.get('dataHoraUltimaAtualizacao'),
        'sistema': _nome(fonte.get('sistema')),
        'formato': _nome(fonte.get('formato')),
        'nivel_sigilo': fonte.get('nivelSigilo'),
        'total_movimentos': len(movimentos),
        'movimentos': [{'data': m.get('dataHora'), 'codigo': m.get('codigo'), 'nome': m.get('nome'),
                        'complementos': [c.get('nome') or c.get('descricao') for c in m.get('complementosTabelados') or []
                                         if isinstance(c, dict)],
                        # tipo de cada complemento (ex.: situacao_da_audiencia → designada), para quem interpreta
                        'complementos_detalhados': [{'tipo': c.get('descricao'), 'nome': c.get('nome')}
                                                    for c in m.get('complementosTabelados') or [] if isinstance(c, dict)]}
                       for m in movimentos[:max(0, int(max_movimentos))]],
    }


# --- HTTP -----------------------------------------------------------------------------------------------------------
class ClienteDataJud:
    def __init__(self, chave=None, url_base=URL_BASE, timeout=45, esperas=ESPERAS, abrir=urllib.request.urlopen,
                 dormir=time.sleep):
        self.chave = chave or os.environ.get('DATAJUD_API_KEY')
        if not self.chave:
            raise ErroDataJud('Defina a variável de ambiente DATAJUD_API_KEY com a chave pública do DataJud (wiki do CNJ).')
        self.url_base, self.timeout, self.esperas = url_base.rstrip('/'), timeout, tuple(esperas)
        self._abrir, self._dormir = abrir, dormir

    def pesquisar(self, tribunal, corpo):
        alias = validar_tribunal(tribunal)
        pedido = urllib.request.Request(
            f'{self.url_base}/api_publica_{alias}/_search', data=json.dumps(corpo).encode('utf-8'), method='POST',
            headers={'Authorization': f'APIKey {self.chave}', 'Content-Type': 'application/json'})
        ultimo = None
        for tentativa in range(len(self.esperas) + 1):
            try:
                with self._abrir(pedido, timeout=self.timeout) as resposta:
                    return json.loads(resposta.read().decode('utf-8'))
            except urllib.error.HTTPError as erro:
                if erro.code in (401, 403):
                    raise ErroDataJud('O DataJud recusou a chave (HTTP %d). Confira DATAJUD_API_KEY: o CNJ pode ter '
                                      'trocado a chave pública.' % erro.code) from None
                if erro.code == 404:
                    raise ErroDataJud(f'O DataJud não tem o endpoint api_publica_{alias} (HTTP 404).') from None
                if erro.code not in REPETIR:
                    raise ErroDataJud(f'O DataJud respondeu HTTP {erro.code}.') from None
                ultimo = f'HTTP {erro.code}'
                espera = _retry_after(erro)
            except (urllib.error.URLError, TimeoutError) as erro:
                ultimo, espera = f'sem resposta ({getattr(erro, "reason", erro)})', None
            if tentativa < len(self.esperas):
                self._dormir(espera if espera is not None else self.esperas[tentativa])
        raise ErroDataJud(f'O DataJud não respondeu depois de {len(self.esperas) + 1} tentativas ({ultimo}). A API '
                          'pública limita a taxa de pedidos; tente de novo em alguns minutos.')

    def buscar_processo(self, numero, tribunal=None, max_movimentos=20):
        digitos = normalizar_numero(numero)
        alias = validar_tribunal(tribunal) if tribunal else tribunal_do_numero(digitos)
        if not alias:
            raise ErroDataJud('O DataJud não cobre o ramo da Justiça deste número (por exemplo, STF ou CNJ).')
        dados = self.pesquisar(alias, consulta_por_numero(digitos))
        processos = [resumir_processo(h.get('_source') or {}, max_movimentos) for h in dados.get('hits', {}).get('hits', [])]
        return {'tribunal_consultado': alias, 'numero': formatar_numero(digitos), 'encontrados': len(processos),
                'processos': processos}

    def pesquisar_processos(self, tribunal, tamanho=10, depois_de=None, max_movimentos=5, **filtros):
        corpo = consulta_pesquisa(tamanho=tamanho, depois_de=depois_de, **filtros)
        dados = self.pesquisar(tribunal, corpo)
        hits = dados.get('hits', {}).get('hits', [])
        total = dados.get('hits', {}).get('total') or {}
        return {'tribunal_consultado': validar_tribunal(tribunal),
                'total': total.get('value'), 'total_e_minimo': total.get('relation') == 'gte',
                'processos': [resumir_processo(h.get('_source') or {}, max_movimentos) for h in hits],
                'proxima_pagina': json.dumps(hits[-1]['sort']) if len(hits) == int(tamanho) and hits[-1].get('sort') else None}


def _retry_after(erro):
    try:
        valor = float(erro.headers.get('Retry-After'))
    except (TypeError, ValueError, AttributeError):
        return None
    return min(max(valor, 0), 30)
