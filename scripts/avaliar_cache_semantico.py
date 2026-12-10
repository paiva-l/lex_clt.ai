"""Calibra o limiar do cache semântico (src/integracao/cache_semantico.py) com perguntas reais (2026-12-10).

Três medições:
  1. Fidelidade: uma pergunta servida pelo cache gera o mesmo pedido (mesmo `pedido_sha256`) que a busca completa.
  2. Paráfrases e armadilhas escritas aqui: pares com o mesmo sentido (devem acertar) e pares quase iguais com outra
     norma aplicável (não podem acertar); as fontes da busca completa de cada lado também são comparadas.
  3. As 111 perguntas curadas + as 120 novas, na ordem em que chegariam: quantas acertariam o cache em cada limiar e,
     para os pares acima de 0,85 de similaridade, quanto as fontes da busca completa coincidem (as que o cache
     reaproveitaria × as que a busca entregaria).
Saídas: output/integracao/cache_semantico/pares.jsonl (por par, fora do Git) e
reports/integracao/cache_semantico/calibracao.json (só números).
"""
import json
import statistics
import sys
import time
from datetime import date
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.integracao import cache_semantico as cs  # noqa: E402

EFETIVOS = ROOT / 'output/kaggle/geracao_v3_6_insistencia_efetivos/dataset/pedidos.jsonl'
NOVAS = ROOT / 'output/integracao/perguntas_novas/perguntas.jsonl'
DETALHE = ROOT / 'output/integracao/cache_semantico/pares.jsonl'
RELATORIO = ROOT / 'reports/integracao/cache_semantico/calibracao.json'
LIMIARES = (0.85, 0.88, 0.9, 0.92, 0.94, 0.95, 0.96, 0.97, 0.98)
LIMITE_PARES_BUSCA = 40

PARAFRASES = [
    ('Tenho direito a hora extra?', 'Eu tenho direito a receber horas extras?'),
    ('Quantos dias de férias eu tenho por ano?', 'Quantos dias de férias o trabalhador tem direito por ano?'),
    ('Quando o 13º salário deve ser pago?', 'Qual o prazo para pagar o décimo terceiro salário?'),
    ('O que é aviso prévio?', 'O que significa aviso prévio?'),
    ('Qual o prazo para a empresa pagar a rescisão?', 'Em quantos dias a empresa tem que pagar as verbas rescisórias?'),
    ('Posso ser demitido durante as férias?', 'A empresa pode me demitir enquanto estou de férias?'),
    ('O que é adicional noturno?', 'O que significa adicional noturno?'),
    ('A empresa pode descontar o vale-transporte do salário?', 'O vale-transporte pode ser descontado do meu salário?'),
    ('Quanto tempo de intervalo para almoço eu tenho direito?', 'Qual o intervalo de almoço que a lei garante?'),
    ('O que é FGTS?', 'O que significa FGTS?'),
]
ARMADILHAS = [
    ('Tenho direito a hora extra?', 'Empregada doméstica tem direito a hora extra?'),
    ('Fui demitido sem justa causa, tenho direito à multa do FGTS?', 'Fui demitido por justa causa, tenho direito à multa do FGTS?'),
    ('Quem pede demissão recebe seguro-desemprego?', 'Quem é demitido sem justa causa recebe seguro-desemprego?'),
    ('Trabalho 6 horas por dia, tenho direito a intervalo?', 'Trabalho 8 horas por dia, tenho direito a intervalo?'),
    ('Posso ser demitida?', 'Posso ser demitida estando grávida?'),
    ('Aprendiz tem direito a férias?', 'Estagiário tem direito a férias?'),
    ('Trabalhador rural tem direito a adicional noturno?', 'Trabalhador urbano tem direito a adicional noturno?'),
    ('Qual o prazo de prescrição para entrar com ação trabalhista?', 'Qual o prazo para recorrer de uma sentença trabalhista?'),
]


def ler(caminho):
    return [json.loads(l) for l in open(caminho, encoding='utf-8') if l.strip()]


