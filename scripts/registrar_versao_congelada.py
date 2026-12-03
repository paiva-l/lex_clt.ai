"""Registra a versão congelada do LexIA: o que vai para produção e para o juiz 27B.

Histórico:
  - v3.5 (2026-11-24): congelada depois da segunda passada. Registro preservado em
    src/integracao/versao_congelada_v3_5.json (o teste confere que a v3.5 continua reproduzível).
  - v3.6 (2026-12-03, decisão da usuária): a v3.5 mais a escolha com a ferramenta buscar_fontes, só quando há gatilho
    (instrução 2, insistência e limpeza do nao_coberto). Na medição do Kaggle, empatou com a v3.5 na 1ª passada
    (96/111 e 19/20) e trouxe 5 fontes novas escolhidas. Promovida antes do juiz 27B, que ainda estava na fila.

O registro guarda o hash de cada peça que muda a resposta (prompts, regras, configuração da busca, legislação,
modelo e opções) e dos pedidos e respostas da v3.5. O teste `tests/test_integracao_versao_congelada.py` compara o
código com este registro: se alguém mudar um prompt, a configuração ou o validador, o teste falha e aponta a peça.
Para descongelar de propósito, gere o registro de novo com outro nome de versão.

Grava: src/integracao/versao_congelada.json (versionado; só hashes e parâmetros, sem texto de perguntas ou decisões)
Uso:   python scripts/registrar_versao_congelada.py
"""
import dataclasses
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.integracao import busca_ferramenta, complementar, duas_etapas, ferramentas, guardrails, prompt_juridico, recuperacao  # noqa: E402,E501

VERSAO = 'v3.6'
DATA = '2026-12-03'
DESTINO = ROOT / 'src/integracao/versao_congelada.json'
REGISTRO_V3_5 = ROOT / 'src/integracao/versao_congelada_v3_5.json'
KAGGLE = ROOT / 'output/kaggle'
MEDICOES = ('geracao_v3_6_insistencia', 'externo_01_v3_6_insistencia')


def sha(texto):
    return hashlib.sha256(texto.encode('utf-8')).hexdigest()


def sha_arquivo(caminho):
    """Hash do conteúdo com fim de linha normalizado (o Git no Windows troca LF por CRLF)."""
    return sha(Path(caminho).read_bytes().decode('utf-8').replace('\r\n', '\n'))


def pecas_v3_5():
    """As peças da v3.5 que mudam a resposta, no estado atual do código (a v3.6 as mantém todas)."""
    return {
        'prompt_sistema_v3': sha(prompt_juridico.SYSTEM_PROMPT_LEGAL_V3),
        'escolha_sistema': sha(duas_etapas.SISTEMA_ESCOLHA),
        'regra_26_e_exemplos': sha(duas_etapas.acrescimo_sistema()),
        'max_fontes': duas_etapas.MAX_FONTES,
        'opcoes_escolha': duas_etapas.OPCOES_ESCOLHA,
        'max_fontes_revisao': complementar.MAX_FONTES_DUAS_ETAPAS,
        'limite_fontes_novas_revisao': complementar.LIMITE,
        'bloqueantes_validador_v3': sorted(guardrails.BLOQUEANTES_V3),
        'configuracao_busca': json.loads(json.dumps(dataclasses.asdict(recuperacao.Configuracao()), default=list)),
        'versao_legislacao': recuperacao.VERSAO_LEGISLACAO,
        'datasets_legislacao': list(recuperacao.VERSOES_LEGISLACAO[recuperacao.VERSAO_LEGISLACAO]),
        'embeddings': [recuperacao.MODELO, recuperacao.REVISAO],
        'reranker': recuperacao.RERANKER,
        # os dois módulos que vão para o kernel: o índice das fontes e a montagem das mensagens estão neles
        'codigo_duas_etapas': sha_arquivo(ROOT / 'src/integracao/duas_etapas.py'),
        'codigo_prompt_juridico': sha_arquivo(ROOT / 'src/integracao/prompt_juridico.py'),
        'catalogo_precedentes': sha_arquivo(ROOT / 'src/integracao/situacao_precedentes.json'),
        'alertas_lei_posterior': sha_arquivo(ROOT / 'src/integracao/precedentes_lei_posterior.json'),
    }


