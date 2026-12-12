"""Fila da leitura de documentos: o lado da API (POST /api/documento põe, GET /api/documento/{tarefa} consulta).

Duas formas, com a mesma interface `enviar(dados) -> tarefa` e `consultar(tarefa) -> dict | None`:

  FilaDocumentos  produção (LEXIA_REDIS_URL): Redis + RQ, como o worker da equipe (femathrl0/Lexai). A API só põe
                  na fila; quem lê é o worker (scripts/worker_documentos.py, contêiner Linux do compose.worker.yaml),
                  um processo filho por leitura, com prazo e teto de memória. A API nunca abre o PDF nem a imagem.
  LeituraLocal    desenvolvimento sem Redis: lê no próprio processo, numa thread, sem isolamento nem prazo. Serve
                  para testar a página no Windows, onde o worker do RQ não roda (ele precisa de fork).

O arquivo fica no Redis numa chave própria com prazo de vida (TTL_ARQUIVO) e a tarefa o tira de lá ao começar
(GETDEL). O Redis do compose roda sem gravar em disco (--save "" --appendonly no), com senha, e com
LEXIA_CHAVE_FILA o arquivo e o resultado ficam lá só cifrados (src/documentos/cifra.py).
Estados que `consultar` devolve: 'na_fila' (com `posicao`), 'lendo', o resultado da leitura (status 'ok',
'nova_foto', 'sem_texto' ou 'recusado') ou 'erro' (prazo estourado, memória, worker caiu).
"""
from __future__ import annotations

import re
import threading
import time
import uuid

FILA = 'documentos'
PRAZO = 120               # segundos por leitura (30 páginas escaneadas levam ~90 s)
TTL_ARQUIVO = 600         # o arquivo espera na fila no máximo 10 min
TTL_RESULTADO = 300       # o resultado fica 5 min para a página buscar
MAX_NA_FILA = 20
TAREFA = re.compile(r'^[0-9a-f]{32}$')
FUNCAO = 'src.documentos.tarefas.ler_tarefa'   # por nome: a API não importa o leitor

MENSAGEM_PRAZO = (f'A leitura passou do tempo limite ({PRAZO // 60} minutos). Envie um arquivo menor, com menos '
                  'páginas, ou só as páginas que interessam.')
MENSAGEM_FALHA = 'Não consegui ler este arquivo. Confira se ele abre normalmente no seu aparelho e envie de novo.'


class FilaCheia(Exception):
    """Muitos documentos esperando: a API responde 503."""


class SemWorker(Exception):
    """Nenhum worker ligado à fila: a API responde 503 em vez de deixar a pessoa esperando."""


def chave_arquivo(tarefa_id: str) -> str:
    return f'lexia:documento:{tarefa_id}'


class FilaDocumentos:
    def __init__(self, redis, prazo=PRAZO, max_na_fila=MAX_NA_FILA, exigir_worker=True, cifra=None):
        from rq import Queue
        self.redis, self.prazo, self.max_na_fila, self.exigir_worker = redis, prazo, max_na_fila, exigir_worker
        self.cifra = cifra
        self.fila = Queue(FILA, connection=redis)

    def enviar(self, dados: bytes) -> str:
        from src.integracao import rastreio
        with rastreio.span('bancos.redis', operacao='enfileirar', bytes=len(dados)):
            return self._enviar(dados)

    def _enviar(self, dados: bytes) -> str:
        from rq import Worker
        if self.exigir_worker and Worker.count(queue=self.fila) == 0:
            raise SemWorker
        if self.fila.count >= self.max_na_fila:
            raise FilaCheia
        tarefa = uuid.uuid4().hex
        guardado = self.cifra.cifrar(dados, tarefa) if self.cifra is not None else dados
        self.redis.set(chave_arquivo(tarefa), guardado, ex=TTL_ARQUIVO)
        self.fila.enqueue(FUNCAO, tarefa, job_id=tarefa, job_timeout=self.prazo, result_ttl=TTL_RESULTADO,
                          failure_ttl=TTL_RESULTADO, ttl=TTL_ARQUIVO, description=f'ler_documento({tarefa})')
        return tarefa

    def consultar(self, tarefa: str) -> dict | None:
        from rq.exceptions import NoSuchJobError
        from rq.job import Job, JobStatus
        if not TAREFA.match(tarefa):
            return None
        try:
            job = Job.fetch(tarefa, connection=self.redis)
        except NoSuchJobError:
            return None
        estado = job.get_status(refresh=True)
        if estado == JobStatus.QUEUED:
            posicao = self.fila.get_job_position(tarefa)
            return dict(status='na_fila', posicao=(posicao or 0) + 1)
        if estado == JobStatus.STARTED:
            return dict(status='lendo')
        if estado == JobStatus.FINISHED:
            return self._abrir(job.return_value(), tarefa) or dict(status='erro', mensagem=MENSAGEM_FALHA)
        return dict(status='erro', mensagem=mensagem_da_falha(job.exc_info or ''))

    def _abrir(self, valor, tarefa):
        """Resultado cifrado pelo worker volta aberto; sem a chave certa, vira erro (nunca os bytes cifrados)."""
        if not (isinstance(valor, dict) and 'cifrado' in valor):
            return valor
        from .cifra import CifraInvalida
        if self.cifra is None:
            return None
        try:
            return self.cifra.decifrar_resultado(valor, tarefa)
        except (CifraInvalida, ValueError):
            return None

    def disponivel(self) -> bool:
        from rq import Worker
        try:
            return Worker.count(queue=self.fila) > 0
        except Exception:
            return False


def mensagem_da_falha(exc_info: str) -> str:
    """Prazo estourado (o RQ mata o processo filho com JobTimeoutException) ou outra falha (memória, worker caiu)."""
    return MENSAGEM_PRAZO if 'JobTimeoutException' in exc_info else MENSAGEM_FALHA


class LeituraLocal:
    """Sem Redis: lê na hora, no próprio processo (até `max_simultaneas` ao mesmo tempo), e guarda o resultado na
    memória por TTL_RESULTADO para a página buscar como faria com a fila."""

    def __init__(self, ler, max_simultaneas=2, relogio=time.monotonic):
        self.ler, self.relogio = ler, relogio
        self.vagas = threading.BoundedSemaphore(max_simultaneas)
        self.resultados: dict[str, tuple[float, dict]] = {}
        self.trava = threading.Lock()

    def enviar(self, dados: bytes) -> str:
        if not self.vagas.acquire(blocking=False):
            raise FilaCheia
        try:
            resultado = self.ler(dados)
        except Exception:
            resultado = dict(status='erro', mensagem=MENSAGEM_FALHA)
        finally:
            self.vagas.release()
        tarefa = uuid.uuid4().hex
        agora = self.relogio()
        with self.trava:
            self.resultados = {k: v for k, v in self.resultados.items() if agora - v[0] < TTL_RESULTADO}
            self.resultados[tarefa] = (agora, resultado)
        return tarefa

    def consultar(self, tarefa: str) -> dict | None:
        with self.trava:
            item = self.resultados.get(tarefa)
        if item is None or self.relogio() - item[0] >= TTL_RESULTADO:
            return None
        return item[1]

    def disponivel(self) -> bool:
        return True
