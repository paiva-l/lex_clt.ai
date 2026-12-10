"""120 perguntas novas, geradas pela LLM, respondidas pelo motor v3.6 e medidas (2026-12-09).

Etapas (cada uma retoma de onde parou):
  gerar      o modelo principal do serviço (Qwen3 14B pelo OpenRouter, .env.servico.local) escreve as perguntas a
             partir de pares (tema, perfil, tipo) sorteados com semente fixa. A proporção de tipos segue a das 111
             (definição 10, direito 87, processo 14); repetidas e iguais às 111 são descartadas.
  responder  cada pergunta passa pelo mesmo `Servico` de scripts/servir_lexia.py (v3.6: roteador, busca nas 3 bases,
             escolha com ferramenta, redação, validador, segunda passada e fallback).
  resumo     métricas automáticas, sem gabarito: status final, bloqueios do validador na 1ª redação, ação do
             roteador, bases das fontes, nota do reranker (o avaliador do CRAG), uso da ferramenta e tempo.
Viés conhecido: as perguntas são escritas pela mesma família de modelo que responde.
Saídas: output/integracao/perguntas_novas/ (perguntas, respostas e registros; fora do Git) e
reports/integracao/perguntas_novas/metricas_v3_6.json (só números).
Uso: python scripts/avaliar_perguntas_novas.py gerar|responder|resumo [--n 120]
"""
import argparse
import collections
import importlib.util
import json
import random
import re
import statistics
import sys
import time
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))

PASTA = ROOT / 'output/integracao/perguntas_novas'
PERGUNTAS = PASTA / 'perguntas.jsonl'
RESPOSTAS = PASTA / 'respostas.jsonl'
RELATORIO = ROOT / 'reports/integracao/perguntas_novas/metricas_v3_6.json'
EFETIVOS = ROOT / 'output/kaggle/geracao_v3_6_insistencia_efetivos/dataset/pedidos.jsonl'
SEMENTE = 20261209
PROPORCAO = dict(definicao=10, direito=87, processo=14)
POR_CHAMADA = 10

TEMAS = [
    'horas extras e banco de horas', 'intervalo para almoço', 'trabalho noturno e adicional noturno', 'férias',
    '13º salário', 'aviso prévio', 'demissão por justa causa', 'pedido de demissão', 'rescisão por acordo',
    'verbas rescisórias e prazo de pagamento', 'FGTS e multa de 40%', 'seguro-desemprego', 'estabilidade da gestante',
    'licença-maternidade e licença-paternidade', 'acidente de trabalho e estabilidade', 'auxílio-doença e atestado médico',
    'adicional de insalubridade', 'adicional de periculosidade', 'salário mínimo e piso da categoria',
    'equiparação salarial', 'desvio e acúmulo de função', 'assédio moral', 'assédio sexual no trabalho',
    'trabalho doméstico', 'contrato de experiência', 'contrato intermitente', 'trabalho temporário e terceirização',
    'teletrabalho e home office', 'vale-transporte', 'carteira de trabalho não assinada (vínculo de emprego)',
    'pejotização', 'estágio', 'jovem aprendiz', 'jornada 12x36', 'faltas justificadas', 'descontos no salário',
    'transferência de local de trabalho', 'dano moral trabalhista', 'sindicato e contribuição sindical',
    'convenção e acordo coletivo', 'greve', 'trabalhador com deficiência', 'trabalho infantil e do adolescente',
    'motorista profissional e tempo de espera', 'comissões e salário variável', 'gorjetas', 'prêmios e gratificações',
    'uniforme e equipamentos de proteção', 'revista íntima e privacidade', 'dispensa discriminatória',
]
TEMAS_PROCESSO = [
    'reclamação trabalhista', 'prazo de prescrição para entrar na Justiça', 'audiência trabalhista',
    'testemunhas no processo', 'acordo na Justiça do Trabalho', 'recurso contra sentença', 'execução e penhora',
    'custas e honorários de sucumbência', 'justiça gratuita', 'reclamação sem advogado (jus postulandi)',
    'revelia e não comparecimento', 'provas no processo trabalhista', 'cálculo de liquidação',
]
PERFIS = [
    'trabalhador de comércio', 'empregada doméstica', 'operário de fábrica', 'motorista de aplicativo',
    'motorista de caminhão', 'trabalhadora gestante', 'estagiário', 'jovem aprendiz', 'enfermeira de hospital',
    'vigilante', 'atendente de telemarketing', 'trabalhador rural', 'professor de escola particular', 'garçom',
    'pedreiro da construção civil', 'bancário', 'caixa de supermercado', 'trabalhador em home office',
    'pequeno empregador que contratou uma pessoa', 'trabalhador demitido recentemente',
]
INSTRUCAO = """Você escreve perguntas que trabalhadores brasileiros fariam a um assistente sobre direito do trabalho.
Escreva exatamente uma pergunta para cada item abaixo, na ordem, uma por linha, numeradas "1." a "{n}.".
Regras:
- linguagem simples do dia a dia, como alguém sem formação jurídica escreveria;
- varie o tamanho: algumas curtas (uma frase), outras contando a situação em duas ou três frases;
- não use nomes de pessoas, empresas, CPF, números de processo nem dados pessoais;
- não cite artigos de lei nem súmulas;
- tipo "definicao": pergunta o que é ou o que significa um termo ou instituto;
- tipo "direito": pergunta se tem direito, quanto, quando ou como funciona, a partir de uma situação;
- tipo "processo": pergunta sobre ação na Justiça do Trabalho, prazos, audiência, recurso ou provas.
Responda só com as perguntas numeradas, sem comentários.

Itens:
{itens}"""


