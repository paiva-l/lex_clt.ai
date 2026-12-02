"""Experimento da v3.6 (tool calling na escolha) em lote no Kaggle, 2026-12-01. Ver src/integracao/ferramentas.py.

O Kaggle não tem a base, então a geração vai em duas rodadas, com a busca da ferramenta rodando aqui no meio:
  preparar   pedidos da v3.5 (mesmas perguntas, mesmas fontes, mesma data) → pedidos da v3.6 (só a escolha muda)
             grava <destino>/rodada1/{dataset,kernel}
  (Kaggle)   rodada 1: quem chama a ferramenta sai como pendente; quem não chama já tem a resposta
             baixar a saída do kernel em <destino>/rodada1/resultados/respostas.jsonl
  continuar  executa as buscas pedidas pelos pendentes na base local (busca_ferramenta.ExecutorFerramentas)
             grava <destino>/rodada2/{dataset,kernel}
  (Kaggle)   rodada 2: escolha com os resultados e redação → <destino>/rodada2/resultados/respostas.jsonl
  importar   junta as duas rodadas no formato do validador (como scripts/importar_geracao_duas_etapas.py)
             grava <destino>_efetivos/{dataset,resultados} e imprime o resumo do uso da ferramenta
  comparar   v3.5 × v3.6 pelo validador do serviço; grava reports/integracao/ferramentas/comparacao_<destino>.csv
Tudo em output/kaggle (fora do Git). Uso:
  python scripts/geracao_ferramentas.py preparar --origem geracao_v3_5 --destino geracao_v3_6_ferramentas
  python scripts/geracao_ferramentas.py continuar --destino geracao_v3_6_ferramentas
  python scripts/geracao_ferramentas.py importar --destino geracao_v3_6_ferramentas
"""
import argparse
import json
import shutil
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.integracao import duas_etapas as de  # noqa: E402
from src.integracao import ferramentas as fe  # noqa: E402
from src.integracao.busca_ferramenta import gatilho, pistas  # noqa: E402
from src.integracao.context_window import ContextWindowExceeded, validar_janela_contexto  # noqa: E402
from src.integracao.geracao import _hash  # noqa: E402
from src.integracao.servico import _para_contagem, cabe_na_janela  # noqa: E402

KAGGLE = ROOT / 'output/kaggle'
KERNEL = ROOT / 'scripts/kaggle/gerar_respostas_ferramentas.py'
USUARIO_KAGGLE = 'laisapaiva93'
MODULOS = ('ferramentas.py', 'duas_etapas.py', 'prompt_juridico.py')


def ler(caminho):
    return [json.loads(l) for l in Path(caminho).read_text(encoding='utf-8').splitlines() if l.strip()]


def gravar(caminho, linhas):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open('w', encoding='utf-8', newline='\n') as f:
        for l in linhas:
            f.write(json.dumps(l, ensure_ascii=False) + '\n')


def pacote_kaggle(pasta, pedidos, nome):
    """Dataset (pedidos + módulos) e kernel de uma rodada."""
    dataset_nome, kernel_nome = f'lexia-{nome}-pedidos', f'lexia-qwen3-{nome}'
    gravar(pasta / 'dataset/pedidos.jsonl', pedidos)
    for m in MODULOS:
        shutil.copyfile(ROOT / 'src/integracao' / m, pasta / 'dataset' / m)
    (pasta / 'dataset/dataset-metadata.json').write_text(json.dumps(dict(
        title=dataset_nome, id=f'{USUARIO_KAGGLE}/{dataset_nome}', licenses=[dict(name='unknown')],
        description=('Pedidos privados do experimento v3.6 do LexIA (tool calling na escolha de fontes), com o código '
                     'das etapas. Contém trechos de decisões não anonimizados integralmente; não redistribuir.')),
        indent=2, ensure_ascii=False), encoding='utf-8')
    (pasta / 'kernel').mkdir(parents=True, exist_ok=True)
    shutil.copyfile(KERNEL, pasta / 'kernel/gerar_respostas.py')
    meta = json.loads((KAGGLE / 'geracao/kernel/kernel-metadata.json').read_text(encoding='utf-8'))
    meta.update(id=f'{USUARIO_KAGGLE}/{kernel_nome}', title=kernel_nome, dataset_sources=[f'{USUARIO_KAGGLE}/{dataset_nome}'])
    (pasta / 'kernel/kernel-metadata.json').write_text(json.dumps(meta, indent=2), encoding='utf-8')
    print('dataset:', (pasta / 'dataset').relative_to(ROOT), f'({dataset_nome}) · kernel:',
          (pasta / 'kernel').relative_to(ROOT), f'({kernel_nome})')


