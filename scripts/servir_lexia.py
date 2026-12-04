"""Sobe o serviço web do LexIA (v3.5) — 2026-11-30. Ver docs/servico_producao.md.

Configuração por variáveis de ambiente (nenhuma chave fica no código nem no Git):
  LEXIA_LLM                 'ollama' (padrão, teste local) ou 'openai' (API compatível com a da OpenAI)
  LEXIA_LLM_URL             padrão: http://127.0.0.1:11434 (ollama) ou https://openrouter.ai/api/v1 (openai)
  LEXIA_LLM_CHAVE           chave da API (só com 'openai')
  LEXIA_MODELO              modelo principal; padrão: o da v3.5 (qwen3:8b-q8_0) no Ollama, qwen/qwen3-8b na API
  LEXIA_MODELO_FALLBACK     modelo de fallback; padrão: llama3.1:8b no Ollama, meta-llama/llama-3.1-8b-instruct na API;
                            'nenhum' desliga o fallback
  LEXIA_CORPO_EXTRA         JSON acrescentado a cada pedido da API (campos próprios do provedor)
  LEXIA_PROMPT_CACHE        prompt caching na API (src/integracao/prompt_cache.py): 'implicito' (padrão; cache
                            automático do provedor), 'chave' (manda prompt_cache_key) ou 'marcado' (cache_control
                            nas mensagens de sistema)
  LEXIA_OLLAMA_KEEP_ALIVE   tempo que o Ollama mantém o modelo e o cache do prefixo carregados (padrão '30m';
                            '-1' = sempre). Para o cache da escolha e da redação não se apagarem, rode o Ollama com
                            OLLAMA_NUM_PARALLEL >= 2
  LEXIA_DATABASE_URL        conexão do pgvector; padrão: o arquivo .env.pgvector.local
  LEXIA_LIMITE_POR_HORA     perguntas por IP por hora (padrão 20)
  LEXIA_MAX_SIMULTANEAS     perguntas respondidas ao mesmo tempo (padrão 4)
  LEXIA_REGISTRO            arquivo JSONL do registro técnico (padrão logs/lexia_registro.jsonl); sem texto das perguntas
  LEXIA_CONFIAR_PROXY       '1' atrás de um proxy reverso (nginx, Caddy): usa o X-Forwarded-For para o limite por IP
  DATAJUD_API_KEY           chave pública do DataJud: liga o campo Consulta processual (docs/consulta_processual.md);
                            sem ela, o campo aparece como indisponível
  LEXIA_CONSULTA_LLM        '1': um LLM redige o texto e o resumo da consulta processual (padrão: modelo fixo)
  LEXIA_CONSULTA_MODELO     modelo desse LLM, só da consulta processual (padrão: o modelo principal). Não muda o
                            modelo das perguntas
  LEXIA_REGISTRO_CONSULTA   JSONL do registro da consulta processual (padrão logs/consulta_processual.jsonl); número
                            do processo só como hash
  LEXIA_FERRAMENTAS         padrão '1': v3.6 congelada (2026-12-03), a escolha pode chamar a ferramenta
                            buscar_fontes quando há gatilho (src/integracao/ferramentas.py). '0' volta à v3.5
As variáveis também podem ficar em .env.servico.local (fora do Git; modelo em .env.servico.example): o arquivo é lido
na partida e não sobrescreve o que já estiver definido no ambiente.
Uso:   python scripts/servir_lexia.py [--host 127.0.0.1] [--port 8000]
"""
import argparse
import json
import os
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.integracao import geracao as ger  # noqa: E402
from src.integracao.clientes_llm import ClienteOllama, ClienteOpenAI  # noqa: E402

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
        cache = os.environ.get('LEXIA_PROMPT_CACHE', 'implicito')
        fazer = lambda m: ClienteOpenAI(m, url, chave, corpo_extra=extra, cache=cache)
    return fazer, p


def clientes():
    """Modelo principal e de fallback das perguntas (LEXIA_MODELO, LEXIA_MODELO_FALLBACK)."""
    fazer, p = _fabrica()
    modelo = os.environ.get('LEXIA_MODELO', p['modelo'])
    fallback = os.environ.get('LEXIA_MODELO_FALLBACK', p['fallback'])
    return fazer(modelo), (None if fallback == 'nenhum' else fazer(fallback))


def cliente_consulta():
    """LLM só da Consulta processual: LEXIA_CONSULTA_MODELO (padrão: o modelo principal das perguntas)."""
    fazer, p = _fabrica()
    return fazer(os.environ.get('LEXIA_CONSULTA_MODELO') or os.environ.get('LEXIA_MODELO', p['modelo']))


def registrador(caminho):
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    trava = threading.Lock()

    def registrar(reg):
        with trava, caminho.open('a', encoding='utf-8') as f:
            f.write(json.dumps(reg, ensure_ascii=False) + '\n')
    return registrar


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

    ferramentas = os.environ.get('LEXIA_FERRAMENTAS', '1') != '0'
    montar_pedido = montar_pedido_ferramentas if ferramentas else montar_pedido_servico

    def montar(pergunta, hoje):
        with trava_busca:
            return montar_pedido(pergunta, rec, config, hoje)

    class ExecutorComTrava(ExecutorFerramentas):
        def __call__(self, *a, **k):
            with trava_busca:
                return super().__call__(*a, **k)

    class BuscaComTrava(BuscaComplementar):
        def buscar(self, *a, **k):
            with trava_busca:
                return super().buscar(*a, **k)

    servico = Servico(principal, montar, fallback=fallback, busca_complementar=BuscaComTrava(rec),
                      registrar=registrador(os.environ.get('LEXIA_REGISTRO', ROOT / 'logs/lexia_registro.jsonl')),
                      executor=ExecutorComTrava(rec, config) if ferramentas else None)
    consulta = None
    if os.environ.get('DATAJUD_API_KEY'):
        from src.consulta_processual.agente import AgenteConsultaProcessual
        from src.consulta_processual.ponte_mcp import ChamadorMCP
        from src.consulta_processual.servico import ServicoConsultaProcessual
        consulta = ServicoConsultaProcessual(
            AgenteConsultaProcessual(ChamadorMCP()),
            cliente=cliente_consulta() if os.environ.get('LEXIA_CONSULTA_LLM') == '1' else None,
            registrar=registrador(os.environ.get('LEXIA_REGISTRO_CONSULTA', ROOT / 'logs/consulta_processual.jsonl')))
    app = criar_app(servico, limite_por_hora=int(os.environ.get('LEXIA_LIMITE_POR_HORA', 20)),
                    max_simultaneas=int(os.environ.get('LEXIA_MAX_SIMULTANEAS', 4)),
                    confiar_proxy=os.environ.get('LEXIA_CONFIAR_PROXY') == '1', consulta=consulta)
    print(f'LexIA {servico.versao} em http://{args.host}:{args.port} · modelo {principal.modelo} · fallback '
          f'{fallback.modelo if fallback else "desligado"} · consulta processual '
          f'{"ligada" if consulta else "desligada (sem DATAJUD_API_KEY)"}', flush=True)
    try:
        uvicorn.run(app, host=args.host, port=args.port)
    finally:
        rec.fechar()


if __name__ == '__main__':
    main()