def jaccard(a, b):
    return round(len(a & b) / len(a | b), 3) if a | b else 1.0


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    from src.integracao.recuperacao import Configuracao, Recuperador
    from src.integracao.servico import montar_pedido_servico
    from src.storage.pgvector_store import load_database_url

    rec = Recuperador(load_database_url(ROOT / '.env.pgvector.local'), device='cpu', carregar_reranker=True)
    config = Configuracao()
    hoje = date.today().isoformat()
    buscas = {}

    def fontes(pergunta):
        if pergunta not in buscas:
            entregues, _ = rec.buscar(pergunta, config)
            buscas[pergunta] = {(u['fonte'], u['unidade']) for u in entregues}
        return buscas[pergunta]

    # 1. Fidelidade
    pergunta = PARAFRASES[0][0]
    t = time.monotonic()
    direto = montar_pedido_servico(pergunta, rec, config, hoje)
    seg_rag = time.monotonic() - t
    proxy = cs.RecuperadorComCache(rec, cs.CacheSemantico(':memory:'))
    montar_pedido_servico(pergunta, proxy, config, hoje)
    t = time.monotonic()
    do_cache = montar_pedido_servico(pergunta, proxy, config, hoje)
    seg_cache = time.monotonic() - t
    fidelidade = dict(mesmo_pedido=direto['escolha']['mensagens'] == do_cache['escolha']['mensagens'],
                      acerto=proxy.ultimo['acerto'], segundos_rag=round(seg_rag, 1), segundos_cache=round(seg_cache, 2))
    print('fidelidade', fidelidade, flush=True)

    DETALHE.parent.mkdir(parents=True, exist_ok=True)
    detalhe = open(DETALHE, 'w', encoding='utf-8')

    # 2. Paráfrases e armadilhas
    def par(a, b, grupo):
        va, vb = rec.vetor(a), rec.vetor(b)
        linha = dict(grupo=grupo, similaridade=round(float(va @ vb), 4), mesma_assinatura=cs.assinatura(a) == cs.assinatura(b),
                     fontes_iguais=jaccard(fontes(a), fontes(b)))
        detalhe.write(json.dumps(dict(linha, a=a, b=b), ensure_ascii=False) + '\n')
        print(grupo, linha, flush=True)
        return linha
    paraf = [par(a, b, 'parafrase') for a, b in PARAFRASES]
    armad = [par(a, b, 'armadilha') for a, b in ARMADILHAS]

    # 3. Perguntas reais, na ordem de chegada (as perguntas protegidas não saem de output/)
    perguntas = [p['pergunta_sanitizada'] for p in ler(EFETIVOS) if p.get('precisa_llm')] + [p['pergunta'] for p in ler(NOVAS)]
    vetores = np.stack([rec.vetor(p) for p in perguntas])
    assin = [cs.assinatura(p) for p in perguntas]
    sims = vetores @ vetores.T
    acertos = {}
    for limiar in LIMIARES:
        so_vetor = sum(1 for i in range(1, len(perguntas)) if sims[i, :i].max() >= limiar)
        com_assin = sum(1 for i in range(1, len(perguntas))
                        if any(sims[i, j] >= limiar and assin[i] == assin[j] for j in range(i)))
        acertos[str(limiar)] = dict(so_similaridade=so_vetor, com_assinatura=com_assin)
    pares = sorted(((float(sims[i, j]), j, i) for i in range(len(perguntas)) for j in range(i) if sims[i, j] >= 0.85),
                   reverse=True)[:LIMITE_PARES_BUSCA]
    reais = []
    for s, j, i in pares:
        linha = dict(grupo='real', similaridade=round(s, 4), mesma_assinatura=assin[i] == assin[j],
                     fontes_iguais=jaccard(fontes(perguntas[i]), fontes(perguntas[j])))
        detalhe.write(json.dumps(dict(linha, i=i, j=j), ensure_ascii=False) + '\n')
        reais.append(linha)
        print('real', linha, flush=True)
    detalhe.close()
    rec.fechar()

    def faixa(linhas, minimo, assinatura_igual=True):
        sel = [l for l in linhas if l['similaridade'] >= minimo and (l['mesma_assinatura'] or not assinatura_igual)]
        return dict(pares=len(sel), fontes_iguais_media=round(statistics.mean(l['fontes_iguais'] for l in sel), 3) if sel else None)

    rel = dict(
        data='2026-12-10', perguntas_reais=len(perguntas), fidelidade=fidelidade,
        parafrases=dict(pares=len(paraf), similaridade=sorted(l['similaridade'] for l in paraf),
                        mesma_assinatura=sum(l['mesma_assinatura'] for l in paraf),
                        fontes_iguais_media=round(statistics.mean(l['fontes_iguais'] for l in paraf), 3),
                        acertariam={str(x): sum(1 for l in paraf if l['similaridade'] >= x and l['mesma_assinatura'])
                                    for x in LIMIARES}),
        armadilhas=dict(pares=len(armad), similaridade=sorted(l['similaridade'] for l in armad),
                        barradas_pela_assinatura=sum(not l['mesma_assinatura'] for l in armad),
                        fontes_iguais_media=round(statistics.mean(l['fontes_iguais'] for l in armad), 3),
                        acertariam={str(x): sum(1 for l in armad if l['similaridade'] >= x and l['mesma_assinatura'])
                                    for x in LIMIARES}),
        acertos_nas_perguntas_reais=acertos,
        pares_reais_acima_de_0_85={str(x): faixa(reais, x) for x in (0.85, 0.9, 0.95)},
        pares_reais_acima_de_0_85_sem_assinatura={str(x): faixa(reais, x, False) for x in (0.85, 0.9, 0.95)},
    )
    RELATORIO.parent.mkdir(parents=True, exist_ok=True)
    RELATORIO.write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(rel, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