def normalizar(texto):
    t = unicodedata.normalize('NFKD', texto.lower())
    return re.sub(r'\W+', ' ', ''.join(c for c in t if not unicodedata.combining(c))).strip()


def ler(caminho):
    return [json.loads(l) for l in open(caminho, encoding='utf-8') if l.strip()] if caminho.exists() else []


def _servir():
    spec = importlib.util.spec_from_file_location('servir_lexia', ROOT / 'scripts/servir_lexia.py')
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    modulo.carregar_env_local()
    return modulo


def itens_sorteados(n, rnd):
    total = sum(PROPORCAO.values())
    quantos = {t: round(n * q / total) for t, q in PROPORCAO.items()}
    quantos['direito'] += n - sum(quantos.values())
    itens = []
    for tipo, q in quantos.items():
        temas = TEMAS_PROCESSO if tipo == 'processo' else TEMAS
        itens += [dict(tipo=tipo, tema=rnd.choice(temas), perfil=rnd.choice(PERFIS)) for _ in range(q)]
    rnd.shuffle(itens)
    return itens


def gerar(n):
    principal, _ = _servir().clientes()
    rnd = random.Random(SEMENTE)
    existentes = ler(PERGUNTAS)
    vistas = {normalizar(p['pergunta_sanitizada']) for p in ler(EFETIVOS)} | {normalizar(p['pergunta']) for p in existentes}
    rodada = 0
    while len(existentes) < n:
        rodada += 1
        itens = itens_sorteados(n - len(existentes), rnd)
        for i in range(0, len(itens), POR_CHAMADA):
            lote = itens[i:i + POR_CHAMADA]
            texto_itens = '\n'.join(f"{k}. tipo {x['tipo']}; tema: {x['tema']}; quem pergunta: {x['perfil']}"
                                    for k, x in enumerate(lote, 1))
            mensagens = [dict(role='user', content=INSTRUCAO.format(n=len(lote), itens=texto_itens))]
            texto, _ = principal.chat(mensagens, dict(temperature=0.9, seed=SEMENTE + rodada * 1000 + i, num_predict=2500))
            linhas = {int(m.group(1)): m.group(2).strip() for m in re.finditer(r'^\s*(\d+)[.)]\s*(.+)$', texto, re.M)}
            with open(PERGUNTAS, 'a', encoding='utf-8') as f:
                for k, x in enumerate(lote, 1):
                    pergunta = linhas.get(k, '').strip(' "')
                    chave = normalizar(pergunta)
                    if len(chave.split()) < 4 or chave in vistas or len(existentes) >= n:
                        continue
                    vistas.add(chave)
                    registro = dict(pergunta_id=f'nova_{len(existentes) + 1:03d}', pergunta=pergunta, **x,
                                    gerador=principal.modelo)
                    existentes.append(registro)
                    f.write(json.dumps(registro, ensure_ascii=False) + '\n')
            print(f'{len(existentes)}/{n} perguntas', flush=True)


