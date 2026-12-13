"""Serviço do motor de agentes, com a mesma interface do `Servico` da v3.6 (`src/integracao/servico.py`).

`responder(pergunta)` gera os mesmos eventos que a página já entende: `etapa` enquanto os agentes trabalham e um
`final` com o texto (frases com [Fonte N]), o status, as fontes para o público, o modelo e a versão. O texto final
passa ainda uma vez pelo validador v3 inteiro, como na v3.6; se não passar, vai a resposta segura.

O registro técnico não guarda a pergunta nem as frases: só o hash da pergunta, a ação da Triagem, as fontes, o
caminho entre os agentes (quem chamou quem, quanto tempo levou) e os motivos das reprovações.
"""
from __future__ import annotations

import hashlib
import queue
import re
import threading
import time
from collections.abc import Callable
from datetime import date

from src.agentes.analise import AgenteAnalise
from src.agentes.comunicacao import AgenteComunicacao
from src.agentes.contratos import EstadoTarefa
from src.agentes.llm import LLMEstruturada
from src.agentes.orquestrador import Orquestrador
from src.agentes.pesquisa import AgentePesquisa, BuscadorRecuperador
from src.agentes.reforco import Reforco
from src.agentes.triagem import AgenteTriagem
from src.agentes.validacao import AgenteValidacao, com_fonte
from src.integracao import guardrails as g
from src.integracao import metricas as mt
from src.integracao import rastreio
from src.integracao.complementar import fontes_validador
from src.integracao.geracao import RESPOSTA_SEGURA, fonte_para_prompt
from src.integracao.servico import MENSAGENS, fontes_publicas, rotulo_fonte
from src.integracao import duas_etapas as de

VERSAO = 'agentes-v1'
ETAPAS = dict(
    pesquisa=('busca', MENSAGENS['busca']),
    analise=('redacao', 'Escrevendo a explicação, cada frase com a sua fonte…'),
    comunicacao=('comunicacao', 'Deixando a linguagem mais simples…'),
    validacao=('validacao', 'Conferindo cada frase nas fontes…'),
)
REESCRITA = ('revisao', 'Reescrevendo as frases que não passaram na conferência…')
NOVA_BUSCA = ('busca_extra', 'Buscando de novo, com outras palavras…')


def montar_texto(estado: EstadoTarefa, unidade_de: Callable[[str], dict]) -> tuple[str, list[dict]]:
    """(texto com [Fonte N] por frase e os avisos, fontes citadas na ordem dos números)."""
    numeros: dict[str, int] = {}
    partes = []
    for f in sorted(estado.resposta.frases, key=lambda f: f.ordem):
        numeros.setdefault(f.trecho_id, len(numeros) + 1)
        partes.append(com_fonte(f.texto, numeros[f.trecho_id]))
    avisos = [a for a in estado.resposta.avisos if a != g.AVISO_LEGAL]
    texto = ' '.join(partes) + ''.join(f'\n\n{a}' for a in avisos)
    return texto, [fonte_para_prompt(unidade_de(t)) for t in numeros]


MAX_TRECHO = 1500
PUBLICOS = ('leigo', 'advogado')
SITUACAO_LEI = {'in_force': 'vigente', 'revoked': 'revogado', 'repealed': 'revogado',
                'partially_revoked': 'parcialmente revogado'}
TITULO_MD = re.compile(r'^#+\s*', re.MULTILINE)                       # '##### Art. 477.' → 'Art. 477.'
CABECALHO_INTERNO = re.compile(r'^\[[^\]\n]*\]\s*\n')          # [caminho/do/arquivo.md | Título > Capítulo > Art.]
# Links na resposta gerada (2026-12-12): só de site oficial do governo, da Justiça, do Legislativo, do Ministério
# Público e da Defensoria. Outro endereço (por exemplo, posto por uma instrução escondida num trecho) sai do texto.
# A página já mostra a resposta como texto (nada fica clicável); isto impede até o endereço escrito.
DOMINIOS_OFICIAIS = ('gov.br', 'jus.br', 'leg.br', 'mp.br', 'def.br')
ENDERECO = re.compile(
    r'(?:https?://|www\.)[^\s<>"\')\]]+'
    r'|\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:com|net|org|info|biz|xyz|app|site|online|io|co|me|top|link|'
    r'click|br|ly|gl|to|tk|ml|ga|cf|gq|ai|dev|shop|store|live|cc|tv|us|pt|ws|su|ru|cn|vip|club|win|bet)(?:\.br)?\b(?:/[^\s<>"\')\]]*)?', re.IGNORECASE)
