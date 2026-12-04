"""API web do LexIA (2026-11-30): página de perguntas e rota com streaming (Server-Sent Events).

Rotas:
  GET  /               página (src/integracao/web/index.html; front Lexo.AI desde 2026-12-04)
  GET  /classico       página anterior (src/integracao/web/classico.html)
  GET  /saude          versão em produção
  POST /api/perguntar  {"pergunta": "..."} → text/event-stream, um evento `data: {json}` por evento do
                       `servico.Servico.responder` (etapa, texto, descartar, final)
  POST /api/consultar_processo  {"numero": "...", "tipo": "ultima_movimentacao"|"listar_movimentacoes"|
                       "dados_processo"} → {"status", "texto", "origem"} (campo Consulta processual, 2026-12-03;
                       só existe com `consulta`, um `src.consulta_processual.servico.ServicoConsultaProcessual`)
Proteções para o público em geral:
  - limite de perguntas por pessoa (endereço IP) por hora (`limite_por_hora`); acima dele, 429;
  - limite de perguntas sendo respondidas ao mesmo tempo (`max_simultaneas`); acima dele, 503;
  - pergunta de 3 a `max_caracteres` caracteres.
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
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from .servico import VERSAO

PAGINA = Path(__file__).with_name('web') / 'index.html'
PAGINA_CLASSICA = Path(__file__).with_name('web') / 'classico.html'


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


def criar_app(servico, limite_por_hora=20, max_simultaneas=4, max_caracteres=1500, confiar_proxy=False, consulta=None):
    versao = getattr(servico, 'versao', VERSAO)
    app = FastAPI(title='LexIA', version=versao, docs_url=None, redoc_url=None)
    limite = LimitePorHora(limite_por_hora)
    vagas = threading.BoundedSemaphore(max_simultaneas)

    @app.get('/')
    def pagina():
        return FileResponse(PAGINA, media_type='text/html; charset=utf-8')

    @app.get('/classico')
    def pagina_classica():
        return FileResponse(PAGINA_CLASSICA, media_type='text/html; charset=utf-8')

    @app.get('/saude')
    def saude():
        return dict(ok=True, versao=versao, consulta_processual=consulta is not None)

    @app.post('/api/perguntar')
    def perguntar(dados: Pergunta, request: Request):
        pergunta = dados.pergunta.strip()
        if not 3 <= len(pergunta) <= max_caracteres:
            raise HTTPException(400, f'A pergunta deve ter de 3 a {max_caracteres} caracteres.')
        if not limite.permitir(_ip(request, confiar_proxy)):
            raise HTTPException(429, f'Limite de {limite_por_hora} perguntas por hora atingido. Tente mais tarde.')
        if not vagas.acquire(blocking=False):
            raise HTTPException(503, 'Muitas perguntas ao mesmo tempo. Tente de novo em instantes.')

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
            raise HTTPException(400, 'Pedido inválido.')
        if not limite.permitir(_ip(request, confiar_proxy)):
            raise HTTPException(429, f'Limite de {limite_por_hora} pedidos por hora atingido. Tente mais tarde.')
        if not vagas.acquire(blocking=False):
            raise HTTPException(503, 'Muitos pedidos ao mesmo tempo. Tente de novo em instantes.')
        try:
            return consulta.consultar(dados.numero, dados.tipo)
        except Exception:
            raise HTTPException(500, 'Não foi possível consultar agora. Tente de novo em instantes.') from None
        finally:
            vagas.release()

    return app