def hash_pedido(p):
    e = p['escolha']
    partes = [p['modelo'], p['opcoes'], e['mensagens'], e['formato'], e['ferramentas'], p['acrescimo_sistema'],
              p['redacao']['complemento'], [(f['unidade'], f['conteudo']) for f in p['fontes']]]
    if p.get('insistir'):          # sem o campo, o hash é o dos pedidos de antes da insistência
        partes.append('insistir')
    return _hash(*partes)


def preparar(args):
    origem = ler(KAGGLE / args.origem / 'dataset/pedidos.jsonl')
    novos, acima, sem_gatilho = [], [], []
    for p in origem:
        if not p.get('precisa_llm'):
            novos.append(p)
            continue
        if p.get('modo') != 'duas_etapas':
            raise SystemExit(f"{p['pergunta_id']}: a origem precisa ser uma geração em duas etapas (v3.4 ou v3.5)")
        lista = pistas(p['fontes'], p['pergunta_sanitizada'])
        if not args.todas and not gatilho(lista):
            sem_gatilho.append(p['pergunta_id'])     # pedido idêntico ao da origem: o importar usa a resposta dela
            continue
        novo = fe.converter_pedido(p, lista)
        novo.pop('escolha_origem')               # o lote não volta à v3.5: a comparação usa a geração de origem
        ferramenta = dict(role='system', content=json.dumps(fe.FERRAMENTA, ensure_ascii=False))
        # pior caso da insistência: o JSON da escolha (até o limite de saída) e o pedido para buscar
        insistencia = fe._insistencia('x' * 4 * fe.OPCOES_FERRAMENTAS['num_predict'], 'x' * 400) if novo['insistir'] else []
        try:
            j = validar_janela_contexto(_para_contagem(novo['escolha']['mensagens'] + insistencia) + [ferramenta],
                                        max_context_tokens=p['opcoes']['num_ctx'],
                                        max_output_tokens=fe.OPCOES_FERRAMENTAS['num_predict'])
        except ContextWindowExceeded as erro:
            acima.append(f"{p['pergunta_id']} ({erro.budget.estimated_input_tokens})")
            continue
        novo.update(origem=args.origem, pedido_origem_sha256=p['pedido_sha256'],
                    janela_contexto=dict(p.get('janela_contexto') or {}, escolha_ferramentas=j.para_dict()))
        novo['pedido_sha256'] = hash_pedido(novo)
        novos.append(novo)
    if acima:
        raise SystemExit(f'pedidos acima da janela de contexto (nada gravado): {acima}')
    pacote_kaggle(KAGGLE / args.destino / 'rodada1', novos, args.destino.replace('_', '-') + '-r1')
    (KAGGLE / args.destino / 'sem_gatilho.json').write_text(json.dumps(dict(origem=args.origem, perguntas=sem_gatilho),
                                                                       indent=1), encoding='utf-8')
    print(f"{len(novos)} pedidos ({sum(1 for p in novos if p.get('precisa_llm'))} com LLM e a ferramenta) · escolha {fe.VERSAO}"
          f" · sem gatilho (iguais à origem, fora do Kaggle): {len(sem_gatilho)}")