LINK_REMOVIDO = '[endereço removido]'


def _oficial(endereco: str) -> bool:
    host = re.sub(r'^(?:https?://)?', '', endereco.lower()).split('/')[0].split(':')[0].rstrip('.,;')
    return any(host == d or host.endswith('.' + d) for d in DOMINIOS_OFICIAIS)


def sem_links(texto: str) -> tuple[str, int]:
    """(texto, quantos endereços saíram). Mantém os de sites oficiais."""
    removidos = 0

    def trocar(m):
        nonlocal removidos
        bruto = m.group(0)
        fim = len(bruto) - len(bruto.rstrip('.,;:!?'))           # pontuação final fica no texto
        endereco, pontuacao = bruto[:len(bruto) - fim], bruto[len(bruto) - fim:]
        if _oficial(endereco):
            return bruto
        removidos += 1
        return LINK_REMOVIDO + pontuacao
    return ENDERECO.sub(trocar, texto), removidos


# O aviso da página fala com o leigo ("não substitui a orientação de um advogado"); para o advogado, outro.
AVISO_ADVOGADO = ('Conteúdo de apoio à pesquisa jurídica, gerado a partir das fontes indicadas: confira cada uma '
                  'antes de usar em peça ou parecer.')


def fontes_estruturadas(fontes: list[dict]) -> list[dict]:
    """Fontes para a API dos escritórios: rótulo, campos da norma ou da decisão e o trecho usado, com os dados
    pessoais mascarados (o número do processo da própria decisão fica)."""
    saida = []
    for n, f in enumerate(fontes, 1):
        item = dict(numero=n, tipo=f['fonte'], rotulo=rotulo_fonte(f))
        if f['fonte'] == 'legislacao':
            situacao = f.get('status_declarado')
            item.update(artigo=f.get('artigo_ref'), lei=de._nome_lei(f.get('caminho_relativo')),
                        situacao=SITUACAO_LEI.get(situacao, situacao))
        elif f['fonte'] == 'precedentes':
            item.update(nome=f.get('nome_citacao'), especie=f.get('tipo_precedente'), situacao=f.get('situacao'),
                        alerta_vigencia=f.get('alerta_vigencia'))
        else:
            item.update(tribunal=f.get('tribunal'), processo=f.get('processo'), orgao_julgador=f.get('orgao_julgador'),
                        data_julgamento=f.get('data_julgamento'))
        trecho = CABECALHO_INTERNO.sub('', (f.get('conteudo') or '').lstrip())
        trecho = TITULO_MD.sub('', trecho).strip()[:MAX_TRECHO]
        if f['fonte'] == 'jurisprudencia':     # lei e súmula não têm dados pessoais (e o número de um decreto
            trecho = g.mascarar(trecho, [f.get('processo')])[0]   # viraria [TELEFONE])
        item['trecho'] = trecho
        saida.append({k: v for k, v in item.items() if v is not None})
    return saida


def resumo_rastro(estado: EstadoTarefa) -> list[dict]:
    """Caminho entre os agentes, sem texto da pergunta nem das frases."""
    saida = []
    for m in estado.rastro.mensagens:
        if m.tipo == 'pedido':
            continue
        item = dict(de=m.de, para=m.para, tipo=m.tipo, ms=m.ms)
        if m.de == 'pesquisa' and m.dados.get('reforco'):
            item['reforco'] = m.dados['reforco']          # só a norma e se achou, sem texto
        if m.de == 'validacao':
            item['reprovadas'] = {j['ordem']: (j['motivo'] or '')[:160] for j in m.dados.get('julgamento', [])
                                  if not j['aprovada']}
        if m.de in ('analise', 'comunicacao', 'pesquisa') and m.dados.get('llm'):
            item['llm'] = {k: m.dados['llm'].get(k) for k in ('modelo', 'tentativas', 'falhas_esquema', 'segundos',
                                                              'prompt_tokens', 'tokens_saida', 'espera_429', 'transbordo',
                                                              'erro_principal')
                           if m.dados['llm'].get(k) is not None}
        saida.append(item)
    return saida


