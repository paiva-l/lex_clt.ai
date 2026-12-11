"""API web do LexIA (2026-11-30): página de perguntas e rota com streaming (Server-Sent Events).

Rotas:
  GET  /               página (src/integracao/web/index.html; front Lexo.AI desde 2026-12-04)
  GET  /classico       página anterior (src/integracao/web/classico.html)
  GET  /saude          versão em produção
  GET  /privacidade    como os dados são tratados (LGPD)
  POST /api/perguntar  {"pergunta": "..."} → text/event-stream, um evento `data: {json}` por evento do
                       `servico.Servico.responder` (etapa, texto, descartar, final)
  POST /api/consultar_processo  {"numero": "...", "tipo": "ultima_movimentacao"|"listar_movimentacoes"|
                       "dados_processo"} → {"status", "texto", "origem"} (campo Consulta processual, 2026-12-03;
                       só existe com `consulta`, um `src.consulta_processual.servico.ServicoConsultaProcessual`)
Proteções para o público em geral:
  - limite de perguntas por pessoa (endereço IP) por hora (`limite_por_hora`); acima dele, 429;
  - limite de perguntas sendo respondidas ao mesmo tempo (`max_simultaneas`); acima dele, 503;
  - pergunta de 3 a `max_caracteres` caracteres;
  - pedido (corpo do POST) de no máximo `max_corpo` bytes (16 KB): acima, 413; sem Content-Length, 411. O Caddy
    também corta em 16 KB, mas a API se protege sozinha quando roda sem ele (local, Hugging Face Spaces);
  - recusas e sinais suspeitos vão para o registro de abuso (`abuso`, src/integracao/abuso.py), sem o texto e com
    a origem num código que muda todo dia;
  - página de privacidade em GET /privacidade.
O endereço IP só fica na memória, para o limite; não é gravado. O registro de cada pergunta (servico.py) não tem o
texto da pergunta nem da resposta.
"""
from __future__ import annotations

import json
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from . import guardrails as g
from .abuso import RegistroAbuso
from .servico import VERSAO

PAGINA = Path(__file__).with_name('web') / 'index.html'
PAGINA_CLASSICA = Path(__file__).with_name('web') / 'classico.html'
PAGINA_PRIVACIDADE = Path(__file__).with_name('web') / 'privacidade.html'
MAX_CORPO = 16 * 1024


class Pergunta(BaseModel):
    pergunta: str


class PedidoConsulta(BaseModel):
    numero: str
    tipo: str = 'ultima_movimentacao'


class LimitePorHora:
    """Janela deslizante de 1 hora por chave (IP)."""

    def __init__(self, limite, janela=3600, relogio=time.monotonic):
        self.limite, self.janela, self.relogio = limite, janela, relogio
        self.registros = defaultdict(deque)
        self.trava = threading.Lock()

    def permitir(self, chave):
        agora = self.relogio()
        with self.trava:
            fila = self.registros[chave]
            while fila and agora - fila[0] >= self.janela:
                fila.popleft()
            if len(fila) >= self.limite:
                return False
            fila.append(agora)
            if len(self.registros) > 100_000:          # não deixa a memória crescer sem limite
                for k in [k for k, f in self.registros.items() if not f]:
                    del self.registros[k]
            return True


def _ip(request, confiar_proxy):
    if confiar_proxy:
        encaminhado = request.headers.get('x-forwarded-for')
        if encaminhado:
            return encaminhado.split(',')[0].strip()
    return request.client.host if request.client else 'desconhecido'


