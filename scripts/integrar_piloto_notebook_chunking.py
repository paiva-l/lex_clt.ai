"""Acrescenta as etapas solicitadas preservando todo o Markdown já salvo."""
from pathlib import Path
import sys,json,copy
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.jurisprudencia.notebook_preservation import save_notebook,sha

def main():
    path=ROOT/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb'
    before=path.read_bytes();nb=json.loads(before);existing=copy.deepcopy(nb['cells'])
    cells=[]
    def add(kind,ident,source):
        c=dict(cell_type=kind,id=ident,metadata={},source=source.strip().splitlines(keepends=True))
        if kind=='code':c.update(outputs=[],execution_count=None)
        cells.append(c)
    add('markdown','v4_piloto_escopo',r'''
## Piloto versionado: gabarito por caracteres e comparação BM25 × BGE-M3

Esta etapa usa **oito perguntas de ajuste**, incluindo P01, P02, P19, P20 e P23, e acrescenta prova do vínculo, cartões de ponto e intervalo intrajornada. O corpus do piloto contém **sete acórdãos que sustentam os gabaritos e dois distratores**, idênticos para os dois recuperadores. As outras 15 perguntas de ajuste ficam fora das médias de suporte deste piloto; elas não recebem nota zero por ausência de anotação. As **sete perguntas reservadas** não entram nas buscas, na curadoria ou na codificação de consultas.

Cada evidência é um intervalo `[início, fim)` de caracteres Python no **documento integral protegido, antes do chunking**, com SHA-256 do trecho e do documento. Não são offsets do arquivo bruto anterior ao PLN. Intervalos no mesmo grupo são obrigatórios em conjunto; grupos diferentes seriam alternativas. Os gabaritos foram lidos no fundamento próprio e no resultado, evitando confundir alegação, transcrição de outro precedente e decisão efetiva. As respostas esperadas descrevem o julgamento e seu recorte temporal, sem convertê-lo em regra universal atual.

P05 recebeu um complemento temporal durante o ajuste, após a primeira comparação exploratória: o contrato continuou após 2017, mas o acórdão justificou o regime pela data de celebração. Os resultados abaixo usam o **gabarito atualizado**, identificado por hash; as execuções intermediárias permanecem versionadas. Esta etapa não é o teste final.
''')
    add('code','v4_gabarito_status',r'''
from src.jurisprudencia import piloto_bge, piloto_resultados, audit
from src.jurisprudencia import chunking_suporte as suporte_piloto
GABARITO_PILOTO = suporte_piloto.load_questions(ROOT)
RESERVADAS_PILOTO = piloto_bge.freeze_guard(ROOT, STATE['all_queries'])
assert not {q['query_id'] for q in GABARITO_PILOTO} & RESERVADAS_PILOTO
suporte_piloto.validate_questions(GABARITO_PILOTO, {d['registro_id']: d for d in STATE['docs']})
display(pd.DataFrame([{
    'pergunta': q['query_id'], 'intervalos': sum(map(len, q['alternativas_suporte'])),
    'caracteres_evidencia': sum(r['fim']-r['inicio'] for r in q['alternativas_suporte'][0]),
    'resposta_esperada_no_acordao': q['resposta_esperada']
} for q in GABARITO_PILOTO]))
print('Gabarito SHA-256:', audit.hash_file(ROOT / 'data/evaluation/jurisprudencia/perguntas_suporte.jsonl'))
print('Curadoria reproduzível: scripts/preparar_gabarito_chunking_piloto.py')
''')
    add('markdown','v4_bge_metodo',r'''
### Recuperação densa, custo depois da expansão e diagnóstico

O BGE-M3 usa embeddings densos normalizados de 1.024 dimensões, no snapshot `5617a9f61b028005a4858fdac845db406aefb181`, em CPU, com limite de **8.192 tokens incluindo especiais**. A busca densa usa cosseno sobre todas as unidades do mesmo corpus do BM25; não usa pré-filtro lexical nem os IDs do gabarito no ranking. Um cache por hash de texto e snapshot permite retomada e reutiliza vetores entre estratégias.

A medida principal continua sendo **Cobertura@T**, para 500, 1.000, 2.500 e 5.000 tokens. O último trecho é cortado quando o orçamento acaba; não pulamos uma seção grande para procurar uma menor. Na expansão parágrafo → seção, primeiro entra o parágrafo recuperado, depois o contexto da seção, descontando intervalos já incluídos. O custo do top 5 **após a expansão** é medido com o tokenizador sobre o texto montado e deduplicado; é separado do contexto efetivamente limitado por T. O teto de uma variante de chunking não é o limite do encoder.

As curvas e as comparações são exploratórias: bootstrap pareado sobre perguntas, 2.000 réplicas, seed fixa. Cobertura da evidência não equivale à precisão jurídica de uma resposta gerada. Nenhum LLM é necessário neste experimento. Para repetir a codificação e a avaliação, execute `scripts/run_piloto_bge_jurisprudencia.py`; os vetores já calculados serão reutilizados.
''')
    add('code','v4_bge_resultados',r'''
# Os resultados abaixo foram efetivamente executados; não são uma simulação do encoder.
# Ative esta opção para repetir o piloto (cache local, sem download nem chamadas a LLM).
EXECUTAR_PILOTO_BGE = False
if EXECUTAR_PILOTO_BGE:
    piloto_bge.run(ROOT)
    piloto_resultados.finalize(ROOT)
RELATORIO_PILOTO = piloto_resultados.render(ROOT)
''')
    add('code','v4_diagnostico_falhas',r'''
FALHAS_PILOTO = pd.read_csv(RELATORIO_PILOTO / 'diagnostico_falhas.csv')
display(Markdown('**Diagnóstico secundário do top 5 antes da expansão:** acórdão errado, trecho errado e evidência cortada. A curva por orçamento é a avaliação principal.'))
display(FALHAS_PILOTO.groupby(['recuperador','versao']).agg(
    perguntas=('query_id','size'), acordao_errado=('acordao_errado','sum'),
    trecho_errado=('trecho_errado','sum'), fronteira=('evidencia_cortada_na_recuperacao','sum')
))
display(Markdown('A classificação de seção só é avaliada quando existe rótulo esperado explícito; ausência desse rótulo permanece indefinida. Os controles autorais abaixo têm rótulos de fundamento e dispositivo. Os arquivos CSV guardam o diagnóstico por pergunta.'))
''')
    add('markdown','v4_controles_dificeis_texto',r'''
### Controles fictícios ampliados — separados do gabarito real

Os quatro casos iniciais foram ampliados para **12 casos autorais**. Os novos desafios incluem precedente citado em sentido oposto, negação, dois temas com dispositivo parcial, regime temporal, evidências separadas, fronteira da janela, evidência após 8.192 tokens e seção sem título regular. Fundamento e dispositivo são exigidos em conjunto nos oito casos novos: encontrar apenas o relatório ou uma conclusão genérica não cobre toda a evidência.

As médias dos controles são apresentadas separadamente, com BM25. Um ensaio adicional passa o parágrafo longo do caso Lambda pelo BGE-M3 e verifica, por captura da entrada do modelo, quais tokens chegaram ao encoder. É uma verificação de truncamento real em dado fictício, não uma pergunta adicional do teste final nem um resultado real de jurisprudência.
''')
    add('code','v4_controles_dificeis_resultados',r'''
CONTROLE_ATIVO = json.loads((ROOT / 'reports/jurisprudencia/controles_dificeis/ativa.json').read_text(encoding='utf-8'))
RELATORIO_CONTROLE = ROOT / CONTROLE_ATIVO['pasta_relatorios']
CURVAS_CONTROLE = pd.read_csv(RELATORIO_CONTROLE / 'cobertura.csv')
display(CURVAS_CONTROLE[CURVAS_CONTROLE.orcamento.eq(2500)].groupby('versao').agg(
    perguntas=('query_id','size'), cobertura_media_2500=('cobertura','mean')))
fig, ax = plt.subplots(figsize=(9,4))
for versao, grupo in CURVAS_CONTROLE.groupby('versao', sort=False):
    media = grupo.groupby('orcamento').cobertura.mean()
    ax.plot(media.index, media.values, marker='o', label=versao)
ax.set(xlabel='Orçamento (tokens)', ylabel='Cobertura média', ylim=(0,1.02),
       title='12 controles fictícios — BM25; não são resultados de jurisprudência')
ax.legend(fontsize=8); ax.grid(alpha=.2); fig.tight_layout(); plt.show()
ENCODER_CONTROLE = json.loads((ROOT / 'reports/jurisprudencia/controles_dificeis/encoder_real/resultado.json').read_text(encoding='utf-8'))
assert ENCODER_CONTROLE['input_ids_reais_conferidos'] and ENCODER_CONTROLE['truncado']
display(pd.DataFrame([{k: ENCODER_CONTROLE[k] for k in (
    'tokens_com_especiais','tokens_encoder','truncado','inicio_descartado',
    'cobertura_antes','cobertura_apos_encoder','input_ids_reais_conferidos')}]))
display(Markdown('A cobertura desta linha se refere ao parágrafo longo isolado: o dispositivo está em outra unidade. A perda registra a parte da evidência desse parágrafo que não chegou ao encoder.'))
''')
    add('code','v4_reserva_e_testes',r'''
CONFIG_PILOTO = json.loads((RELATORIO_PILOTO / 'configuracao.json').read_text(encoding='utf-8'))
RESERVA_CONFERIDA = piloto_bge.freeze_guard(ROOT, STATE['all_queries'])
assert len(RESERVA_CONFERIDA) == 7
assert not set(CONFIG_PILOTO['perguntas_avaliadas']) & RESERVA_CONFERIDA
assert CONFIG_PILOTO['teste_final_executado'] is False
assert not (ROOT / 'data/evaluation/jurisprudencia/teste_final_iniciado.json').exists()
print('Reserva de sete perguntas íntegra; teste final não iniciado.')
import subprocess
TESTES_PILOTO = subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', str(ROOT / 'tests'),
    '-p', 'test_jurisprudencia_piloto_bge.py'], cwd=ROOT, capture_output=True, text=True)
print(TESTES_PILOTO.stdout + TESTES_PILOTO.stderr)
assert TESTES_PILOTO.returncode == 0
''')
    ids={c['id'] for c in cells}
    if any(c.get('id') in ids for c in nb['cells']):raise RuntimeError('Etapas já integradas; preserve eventuais edições e atualize seletivamente.')
    nb['cells'].extend(cells)
    save_notebook(path,nb,allow_new_cell_ids=ids)
    saved=json.loads(path.read_text(encoding='utf-8'))
    assert saved['cells'][:len(existing)]==existing
    manifest=ROOT/'reports/jurisprudencia/piloto_bge/preservacao_markdown.json'
    manifest.write_text(json.dumps(dict(notebook_anterior_sha256=sha(before),
        primeira_celula_sha256=sha(json.dumps(existing[0],ensure_ascii=False).encode()),
        celulas_preexistentes_preservadas=len(existing),novas_celulas=sorted(ids)),ensure_ascii=False,indent=2),encoding='utf-8')
    print('Etapas acrescentadas:',len(cells),'Células anteriores preservadas:',len(existing))

if __name__=='__main__':main()
