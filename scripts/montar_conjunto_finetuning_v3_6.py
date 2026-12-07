"""Conjunto do fine-tuning (SFT) do Qwen3 8B a partir da correção do advogado na v3.6 (2026-12-07).

Entrada de cada exemplo: as mensagens que o Qwen recebe na redação da v3.6 (pergunta + até 2 fontes), as mesmas que o
advogado viu na página de correção (scripts/montar_correcao_advogado_v3_6.py). Alvo: a resposta revisada.

Critérios (decididos pela Curadoria em 07/12/2026):
  - correta ou corrigida, com "fonte estava" sim ou em parte: entra se a resposta revisada passar no validador v3,
    citar [Fonte N] e não citar norma fora das fontes entre colchetes. Endereços de site (planalto.gov.br etc.) são
    retirados antes da conferência. As com "em parte" entram marcadas (campo fonte_estava), para treinar com ou sem elas;
  - sem_base: o alvo é a RESPOSTA_SEGURA do serviço; o texto do advogado vai para a lista do RAG;
  - corrigida com "fonte estava" não: fica fora do treino (problema de recuperação) e vai para a lista do RAG;
  - corrigida sem texto alterado, ou sem avaliação: fica pendente, para a Curadoria decidir.

NÃO publicar: as mensagens têm perguntas protegidas e trechos de decisões não anonimizados integralmente.
Saída (fora do Git): output/finetuning/sft_v3_6/{exemplos.jsonl, lista_rag.jsonl, revisao_curadoria.csv}
Resumo (no Git, só contagens e ids): reports/finetuning/conjunto_sft_v3_6.json
Uso:   python scripts/montar_conjunto_finetuning_v3_6.py [--correcao CAMINHO_DO_CSV]
"""
import argparse
import collections
import csv
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.integracao.geracao import RESPOSTA_SEGURA  # noqa: E402
from src.integracao.servico import avaliar  # noqa: E402

EFETIVOS = ROOT / 'output/kaggle/geracao_v3_6_insistencia_efetivos'
REVISAO = ROOT / 'output/integracao/revisao_advogado'
CORRECAO = REVISAO / 'correcao_advogado_v3_6_dr_evandro_pereira.csv'
DESTINO = ROOT / 'output/finetuning/sft_v3_6'
RESUMO = ROOT / 'reports/finetuning/conjunto_sft_v3_6.json'

SITE = re.compile(r'\s*\b(?:https?://\S+|www\.\S+|[\w.-]+\.(?:gov|jus|leg|org|com)\.br\S*)', re.I)
COLCHETE_FORA = re.compile(r'\[(?!Fonte \d+\])[^\]]{3,}\]')
CITA_FONTE = re.compile(r'\[Fonte \d+\]')


def ler(caminho):
    return [json.loads(l) for l in Path(caminho).read_text(encoding='utf-8').splitlines() if l.strip()]


def sha(texto):
    return hashlib.sha256(texto.encode('utf-8')).hexdigest()


def sem_sites(texto):
    linhas = [re.sub(r'[ \t]{2,}', ' ', SITE.sub('', l)).rstrip() for l in texto.strip().splitlines()]
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(linhas)).strip()


def motivos(pedido, texto):
    """Por que a resposta revisada não serve de alvo; lista vazia se serve."""
    m, codigos, _ = avaliar(dict(pedido, formato=None), texto, dict(done_reason='stop'))
    saida = [f'validador: {", ".join(c if isinstance(c, str) else c.get("codigo", "?") for c in codigos)}'] if m else []
    if not CITA_FONTE.search(texto):
        saida.append('não cita [Fonte N]')
    if COLCHETE_FORA.search(texto):
        saida.append('cita norma fora das fontes: ' + '; '.join(COLCHETE_FORA.findall(texto))[:200])
    return saida


