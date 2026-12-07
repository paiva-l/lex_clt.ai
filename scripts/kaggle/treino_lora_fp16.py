"""Kernel do Kaggle: fine-tuning do Qwen3 8B com LoRA em FP16 nas respostas revisadas pelo advogado (2026-12-07).

Por que FP16 e não QLoRA (reports/finetuning/teste_memoria_lora.json): na T4 o BF16 não tem kernel; o LoRA FP16 cabe
em todos os exemplos de redação (até 9.457 tokens), é cerca de 20% mais rápido que o QLoRA e treina sobre a mesma base
em precisão cheia que é servida (qwen3:8b-q8_0). O risco é numérico: o Qwen3 foi treinado em BF16 e, em FP16, pode
estourar. Por isso:
  - os adaptadores ficam em FP32 e o otimizador é AdamW em FP32; só a base congelada fica em FP16;
  - o GradScaler escala a perda e pula o passo com gradiente inf/NaN, e cada pulo fica registrado;
  - o treino para se a perda ficar não finita em PARADA_NAN passos seguidos.
Configuração do teste de memória: pesos em FP16 divididos entre as duas T4 (device_map='auto'), atenção 'sdpa_eficiente',
gradient checkpointing, uma sequência por passo e perda só nos tokens da resposta, com o template de uso
(enable_thinking=False, como o serviço chama o Ollama com think=False).
Grava em /kaggle/working/: resultados.json (versões, hiperparâmetros, perda por passo, perda de validação por época,
pulos do GradScaler) e adaptador/ (o adaptador da época com a menor perda de validação).
"""
import gc
import glob
import json
import math
import random
import subprocess
import sys
import time
from pathlib import Path

subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'peft', 'accelerate'], check=True)
# A imagem do Kaggle traz torchao 0.10, que o peft novo recusa (ImportError na criação da LoRA; teste de memória).
subprocess.run([sys.executable, '-m', 'pip', 'uninstall', '-y', '-q', 'torchao'], check=False)

import torch  # noqa: E402
import transformers  # noqa: E402
from huggingface_hub import model_info, snapshot_download  # noqa: E402
from torch.nn.attention import SDPBackend, sdpa_kernel  # noqa: E402
from transformers import AttentionInterface, AutoModelForCausalLM, AutoTokenizer  # noqa: E402
from transformers.masking_utils import AttentionMaskInterface, sdpa_mask  # noqa: E402


def atencao_eficiente(module, query, key, value, attention_mask, dropout=0.0, scaling=None, **kwargs):
    """SDPA com o kernel de memória eficiente e K/V repetidos (o 'sdpa' padrão cai no kernel matemático na T4).
    Uma sequência por passo, sem preenchimento e sem cache: a máscara causal basta."""
    n = query.shape[1] // key.shape[1]
    if n > 1:
        key, value = key.repeat_interleave(n, dim=1), value.repeat_interleave(n, dim=1)
    with sdpa_kernel([SDPBackend.EFFICIENT_ATTENTION]):
        saida = torch.nn.functional.scaled_dot_product_attention(query, key, value, is_causal=True, scale=scaling)
    return saida.transpose(1, 2).contiguous(), None


AttentionInterface.register('sdpa_eficiente', atencao_eficiente)
AttentionMaskInterface.register('sdpa_eficiente', sdpa_mask)

MODELO = 'Qwen/Qwen3-8B'
LORA = dict(r=16, lora_alpha=32, lora_dropout=0.05,
            target_modules=['q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj'])
TREINO = dict(epocas=3, taxa=1e-4, acumulacao=8, aquecimento=0.1, decaimento_peso=0.0, norma_max=1.0, semente=42,
              max_tokens=10000, escala_inicial=2.0 ** 12)
PARADA_NAN = 5
SAIDA = Path('/kaggle/working')
GIB = 1024 ** 3


def versoes():
    import accelerate
    import peft
    return dict(python=sys.version.split()[0], torch=torch.__version__, cuda=torch.version.cuda,
                transformers=transformers.__version__, peft=peft.__version__, accelerate=accelerate.__version__)