def continuar(args):
    from src.integracao.busca_ferramenta import ExecutorFerramentas
    from src.integracao.recuperacao import Configuracao, Recuperador
    from src.storage.pgvector_store import load_database_url

    base = KAGGLE / args.destino
    pedidos = {p['pergunta_id']: p for p in ler(base / 'rodada1/dataset/pedidos.jsonl')}
    pendentes = [r for r in ler(base / 'rodada1/resultados/respostas.jsonl') if r['pendente']]
    rec = Recuperador(load_database_url(ROOT / '.env.pgvector.local'), device='cpu', carregar_reranker=True)
    config = Configuracao(**json.loads(args.config)) if args.config else Configuracao()
    executor = ExecutorFerramentas(rec, config)
    novos, achadas = [], Counter()
    try:
        for r in pendentes:
            p = pedidos[r['pergunta_id']]
            if r['pedido_sha256'] != p['pedido_sha256']:
                raise SystemExit(f"{r['pergunta_id']}: a resposta não corresponde ao pedido")
            c = fe.preparar_continuacao(p, r['texto_ferramentas'], r['chamadas'], executor,
                                        cabe=lambda m, f, p=p: cabe_na_janela(p, m, f), previas=r.get('previas'))
            resumo = [dict(aviso=x.get('aviso'), origem=x.get('origem'), fontes=[f['unidade'] for f in x.get('fontes') or []])
                      for x in c['resultados']]
            achadas.update(x['origem'] or 'nada' for x in resumo)
            continuacao = dict(mensagens=c['mensagens'], fontes=c['fontes'], formato=c['formato'], chamadas=c['chamadas'],
                               resultados=resumo, info_ferramentas=r.get('info_ferramentas'),
                               insistiu=bool(r.get('insistiu')))
            novo = dict(p, continuacao=continuacao, continuacao_sha256=_hash(p['pedido_sha256'], c['mensagens'], c['formato']))
            novos.append(novo)
            print(r['pergunta_id'], [(ch['argumentos'].get('base'), ch['argumentos'].get('referencia')) for ch in c['chamadas']],
                  '→', [x['fontes'] or x['aviso'] for x in resumo], flush=True)
    finally:
        rec.fechar()
    pacote_kaggle(base / 'rodada2', novos, args.destino.replace('_', '-') + '-r2')
    print(f'{len(novos)} pendentes continuados · resultados por origem: {dict(achadas)}')


