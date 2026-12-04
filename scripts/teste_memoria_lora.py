"""Teste de memória antes do fine-tuning do Qwen3 8B: LoRA em BF16 cabe ou é preciso QLoRA? (2026-12-03)

  python scripts/teste_memoria_lora.py preparar   # dataset e kernel em output/kaggle/teste_memoria_lora/
  (kaggle datasets create e kaggle kernels push, pelo PowerShell com caminhos absolutos)
  python scripts/teste_memoria_lora.py importar   # lê resultados/resultados.json e grava reports/finetuning/

Os exemplos são reais e juntam trechos de mais de uma base (legislação, precedentes, jurisprudência):
  - redacao: a entrada que o Qwen recebe ao responder na v3.6 (pergunta + as até 2 fontes escolhidas), com a resposta
    da v3.6 como alvo. Só o tamanho da resposta importa aqui; no SFT, o alvo será a resposta revisada.
  - escolha: a pergunta com todos os trechos recuperados (a entrada da etapa de escolha), com a mesma resposta. É o
    caso de estresse, se um dia o treino usar todos os trechos.
O kernel (scripts/kaggle/teste_memoria_lora.py) escolhe mediana, p95 e máximo pelos tokens do próprio Qwen.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KAGGLE = ROOT / 'output/kaggle'
PASTA = KAGGLE / 'teste_memoria_lora'
USUARIO = 'laisapaiva93'
NOME = 'lexia-teste-memoria-lora'
CONJUNTOS = (('geracao_v3_6_insistencia_efetivos', 'geracao_v3_5'), ('externo_01_v3_6_insistencia_efetivos', 'externo_01_v3_5'))


def ler(caminho):
    return [json.loads(l) for l in Path(caminho).read_text(encoding='utf-8').splitlines() if l.strip()]


def bases(fontes):
    return sorted({f['fonte'] for f in fontes})


def preparar(_args):
    exemplos = []
    for efetivos, origem in CONJUNTOS:
        pedidos = {p['pergunta_id']: p for p in ler(KAGGLE / efetivos / 'dataset/pedidos.jsonl')}
        escolha = {p['pergunta_id']: p for p in ler(KAGGLE / origem / 'dataset/pedidos.jsonl') if p.get('precisa_llm')}
        for r in ler(KAGGLE / efetivos / 'resultados/respostas.jsonl'):
            p, resposta = pedidos[r['pergunta_id']], r.get('resposta')
            if not resposta:
                continue
            if len(bases(p['fontes'])) > 1:
                exemplos.append(dict(pergunta_id=p['pergunta_id'], etapa='redacao', bases=bases(p['fontes']),
                                     mensagens=p['mensagens'], resposta=resposta))
            e = escolha.get(p['pergunta_id'])
            if e and len(bases(e['fontes'])) > 1:
                exemplos.append(dict(pergunta_id=p['pergunta_id'], etapa='escolha', bases=bases(e['fontes']),
                                     mensagens=e['escolha']['mensagens'], resposta=resposta))
    dataset, kernel = PASTA / 'dataset', PASTA / 'kernel'
    for pasta in (dataset, kernel):
        pasta.mkdir(parents=True, exist_ok=True)
    with (dataset / 'exemplos.jsonl').open('w', encoding='utf-8', newline='\n') as f:
        for e in exemplos:
            f.write(json.dumps(e, ensure_ascii=False) + '\n')
    (dataset / 'dataset-metadata.json').write_text(json.dumps(dict(
        title=f'{NOME}-exemplos', id=f'{USUARIO}/{NOME}-exemplos', licenses=[dict(name='unknown')],
        description='Exemplos privados do LexIA para o teste de memória do fine-tuning (pergunta, trechos e resposta). '
                    'Contém trechos de decisões não anonimizados integralmente; não redistribuir.'), indent=2), encoding='utf-8')
    shutil.copy(ROOT / 'scripts/kaggle/teste_memoria_lora.py', kernel / 'teste_memoria_lora.py')
    (kernel / 'kernel-metadata.json').write_text(json.dumps(dict(
        id=f'{USUARIO}/{NOME}', title=NOME, code_file='teste_memoria_lora.py', language='python', kernel_type='script',
        is_private=True, enable_gpu=True, enable_tpu=False, enable_internet=True, machine_shape='NvidiaTeslaT4',
        dataset_sources=[f'{USUARIO}/{NOME}-exemplos'], competition_sources=[], kernel_sources=[], model_sources=[]),
        indent=2), encoding='utf-8')
    por_etapa = {}
    for e in exemplos:
        por_etapa[e['etapa']] = por_etapa.get(e['etapa'], 0) + 1
    print(f'{len(exemplos)} exemplos com mais de uma base: {por_etapa} · {PASTA.relative_to(ROOT)}')


def importar(_args):
    r = json.loads((PASTA / 'resultados/resultados.json').read_text(encoding='utf-8'))
    destino = ROOT / 'reports/finetuning/teste_memoria_lora.json'
    destino.parent.mkdir(parents=True, exist_ok=True)
    for c in r['configs']:                      # sem a pilha de erro no relatório
        for caso in c['casos']:
            caso.pop('detalhe', None)
    destino.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding='utf-8')
    print('GPUs:', r['gpus'], '· BF16 nativo:', r['bf16_suportado_nativo'], '· versões:', r['versoes'])
    print('tokens (Qwen):', r['tokens_qwen'])
    for c in r['configs']:
        print(f"\n{c['config']}: pesos {c.get('memoria_pesos')} {c.get('erro_carga') or ''}")
        for caso in c['casos']:
            mem = ' / '.join(f"{m['pico_reservada_gib']}" for m in caso.get('memoria') or [])
            print(f"  {caso['caso']:<32} {caso['tokens']:>6} tok  cabe={caso['cabe']}  pico reservado GiB por GPU: {mem}"
                  f"  {caso.get('segundos_passo', '-')} s  {caso.get('erro', '')[:80]}")
    print('saída:', destino.relative_to(ROOT))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest='comando', required=True)
    sub.add_parser('preparar')
    sub.add_parser('importar')
    args = ap.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    dict(preparar=preparar, importar=importar)[args.comando](args)


if __name__ == '__main__':
    main()