def responder():
    servir = _servir()
    from src.integracao.busca_ferramenta import ExecutorFerramentas
    from src.integracao.complementar import BuscaComplementar
    from src.integracao.recuperacao import Configuracao, Recuperador
    from src.integracao.servico import Servico, montar_pedido_ferramentas
    from src.storage.pgvector_store import load_database_url

    principal, fallback = servir.clientes()
    rec = Recuperador(load_database_url(ROOT / '.env.pgvector.local'), device='cpu', carregar_reranker=True)
    config = Configuracao()
    atual = {}
    buscar = rec.buscar

    def buscar_registrando(*a, **k):
        """A 1ª busca de cada pergunta é a da v3.6; as notas do reranker (`escore`) não seguem para o pedido."""
        entregues, diag = buscar(*a, **k)
        atual.setdefault('entregues', entregues)
        return entregues, diag
    rec.buscar = buscar_registrando

    def montar(pergunta, hoje):
        t = time.monotonic()
        pedido = montar_pedido_ferramentas(pergunta, rec, config, hoje)
        entregues = atual.get('entregues') or []
        atual['busca'] = dict(
            segundos_busca=round(time.monotonic() - t, 1), acao=pedido['acao'],
            fontes_por_base=dict(collections.Counter(f['fonte'] for f in pedido.get('fontes') or [])),
            reranker_por_base={b: round(max(u['escore'] for u in entregues if u['fonte'] == b), 4)
                               for b in {u['fonte'] for u in entregues if 'escore' in u}},
            ferramenta_oferecida=bool((pedido.get('escolha') or {}).get('ferramentas')))
        return pedido

    servico = Servico(principal, montar, fallback=fallback, busca_complementar=BuscaComplementar(rec),
                      registrar=lambda reg: atual.__setitem__('registro', reg),
                      executor=ExecutorFerramentas(rec, config))
    feitas = {r['pergunta_id'] for r in ler(RESPOSTAS)}
    pendentes = [p for p in ler(PERGUNTAS) if p['pergunta_id'] not in feitas]
    print(f'{len(pendentes)} pendentes · modelo {principal.modelo} · versão {servico.versao}', flush=True)
    with open(RESPOSTAS, 'a', encoding='utf-8') as f:
        for i, p in enumerate(pendentes, 1):
            atual.clear()
            final = None
            try:
                for evento in servico.responder(p['pergunta']):
                    if evento['tipo'] == 'final':
                        final = evento
            except Exception as ex:
                final = dict(status='erro', texto='', fontes=[], erro=str(ex)[:300])
            linha = dict(pergunta_id=p['pergunta_id'], tipo=p['tipo'], status=final['status'],
                         resposta=final.get('texto'), fontes=final.get('fontes'), erro=final.get('erro'),
                         **atual.get('busca', {}), registro=atual.get('registro'))
            f.write(json.dumps(linha, ensure_ascii=False) + '\n')
            f.flush()
            print(f"{i}/{len(pendentes)} {p['pergunta_id']} {p['tipo']:<9} {linha['status']:<15} "
                  f"{(linha['registro'] or {}).get('segundos', '-')} s", flush=True)
    rec.fechar()


def _quartis(valores):
    if not valores:
        return None
    q = statistics.quantiles(valores, n=4) if len(valores) > 1 else valores * 3
    return dict(mediana=round(statistics.median(valores), 3), q1=round(q[0], 3), q3=round(q[2], 3),
                minimo=round(min(valores), 3), maximo=round(max(valores), 3))


def sem_credito(linha):
    """A conta do OpenRouter ficou sem crédito em 2026-12-10 (HTTP 402) e a geração parou ali."""
    return 'HTTP Error 402' in json.dumps(linha.get('registro') or {})


