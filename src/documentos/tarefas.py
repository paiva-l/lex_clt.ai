"""Tarefa do worker de documentos (scripts/worker_documentos.py): lê um documento posto na fila pela API.

O RQ chama `ler_tarefa(tarefa_id)` num processo filho (fork) criado só para essa leitura. Se o arquivo travar a
leitura, o RQ mata o filho no prazo (`job_timeout`); se estourar a memória do contêiner, morre só o filho. Nos dois
casos o worker continua e a tarefa fica como falha (`fila.FilaDocumentos.consultar` explica à pessoa).

O arquivo não vai nos argumentos da tarefa (o RQ guarda os argumentos e os mostra no log): ele fica numa chave
própria do Redis com prazo de vida (`fila.chave_arquivo`), e a tarefa o tira de lá com GETDEL, de modo que, lido ou
não, ele some do Redis. O resultado volta como o valor de retorno da tarefa (o RQ guarda por `TTL_RESULTADO`).

Se a API mandou o arquivo cifrado (LEXIA_CHAVE_FILA, src/documentos/cifra.py), o worker abre com a mesma chave e
devolve o resultado cifrado também. Sem a chave, ou com a chave errada, a leitura não acontece.
"""
from __future__ import annotations

import os

from .formato import ArquivoInvalido

_REGISTRAR = None


def executar(dados: bytes, registrar=None) -> dict:
    """Leitura com a resposta sempre em dicionário: as recusas (ArquivoInvalido) viram status 'recusado'."""
    from .servico import ler_documento

    try:
        return ler_documento(dados, registrar=registrar)
    except ArquivoInvalido as erro:
        if registrar is not None:
            registrar(dict(evento='documento', status='recusado', codigo=erro.codigo))
        return dict(status='recusado', codigo=erro.codigo, mensagem=str(erro))


def _registrador():
    """Registro de uso do worker (logs/documentos.jsonl por padrão), com a poda de LEXIA_RETENCAO_DIAS."""
    global _REGISTRAR
    if _REGISTRAR is None:
        from src.integracao.retencao import RETENCAO_PADRAO, Registrador
        caminho = os.environ.get('LEXIA_REGISTRO_DOCUMENTOS', 'logs/documentos.jsonl')
        _REGISTRAR = Registrador(caminho, int(os.environ.get('LEXIA_RETENCAO_DIAS', RETENCAO_PADRAO)))
    return _REGISTRAR


def ler_tarefa(tarefa_id: str) -> dict:
    from rq import get_current_job

    from .fila import chave_arquivo

    conexao = get_current_job().connection
    dados = conexao.getdel(chave_arquivo(tarefa_id))
    if dados is None:
        return dict(status='erro', mensagem='O arquivo ficou tempo demais na fila e foi descartado. Envie de novo.')
    return ler_guardado(dados, tarefa_id, registrar=_registrador())


FALHA_CIFRA = 'A leitura de documentos está com um problema de configuração. Tente de novo mais tarde.'


def ler_guardado(dados: bytes, tarefa_id: str, registrar=None, cifra=None) -> dict:
    """Abre o arquivo cifrado (se veio cifrado), lê e devolve o resultado cifrado do mesmo jeito."""
    from .cifra import Cifra, CifraInvalida, cifrado
    if not cifrado(dados):
        return executar(dados, registrar=registrar)
    try:
        cifra = cifra or Cifra.do_ambiente()
        if cifra is None:
            raise CifraInvalida('worker sem LEXIA_CHAVE_FILA')
        aberto = cifra.decifrar(dados, tarefa_id)
    except (CifraInvalida, ValueError) as erro:
        if registrar is not None:
            registrar(dict(evento='documento', status='erro_cifra', motivo=str(erro)[:80]))
        return dict(status='erro', mensagem=FALHA_CIFRA)
    return cifra.cifrar_resultado(executar(aberto, registrar=registrar), tarefa_id)
