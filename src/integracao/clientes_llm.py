"""Clientes de LLM do serviço do LexIA (2026-11-30): Ollama (teste local) e API compatível com a da OpenAI (produção).

Os dois têm a mesma interface:
  - `chat(mensagens, opcoes, formato=None)` devolve (texto, info), sem streaming. Com `formato` (esquema JSON), pede
    saída estruturada; é o que a etapa de escolha usa;
  - `chat_stream(mensagens, opcoes)` devolve um gerador de pedaços de texto; o valor de retorno do gerador é o `info`
    (done_reason, tokens), lido com `info = yield from cliente.chat_stream(...)`. É o que a etapa de redação usa. O
    `info` não fica guardado no cliente: o mesmo cliente atende várias perguntas ao mesmo tempo.
`opcoes` vem no formato do Ollama (temperature, seed, num_predict, num_ctx); o cliente da API converte o que existe
lá (temperature, seed, max_tokens) e ignora num_ctx, que é do servidor.

Qwen3 tem modo de raciocínio. No Ollama, `think=False` o desliga. Nas APIs, o modo de desligar varia por provedor
(`corpo_extra`); por segurança, `FiltroThink` retira do texto qualquer trecho entre <think> e </think>.
Só biblioteca padrão: o serviço roda em servidor pequeno.

Experimento da v3.6 (2026-12-01): `chat_ferramentas(mensagens, opcoes, ferramentas)` devolve (texto, chamadas, info),
com as chamadas de ferramenta no formato de `ferramentas.normalizar_chamadas`. As mensagens podem trazer chamadas e
resultados de ferramenta no formato próprio de `ferramentas.py`; cada cliente as converte para a sua API.

Prompt caching (2026-12-02, `prompt_cache.py`): o Ollama recebe `keep_alive` para manter o modelo e o cache do prefixo
carregados entre perguntas; o cliente da API aceita `cache` (implicito, chave ou marcado) e devolve em `info` os
`tokens_cache` (tokens do prompt lidos do cache) quando o provedor os informa. O texto das mensagens não muda.

Disjuntor (2026-12-12, `Disjuntor`): com o provedor fora do ar ou travado, cada pergunta esperava o tempo limite
inteiro e as vagas de perguntas simultâneas ficavam presas. Depois de `FALHAS_DISJUNTOR` falhas do provedor seguidas
(rede, tempo esgotado, erro 5xx), o cliente para de chamá-lo por `PAUSA_DISJUNTOR` segundos e falha na hora
(`ProvedorEmPausa`): o serviço vai direto ao modelo de fallback ou à resposta segura. Passada a pausa, um pedido de
teste: se der certo, volta ao normal; se falhar, nova pausa. Erros do próprio pedido (400, 401, 429) não contam.
"""
from __future__ import annotations

import contextlib
import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.request

from . import ferramentas as fe
from . import prompt_cache as pc

ABRE, FECHA = '<think>', '</think>'


class FiltroThink:
    """Retira trechos <think>...</think> de um texto que chega em pedaços (as marcas podem vir partidas)."""

    def __init__(self):
        self.pendente = ''
        self.dentro = False

    def _prefixo_parcial(self, texto, marca):
        """Tamanho do maior fim de `texto` que é começo de `marca` (pode ser o início de uma marca partida)."""
        for n in range(min(len(texto), len(marca) - 1), 0, -1):
            if marca.startswith(texto[-n:]):
                return n
        return 0

    def alimentar(self, pedaco):
        texto, saida = self.pendente + pedaco, []
        self.pendente = ''
        while texto:
            marca = FECHA if self.dentro else ABRE
            i = texto.find(marca)
            if i >= 0:
                if not self.dentro:
                    saida.append(texto[:i])
                texto = texto[i + len(marca):]
                self.dentro = not self.dentro
                continue
            n = self._prefixo_parcial(texto, marca)
            if not self.dentro:
                saida.append(texto[:len(texto) - n])
            self.pendente = texto[len(texto) - n:] if n else ''
            break
        return ''.join(saida)

    def terminar(self):
        resto, self.pendente = ('' if self.dentro else self.pendente), ''
        return resto