def pecas():
    """As peças da versão atual (v3.6): as da v3.5 e as da escolha com a ferramenta."""
    return {
        **pecas_v3_5(),
        'escolha_sistema_v3_6': sha(ferramentas.SISTEMA_ESCOLHA_V3_6),
        'tarefa_escolha_v3_6': sha(ferramentas.TAREFA_V3_6),
        'ferramenta': sha(json.dumps(ferramentas.FERRAMENTA, sort_keys=True, ensure_ascii=False)),
        'ferramenta_parametros': dict(instrucao=ferramentas.INSTRUCAO, insistir=ferramentas.INSISTIR,
                                      max_chamadas=ferramentas.MAX_CHAMADAS,
                                      max_fontes_por_chamada=ferramentas.MAX_FONTES_POR_CHAMADA,
                                      max_fontes_novas=ferramentas.MAX_FONTES_NOVAS,
                                      opcoes_ferramentas=ferramentas.OPCOES_FERRAMENTAS),
        # gatilho, pistas, insistência, limpeza do nao_coberto e o executor da busca estão nestes dois módulos
        'codigo_ferramentas': sha_arquivo(ROOT / 'src/integracao/ferramentas.py'),
        'codigo_busca_ferramenta': sha_arquivo(ROOT / 'src/integracao/busca_ferramenta.py'),
    }


def main():
    v3_5 = json.loads(REGISTRO_V3_5.read_text(encoding='utf-8'))
    evidencias, modelos = {}, set()
    for nome in MEDICOES:
        for rodada in ('rodada1', 'rodada2'):
            base = KAGGLE / nome / rodada
            pedidos = [json.loads(l) for l in (base / 'dataset/pedidos.jsonl').read_text(encoding='utf-8').splitlines()
                       if l.strip()]
            modelos |= {(p['modelo'], json.dumps(p['opcoes'], sort_keys=True)) for p in pedidos}
            evidencias[f'{nome}_{rodada}_pedidos_sha256'] = sha_arquivo(base / 'dataset/pedidos.jsonl')
            evidencias[f'{nome}_{rodada}_respostas_sha256'] = sha_arquivo(base / 'resultados/respostas.jsonl')
            evidencias[f'{nome}_{rodada}_kernel'] = json.loads((base / 'kernel/kernel-metadata.json').read_text(encoding='utf-8'))['id']
    if modelos != {(v3_5['modelo'], json.dumps(v3_5['opcoes'], sort_keys=True))}:
        raise SystemExit('as medições da v3.6 não usam o modelo e as opções da v3.5 (nada gravado)')
    registro = dict(
        versao=VERSAO, data=DATA,
        descricao=('v3.5 (busca nas 3 bases, escolha de até 2 fontes, redação com prompt v3 + regra 26, validador v3, '
                   'segunda passada e fallback) com a escolha da v3.6: quando há gatilho (nenhuma lei entregue é a regra '
                   'geral, ou uma decisão cita um artigo de código que falta), a escolha recebe a ferramenta '
                   'buscar_fontes com a instrução 2 e as pistas, insiste uma vez se declarar falta sem buscar, e o '
                   'nao_coberto vai para a redação sem nomes de normas. Sem gatilho, o pedido é o da v3.5.'),
        modelo=v3_5['modelo'], opcoes=v3_5['opcoes'], pecas=pecas(),
        medicao=dict(aprovadas_1a_passada_111=dict(v3_5=96, v3_6=96), aprovadas_1a_passada_externo_01=dict(v3_5=19, v3_6=19),
                     chamaram_ferramenta_111=13, fontes_novas_escolhidas_111=5,
                     comparacoes=['reports/integracao/ferramentas/comparacao_geracao_v3_6_insistencia.csv',
                                  'reports/integracao/ferramentas/comparacao_externo_01_v3_6_insistencia.csv']),
        evidencias=dict(evidencias, base_v3_5='src/integracao/versao_congelada_v3_5.json'),
        decisao=('Promovida pela usuária em 2026-12-03, com empate no validador e antes do juiz 27B '
                 '(laisapaiva93/lexia-juiz-gemma3-27b-v3-6-fontes-novas, ainda na fila). A segunda passada e o fallback '
                 'não foram medidos com a v3.6.'),
        anterior='v3.5',
        descongelar='Só se o juiz 27B ou o advogado revisor apontarem um erro concreto. Gerar um registro novo com outra versão.',
    )
    DESTINO.write_text(json.dumps(registro, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
    print('registro:', DESTINO.relative_to(ROOT), '· peças:', len(registro['pecas']))


if __name__ == '__main__':
    main()
