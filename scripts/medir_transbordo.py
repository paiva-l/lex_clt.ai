"""Mede, no motor de agentes, a qualidade dos candidatos a modelo de transbordo contra o principal (2026-12-11).

Roda as 20 perguntas do `externo_01` (fora das 111 protegidas, que não vão a provedor gratuito) com cada modelo como
principal, sem fallback, pela API do Groq (LEXIA_LLM_URL e GROQ_API_KEY ou LEXIA_LLM_CHAVE, de `.env.servico.local`).
Cada modelo tem a sua cota por minuto no Groq, então os modelos rodam em paralelo; a busca é uma por vez.

Saídas:
  - `reports/integracao/transbordo/medicao.json`: por modelo e por pergunta, só ids, status, contagens, fontes
    (rótulos), tokens e tempos, sem texto;
  - `output/transbordo/respostas.jsonl` (fora do Git): as respostas, para a leitura lado a lado.

  python scripts/medir_transbordo.py
  python scripts/medir_transbordo.py --modelos qwen/qwen3.8-27b,openai/gpt-oss-120b --limite 5
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import threading
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PERGUNTAS = ROOT / 'output/kaggle/externo_01_v3_5/dataset/pedidos.jsonl'
MODELOS = ('qwen/qwen3.8-27b', 'openai/gpt-oss-120b', 'openai/gpt-oss-20b')
# Campos próprios de cada modelo no Groq: o Qwen3 aceita desligar o raciocínio; o gpt-oss só aceita low/medium/high.
# O raciocínio do gpt-oss conta no max_tokens: com o teto da etapa (1.500), metade das respostas saía vazia (400
# json_validate_failed na 1ª medição, 2026-12-11); 6.000 dá folga.
CORPO_EXTRA = {'qwen/': {'reasoning_effort': 'none'},
               'openai/gpt-oss': {'reasoning_effort': 'low', 'max_tokens': 6000, 'modo_json': 'objeto'}}
# modo_json 'objeto': no modo estrito (json_schema), o gpt-oss devolvia geração vazia (400 json_validate_failed) mesmo
# com o teto maior; com json_object e o esquema no prompt, 6 de 6 dessas perguntas foram aprovadas (2026-12-12).


def ler_env(caminho):
    env = {}
    if caminho.exists():
        for linha in caminho.read_text(encoding='utf-8').splitlines():
            if '=' in linha and not linha.lstrip().startswith('#'):
                k, v = linha.split('=', 1)
                env[k.strip()] = v.strip()
    return env


def extra_de(modelo):
    return next((v for prefixo, v in CORPO_EXTRA.items() if modelo.startswith(prefixo)), {})


def resumo_pergunta(pid, eventos, reg):
    final = eventos[-1] if eventos else {}
    rastro = reg.get('rastro') or []
    llm = [m['llm'] for m in rastro if m.get('llm')]
    validacao = next((m for m in rastro if m.get('de') == 'validacao'), {})
    return dict(id=pid, status=final.get('status'), acao=reg.get('acao'), erro=(reg.get('erro') or '')[:200] or None,
                frases=len(final.get('texto', '').split('. ')) if final.get('status') == 'aprovada' else 0,
                reprovadas=len(validacao.get('reprovadas') or {}),
                motivos=sorted({(v or '').split(':')[0][:40] for v in (validacao.get('reprovadas') or {}).values()}),
                fontes=[f.get('rotulo') for f in final.get('fontes') or []],
                bloqueio_final=reg.get('bloqueio_final'), tokens=reg.get('tokens') or 0, segundos=reg.get('segundos'),
                falhas_esquema=sum(u.get('falhas_esquema') or 0 for u in llm),
                espera_429=round(sum(u.get('espera_429') or 0 for u in llm), 1))


def agregar(linhas):
    st = Counter(l['status'] for l in linhas)
    com_llm = [l for l in linhas if l['tokens']]
    return dict(perguntas=len(linhas), status=dict(st), aprovadas=st.get('aprovada', 0),
                erros=sum(1 for l in linhas if l['erro']),
                frases_reprovadas=sum(l['reprovadas'] for l in linhas),
                falhas_esquema=sum(l['falhas_esquema'] for l in linhas),
                tokens_mediana=int(statistics.median([l['tokens'] for l in com_llm])) if com_llm else 0,
                segundos_mediana=statistics.median([l['segundos'] for l in com_llm]) if com_llm else None,
                espera_429=round(sum(l['espera_429'] for l in linhas), 1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--modelos', default=','.join(MODELOS))
    ap.add_argument('--limite', type=int, default=0, help='só as N primeiras perguntas')
    ap.add_argument('--saida', default='medicao', help='nome do relatório e das respostas (sem extensão)')
    ap.add_argument('--extra', help='JSON do corpo extra para todos os modelos (no lugar do CORPO_EXTRA)')
    ap.add_argument('--ids', help='só estas perguntas (ext_02,ext_05)')
    args = ap.parse_args()
    modelos = [m.strip() for m in args.modelos.split(',') if m.strip()]

    env = {**ler_env(ROOT / '.env.servico.local'), **os.environ}
    url = env.get('LEXIA_LLM_URL') or 'https://api.groq.com/openai/v1'
    chave = env.get('LEXIA_LLM_CHAVE') or env.get('GROQ_API_KEY')
    if not chave:
        raise SystemExit('sem chave: defina GROQ_API_KEY ou LEXIA_LLM_CHAVE')

    from src.agentes.servico import ServicoAgentes
    from src.integracao.clientes_llm import ClienteOpenAI
    from src.integracao.recuperacao import Configuracao, Recuperador
    from src.storage.pgvector_store import load_database_url

    perguntas = [json.loads(l) for l in PERGUNTAS.read_text(encoding='utf-8').splitlines() if l.strip()]
    if args.ids:
        perguntas = [p for p in perguntas if p['pergunta_id'] in set(args.ids.split(','))]
    if args.limite:
        perguntas = perguntas[:args.limite]
    print('carregando a busca (BGE-M3 e reranker)…', flush=True)
    rec = Recuperador(load_database_url(ROOT / '.env.pgvector.local'), device='cpu', carregar_reranker=True)
    config, trava = Configuracao(), threading.Lock()

    resultados, respostas, saida_lock = {}, [], threading.Lock()

    def rodar(modelo):
        cliente = ClienteOpenAI(modelo, url, chave, corpo_extra=json.loads(args.extra) if args.extra else extra_de(modelo))
        regs = []
        servico = ServicoAgentes(cliente, rec, config, trava=trava, registrar=regs.append)
        linhas = []
        for p in perguntas:
            regs.clear()
            t = time.monotonic()
            try:
                eventos = list(servico.responder(p['pergunta_sanitizada']))
            except Exception as ex:   # o serviço já trata as falhas; isto é só para a medição não parar
                eventos, regs[:] = [], [dict(erro=f'{type(ex).__name__}: {ex}')]
            linha = resumo_pergunta(p['pergunta_id'], eventos, regs[-1] if regs else {})
            linhas.append(linha)
            with saida_lock:
                respostas.append(dict(modelo=modelo, id=p['pergunta_id'], status=linha['status'],
                                      texto=(eventos[-1].get('texto') if eventos else None), fontes=linha['fontes']))
                print(f"{modelo:28} {p['pergunta_id']:7} {linha['status'] or '?':16} reprov. {linha['reprovadas']} "
                      f"tokens {linha['tokens']:5} {time.monotonic() - t:5.1f} s"
                      + (f"  ERRO {linha['erro'][:80]}" if linha['erro'] else ''), flush=True)
        resultados[modelo] = dict(resumo=agregar(linhas), perguntas=linhas)

    threads = [threading.Thread(target=rodar, args=(m,)) for m in modelos]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    rec.fechar()

    rel = ROOT / f'reports/integracao/transbordo/{args.saida}.json'
    rel.parent.mkdir(parents=True, exist_ok=True)
    rel.write_text(json.dumps(dict(conjunto='externo_01', motor='agentes', modelos=modelos,
                                   resultados={m: resultados[m] for m in modelos}), ensure_ascii=False, indent=1),
                   encoding='utf-8')
    privado = ROOT / f'output/transbordo/respostas_{args.saida}.jsonl'
    privado.parent.mkdir(parents=True, exist_ok=True)
    privado.write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in respostas), encoding='utf-8')
    print()
    for m in modelos:
        print(m, json.dumps(resultados[m]['resumo'], ensure_ascii=False))
    print(f'\nrelatório: {rel}\nrespostas (fora do Git): {privado}')


if __name__ == '__main__':
    main()