# Alguns provedores (o Groq, atrás do Cloudflare) recusam o User-Agent padrão do urllib com 403 (erro 1010).
USER_AGENT = 'lexia/1.0'


# Limite por minuto (HTTP 429), como os 8.000 tokens por minuto do plano gratuito do Groq: espera o tempo que o
# provedor indica e tenta de novo, até 2 vezes. Espera acima de MAX_ESPERA_429 (o limite do dia acabou) não vale a
# pena: o erro sobe na hora e o serviço vai ao fallback ou à resposta segura. Com transbordo (LEXIA_TRANSBORDO_ESPERA),
# o cliente principal tem um teto menor (`max_espera_429`): acima dele, a pergunta vai na hora ao modelo de fallback,
# que no Groq tem a sua própria cota por minuto.
MAX_ESPERA_429 = 60.0
TENTATIVAS_429 = 2


def _segundos(valor):
    """'7', '5.72s', '1m26.4s', '120ms' → segundos; None se não der para ler."""
    if not valor:
        return None
    valor = valor.strip()
    try:
        return float(valor)
    except ValueError:
        pass
    total, achou = 0.0, False
    for numero, unidade in re.findall(r'(\d+(?:\.\d+)?)(ms|h|m|s)', valor):
        total += float(numero) * {'ms': 0.001, 's': 1, 'm': 60, 'h': 3600}[unidade]
        achou = True
    return total if achou else None


def espera_429(cabecalhos):
    """Segundos a esperar segundo os cabeçalhos do 429 (retry-after ou x-ratelimit-reset-tokens/-requests)."""
    for nome in ('retry-after', 'x-ratelimit-reset-tokens', 'x-ratelimit-reset-requests'):
        if (s := _segundos(cabecalhos.get(nome))) is not None:
            return s
    return None


def _post(url, corpo, cabecalhos, timeout, dormir=time.sleep, max_espera=MAX_ESPERA_429):
    """Resposta do POST; nela, `espera_429` = segundos esperados por limite por minuto antes de dar certo."""
    dados = json.dumps(corpo).encode('utf-8')
    cab = {'Content-Type': 'application/json', 'User-Agent': USER_AGENT, **cabecalhos}
    esperou = 0.0
    for tentativa in range(TENTATIVAS_429 + 1):
        try:
            resposta = urllib.request.urlopen(urllib.request.Request(url, dados, cab), timeout=timeout)
            try:
                resposta.espera_429 = round(esperou, 1)
            except AttributeError:
                pass
            return resposta
        except urllib.error.HTTPError as e:
            espera = espera_429(e.headers or {}) if e.code == 429 else None
            if espera is None or espera > max_espera or tentativa == TENTATIVAS_429:
                raise
            dormir(espera + 0.5)
            esperou += espera + 0.5


FALHAS_DISJUNTOR, PAUSA_DISJUNTOR = 3, 60.0


class ProvedorEmPausa(Exception):
    """O disjuntor está aberto: o provedor falhou seguidas vezes e não é chamado até a pausa acabar."""


def falha_do_provedor(ex) -> bool:
    """Falha do provedor (conta no disjuntor), e não do pedido: rede, tempo esgotado, conexão caída, erro 5xx."""
    if isinstance(ex, urllib.error.HTTPError):
        return ex.code >= 500
    return isinstance(ex, (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException))