def tokenizar(tok, exemplo):
    prompt = tok.apply_chat_template(exemplo['mensagens'], tokenize=False, add_generation_prompt=True, enable_thinking=False)
    p = tok(prompt, add_special_tokens=False)['input_ids']
    r = tok(exemplo['resposta'] + '<|im_end|>\n', add_special_tokens=False)['input_ids']
    return dict(pergunta_id=exemplo['pergunta_id'], ids=p + r, inicio=len(p))


def perda_de(modelo, caso):
    dispositivo = modelo.get_input_embeddings().weight.device
    ids = torch.tensor([caso['ids']], device=dispositivo)
    total, inicio = len(caso['ids']), caso['inicio']
    logits = modelo(input_ids=ids, logits_to_keep=total - inicio + 1).logits[:, :-1]   # só as posições da resposta
    alvo = ids[:, inicio:].to(logits.device)
    return torch.nn.functional.cross_entropy(logits.float().reshape(-1, logits.shape[-1]), alvo.reshape(-1))


@torch.no_grad()
def validar(modelo, casos):
    modelo.eval()
    soma = tokens = 0
    for c in casos:
        n = len(c['ids']) - c['inicio']
        soma += float(perda_de(modelo, c)) * n
        tokens += n
    modelo.train()
    return soma / tokens if tokens else None


def taxa_no_passo(passo, total):
    aquec = max(1, int(total * TREINO['aquecimento']))
    if passo < aquec:
        return (passo + 1) / aquec
    return 0.5 * (1 + math.cos(math.pi * (passo - aquec) / max(1, total - aquec)))   # cosseno até zero