def carregar():
    pedidos = {p['pergunta_id']: p for p in ler(EFETIVOS / 'dataset/pedidos.jsonl')}
    originais = {}
    for r in ler(EFETIVOS / 'resultados/respostas.jsonl'):
        if r['pedido_sha256'] != pedidos[r['pergunta_id']]['pedido_sha256']:
            raise SystemExit(f"{r['pergunta_id']}: a resposta não corresponde ao pedido (nada gravado)")
        originais[r['pergunta_id']] = (r.get('resposta') or '').strip()
    return pedidos, originais


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--correcao', type=Path, default=CORRECAO)
    args = ap.parse_args()
    pedidos, originais = carregar()
    controle = {c['pergunta_id']: c for c in json.loads((REVISAO / 'controle_correcao_v3_6.json').read_text(encoding='utf-8'))}
    linhas = list(csv.DictReader(args.correcao.open(encoding='utf-8-sig'), delimiter=';'))
    if {l['pergunta_id'] for l in linhas} != set(controle):
        raise SystemExit('a correção não tem as mesmas perguntas do controle (nada gravado)')

    exemplos, rag, revisao = [], [], []
    for l in linhas:
        pid, aval, fonte = l['pergunta_id'], l['avaliacao'].strip(), l['fonte_estava'].strip()
        p = pedidos[pid]
        if p['pedido_sha256'] != controle[pid]['pedido_sha256']:
            raise SystemExit(f'{pid}: o pedido mudou desde a página de correção (nada gravado)')
        texto = l['resposta_corrigida'].strip()
        base = dict(numero=int(l['numero']), pergunta_id=pid, avaliacao=aval or None, fonte_estava=fonte or None)
        if aval == 'sem_base' or fonte == 'nao':
            rag.append(dict(base, faltou=l['faltou'].strip(), observacao=l['observacao'].strip(),
                            fontes_recebidas=controle[pid]['fontes'], resposta_advogado=texto))
        if aval == 'sem_base':
            alvo, origem = RESPOSTA_SEGURA, 'recusa_padrao'
        elif fonte == 'nao':
            continue
        elif not aval or (aval == 'corrigida' and texto == originais[pid]):
            revisao.append(dict(base, motivo='sem avaliação' if not aval else 'marcada como corrigida, mas o texto não mudou',
                                resposta=texto))
            continue
        else:
            tinha_site = bool(SITE.search(texto))
            limpo = sem_sites(texto) if tinha_site else texto
            problemas = motivos(p, limpo)
            if problemas:
                revisao.append(dict(base, motivo=' | '.join(problemas), resposta=texto))
                continue
            alvo, origem = limpo, 'advogado_sem_sites' if tinha_site else 'advogado'
        exemplos.append(dict(base, bases=controle[pid]['bases'], origem_alvo=origem, pedido_sha256=p['pedido_sha256'],
                             alvo_sha256=sha(alvo), mensagens=p['mensagens'] + [dict(role='assistant', content=alvo)]))

    DESTINO.mkdir(parents=True, exist_ok=True)
    for nome, itens in (('exemplos.jsonl', exemplos), ('lista_rag.jsonl', rag)):
        with (DESTINO / nome).open('w', encoding='utf-8', newline='\n') as f:
            for e in itens:
                f.write(json.dumps(e, ensure_ascii=False) + '\n')
    with (DESTINO / 'revisao_curadoria.csv').open('w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['numero', 'pergunta_id', 'avaliacao', 'fonte_estava', 'motivo', 'resposta'],
                           delimiter=';')
        w.writeheader()
        w.writerows(revisao)

    resumo = dict(
        data='2026-12-07', versao='v3.6', revisor='advogado (correção de 04/12/2026)',
        entrada=dict(correcao_sha256=sha(args.correcao.read_text(encoding='utf-8-sig')), perguntas=len(linhas)),
        criterios=__doc__.split('Critérios')[1].split('NÃO publicar')[0].strip(),
        exemplos=dict(total=len(exemplos),
                      por_origem_alvo=dict(collections.Counter(e['origem_alvo'] for e in exemplos)),
                      por_fonte_estava=dict(collections.Counter(e['fonte_estava'] or '-' for e in exemplos)),
                      ids=[e['pergunta_id'] for e in exemplos]),
        lista_rag=dict(total=len(rag), ids=[r['pergunta_id'] for r in rag]),
        revisao_curadoria=dict(total=len(revisao), itens=[dict(pergunta_id=r['pergunta_id'], motivo=r['motivo']) for r in revisao]),
    )
    RESUMO.parent.mkdir(parents=True, exist_ok=True)
    RESUMO.write_text(json.dumps(resumo, indent=1, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f'{len(exemplos)} exemplos {resumo["exemplos"]["por_origem_alvo"]} {resumo["exemplos"]["por_fonte_estava"]}')
    print(f'lista do RAG: {len(rag)} · para a Curadoria revisar: {len(revisao)}')
    print(f'saída: {DESTINO.relative_to(ROOT)} · resumo: {RESUMO.relative_to(ROOT)}')


if __name__ == '__main__':
    main()
