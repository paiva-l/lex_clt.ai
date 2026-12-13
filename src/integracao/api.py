"""API web do LexIA (2026-11-30): página de perguntas e rota com streaming (Server-Sent Events).

Rotas:
  GET  /               página (src/integracao/web/index.html; front Lexo.AI desde 2026-12-04)
  GET  /classico       página anterior (src/integracao/web/classico.html)
  GET  /saude          versão em produção
  GET  /privacidade    Política de Privacidade (LGPD), com o botão de revogar a aprovação
  GET  /termos         Termos de Uso (responsabilidade pelo conteúdo, remoção e suspensão pelo serviço)
LGPD (2026-12-12; docs/lgpd.md), ligada com `aprovacoes` (src/integracao/aprovacoes.py):
  POST   /api/aprovacao        {"versao", "finalidades"} → {"id", "versao", "finalidades"}: balão de entrada da página
                               (Termos, Política, envio ao provedor de IA). O banco guarda só isso (código, data,
                               versão e hash dos textos, finalidades)
  POST   /api/aprovacao/{id}/finalidades  {"finalidade": "consulta_processual"|"ler_documentos"}: balão do primeiro
                               uso da consulta ou da leitura de documento → {"finalidades"}
  DELETE /api/aprovacao/{id}   revoga. Sem cabeçalho `X-Aprovacao` que autorize o uso → 428, com `X-Aprovacao-Versao`
                               e `X-Aprovacao-Finalidade` (entrada, consulta_processual ou ler_documentos)
  Dados sensíveis (dados_sensiveis.py) saem da pergunta antes do motor; a página recebe um evento `dados_sensiveis`
  com as categorias (nunca o termo), e a API dos escritórios, o campo `dados_sensiveis_removidos`.
  GET  /advogados      apresentação da API dos escritórios (aberta pelo balão "API" da página principal), com o
                       caminho do cadastro, que segue em /contratar
  GET  /calculadora    calculadora trabalhista (rescisão, aviso, férias, 13º, FGTS), aberta pelo botão ao lado do
                       anexo; a conta é feita no navegador e nada é enviado ao servidor
  GET  /glossario      glossário trabalhista com busca; GET /glossario.json: os termos, que a página principal
                       também usa para explicar os termos sublinhados nas respostas
  /api/conta/*         contas da página (cadastro com código por e-mail, entrada, sessão por cookie, redefinição de
                       senha, exclusão) e GET /redefinir: só com `contas` (src/integracao/contas_rotas.py)
  GET  /contratar      divulgação do plano (planos.json) antes do aceite; POST /api/contratacao com convite de uso
                       único (contratacao.Convites) cria a chave e guarda a aprovação `contratacao_api`
  GET  /cancelar       página; POST /v1/cancelar (Bearer) revoga a chave na hora e devolve o protocolo
  GET  /direitos       direitos do titular (art. 18): ver e baixar a própria aprovação (GET /api/aprovacao/{id}),
                       revogar, e pedir acesso, correção, eliminação, portabilidade… (POST /api/direitos → e-mail
                       ao contato com protocolo e prazo de 15 dias). GET /termos/{AAAA-MM-DD} e
                       /privacidade/{AAAA-MM-DD}: cada versão aceita continua legível (web/versoes/)
  POST /api/perguntar  {"pergunta": "..."} → text/event-stream, um evento `data: {json}` por evento do
                       `servico.Servico.responder` (etapa, texto, descartar, final)
  POST /api/consultar_processo  {"numero": "...", "tipo": "ultima_movimentacao"|"listar_movimentacoes"|
                       "dados_processo"} → {"status", "texto", "origem"} (campo Consulta processual, 2026-12-03;
                       só existe com `consulta`, um `src.consulta_processual.servico.ServicoConsultaProcessual`)
  POST /api/documento  corpo = o arquivo (PDF ou foto JPG/PNG/WEBP/TIFF), sem multipart → 202 {"tarefa", "status":
                       "na_fila"}. A API só confere tamanho e assinatura e põe na fila (`documentos`, uma
                       `src.documentos.fila.FilaDocumentos` ou `LeituraLocal`); quem abre o arquivo é o worker
  GET  /api/documento/{tarefa}  andamento: {"status": "na_fila", "posicao"}, {"status": "lendo"} ou o resultado
                       da leitura (src/documentos/servico.py: status, mensagem, documento, frases, avisos, perguntas);
                       404 se a tarefa não existe ou já expirou (5 min). O arquivo e o texto não são gravados.
Proteções para o público em geral:
  - limite de perguntas por pessoa (endereço IP) por hora (`limite_por_hora`); acima dele, 429;
  - orçamento de tokens da LLM por pessoa por hora (`tokens_por_hora`, 0 desliga): cada resposta desconta os tokens
    de entrada e saída que o provedor informou (campo `tokens` do evento final, que a API tira antes de mandar à
    página); com o orçamento gasto, 429. A pergunta que começa dentro do orçamento termina mesmo que passe dele.
    Se a resposta acaba sem evento final (a pessoa fechou a página, erro), desconta `TOKENS_SEM_FINAL`, porque o
    motor de agentes segue rodando e gastando;
  - limite de perguntas sendo respondidas ao mesmo tempo (`max_simultaneas`); acima dele, 503. Cada pessoa (IP)
    ocupa no máximo `max_por_pessoa` dessas vagas (2026-12-12): quem abre várias abas não tira a vez dos outros;
    acima, 429 `simultaneas_pessoa`;
  - pergunta de 3 a `max_caracteres` caracteres;
  - pedido (corpo do POST) de no máximo `max_corpo` bytes (16 KB): acima, 413; sem Content-Length, 411. O Caddy
    também corta em 16 KB, mas a API se protege sozinha quando roda sem ele (local, Hugging Face Spaces). A rota
    do documento aceita até `max_documento` bytes (10 MB), conta no mesmo limite por hora e responde 503 com a fila
    cheia ou sem worker;
  - recusas e sinais suspeitos vão para o registro de abuso (`abuso`, src/integracao/abuso.py), sem o texto e com
    a origem num código que muda todo dia;
  - página de privacidade em GET /privacidade;
  - avaliação das respostas (POST /api/avaliacao, src/integracao/avaliacao.py): o evento final leva um código de uso
    único (`avaliacao`); o voto só vale com ele, uma vez, e vai para o registro e o e-mail de contato, sem texto e
    sem IP. Resposta de risco imediato (`avaliar: false` do motor) não recebe código.
API dos escritórios (2026-12-11, piloto fechado; docs/api_advogados.md; só com `chaves`, um `ChavesAPI`):
  POST /v1/perguntar   cabeçalho `Authorization: Bearer lx_...`; {"pergunta": "...", "publico": "advogado"|"leigo"}
                       → JSON {versao, status, texto, publico, fontes (estruturadas, com o trecho), modelo, segundos}.
                       Cotas por chave (perguntas e tokens por hora, janela deslizante), em vez das do IP; 401 sem
                       chave válida; o uso vai para `registrar_api` (id da chave, status, tokens; sem texto).
Observabilidade (2026-12-12; docs/observabilidade.md): GET /metrics para o Prometheus, só com `metricas_token`
(cabeçalho `Authorization: Bearer <token>`; sem token configurado ou com token errado, 404), e um span `gateway` por pedido (rastreio.py).
O endereço IP só fica na memória, para o limite; não é gravado. O registro de cada pergunta (servico.py) não tem o
texto da pergunta nem da resposta.
"""
from __future__ import annotations