def importar(args):
    base, destino = KAGGLE / args.destino, KAGGLE / f'{args.destino}_efetivos'
    pedidos1 = {p['pergunta_id']: p for p in ler(base / 'rodada1/dataset/pedidos.jsonl')}
    respostas = [r for r in ler(base / 'rodada1/resultados/respostas.jsonl') if not r['pendente']]
    pendentes1 = {r['pergunta_id'] for r in ler(base / 'rodada1/resultados/respostas.jsonl') if r['pendente']}
    pedidos2 = {}
    if (base / 'rodada2/resultados/respostas.jsonl').exists():
        pedidos2 = {p['pergunta_id']: p for p in ler(base / 'rodada2/dataset/pedidos.jsonl')}
        respostas += ler(base / 'rodada2/resultados/respostas.jsonl')
    sem_rodada2 = sorted(pendentes1 - {r['pergunta_id'] for r in respostas if r['rodada'] == 2})
    efetivos, saida, estat = [], [], Counter()
    for r in respostas:
        p = pedidos2[r['pergunta_id']] if r['rodada'] == 2 else pedidos1[r['pergunta_id']]
        if r['pedido_sha256'] != p['pedido_sha256']:
            raise SystemExit(f"{r['pergunta_id']}: a resposta não corresponde ao pedido")
        fontes = p['continuacao']['fontes'] if r['rodada'] == 2 else p['fontes']
        if [f['unidade'] for f in fontes] != r['fontes_escolha']:
            raise SystemExit(f"{r['pergunta_id']}: as fontes da escolha não conferem")
        mensagens, selecionadas = de.montar_redacao(p['pergunta_sanitizada'], fontes, r['escolhidas'], p['data_atual'],
                                                    p['redacao']['complemento'], r['nao_coberto'])
        if mensagens != r['mensagens_redacao']:
            raise SystemExit(f"{r['pergunta_id']}: as mensagens da redação não são reproduzidas")
        novas = [f['unidade'] for f in fontes[len(p['fontes']):]]
        escolhida_nova = any(f['unidade'] in novas for f in selecionadas)
        estat.update(chamou=bool(r['chamadas']), trouxe_fonte=bool(novas), escolheu_nova=escolhida_nova,
                     escolha_refeita=bool(r.get('escolha_refeita')), insistiu=bool(r.get('insistiu')),
                     chamou_depois_de_insistir=bool(r.get('insistiu') and r['chamadas']))
        efetivo = {k: v for k, v in p.items() if k not in ('escolha', 'redacao', 'janela_contexto', 'continuacao')}
        efetivo.update(fontes=selecionadas, mensagens=mensagens, escolhidas=r['escolhidas'], nao_coberto=r['nao_coberto'],
                       fontes_escolha=[f['unidade'] for f in fontes], fontes_novas=novas, fonte_nova_escolhida=escolhida_nova,
                       chamadas=r['chamadas'], resultados_ferramenta=(p.get('continuacao') or {}).get('resultados', []),
                       pedido_ferramentas_sha256=p['pedido_sha256'], pedido_sha256=_hash(p['modelo'], p['opcoes'], mensagens))
        efetivos.append(efetivo)
        saida.append(dict(pergunta_id=r['pergunta_id'], pedido_sha256=efetivo['pedido_sha256'], modelo=r.get('modelo'),
                          resposta=r.get('resposta'), done_reason=r.get('done_reason'), prompt_tokens=r.get('prompt_tokens'),
                          tokens_saida=r.get('tokens_saida'), segundos=r.get('segundos'), rodada=r['rodada']))
    for e in efetivos:
        e['ferramenta_oferecida'] = True
    efetivos += [p for p in pedidos1.values() if not p.get('precisa_llm')]
    # Perguntas sem gatilho: o pedido é o da origem (v3.5), então a resposta também é a dela.
    reaproveitadas = 0
    if (base / 'sem_gatilho.json').exists():
        sg = json.loads((base / 'sem_gatilho.json').read_text(encoding='utf-8'))
        ids = set(sg['perguntas'])
        if ids:
            origem = KAGGLE / f"{sg['origem']}_efetivos"
            ped_o = {p['pergunta_id']: p for p in ler(origem / 'dataset/pedidos.jsonl')}
            for r in ler(origem / 'resultados/respostas.jsonl'):
                if r['pergunta_id'] in ids:
                    efetivos.append(dict(ped_o[r['pergunta_id']], ferramenta_oferecida=False, chamadas=[], fontes_novas=[],
                                         fonte_nova_escolhida=False))
                    saida.append(dict(r, rodada=0))
                    reaproveitadas += 1
            if reaproveitadas != len(ids):
                raise SystemExit(f"faltam respostas da origem para perguntas sem gatilho: {len(ids) - reaproveitadas}")
    gravar(destino / 'dataset/pedidos.jsonl', efetivos)
    gravar(destino / 'resultados/respostas.jsonl', saida)
    print(f"{len(saida)} respostas ({len(saida) - reaproveitadas} com a ferramenta oferecida, {reaproveitadas} da origem) · "
          f"chamaram a ferramenta: {estat['chamou']} · trouxeram fonte nova: {estat['trouxe_fonte']} · "
          f"escolheram a fonte nova: {estat['escolheu_nova']} · escolha refeita com esquema: {estat['escolha_refeita']} · "
          f"insistência: {estat['insistiu']} (chamaram depois: {estat['chamou_depois_de_insistir']})")
    if sem_rodada2:
        print(f'pendentes da rodada 1 sem resposta na rodada 2: {sem_rodada2}')
    print('saída:', destino.relative_to(ROOT))


