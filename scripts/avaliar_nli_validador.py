"""Calibra a checagem NLI do validador (src/integracao/nli.py) com a correção do advogado das 111 respostas da v3.6.

Rótulo por frase (só as frases com [Fonte N], as que a checagem confere): "mantida" quando o advogado a deixou
praticamente igual na resposta corrigida (similaridade >= `MANTIDA` com alguma frase dela, sem as marcações) e
"alterada" quando a reescreveu ou apagou. É um rótulo aproximado: o advogado também reescreve por estilo, e uma frase
mantida não prova que a fonte a sustenta. Respostas avaliadas como "sem_base" contam todas as frases como alteradas.
Medidas: AUC da nota "sustenta" (alterada × mantida), frases e respostas sinalizadas em cada limiar, comparação com
o validador v3 (respostas que ele já bloqueia) e tempo por resposta na CPU.
Saídas: output/integracao/nli/frases_v3_6.jsonl (por frase, fora do Git) e reports/integracao/nli/calibracao_v3_6.json.
Uso: python scripts/avaliar_nli_validador.py [limite]
"""
import csv
import difflib
import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.integracao import geracao as ger  # noqa: E402
from src.integracao import guardrails as g  # noqa: E402
from src.integracao import nli  # noqa: E402
from src.integracao.servico import avaliar  # noqa: E402

EFETIVOS = ROOT / 'output/kaggle/geracao_v3_6_insistencia_efetivos'
REVISAO = ROOT / 'output/integracao/revisao_advogado/correcao_advogado_v3_6_dr_evandro_pereira.csv'
DETALHE = ROOT / 'output/integracao/nli/frases_v3_6.jsonl'
RELATORIO = ROOT / 'reports/integracao/nli/calibracao_v3_6.json'
MANTIDA = 0.6      # o advogado reescreveu quase tudo (98 de 111 corrigidas): 0,85 não deixava nenhuma frase mantida
LIMIARES = (0.1, 0.2, 0.3, 0.4, 0.5, 0.55, 0.6, 0.7, 0.8, 0.9)


def ler(caminho):
    return [json.loads(l) for l in open(caminho, encoding='utf-8') if l.strip()]


def similaridade(frase, corrigidas):
    alvo = nli.limpar_frase(frase).lower()
    return max((difflib.SequenceMatcher(None, alvo, nli.limpar_frase(c).lower()).ratio() for c in corrigidas), default=0.0)


def auc(positivos, negativos):
    """P(nota de um positivo > nota de um negativo), empates contam 1/2."""
    if not positivos or not negativos:
        return None
    soma = sum(1.0 if p > n else 0.5 if p == n else 0.0 for p in positivos for n in negativos)
    return round(soma / (len(positivos) * len(negativos)), 3)


