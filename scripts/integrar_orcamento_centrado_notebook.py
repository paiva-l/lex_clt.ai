"""Atualiza código histórico por snapshot e acrescenta o protocolo atual sem restaurar Markdown."""
from pathlib import Path
import json,sys,copy
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.jurisprudencia.notebook_preservation import save_notebook,sha

def main():
    path=ROOT/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb'
    before=path.read_bytes();book=json.loads(before);original=copy.deepcopy(book)
    if any(c['id']=='v5_protocolo_atual' for c in book['cells']):raise RuntimeError('Protocolo já integrado: atualize seletivamente sem restaurar textos.')
    for cell in book['cells']:
        if cell['id']=='v4_gabarito_status':
            code=''.join(cell['source']).replace(
                "GABARITO_PILOTO = suporte_piloto.load_questions(ROOT)",
                "PONTEIRO_HISTORICO = json.loads((ROOT / 'reports/jurisprudencia/piloto_bge/ativa.json').read_text(encoding='utf-8'))\nGABARITO_HISTORICO = ROOT / PONTEIRO_HISTORICO['pasta_relatorios'] / 'gabarito_snapshot.jsonl'\nGABARITO_PILOTO = [json.loads(linha) for linha in GABARITO_HISTORICO.read_text(encoding='utf-8').splitlines() if linha.strip()]")
            code=code.replace("audit.hash_file(ROOT / 'data/evaluation/jurisprudencia/perguntas_suporte.jsonl')","audit.hash_file(GABARITO_HISTORICO)")
            cell['source']=code.splitlines(keepends=True)
        if cell['id']=='v4_bge_resultados':
            cell['source']="""# Histórico imutável: oito perguntas e nove acórdãos da execução anterior.
# O protocolo atual, com orçamento centrado e varredura, está nas próximas seções.
RELATORIO_PILOTO = piloto_resultados.render(ROOT)
""".splitlines(keepends=True)
    added=[]
    def cell(kind,ident,text):
        c=dict(cell_type=kind,id=ident,metadata={},source=text.strip().splitlines(keepends=True))
        if kind=='code':c.update(execution_count=None,outputs=[])
        added.append(c);return c
    marker=cell('markdown','v5_marcador_historico',r'''
> **Histórico do primeiro piloto:** as próximas células guardam os resultados anteriores de oito perguntas e nove acórdãos, com seu gabarito por hash. A comparação atual para decidir sobre chunking está na seção **Protocolo atual — orçamento centrado, varredura e diagnóstico por pergunta**, ao final deste notebook. Os corpus diferem; não se atribui uma mudança entre essas execuções apenas à estratégia.
''')
    pos=next(i for i,c in enumerate(book['cells']) if c['id']=='v4_piloto_escopo');book['cells'].insert(pos,marker)
    current=[]
    def add(kind,ident,text):
        c=cell(kind,ident,text);current.append(c)
    add('markdown','v5_protocolo_atual',r'''
## Protocolo atual — orçamento centrado, varredura e diagnóstico por pergunta

**Esta é a comparação atual de ajuste.** São executadas buscas BM25 e BGE-M3 para as **23 perguntas de ajuste**, mantendo as **sete perguntas de teste congeladas**. O gabarito por intervalo foi ampliado de oito para **17 perguntas**, incluindo nove novos casos de rescisão indireta, FGTS, gravidez, acidente de trabalho, discriminação, revistas, terceirização, honorários e retaliação. As três perguntas de ajuste ainda sem intervalo e os três controles comportamentais têm suas buscas registradas, mas não recebem uma nota de suporte inventada.

Os dois recuperadores usam o mesmo corpus versionado de **18 acórdãos**. O ranking disponível é percorrido até preencher o orçamento de **500, 1.000, 2.500 ou 5.000 tokens**, com deduplicação de intervalos e corte da última unidade. **Cinco resultados não são um limite para montar o contexto.** Documento@1/@5/@10 aparecem apenas como diagnóstico secundário.

Na expansão, o recorte é **centrado no parágrafo recuperado**, usando sua posição no documento; ele não começa arbitrariamente no início da seção e não usa o intervalo do gabarito para escolher a janela. A variante `paragrafo_secao` fica dentro da seção e do orçamento. Acrescentam-se sete variantes `paragrafo_janela`, com tetos de **256, 500, 512, 1.000, 1.024, 2.500 e 5.000 tokens**. Esses tamanhos retomam os limites dos experimentos anteriores e os orçamentos de contexto. Janelas consecutivas sobrepostas não contam o mesmo texto duas vezes.

São **seis formas de indexação** e **13 configurações de recuperação/montagem de contexto**. As sete janelas reutilizam os vetores dos parágrafos; não requerem sete novos conjuntos de embeddings. O texto jurídico original protegido e seus offsets são preservados.
''')
    add('code','v5_configuracao_e_gabarito',r'''
from src.jurisprudencia import experimento_orcamento, relatorio_orcamento
RELATORIO_ATUAL, DADOS_ATUAIS = relatorio_orcamento.locate(ROOT)
CONFIG_ATUAL = json.loads((RELATORIO_ATUAL / 'configuracao.json').read_text(encoding='utf-8'))
GABARITO_ATUAL = suporte_piloto.load_questions(ROOT)
RESERVA_ATUAL = piloto_bge.freeze_guard(ROOT, STATE['all_queries'])
assert CONFIG_ATUAL['gabarito_sha256'] == audit.hash_file(ROOT / 'data/evaluation/jurisprudencia/perguntas_suporte.jsonl')
assert not set(CONFIG_ATUAL['consultas_executadas']) & RESERVA_ATUAL
suporte_piloto.validate_questions(GABARITO_ATUAL, {d['registro_id']: d for d in STATE['docs']})
display(pd.DataFrame([{'consultas_ajuste_executadas':len(CONFIG_ATUAL['consultas_executadas']),
    'perguntas_com_intervalos':len(GABARITO_ATUAL),'perguntas_reservadas':len(RESERVA_ATUAL),
    'acordaos_mesmo_corpus':len(CONFIG_ATUAL['documentos']),'configuracoes':len(CONFIG_ATUAL['variantes'])}]))
display(pd.DataFrame([{'query_id':q['query_id'],'intervalos':sum(map(len,q['alternativas_suporte'])),
    'resposta_esperada_circunscrita_ao_acordao':q['resposta_esperada']} for q in GABARITO_ATUAL]))
''')
    add('markdown','v5_estatistica_e_truncamento',r'''
### Como ler os resultados e os diagnósticos

A métrica principal é **Cobertura@T**, resumida por Cobertura@2500. O bootstrap é **pareado por pergunta**, com 2.000 réplicas e seed fixa; vitórias, empates e derrotas usam a diferença de cobertura na mesma pergunta. A coorte das **oito perguntas originais** é apresentada separadamente da coorte ampliada de **17 perguntas**. A escolha do tamanho da janela ainda pertence ao ajuste, sem usar as sete perguntas reservadas e sem declarar um vencedor definitivo pela maior média.

Cada uma das oito perguntas originais tem uma tabela com todas as configurações: cobertura, acerto de documento, posição do primeiro documento esperado, fragmentação, perda potencial de evidência no encoder e explicação da falha. Os CSVs também conservam o diagnóstico das 17 perguntas, os offsets dos trechos realmente entregues e os controles de orçamento. Encontrar o acórdão não equivale a encontrar o fundamento que sustenta a resposta.

Para seção/tema, registramos separadamente: **unidade acima de 8.192 tokens**, **corte real pelo encoder incluindo tokens especiais**, **acerto apoiado em uma unidade que sofreu truncamento** e **evidência entregue que estava além do prefixo codificado**. Uma ablação remove as unidades truncadas e refaz o preenchimento do orçamento. A auditoria ampla codifica também as **sete seções longas do corpus maior**, sem confundir essa auditoria com a avaliação de recuperação no piloto de 18 acórdãos.

Para reproduzir a etapa atual, execute `scripts/run_chunking_orcamento_centrado.py` e depois `relatorio_orcamento.finalize(ROOT)`. O BGE-M3 usa CPU e cache local por hash de texto e snapshot. Não há LLM na seleção de fronteiras, expansão ou montagem do contexto.
''')
    add('code','v5_resultados_orcamento',r'''
# Resultados da execução efetiva; habilite para repetir usando o cache local.
EXECUTAR_PROTOCOLO_ATUAL = False
if EXECUTAR_PROTOCOLO_ATUAL:
    experimento_orcamento.run(ROOT)
    relatorio_orcamento.finalize(ROOT)
RELATORIO_ATUAL = relatorio_orcamento.render(ROOT)
''')
    add('code','v5_testes_e_reserva',r'''
TESTES_CONTEXTO = subprocess.run([sys.executable,'-m','unittest','discover','-s',str(ROOT/'tests'),
    '-p','test_contexto_centrado.py'],cwd=ROOT,capture_output=True,text=True)
print(TESTES_CONTEXTO.stdout + TESTES_CONTEXTO.stderr)
assert TESTES_CONTEXTO.returncode == 0
CONFIG_ATUAL = json.loads((RELATORIO_ATUAL/'configuracao.json').read_text(encoding='utf-8'))
assert len(piloto_bge.freeze_guard(ROOT, STATE['all_queries'])) == 7
assert len(CONFIG_ATUAL['consultas_executadas']) == 23
assert len(CONFIG_ATUAL['perguntas_com_evidencia']) == 17
assert not CONFIG_ATUAL['teste_final_executado']
assert not (ROOT/'data/evaluation/jurisprudencia/teste_final_iniciado.json').exists()
print('Conferido: 23 consultas de ajuste; 17 gabaritos; 7 perguntas de teste preservadas.')
''')
    book['cells'].extend(current)
    save_notebook(path,book,allow_new_cell_ids={c['id'] for c in added})
    saved=json.loads(path.read_text(encoding='utf-8'));byid={c['id']:c for c in saved['cells']}
    for c in original['cells']:
        if c['cell_type']=='markdown':assert byid[c['id']]==c
    manifest=ROOT/'reports/jurisprudencia/orcamento_centrado/preservacao_notebook.json'
    manifest.parent.mkdir(parents=True,exist_ok=True)
    manifest.write_text(json.dumps(dict(notebook_anterior_sha256=sha(before),
        primeira_celula_sha256=sha(json.dumps(original['cells'][0],ensure_ascii=False).encode()),
        markdown_preexistente_preservado=True,novas_celulas=[c['id'] for c in added]),ensure_ascii=False,indent=2),encoding='utf-8')
    print('Etapas integradas. Markdown anterior preservado.')

if __name__=='__main__':main()
