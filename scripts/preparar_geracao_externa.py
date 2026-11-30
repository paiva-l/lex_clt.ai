"""Prepara um conjunto externo de perguntas para a versão congelada v3.5 (2026-11-24).

Cada pergunta passa pelo mesmo caminho da v3.5: guardrail de entrada, busca nas 3 bases (`Configuracao()` padrão:
3 artigos, 3 decisões, 3 precedentes; legislação `VERSAO_LEGISLACAO`), prompt v3 e o complemento do pedido (fatos
extraídos, intenção de cálculo, nota de caso concreto). Depois, `scripts/preparar_geracao_v3_4.py --escolha v3.5`
transforma os pedidos em duas etapas (escolha de até 2 fontes e redação), como na v3.5.

Entrada: um arquivo JSONL com `pergunta_id` e `pergunta` (uma por linha) ou um .txt com uma pergunta por linha
         (os identificadores viram <prefixo>_01, <prefixo>_02...).
Saída (fora do Git): output/kaggle/<nome>_v3/dataset/pedidos.jsonl (pedidos de uma etapa, base da conversão)
Uso:   python scripts/preparar_geracao_externa.py --perguntas output/externo/perguntas.txt --nome externo_01
       python scripts/preparar_geracao_v3_4.py --origem externo_01_v3 --destino externo_01_v3_5 --escolha v3.5
"""
import argparse
import hashlib
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.integracao.context_window import ContextWindowExceeded  # noqa: E402
from src.integracao.geracao import MODELO_GERACAO, OPCOES_GERACAO, montar_pedido  # noqa: E402
from src.integracao.recuperacao import VERSAO_LEGISLACAO, Configuracao, Recuperador  # noqa: E402
from src.storage.pgvector_store import load_database_url  # noqa: E402


def ler_perguntas(caminho, prefixo):
    caminho = Path(caminho)
    linhas = [l.strip() for l in caminho.read_text(encoding='utf-8').splitlines() if l.strip()]
    if caminho.suffix == '.jsonl':
        return [json.loads(l) for l in linhas]
    linhas = [l.strip('"“”') for l in linhas]
    return [dict(pergunta_id=f'{prefixo}_{i:02d}', pergunta=l) for i, l in enumerate(linhas, 1)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--perguntas', required=True)
    ap.add_argument('--nome', required=True, help='nome do conjunto, por exemplo externo_01')
    ap.add_argument('--data-atual', default=date.today().isoformat())
    args = ap.parse_args()
    perguntas = ler_perguntas(args.perguntas, 'ext')
    ids = [q['pergunta_id'] for q in perguntas]
    if len(set(ids)) != len(ids):
        raise SystemExit('identificadores repetidos (nada gravado)')
    rec = Recuperador(load_database_url(ROOT / '.env.pgvector.local'), device='cpu', carregar_reranker=True)
    config, pedidos, acima = Configuracao(), [], []
    try:
        for q in perguntas:
            # Como na v3.3 (juris_011): se não couber na janela, sai um precedente de cada vez (3, 2, 1, 0).
            p, precedentes = None, config.entrega_por_fonte['precedentes']
            for n in range(precedentes, -1, -1):
                cfg = Configuracao(entrega_por_fonte={**config.entrega_por_fonte, 'precedentes': n})
                try:
                    p = montar_pedido(q['pergunta_id'], q['pergunta'], rec, cfg, versao_prompt='v3', data_atual=args.data_atual)
                    break
                except ContextWindowExceeded as erro:
                    excedeu = erro.budget.estimated_input_tokens
            if p is None:
                acima.append(f"{q['pergunta_id']} ({excedeu})")
                continue
            if n < precedentes:
                p['precedentes_reduzidos'] = dict(de=precedentes, para=n, motivo='janela de contexto')
            p.update(origem=args.nome, tipo=None, modelo=MODELO_GERACAO, opcoes=OPCOES_GERACAO, versao_prompt='v3',
                     versao_legislacao=VERSAO_LEGISLACAO, data_atual=args.data_atual,
                     pergunta_sha256=hashlib.sha256(q['pergunta'].encode('utf-8')).hexdigest())
            pedidos.append(p)
            print(q['pergunta_id'], p['acao'], [f['fonte'][:3] for f in p['fontes']], flush=True)
    finally:
        rec.fechar()
    if acima:
        raise SystemExit(f'pedidos acima da janela de contexto (nada gravado): {acima}')
    destino = ROOT / 'output/kaggle' / f'{args.nome}_v3' / 'dataset'
    destino.mkdir(parents=True, exist_ok=True)
    with (destino / 'pedidos.jsonl').open('w', encoding='utf-8', newline='\n') as f:
        for p in pedidos:
            f.write(json.dumps(p, ensure_ascii=False) + '\n')
    print(f"{len(pedidos)} pedidos ({sum(p['precisa_llm'] for p in pedidos)} com LLM) · data atual {args.data_atual} ·",
          destino.relative_to(ROOT))


if __name__ == '__main__':
    main()