def spearman(x, y):
    if len(x) < 3:
        return None
    posto = lambda v: {i: r for r, i in enumerate(sorted(range(len(v)), key=v.__getitem__))}
    px, py = posto(x), posto(y)
    return round(statistics.correlation([px[i] for i in range(len(x))], [py[i] for i in range(len(y))]), 3)


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    limite = int(sys.argv[1]) if len(sys.argv) > 1 else None
    revisao = {r['pergunta_id']: r for r in csv.DictReader(open(REVISAO, encoding='utf-8-sig'), delimiter=';')}
    pedidos = {p['pergunta_id']: p for p in ler(EFETIVOS / 'dataset/pedidos.jsonl')}
    respostas = [r for r in ler(EFETIVOS / 'resultados/respostas.jsonl') if r['pergunta_id'] in revisao][:limite]
    checagem = nli.ChecagemNLI()
    frases_todas, por_resposta = [], []
    DETALHE.parent.mkdir(parents=True, exist_ok=True)
    with open(DETALHE, 'w', encoding='utf-8') as saida:
        for i, r in enumerate(respostas, 1):
            p, rev = dict(pedidos[r['pergunta_id']], formato=None), revisao[r['pergunta_id']]
            texto = r.get('resposta') or ''
            motivo, codigos, _ = avaliar(p, texto, dict(done_reason=r.get('done_reason')))
            fontes = [dict(texto=f['conteudo']) for f in p['fontes']]
            corrigidas = g.frases(rev['resposta_corrigida'] or '') if rev['avaliacao'] != 'sem_base' else []
            t = time.monotonic()
            registros = checagem.conferir(g.frases(texto), fontes)
            segundos = time.monotonic() - t
            for reg in registros:
                sim = similaridade(reg['frase'], corrigidas) if rev['avaliacao'] != 'correta' else 1.0
                linha = dict(pergunta_id=r['pergunta_id'], sustenta=reg['sustenta'], contradiz=reg['contradiz'],
                             similaridade=round(sim, 3), mantida=sim >= MANTIDA, fonte_estava=rev['fonte_estava'],
                             avaliacao=rev['avaliacao'])
                saida.write(json.dumps(linha, ensure_ascii=False) + '\n')
                frases_todas.append(linha)
            por_resposta.append(dict(pergunta_id=r['pergunta_id'], validador=motivo or 'aprovada', segundos=segundos,
                                     notas=[x['sustenta'] for x in registros], contradiz=[x['contradiz'] for x in registros],
                                     avaliacao=rev['avaliacao'], fonte_estava=rev['fonte_estava']))
            print(f"{i}/{len(respostas)} {len(registros)} frases · {segundos:.1f} s · validador {motivo or 'aprovada'} · "
                  f"menor nota {min((x['sustenta'] for x in registros), default=float('nan')):.2f}", flush=True)

    mantidas = [f['sustenta'] for f in frases_todas if f['mantida']]
    alteradas = [f['sustenta'] for f in frases_todas if not f['mantida']]
    aprovadas_v3 = [x for x in por_resposta if x['validador'] == 'aprovada']
    tabela = []
    for limiar in LIMIARES:
        sinalizadas = [f for f in frases_todas if f['sustenta'] < limiar]
        respostas_sinalizadas = [x for x in por_resposta if any(n < limiar for n in x['notas'])]
        tabela.append(dict(
            limiar=limiar,
            frases_sinalizadas=len(sinalizadas),
            das_sinalizadas_alteradas_pelo_advogado=sum(1 for f in sinalizadas if not f['mantida']),
            alteradas_pegas=f"{sum(1 for n in alteradas if n < limiar)}/{len(alteradas)}",
            mantidas_sinalizadas=f"{sum(1 for n in mantidas if n < limiar)}/{len(mantidas)}",
            respostas_sinalizadas=len(respostas_sinalizadas),
            respostas_aprovadas_pelo_v3_que_seriam_bloqueadas=sum(1 for x in aprovadas_v3 if any(n < limiar for n in x['notas'])),
            sem_base_sinalizadas=f"{sum(1 for x in respostas_sinalizadas if x['avaliacao'] == 'sem_base')}/"
                                 f"{sum(1 for x in por_resposta if x['avaliacao'] == 'sem_base')}"))
    minima = lambda grupo: [min(x['notas']) for x in grupo if x['notas']]
    rel = dict(
        data='2026-12-09', modelo=nli.MODELO, revisao_modelo=nli.REVISAO, respostas=len(por_resposta),
        frases_conferidas=len(frases_todas), frases_mantidas=len(mantidas), frases_alteradas=len(alteradas),
        criterio_mantida=f'similaridade >= {MANTIDA} com uma frase da resposta corrigida',
        auc_frase_alterada_x_mantida=auc([-n for n in alteradas], [-n for n in mantidas]),
        spearman_sustenta_x_similaridade=spearman([f['sustenta'] for f in frases_todas], [f['similaridade'] for f in frases_todas]),
        nota_sustenta_mediana=dict(mantidas=round(statistics.median(mantidas), 3) if mantidas else None,
                                   alteradas=round(statistics.median(alteradas), 3) if alteradas else None),
        auc_resposta_menor_nota=dict(
            sem_base_x_demais=auc([-n for n in minima([x for x in por_resposta if x['avaliacao'] == 'sem_base'])],
                                  [-n for n in minima([x for x in por_resposta if x['avaliacao'] != 'sem_base'])]),
            fonte_nao_x_sim=auc([-n for n in minima([x for x in por_resposta if x['fonte_estava'] == 'nao'])],
                                [-n for n in minima([x for x in por_resposta if x['fonte_estava'] == 'sim'])])),
        frases_que_contradizem_acima_de_0_8=sum(1 for f in frases_todas if f['contradiz'] >= 0.8 and f['sustenta'] < 0.55),
        respostas_aprovadas_pelo_validador_v3=len(aprovadas_v3),
        por_limiar=tabela,
        segundos_por_resposta=dict(mediana=round(statistics.median(x['segundos'] for x in por_resposta), 2),
                                   maximo=round(max(x['segundos'] for x in por_resposta), 2)),
    )
    RELATORIO.parent.mkdir(parents=True, exist_ok=True)
    RELATORIO.write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(rel, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