import collections
import hashlib
import hmac
import inspect
import json
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel

from . import contratacao as ct
from . import dados_sensiveis as ds
from . import guardrails as g
from . import metricas as mt
from . import rastreio
from .aprovacoes import FINALIDADES, documentos_vigentes
from .contas import COOKIE as COOKIE_CONTA
from .abuso import RegistroAbuso
from .armadilhas import Armadilhas, env_falso
from .avaliacao import MOTIVOS, VOTOS, Avaliacoes
from .servico import VERSAO

PAGINA = Path(__file__).with_name('web') / 'index.html'
PAGINA_CLASSICA = Path(__file__).with_name('web') / 'classico.html'
FONTES = Path(__file__).with_name('web') / 'fontes'
MARCA = Path(__file__).with_name('web') / 'marca'
SERVICE_WORKER = Path(__file__).with_name('web') / 'sw.js'
MARCA_ARQUIVO = re.compile(r'[a-z0-9-]+\.(png|ico)|site\.webmanifest')
FONTE_ARQUIVO = re.compile(r'[a-z0-9-]+\.(woff2|css)|OFL-[A-Za-z]+\.txt')
PAGINA_PRIVACIDADE = Path(__file__).with_name('web') / 'privacidade.html'
PAGINA_TERMOS = Path(__file__).with_name('web') / 'termos.html'
PAGINA_CONTRATAR = Path(__file__).with_name('web') / 'contratar.html'
PAGINA_CANCELAR = Path(__file__).with_name('web') / 'cancelar.html'
PAGINA_DIREITOS = Path(__file__).with_name('web') / 'direitos.html'
PAGINA_ADVOGADOS = Path(__file__).with_name('web') / 'advogados.html'
PAGINA_CALCULADORA = Path(__file__).with_name('web') / 'calculadora.html'
PAGINA_GLOSSARIO = Path(__file__).with_name('web') / 'glossario.html'
GLOSSARIO = Path(__file__).with_name('web') / 'glossario.json'
VERSOES = Path(__file__).with_name('web') / 'versoes'
DATA_VERSAO = re.compile(r'^\d{4}-\d{2}-\d{2}[a-z]?$')        # letra no fim: outra versão no mesmo dia
VERSAO_ACEITA = re.compile(r'^termos-(\d{4}-\d{2}-\d{2}[a-z]?)\.politica-(\d{4}-\d{2}-\d{2}[a-z]?)$')
EMAIL = re.compile(r'^[^@\s<>]{1,64}@[^@\s<>]{1,190}\.[A-Za-z]{2,}$')
# Direitos do titular (LGPD, art. 18). O prazo é o do art. 19, II (declaração completa em até 15 dias).
PEDIDOS_TITULAR = {'acesso': 'Acesso aos meus dados', 'correcao': 'Correção de dados',
                   'eliminacao': 'Eliminação de dados', 'portabilidade': 'Portabilidade dos dados',
                   'revogacao': 'Revogação do consentimento', 'informacao': 'Informação sobre compartilhamento',
                   'oposicao': 'Oposição a um tratamento', 'outro': 'Outro pedido sobre os meus dados'}
PRAZO_TITULAR_DIAS = 15
# Balão de entrada: sem elas não dá para responder (Política, "bases legais"; LGPD, art. 9º, § 3º). A consulta
# processual e a leitura de documento têm balão próprio, no primeiro uso (consentimento por finalidade, art. 8º, § 4º).
FINALIDADES_ENTRADA = ('responder_perguntas', 'transferencia_internacional', 'dados_saude_trabalho')
FINALIDADES_POR_USO = ('consulta_processual', 'ler_documentos')
ACEITES_CONTRATACAO = ('plano', 'termos', 'politica', 'transferencia')
ROTULOS_PLANO = (('preco', 'Preço'), ('periodicidade', 'Periodicidade'), ('renovacao', 'Renovação'), ('cotas', 'Cotas'),
                 ('cancelamento', 'Cancelamento'), ('arrependimento', 'Arrependimento (7 dias)'),
                 ('dados_apos_cancelamento', 'Seus dados depois do cancelamento'),
                 ('suspensao', 'Suspensão pela Lexo.AI'))
MAX_CORPO = 16 * 1024
MAX_DOCUMENTO = 10 * 1024 * 1024
ROTA_DOCUMENTO = '/api/documento'


class PedidoAvaliacao(BaseModel):
    resposta: str
    voto: str
    motivo: str | None = None


class Pergunta(BaseModel):
    pergunta: str
    conversa: str | None = None       # id da conversa guardada (só com a sessão aberta e a guarda ligada)


class PerguntaAPI(BaseModel):
    pergunta: str
    publico: str = 'advogado'


class PedidoAprovacao(BaseModel):
    versao: str
    finalidades: list[str]


class PedidoFinalidade(BaseModel):
    finalidade: str


class PedidoTitular(BaseModel):
    tipo: str
    mensagem: str = ''
    contato: str | None = None
    aprovacao: str | None = None
    consentimento: bool = False


class PedidoContratacao(BaseModel):
    convite: str
    plano: str
    plano_versao: str
    documentos_versao: str
    aceites: dict[str, bool]


class PedidoConsulta(BaseModel):
    numero: str
    tipo: str = 'ultima_movimentacao'


class VagasPorPessoa:
    """Respostas em andamento por chave (IP). Só na memória."""

    def __init__(self, maximo):
        self.maximo, self.em_uso, self.trava = maximo, collections.Counter(), threading.Lock()

    def pegar(self, chave) -> bool:
        with self.trava:
            if self.maximo and self.em_uso[chave] >= self.maximo:
                return False
            self.em_uso[chave] += 1
            return True

    def soltar(self, chave):
        with self.trava:
            self.em_uso[chave] -= 1
            if self.em_uso[chave] <= 0:
                del self.em_uso[chave]


class LimitePorHora:
    """Janela deslizante de 1 hora por chave (IP)."""

    def __init__(self, limite, janela=3600, relogio=time.monotonic):
        self.limite, self.janela, self.relogio = limite, janela, relogio
        self.registros = defaultdict(deque)
        self.trava = threading.Lock()

    def permitir(self, chave, limite=None):
        """`limite`: o desta chave, quando cada uma tem o seu (chaves da API dos escritórios)."""
        agora = self.relogio()
        with self.trava:
            fila = self.registros[chave]
            while fila and agora - fila[0] >= self.janela:
                fila.popleft()
            if len(fila) >= (self.limite if limite is None else limite):
                return False
            fila.append(agora)
            if len(self.registros) > 100_000:          # não deixa a memória crescer sem limite
                for k in [k for k, f in self.registros.items() if not f]:
                    del self.registros[k]
            return True


TOKENS_SEM_FINAL = 6000   # mediana medida no Groq em 2026-12-11: 5.560 e 6.137 tokens por pergunta (2 chamadas)


