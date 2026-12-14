"""Sobe o serviço web do LexIA (v3.5) — 2026-11-30. Ver docs/servico_producao.md.

Configuração por variáveis de ambiente (nenhuma chave fica no código nem no Git):
  LEXIA_LLM                 'ollama' (padrão, teste local) ou 'openai' (API compatível com a da OpenAI)
  LEXIA_LLM_URL             padrão: http://127.0.0.1:11434 (ollama) ou https://openrouter.ai/api/v1 (openai)
  LEXIA_LLM_CHAVE           chave da API (só com 'openai')
  LEXIA_MODELO              modelo principal; padrão: o da v3.5 (qwen3:8b-q8_0) no Ollama, qwen/qwen3-8b na API
  LEXIA_MODELO_FALLBACK     modelo de fallback; padrão: llama3.1:8b no Ollama, meta-llama/llama-3.1-8b-instruct na API;
                            'nenhum' desliga o fallback
  LEXIA_CORPO_EXTRA         JSON acrescentado a cada pedido da API (campos próprios do provedor)
  LEXIA_CORPO_EXTRA_FALLBACK  JSON dos pedidos ao modelo de fallback; padrão: o LEXIA_CORPO_EXTRA sem 'reasoning'
                            (campo só do Qwen3, que fazia o OpenRouter responder 404 ao Llama)
  LEXIA_TRANSBORDO_ESPERA   transbordo (2026-12-11): com o principal no limite por minuto (429), espera no máximo
                            estes segundos e, acima disso, manda o pedido na hora ao modelo de fallback, que no Groq
                            tem cota própria; sem a variável, o principal espera até 60 s (comportamento antigo)
  LEXIA_LLM_TIMEOUT         segundos de espera por cada pedido à API (padrão 60; o Groq responde em poucos segundos).
                            Com o provedor travado, 3 falhas seguidas abrem o disjuntor: 60 s sem chamá-lo, indo
                            direto ao fallback (src/integracao/clientes_llm.py, `Disjuntor`)
  LEXIA_PROMPT_CACHE        prompt caching na API (src/integracao/prompt_cache.py): 'implicito' (padrão; cache
                            automático do provedor), 'chave' (manda prompt_cache_key) ou 'marcado' (cache_control
                            nas mensagens de sistema)
  LEXIA_OLLAMA_KEEP_ALIVE   tempo que o Ollama mantém o modelo e o cache do prefixo carregados (padrão '30m';
                            '-1' = sempre). Para o cache da escolha e da redação não se apagarem, rode o Ollama com
                            OLLAMA_NUM_PARALLEL >= 2
  LEXIA_DATABASE_URL        conexão do pgvector; padrão: o arquivo .env.pgvector.local
  LEXIA_LIMITE_POR_HORA     perguntas por IP por hora (padrão 20)
  LEXIA_TOKENS_POR_HORA     tokens da LLM (entrada + saída) por IP por hora (padrão 30000; 0 desliga)
  LEXIA_REGISTRO_AVALIACOES registro das avaliações "ajudou?" (padrão logs/avaliacoes.jsonl)
  LEXIA_SMTP_HOST, LEXIA_SMTP_PORTA, LEXIA_SMTP_USUARIO, LEXIA_SMTP_SENHA
                            SMTP para mandar cada avaliação por e-mail (Gmail: smtp.gmail.com, 587, senha de app);
                            sem usuário e senha, as avaliações ficam só no registro
  LEXIA_GMAIL_CLIENT_ID, LEXIA_GMAIL_CLIENT_SECRET, LEXIA_GMAIL_REFRESH_TOKEN
                            em vez do SMTP, manda (e poda) pela API HTTPS do Gmail, da conta LEXIA_SMTP_USUARIO
                            (src/integracao/gmail_api.py; autorizar uma vez com scripts/autorizar_gmail.py)
  LEXIA_AVALIACAO_EMAIL     destino (padrão digital.forensics.tracing@gmail.com); LEXIA_AVALIACAO_MAX_DIA (200)
  LEXIA_MAX_SIMULTANEAS     perguntas respondidas ao mesmo tempo (padrão 4)
  LEXIA_MAX_POR_PESSOA      dessas, quantas a mesma pessoa (IP) pode ocupar (padrão 2; 0 desliga)
  LEXIA_CHAVES_API          arquivo das chaves dos escritórios (padrão .env.chaves_api.json, criado por
                            scripts/chaves_api.py); com ele, liga POST /v1/perguntar (docs/api_advogados.md)
  LEXIA_REGISTRO_API        uso da API dos escritórios (padrão logs/api_uso.jsonl): id da chave, status, tokens
  LEXIA_DADOS_URL           banco das aprovações, das contas e das conversas guardadas (padrão: o mesmo da busca,
                            LEXIA_DATABASE_URL). Separado, a cópia do banco da busca não leva dado pessoal
  LEXIA_DADOS_HTTP          1: fala com esse banco pela API HTTPS do Neon (porta 443; src/integracao/neon_http.py), para
                            onde a porta 5432 não sai (Spaces grátis do Hugging Face)
  LEXIA_APROVACOES          onde guardar a aprovação dos Termos e da Política (docs/lgpd.md): postgres (padrão, tabela
                            lexia_aprovacoes no mesmo banco), memoria (some ao reiniciar; só para testar) ou 0 (não pede)
  LEXIA_CONTAS              contas da página (cadastro, código por e-mail, entrada, redefinição de senha;
                            src/integracao/contas.py): postgres (tabelas lexia_contas* no mesmo banco), memoria (some
                            ao reiniciar) ou 0 (padrão: desligado; o botão "Entrar" some). Precisa do SMTP acima, que
                            manda os códigos e os links. Antes de ir ao público, a Política de Privacidade precisa
                            contar os dados da conta
  LEXIA_URL_PUBLICA         endereço do site no link de redefinição de senha (padrão http://127.0.0.1:<porta>); nunca
                            vem do cabeçalho Host do pedido. Começando com https://, as contas exigem HTTPS
  LEXIA_EXIGIR_HTTPS        1: as rotas das contas recusam pedido sem TLS (menos em 127.0.0.1/localhost), o cookie
                            vai sempre com Secure e as respostas em HTTPS levam Strict-Transport-Security
  LEXIA_CHAVE_CONTAS        chave AES-256 (64 hex) que cifra o segredo da verificação em duas etapas no banco; sem ela,
                            a 2FA fica indisponível. Guardar fora do repositório (.env.servico.local)
  LEXIA_ISCA_CHAVE          chave-isca (honeytoken, src/integracao/armadilhas.py): aparece só no /.env falso; quem a usa
                            recebe 401 e o contato recebe um alerta por e-mail. Guardar fora do repositório
  LEXIA_CONVITES_API        convites de uso único para /contratar (padrão .env.convites_api.json; scripts/chaves_api.py
                            convidar)
  LEXIA_PODAR_EMAILS        1: uma vez por dia, manda para a lixeira do Gmail os e-mails "[Lexo.AI]" (avaliações e
                            alertas) com mais de LEXIA_RETENCAO_DIAS (scripts/podar_emails.py). Padrão 0
  LEXIA_GUARDA_APROVACOES_ANOS  anos de guarda das aprovações, chaves e convites depois de deixarem de valer (5)
  LEXIA_METRICAS_TOKEN      liga GET /metrics para o Prometheus, com este token (docs/observabilidade.md)
  LEXIA_OTLP_URL            manda os traces por OTLP/HTTP (ex.: http://127.0.0.1:4318, o Jaeger do
                            compose.observabilidade.yaml); sem ela, os spans não saem do processo
  LEXIA_REGISTRO            arquivo JSONL do registro técnico (padrão logs/lexia_registro.jsonl); sem texto das perguntas
  LEXIA_CONFIAR_PROXY       '1' atrás de um proxy reverso (nginx, Caddy): usa o X-Forwarded-For para o limite por IP;
                            'cloudflare' atrás do túnel da Cloudflare: usa o CF-Connecting-IP (não dá para falsificar)
  DATAJUD_API_KEY           chave pública do DataJud: liga o campo Consulta processual (docs/consulta_processual.md);
                            sem ela, o campo aparece como indisponível
  LEXIA_CONSULTA_LLM        '1': um LLM redige o texto e o resumo da consulta processual (padrão: modelo fixo)
  LEXIA_CONSULTA_MODELO     modelo desse LLM, só da consulta processual (padrão: o modelo principal). Não muda o
                            modelo das perguntas
  LEXIA_REGISTRO_CONSULTA   JSONL do registro da consulta processual (padrão logs/consulta_processual.jsonl); número
                            do processo só como hash
  LEXIA_REGISTRO_ABUSO      JSONL das recusas e sinais suspeitos da API (padrão logs/abuso.jsonl; src/integracao/abuso.py):
                            sem texto e sem IP, a origem é um código que muda todo dia. Resumo: scripts/resumo_abuso.py
  LEXIA_ALERTA_ABUSO        eventos da mesma origem num dia que geram aviso no log do serviço (padrão 30)
  LEXIA_DOCUMENTOS          padrão '1': liga a leitura de documentos enviados (PDF ou foto; src/documentos, trazida do
                            repositório da equipe; docs/leitura_documentos.md). '0' desliga
  LEXIA_REDIS_URL           fila da leitura de documentos (ex.: redis://127.0.0.1:16379/0): a API só põe na fila e o
                            worker (scripts/worker_documentos.py, compose.worker.yaml) lê, isolado. Sem ela, a leitura
                            roda no próprio processo, sem isolamento (só para desenvolvimento; precisa de pymupdf,
                            rapidocr e opencv instalados). Com senha no Redis: redis://:SENHA@127.0.0.1:16379/0
  LEXIA_CHAVE_FILA          chave AES-256 (32 bytes em base64) que cifra o arquivo e o resultado da leitura enquanto
                            estão no Redis (src/documentos/cifra.py). A mesma no serviço e no worker
  LEXIA_REGISTRO_DOCUMENTOS JSONL do registro da leitura de documentos (padrão logs/documentos.jsonl; com a fila, quem
                            grava é o worker): só contagens (status, tipo, páginas, motivos da recusa), nunca o texto
  LEXIA_RETENCAO_DIAS       dias que as linhas dos registros ficam guardadas (padrão 90; src/integracao/retencao.py)
  LEXIA_FERRAMENTAS         padrão '1': v3.6 congelada (2026-12-03), a escolha pode chamar a ferramenta
                            buscar_fontes quando há gatilho (src/integracao/ferramentas.py). '0' volta à v3.5
  LEXIA_NLI                 checagem NLI no validador (src/integracao/nli.py): vazio ou '0' (padrão) desliga e mantém a
                            v3.6; 'avisar' registra os alertas sem bloquear; 'bloquear' trata frase não sustentada pela
                            fonte citada como bloqueio (segunda passada, fallback)
  LEXIA_NLI_LIMIAR          limiar de "sustenta" da checagem NLI (padrão: nli.LIMIAR)
  LEXIA_CACHE_SEMANTICO     '1' liga o cache semântico da busca (src/integracao/cache_semantico.py): pergunta muito
                            parecida com uma anterior, com os mesmos termos que mudam a norma, reaproveita as fontes e
                            pula o RAG; escolha, redação e validador rodam normalmente. Padrão: desligado (v3.6)
  LEXIA_CACHE_ARQUIVO       SQLite do cache (padrão logs/cache_semantico.sqlite; sem o texto das perguntas)
  LEXIA_CACHE_LIMIAR        similaridade mínima de cosseno para o acerto (padrão: cache_semantico.LIMIAR)
  LEXIA_MOTOR               'v36' (padrão, motor congelado) ou 'agentes': Triagem, Pesquisa, Análise, Comunicação e
                            Validação (src/agentes, adaptados do repositório da equipe), com a mesma busca, os mesmos
                            modelos e o validador v3; LEXIA_NLI e LEXIA_CACHE_SEMANTICO valem também para ele
  LEXIA_MLFLOW_URI          banco do MLflow (ex.: sqlite:///mlflow.db; scripts/mlflow_lexia.py, docs/mlflow.md). Com
                            ela, a partida avisa se o apelido em-uso de lexo-ai-motor não é a versão carregada
  LEXIA_PUBLICO             público do motor de agentes: 'leigo' (padrão) ou 'advogado' (Agente de Comunicação)
  LEXIA_AGENTES_EXPANDIR    '0' desliga a expansão da consulta (vocabulário leigo -> termos da lei) do Agente de Pesquisa
  LEXIA_ROTA_PROCESSO       '0' desliga, no motor de agentes, a rota das perguntas sobre o processo (2026-12-13): com o
                            classificador confiante (src/integracao/tipo_pergunta.py), os artigos de processo da CLT
                            (643 a 910) e do CPC vêm primeiro na legislação. O motor v3.6 não muda
As variáveis também podem ficar em .env.servico.local (fora do Git; modelo em .env.servico.example): o arquivo é lido
na partida e não sobrescreve o que já estiver definido no ambiente.
Uso:   python scripts/servir_lexia.py [--host 127.0.0.1] [--port 8000]
"""
import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.integracao import geracao as ger  # noqa: E402
from src.integracao.clientes_llm import ClienteOllama, ClienteOpenAI, Disjuntor  # noqa: E402