class Disjuntor:
    """Circuit breaker de um cliente. Só na memória; um por cliente (principal e fallback têm o seu)."""

    def __init__(self, falhas=FALHAS_DISJUNTOR, pausa=PAUSA_DISJUNTOR, relogio=time.monotonic):
        self.limite, self.pausa, self.relogio = falhas, pausa, relogio
        self.falhas, self.aberto_ate, self.testando = 0, None, False
        self.trava = threading.Lock()

    def permitir(self) -> bool:
        with self.trava:
            if self.aberto_ate is None:
                return True
            if self.relogio() < self.aberto_ate or self.testando:
                return False
            self.testando = True          # pausa acabou: deixa passar um pedido de teste
            return True

    def sucesso(self):
        with self.trava:
            self.falhas, self.aberto_ate, self.testando = 0, None, False

    def falha(self):
        with self.trava:
            self.falhas += 1
            if self.testando or self.falhas >= self.limite:
                self.aberto_ate, self.falhas, self.testando = self.relogio() + self.pausa, 0, False

    def liberar(self):
        """O pedido de teste terminou sem dizer nada sobre o provedor (erro do próprio pedido)."""
        with self.trava:
            self.testando = False

    @property
    def aberto(self) -> bool:
        return self.aberto_ate is not None and self.relogio() < self.aberto_ate


class ClienteOllama:
    def __init__(self, modelo, url='http://127.0.0.1:11434', timeout=600, keep_alive=None):
        """`keep_alive`: por quanto tempo o Ollama mantém o modelo (e o cache do prefixo) carregado depois do pedido,
        como '30m' ou -1 (sempre); None usa o padrão do servidor (5 minutos)."""
        self.modelo, self.url, self.timeout, self.keep_alive = modelo, url.rstrip('/'), timeout, keep_alive
        self.max_espera_429 = MAX_ESPERA_429

    def _corpo(self, mensagens, opcoes, stream, formato=None, ferramentas=None):
        corpo = dict(model=self.modelo, messages=fe.mensagens_ollama(mensagens), stream=stream, think=False,
                     options=dict(opcoes))
        if self.keep_alive is not None:
            corpo['keep_alive'] = self.keep_alive
        if formato is not None:
            corpo['format'] = formato
        if ferramentas:
            corpo['tools'] = ferramentas
        return corpo

    def chat_ferramentas(self, mensagens, opcoes, ferramentas):
        t = time.monotonic()
        with _post(self.url + '/api/chat', self._corpo(mensagens, opcoes, False, ferramentas=ferramentas), {},
                   self.timeout, max_espera=self.max_espera_429) as r:
            dados = json.load(r)
        filtro = FiltroThink()
        texto = filtro.alimentar(dados['message'].get('content') or '') + filtro.terminar()
        return texto, fe.chamadas_ollama(dados['message']), dict(
            modelo=self.modelo, done_reason=dados.get('done_reason'), prompt_tokens=dados.get('prompt_eval_count'),
            tokens_saida=dados.get('eval_count'), segundos=round(time.monotonic() - t, 1))

    def chat(self, mensagens, opcoes, formato=None):
        t = time.monotonic()
        with _post(self.url + '/api/chat', self._corpo(mensagens, opcoes, False, formato), {}, self.timeout,
                   max_espera=self.max_espera_429) as r:
            dados = json.load(r)
        texto = FiltroThink()
        texto = texto.alimentar(dados['message']['content']) + texto.terminar()
        return texto, dict(modelo=self.modelo, done_reason=dados.get('done_reason'), prompt_tokens=dados.get('prompt_eval_count'),
                           tokens_saida=dados.get('eval_count'), segundos=round(time.monotonic() - t, 1))

    def chat_stream(self, mensagens, opcoes):
        t, filtro, final = time.monotonic(), FiltroThink(), {}
        with _post(self.url + '/api/chat', self._corpo(mensagens, opcoes, True), {}, self.timeout,
                   max_espera=self.max_espera_429) as r:
            for linha in r:
                if not linha.strip():
                    continue
                dados = json.loads(linha)
                if dados.get('error'):
                    raise RuntimeError(f"Ollama: {dados['error']}")
                pedaco = filtro.alimentar((dados.get('message') or {}).get('content') or '')
                if pedaco:
                    yield pedaco
                if dados.get('done'):
                    final = dados
        resto = filtro.terminar()
        if resto:
            yield resto
        return dict(modelo=self.modelo, done_reason=final.get('done_reason'), prompt_tokens=final.get('prompt_eval_count'),
                                tokens_saida=final.get('eval_count'), segundos=round(time.monotonic() - t, 1))


