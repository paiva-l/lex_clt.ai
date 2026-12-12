"""Métricas do serviço para o Prometheus (2026-12-12; docs/observabilidade.md).

Cardinalidade: só rótulos de conjunto pequeno e fechado (rota do FastAPI, código HTTP, motor, status, público, etapa,
modelo, evento, voto). Nada que cresça com o uso: sem IP, sem id de chave, sem hash de pergunta, sem caminho bruto
(um robô varrendo URLs criaria uma série por URL). O detalhe de cada pedido fica nos registros JSONL (logs, no Loki)
e nos traces (Jaeger), ligados pelo `trace_id`.

As métricas de resposta, etapa e LLM saem do mesmo registro técnico que já é gravado (`observar_registro`), então
o painel e o registro contam a mesma coisa.
"""
from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest
from prometheus_client.exposition import CONTENT_TYPE_LATEST

REGISTRO = CollectorRegistry(auto_describe=True)

# Respostas da Lexo.AI levam de 20 a 60 s (busca + 2 chamadas ao modelo); o SLO de latência é 60 s.
FAIXAS_RESPOSTA = (1, 2.5, 5, 10, 15, 20, 30, 45, 60, 90, 120, 180, 300)
FAIXAS_HTTP = (0.01, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30, 60, 120)
FAIXAS_ETAPA = (0.05, 0.1, 0.5, 1, 2, 5, 10, 20, 30, 60, 120)

ROTAS = ('/', '/classico', '/privacidade', '/saude', '/metrics', '/api/perguntar', '/v1/perguntar', '/api/avaliacao',
         '/api/consultar_processo', '/api/documento', '/api/documento/{tarefa}')
ETAPAS = ('triagem', 'pesquisa', 'analise', 'comunicacao', 'validacao')
STATUS = ('aprovada', 'resposta_segura', 'fixa', 'revisada', 'fallback', 'erro')

REQUISICOES = Counter('lexia_requisicoes_total', 'Pedidos HTTP por rota e código.', ['rota', 'codigo'],
                      registry=REGISTRO)
DURACAO_HTTP = Histogram('lexia_requisicao_segundos', 'Tempo até os cabeçalhos da resposta HTTP.', ['rota'],
                         buckets=FAIXAS_HTTP, registry=REGISTRO)
RESPOSTAS = Counter('lexia_respostas_total', 'Respostas a perguntas por motor, status e público.',
                    ['motor', 'status', 'publico'], registry=REGISTRO)
DURACAO_RESPOSTA = Histogram('lexia_resposta_segundos', 'Tempo da pergunta até a resposta final (o que a pessoa '
                             'espera).', ['motor'], buckets=FAIXAS_RESPOSTA, registry=REGISTRO)
DURACAO_ETAPA = Histogram('lexia_etapa_segundos', 'Tempo de cada agente do motor.', ['etapa'], buckets=FAIXAS_ETAPA,
                          registry=REGISTRO)
LLM_CHAMADAS = Counter('lexia_llm_chamadas_total', 'Chamadas ao modelo por resultado: ok, transbordo (o principal '
                       'estava no limite e a reserva respondeu) ou fallback (o principal falhou).',
                       ['modelo', 'resultado'], registry=REGISTRO)
LLM_TOKENS = Counter('lexia_llm_tokens_total', 'Tokens do modelo (entrada e saída).', ['modelo', 'tipo'],
                     registry=REGISTRO)
LLM_ESPERA = Counter('lexia_llm_espera_429_segundos_total', 'Segundos esperando o limite por minuto do provedor.',
                     ['modelo'], registry=REGISTRO)
RECUSAS = Counter('lexia_recusas_total', 'Recusas e sinais do registro de abuso, por evento.', ['evento'],
                  registry=REGISTRO)
AVALIACOES = Counter('lexia_avaliacoes_total', 'Votos do balão "ajudou?".', ['voto'], registry=REGISTRO)
DADOS_SENSIVEIS = Counter('lexia_dados_sensiveis_total', 'Perguntas com dado sensível retirado (LGPD, art. 5º, II), '
                          'por categoria fixa de dados_sensiveis.CATEGORIAS; nunca o termo.', ['categoria'],
                          registry=REGISTRO)