def tokens_do_rastro(rastro: list[dict]) -> int:
    """Tokens de entrada + saída de todas as chamadas à LLM, como o provedor informou (0 se não informou)."""
    return sum((m['llm'].get('prompt_tokens') or 0) + (m['llm'].get('tokens_saida') or 0) for m in rastro if m.get('llm'))


class ServicoAgentes:
    """`principal` e `fallback`: clientes de `clientes_llm`. `recuperador`: o `Recuperador` (ou com o cache
    semântico) e a `config` da busca. `trava`: a mesma trava da busca do serviço (uma busca por vez)."""

    def __init__(self, principal, recuperador, config, fallback=None, trava: threading.Lock | None = None,
                 registrar: Callable[[dict], None] | None = None, persona: str = 'leigo', expandir: bool = True,
                 nli=None, nli_bloqueia: bool = False, hoje: Callable[[], str] | None = None, reforco: bool = True):
        self.principal, self.fallback = principal, fallback
        self.recuperador, self.config, self.trava = recuperador, config, trava
        self.registrar, self.persona, self.expandir = registrar, persona, expandir
        self.nli, self.nli_bloqueia = nli, nli_bloqueia
        self.reforco = Reforco(recuperador, config, trava) if reforco else None
        self.hoje = hoje or (lambda: date.today().isoformat())
        self.versao = VERSAO
        self.modelo = principal.modelo

    def montar(self, ao_chamar=None) -> tuple[Orquestrador, BuscadorRecuperador]:
        """Agentes novos a cada pergunta (o estado da LLM e das buscas é de uma pergunta só); o Recuperador e os
        modelos de busca são compartilhados."""
        llm = LLMEstruturada(self.principal, self.fallback)
        busca = BuscadorRecuperador(self.recuperador, self.config, self.trava)
        validacao = AgenteValidacao(busca.unidades.__getitem__, nli=self.nli, nli_bloqueia=self.nli_bloqueia,
                                    versoes_extra=dict(busca=busca.versao))
        orq = Orquestrador(AgenteTriagem(), AgentePesquisa(busca, llm=llm, expandir=self.expandir, reforco=self.reforco),
                           AgenteAnalise(llm), AgenteComunicacao(llm), validacao, ao_chamar=ao_chamar)
        return orq, busca

    def responder(self, pergunta: str, publico: str | None = None):
        """`publico`: 'leigo' ou 'advogado' neste pedido (API dos escritórios); sem ele, o do serviço."""
        persona = publico or self.persona
        if persona not in PUBLICOS:
            raise ValueError(f'público desconhecido: {persona!r}')
        inicio = time.monotonic()
        reg = dict(versao=self.versao, data=self.hoje(), motor='agentes', publico=persona,
                   pergunta_sha256=hashlib.sha256(pergunta.encode('utf-8')).hexdigest())
        eventos: queue.Queue = queue.Queue()
        vistos: set[str] = set()

        def ao_chamar(nome, estado):
            if nome not in ETAPAS:
                return
            etapa, mensagem = ETAPAS[nome]
            if nome in vistos and nome == 'analise':
                etapa, mensagem = REESCRITA
            elif nome in vistos and nome == 'pesquisa':
                etapa, mensagem = NOVA_BUSCA
            vistos.add(nome)
            eventos.put(dict(tipo='etapa', etapa=etapa, mensagem=mensagem))

        orq, busca = self.montar(ao_chamar)
        resultado: dict = {}
        # O span da pergunta: filho do 'gateway' (o contexto de quem chamou) e pai dos agentes, que rodam noutra
        # thread. Não vira o span "atual" aqui, porque um gerador pode continuar noutra thread do servidor.
        pedido = rastreio.tracer().start_span('pedidos.agentes', context=rastreio.contexto_atual(),
                                              attributes=dict(publico=persona, versao=self.versao))
        if (trace_id := rastreio.id_do_trace(pedido)):
            reg['trace_id'] = trace_id                  # liga a linha do registro (log) ao trace no Jaeger

        def rodar():
            try:
                with rastreio.no_contexto(rastreio.contexto_com(pedido)):
                    resultado['estado'] = orq.responder(pergunta, persona=persona)
            except Exception as ex:  # rede, crédito da API, saída fora do contrato nos dois modelos
                resultado['erro'] = f'{type(ex).__name__}: {str(ex)[:300]}'
            finally:
                eventos.put(None)

        threading.Thread(target=rodar, daemon=True).start()
        try:
            while (ev := eventos.get()) is not None:
                yield ev
            final = self._final(reg, resultado, busca, inicio, persona)
            pedido.set_attribute('status', final['status'])
            if final.get('tokens'):
                pedido.set_attribute('tokens', final['tokens'])
            if reg.get('erro'):
                pedido.set_status(rastreio.trace.Status(rastreio.trace.StatusCode.ERROR, reg['erro'][:120]))
            yield final
        finally:
            pedido.end()

    def _final(self, reg: dict, resultado: dict, busca: BuscadorRecuperador, inicio: float,
               persona: str = 'leigo') -> dict:
        estado: EstadoTarefa | None = resultado.get('estado')
        modelo = None
        if estado is None:
            reg['erro'] = resultado.get('erro')
            texto, status, fontes = RESPOSTA_SEGURA, 'resposta_segura', []
        else:
            # Risco imediato (ideação suicida, violência) é dado de saúde: no registro vira só "caso_sensivel", e o
            # tipo do caso vai apenas para a contagem das métricas (docs/lgpd.md, "Registros e casos sensíveis").
            acao = 'caso_sensivel' if estado.triagem.acao == 'risco_imediato' else estado.triagem.acao
            reg.update(acao=acao, rastro=resumo_rastro(estado), novas_buscas=estado.novas_buscas,
                       reescritas=estado.reescritas)
            todas = [fonte_para_prompt(busca.unidades[t.id]) for t in estado.evidencias.trechos] if estado.evidencias else []
            if not estado.triagem.segue_para_busca:
                texto, status, fontes = estado.triagem.resposta_fixa, 'fixa', []
            elif not estado.resposta.frases:
                texto, status, fontes = RESPOSTA_SEGURA, 'resposta_segura', todas
            else:
                modelo = estado.explicacao.modelo_llm
                texto, fontes = montar_texto(estado, busca.unidades.__getitem__)
                saida = g.verificar_saida(texto, fontes_validador(fontes), versao='v3')
                if saida.aprovada:
                    texto, removidos = sem_links(saida.resposta_final)
                    status = 'aprovada'
                    if removidos:
                        reg['links_removidos'] = removidos          # só a contagem, sem o endereço
                else:  # as frases passaram uma a uma, mas o conjunto não (não deveria acontecer)
                    reg['bloqueio_final'] = sorted({a['codigo'] for a in saida.alertas if a['codigo'] in g.BLOQUEANTES_V3})
                    texto, status, fontes = RESPOSTA_SEGURA, 'resposta_segura', todas
        if persona == 'advogado' and status in ('aprovada', 'resposta_segura') and g.AVISO_LEGAL in texto:
            texto = texto.replace(g.AVISO_LEGAL, AVISO_ADVOGADO)
        if estado is not None and estado.triagem.casos_sensiveis:
            mt.contar_casos_sensiveis(estado.triagem.casos_sensiveis)        # contagem somada, fora do registro
            if estado.triagem.encaminhamento:
                texto = f'{texto}\n\n{estado.triagem.encaminhamento}'
        reg.update(status=status, modelo=modelo, fontes=[f['unidade'] for f in fontes],
                   segundos=round(time.monotonic() - inicio, 1), tokens=tokens_do_rastro(reg.get('rastro') or []))
        if self.registrar:
            try:
                self.registrar(reg)
            except Exception:
                pass
        # `tokens`: para o orçamento por pessoa da API, que o tira do evento antes de mandar à página.
        # `avaliar`: o balão "ajudou?" não aparece depois de uma resposta de risco imediato (CVV, 190).
        # `fontes_detalhe`: só para a API dos escritórios (/v1/perguntar); a rota da página o tira.
        avaliar = estado is None or estado.triagem.acao != 'risco_imediato'
        return dict(tipo='final', texto=texto, status=status, fontes=fontes_publicas(fontes), modelo=modelo,
                    versao=self.versao, segundos=reg['segundos'], tokens=reg['tokens'], avaliar=avaliar,
                    fontes_detalhe=fontes_estruturadas(fontes))
