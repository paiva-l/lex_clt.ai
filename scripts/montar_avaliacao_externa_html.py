"""Página do advogado para um conjunto externo de perguntas respondido pela v3.5 (2026-11-24).

Mesmo formato de `output/integracao/revisao_juiz/avaliacao_respostas_lexia.html` (`pagina_advogado` em
scripts/montar_revisao_juiz_html.py): pergunta, resposta, fontes, botões aprovada/reprovada, observação, nome do
revisor e "Exportar marcações". As perguntas ficam na ordem do arquivo de entrada.

Resposta de cada pergunta: a da segunda passada, quando houve (output/kaggle/<nome>_v3_5_efetivos_revisao), senão a
da geração (output/kaggle/<nome>_v3_5_efetivos). Perguntas sem LLM (guardrail de entrada) mostram a resposta fixa.
As fontes mostradas são as que o assistente recebeu na redação (no máximo 2).

Saída (fora do Git): output/integracao/revisao_advogado/avaliacao_respostas_<nome>.html e controle_<nome>.json
Uso:   python scripts/montar_avaliacao_externa_html.py --nome externo_01
"""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / 'scripts'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from src.integracao import geracao as ger, guardrails as g  # noqa: E402
from montar_revisao_juiz_html import pagina_advogado  # noqa: E402

ROTULO_BASE = {'legislacao': 'Legislação', 'jurisprudencia': 'Jurisprudência', 'precedentes': 'Precedentes do TST'}


def ler(c):
    c = Path(c)
    return [json.loads(l) for l in c.read_text(encoding='utf-8').splitlines() if l.strip()] if c.exists() else []


def rotulo(f):
    if f['fonte'] == 'legislacao':
        nome = ' '.join(x for x in (f.get('caminho_relativo'), f.get('artigo_ref')) if x)
    elif f['fonte'] == 'precedentes':
        nome = f.get('nome_citacao') or f['unidade']
    else:
        nome = ' '.join(x for x in (f.get('tribunal'), 'processo', f.get('processo')) if x)
    return f"{ROTULO_BASE.get(f['fonte'], 'Legislação')} — {nome}"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--nome', required=True)
    args = ap.parse_args()
    base = ROOT / 'output/kaggle'
    originais = ler(base / f'{args.nome}_v3/dataset/pedidos.jsonl')
    ef_p = {p['pergunta_id']: p for p in ler(base / f'{args.nome}_v3_5_efetivos/dataset/pedidos.jsonl')}
    ef_r = {r['pergunta_id']: r for r in ler(base / f'{args.nome}_v3_5_efetivos/resultados/respostas.jsonl')}
    rv_p = {p['pergunta_id']: p for p in ler(base / f'{args.nome}_v3_5_efetivos_revisao/dataset/pedidos.jsonl')}
    rv_r = {r['pergunta_id']: r for r in ler(base / f'{args.nome}_v3_5_efetivos_revisao/resultados/respostas.jsonl')}
    linhas, fontes, controle = [], [], []
    for ordem, o in enumerate(originais, 1):
        pid = o['pergunta_id']
        if not o.get('precisa_llm'):
            p, resposta, passada = o, o.get('resposta_fixa') or '', 0
        elif pid in rv_r:
            p, resposta, passada = rv_p[pid], rv_r[pid]['resposta'] or '', 2
            assert rv_r[pid]['pedido_sha256'] == p['pedido_sha256'], pid
        elif pid in ef_r:
            p, resposta, passada = ef_p[pid], ef_r[pid]['resposta'] or '', 1
            assert ef_r[pid]['pedido_sha256'] == p['pedido_sha256'], pid
        else:
            raise SystemExit(f'{pid}: sem resposta da geração (nada gravado)')
        aprovada, bloqueantes = True, []
        if passada:
            s = ger.revisar(dict(p, versao_prompt='v3'), resposta)
            aprovada, bloqueantes = s.aprovada, sorted({a['codigo'] for a in s.alertas} & g.BLOQUEANTES_V3)
        linhas.append(dict(ordem=ordem, id=pid, acao=o['acao'], pergunta=o['pergunta_sanitizada'], resposta=resposta,
                           referencia=''))
        for n, f in enumerate(p.get('fontes') or [], 1):
            fontes.append(dict(id=pid, fonte=n, rotulo=rotulo(f), texto=f['conteudo']))
        controle.append(dict(ordem=ordem, pergunta_id=pid, acao=o['acao'], passada=passada,
                             aprovada_pelo_validador=aprovada, bloqueantes=bloqueantes,
                             fontes=[f['unidade'] for f in p.get('fontes') or []]))
    tabela = pd.DataFrame(linhas)
    fontes = pd.DataFrame(fontes, columns=['id', 'fonte', 'rotulo', 'texto'])
    destino = ROOT / 'output/integracao/revisao_advogado'
    destino.mkdir(parents=True, exist_ok=True)
    arquivo = destino / f'avaliacao_respostas_{args.nome}.html'
    arquivo.write_text(pagina_advogado(tabela, fontes, tabela[['ordem', 'id']],
                                       f'avaliacao_respostas_{args.nome}_marcacoes.json'), encoding='utf-8')
    (destino / f'controle_{args.nome}.json').write_text(json.dumps(controle, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f'{len(tabela)} respostas · segunda passada: {sum(c["passada"] == 2 for c in controle)} · bloqueadas pelo validador: '
          f'{[c["pergunta_id"] for c in controle if not c["aprovada_pelo_validador"]]} · sem LLM: '
          f'{[c["pergunta_id"] for c in controle if c["passada"] == 0]}')
    print('página:', arquivo.relative_to(ROOT))


if __name__ == '__main__':
    main()