def main():
    from peft import LoraConfig, get_peft_model
    random.seed(TREINO['semente'])
    torch.manual_seed(TREINO['semente'])
    resultado = dict(modelo=MODELO, lora=LORA, treino=TREINO, versoes=versoes(),
                     gpus=[torch.cuda.get_device_name(i) for i in range(torch.cuda.device_count())])
    resultado['revisao_modelo'] = model_info(MODELO).sha
    pasta = snapshot_download(MODELO, revision=resultado['revisao_modelo'], local_dir='/tmp/qwen3-8b',
                              allow_patterns=['*.json', '*.safetensors', '*.txt'])
    tok = AutoTokenizer.from_pretrained(pasta)

    exemplos = [json.loads(l) for l in open(glob.glob('/kaggle/input/**/exemplos.jsonl', recursive=True)[0], encoding='utf-8')
                if l.strip()]
    casos = {d: [tokenizar(tok, e) for e in exemplos if e['particao'] == d] for d in ('treino', 'validacao')}
    longos = [c['pergunta_id'] for d in casos.values() for c in d if len(c['ids']) > TREINO['max_tokens']]
    for d in casos:
        casos[d] = [c for c in casos[d] if len(c['ids']) <= TREINO['max_tokens']]
    resultado['exemplos'] = dict(treino=len(casos['treino']), validacao=len(casos['validacao']), fora_por_tamanho=longos,
                                 tokens_max=max(len(c['ids']) for d in casos.values() for c in d))
    print(json.dumps(resultado, ensure_ascii=False), flush=True)

    modelo = AutoModelForCausalLM.from_pretrained(pasta, dtype=torch.float16, device_map='auto', attn_implementation='sdpa_eficiente',
                                                  max_memory={i: '14GiB' for i in range(torch.cuda.device_count())})
    modelo.gradient_checkpointing_enable(gradient_checkpointing_kwargs=dict(use_reentrant=False))
    modelo.enable_input_require_grads()
    modelo.config.use_cache = False
    modelo = get_peft_model(modelo, LoraConfig(task_type='CAUSAL_LM', **LORA))
    treinaveis = [p for p in modelo.parameters() if p.requires_grad]
    for p in treinaveis:                      # adaptadores em FP32; a base congelada continua em FP16
        p.data = p.data.float()
    resultado['parametros_treinaveis'] = sum(p.numel() for p in treinaveis)
    otimizador = torch.optim.AdamW(treinaveis, lr=TREINO['taxa'], weight_decay=TREINO['decaimento_peso'])
    escala = torch.amp.GradScaler('cuda', init_scale=TREINO['escala_inicial'])
    total_passos = math.ceil(len(casos['treino']) / TREINO['acumulacao']) * TREINO['epocas']

    historico, epocas, pulos = [], [], []
    resultado['perda_validacao_inicial'] = round(validar(modelo, casos['validacao']), 4)
    print('validação antes do treino:', resultado['perda_validacao_inicial'], flush=True)
    melhor, passo, nan_seguidos, t0 = math.inf, 0, 0, time.monotonic()
    modelo.train()
    for epoca in range(1, TREINO['epocas'] + 1):
        ordem = casos['treino'][:]
        random.shuffle(ordem)
        for i in range(0, len(ordem), TREINO['acumulacao']):
            lote, perdas = ordem[i:i + TREINO['acumulacao']], []
            for c in lote:
                perda = perda_de(modelo, c)
                if not torch.isfinite(perda):
                    perdas.append(float('nan'))
                    continue
                escala.scale(perda / len(lote)).backward()
                perdas.append(float(perda))
            for g in otimizador.param_groups:
                g['lr'] = TREINO['taxa'] * taxa_no_passo(passo, total_passos)
            finitas = [x for x in perdas if math.isfinite(x)]
            if finitas:
                escala.unscale_(otimizador)
                norma = float(torch.nn.utils.clip_grad_norm_(treinaveis, TREINO['norma_max']))
                escala_antes = escala.get_scale()
                escala.step(otimizador)       # pula o passo se houver gradiente inf/NaN
                escala.update()
                pulou = escala.get_scale() < escala_antes
            else:                             # nenhum backward no lote: não há o que atualizar
                norma, pulou = float('nan'), True
            otimizador.zero_grad(set_to_none=True)
            registro = dict(passo=passo + 1, epoca=epoca, perda=round(sum(finitas) / len(finitas), 4) if finitas else None,
                            perdas_nao_finitas=len(perdas) - len(finitas), norma_grad=round(norma, 3) if math.isfinite(norma) else None,
                            taxa=round(otimizador.param_groups[0]['lr'], 7), escala=escala.get_scale(), pulou=pulou,
                            minutos=round((time.monotonic() - t0) / 60, 1))
            historico.append(registro)
            if pulou:
                pulos.append(passo + 1)
            print(json.dumps(registro), flush=True)
            nan_seguidos = nan_seguidos + 1 if (not finitas or pulou) else 0
            passo += 1
            if nan_seguidos >= PARADA_NAN:
                resultado['parada'] = f'{PARADA_NAN} passos seguidos com perda não finita ou gradiente inf/NaN (passo {passo})'
                break
        if 'parada' in resultado:
            break
        val = validar(modelo, casos['validacao'])
        epocas.append(dict(epoca=epoca, perda_validacao=round(val, 4), minutos=round((time.monotonic() - t0) / 60, 1)))
        print('época', epoca, 'validação:', round(val, 4), flush=True)
        if val < melhor:
            melhor = val
            modelo.save_pretrained(SAIDA / 'adaptador')
            resultado['melhor_epoca'] = epoca
        resultado.update(historico=historico, epocas=epocas, pulos_gradscaler=pulos)
        (SAIDA / 'resultados.json').write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding='utf-8')

    resultado.update(historico=historico, epocas=epocas, pulos_gradscaler=pulos,
                     memoria_pico_gib=[round(torch.cuda.max_memory_reserved(i) / GIB, 2) for i in range(torch.cuda.device_count())])
    (SAIDA / 'resultados.json').write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps({k: v for k, v in resultado.items() if k != 'historico'}, ensure_ascii=False, indent=1), flush=True)
    del modelo
    gc.collect()


main()
