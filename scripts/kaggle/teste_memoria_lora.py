"""Kernel do Kaggle: LoRA em BF16 cabe no Qwen3 8B, ou é preciso QLoRA? (2026-12-03, scripts/teste_memoria_lora.py)

Mede um passo de treino (forward, backward e AdamW nos adaptadores) com exemplos reais do LexIA, que juntam trechos de
mais de uma base, em duas configurações:
  - lora_bf16: pesos em BF16 divididos entre as duas T4 (device_map='auto'), LoRA r=16 em todas as projeções;
  - qlora_4bit: pesos em 4 bits (NF4, quantização dupla) numa T4 só, a mesma LoRA.
Os dois usam gradient checkpointing e calculam a perda só nos tokens da resposta. Para o maior exemplo, mede também
a perda com os logits de todas as posições (o padrão de um treinador sem perda fundida).
Grava /kaggle/working/resultados.json com versões, GPU, revisão do modelo, tokens dos exemplos e, por caso, memória
de pico por GPU, tempo do passo e erro de memória, se houver.
"""
import gc
import glob
import json
import subprocess
import sys
import time
import traceback
from pathlib import Path

subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', 'peft', 'bitsandbytes', 'accelerate'], check=True)
# A imagem do Kaggle traz torchao 0.10, que o peft novo recusa (ImportError na criação da LoRA, 1ª execução).
subprocess.run([sys.executable, '-m', 'pip', 'uninstall', '-y', '-q', 'torchao'], check=False)

import torch  # noqa: E402
import transformers  # noqa: E402
from huggingface_hub import snapshot_download  # noqa: E402
from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig  # noqa: E402

from torch.nn.attention import SDPBackend, sdpa_kernel  # noqa: E402
from transformers import AttentionInterface  # noqa: E402
from transformers.masking_utils import AttentionMaskInterface, sdpa_mask  # noqa: E402

BACKEND_ATENCAO = [SDPBackend.EFFICIENT_ATTENTION]


def atencao_eficiente(module, query, key, value, attention_mask, dropout=0.0, scaling=None, **kwargs):
    """SDPA com o kernel de memória eficiente e K/V repetidos (sem GQA dentro do SDPA).

    Na 2ª execução (2026-12-03) o 'sdpa' do transformers caiu no kernel matemático na T4: sem máscara, ele passa
    enable_gqa ao SDPA, que só os kernels flash (sm80+) e matemático aceitam; o matemático monta a matriz de atenção
    inteira (32 cabeças × T² em fp32: 2,2 GiB com 4,3 mil tokens). Aqui: uma sequência por passo, sem preenchimento
    e sem cache, então a máscara causal basta (is_causal=True)."""
    n = query.shape[1] // key.shape[1]
    if n > 1:
        key, value = key.repeat_interleave(n, dim=1), value.repeat_interleave(n, dim=1)
    with sdpa_kernel(BACKEND_ATENCAO):
        saida = torch.nn.functional.scaled_dot_product_attention(query, key, value, is_causal=True, scale=scaling)
    return saida.transpose(1, 2).contiguous(), None


AttentionInterface.register('sdpa_eficiente', atencao_eficiente)
AttentionMaskInterface.register('sdpa_eficiente', sdpa_mask)

MODELO = 'Qwen/Qwen3-8B'
LORA = dict(r=16, lora_alpha=32, lora_dropout=0.05,
            target_modules=['q_proj', 'k_proj', 'v_proj', 'o_proj', 'gate_proj', 'up_proj', 'down_proj'])
SAIDA = Path('/kaggle/working/resultados.json')
GIB = 1024 ** 3


def versoes():
    import accelerate
    import bitsandbytes
    import peft
    return dict(python=sys.version.split()[0], torch=torch.__version__, cuda=torch.version.cuda,
                transformers=transformers.__version__, peft=peft.__version__, bitsandbytes=bitsandbytes.__version__,
                accelerate=accelerate.__version__)


def gpus():
    return [dict(nome=torch.cuda.get_device_name(i), memoria_gib=round(torch.cuda.get_device_properties(i).total_memory / GIB, 2),
                 capacidade='.'.join(map(str, torch.cuda.get_device_capability(i)))) for i in range(torch.cuda.device_count())]


