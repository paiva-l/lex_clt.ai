"""Página de avaliação do advogado para as 20 perguntas externas (ext_01 a ext_20), geração Qwen3 v3.5 no Kaggle.

Usa o mesmo modelo de página de scripts/montar_revisao_juiz_html.py (aprovada/reprovada, observação, nome do
revisor, marcações salvas no navegador e botão "Exportar marcações", que baixa um JSON).

Entrada: output/kaggle/geracao_externo_01_v3_5/ (saída do notebook lexia-geracao-qwen3-externo-01-v3-5 e o
dataset lexia-geracao-externo-01-v3-5-pedidos).
Saída: output/integracao/revisao_externo/avaliacao_respostas_externo_01.html (fora do Git).
Uso: python scripts/montar_revisao_externo_html.py
"""
from pathlib import Path
import json
import re
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

from montar_revisao_juiz_html import pagina_advogado

ORIGEM = ROOT / 'output/kaggle/geracao_externo_01_v3_5'
DESTINO = ROOT / 'output/integracao/revisao_externo'
TITULO = 'avaliacao_externo_01_marcacoes.json'


def ler_jsonl(caminho):
    return [json.loads(linha) for linha in caminho.read_text(encoding='utf-8').splitlines() if linha.strip()]


def fontes_da_redacao(pergunta_id, mensagens):
    """Separa os blocos [Fonte N] exatamente como o modelo os recebeu na redação."""
    usuario = next(m['content'] for m in mensagens if m['role'] == 'user')
    trecho = usuario.split('PERGUNTA DO USUÁRIO:')[0]
    linhas = []
    for numero, corpo in re.findall(r'\[Fonte (\d+)\]\n(.*?)(?=\n\[Fonte \d+\]\n|\Z)', trecho, re.S):
        campos = dict(re.findall(r'^(Tipo de fonte|Norma|Dispositivo|Precedente): (.*)$', corpo, re.M))
        texto = corpo.split('Texto da evidência:', 1)[-1].strip()
        if 'precedente' in campos.get('Tipo de fonte', ''):
            rotulo = 'Jurisprudência — ' + campos.get('Precedente', 'precedente do TST')
        else:
            norma = Path(campos.get('Norma', '')).stem.replace('-', ' ')
            rotulo = 'Legislação — ' + ' · '.join(x for x in (campos.get('Dispositivo'), norma) if x)
        linhas.append(dict(id=pergunta_id, fonte=int(numero), rotulo=rotulo, texto=texto))
    return linhas


def main():
    respostas = {r['pergunta_id']: r for r in ler_jsonl(ORIGEM / 'out/respostas.jsonl')}
    pedidos = ler_jsonl(ORIGEM / 'ds/pedidos.jsonl')
    tabela, fontes = [], []
    for ordem, p in enumerate(pedidos, 1):
        r = respostas[p['pergunta_id']]
        tabela.append(dict(id=p['pergunta_id'], ordem=ordem, acao=p['acao'], pergunta=p['pergunta_sanitizada'],
                           resposta=r['resposta'], referencia=''))
        fontes += fontes_da_redacao(p['pergunta_id'], r['mensagens_redacao'])
    tabela = pd.DataFrame(tabela)
    fontes = pd.DataFrame(fontes, columns=['id', 'fonte', 'rotulo', 'texto'])
    html = pagina_advogado(tabela, fontes, tabela[['ordem', 'id']], TITULO)
    DESTINO.mkdir(parents=True, exist_ok=True)
    arquivo = DESTINO / 'avaliacao_respostas_externo_01.html'
    arquivo.write_text(html, encoding='utf-8')
    print('página:', arquivo, f'({arquivo.stat().st_size / 1e6:.2f} MB)',
          f'· {len(tabela)} respostas · {len(fontes)} fontes')


if __name__ == '__main__':
    main()