def compor(args):
    """Monta as rodadas do `--destino` com as respostas de uma execução anterior (`--base`), sem gastar GPU de novo.

    Vale só quando os pedidos são idênticos: o hash de cada pedido do destino (preparado com o gatilho) é conferido
    com o da base, assim como o da continuação na rodada 2. Pedidos idênticos dão as respostas que a base já obteve
    (a medição de 2026-12-01 mostrou o veredito estável com o mesmo pedido: mudou em 1 de 57)."""
    base, destino = KAGGLE / args.base, KAGGLE / args.destino
    pedidos = {p['pergunta_id']: p for p in ler(destino / 'rodada1/dataset/pedidos.jsonl') if p.get('precisa_llm')}
    base1 = {p['pergunta_id']: p for p in ler(base / 'rodada1/dataset/pedidos.jsonl')}
    for pid, p in pedidos.items():
        if pid not in base1 or base1[pid]['pedido_sha256'] != p['pedido_sha256']:
            raise SystemExit(f'{pid}: o pedido do destino não é o mesmo da base; rode o Kaggle para ele')
    r1 = [r for r in ler(base / 'rodada1/resultados/respostas.jsonl') if r['pergunta_id'] in pedidos]
    if len(r1) != len(pedidos):
        raise SystemExit('a base não tem resposta da rodada 1 para todos os pedidos do destino')
    gravar(destino / 'rodada1/resultados/respostas.jsonl', r1)
    pendentes = {r['pergunta_id'] for r in r1 if r['pendente']}
    if pendentes:
        p2 = [p for p in ler(base / 'rodada2/dataset/pedidos.jsonl') if p['pergunta_id'] in pendentes]
        r2 = [r for r in ler(base / 'rodada2/resultados/respostas.jsonl') if r['pergunta_id'] in pendentes]
        if len(p2) != len(pendentes) or len(r2) != len(pendentes):
            raise SystemExit('a base não tem a rodada 2 de todos os pendentes')
        pacote_kaggle(destino / 'rodada2', p2, args.destino.replace('_', '-') + '-r2')
        gravar(destino / 'rodada2/resultados/respostas.jsonl', r2)
    print(f'{len(r1)} respostas da rodada 1 e {len(pendentes)} da rodada 2 reaproveitadas de {args.base} (pedidos conferidos pelo hash)')
    importar(args)