PADROES = dict(
    ollama=dict(url='http://127.0.0.1:11434', modelo=ger.MODELO_GERACAO, fallback=ger.MODELO_FALLBACK),
    openai=dict(url='https://openrouter.ai/api/v1', modelo='qwen/qwen3-8b', fallback='meta-llama/llama-3.1-8b-instruct'),
)


def _fabrica():
    """(função modelo → cliente, padrões do provedor), conforme LEXIA_LLM e as variáveis do provedor."""
    tipo = os.environ.get('LEXIA_LLM', 'ollama')
    if tipo not in PADROES:
        raise SystemExit(f'LEXIA_LLM deve ser ollama ou openai (veio {tipo!r})')
    p = PADROES[tipo]
    url = os.environ.get('LEXIA_LLM_URL', p['url'])
    if tipo == 'ollama':
        keep_alive = os.environ.get('LEXIA_OLLAMA_KEEP_ALIVE', '30m')
        keep_alive = int(keep_alive) if keep_alive.lstrip('-').isdigit() else keep_alive
        fazer = lambda m: ClienteOllama(m, url, keep_alive=keep_alive)
    else:
        chave = os.environ.get('LEXIA_LLM_CHAVE')
        if not chave:
            raise SystemExit('defina LEXIA_LLM_CHAVE com a chave da API')
        extra = json.loads(os.environ.get('LEXIA_CORPO_EXTRA', '{}'))
        extra_fallback = corpo_extra_fallback(extra)
        cache = os.environ.get('LEXIA_PROMPT_CACHE', 'implicito')
        timeout = float(os.environ.get('LEXIA_LLM_TIMEOUT', 60))
        fazer = lambda m, reserva=False: ClienteOpenAI(m, url, chave, corpo_extra=extra_fallback if reserva else extra,
                                                       cache=cache, timeout=timeout, disjuntor=Disjuntor())
    return fazer, p