def tokenizar(tok, exemplo):
    prompt = tok.apply_chat_template(exemplo['mensagens'], tokenize=False, add_generation_prompt=True, enable_thinking=False)
    p = tok(prompt, add_special_tokens=False)['input_ids']
    r = tok(exemplo['resposta'] + '<|im_end|>\n', add_special_tokens=False)['input_ids']
    return p + r, len(p)


def escolher_casos(tok, exemplos):
    """Na redação (o que o Qwen recebe ao responder): mediana, p95 e máximo de tokens. Com todos os trechos
    recuperados (a entrada da escolha): o máximo, como caso de estresse."""
    por_etapa, contagem = {}, {}
    for e in exemplos:
        ids, inicio = tokenizar(tok, e)
        por_etapa.setdefault(e['etapa'], []).append(dict(e, ids=ids, inicio=inicio))
    casos = []
    for etapa, lista in por_etapa.items():
        lista.sort(key=lambda x: len(x['ids']))
        n = len(lista)
        contagem[etapa] = dict(n=n, min=len(lista[0]['ids']), mediana=len(lista[n // 2]['ids']),
                               p95=len(lista[int(n * 0.95)]['ids']), max=len(lista[-1]['ids']))
        pontos = [('mediana', n // 2), ('p95', int(n * 0.95)), ('max', n - 1)] if etapa == 'redacao' else [('max', n - 1)]
        for rotulo, i in pontos:
            casos.append(dict(lista[i], rotulo=f'{etapa}_{rotulo}'))
    return casos, contagem


def memoria():
    return [dict(pico_alocada_gib=round(torch.cuda.max_memory_allocated(i) / GIB, 2),
                 pico_reservada_gib=round(torch.cuda.max_memory_reserved(i) / GIB, 2)) for i in range(torch.cuda.device_count())]


def zerar_picos():
    for i in range(torch.cuda.device_count()):
        torch.cuda.reset_peak_memory_stats(i)


def passo(modelo, otimizador, caso, logits_completos=False):
    dispositivo = modelo.get_input_embeddings().weight.device
    ids = torch.tensor([caso['ids']], device=dispositivo)
    inicio, total = caso['inicio'], len(caso['ids'])
    alvo = ids[:, inicio:]
    if logits_completos:
        logits = modelo(input_ids=ids).logits[:, inicio - 1:total - 1]
    else:                                # só as posições que preveem a resposta
        logits = modelo(input_ids=ids, logits_to_keep=total - inicio + 1).logits[:, :-1]
    perda = torch.nn.functional.cross_entropy(logits.float().reshape(-1, logits.shape[-1]), alvo.to(logits.device).reshape(-1))
    perda.backward()
    otimizador.step()
    otimizador.zero_grad(set_to_none=True)
    return float(perda)


def medir(nome, carregar, casos):
    from peft import LoraConfig, get_peft_model
    res = dict(config=nome, casos=[])
    zerar_picos()
    t = time.monotonic()
    try:
        modelo = carregar()
    except Exception as erro:
        res['erro_carga'] = f'{type(erro).__name__}: {str(erro)[:400]}'
        return res
    res['segundos_carga'] = round(time.monotonic() - t, 1)
    res['memoria_pesos'] = memoria()
    try:
        modelo.set_attn_implementation('sdpa_eficiente')
        res['atencao_usada'] = modelo.config._attn_implementation
        modelo.gradient_checkpointing_enable(gradient_checkpointing_kwargs=dict(use_reentrant=False))
        modelo.enable_input_require_grads()
        modelo.config.use_cache = False
        modelo = get_peft_model(modelo, LoraConfig(task_type='CAUSAL_LM', **LORA))
    except Exception as erro:
        res['erro_lora'] = f'{type(erro).__name__}: {str(erro)[:400]}'
        del modelo
        gc.collect()
        torch.cuda.empty_cache()
        return res
    treinaveis = [p for p in modelo.parameters() if p.requires_grad]
    res['parametros_treinaveis'] = sum(p.numel() for p in treinaveis)
    otimizador = torch.optim.AdamW(treinaveis, lr=1e-4)
    modelo.train()
    variantes = [(c, False) for c in casos] + [(c, True) for c in casos if c['rotulo'] == 'redacao_max']
    for caso, completos in variantes:
        r = dict(caso=caso['rotulo'] + ('_logits_completos' if completos else ''), pergunta_id=caso['pergunta_id'],
                 bases=caso['bases'], tokens=len(caso['ids']), tokens_resposta=len(caso['ids']) - caso['inicio'])
        try:
            passo(modelo, otimizador, caso, completos)          # aquecimento (aloca o estado do AdamW)
            torch.cuda.synchronize()
            zerar_picos()
            t = time.monotonic()
            r['perda'] = round(passo(modelo, otimizador, caso, completos), 4)
            torch.cuda.synchronize()
            r.update(cabe=True, segundos_passo=round(time.monotonic() - t, 1), memoria=memoria())
        except torch.cuda.OutOfMemoryError as erro:
            r.update(cabe=False, erro='OutOfMemoryError: ' + str(erro).splitlines()[0][:300], memoria=memoria())
        except Exception as erro:
            r.update(cabe=None, erro=f'{type(erro).__name__}: {str(erro)[:300]}', detalhe=traceback.format_exc()[-1500:])
        otimizador.zero_grad(set_to_none=True)
        gc.collect()
        torch.cuda.empty_cache()
        res['casos'].append(r)
        print(json.dumps(r, ensure_ascii=False), flush=True)
    del modelo, otimizador, treinaveis
    gc.collect()
    torch.cuda.empty_cache()
    return res


def main():
    resultado = dict(modelo=MODELO, lora=LORA, versoes=versoes(), gpus=gpus(),
                     bf16_suportado_nativo=torch.cuda.is_bf16_supported(including_emulation=False),
                     bf16_suportado_com_emulacao=torch.cuda.is_bf16_supported(including_emulation=True))
    print(json.dumps(resultado, ensure_ascii=False), flush=True)
    from huggingface_hub import model_info
    resultado['revisao_modelo'] = model_info(MODELO).sha       # baixa exatamente esta revisão
    pasta = snapshot_download(MODELO, revision=resultado['revisao_modelo'], local_dir='/tmp/qwen3-8b',
                              allow_patterns=['*.json', '*.safetensors', '*.txt'])
    tok = AutoTokenizer.from_pretrained(pasta)
    arquivo = glob.glob('/kaggle/input/**/exemplos.jsonl', recursive=True)[0]
    exemplos = [json.loads(l) for l in open(arquivo, encoding='utf-8') if l.strip()]
    casos, contagem = escolher_casos(tok, exemplos)
    resultado['tokens_qwen'] = contagem
    print(json.dumps(contagem), flush=True)

    def lora16(dtype):
        return lambda: AutoModelForCausalLM.from_pretrained(
            pasta, dtype=dtype, device_map='auto', attn_implementation='sdpa_eficiente',
            max_memory={i: '14GiB' for i in range(torch.cuda.device_count())})

    def qlora():
        computo = torch.bfloat16 if resultado['bf16_suportado_nativo'] else torch.float16
        q = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type='nf4', bnb_4bit_use_double_quant=True,
                               bnb_4bit_compute_dtype=computo)
        return AutoModelForCausalLM.from_pretrained(pasta, quantization_config=q, device_map={'': 0},
                                                    attn_implementation='sdpa_eficiente', dtype=computo)

    resultado['atencao'] = 'sdpa_eficiente (kernel de memória eficiente, K/V repetidos)'
    resultado['configs'] = []
    # lora_fp16: referência. Mesma memória da BF16, no formato que a T4 calcula em hardware (risco de estouro numérico
    # no treino, que este teste não mede).
    for nome, carregar in (('lora_bf16', lora16(torch.bfloat16)), ('lora_fp16', lora16(torch.float16)), ('qlora_4bit', qlora)):
        resultado['configs'].append(medir(nome, carregar, casos))
        SAIDA.write_text(json.dumps(resultado, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(resultado, ensure_ascii=False, indent=1), flush=True)


main()