class DonosDasLeituras:
    """Cada leitura de documento pertence a quem a enviou (isolamento por pessoa; docs/lgpd.md, "Segurança").

    O resultado tem dados do documento (nome, CPF, salário). O id da tarefa já é sorteado (uuid4), mas sozinho seria
    um segredo ao portador: um link copiado, um log, uma extensão do navegador. Por isso o GET também precisa da
    mesma aprovação (X-Aprovacao) que fez o POST; quem não tem recebe 404, como se a leitura não existisse.
    Guarda só o hash da aprovação, na memória, pelo tempo de vida da leitura.
    """

    def __init__(self, validade=1200, maximo=5000, relogio=time.monotonic):
        self.validade, self.maximo, self.relogio = validade, maximo, relogio
        self.donos = {}                            # tarefa → (hash da aprovação, instante)
        self.trava = threading.Lock()

    @staticmethod
    def _hash(aprovacao):
        return hashlib.sha256(('leitura:' + (aprovacao or '')).encode()).hexdigest()

    def guardar(self, tarefa, aprovacao):
        agora = self.relogio()
        with self.trava:
            if len(self.donos) >= self.maximo:
                self.donos = {t: v for t, v in self.donos.items() if agora - v[1] < self.validade}
            self.donos[tarefa] = (self._hash(aprovacao), agora)

    def confere(self, tarefa, aprovacao):
        with self.trava:
            item = self.donos.get(tarefa)
        if item is None or self.relogio() - item[1] >= self.validade:
            return False
        return hmac.compare_digest(item[0], self._hash(aprovacao))


class OrcamentoTokens:
    """Tokens gastos por chave (IP) numa janela deslizante de 1 hora. Só na memória, como o `LimitePorHora`."""

    def __init__(self, limite, janela=3600, relogio=time.monotonic):
        self.limite, self.janela, self.relogio = limite, janela, relogio
        self.gastos = defaultdict(deque)          # chave → (instante, tokens)
        self.trava = threading.Lock()

    def _somar(self, chave, agora):
        fila = self.gastos[chave]
        while fila and agora - fila[0][0] >= self.janela:
            fila.popleft()
        return sum(t for _, t in fila)

    def disponivel(self, chave, limite=None):
        limite = self.limite if limite is None else limite
        if not limite:
            return True
        with self.trava:
            return self._somar(chave, self.relogio()) < limite

    def gastar(self, chave, tokens, sempre=False):
        """`sempre`: conta mesmo com o limite geral desligado (as chaves da API têm limite próprio)."""
        if not (self.limite or sempre) or not tokens:
            return
        with self.trava:
            agora = self.relogio()
            self._somar(chave, agora)
            self.gastos[chave].append((agora, int(tokens)))
            if len(self.gastos) > 100_000:
                for k in [k for k, f in self.gastos.items() if not f]:
                    del self.gastos[k]


def _html_planos(planos: dict) -> str:
    """Cada plano com todos os campos da divulgação, antes das caixas de aceite (CDC, art. 6º, III, e art. 31)."""
    import html
    blocos = []
    for p in planos['planos']:
        marcado = ' checked' if len(planos['planos']) == 1 else ''
        itens = ''.join(f'<dt>{rotulo}</dt><dd>{html.escape(str(p[campo]))}</dd>' for campo, rotulo in ROTULOS_PLANO)
        blocos.append(f'<div class="plano"><label class="escolha"><input type="radio" name="plano" '
                      f'value="{html.escape(p["id"])}"{marcado} /> {html.escape(p["nome"])}</label><dl>{itens}</dl></div>')
    return '\n'.join(blocos)


def _ip(request, confiar_proxy):
    # 'cloudflare' (túnel da Cloudflare): o CF-Connecting-IP é posto pela Cloudflare e a pessoa não consegue
    # falsificar; o primeiro item do X-Forwarded-For vem de quem pede e passaria por cima do limite por IP.
    if confiar_proxy == 'cloudflare':
        cf = request.headers.get('cf-connecting-ip')
        if cf:
            return cf.strip()
        return request.client.host if request.client else 'desconhecido'
    if confiar_proxy:
        encaminhado = request.headers.get('x-forwarded-for')
        if encaminhado:
            return encaminhado.split(',')[0].strip()
    return request.client.host if request.client else 'desconhecido'