def corpo_extra_fallback(extra):
    """Campos extras do pedido para o modelo de fallback: LEXIA_CORPO_EXTRA_FALLBACK ou, sem ela, os do principal
    sem 'reasoning'. Esse campo desliga o raciocínio do Qwen3; com "require_parameters" no provedor, o OpenRouter não
    acha endpoint do Llama que aceite o parâmetro e responde 404 (achado em 2026-12-10: o fallback falhava sempre)."""
    proprio = os.environ.get('LEXIA_CORPO_EXTRA_FALLBACK')
    if proprio:
        return json.loads(proprio)
    return {k: v for k, v in extra.items() if k != 'reasoning'}


def clientes():
    """Modelo principal e de fallback das perguntas (LEXIA_MODELO, LEXIA_MODELO_FALLBACK)."""
    fazer, p = _fabrica()
    modelo = os.environ.get('LEXIA_MODELO', p['modelo'])
    fallback = os.environ.get('LEXIA_MODELO_FALLBACK', p['fallback'])
    if fallback == 'nenhum':
        return fazer(modelo), None
    principal = fazer(modelo)
    transbordo = os.environ.get('LEXIA_TRANSBORDO_ESPERA')
    if transbordo:
        principal.max_espera_429 = float(transbordo)
    return principal, (fazer(fallback, reserva=True) if os.environ.get('LEXIA_LLM') == 'openai' else fazer(fallback))