CASOS = ('suicidio', 'violencia', 'trabalho_escravo', 'trabalho_infantil', 'assedio_sexual', 'acidente')
CASOS_SENSIVEIS = Counter('lexia_casos_sensiveis_total', 'Casos sensíveis reconhecidos pela Triagem (risco imediato e '
                          'casos graves). Só esta contagem: o registro técnico não guarda o tipo do caso (LGPD, art. '
                          '11: dado de saúde não cabe no legítimo interesse dos registros).', ['caso'], registry=REGISTRO)
APROVACOES = Counter('lexia_aprovacoes_total', 'Aprovações dos Termos e da Política: dadas, revogadas e pedidos '
                     'recusados por falta delas (428).', ['tipo', 'acao'], registry=REGISTRO)
EM_ANDAMENTO = Gauge('lexia_perguntas_em_andamento', 'Perguntas sendo respondidas agora.', registry=REGISTRO)
INFO = Gauge('lexia_info', 'Versão em produção (valor 1).', ['versao', 'motor'], registry=REGISTRO)


def rota_de(request) -> str:
    """Modelo da rota do FastAPI (`/api/documento/{tarefa}`), nunca o caminho bruto; fora da lista, 'outra'."""
    rota = request.scope.get('route')
    caminho = getattr(rota, 'path', None)
    return caminho if caminho in ROTAS else 'outra'


def _rotulo(valor, permitidos, padrao='outro'):
    return valor if valor in permitidos else padrao


def observar_registro(reg: dict):
    """Métricas de uma pergunta a partir da linha do registro técnico (sem texto)."""
    motor = 'agentes' if reg.get('motor') == 'agentes' else 'v36'
    status = 'erro' if reg.get('erro') else _rotulo(reg.get('status'), STATUS)
    publico = _rotulo(reg.get('publico') or 'leigo', ('leigo', 'advogado'))
    RESPOSTAS.labels(motor, status, publico).inc()
    if reg.get('segundos') is not None and status != 'fixa':
        DURACAO_RESPOSTA.labels(motor).observe(float(reg['segundos']))
    for m in reg.get('rastro') or []:
        if m.get('de') in ETAPAS and m.get('ms') is not None:
            DURACAO_ETAPA.labels(m['de']).observe(m['ms'] / 1000)
        llm = m.get('llm')
        if not llm:
            continue
        modelo = str(llm.get('modelo') or '?')[:60]
        resultado = 'transbordo' if llm.get('transbordo') else ('fallback' if llm.get('erro_principal') else 'ok')
        LLM_CHAMADAS.labels(modelo, resultado).inc()
        if llm.get('prompt_tokens'):
            LLM_TOKENS.labels(modelo, 'entrada').inc(llm['prompt_tokens'])
        if llm.get('tokens_saida'):
            LLM_TOKENS.labels(modelo, 'saida').inc(llm['tokens_saida'])
        if llm.get('espera_429'):
            LLM_ESPERA.labels(modelo).inc(llm['espera_429'])


def contar_casos_sensiveis(casos):
    for c in casos or []:
        CASOS_SENSIVEIS.labels(c if c in CASOS else 'outro').inc()


def observar_abuso(reg: dict):
    if reg.get('evento'):
        RECUSAS.labels(str(reg['evento'])[:40]).inc()


def observar_avaliacao(reg: dict):
    AVALIACOES.labels(_rotulo(reg.get('voto'), ('sim', 'nao'))).inc()


def com_metricas(observar, registrar=None):
    """Registrador que alimenta as métricas e depois grava (ou só alimenta, sem `registrar`)."""
    def gravar(reg):
        try:
            observar(reg)
        except Exception:
            pass
        if registrar:
            registrar(reg)
    return gravar


def exportar() -> tuple[bytes, str]:
    return generate_latest(REGISTRO), CONTENT_TYPE_LATEST
