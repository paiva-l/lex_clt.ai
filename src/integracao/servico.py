"""Serviço do LexIA: uma pergunta por vez, com streaming e troca no fim (2026-11-30).

Fluxo da versão congelada v3.6 (`src/integracao/versao_congelada.json`, 2026-12-03), para uso em tempo real. É o da
v3.5 com a escolha da v3.6 (abaixo); sem o executor de ferramentas, o serviço é exatamente a v3.5:
  1. guardrail de entrada e busca nas 3 bases (`geracao.montar_pedido`, prompt v3); perguntas fora do escopo,
     institucionais ou de consulta individual recebem a resposta fixa, sem LLM;
  2. escolha de até 2 fontes (`duas_etapas.montar_escolha`, v3.5), sem streaming (a saída é um JSON);
  3. redação só com as fontes escolhidas, em streaming: o texto aparece enquanto é escrito;
  4. validador v3 no texto completo. Se aprovar, a resposta fica (com o aviso legal, se faltar);
  5. se bloquear: o texto mostrado é descartado e vem a segunda passada da v3.5 (busca complementar pela norma
     citada fora das fontes, mesmo modelo, no máximo 2 fontes), também em streaming e validada;
  6. se ainda bloquear, ou se o modelo principal falhar: descarta e tenta o modelo de fallback (Llama 3.1 8B) com o
     pedido da redação; só fica se passar no validador;
  7. se nada passar: RESPOSTA_SEGURA (procurar advogado, Defensoria ou sindicato), com as fontes encontradas.
Decisão da usuária (2026-11-30): o público vê o texto enquanto ele é escrito e, se for bloqueado, o vê ser retirado.

`Servico.responder(pergunta)` é um gerador de eventos (dicts):
  {'tipo': 'etapa', 'etapa': 'busca'|'escolha'|'redacao'|'revisao'|'fallback', 'mensagem': ...}
  {'tipo': 'texto', 'delta': ...}                      pedaço do texto em streaming
  {'tipo': 'descartar', 'mensagem': ...}               o texto mostrado até aqui deve sumir
  {'tipo': 'final', 'texto': ..., 'status': ..., 'fontes': [...], 'versao': ..., 'segundos': ...}
`status`: 'fixa', 'aprovada', 'revisada', 'fallback' ou 'resposta_segura'. O registro de cada pergunta (sem o texto da
pergunta nem da resposta) vai para a função `registrar`, se houver. Cada etapa com LLM registra também o uso do prompt
caching (`prompt_cache.py`): hash do prefixo fixo, tokens do prompt e tokens lidos do cache, quando o provedor informa.

Escolha da v3.6 (experimento de 2026-12-01, congelada em 2026-12-03, `ferramentas.py`): com `executor` (`busca_ferramenta.ExecutorFerramentas`) e um pedido
convertido por `ferramentas.converter_pedido`, a escolha pode chamar a ferramenta `buscar_fontes` para trazer uma
fonte que faltou na busca. O evento {'tipo': 'etapa', 'etapa': 'busca_extra'} aparece quando o modelo a chama. Se a
escolha com ferramenta falhar, o serviço volta à escolha da v3.5. Sem `executor`, o serviço é o da v3.5.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import time
from datetime import date

from . import duas_etapas as de
from . import ferramentas as fe
from . import prompt_cache as pc
from . import geracao as ger
from . import guardrails as g
from .complementar import fontes_validador, montar_revisao, normas_faltantes
from .context_window import ContextWindowExceeded, validar_janela_contexto
from .prompt_juridico import build_rag_prompt

VERSAO = 'v3.6'                    # versão congelada: com o executor de ferramentas
VERSAO_SEM_FERRAMENTAS = 'v3.5'    # sem o executor, o serviço é a v3.5
VERSAO_ESCOLHA = 'v3.5'            # escolha de base; a da v3.6 entra por `ferramentas.converter_pedido`

MENSAGENS = dict(
    busca='Buscando nas leis, nas decisões e nos precedentes do TST…',
    escolha='Escolhendo as fontes mais relevantes…',
    busca_extra='Buscando uma fonte que faltava…',
    redacao='Escrevendo a resposta…',
    revisao='Escrevendo uma nova versão só com as fontes encontradas…',
    fallback='Tentando com outro modelo…',
)
DESCARTE = ('O texto acima foi retirado porque não passou na conferência automática das citações '
            '(por exemplo, citou uma norma que não estava nas fontes).')
DESCARTE_TECNICO = 'O texto acima foi retirado porque a geração falhou.'


def converter_duas_etapas(pedido, data_atual, versao_escolha=VERSAO_ESCOLHA):
    """Pedido de uma etapa (`geracao.montar_pedido`, prompt v3) → pedido em duas etapas, como em
    `scripts/preparar_geracao_v3_4.py`. Levanta ContextWindowExceeded se a escolha ou a redação não couberem."""
    _, usuario = build_rag_prompt(pedido['pergunta_sanitizada'], pedido['fontes'], versao='v3', data_atual=data_atual)
    conteudo = pedido['mensagens'][1]['content']
    if not conteudo.startswith(usuario):
        raise RuntimeError('a mensagem do usuário do pedido v3 não é reproduzida')
    complemento = conteudo[len(usuario):]
    mensagens_escolha, formato = de.montar_escolha(pedido['pergunta_sanitizada'], pedido['fontes'], data_atual,
                                                   versao=versao_escolha)
    maiores = sorted(range(1, len(pedido['fontes']) + 1), key=lambda n: -len(pedido['fontes'][n - 1]['conteudo']))[:2]
    pior_redacao, _ = de.montar_redacao(pedido['pergunta_sanitizada'], pedido['fontes'], maiores, data_atual, complemento,
                                        'x' * 300)
    num_ctx = ger.OPCOES_GERACAO['num_ctx']
    validar_janela_contexto(mensagens_escolha, max_context_tokens=num_ctx, max_output_tokens=de.OPCOES_ESCOLHA['num_predict'])
    validar_janela_contexto(pior_redacao, max_context_tokens=num_ctx, max_output_tokens=ger.OPCOES_GERACAO['num_predict'])
    novo = {k: v for k, v in pedido.items() if k not in ('mensagens', 'janela_contexto', 'formato')}
    novo.update(modo='duas_etapas', versao_escolha=versao_escolha, escolha=dict(mensagens=mensagens_escolha, formato=formato),
                redacao=dict(complemento=complemento), acrescimo_sistema=de.acrescimo_sistema(), data_atual=data_atual,
                modelo=ger.MODELO_GERACAO, opcoes=dict(ger.OPCOES_GERACAO), versao_prompt='v3')
    return novo


def montar_pedido_servico(pergunta, recuperador, config, data_atual, versao_escolha=VERSAO_ESCOLHA):
    """Pedido em duas etapas de uma pergunta. Como na v3.3 (juris_011), se não couber na janela de contexto, sai um
    precedente de cada vez (3, 2, 1, 0)."""
    erro = None
    for n in range(config.entrega_por_fonte['precedentes'], -1, -1):
        cfg = dataclasses.replace(config, entrega_por_fonte={**config.entrega_por_fonte, 'precedentes': n})
        try:
            pedido = ger.montar_pedido('servico', pergunta, recuperador, cfg, versao_prompt='v3', data_atual=data_atual)
            return converter_duas_etapas(pedido, data_atual, versao_escolha) if pedido['precisa_llm'] else pedido
        except ContextWindowExceeded as e:
            erro = e
    raise erro


def pedido_redacao(pedido, escolhidas, nao_coberto):
    """Pedido efetivo da redação (só as fontes escolhidas), no formato que o validador e a segunda passada usam
    (como `scripts/importar_geracao_duas_etapas.py`)."""
    mensagens, selecionadas = de.montar_redacao(pedido['pergunta_sanitizada'], pedido['fontes'], escolhidas,
                                                pedido['data_atual'], pedido['redacao']['complemento'], nao_coberto)
    efetivo = {k: v for k, v in pedido.items() if k not in ('escolha', 'redacao', 'janela_contexto')}
    efetivo.update(fontes=selecionadas, mensagens=mensagens, escolhidas=escolhidas, nao_coberto=nao_coberto, formato=None,
                   pedido_sha256=ger._hash(pedido['modelo'], pedido['opcoes'], mensagens))
    return efetivo


def montar_pedido_ferramentas(pergunta, recuperador, config, data_atual):
    """Pedido da v3.6 (experimento): o da v3.5 e, se houver indício de falta (`busca_ferramenta.gatilho`), a escolha
    que pode chamar a ferramenta. Sem indício, o pedido é o da v3.5."""
    pedido = montar_pedido_servico(pergunta, recuperador, config, data_atual)
    if not pedido['precisa_llm']:
        return pedido
    from .busca_ferramenta import gatilho, pistas
    lista = pistas(pedido['fontes'], pedido['pergunta_sanitizada'])
    return fe.converter_pedido(pedido, lista) if gatilho(lista) else pedido


def _para_contagem(mensagens):
    """Mensagens com chamadas de ferramenta → só texto, para a estimativa de tokens."""
    return [dict(role=m['role'], content=(m.get('content') or '') +
                 (json.dumps(m['tool_calls'], ensure_ascii=False) if m.get('tool_calls') else '')) for m in mensagens]


def cabe_na_janela(pedido, mensagens, fontes):
    """A segunda chamada da escolha e a redação (no pior caso: as 2 maiores fontes) cabem na janela de contexto?"""
    num_ctx = pedido['opcoes'].get('num_ctx', ger.OPCOES_GERACAO['num_ctx'])
    ferramenta = dict(role='system', content=json.dumps(pedido['escolha'].get('ferramentas') or [], ensure_ascii=False))
    maiores = sorted(range(1, len(fontes) + 1), key=lambda n: -len(fontes[n - 1]['conteudo']))[:2]
    pior, _ = de.montar_redacao(pedido['pergunta_sanitizada'], fontes, maiores, pedido['data_atual'],
                                pedido['redacao']['complemento'], 'x' * 300)
    try:
        validar_janela_contexto(_para_contagem(mensagens) + [ferramenta], max_context_tokens=num_ctx,
                                max_output_tokens=de.OPCOES_ESCOLHA['num_predict'])
        validar_janela_contexto(pior, max_context_tokens=num_ctx, max_output_tokens=pedido['opcoes']['num_predict'])
    except ContextWindowExceeded:
        return False
    return True


def resumo_chamadas(chamadas, resultados):
    """Chamadas para o registro técnico, sem o texto da consulta (pode repetir dados da pergunta)."""
    saida = []
    for c, r in zip(chamadas, resultados):
        a = c['argumentos']
        saida.append(dict(nome=c['nome'], base=a.get('base'), com_referencia=bool(a.get('referencia')),
                          origem=r.get('origem'), fontes=[f['unidade'] for f in r.get('fontes') or []],
                          aviso=r.get('aviso')))
    return saida


def uso_prompt(mensagens, info):
    """Campos do registro sobre o prompt caching e o consumo: só hash e contagens, sem texto."""
    info = info or {}
    return dict(prefixo_sha256=pc.prefixo_sha256(mensagens), prompt_tokens=info.get('prompt_tokens'),
                tokens_cache=info.get('tokens_cache'), tokens_saida=info.get('tokens_saida'))


def tokens_das_etapas(etapas):
    """Tokens (entrada + saída) das etapas com uso registrado. As rodadas da ferramenta e a redação refeita por corte
    não guardam o uso, então o total fica abaixo do gasto real quando elas acontecem."""
    return sum((e.get('prompt_tokens') or 0) + (e.get('tokens_saida') or 0) for e in etapas)


# Códigos de nome masculino: "Art. 319 do CPC", "Art. 186 do Código Civil"; os demais (CLT, Constituição, Lei, LC) são
# femininos.
NOMES_MASCULINOS = {'CPC', 'Código Civil'}


def rotulo_fonte(f):
    """Nome da fonte para o público."""
    if f['fonte'] == 'legislacao':
        artigo, lei = f.get('artigo_ref'), de._nome_lei(f.get('caminho_relativo'))
        if artigo and lei:
            return f"{artigo} {'do' if lei in NOMES_MASCULINOS else 'da'} {lei}"
        return artigo or lei or 'Legislação'
    if f['fonte'] == 'precedentes':
        return f.get('nome_citacao') or 'Precedente do TST'
    partes = ['Decisão' + (f" do {f['tribunal']}" if f.get('tribunal') else '')]
    if f.get('processo'):
        partes.append(f"processo {f['processo']}")
    if f.get('data_julgamento'):
        partes.append(f"julgada em {f['data_julgamento']}")
    return ', '.join(partes)


def fontes_publicas(fontes):
    return [dict(numero=n, tipo=f['fonte'], rotulo=rotulo_fonte(f)) for n, f in enumerate(fontes, 1)]


def avaliar(pedido, texto, info):
    """(motivo, códigos, saída do validador). motivo: None (passa), 'tecnico' ou 'guardrail'."""
    registro = dict(resposta=texto, done_reason=(info or {}).get('done_reason'), pedido_sha256=pedido['pedido_sha256'])
    problemas = ger.validar_resposta(pedido, registro)
    if problemas:
        return 'tecnico', problemas, None
    saida = ger.revisar(pedido, texto)
    codigos = g.BLOQUEANTES_V3 | (g.BLOQUEANTES_NLI if ger.NLI['bloqueia'] else set())
    bloqueantes = sorted({a['codigo'] for a in saida.alertas if a['codigo'] in codigos})
    return ('guardrail' if bloqueantes else None), bloqueantes, saida


class Servico:
    """`principal` e `fallback`: clientes de `clientes_llm`. `montar(pergunta, data_atual)` devolve o pedido em duas
    etapas (padrão: `montar_pedido_servico` com o Recuperador). `busca_complementar`: `complementar.BuscaComplementar`
    (sem ela, não há segunda passada). `registrar(dict)`: grava o registro de cada pergunta."""

    def __init__(self, principal, montar, fallback=None, busca_complementar=None, registrar=None, hoje=None,
                 executor=None):
        self.principal, self.fallback, self.montar = principal, fallback, montar
        self.busca_complementar, self.registrar = busca_complementar, registrar
        self.hoje = hoje or (lambda: date.today().isoformat())
        self.executor = executor
        self.versao = VERSAO if executor is not None else VERSAO_SEM_FERRAMENTAS

    def _escolher_ferramentas(self, pedido, reg):
        """Escolha da v3.6 (gerador: emite a etapa busca_extra). Devolve (escolhidas, nao_coberto, modelo, fontes)."""
        p = fe.primeira_chamada(pedido, self.principal.chat_ferramentas)
        if not p['chamadas']:
            e = fe.escolha_sem_chamadas(pedido, p, self.principal.chat)
            reg['etapas'].append(dict(etapa='ferramenta', chamadas=[], escolha_refeita=e['refeita'], insistiu=p['insistiu']))
            return e['escolhidas'], e['nao_coberto'], self.principal.modelo, list(pedido['fontes'])
        yield dict(tipo='etapa', etapa='busca_extra', mensagem=MENSAGENS['busca_extra'])
        e = fe.continuar(pedido, p, self.principal.chat, self.executor,
                         cabe=lambda m, f: cabe_na_janela(pedido, m, f))
        reg['etapas'].append(dict(etapa='ferramenta', chamadas=resumo_chamadas(e['chamadas'], e['resultados']),
                                  insistiu=p['insistiu']))
        return e['escolhidas'], e['nao_coberto'], self.principal.modelo, e['fontes']

    # --- chamadas ao modelo ---
    def _escolher(self, pedido):
        """(escolhidas, nao_coberto, modelo, uso). Tenta o principal e, se falhar, o fallback; sem os dois, levanta o
        erro. `uso`: campos de `uso_prompt` da chamada que deu certo."""
        e = pedido['escolha']
        opcoes = {**pedido['opcoes'], **de.OPCOES_ESCOLHA}
        erro = None
        for cliente in [c for c in (self.principal, self.fallback) if c is not None]:
            try:
                texto, info = cliente.chat(e['mensagens'], opcoes, e['formato'])
                escolhidas, nao_coberto = de.interpretar_escolha(texto, len(pedido['fontes']))
                return escolhidas, nao_coberto, cliente.modelo, uso_prompt(e['mensagens'], info)
            except Exception as ex:          # rede, provedor fora do ar, resposta inválida
                erro = ex
        raise erro

    def _gerar(self, cliente, pedido, estado):
        """Gera em streaming. Emite eventos de texto e devolve (texto, info, erro). Uma resposta cortada no limite de
        tokens é descartada e refeita uma vez com o dobro do limite, como no kernel do Kaggle."""
        opcoes = dict(pedido['opcoes'])
        texto, info = '', {}
        for tentativa in range(2):
            partes = []
            try:
                info = yield from _com_eventos(cliente.chat_stream(pedido['mensagens'], opcoes), partes, estado)
            except Exception as ex:
                return ''.join(partes), {}, str(ex)[:300]
            texto = ''.join(partes)
            if (info or {}).get('done_reason') != 'length' or tentativa == 1:
                break
            opcoes = {**opcoes, 'num_predict': int(opcoes.get('num_predict', 1200)) * 2}
            yield from self._descartar(estado, DESCARTE_TECNICO)
        return texto, info, None

    @staticmethod
    def _descartar(estado, mensagem):
        if estado['mostrado']:
            estado['mostrado'] = False
            yield dict(tipo='descartar', mensagem=mensagem)

    # --- fluxo ---
    def responder(self, pergunta):
        inicio, hoje = time.monotonic(), self.hoje()
        reg = dict(versao=self.versao, data=hoje, pergunta_sha256=hashlib.sha256(pergunta.encode('utf-8')).hexdigest(), etapas=[])
        estado = dict(mostrado=False)

        def final(texto, status, fontes, modelo=None):
            reg.update(status=status, modelo=modelo, fontes=[f['unidade'] for f in fontes],
                       segundos=round(time.monotonic() - inicio, 1), tokens=tokens_das_etapas(reg['etapas']))
            if self.registrar:
                try:
                    self.registrar(reg)
                except Exception:
                    pass
            return dict(tipo='final', texto=texto, status=status, fontes=fontes_publicas(fontes), modelo=modelo,
                        versao=self.versao, segundos=reg['segundos'], tokens=reg['tokens'])

        yield dict(tipo='etapa', etapa='busca', mensagem=MENSAGENS['busca'])
        pedido = self.montar(pergunta, hoje)
        reg['acao'] = pedido['acao']
        if pedido.get('cache_semantico') is not None:       # só com o cache semântico ligado
            reg['cache_semantico'] = {k: pedido['cache_semantico'].get(k) for k in ('acerto', 'similaridade')}
        if not pedido['precisa_llm']:
            yield final(pedido['resposta_fixa'], 'fixa', [])
            return

        yield dict(tipo='etapa', etapa='escolha', mensagem=MENSAGENS['escolha'])
        fontes_escolha, escolhidas, uso_escolha = pedido['fontes'], None, {}
        if self.executor is not None and pedido['escolha'].get('ferramentas') and hasattr(self.principal, 'chat_ferramentas'):
            try:
                escolhidas, nao_coberto, modelo_escolha, fontes_escolha = yield from self._escolher_ferramentas(pedido, reg)
            except Exception as ex:           # volta à escolha da v3.5
                reg['etapas'].append(dict(etapa='ferramenta', erro=str(ex)[:300]))
                fontes_escolha, escolhidas = pedido['fontes'], None
        if escolhidas is None:
            try:
                escolhidas, nao_coberto, modelo_escolha, uso_escolha = self._escolher(
                    dict(pedido, escolha=pedido['escolha_origem']) if pedido.get('escolha_origem') else pedido)
            except Exception as ex:
                reg['etapas'].append(dict(etapa='escolha', erro=str(ex)[:300]))
                yield final(ger.RESPOSTA_SEGURA, 'resposta_segura', [])
                return
        reg['etapas'].append(dict(etapa='escolha', modelo=modelo_escolha, escolhidas=escolhidas, **uso_escolha))
        efetivo = pedido_redacao(dict(pedido, fontes=fontes_escolha), escolhidas, nao_coberto)

        # 1. redação com o modelo principal
        yield dict(tipo='etapa', etapa='redacao', mensagem=MENSAGENS['redacao'])
        texto, info, erro = yield from self._gerar(self.principal, efetivo, estado)
        motivo, codigos, saida = ('tecnico', [erro], None) if erro else avaliar(efetivo, texto, info)
        reg['etapas'].append(dict(etapa='redacao', modelo=self.principal.modelo, motivo=motivo, codigos=codigos,
                                  **uso_prompt(efetivo['mensagens'], info)))
        if ger.NLI['checagem'] is not None and saida is not None:      # no modo avisar, os alertas NLI só ficam no registro
            reg['etapas'][-1]['alertas_nli'] = sorted(a['codigo'] for a in saida.alertas if a['codigo'] in g.BLOQUEANTES_NLI)
        if motivo is None:
            yield final(saida.resposta_final, 'aprovada', efetivo['fontes'], self.principal.modelo)
            return

        # 2. segunda passada da v3.5 (só para bloqueio do validador, não para falha técnica)
        if motivo == 'guardrail' and self.busca_complementar is not None:
            yield from self._descartar(estado, DESCARTE)
            yield dict(tipo='etapa', etapa='revisao', mensagem=MENSAGENS['revisao'])
            try:
                faltam = normas_faltantes(texto, fontes_validador(efetivo['fontes']))
                encontradas = self.busca_complementar.buscar(efetivo['pergunta_sanitizada'], faltam,
                                                             ja_entregues={f['unidade'] for f in efetivo['fontes']})
                revisao = montar_revisao(efetivo, texto, saida, encontradas)
                revisao['formato'] = None
            except Exception as ex:
                revisao, erro_rev = None, str(ex)[:300]
            if revisao is not None:
                texto_r, info_r, erro_r = yield from self._gerar(self.principal, revisao, estado)
                motivo_r, codigos_r, saida_r = ('tecnico', [erro_r], None) if erro_r else avaliar(revisao, texto_r, info_r)
                reg['etapas'].append(dict(etapa='revisao', modelo=self.principal.modelo, motivo=motivo_r, codigos=codigos_r,
                                          fontes_novas=revisao.get('fontes_complementares'),
                                          **uso_prompt(revisao['mensagens'], info_r)))
                if motivo_r is None:
                    yield final(saida_r.resposta_final, 'revisada', revisao['fontes'], self.principal.modelo)
                    return
            else:
                reg['etapas'].append(dict(etapa='revisao', erro=erro_rev))

        # 3. modelo de fallback, com o pedido da redação
        if self.fallback is not None:
            yield from self._descartar(estado, DESCARTE if motivo == 'guardrail' else DESCARTE_TECNICO)
            yield dict(tipo='etapa', etapa='fallback', mensagem=MENSAGENS['fallback'])
            pedido_b = ger.pedido_fallback(efetivo)
            pedido_b.update(modelo=self.fallback.modelo, formato=None)
            texto_b, info_b, erro_b = yield from self._gerar(self.fallback, pedido_b, estado)
            motivo_b, codigos_b, saida_b = ('tecnico', [erro_b], None) if erro_b else avaliar(pedido_b, texto_b, info_b)
            reg['etapas'].append(dict(etapa='fallback', modelo=self.fallback.modelo, motivo=motivo_b, codigos=codigos_b,
                                      **uso_prompt(pedido_b['mensagens'], info_b)))
            if motivo_b is None:
                yield final(saida_b.resposta_final, 'fallback', efetivo['fontes'], self.fallback.modelo)
                return

        # 4. nada passou
        yield from self._descartar(estado, DESCARTE)
        yield final(ger.RESPOSTA_SEGURA, 'resposta_segura', efetivo['fontes'])


def _com_eventos(stream, partes, estado):
    """Repassa os pedaços de um `chat_stream` como eventos de texto e devolve o `info` do gerador."""
    while True:
        try:
            pedaco = next(stream)
        except StopIteration as fim:
            return fim.value
        partes.append(pedaco)
        estado['mostrado'] = True
        yield dict(tipo='texto', delta=pedaco)