def descrever_fallback(principal, fallback):
    if fallback is None:
        return 'desligado'
    if os.environ.get('LEXIA_TRANSBORDO_ESPERA'):
        return f'{fallback.modelo} (transbordo acima de {principal.max_espera_429:g} s de espera)'
    return fallback.modelo


def cliente_consulta():
    """LLM só da Consulta processual: LEXIA_CONSULTA_MODELO (padrão: o modelo principal das perguntas)."""
    fazer, p = _fabrica()
    return fazer(os.environ.get('LEXIA_CONSULTA_MODELO') or os.environ.get('LEXIA_MODELO', p['modelo']))


def registrador(caminho):
    """JSONL com `data` em cada linha e poda diária das linhas mais velhas que LEXIA_RETENCAO_DIAS."""
    from src.integracao.retencao import RETENCAO_PADRAO, Registrador, podar
    dias = int(os.environ.get('LEXIA_RETENCAO_DIAS', RETENCAO_PADRAO))
    if (saem := podar(caminho, dias)):
        print(f'registro {Path(caminho).name}: {saem} linhas com mais de {dias} dias apagadas', flush=True)
    return Registrador(caminho, dias)


def carregar_env_local(caminho=ROOT / '.env.servico.local'):
    """Lê CHAVE=valor do arquivo local, sem sobrescrever o ambiente. Linhas vazias e com # são ignoradas."""
    if not caminho.exists():
        return
    for linha in caminho.read_text(encoding='utf-8').splitlines():
        linha = linha.strip()
        if not linha or linha.startswith('#') or '=' not in linha:
            continue
        chave, valor = linha.split('=', 1)
        os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--host', default='127.0.0.1')
    ap.add_argument('--port', type=int, default=8000)
    args = ap.parse_args()
    carregar_env_local()

    import uvicorn
    from src.integracao.abuso import RegistroAbuso
    from src.integracao.api import criar_app
    from src.integracao.complementar import BuscaComplementar
    from src.integracao.recuperacao import Configuracao, Recuperador
    from src.integracao.busca_ferramenta import ExecutorFerramentas
    from src.integracao.servico import Servico, montar_pedido_ferramentas, montar_pedido_servico
    from src.storage.pgvector_store import load_database_url

    principal, fallback = clientes()
    url_banco = os.environ.get('LEXIA_DATABASE_URL') or load_database_url(ROOT / '.env.pgvector.local')
    print('carregando a busca (BGE-M3 e reranker)…', flush=True)
    rec = Recuperador(url_banco, device='cpu', carregar_reranker=True)
    config, trava_busca = Configuracao(), threading.Lock()     # uma busca por vez: a conexão e os modelos são únicos

    modo_nli = os.environ.get('LEXIA_NLI') or '0'
    if modo_nli not in ('0', 'avisar', 'bloquear'):
        raise SystemExit(f'LEXIA_NLI deve ser 0, avisar ou bloquear (veio {modo_nli!r})')
    if modo_nli != '0':
        from src.integracao import nli
        limiar = float(os.environ.get('LEXIA_NLI_LIMIAR') or nli.LIMIAR)
        ger.NLI.update(checagem=nli.ChecagemNLI(limiar=limiar), bloqueia=modo_nli == 'bloquear')

    ferramentas = os.environ.get('LEXIA_FERRAMENTAS', '1') != '0'
    montar_pedido = montar_pedido_ferramentas if ferramentas else montar_pedido_servico

    rec_pedido = rec
    if os.environ.get('LEXIA_CACHE_SEMANTICO') == '1':
        from src.integracao import cache_semantico as cs
        caminho_cache = Path(os.environ.get('LEXIA_CACHE_ARQUIVO') or ROOT / 'logs/cache_semantico.sqlite')
        caminho_cache.parent.mkdir(parents=True, exist_ok=True)
        rec_pedido = cs.RecuperadorComCache(rec, cs.CacheSemantico(
            caminho_cache, limiar=float(os.environ.get('LEXIA_CACHE_LIMIAR') or cs.LIMIAR)))

    def montar(pergunta, hoje):
        with trava_busca:
            pedido = montar_pedido(pergunta, rec_pedido, config, hoje)
            if rec_pedido is not rec and pedido.get('precisa_llm'):
                pedido['cache_semantico'] = rec_pedido.ultimo
            return pedido

    class ExecutorComTrava(ExecutorFerramentas):
        def __call__(self, *a, **k):
            with trava_busca:
                return super().__call__(*a, **k)

    class BuscaComTrava(BuscaComplementar):
        def buscar(self, *a, **k):
            with trava_busca:
                return super().buscar(*a, **k)

    from src.integracao import metricas as mt
    from src.integracao import rastreio
    traces = rastreio.configurar(os.environ.get('LEXIA_OTLP_URL'), ambiente=os.environ.get('LEXIA_AMBIENTE', 'local'))
    registrar = mt.com_metricas(mt.observar_registro,
                                registrador(os.environ.get('LEXIA_REGISTRO', ROOT / 'logs/lexia_registro.jsonl')))
    motor = os.environ.get('LEXIA_MOTOR') or 'v36'
    if motor not in ('v36', 'agentes'):
        raise SystemExit(f'LEXIA_MOTOR deve ser v36 ou agentes (veio {motor!r})')
    if motor == 'agentes':
        from src.agentes.servico import ServicoAgentes
        publico = os.environ.get('LEXIA_PUBLICO') or 'leigo'
        if publico not in ('leigo', 'advogado'):
            raise SystemExit(f'LEXIA_PUBLICO deve ser leigo ou advogado (veio {publico!r})')
        config_agentes = config
        if os.environ.get('LEXIA_ROTA_PROCESSO', '1') != '0':
            import dataclasses
            config_agentes = dataclasses.replace(config, extras={**config.extras, 'priorizar_legislacao': 'auto'})
        servico = ServicoAgentes(principal, rec_pedido, config_agentes, fallback=fallback, trava=trava_busca,
                                 registrar=registrar, persona=publico,
                                 expandir=os.environ.get('LEXIA_AGENTES_EXPANDIR', '1') != '0',
                                 reforco=os.environ.get('LEXIA_AGENTES_REFORCO', '1') != '0',
                                 nli=ger.NLI['checagem'], nli_bloqueia=ger.NLI['bloqueia'])
    else:
        servico = Servico(principal, montar, fallback=fallback, busca_complementar=BuscaComTrava(rec),
                          registrar=registrar, executor=ExecutorComTrava(rec, config) if ferramentas else None)
    if modo_nli != '0':
        servico.versao += f'+nli_{modo_nli}'      # o registro técnico distingue as respostas com a checagem NLI
    if rec_pedido is not rec:
        servico.versao += '+cache'
    consulta = None
    if os.environ.get('DATAJUD_API_KEY'):
        from src.consulta_processual.agente import AgenteConsultaProcessual
        from src.consulta_processual.ponte_mcp import ChamadorMCP
        from src.consulta_processual.servico import ServicoConsultaProcessual
        consulta = ServicoConsultaProcessual(
            AgenteConsultaProcessual(ChamadorMCP()),
            cliente=cliente_consulta() if os.environ.get('LEXIA_CONSULTA_LLM') == '1' else None,
            registrar=registrador(os.environ.get('LEXIA_REGISTRO_CONSULTA', ROOT / 'logs/consulta_processual.jsonl')))
    documentos, modo_documentos = None, 'desligada (LEXIA_DOCUMENTOS=0)'
    if os.environ.get('LEXIA_DOCUMENTOS', '1') != '0' and os.environ.get('LEXIA_REDIS_URL'):
        from redis import Redis
        from src.documentos.fila import FilaDocumentos
        from src.documentos.cifra import Cifra
        cifra = Cifra.do_ambiente()
        documentos = FilaDocumentos(Redis.from_url(os.environ['LEXIA_REDIS_URL']), cifra=cifra)
        modo_documentos = ('ligada (fila no Redis; worker ' + ('conectado' if documentos.disponivel() else
                           'AINDA NÃO conectado: docker compose --env-file .env.servico.local -f compose.worker.yaml up -d') + '; '
                           + ('arquivo e resultado cifrados no Redis (AES-256-GCM)' if cifra is not None else
                              'SEM CIFRA no Redis: defina LEXIA_CHAVE_FILA aqui e no worker') + ')')
    elif os.environ.get('LEXIA_DOCUMENTOS', '1') != '0':
        try:
            import cv2, pymupdf, rapidocr  # noqa: E401, F401 — só confere se a leitura pode rodar
        except ImportError as erro:
            modo_documentos = f'desligada (falta {erro.name}; pip install -r requirements-servico.txt)'
        else:
            from src.documentos.fila import LeituraLocal
            from src.documentos.tarefas import executar
            reg_documentos = registrador(os.environ.get('LEXIA_REGISTRO_DOCUMENTOS', ROOT / 'logs/documentos.jsonl'))
            documentos = LeituraLocal(lambda dados: executar(dados, registrar=reg_documentos))
            modo_documentos = 'ligada SEM worker (no próprio processo; para produção, defina LEXIA_REDIS_URL)'
    from src.integracao.avaliacao import DESTINO_PADRAO, EnviadorEmail
    enviador = None
    from src.integracao.gmail_api import Gmail
    gmail = Gmail.do_ambiente(os.environ)
    if gmail is not None:              # API HTTPS do Gmail: onde o SMTP não sai (Hugging Face)
        if not os.environ.get('LEXIA_SMTP_USUARIO'):
            raise SystemExit('com LEXIA_GMAIL_*, defina LEXIA_SMTP_USUARIO: o endereço Gmail que manda os e-mails')
        enviador = EnviadorEmail(None, 587, os.environ['LEXIA_SMTP_USUARIO'], None,
                                 os.environ.get('LEXIA_AVALIACAO_EMAIL') or DESTINO_PADRAO,
                                 max_por_dia=int(os.environ.get('LEXIA_AVALIACAO_MAX_DIA') or 200), gmail=gmail)
    elif os.environ.get('LEXIA_SMTP_USUARIO') and os.environ.get('LEXIA_SMTP_SENHA'):
        enviador = EnviadorEmail(os.environ.get('LEXIA_SMTP_HOST') or 'smtp.gmail.com',
                                 os.environ.get('LEXIA_SMTP_PORTA') or 587, os.environ['LEXIA_SMTP_USUARIO'],
                                 os.environ['LEXIA_SMTP_SENHA'], os.environ.get('LEXIA_AVALIACAO_EMAIL') or DESTINO_PADRAO,
                                 max_por_dia=int(os.environ.get('LEXIA_AVALIACAO_MAX_DIA') or 200))
    modo_avaliacao = (f'por e-mail para {enviador.destino}' if enviador else
                      'só no registro (defina LEXIA_SMTP_USUARIO e LEXIA_SMTP_SENHA para o e-mail)')
    caminho_chaves = Path(os.environ.get('LEXIA_CHAVES_API') or ROOT / '.env.chaves_api.json')
    chaves = None
    if caminho_chaves.exists():
        from src.integracao.chaves_api import ChavesAPI
        chaves = ChavesAPI(caminho_chaves)
    modo_api = (f'ligada ({chaves.ativas()} chaves ativas)' if chaves else 'desligada (sem arquivo de chaves)')
    from src.integracao import aprovacoes as ap
    from src.integracao.contratacao import Convites
    modo_aprovacoes = os.environ.get('LEXIA_APROVACOES') or 'postgres'
    url_dados = os.environ.get('LEXIA_DADOS_URL') or url_banco
    driver_dados = None
    if os.environ.get('LEXIA_DADOS_HTTP') == '1':
        from src.integracao import neon_http as driver_dados
    if modo_aprovacoes not in ('postgres', 'memoria', '0'):
        raise SystemExit(f'LEXIA_APROVACOES deve ser postgres, memoria ou 0 (veio {modo_aprovacoes!r})')
    aprovacoes = None
    if modo_aprovacoes == 'postgres':
        try:
            aprovacoes = ap.AprovacoesPostgres(url_dados, driver=driver_dados)
        except Exception as erro:
            raise SystemExit(f'não deu para abrir a tabela de aprovações no Postgres ({type(erro).__name__}). '
                             'Confira o banco ou use LEXIA_APROVACOES=memoria só para testar.') from None
    elif modo_aprovacoes == 'memoria':
        aprovacoes = ap.AprovacoesMemoria()
    convites = Convites(Path(os.environ.get('LEXIA_CONVITES_API') or ROOT / '.env.convites_api.json'))
    # Prazos de guarda (docs/lgpd.md): aprovações, chaves revogadas e convites usados saem 5 anos depois de deixarem
    # de valer; convites vencidos sem uso saem na hora. Roda a cada partida do serviço, como a poda dos registros.
    from src.integracao import chaves_api as ca
    anos = int(os.environ.get('LEXIA_GUARDA_APROVACOES_ANOS') or ap.ANOS_GUARDA)
    saem = dict(aprovacoes=aprovacoes.podar(anos) if aprovacoes else 0, convites=convites.podar(anos),
                chaves=ca.podar(caminho_chaves, anos) if caminho_chaves.exists() else 0)
    if any(saem.values()):
        print('prazo de guarda: ' + ', '.join(f'{n} {k}' for k, n in saem.items() if n) + ' apagados', flush=True)
    # Contas da página: desligadas por padrão até a Política de Privacidade contar os dados da conta
    from src.integracao import contas as cn
    modo_contas = os.environ.get('LEXIA_CONTAS') or '0'
    if modo_contas not in ('postgres', 'memoria', '0'):
        raise SystemExit(f'LEXIA_CONTAS deve ser postgres, memoria ou 0 (veio {modo_contas!r})')
    contas = None
    if modo_contas != '0':
        if enviador is None:
            raise SystemExit('LEXIA_CONTAS precisa do SMTP (LEXIA_SMTP_USUARIO e LEXIA_SMTP_SENHA) para mandar os códigos.')
        try:
            armazenamento = cn.ContasPostgres(url_dados, driver=driver_dados) if modo_contas == 'postgres' else cn.ContasMemoria()
        except Exception as erro:
            raise SystemExit(f'não deu para abrir as tabelas de contas no Postgres ({type(erro).__name__}). '
                             'Confira o banco ou use LEXIA_CONTAS=memoria só para testar.') from None

        def enviar_conta(destino, assunto, corpo):          # em segundo plano: o tempo da resposta não denuncia nada
            threading.Thread(target=enviador.enviar_para, args=(destino, assunto, corpo), daemon=True).start()

        cifra_contas = None
        if os.environ.get('LEXIA_CHAVE_CONTAS'):
            from src.documentos.cifra import Cifra
            try:
                cifra_contas = Cifra(bytes.fromhex(os.environ['LEXIA_CHAVE_CONTAS']))
            except ValueError:
                raise SystemExit('LEXIA_CHAVE_CONTAS deve ter 64 caracteres hexadecimais (32 bytes).') from None
        contas = cn.Contas(armazenamento, enviar_conta,
                           os.environ.get('LEXIA_URL_PUBLICA') or f'http://127.0.0.1:{args.port}',
                           versao_documentos=lambda: aprovacoes.versao if aprovacoes else ap.documentos_vigentes()['versao'],
                           cifra=cifra_contas)
        def podar_contas_todo_dia():           # e as conversas guardadas há mais de 30 dias
            while True:
                try:
                    if (podadas := contas.podar()):
                        print(f'prazo de guarda: {podadas} contas não confirmadas, códigos, sessões ou conversas '
                              'vencidos apagados', flush=True)
                except Exception as erro:
                    print(f'poda das contas falhou ({type(erro).__name__}); tento de novo amanhã', flush=True)
                time.sleep(86400)
        podadas = contas.podar()
        if podadas:
            print(f'prazo de guarda: {podadas} contas não confirmadas, códigos, sessões ou conversas vencidos apagados',
                  flush=True)
        threading.Thread(target=lambda: (time.sleep(86400), podar_contas_todo_dia()), daemon=True,
                         name='podar-contas').start()
    if os.environ.get('LEXIA_PODAR_EMAILS') == '1' and enviador is not None:
        from scripts.podar_emails import podar as podar_emails

        def podar_todo_dia():
            dias = int(os.environ.get('LEXIA_RETENCAO_DIAS') or 90)
            while True:
                try:
                    if gmail is not None:
                        from scripts.podar_emails import podar_gmail
                        n = podar_gmail(gmail, os.environ['LEXIA_SMTP_USUARIO'], dias, True)
                    else:
                        n = podar_emails(os.environ['LEXIA_SMTP_USUARIO'], os.environ['LEXIA_SMTP_SENHA'], dias, True)
                    if n:
                        print(f'prazo de guarda: {n} e-mails com mais de {dias} dias para a lixeira', flush=True)
                except Exception as erro:
                    print(f'poda dos e-mails falhou ({type(erro).__name__}); tento de novo amanhã', flush=True)
                time.sleep(86400)
        threading.Thread(target=podar_todo_dia, daemon=True, name='podar-emails').start()
        print('prazo de guarda: limpeza diária dos e-mails "[Lexo.AI]" ligada', flush=True)
    if chaves and motor != 'agentes':
        modo_api = 'desligada (precisa do motor de agentes)'
    app = criar_app(servico, chaves=chaves, aprovacoes=aprovacoes, convites=convites if chaves else None,
                    registrar_api=registrador(os.environ.get('LEXIA_REGISTRO_API', ROOT / 'logs/api_uso.jsonl')),
                    limite_por_hora=int(os.environ.get('LEXIA_LIMITE_POR_HORA', 20)),
                    registrar_avaliacao=mt.com_metricas(mt.observar_avaliacao, registrador(
                        os.environ.get('LEXIA_REGISTRO_AVALIACOES', ROOT / 'logs/avaliacoes.jsonl'))),
                    metricas_token=os.environ.get('LEXIA_METRICAS_TOKEN') or None,
                    enviador=enviador, contas=contas, url_publica=os.environ.get('LEXIA_URL_PUBLICA') or None,
                    chave_isca=os.environ.get('LEXIA_ISCA_CHAVE') or None,
                    exigir_https=os.environ.get('LEXIA_EXIGIR_HTTPS') == '1'
                    or (os.environ.get('LEXIA_URL_PUBLICA') or '').startswith('https://'),
                    tokens_por_hora=int(os.environ.get('LEXIA_TOKENS_POR_HORA', 30000)),
                    max_simultaneas=int(os.environ.get('LEXIA_MAX_SIMULTANEAS', 4)),
                    max_por_pessoa=int(os.environ.get('LEXIA_MAX_POR_PESSOA', 2)),
                    confiar_proxy=({'1': True, 'cloudflare': 'cloudflare'}.get(os.environ.get('LEXIA_CONFIAR_PROXY') or '', False)), consulta=consulta, documentos=documentos,
                    abuso=RegistroAbuso(mt.com_metricas(mt.observar_abuso, registrador(
                        os.environ.get('LEXIA_REGISTRO_ABUSO', ROOT / 'logs/abuso.jsonl'))),
                                        alerta_por_dia=int(os.environ.get('LEXIA_ALERTA_ABUSO', 30))))
    print(f'LexIA {servico.versao} em http://{args.host}:{args.port} · modelo {principal.modelo} · fallback '
          f'{descrever_fallback(principal, fallback)} · consulta processual '
          f'{"ligada" if consulta else "desligada (sem DATAJUD_API_KEY)"} · leitura de documentos '
          f'{modo_documentos} · avaliações {modo_avaliacao} · API dos escritórios {modo_api} · métricas '
          f'{"em /metrics" if os.environ.get("LEXIA_METRICAS_TOKEN") else "desligadas"} · traces '
          f'{"para " + os.environ["LEXIA_OTLP_URL"] if traces else "desligados"} · aprovação LGPD '
          f'{"no Postgres" if modo_aprovacoes == "postgres" else "na memória" if aprovacoes else "desligada"} '
          f'({aprovacoes.versao if aprovacoes else "-"}) · contas '
          f'{"no Postgres" if modo_contas == "postgres" else "na memória" if contas else "desligadas"}'
          f'{" (2FA ligada)" if contas and contas.dois_fatores_disponivel else ""}', flush=True)
    if os.environ.get('LEXIA_MLFLOW_URI'):
        os.environ.setdefault('MLFLOW_DISABLE_AGENT_HINT', '1')
        from src.integracao.mlflow_lexia import conferir_em_uso
        print(conferir_em_uso(servico.versao), flush=True)   # só avisa; quem manda é versao_congelada.json
    try:
        # Sem log de acesso: o do uvicorn tem o IP de cada pedido e iria para o log do contêiner, sem prazo
        # (Política de Privacidade: o IP não é gravado). Erros continuam no log.
        uvicorn.run(app, host=args.host, port=args.port, access_log=False)
    finally:
        rec.fechar()
        if aprovacoes:
            aprovacoes.fechar()
        if contas:
            contas.db.fechar()


if __name__ == '__main__':
    main()