def _com_esquema_no_sistema(mensagens, formato):
    """Cópia das mensagens com o JSON Schema no fim da 1ª mensagem de sistema (fixo por etapa: o prefixo do prompt
    caching não muda entre perguntas)."""
    texto = '\n\nResponda com um único objeto JSON que siga este JSON Schema:\n' + json.dumps(formato, ensure_ascii=False)
    saida, feito = [], False
    for m in mensagens:
        if not feito and m.get('role') == 'system' and isinstance(m.get('content'), str):
            m, feito = dict(m, content=m['content'] + texto), True
        saida.append(m)
    if not feito:
        saida.insert(0, dict(role='system', content=texto.strip()))
    return saida


class ClienteOpenAI:
    """API compatível com /v1/chat/completions (OpenRouter, Together, vLLM, etc.).

    `corpo_extra`: campos acrescentados ao corpo de cada pedido, para o que for próprio do provedor (por exemplo, o
    modo de desligar o raciocínio do Qwen3 ou a escolha do provedor no OpenRouter).
    """

    def __init__(self, modelo, url, chave, timeout=600, corpo_extra=None, cache=pc.MODO_IMPLICITO, disjuntor=None):
        if cache not in pc.MODOS:
            raise ValueError(f'modo de prompt caching desconhecido: {cache!r} (use {", ".join(pc.MODOS)})')
        self.modelo, self.url, self.chave, self.timeout = modelo, url.rstrip('/'), chave, timeout
        self.max_espera_429 = MAX_ESPERA_429
        self.corpo_extra = dict(corpo_extra or {})
        # 'modo_json' (só nosso, não vai ao provedor): 'esquema' (padrão; response_format json_schema estrito) ou
        # 'objeto' (json_object, com o esquema escrito no prompt de sistema). O gpt-oss no Groq devolvia geração
        # vazia (400 json_validate_failed) no modo estrito em metade das perguntas (2026-12-12).
        self.modo_json = self.corpo_extra.pop('modo_json', 'esquema')
        if self.modo_json not in ('esquema', 'objeto'):
            raise ValueError(f'modo_json desconhecido: {self.modo_json!r}')
        self.cache = cache
        self.disjuntor = disjuntor

    @contextlib.contextmanager
    def _vigiado(self):
        """Passa o pedido pelo disjuntor (quando há): recusa na hora com ele aberto e conta as falhas do provedor."""
        d = self.disjuntor
        if d is None:
            yield
            return
        if not d.permitir():
            raise ProvedorEmPausa(f'{self.modelo}: provedor em pausa depois de falhas seguidas')
        try:
            yield
        except Exception as ex:
            if falha_do_provedor(ex):
                d.falha()
            else:
                d.liberar()
            raise
        except BaseException:             # gerador fechado antes do fim (a pergunta foi interrompida)
            d.liberar()
            raise
        else:
            d.sucesso()

    def _corpo(self, mensagens, opcoes, stream, formato=None, ferramentas=None):
        convertidas = fe.mensagens_openai(mensagens)
        if formato is not None and self.modo_json == 'objeto':
            convertidas = _com_esquema_no_sistema(convertidas, formato)
        corpo = pc.aplicar(dict(model=self.modelo, messages=convertidas, stream=stream, **self.corpo_extra),
                           convertidas, self.cache)
        for de, para in (('temperature', 'temperature'), ('seed', 'seed'), ('num_predict', 'max_tokens')):
            if de in opcoes:
                corpo[para] = opcoes[de]
        # Modelo que raciocina antes de responder (gpt-oss): o raciocínio conta no max_tokens, e com o teto da etapa
        # (1.500) a resposta saía vazia (Groq: 400 json_validate_failed). O corpo extra do modelo pode dar o teto.
        if 'max_tokens' in self.corpo_extra:
            corpo['max_tokens'] = self.corpo_extra['max_tokens']
        if formato is not None and self.modo_json == 'objeto':
            corpo['response_format'] = dict(type='json_object')
        elif formato is not None:
            corpo['response_format'] = dict(type='json_schema', json_schema=dict(name='saida', schema=formato, strict=True))
        if ferramentas:
            corpo['tools'] = ferramentas
        if stream:
            corpo['stream_options'] = dict(include_usage=True)
        return corpo

    def _cabecalhos(self):
        return {'Authorization': f'Bearer {self.chave}'}

    @staticmethod
    def _done_reason(finish):
        return {'length': 'length', 'stop': 'stop'}.get(finish, finish)

    def chat(self, mensagens, opcoes, formato=None):
        with self._vigiado():
            return self._chat(mensagens, opcoes, formato)

    def chat_ferramentas(self, mensagens, opcoes, ferramentas):
        with self._vigiado():
            return self._chat_ferramentas(mensagens, opcoes, ferramentas)

    def chat_stream(self, mensagens, opcoes):
        with self._vigiado():
            return (yield from self._chat_stream(mensagens, opcoes))

    def _chat(self, mensagens, opcoes, formato=None):
        t = time.monotonic()
        with _post(self.url + '/chat/completions', self._corpo(mensagens, opcoes, False, formato), self._cabecalhos(),
                   self.timeout, max_espera=self.max_espera_429) as r:
            dados = json.load(r)
        escolha = dados['choices'][0]
        filtro = FiltroThink()
        texto = filtro.alimentar(escolha['message'].get('content') or '') + filtro.terminar()
        uso = dados.get('usage') or {}
        return texto, dict(modelo=self.modelo, done_reason=self._done_reason(escolha.get('finish_reason')),
                           prompt_tokens=uso.get('prompt_tokens'), tokens_cache=pc.tokens_em_cache(uso),
                           tokens_saida=uso.get('completion_tokens'), espera_429=getattr(r, 'espera_429', 0.0),
                           segundos=round(time.monotonic() - t, 1))

    def _chat_ferramentas(self, mensagens, opcoes, ferramentas):
        t = time.monotonic()
        with _post(self.url + '/chat/completions', self._corpo(mensagens, opcoes, False, ferramentas=ferramentas),
                   self._cabecalhos(), self.timeout, max_espera=self.max_espera_429) as r:
            dados = json.load(r)
        escolha = dados['choices'][0]
        filtro = FiltroThink()
        texto = filtro.alimentar(escolha['message'].get('content') or '') + filtro.terminar()
        uso = dados.get('usage') or {}
        return texto, fe.chamadas_openai(escolha['message']), dict(
            modelo=self.modelo, done_reason=self._done_reason(escolha.get('finish_reason')),
            prompt_tokens=uso.get('prompt_tokens'), tokens_cache=pc.tokens_em_cache(uso),
            tokens_saida=uso.get('completion_tokens'), espera_429=getattr(r, 'espera_429', 0.0),
            segundos=round(time.monotonic() - t, 1))

    def _chat_stream(self, mensagens, opcoes):
        t, filtro, finish, uso = time.monotonic(), FiltroThink(), None, {}
        with _post(self.url + '/chat/completions', self._corpo(mensagens, opcoes, True), self._cabecalhos(), self.timeout,
                   max_espera=self.max_espera_429) as r:
            for linha in r:
                linha = linha.decode('utf-8').strip()
                if not linha.startswith('data:'):
                    continue
                conteudo = linha[5:].strip()
                if conteudo == '[DONE]':
                    break
                dados = json.loads(conteudo)
                if dados.get('error'):
                    raise RuntimeError(f"API: {dados['error']}")
                uso = dados.get('usage') or uso
                for escolha in dados.get('choices') or []:
                    finish = escolha.get('finish_reason') or finish
                    pedaco = filtro.alimentar((escolha.get('delta') or {}).get('content') or '')
                    if pedaco:
                        yield pedaco
        resto = filtro.terminar()
        if resto:
            yield resto
        return dict(modelo=self.modelo, done_reason=self._done_reason(finish), prompt_tokens=uso.get('prompt_tokens'),
                    tokens_cache=pc.tokens_em_cache(uso), espera_429=getattr(r, 'espera_429', 0.0),
                    tokens_saida=uso.get('completion_tokens'), segundos=round(time.monotonic() - t, 1))
