"""Prompt caching do serviço do LexIA (2026-12-02).

O provedor só reaproveita o processamento de um prompt se o COMEÇO dele for idêntico, byte a byte, ao de um pedido
anterior. No LexIA, o começo fixo é a mensagem de sistema de cada etapa (escolha v3.5, redação v3 + regra 26 e
exemplos, fallback); o que varia (data atual, fontes, pergunta) fica na mensagem do usuário, depois dela. Este módulo
não muda o texto de nenhum prompt: a v3.5 congelada continua igual.

Como cada servidor aproveita o prefixo:
  - Ollama: reaproveita sozinho o cache KV do prefixo comum com o pedido anterior do mesmo slot, enquanto o modelo
    estiver carregado. O cliente manda `keep_alive` para o modelo (e o cache) não ser descarregado entre perguntas.
    Com `OLLAMA_NUM_PARALLEL` > 1, cada slot guarda o seu prefixo, e a escolha e a redação deixam de apagar o cache
    uma da outra. O Ollama não informa quantos tokens vieram do cache.
  - API compatível com a da OpenAI: modo `MODO_IMPLICITO` (padrão), não muda o corpo; vale para provedores com cache
    automático de prefixo. `MODO_CHAVE` manda `prompt_cache_key` (o hash do prefixo), que ajuda a mandar pedidos
    com o mesmo prefixo ao mesmo servidor, nos provedores que aceitam o campo. `MODO_MARCADO` marca as mensagens de
    sistema com `cache_control` (provedores que só fazem cache com marca explícita). Os tokens lidos do cache, quando
    o provedor os informa, vêm em `info['tokens_cache']`.
"""
from __future__ import annotations

import hashlib
import json

MODO_IMPLICITO, MODO_CHAVE, MODO_MARCADO = 'implicito', 'chave', 'marcado'
MODOS = (MODO_IMPLICITO, MODO_CHAVE, MODO_MARCADO)


def mensagens_fixas(mensagens):
    """As mensagens de sistema do início do pedido: o prefixo que se repete entre perguntas."""
    fixas = []
    for m in mensagens:
        if m.get('role') != 'system':
            break
        fixas.append(m)
    return fixas


def prefixo_sha256(mensagens):
    """Hash do prefixo fixo (None se o pedido não começa por mensagem de sistema). Não identifica a pergunta."""
    fixas = mensagens_fixas(mensagens)
    if not fixas:
        return None
    dados = json.dumps([[m['role'], m['content']] for m in fixas], ensure_ascii=False)
    return hashlib.sha256(dados.encode('utf-8')).hexdigest()


def chave_cache(mensagens):
    """Valor de `prompt_cache_key`: igual para todos os pedidos com o mesmo prefixo fixo."""
    sha = prefixo_sha256(mensagens)
    return f'lexia-{sha[:32]}' if sha else None


def marcar_sistema(mensagens):
    """Cópia das mensagens com a ÚLTIMA mensagem de sistema do prefixo marcada com `cache_control` (o provedor guarda
    tudo até a marca). O texto não muda; só passa para a forma de partes de conteúdo."""
    n = len(mensagens_fixas(mensagens))
    if not n or not isinstance(mensagens[n - 1].get('content'), str):
        return list(mensagens)
    marcada = dict(mensagens[n - 1], content=[dict(type='text', text=mensagens[n - 1]['content'],
                                                  cache_control=dict(type='ephemeral'))])
    return [*mensagens[:n - 1], marcada, *mensagens[n:]]


def aplicar(corpo, mensagens, modo):
    """Ajusta o corpo de /chat/completions conforme o modo. `mensagens` já está no formato da API."""
    if modo not in MODOS:
        raise ValueError(f'modo de prompt caching desconhecido: {modo!r} (use {", ".join(MODOS)})')
    if modo == MODO_CHAVE:
        chave = chave_cache(mensagens)
        if chave:
            corpo['prompt_cache_key'] = chave
    elif modo == MODO_MARCADO:
        corpo['messages'] = marcar_sistema(mensagens)
    return corpo


def tokens_em_cache(uso):
    """Tokens do prompt lidos do cache, como o provedor informar no `usage`; None se não informar."""
    uso = uso or {}
    detalhes = uso.get('prompt_tokens_details') or {}
    for valor in (detalhes.get('cached_tokens'), uso.get('cache_read_input_tokens'), uso.get('prompt_cache_hit_tokens')):
        if isinstance(valor, int):
            return valor
    return None