def criar_app(servico, limite_por_hora=20, max_simultaneas=4, max_caracteres=1500, confiar_proxy=False, consulta=None,
              max_corpo=MAX_CORPO, abuso: RegistroAbuso | None = None):
    versao = getattr(servico, 'versao', VERSAO)
    app = FastAPI(title='LexIA', version=versao, docs_url=None, redoc_url=None)
    limite = LimitePorHora(limite_por_hora)
    vagas = threading.BoundedSemaphore(max_simultaneas)
    abuso = abuso or RegistroAbuso()  # sem `registrar`, só conta e avisa no log

    def recusar(request, codigo, evento, mensagem, **detalhes):
        abuso.anotar(evento, _ip(request, confiar_proxy), request.url.path, **detalhes)
        raise HTTPException(codigo, mensagem)

    @app.middleware('http')
    async def limitar_corpo(request: Request, call_next):
        if request.method in ('POST', 'PUT', 'PATCH'):
            tamanho = request.headers.get('content-length', '')
            ip, rota = _ip(request, confiar_proxy), request.url.path
            if not tamanho.isdigit():
                abuso.anotar('sem_tamanho', ip, rota)
                return JSONResponse({'detail': 'Pedido sem tamanho (Content-Length).'}, status_code=411)
            if int(tamanho) > max_corpo:
                abuso.anotar('pedido_grande', ip, rota, bytes=int(tamanho))
                return JSONResponse({'detail': f'Pedido grande demais (máximo de {max_corpo // 1024} KB).'},
                                    status_code=413)
        return await call_next(request)

    @app.get('/')
    def pagina():
        return FileResponse(PAGINA, media_type='text/html; charset=utf-8')

    @app.get('/classico')
    def pagina_classica():
        return FileResponse(PAGINA_CLASSICA, media_type='text/html; charset=utf-8')

    @app.get('/privacidade')
    def pagina_privacidade():
        return FileResponse(PAGINA_PRIVACIDADE, media_type='text/html; charset=utf-8')

    @app.get('/saude')
    def saude():
        return dict(ok=True, versao=versao, consulta_processual=consulta is not None)

    @app.post('/api/perguntar')
    def perguntar(dados: Pergunta, request: Request):
        pergunta = dados.pergunta.strip()
        if not 3 <= len(pergunta) <= max_caracteres:
            recusar(request, 400, 'tamanho_invalido', f'A pergunta deve ter de 3 a {max_caracteres} caracteres.',
                    caracteres=len(pergunta))
        if not limite.permitir(_ip(request, confiar_proxy)):
            recusar(request, 429, 'limite_hora', f'Limite de {limite_por_hora} perguntas por hora atingido. Tente mais tarde.')
        if not vagas.acquire(blocking=False):
            recusar(request, 503, 'ocupado', 'Muitas perguntas ao mesmo tempo. Tente de novo em instantes.')
        sinais = g.verificar_entrada(pergunta).sinais  # só para o registro; o motor faz a própria triagem
        for sinal in ('instrucao_suspeita', 'dados_pessoais'):
            if sinal in sinais:
                abuso.anotar(sinal, _ip(request, confiar_proxy), request.url.path)

        def eventos():
            try:
                for evento in servico.responder(pergunta):
                    yield f'data: {json.dumps(evento, ensure_ascii=False)}\n\n'
            except Exception:
                erro = dict(tipo='erro', mensagem='Não foi possível responder agora. Tente de novo em instantes.')
                yield f'data: {json.dumps(erro, ensure_ascii=False)}\n\n'
            finally:
                vagas.release()

        return StreamingResponse(eventos(), media_type='text/event-stream',
                                 headers={'Cache-Control': 'no-cache', 'X-Accel-Buffering': 'no'})

    @app.post('/api/consultar_processo')
    def consultar_processo(dados: PedidoConsulta, request: Request):
        from src.consulta_processual.servico import TIPOS
        if consulta is None:
            raise HTTPException(503, 'A consulta processual não está disponível agora.')
        if len(dados.numero) > 60 or dados.tipo not in TIPOS:
            recusar(request, 400, 'tamanho_invalido', 'Pedido inválido.', caracteres=len(dados.numero))
        if not limite.permitir(_ip(request, confiar_proxy)):
            recusar(request, 429, 'limite_hora', f'Limite de {limite_por_hora} pedidos por hora atingido. Tente mais tarde.')
        if not vagas.acquire(blocking=False):
            recusar(request, 503, 'ocupado', 'Muitos pedidos ao mesmo tempo. Tente de novo em instantes.')
        try:
            return consulta.consultar(dados.numero, dados.tipo)
        except Exception:
            raise HTTPException(500, 'Não foi possível consultar agora. Tente de novo em instantes.') from None
        finally:
            vagas.release()

    return app