def comparar(args):
    """v3.5 × v3.6 pelo validador do serviço (servico.avaliar), pergunta a pergunta. Grava só identificadores,
    fontes e códigos em reports/integracao/ferramentas/ (sem o texto das perguntas e das respostas)."""
    import csv
    from src.integracao.servico import avaliar

    def carregar(pasta):
        pedidos = {p['pergunta_id']: p for p in ler(KAGGLE / pasta / 'dataset/pedidos.jsonl')}
        return {r['pergunta_id']: (pedidos[r['pergunta_id']], r) for r in ler(KAGGLE / pasta / 'resultados/respostas.jsonl')}

    antes, depois = carregar(f'{args.origem}_efetivos'), carregar(f'{args.destino}_efetivos')
    linhas, total = [], Counter()
    for pid in sorted(set(antes) & set(depois)):
        resultado = {}
        for rotulo, (p, r) in (('v3_5', antes[pid]), ('v3_6', depois[pid])):
            # a redação é texto livre: sem o formato JSON da v3, como no serviço (servico.pedido_redacao)
            motivo, codigos, _ = avaliar(dict(p, formato=None), r.get('resposta') or '', dict(done_reason=r.get('done_reason')))
            resultado[rotulo] = dict(motivo=motivo, codigos=codigos, fontes=[f['unidade'] for f in p['fontes']])
        p6 = depois[pid][0]
        mesmas = resultado['v3_5']['fontes'] == resultado['v3_6']['fontes']
        total.update(**{'aprovada_v3_5': resultado['v3_5']['motivo'] is None, 'aprovada_v3_6': resultado['v3_6']['motivo'] is None,
                        'mesmas_fontes': mesmas, 'chamou': bool(p6.get('chamadas')),
                        'escolheu_nova': bool(p6.get('fonte_nova_escolhida'))})
        linhas.append(dict(pergunta_id=pid, chamou_ferramenta=bool(p6.get('chamadas')), fontes_novas='|'.join(p6.get('fontes_novas') or []),
                           fonte_nova_escolhida=bool(p6.get('fonte_nova_escolhida')), mesmas_fontes_redacao=mesmas,
                           v3_5_motivo=resultado['v3_5']['motivo'] or 'aprovada', v3_5_codigos='|'.join(resultado['v3_5']['codigos']),
                           v3_6_motivo=resultado['v3_6']['motivo'] or 'aprovada', v3_6_codigos='|'.join(resultado['v3_6']['codigos']),
                           v3_5_fontes='|'.join(resultado['v3_5']['fontes']), v3_6_fontes='|'.join(resultado['v3_6']['fontes'])))
    saida = ROOT / 'reports/integracao/ferramentas' / f'comparacao_{args.destino}.csv'
    saida.parent.mkdir(parents=True, exist_ok=True)
    with saida.open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(linhas[0]))
        w.writeheader()
        w.writerows(linhas)
    n = len(linhas)
    print(f"{n} perguntas · aprovadas na 1ª passada: v3.5 {total['aprovada_v3_5']} · v3.6 {total['aprovada_v3_6']} · "
          f"mesmas fontes na redação: {total['mesmas_fontes']} · chamaram a ferramenta: {total['chamou']} · "
          f"escolheram a fonte nova: {total['escolheu_nova']}")
    for l in linhas:
        if l['v3_5_motivo'] != l['v3_6_motivo'] or l['chamou_ferramenta']:
            print(f"  {l['pergunta_id']}: v3.5 {l['v3_5_motivo']} {l['v3_5_codigos']} → v3.6 {l['v3_6_motivo']} {l['v3_6_codigos']}"
                  f"{' · ferramenta' if l['chamou_ferramenta'] else ''}{' · fonte nova escolhida' if l['fonte_nova_escolhida'] else ''}")
    print('saída:', saida.relative_to(ROOT))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest='acao', required=True)
    a = sub.add_parser('preparar')
    a.add_argument('--origem', required=True, help='geração em duas etapas em output/kaggle (ex.: geracao_v3_5)')
    a.add_argument('--destino', required=True)
    a.add_argument('--todas', action='store_true',
                   help='oferece a ferramenta a todas as perguntas (como na 1ª medição), sem o gatilho')
    b = sub.add_parser('continuar')
    b.add_argument('--destino', required=True)
    b.add_argument('--config', default=None, help='JSON com alterações da Configuracao da busca (padrão: a da v3.5)')
    c = sub.add_parser('importar')
    c.add_argument('--destino', required=True)
    d = sub.add_parser('comparar')
    d.add_argument('--origem', required=True, help='geração de origem (ex.: geracao_v3_5); usa <origem>_efetivos')
    d.add_argument('--destino', required=True)
    e = sub.add_parser('compor')
    e.add_argument('--base', required=True, help='execução anterior com os mesmos pedidos (ex.: geracao_v3_6_ferramentas)')
    e.add_argument('--destino', required=True)
    args = ap.parse_args()
    dict(preparar=preparar, continuar=continuar, importar=importar, comparar=comparar, compor=compor)[args.acao](args)


if __name__ == '__main__':
    main()
