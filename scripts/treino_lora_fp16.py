"""Fine-tuning do Qwen3 8B com LoRA em FP16 no Kaggle, nas respostas revisadas pelo advogado na v3.6 (2026-12-07).

  python scripts/treino_lora_fp16.py preparar   # dataset e kernel em output/kaggle/treino_lora_fp16/
  (kaggle datasets create e kaggle kernels push, pelo PowerShell com caminhos absolutos)
  python scripts/treino_lora_fp16.py importar   # lê resultados/resultados.json e grava reports/finetuning/

Entrada: output/finetuning/sft_v3_6/exemplos.jsonl (scripts/montar_conjunto_finetuning_v3_6.py). Cada exemplo vai
como mensagens (system + user da redação da v3.6) e resposta (o alvo).
Validação: cerca de 15% de cada grupo (origem do alvo × "fonte estava"), escolhidos pelo hash do pergunta_id, para
que a divisão não mude entre execuções; grupos com menos de 4 exemplos ficam inteiros no treino.
O kernel (scripts/kaggle/treino_lora_fp16.py) explica por que FP16 e não QLoRA.
NÃO publicar o dataset: as mensagens têm perguntas protegidas e trechos de decisões não anonimizados integralmente.
"""
import argparse
import collections
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXEMPLOS = ROOT / 'output/finetuning/sft_v3_6/exemplos.jsonl'
PASTA = ROOT / 'output/kaggle/treino_lora_fp16'
USUARIO = 'laisapaiva93'
NOME = 'lexia-treino-lora-fp16-v3-6'
FRACAO_VALIDACAO = 0.15


def ler(caminho):
    return [json.loads(l) for l in Path(caminho).read_text(encoding='utf-8').splitlines() if l.strip()]


def dividir(exemplos):
    grupos = collections.defaultdict(list)
    for e in exemplos:
        grupos[(e['origem_alvo'], e['fonte_estava'] or '-')].append(e)
    validacao = set()
    for lista in grupos.values():
        if len(lista) < 4:
            continue
        lista.sort(key=lambda e: hashlib.sha256(e['pergunta_id'].encode()).hexdigest())
        validacao.update(e['pergunta_id'] for e in lista[:max(1, round(len(lista) * FRACAO_VALIDACAO))])
    return validacao


def preparar(_args):
    exemplos = ler(EXEMPLOS)
    validacao = dividir(exemplos)
    saida = []
    for e in exemplos:
        mensagens, alvo = e['mensagens'][:-1], e['mensagens'][-1]
        if [m['role'] for m in mensagens] != ['system', 'user'] or alvo['role'] != 'assistant':
            raise SystemExit(f"{e['pergunta_id']}: mensagens fora do formato system/user/assistant (nada gravado)")
        saida.append(dict(pergunta_id=e['pergunta_id'], particao='validacao' if e['pergunta_id'] in validacao else 'treino',
                          origem_alvo=e['origem_alvo'], fonte_estava=e['fonte_estava'], mensagens=mensagens,
                          resposta=alvo['content']))
    dataset, kernel = PASTA / 'dataset', PASTA / 'kernel'
    for pasta in (dataset, kernel):
        pasta.mkdir(parents=True, exist_ok=True)
    with (dataset / 'exemplos.jsonl').open('w', encoding='utf-8', newline='\n') as f:
        for e in saida:
            f.write(json.dumps(e, ensure_ascii=False) + '\n')
    (dataset / 'dataset-metadata.json').write_text(json.dumps(dict(
        title=f'{NOME}-exemplos', id=f'{USUARIO}/{NOME}-exemplos', licenses=[dict(name='unknown')],
        description='Exemplos privados do LexIA para o fine-tuning (pergunta, trechos e resposta revisada por advogado). '
                    'Contém trechos de decisões não anonimizados integralmente; não redistribuir.'), indent=2), encoding='utf-8')
    shutil.copy(ROOT / 'scripts/kaggle/treino_lora_fp16.py', kernel / 'treino_lora_fp16.py')
    (kernel / 'kernel-metadata.json').write_text(json.dumps(dict(
        id=f'{USUARIO}/{NOME}', title=NOME, code_file='treino_lora_fp16.py', language='python', kernel_type='script',
        is_private=True, enable_gpu=True, enable_tpu=False, enable_internet=True, machine_shape='NvidiaTeslaT4',
        dataset_sources=[f'{USUARIO}/{NOME}-exemplos'], competition_sources=[], kernel_sources=[], model_sources=[]),
        indent=2), encoding='utf-8')
    contagem = collections.Counter((e['particao'], e['origem_alvo'], e['fonte_estava'] or '-') for e in saida)
    for k in sorted(contagem):
        print(f'  {k[0]:<10} {k[1]:<14} fonte={k[2]:<9} {contagem[k]}')
    print(f'{len(saida)} exemplos · validação: {len(validacao)} · {PASTA.relative_to(ROOT)}')


def importar(_args):
    r = json.loads((PASTA / 'resultados/resultados.json').read_text(encoding='utf-8'))
    destino = ROOT / 'reports/finetuning/treino_lora_fp16_v3_6.json'
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding='utf-8')
    print('exemplos:', r.get('exemplos'), '· versões:', r.get('versoes'))
    print('validação antes do treino:', r.get('perda_validacao_inicial'))
    for e in r.get('epocas', []):
        print(f"  época {e['epoca']}: validação {e['perda_validacao']}  ({e['minutos']} min)")
    print('melhor época:', r.get('melhor_epoca'), '· pulos do GradScaler:', r.get('pulos_gradscaler'),
          '· parada:', r.get('parada', '-'), '· memória de pico (GiB):', r.get('memoria_pico_gib'))
    adaptador = PASTA / 'resultados/adaptador'
    print('adaptador:', adaptador.relative_to(ROOT) if adaptador.exists() else 'não baixado', '· relatório:', destino.relative_to(ROOT))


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
