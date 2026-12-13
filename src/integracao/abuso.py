"""Registro de recusas e sinais suspeitos da API (2026-12-11), sem o texto das perguntas e sem o IP.

Cada linha do JSONL (padrão logs/abuso.jsonl) tem a data, a hora cheia, o evento, a rota e a `origem`: um código
de 16 caracteres tirado do IP com um segredo sorteado a cada dia e que só fica na memória. No mesmo dia, o mesmo IP
dá o mesmo código, e dá para ver se os eventos vêm de uma pessoa só; de um dia para o outro o código muda, e não dá
para voltar ao IP nem seguir a pessoa.

Eventos:
  recusas (a API não respondeu): limite_hora (429), limite_tokens (429, orçamento de tokens da hora), ocupado (503), simultaneas_pessoa (429, a mesma pessoa com respostas demais em andamento), pedido_grande (413), sem_tamanho (411),
    tamanho_invalido (400: pergunta com menos de 3 ou mais de `max_caracteres` caracteres, ou arquivo vazio),
    formato_invalido (415: arquivo enviado em /api/documento que não é PDF nem foto)
  sinais (a API respondeu): instrucao_suspeita (tentativa de mudar as instruções do modelo) e dados_pessoais (a
    pergunta tinha CPF, RG, telefone etc., que foram mascarados)

Quando uma origem chega a `alerta_por_dia` eventos no dia, sai um aviso no log do serviço (uma vez por dia).
`scripts/resumo_abuso.py` resume o arquivo por dia.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
from collections import Counter
from datetime import datetime

RECUSAS = {'limite_hora', 'limite_tokens', 'ocupado', 'simultaneas_pessoa', 'pedido_grande', 'sem_tamanho', 'tamanho_invalido', 'formato_invalido',
           'chave_invalida', 'convite_invalido',
           'conta_limite', 'conta_outra_origem', 'conta_senha_errada',    # contas da página (contas_rotas.py)
           'armadilha_caminho', 'armadilha_chave'}                       # honeytokens (armadilhas.py)
SINAIS = {'instrucao_suspeita', 'dados_pessoais'}


class RegistroAbuso:
    def __init__(self, registrar=None, alerta_por_dia=30, relogio=datetime.now, aviso=None):
        self.registrar, self.alerta_por_dia, self.relogio = registrar, alerta_por_dia, relogio
        self.aviso = aviso or (lambda msg: print(msg, flush=True))
        self.trava = threading.Lock()
        self._dia, self._segredo, self._contagem = None, b'', Counter()

    def _virar_dia(self, dia):
        if dia != self._dia:
            self._dia, self._segredo, self._contagem = dia, secrets.token_bytes(32), Counter()

    def origem(self, ip: str) -> str:
        with self.trava:
            self._virar_dia(self.relogio().date().isoformat())
            return hmac.new(self._segredo, (ip or '').encode(), hashlib.sha256).hexdigest()[:16]

    def anotar(self, evento: str, ip: str, rota: str, **detalhes):
        if evento not in RECUSAS | SINAIS:
            raise ValueError(f'evento desconhecido: {evento}')
        agora = self.relogio()
        origem = self.origem(ip)
        with self.trava:
            self._contagem[origem] += 1
            n = self._contagem[origem]
        if self.registrar:
            self.registrar(dict(data=agora.date().isoformat(), hora=agora.hour, evento=evento,
                                tipo='recusa' if evento in RECUSAS else 'sinal', rota=rota, origem=origem, **detalhes))
        if n == self.alerta_por_dia:
            self.aviso(f'[abuso] a origem {origem} chegou a {n} eventos hoje (último: {evento} em {rota}); '
                       f'ver logs/abuso.jsonl e scripts/resumo_abuso.py')