def criar_app(servico, limite_por_hora=20, max_simultaneas=4, max_caracteres=1500, confiar_proxy=False, consulta=None,
              max_corpo=MAX_CORPO, abuso: RegistroAbuso | None = None, documentos=None, max_documento=MAX_DOCUMENTO,
              tokens_por_hora=0, avaliacoes: Avaliacoes | None = None, registrar_avaliacao=None, enviador=None,
              avaliacoes_por_hora=60, chaves=None, registrar_api=None, metricas_token: str | None = None,
              aprovacoes=None, convites: ct.Convites | None = None, planos=ct.PLANOS, aprovacoes_por_hora=30,
              contas=None, exigir_https=False, url_publica: str | None = None, chave_isca: str | None = None,
              max_por_pessoa=2):
    versao = getattr(servico, 'versao', VERSAO)
    # sem /docs, /redoc nem /openapi.json: o mapa das rotas não fica à mostra para quem varre o site
    app = FastAPI(title='LexIA', version=versao, docs_url=None, redoc_url=None, openapi_url=None)
    limite = LimitePorHora(limite_por_hora)
    orcamento = OrcamentoTokens(tokens_por_hora)
    avaliacoes = avaliacoes or Avaliacoes()
    limite_avaliacoes = LimitePorHora(avaliacoes_por_hora)
    limite_chaves, orcamento_chaves = LimitePorHora(0), OrcamentoTokens(0)   # cota de cada chave vem do registro
    try:
        aceita_publico = 'publico' in inspect.signature(servico.responder).parameters
    except (TypeError, ValueError):
        aceita_publico = False
    limite_aprovacoes = LimitePorHora(aprovacoes_por_hora)       # também conta as tentativas de contratação
    limite_titular = LimitePorHora(5)                             # pedidos de direitos por IP por hora
    donos_leituras = DonosDasLeituras()
    vagas = threading.BoundedSemaphore(max_simultaneas)
    vagas_pessoa = VagasPorPessoa(max_por_pessoa)

    def pegar_vagas(request, ip):
        """Uma vaga da pessoa e uma do serviço; sem as duas, recusa e não fica com nenhuma."""
        if not vagas_pessoa.pegar(ip):
            recusar(request, 429, 'simultaneas_pessoa', 'Você já tem respostas em andamento. Espere uma terminar '
                    'e tente de novo.')
        if not vagas.acquire(blocking=False):
            vagas_pessoa.soltar(ip)
            recusar(request, 503, 'ocupado', 'Muitas perguntas ao mesmo tempo. Tente de novo em instantes.')

    def soltar_vagas(ip):
        vagas.release()
        vagas_pessoa.soltar(ip)
    abuso = abuso or RegistroAbuso()  # sem `registrar`, só conta e avisa no log

    def recusar(request, codigo, evento, mensagem, **detalhes):
        abuso.anotar(evento, _ip(request, confiar_proxy), request.url.path, **detalhes)
        raise HTTPException(codigo, mensagem)

    FALTA = {'entrada': 'Para continuar, leia e aceite os Termos de Uso e a Política de Privacidade.',
             'consulta_processual': 'Para consultar o processo, autorize o envio do número ao DataJud (CNJ).',
             'ler_documentos': 'Para ler o documento, autorize a leitura no aviso de privacidade.'}

    def exigir_aprovacao(request, finalidade='responder_perguntas'):
        """Sem aprovação da versão em vigor que autorize este uso, 428 (antes de gastar a cota da pessoa)."""
        if aprovacoes is None:
            return
        codigo = request.headers.get('x-aprovacao')
        try:
            if not aprovacoes.valida(codigo):
                falta = 'entrada'
            elif not aprovacoes.valida(codigo, finalidade=finalidade):
                falta = finalidade
            else:
                return
        except Exception:
            raise HTTPException(503, 'Não foi possível conferir a sua aprovação agora. Tente de novo em instantes.') from None
        mt.APROVACOES.labels('uso_pagina', 'faltou').inc()
        raise HTTPException(428, FALTA[falta], headers={'X-Aprovacao-Versao': aprovacoes.versao,
                                                        'X-Aprovacao-Finalidade': falta})

    def conta_que_guarda(request):
        """A conta da sessão, se ela pediu para guardar as conversas; senão None (e nunca atrapalha a resposta)."""
        if contas is None or not request.cookies.get(COOKIE_CONTA):
            return None
        try:
            conta = contas.conta_da_sessao(request.cookies.get(COOKIE_CONTA))
        except Exception:
            return None
        return conta if contas.guarda_conversas(conta) else None

    def guardar_troca(conta, id_conversa, pergunta, evento):
        """Grava pergunta e resposta mascaradas (os números das decisões citadas, que são públicos, ficam)."""
        rotulos = [f.get('rotulo') or '' for f in evento.get('fontes') or []]
        publicos = [m.group(0) for r in rotulos for m in g.PROCESSO_CNJ.finditer(r)]
        try:
            return contas.anotar_conversa(conta, id_conversa, g.mascarar(pergunta)[0],
                                          g.mascarar(evento.get('texto') or '', publicos)[0], rotulos)
        except Exception:
            return None

    def tirar_sensiveis(pergunta):
        limpa, categorias = ds.limpar(pergunta)
        for c in categorias:
            mt.DADOS_SENSIVEIS.labels(c).inc()
        return limpa, categorias

    @app.middleware('http')
    async def limitar_corpo(request: Request, call_next):
        if request.method in ('POST', 'PUT', 'PATCH'):
            tamanho = request.headers.get('content-length', '')
            ip, rota = _ip(request, confiar_proxy), request.url.path
            if not tamanho.isdigit():
                abuso.anotar('sem_tamanho', ip, rota)
                return JSONResponse({'detail': 'Pedido sem tamanho (Content-Length).'}, status_code=411)
            maximo = max_documento if rota == ROTA_DOCUMENTO and request.method == 'POST' else max_corpo
            if int(tamanho) > maximo:
                abuso.anotar('pedido_grande', ip, rota, bytes=int(tamanho))
                teto = f'{maximo // (1024 * 1024)} MB' if maximo >= 1024 * 1024 else f'{maximo // 1024} KB'
                return JSONResponse({'detail': f'Pedido grande demais (máximo de {teto}).'}, status_code=413)
        return await call_next(request)

    mt.INFO.labels(versao, getattr(servico, 'versao', '').startswith('agentes') and 'agentes' or 'v36').set(1)

    def _avisar_armadilha(assunto, corpo):
        if enviador is not None:      # em segundo plano: quem caiu na isca não percebe demora diferente
            threading.Thread(target=enviador.enviar_mensagem, args=(assunto, corpo), daemon=True).start()

    armadilhas = Armadilhas(chave_isca, lambda evento, request: abuso.anotar(
        evento, _ip(request, confiar_proxy), request.url.path[:80]), _avisar_armadilha)
    app.state.armadilhas = armadilhas

    @app.middleware('http')
    async def armadilha(request: Request, call_next):
        """Honeytokens (armadilhas.py): caminhos que só varredura pede e a chave-isca do /.env falso."""
        if armadilhas.caminho_isca(request.url.path):
            armadilhas.caiu_no_caminho(request)
            if request.url.path == '/.env' and armadilhas.chave_isca:
                return Response(env_falso(armadilhas.chave_isca), media_type='text/plain')
            return JSONResponse({'detail': 'Not Found'}, status_code=404)
        if armadilhas.chave_usada(request.headers.get('authorization')):
            armadilhas.caiu_na_chave(request)
            return JSONResponse({'detail': 'Chave da API ausente, inválida ou revogada.'}, status_code=401,
                                headers={'WWW-Authenticate': 'Bearer'})
        return await call_next(request)

    @app.middleware('http')
    async def medir(request: Request, call_next):
        """Métrica e span `gateway` de cada pedido. Rótulo pela rota do FastAPI, nunca pelo caminho bruto."""
        inicio = time.perf_counter()
        with rastreio.tracer().start_as_current_span('gateway', kind=rastreio.trace.SpanKind.SERVER) as s:
            s.set_attribute('http.request.method', request.method)
            codigo = 500
            try:
                resposta = await call_next(request)
                codigo = resposta.status_code
                return resposta
            finally:
                rota = mt.rota_de(request)
                s.update_name(f'gateway {request.method} {rota}')
                s.set_attribute('http.route', rota)
                s.set_attribute('http.response.status_code', codigo)
                if codigo >= 500:
                    s.set_status(rastreio.trace.Status(rastreio.trace.StatusCode.ERROR))
                if rota != '/metrics':
                    mt.REQUISICOES.labels(rota, str(codigo)).inc()
                    mt.DURACAO_HTTP.labels(rota).observe(time.perf_counter() - inicio)

    @app.get('/metrics', include_in_schema=False)
    def metricas(request: Request):
        if not metricas_token:
            raise HTTPException(404, 'Not Found')
        enviado = (request.headers.get('authorization') or '')[7:].strip()
        if not request.headers.get('authorization', '').lower().startswith('bearer ') or \
                not hmac.compare_digest(enviado.encode(), metricas_token.encode()):
            raise HTTPException(404, 'Not Found')    # sem o token certo, igual a uma página que não existe
        corpo, tipo = mt.exportar()
        return Response(corpo, media_type=tipo)

    def com_endereco(caminho: Path, request: Request, trocas=()) -> HTMLResponse:
        """Página com o endereço completo nas etiquetas Open Graph (WhatsApp e redes sociais pedem URL absoluta).
        O endereço vem de LEXIA_URL_PUBLICA; sem ela (uso local), do próprio pedido."""
        base = (url_publica or str(request.base_url)).rstrip('/')
        html = caminho.read_text(encoding='utf-8').replace('content="/', f'content="{base}/')
        for antes, depois in trocas:
            html = html.replace(antes, depois, 1)
        return HTMLResponse(html, headers={'Cache-Control': 'no-cache'})

    @app.get('/')
    def pagina(request: Request):
        # com contas, o botão "Entrar" já vem visível: abre na hora, sem esperar o /saude
        return com_endereco(PAGINA, request, [('id="entrarBtn" hidden', 'id="entrarBtn"')] if contas is not None else [])

    @app.get('/favicon.ico')
    def favicon():
        return FileResponse(MARCA / 'favicon.ico', media_type='image/x-icon', headers={'Cache-Control': 'public, max-age=604800'})

    @app.get('/sw.js')
    def service_worker():
        """Só para o site poder ser instalado como app (PWA); não guarda nada (web/sw.js). Na raiz, para valer no site todo."""
        return FileResponse(SERVICE_WORKER, media_type='text/javascript; charset=utf-8',
                            headers={'Cache-Control': 'no-cache'})

    @app.get('/marca/{arquivo}')
    def marca(arquivo: str):
        """Favicon, ícones do celular, imagem de compartilhamento (Open Graph) e manifesto."""
        caminho = MARCA / arquivo
        if not MARCA_ARQUIVO.fullmatch(arquivo) or not caminho.is_file():
            raise HTTPException(404, 'Not Found')
        tipo = {'png': 'image/png', 'ico': 'image/x-icon', 'webmanifest': 'application/manifest+json'}
        return FileResponse(caminho, media_type=tipo[arquivo.rsplit('.', 1)[1]],
                            headers={'Cache-Control': 'public, max-age=604800'})

    @app.get('/classico')
    def pagina_classica():
        return FileResponse(PAGINA_CLASSICA, media_type='text/html; charset=utf-8')

    @app.get('/privacidade')
    def pagina_privacidade():
        return FileResponse(PAGINA_PRIVACIDADE, media_type='text/html; charset=utf-8')

    @app.get('/termos')
    def pagina_termos():
        return FileResponse(PAGINA_TERMOS, media_type='text/html; charset=utf-8')

    @app.get('/cancelar')
    def pagina_cancelar():
        return FileResponse(PAGINA_CANCELAR, media_type='text/html; charset=utf-8')

    @app.get('/fontes/{arquivo}')
    def fonte(arquivo: str):
        """Fontes servidas pelo próprio site (sem Google Fonts: nenhum terceiro recebe o IP ao abrir a página)."""
        caminho = FONTES / arquivo
        if not FONTE_ARQUIVO.fullmatch(arquivo) or not caminho.is_file():
            raise HTTPException(404, 'Not Found')
        tipo = {'woff2': 'font/woff2', 'css': 'text/css; charset=utf-8', 'txt': 'text/plain; charset=utf-8'}
        return FileResponse(caminho, media_type=tipo[arquivo.rsplit('.', 1)[1]],
                            headers={'Cache-Control': 'public, max-age=2592000'})

    @app.get('/advogados')
    def pagina_advogados(request: Request):
        return com_endereco(PAGINA_ADVOGADOS, request)

    @app.get('/calculadora')
    def pagina_calculadora(request: Request):
        return com_endereco(PAGINA_CALCULADORA, request)

    @app.get('/glossario')
    def pagina_glossario(request: Request):
        return com_endereco(PAGINA_GLOSSARIO, request)

    @app.get('/glossario.json')
    def glossario():
        return FileResponse(GLOSSARIO, media_type='application/json; charset=utf-8',
                            headers={'Cache-Control': 'public, max-age=3600'})

    @app.get('/direitos')
    def pagina_direitos():
        return FileResponse(PAGINA_DIREITOS, media_type='text/html; charset=utf-8')

    def versao_do_texto(nome, data):
        if not DATA_VERSAO.match(data):
            raise HTTPException(404, 'Versão não encontrada.')
        caminho = VERSOES / f'{nome}-{data}.html'
        if not caminho.exists():
            raise HTTPException(404, 'Versão não encontrada.')
        return FileResponse(caminho, media_type='text/html; charset=utf-8')

    @app.get('/termos/{data}')
    def termos_versao(data: str):
        return versao_do_texto('termos', data)

    @app.get('/privacidade/{data}')
    def privacidade_versao(data: str):
        return versao_do_texto('privacidade', data)

    @app.get('/api/aprovacao/{id_aprovacao}')
    def ver_aprovacao(id_aprovacao: str):
        """Acesso e portabilidade (art. 18, II e V): tudo o que o banco tem sobre esta aprovação."""
        if aprovacoes is None or len(id_aprovacao) > 64 or not id_aprovacao.startswith('ap_'):
            raise HTTPException(404, 'Aprovação não encontrada.')
        try:
            linha = aprovacoes.obter(id_aprovacao)
        except Exception:
            raise HTTPException(503, 'Não foi possível consultar agora. Tente de novo em instantes.') from None
        if linha is None:
            raise HTTPException(404, 'Aprovação não encontrada. Ela pode ter sido apagada pelo prazo de guarda.')
        datas = VERSAO_ACEITA.match(linha['versao'])
        iso = lambda d: d.isoformat() if hasattr(d, 'isoformat') else d
        return dict(id=linha['id'], tipo=linha['tipo'], versao=linha['versao'], finalidades=list(linha['finalidades']),
                    termos_sha256=linha['termos_sha256'], politica_sha256=linha['politica_sha256'],
                    criado_em=iso(linha['criado_em']), revogado_em=iso(linha['revogado_em']),
                    finalidades_em={f: iso(d) for f, d in (linha.get('finalidades_em') or {}).items()},
                    vigente=linha['revogado_em'] is None and linha['versao'] == aprovacoes.versao,
                    termos=f'/termos/{datas.group(1)}' if datas else None,
                    politica=f'/privacidade/{datas.group(2)}' if datas else None)

    @app.post('/api/direitos')
    def pedir_direito(dados: PedidoTitular, request: Request):
        """Pedido do titular (art. 18): vai por e-mail ao contato, com protocolo; nada fica no servidor."""
        if dados.tipo not in PEDIDOS_TITULAR or len(dados.mensagem) > 2000 or len(dados.aprovacao or '') > 64:
            raise HTTPException(400, 'Pedido inválido.')
        if not dados.consentimento:
            raise HTTPException(400, 'Marque a autorização para usarmos a mensagem e o e-mail só para responder ao pedido.')
        contato = (dados.contato or '').strip()
        if contato and (len(contato) > 254 or not EMAIL.match(contato)):
            raise HTTPException(400, 'O e-mail para resposta não parece válido.')
        if not limite_titular.permitir(_ip(request, confiar_proxy)):
            recusar(request, 429, 'limite_hora', 'Muitos pedidos nesta hora. Tente mais tarde ou escreva para o contato.')
        if enviador is None:
            raise HTTPException(503, 'O envio de pedidos está desligado agora. Escreva para o e-mail de contato da '
                                     'Política de Privacidade.')
        hoje = time.strftime('%Y-%m-%d')
        protocolo = f"LGPD-{hoje.replace('-', '')}-{secrets.token_hex(3).upper()}"
        prazo = time.strftime('%Y-%m-%d', time.localtime(time.time() + PRAZO_TITULAR_DIAS * 86400))
        aprovacao = ''
        if dados.aprovacao and aprovacoes is not None and dados.aprovacao.startswith('ap_'):
            try:
                linha = aprovacoes.obter(dados.aprovacao)
            except Exception:
                linha = None
            aprovacao = (f"Aprovação informada: {linha['id']} · {linha['versao']} · finalidades "
                         f"{', '.join(linha['finalidades'])} · revogada: {'sim' if linha['revogado_em'] else 'não'}"
                         if linha else f'Aprovação informada: {dados.aprovacao} (não encontrada)')
        corpo = (f"Pedido de titular de dados (LGPD, art. 18) pela página /direitos.\n\n"
                 f"Protocolo: {protocolo}\nTipo: {PEDIDOS_TITULAR[dados.tipo]}\nData: {hoje}\n"
                 f"Responder até: {prazo} ({PRAZO_TITULAR_DIAS} dias, art. 19, II)\n"
                 f"Responder para: {contato or '(a pessoa não deixou e-mail)'}\n{aprovacao}\n\n"
                 f"Mensagem:\n{dados.mensagem.strip() or '(sem mensagem)'}\n\n"
                 "Este e-mail não entra na limpeza de 90 dias: guarde-o por 5 anos como prova do atendimento.\n")
        enviado = enviador.enviar_mensagem(f'[Lexo.AI titular] {PEDIDOS_TITULAR[dados.tipo]} · {protocolo}', corpo,
                                           responder_para=contato or None)
        if not enviado:
            raise HTTPException(503, 'Não foi possível enviar o pedido agora. Tente de novo ou escreva para o contato.')
        mt.APROVACOES.labels('titular', dados.tipo).inc()
        return dict(protocolo=protocolo, tipo=dados.tipo, data=hoje, prazo_resposta=prazo, resposta_por_email=bool(contato))

    @app.get('/contratar')
    def pagina_contratar():
        dados = ct.carregar_planos(planos)
        versao_docs = aprovacoes.versao if aprovacoes is not None else documentos_vigentes()['versao']
        corpo = (PAGINA_CONTRATAR.read_text(encoding='utf-8').replace('{{PLANOS}}', _html_planos(dados))
                 .replace('{{PLANOS_VERSAO}}', dados['versao']).replace('{{DOCUMENTOS_VERSAO}}', versao_docs))
        return Response(corpo, media_type='text/html; charset=utf-8')

    @app.get('/saude')
    def saude():
        estado = dict(ok=True, versao=versao, consulta_processual=consulta is not None,
                      documentos=documentos is not None and documentos.disponivel(), contas=contas is not None)
        if aprovacoes is not None:
            estado['aprovacao'] = dict(exigida=True, versao=aprovacoes.versao, finalidades=list(FINALIDADES_ENTRADA),
                                       por_uso=list(FINALIDADES_POR_USO))
        return estado

    @app.post('/api/aprovacao')
    def aprovar(dados: PedidoAprovacao, request: Request):
        if aprovacoes is None:
            raise HTTPException(404, 'Not Found')
        if not limite_aprovacoes.permitir(_ip(request, confiar_proxy)):
            recusar(request, 429, 'limite_hora', 'Muitos pedidos nesta hora. Tente mais tarde.')
        if dados.versao != aprovacoes.versao:
            raise HTTPException(409, 'Os Termos ou a Política mudaram. Recarregue a página e leia a versão nova.')
        permitidas = FINALIDADES_ENTRADA + FINALIDADES_POR_USO
        if len(dados.finalidades) > len(permitidas) or set(FINALIDADES_ENTRADA) - set(dados.finalidades) or \
                set(dados.finalidades) - set(permitidas):
            raise HTTPException(400, 'Finalidades inválidas.')
        finalidades = [f for f in permitidas if f in dados.finalidades]
        try:
            linha = aprovacoes.registrar('uso_pagina', finalidades)
        except Exception:
            raise HTTPException(503, 'Não foi possível guardar a sua aprovação agora. Tente de novo em instantes.') from None
        mt.APROVACOES.labels('uso_pagina', 'dada').inc()
        return dict(id=linha['id'], versao=linha['versao'], finalidades=linha['finalidades'])

    @app.post('/api/aprovacao/{id_aprovacao}/finalidades')
    def aprovar_uso(id_aprovacao: str, dados: PedidoFinalidade, request: Request):
        if aprovacoes is None:
            raise HTTPException(404, 'Not Found')
        if dados.finalidade not in FINALIDADES_POR_USO:
            raise HTTPException(400, 'Finalidade inválida.')
        if not limite_aprovacoes.permitir(_ip(request, confiar_proxy)):
            recusar(request, 429, 'limite_hora', 'Muitos pedidos nesta hora. Tente mais tarde.')
        if len(id_aprovacao) > 64 or not id_aprovacao.startswith('ap_'):
            raise HTTPException(404, 'Aprovação não encontrada.')
        try:
            finalidades = aprovacoes.acrescentar(id_aprovacao, dados.finalidade)
        except Exception:
            raise HTTPException(503, 'Não foi possível guardar a sua autorização agora. Tente de novo em instantes.') from None
        if finalidades is None:
            raise HTTPException(428, FALTA['entrada'], headers={'X-Aprovacao-Versao': aprovacoes.versao,
                                                                'X-Aprovacao-Finalidade': 'entrada'})
        mt.APROVACOES.labels('uso_pagina', 'uso_' + dados.finalidade).inc()
        return dict(finalidades=finalidades)

    @app.delete('/api/aprovacao/{id_aprovacao}')
    def revogar_aprovacao(id_aprovacao: str):
        if aprovacoes is None:
            raise HTTPException(404, 'Not Found')
        if len(id_aprovacao) > 64 or not id_aprovacao.startswith('ap_'):
            raise HTTPException(404, 'Aprovação não encontrada.')
        try:
            revogada = aprovacoes.revogar(id_aprovacao)
        except Exception:
            raise HTTPException(503, 'Não foi possível revogar agora. Tente de novo em instantes.') from None
        if not revogada:
            raise HTTPException(404, 'Aprovação não encontrada ou já revogada.')
        mt.APROVACOES.labels('uso_pagina', 'revogada').inc()
        return dict(revogada=True)

    @app.post('/api/contratacao')
    def contratar(dados: PedidoContratacao, request: Request):
        if aprovacoes is None or convites is None or chaves is None:
            raise HTTPException(404, 'Not Found')
        if not limite_aprovacoes.permitir(_ip(request, confiar_proxy)):
            recusar(request, 429, 'limite_hora', 'Muitas tentativas nesta hora. Tente mais tarde.')
        tabela = ct.carregar_planos(planos)
        plano = next((p for p in tabela['planos'] if p['id'] == dados.plano), None)
        if plano is None:
            raise HTTPException(400, 'Plano inválido.')
        if dados.plano_versao != tabela['versao'] or dados.documentos_versao != aprovacoes.versao:
            raise HTTPException(409, 'As condições mudaram desde que você abriu a página. Recarregue e leia de novo.')
        if not all(dados.aceites.get(a) is True for a in ACEITES_CONTRATACAO):
            raise HTTPException(400, 'Marque todos os itens do aceite para contratar.')
        convite = convites.conferir(dados.convite.strip())
        if convite is None or convite['plano'] != plano['id']:
            recusar(request, 403, 'convite_invalido', 'Convite inválido, vencido, já usado ou de outro plano.')
        from .aprovacoes import novo_id
        protocolo = novo_id('contratacao_api')
        chave, registro = chaves.criar(convite['escritorio'], plano['perguntas_por_hora'], plano['tokens_por_hora'],
                                       plano=plano['id'], plano_versao=tabela['versao'], aprovacao=protocolo,
                                       convite=convite['id'])
        try:
            linha = aprovacoes.registrar('contratacao_api', ('api_escritorios', 'transferencia_internacional'),
                                         referencia=registro['id'], id_aprovacao=protocolo)
        except Exception:
            chaves.revogar(registro['id'], 'falha_na_contratacao')
            raise HTTPException(503, 'Não foi possível concluir a contratação agora. Tente de novo.') from None
        convites.usar(convite['id'], registro['id'])
        mt.APROVACOES.labels('contratacao_api', 'dada').inc()
        return dict(chave=chave, id_chave=registro['id'], protocolo=linha['id'], plano=plano['id'],
                    data=registro['criada'], cancelar='/cancelar')

    @app.post('/v1/cancelar')
    def cancelar(request: Request):
        if chaves is None:
            raise HTTPException(404, 'Not Found')
        cliente = chaves.autenticar(request.headers.get('authorization'))
        if cliente is None:
            abuso.anotar('chave_invalida', _ip(request, confiar_proxy), request.url.path)
            raise HTTPException(401, 'Chave da API ausente, inválida ou já cancelada.', headers={'WWW-Authenticate': 'Bearer'})
        chaves.revogar(cliente['id'], 'pelo_cliente')
        hoje = time.strftime('%Y-%m-%d')
        protocolo = f"cn_{cliente['id']}_{hoje.replace('-', '')}"
        if aprovacoes is not None:
            try:
                protocolo = aprovacoes.registrar('cancelamento_api', ('api_escritorios',), referencia=cliente['id'])['id']
                if cliente.get('aprovacao'):
                    aprovacoes.revogar(cliente['aprovacao'])
            except Exception:
                pass            # a chave já foi revogada: o cancelamento vale mesmo sem o registro no banco
        mt.APROVACOES.labels('cancelamento_api', 'dada').inc()
        if registrar_api:
            try:
                registrar_api(dict(data=hoje, evento='cancelamento', chave=cliente['id'], protocolo=protocolo))
            except Exception:
                pass
        return dict(cancelado=True, id_chave=cliente['id'], protocolo=protocolo, data=hoje)

    @app.post('/api/perguntar')
    def perguntar(dados: Pergunta, request: Request):
        pergunta = dados.pergunta.strip()
        if not 3 <= len(pergunta) <= max_caracteres:
            recusar(request, 400, 'tamanho_invalido', f'A pergunta deve ter de 3 a {max_caracteres} caracteres.',
                    caracteres=len(pergunta))
        exigir_aprovacao(request)
        ip = _ip(request, confiar_proxy)
        with rastreio.span('auth.limites', tipo='ip'):
            if not orcamento.disponivel(ip):
                recusar(request, 429, 'limite_tokens', 'Você atingiu o limite de uso desta hora. Tente de novo mais tarde.')
            if not limite.permitir(ip):
                recusar(request, 429, 'limite_hora', f'Limite de {limite_por_hora} perguntas por hora atingido. Tente mais tarde.')
        pegar_vagas(request, ip)
        sinais = g.verificar_entrada(pergunta).sinais  # só para o registro; o motor faz a própria triagem
        for sinal in ('instrucao_suspeita', 'dados_pessoais'):
            if sinal in sinais:
                abuso.anotar(sinal, _ip(request, confiar_proxy), request.url.path)
        pergunta, sensiveis = tirar_sensiveis(pergunta)
        conta = conta_que_guarda(request)

        def eventos():
            cobrado = False
            mt.EM_ANDAMENTO.inc()
            try:
                if sensiveis:
                    aviso = dict(tipo='dados_sensiveis', categorias=sensiveis, mensagem=ds.aviso(sensiveis))
                    yield f'data: {json.dumps(aviso, ensure_ascii=False)}\n\n'
                for evento in servico.responder(pergunta):
                    if evento.get('tipo') == 'final':
                        evento = dict(evento)
                        evento.pop('fontes_detalhe', None)
                        orcamento.gastar(ip, evento.pop('tokens', 0))
                        cobrado = True
                        if evento.pop('avaliar', True):
                            evento['avaliacao'] = avaliacoes.emitir(dict(
                                versao=evento.get('versao'), status=evento.get('status'),
                                fontes=[f.get('rotulo') for f in evento.get('fontes') or []],
                                pergunta_sha256=hashlib.sha256(pergunta.encode('utf-8')).hexdigest()))
                            if conta is not None and (guardada := guardar_troca(conta, dados.conversa, pergunta, evento)):
                                evento['conversa'] = guardada
                    yield f'data: {json.dumps(evento, ensure_ascii=False)}\n\n'
            except Exception:
                erro = dict(tipo='erro', mensagem='Não foi possível responder agora. Tente de novo em instantes.')
                yield f'data: {json.dumps(erro, ensure_ascii=False)}\n\n'
            finally:
                if not cobrado:
                    orcamento.gastar(ip, TOKENS_SEM_FINAL)
                mt.EM_ANDAMENTO.dec()
                soltar_vagas(ip)

        return StreamingResponse(eventos(), media_type='text/event-stream',
                                 headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

    @app.post('/v1/perguntar')
    def perguntar_api(dados: PerguntaAPI, request: Request):
        if chaves is None:
            raise HTTPException(404, 'Not Found')
        if not aceita_publico:
            raise HTTPException(501, 'A API dos escritórios precisa do motor de agentes.')
        with rastreio.span('auth.chave') as s:
            cliente = chaves.autenticar(request.headers.get('authorization'))
            s.set_attribute('autenticado', cliente is not None)
            if cliente is not None:
                s.set_attribute('chave', cliente['id'])        # detalhe no trace, nunca em rótulo de métrica
        if cliente is None:
            abuso.anotar('chave_invalida', _ip(request, confiar_proxy), request.url.path)
            raise HTTPException(401, 'Chave da API ausente, inválida ou revogada.', headers={'WWW-Authenticate': 'Bearer'})
        pergunta, id_chave = dados.pergunta.strip(), cliente['id']
        if dados.publico not in ('advogado', 'leigo'):
            raise HTTPException(400, 'publico deve ser "advogado" ou "leigo".')
        if not 3 <= len(pergunta) <= max_caracteres:
            recusar(request, 400, 'tamanho_invalido', f'A pergunta deve ter de 3 a {max_caracteres} caracteres.',
                    caracteres=len(pergunta), chave=id_chave)
        with rastreio.span('auth.limites', tipo='chave', chave=id_chave):
            if not orcamento_chaves.disponivel(id_chave, cliente['tokens_por_hora']):
                recusar(request, 429, 'limite_tokens', 'Cota de tokens desta hora atingida.', chave=id_chave)
            if not limite_chaves.permitir(id_chave, cliente['perguntas_por_hora']):
                recusar(request, 429, 'limite_hora', f"Cota de {cliente['perguntas_por_hora']} perguntas por hora atingida.",
                        chave=id_chave)
        if not vagas.acquire(blocking=False):
            recusar(request, 503, 'ocupado', 'Muitas perguntas ao mesmo tempo. Tente de novo em instantes.',
                    chave=id_chave)
        pergunta, sensiveis = tirar_sensiveis(pergunta)
        final, tokens = None, TOKENS_SEM_FINAL
        mt.EM_ANDAMENTO.inc()
        try:
            try:
                for evento in servico.responder(pergunta, publico=dados.publico):
                    if evento.get('tipo') == 'final':
                        final = evento
            except Exception:
                raise HTTPException(500, 'Não foi possível responder agora. Tente de novo em instantes.') from None
            if final is None:
                raise HTTPException(500, 'Não foi possível responder agora. Tente de novo em instantes.')
            tokens = final.get('tokens') or 0
        finally:
            # pagamentos.cota: onde a cobrança por escritório vai entrar; hoje só desconta a cota de tokens.
            with rastreio.span('pagamentos.cota', chave=id_chave, tokens=tokens):
                orcamento_chaves.gastar(id_chave, tokens, sempre=True)
            mt.EM_ANDAMENTO.dec()
            vagas.release()
        if registrar_api:
            try:
                registrar_api(dict(data=time.strftime('%Y-%m-%d'), evento='api', chave=id_chave, publico=dados.publico,
                                   status=final.get('status'), versao=final.get('versao'), tokens=tokens,
                                   segundos=final.get('segundos'),
                                   pergunta_sha256=hashlib.sha256(pergunta.encode('utf-8')).hexdigest()))
            except Exception:
                pass
        return dict(versao=final.get('versao'), status=final.get('status'), texto=final.get('texto'),
                    publico=dados.publico, fontes=final.get('fontes_detalhe') or final.get('fontes') or [],
                    modelo=final.get('modelo'), segundos=final.get('segundos'), dados_sensiveis_removidos=sensiveis)

    @app.post('/api/avaliacao')
    def avaliar(dados: PedidoAvaliacao, request: Request):
        if dados.voto not in VOTOS or (dados.motivo is not None and dados.motivo not in MOTIVOS) or len(dados.resposta) > 64:
            recusar(request, 400, 'tamanho_invalido', 'Avaliação inválida.')
        if not limite_avaliacoes.permitir(_ip(request, confiar_proxy)):
            recusar(request, 429, 'limite_hora', 'Muitas avaliações nesta hora. Obrigado!')
        resposta = avaliacoes.usar(dados.resposta)
        if resposta is None:
            raise HTTPException(404, 'Esta resposta não pode mais ser avaliada.')
        reg = dict(evento='avaliacao', voto=dados.voto, motivo=dados.motivo if dados.voto == 'nao' else None, **resposta)
        if registrar_avaliacao:
            try:
                registrar_avaliacao(reg)
            except Exception:
                pass
        if enviador is not None:
            enviador.enviar_depois(dict(reg, data=reg.get('data') or time.strftime('%Y-%m-%d')))
        return dict(ok=True)

    @app.post('/api/consultar_processo')
    def consultar_processo(dados: PedidoConsulta, request: Request):
        from src.consulta_processual.servico import TIPOS
        if consulta is None:
            raise HTTPException(503, 'A consulta processual não está disponível agora.')
        if len(dados.numero) > 60 or dados.tipo not in TIPOS:
            recusar(request, 400, 'tamanho_invalido', 'Pedido inválido.', caracteres=len(dados.numero))
        exigir_aprovacao(request, 'consulta_processual')
        ip = _ip(request, confiar_proxy)
        if not limite.permitir(ip):
            recusar(request, 429, 'limite_hora', f'Limite de {limite_por_hora} pedidos por hora atingido. Tente mais tarde.')
        pegar_vagas(request, ip)
        try:
            return consulta.consultar(dados.numero, dados.tipo)
        except Exception:
            raise HTTPException(500, 'Não foi possível consultar agora. Tente de novo em instantes.') from None
        finally:
            soltar_vagas(ip)

    @app.post(ROTA_DOCUMENTO)
    async def enviar_documento(request: Request):
        from src.documentos.fila import FilaCheia, SemWorker
        from src.documentos.formato import ArquivoInvalido, conferir
        if documentos is None:
            raise HTTPException(503, 'A leitura de documentos não está disponível agora.')
        exigir_aprovacao(request, 'ler_documentos')
        if not limite.permitir(_ip(request, confiar_proxy)):
            recusar(request, 429, 'limite_hora', f'Limite de {limite_por_hora} pedidos por hora atingido. Tente mais tarde.')
        dados = await request.body()
        if len(dados) > max_documento:  # Content-Length mentiroso
            recusar(request, 413, 'pedido_grande', 'Arquivo grande demais.', bytes=len(dados))
        try:
            conferir(dados)
        except ArquivoInvalido as erro:
            evento = {413: 'pedido_grande', 415: 'formato_invalido'}.get(erro.codigo, 'tamanho_invalido')
            recusar(request, erro.codigo, evento, str(erro), bytes=len(dados))
        try:
            tarefa = await run_in_threadpool(documentos.enviar, dados)
        except FilaCheia:
            recusar(request, 503, 'ocupado', 'Muitos documentos sendo lidos agora. Tente de novo em instantes.')
        except SemWorker:
            raise HTTPException(503, 'A leitura de documentos está parada agora. Tente de novo mais tarde.') from None
        except Exception:
            raise HTTPException(503, 'Não foi possível receber o documento agora. Tente de novo em instantes.') from None
        donos_leituras.guardar(tarefa, request.headers.get('x-aprovacao'))
        return JSONResponse(dict(tarefa=tarefa, status='na_fila'), status_code=202)

    @app.get(ROTA_DOCUMENTO + '/{tarefa}')
    def andamento_documento(tarefa: str, request: Request):
        if documentos is None:
            raise HTTPException(503, 'A leitura de documentos não está disponível agora.')
        if not donos_leituras.confere(tarefa, request.headers.get('x-aprovacao')):
            raise HTTPException(404, 'Leitura não encontrada: ela pode ter expirado. Envie o documento de novo.')
        try:
            estado = documentos.consultar(tarefa)
        except Exception:
            raise HTTPException(503, 'Não foi possível consultar a leitura agora. Tente de novo em instantes.') from None
        if estado is None:
            raise HTTPException(404, 'Leitura não encontrada: ela pode ter expirado. Envie o documento de novo.')
        return estado

    if contas is not None:                       # cadastro, entrada e redefinição de senha (contas_rotas.py)
        from .contas_rotas import instalar
        instalar(app, contas, abuso, confiar_proxy, exigir_https=exigir_https)

    from .cabecalhos import instalar as instalar_cabecalhos
    instalar_cabecalhos(app)    # por último: o de fora, vale para todas as respostas (CSP e no-store da API)

    return app