def resumo():
    todas = ler(RESPOSTAS)
    linhas = [l for l in todas if not sem_credito(l)]
    excluidas = dict(geradas=len(ler(PERGUNTAS)), com_registro=len(todas),
                     sem_credito_402=sum(1 for l in todas if sem_credito(l)),
                     nao_respondidas=len(ler(PERGUNTAS)) - len(todas))
    llm = [l for l in linhas if l['status'] not in ('fixa', 'erro')]
    etapas = lambda l, e: [x for x in ((l.get('registro') or {}).get('etapas') or []) if x.get('etapa') == e]
    primeira = [etapas(l, 'redacao')[0] for l in llm if etapas(l, 'redacao')]
    ferramenta = [x for l in llm for x in etapas(l, 'ferramenta')]
    melhor = [max(l['reranker_por_base'].values()) for l in llm if l.get('reranker_por_base')]
    rel = dict(
        data='2026-12-10', perguntas=len(linhas), fora_das_metricas=excluidas,
        gerador=collections.Counter(p.get('gerador') for p in ler(PERGUNTAS)).most_common(),
        modelo_resposta=collections.Counter((l.get('registro') or {}).get('modelo') for l in llm).most_common(),
        versao=collections.Counter((l.get('registro') or {}).get('versao') for l in linhas).most_common(),
        por_tipo=dict(collections.Counter(l['tipo'] for l in linhas)),
        acao_do_roteador=dict(collections.Counter(l.get('acao') for l in linhas)),
        status_final=dict(collections.Counter(l['status'] for l in linhas)),
        status_final_por_tipo={t: dict(collections.Counter(l['status'] for l in linhas if l['tipo'] == t))
                               for t in PROPORCAO},
        primeira_redacao=dict(
            respostas=len(primeira),
            aprovadas=sum(1 for x in primeira if x.get('motivo') is None),
            bloqueadas_validador=sum(1 for x in primeira if x.get('motivo') == 'guardrail'),
            falha_tecnica=sum(1 for x in primeira if x.get('motivo') == 'tecnico'),
            motivos=dict(collections.Counter(c for x in primeira if x.get('motivo') == 'guardrail'
                                             for c in x.get('codigos') or []))),
        segunda_passada=dict(collections.Counter(x.get('motivo') or 'aprovada' for l in llm for x in etapas(l, 'revisao'))),
        fallback=dict(collections.Counter(x.get('motivo') or 'aprovada' for l in llm for x in etapas(l, 'fallback'))),
        ferramenta=dict(oferecida=sum(1 for l in llm if l.get('ferramenta_oferecida')),
                        chamada=sum(1 for x in ferramenta if x.get('chamadas')),
                        erro=sum(1 for x in ferramenta if x.get('erro'))),
        fontes_finais_por_resposta=dict(collections.Counter(len(l.get('fontes') or []) for l in llm)),
        bases_das_fontes_finais=dict(collections.Counter(f['tipo'] for l in llm for f in l.get('fontes') or [])),
        reranker_melhor_nota=_quartis(melhor),
        reranker_melhor_nota_abaixo_de=dict({str(x): sum(1 for v in melhor if v < x) for x in (0.05, 0.1, 0.2, 0.5)},
                                            total=len(melhor)),
        segundos_total=_quartis([l['registro']['segundos'] for l in linhas if l.get('registro')]),
        segundos_busca=_quartis([l['segundos_busca'] for l in linhas if 'segundos_busca' in l]),
        tokens_prompt_redacao=_quartis([x['prompt_tokens'] for x in primeira if x.get('prompt_tokens')]),
        respostas_com_marcacao_fonte=sum(1 for l in llm if re.search(r'\[Fonte \d+\]', l.get('resposta') or '')),
        erros=sum(1 for l in linhas if l['status'] == 'erro'),
    )
    sinais_111 = ler(ROOT / 'output/integracao/crag/sinais_avaliador.jsonl')     # mesma busca da v3.6, nas 111
    if sinais_111:
        melhor_111 = [s['reranker'] for s in sinais_111]
        rel['reranker_melhor_nota_nas_111'] = _quartis(melhor_111)
        rel['reranker_melhor_nota_abaixo_de_nas_111'] = dict(
            {str(x): sum(1 for v in melhor_111 if v < x) for x in (0.05, 0.1, 0.2, 0.5)}, total=len(melhor_111))
    RELATORIO.parent.mkdir(parents=True, exist_ok=True)
    RELATORIO.write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(rel, ensure_ascii=False, indent=1))


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser()
    ap.add_argument('etapa', choices=('gerar', 'responder', 'resumo'))
    ap.add_argument('--n', type=int, default=120)
    a = ap.parse_args()
    PASTA.mkdir(parents=True, exist_ok=True)
    dict(gerar=lambda: gerar(a.n), responder=responder, resumo=resumo)[a.etapa]()


if __name__ == '__main__':
    main()
