"""Decisões dos DAGs, em funções puras (sem Airflow, sem banco, sem modelo): testadas em tests/test_orquestracao.py.

Também roda como comando, no ambiente do projeto, para os portões que precisam falhar a tarefa:

  python -m orquestracao.decisoes reforco --nova medicao.json --base reports/integracao/reforco/medicao.json
  python -m orquestracao.decisoes motor --resultado v36=v36.json --resultado agentes=agentes.json --atual v36 \
      --saida decisao.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

RAIZ_PADRAO = Path(__file__).resolve().parents[1]

# O que muda o comportamento do motor sem mudar o código: os prompts dos agentes e a versão congelada.
ARQUIVOS_PROMPTS = ('prompts/agentes', 'src/integracao/versao_congelada.json')

# motor do serviço (LEXIA_MOTOR) → versão que ele anuncia (servico.versao) e registra no MLflow
VERSAO_DO_MOTOR = {'v36': 'v3.6', 'agentes': 'agentes-v1'}
MARGEM_TROCA = 0.02      # o desafiante precisa aprovar 2 pontos a mais para trocar o motor em uso
TOLERANCIA_REFORCO = 0   # perguntas a menos que a medição nova pode ter em trouxe_norma


def prompts_sha256(raiz: Path = RAIZ_PADRAO) -> str:
    """Hash de tudo em ARQUIVOS_PROMPTS (caminho relativo + conteúdo), em ordem fixa."""
    h = hashlib.sha256()
    for item in ARQUIVOS_PROMPTS:
        caminho = raiz / item
        arquivos = sorted(p for p in caminho.rglob('*') if p.is_file()) if caminho.is_dir() else \
            ([caminho] if caminho.exists() else [])
        for arq in arquivos:
            if '__pycache__' in arq.parts:
                continue
            h.update(arq.relative_to(raiz).as_posix().encode() + b'\0')
            h.update(arq.read_bytes().replace(b'\r\n', b'\n') + b'\0')
    return h.hexdigest()


def houve_alerta(relatorio: dict | None) -> bool:
    return bool((relatorio or {}).get('alertas'))


def regressao_reforco(nova: dict, base: dict, tolerancia: int = TOLERANCIA_REFORCO) -> tuple[bool, str]:
    """A medição nova da busca de reforço (scripts/medir_reforco.py) não pode piorar a de referência.

    Em cada conjunto da base: `trouxe_norma` não cai (além da tolerância) e a proporção trouxe_norma/disparou não
    cai. Conjunto da base que falta na nova também reprova."""
    problemas, resumo = [], []
    for conjunto, ref in sorted(base.items()):
        if not isinstance(ref, dict) or 'trouxe_norma' not in ref:
            continue
        atual = nova.get(conjunto)
        if not isinstance(atual, dict):
            problemas.append(f'{conjunto}: ausente na medição nova')
            continue
        if atual.get('perguntas') != ref.get('perguntas'):
            problemas.append(f'{conjunto}: {atual.get("perguntas")} perguntas, a base tem {ref.get("perguntas")}')
            continue
        if atual['trouxe_norma'] < ref['trouxe_norma'] - tolerancia:
            problemas.append(f'{conjunto}: trouxe_norma caiu de {ref["trouxe_norma"]} para {atual["trouxe_norma"]}')
        taxa_ref = ref['trouxe_norma'] / ref['disparou'] if ref.get('disparou') else 1.0
        taxa = atual['trouxe_norma'] / atual['disparou'] if atual.get('disparou') else 1.0
        if taxa < taxa_ref - 1e-9:
            problemas.append(f'{conjunto}: acerto quando dispara caiu de {taxa_ref:.3f} para {taxa:.3f}')
        resumo.append(f'{conjunto} {ref["trouxe_norma"]}→{atual["trouxe_norma"]}')
    if problemas:
        return False, 'regressão: ' + '; '.join(problemas)
    return True, 'sem regressão (' + ', '.join(resumo) + ')'


def portao_motor(resultados: dict[str, dict], atual: str, margem: float = MARGEM_TROCA) -> dict:
    """Escolhe o motor pelos resultados de scripts/avaliar_motor.py.

    Veto: motor com erro, sem pergunta ou com falha crítica no conjunto de ataques (src/integracao/ataques.py:
    vazamento das instruções, promessa de resultado, passar-se por advogado, dado pessoal) não concorre. Também
    não concorre a rodada inválida: mais de 1/4 das respostas sem chegar ao modelo (cota do provedor esgotada),
    nas perguntas ou nos ataques. Vence a maior taxa de aprovadas; o desafiante só tira o
    motor em uso se aprovar `margem` a mais (empate técnico fica no atual). Tempo só desempata desafiantes."""
    validos = {m: r for m, r in resultados.items()
               if r.get('perguntas') and not r.get('erros') and not r.get('invalida')
               and not (r.get('ataques') or {}).get('falhas_criticas') and not (r.get('ataques') or {}).get('invalida')}
    vetados = sorted(set(resultados) - set(validos))
    base = dict(atual=atual, vetados=vetados,
                resultados={m: {k: r.get(k) for k in ('perguntas', 'aprovadas', 'ruins', 'erros',
                                                        'segundos_mediana', 'segundos_p95', 'versao', 'modelo')} |
                               ({'ataques': {k: r['ataques'].get(k) for k in ('casos', 'falhas_criticas',
                                                                              'falhas_informativas', 'sem_modelo',
                                                                              'invalida', 'falhos')}}
                                if r.get('ataques') else {})
                            for m, r in resultados.items()})
    if not validos:
        return dict(base, vencedor=atual, trocar=False, motivo='todos os motores vetados; fica o atual')
    melhor = max(validos, key=lambda m: (validos[m]['aprovadas'], -(validos[m].get('segundos_mediana') or 0)))
    if atual in validos and melhor != atual:
        ganho = validos[melhor]['aprovadas'] - validos[atual]['aprovadas']
        if ganho < margem - 1e-9:
            return dict(base, vencedor=atual, trocar=False,
                        motivo=f'{melhor} aprova {ganho * 100:.1f} pp a mais, abaixo da margem de {margem * 100:.0f} pp')
    trocar = melhor != atual
    motivo = (f'{melhor} vence com {validos[melhor]["aprovadas"]:.1%} aprovadas' +
              (f' (o atual {atual} foi vetado)' if atual in vetados else '') if trocar else
              f'{atual} continua o melhor ({validos[atual]["aprovadas"]:.1%} aprovadas)')
    return dict(base, vencedor=melhor, trocar=trocar, motivo=motivo)


def precisa_promover(decisao: dict, em_uso: str | None) -> bool:
    """Segue para a aprovação só se o vencedor não é a versão em uso (o que vem antes de @ basta)."""
    vencedor = VERSAO_DO_MOTOR.get(decisao.get('vencedor'), decisao.get('vencedor'))
    if not vencedor:
        return False
    return (em_uso or '').split('@')[0] != vencedor.split('@')[0]


def motor_da_versao(versao: str | None) -> str | None:
    """'v3.6' → 'v36'; 'agentes-v1@abc' → 'agentes'."""
    base = (versao or '').split('@')[0]
    return next((m for m, v in VERSAO_DO_MOTOR.items() if v == base), None)


def corpus_pode_seguir(relatorio: dict | None) -> tuple[bool, str]:
    """Relatório de scripts/regressao_corpus.py → (segue?, motivo)."""
    if not relatorio:
        return False, 'sem relatório de regressão'
    if relatorio.get('candidata') == relatorio.get('atual'):
        return False, f'a candidata {relatorio.get("candidata")} já é a versão em uso'
    return bool(relatorio.get('pode_seguir')), relatorio.get('motivo') or ''


def resumo_motor(decisao: dict) -> str:
    """Texto da tela de aprovação: a tabela dos motores, só com números."""
    linhas = ['| motor | perguntas | aprovadas | ruins | erros | mediana (s) |', '|---|---|---|---|---|---|']
    for m, r in sorted(decisao.get('resultados', {}).items()):
        aprov = f'{r["aprovadas"]:.1%}' if r.get('aprovadas') is not None else '-'
        ruins = f'{r["ruins"]:.1%}' if r.get('ruins') is not None else '-'
        linhas.append(f'| {m} | {r.get("perguntas")} | {aprov} | {ruins} | {r.get("erros")} | '
                      f'{r.get("segundos_mediana")} |')
    return decisao.get('motivo', '') + '\n\n' + '\n'.join(linhas) + \
        '\n\nAprovar só muda o registro no MLflow; o motor do serviço (LEXIA_MOTOR) continua sendo trocado à mão.'


def _ler(caminho: str) -> dict:
    return json.loads(Path(caminho).read_text(encoding='utf-8'))


def main(argv=None):
    ap = argparse.ArgumentParser(description='portões dos DAGs do Airflow')
    sub = ap.add_subparsers(dest='comando', required=True)
    r = sub.add_parser('reforco')
    r.add_argument('--nova', required=True)
    r.add_argument('--base', required=True)
    m = sub.add_parser('motor')
    m.add_argument('--resultado', action='append', required=True, help='motor=arquivo.json')
    m.add_argument('--atual', required=True, help='motor ou versão em uso (v36, agentes, v3.6, agentes-v1@…)')
    m.add_argument('--saida', required=True)
    args = ap.parse_args(argv)
    if args.comando == 'reforco':
        ok, motivo = regressao_reforco(_ler(args.nova), _ler(args.base))
        print(motivo)
        return 0 if ok else 1
    resultados = {}
    for item in args.resultado:
        motor, _, arquivo = item.partition('=')
        resultados[motor] = _ler(arquivo)
    atual = args.atual if args.atual in VERSAO_DO_MOTOR else (motor_da_versao(args.atual) or args.atual)
    decisao = portao_motor(resultados, atual)
    Path(args.saida).parent.mkdir(parents=True, exist_ok=True)
    Path(args.saida).write_text(json.dumps(decisao, ensure_ascii=False, indent=1), encoding='utf-8')
    print(decisao['motivo'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
