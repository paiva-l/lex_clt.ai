"""Registra a versão congelada do LexIA (v3.5, 2026-11-24): o que vai para produção e para o juiz 27B.

Decisão da usuária: depois da segunda passada da v3.5, a versão fica congelada. Uma versão nova só se o juiz 27B ou o
advogado revisor apontarem um erro concreto.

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

from src.integracao import complementar, duas_etapas, guardrails, prompt_juridico, recuperacao  # noqa: E402

VERSAO = 'v3.5'
DATA = '2026-11-24'
DESTINO = ROOT / 'src/integracao/versao_congelada.json'
GERACAO = ROOT / 'output/kaggle/geracao_v3_5'
REVISAO = ROOT / 'output/kaggle/geracao_v3_5_efetivos_revisao'


def sha(texto):
    return hashlib.sha256(texto.encode('utf-8')).hexdigest()


def sha_arquivo(caminho):
    """Hash do conteúdo com fim de linha normalizado (o Git no Windows troca LF por CRLF)."""
    return sha(Path(caminho).read_bytes().decode('utf-8').replace('\r\n', '\n'))


def pecas():
    """As peças que mudam a resposta, no estado atual do código."""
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


def main():
    pedidos = [json.loads(l) for l in (GERACAO / 'dataset/pedidos.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()]
    com_llm = [p for p in pedidos if p.get('precisa_llm')]
    modelos = {(p['modelo'], json.dumps(p['opcoes'], sort_keys=True)) for p in com_llm}
    if len(modelos) != 1 or {p.get('versao_escolha') for p in com_llm} != {VERSAO}:
        raise SystemExit('os pedidos da v3.5 não têm um só modelo, opções e versão de escolha (nada gravado)')
    modelo, opcoes = modelos.pop()
    registro = dict(
        versao=VERSAO, data=DATA,
        descricao=('Busca nas 3 bases (3 artigos, 3 decisões, 3 precedentes), escolha de até 2 fontes com ordem de '
                   'preferência (v3.5), redação só com elas (prompt v3 + regra 26), validador v3 e segunda passada '
                   'com busca complementar dentro do limite de 2 fontes.'),
        modelo=modelo, opcoes=json.loads(opcoes), pecas=pecas(),
        evidencias=dict(
            pedidos_geracao_sha256=sha_arquivo(GERACAO / 'dataset/pedidos.jsonl'),
            respostas_geracao_sha256=sha_arquivo(GERACAO / 'resultados/respostas.jsonl'),
            pedidos_revisao_sha256=sha_arquivo(REVISAO / 'dataset/pedidos.jsonl'),
            respostas_revisao_sha256=sha_arquivo(REVISAO / 'resultados/respostas.jsonl'),
            kernel_geracao='laisapaiva93/lexia-geracao-qwen3-v3-5',
            kernel_revisao='laisapaiva93/lexia-revisao-qwen3-v3-5-efetivos'),
        descongelar='Só se o juiz 27B ou o advogado revisor apontarem um erro concreto. Gerar um registro novo com outra versão.',
    )
    DESTINO.write_text(json.dumps(registro, indent=2, ensure_ascii=False) + '\n', encoding='utf-8', newline='\n')
    print('registro:', DESTINO.relative_to(ROOT), '· peças:', len(registro['pecas']))


if __name__ == '__main__':
    main()
