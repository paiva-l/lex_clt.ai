"""Acrescenta apenas a célula editorial de decisão; não repete experimentos."""
from pathlib import Path
import copy,json,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.jurisprudencia.notebook_preservation import save_notebook,snapshot,sha
from src.jurisprudencia.audit import hash_file,write_json


def main():
    path=ROOT/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb'
    before=path.read_bytes();book=json.loads(before);old=copy.deepcopy(book)
    ident='v9_decisao_estrategia_chunking'
    if any(c['id']==ident for c in book['cells']):raise RuntimeError('Decisão já registrada; não substituir edições posteriores.')
    snapshot(ROOT)
    protected=[p for p in (ROOT/'notebooks').rglob('*.ipynb') if p!=path and '.ipynb_checkpoints' not in p.parts]
    hashes={str(p.relative_to(ROOT)):hash_file(p) for p in protected}
    def report(phase):
        p=json.loads((ROOT/'reports/jurisprudencia'/phase/'ativa.json').read_text(encoding='utf-8'))
        return ROOT/p['pasta_relatorios']
    grade=report('finalistas');complement=report('complementar')
    import pandas as pd
    selected=pd.read_csv(grade/'resumo_2500.csv')
    def score(version):return float(selected[(selected.recuperador=='BGE-M3')&(selected.versao==version)].iloc[0].cobertura_2500)
    assert abs(score('fixa_500_o100')-.568713)<1e-6
    assert abs(score('paragrafo_janela_500')-.527387)<1e-6
    pairs=pd.read_csv(complement/'bootstrap.csv')
    pair=pairs[(pairs.coorte=='reserva_ja_exposta')&(pairs.recuperador=='BGE-M3')].iloc[0]
    assert pair['n']==6 and pair.ic95_inf>0 and pair.vitorias==3 and pair.empates==2 and pair.derrotas==1
    text='''## DECISAO DE ESTRATEGIA DE CHUNKING

### Decisão: estratégia de chunking do RAG de jurisprudência

**Decisão.** Adotar a **janela fixa de 500 tokens**, contados pelo tokenizador do **BGE-M3**, com **sobreposição de 20% (100 tokens)**, sem classificação de seção ou tema. Esta é a estratégia padrão selecionada para a próxima etapa do RAG de jurisprudência; a estratégia de legislação permanece preservada.

**Alternativas comparadas.** Janela fixa em vários tamanhos e sobreposições, parágrafo, seção e tema, parágrafo mínimo, seção com teto de tamanho, parágrafo + seção e parágrafo + janela ao redor. As finalistas foram a janela fixa de 500 tokens com 100 de sobreposição e o parágrafo indexado com expansão centrada em uma janela de 500 tokens.

**Método.** Perguntas em linguagem de trabalhador, com gabarito por intervalo de caracteres no documento-base protegido, anterior ao chunking. A métrica principal foi **Cobertura@T**: a fração da evidência anotada coberta pelo contexto recuperado, limitado a T = 500, 1.000, 2.500 e 5.000 tokens, com o mesmo orçamento para todas as estratégias. O resumo principal é a cobertura média em T = 2.500. Usaram-se BM25 e BGE-M3, sem LLM; BGE-M3 foi o recuperador principal na seleção das finalistas. Nenhuma pergunta de legislação foi usada como substituta.

**Resultados com BGE-M3 — Cobertura@2.500.**

| Conjunto e corpus | Janela 500 | Parágrafo + janela 500 |
| --- | ---: | ---: |
| Ajuste: 17 perguntas, 18 acórdãos, sobreposição de 100 tokens | **56,9%** | 52,7% |
| Ajuste: 17 perguntas, 18 acórdãos, janela sem sobreposição | 56,8% | — |
| Reavaliação do ajuste: 17 perguntas, corpus ampliado de 35 acórdãos | **53,9%** | 46,2% |
| Avaliação complementar: 6 perguntas antes reservadas, 35 acórdãos, referências iniciais | **37,8%** | 23,2% |
| Mesmas 6 perguntas e contextos, referências ampliadas após inspeção — exploratório | **71,2%** | 39,8% |

As médias de corpus diferentes não medem uma mudança causada apenas pelo chunking. O teste original das sete consultas no corpus de 18 acórdãos teve cobertura zero nas seis perguntas pontuáveis porque suas fontes de referência estavam fora do índice; ele foi preservado. Os resultados de 37,8% e 23,2% pertencem à **avaliação complementar**, não a um novo teste cego. P30 teve busca executada, mas sua natureza comportamental não é avaliada por cobertura de caracteres.

**Onde as seis alternativas não escolhidas deixaram de avançar.** “Não escolhida” significa não adotada como padrão nesta decisão, sem afirmar inferioridade universal. As cinco primeiras linhas resumem a triagem com orçamento centrado, 17 perguntas e o gabarito daquela etapa; a última descreve a comparação complementar das finalistas. Cada resumo é restrito à sua etapa.

| Alternativa | Etapa e resultado que fundamentaram a não adoção |
| --- | --- |
| **Parágrafo sem expansão** | No ajuste com orçamento centrado, obteve **32,3%**, contra **56,8%** da janela 500 sem sobreposição. O parágrafo isolado não foi levado à comparação final; sua expansão continuou sendo investigada. |
| **Seção e tema** | No mesmo ajuste, obteve **41,0%**. Reunir texto por seção/tema não compensou a limitação de contexto; seções extensas também motivaram o teste de uma variante com teto. |
| **Parágrafo mínimo** | No mesmo ajuste, obteve **48,5%**. Agrupar parágrafos curtos na mesma seção melhorou o parágrafo isolado, mas não superou a janela fixa nem o parágrafo com janela de 500. |
| **Seção com teto de tamanho** | No mesmo ajuste, obteve **52,0%**. Limitar a seção melhorou a versão sem teto, mas permaneceu abaixo da janela fixa (**56,8%**) e da alternativa parágrafo + janela 500 (**52,7%**). |
| **Parágrafo + seção** | No mesmo ajuste, obteve **42,1%**. Entregar a seção expandida consumiu orçamento sem vantagem de cobertura suficiente; a investigação avançou com expansão local limitada por janela. |
| **Parágrafo + janela ao redor** | Avançou como finalista, com teto de **500 tokens**. Na comparação complementar, ficou em **23,2%**, contra **37,8%** da janela fixa, e exigiu **3.064 vetores**, contra **488**; não foi adotado como padrão. |

As demais configurações de janela fixa deixaram de avançar na **grade equilibrada de sete configurações por família**: 500 tokens com 100 de sobreposição teve a maior cobertura de ajuste. A diferença para 500 sem sobreposição foi de apenas **0,1 ponto percentual**, portanto não constitui prova de ganho significativo causado pela sobreposição.

**Justificativa.**

- Maior Cobertura@2.500 com **BGE-M3** nas comparações das finalistas, inclusive na avaliação complementar; a ordenação não foi a mesma em todas as comparações com BM25.
- Unidades indexadas limitadas a **500 tokens**, com contexto final controlado por orçamento. Não se impôs top 5 fixo: deduplicação das sobreposições, separadores e cortes podem exigir mais de cinco unidades para preencher 2.500 tokens.
- As janelas têm até 500 tokens de texto (**502 com os tokens especiais**). Não houve truncamento dessas unidades no BGE-M3, cujo limite usado foi **8.192 tokens**; o corte do contexto pelo orçamento é uma operação diferente.
- Dispensa heurísticas de classificação de seção ou tema e usa menos vetores que a finalista de parágrafos, favorecendo simplicidade de implementação e manutenção.

**Limitações e leitura estatística.**

- A amostra é pequena. No ajuste com 17 perguntas, o intervalo bootstrap da diferença entre as finalistas incluiu zero. Na avaliação complementar com seis perguntas, a janela teve **3 vitórias, 2 empates e 1 derrota**: diferença média de **+14,7 pontos percentuais**, com IC bootstrap de 95% **[+0,7; +31,3]**. A sensibilidade por documento também ficou acima de zero (**[+0,9; +25,1]**), mas há apenas cinco grupos documentais, pois P15 e P16 compartilham acórdão.
- Esse resultado complementar favorece a janela **neste experimento**, sem estabelecer superioridade geral. As perguntas já estavam expostas e o corpus foi enriquecido com fontes de referência e distratores; não é uma avaliação independente em toda a base.
- Na reavaliação do ajuste com 35 acórdãos, **P01, P02, P11, P23 e P26** tiveram Cobertura@2.500 zero nas duas finalistas com BGE-M3. Isso significa ausência de cobertura dos intervalos anotados, não necessariamente ausência de jurisprudência ou de outra evidência útil.
- As referências de **P16 e P21** foram ampliadas depois da inspeção dos resultados. Essa sensibilidade permanece separada e exploratória; os rankings, os contextos, a comparação principal e os gabaritos anteriores foram preservados. Mesmo o gabarito ampliado não é um julgamento exaustivo de todos os trechos relevantes.
- P09 usa um caso contrastivo com punições anteriores; P15 observa um caso de humilhação e um valor de indenização, sem estimar valores usuais dos tribunais. A métrica mede cobertura de evidências anotadas, não a correção integral de uma resposta jurídica.
- Houve busca densa e lexical, **sem RRF nem reranker**. Com BM25, na coorte complementar de seis perguntas, as médias foram **7,7%** para a janela e **8,2%** para o parágrafo com janela, sem diferença bootstrap conclusiva.
- As vitórias alternadas entre as finalistas sugerem investigar complementaridade. Uma combinação das estratégias é possibilidade de trabalho futuro; seu benefício não foi testado.

**Escopo da conclusão.** A **janela fixa de 500 tokens com 100 tokens de sobreposição foi selecionada como estratégia padrão**, por decisão operacional apoiada nos resultados acima. Houve vantagem bootstrap na pequena avaliação complementar com BGE-M3, mas não se afirma superioridade estatística geral sobre todas as alternativas, nem validação independente para todo o corpus. A decisão não altera o processamento já adotado em legislação.
'''
    cell=dict(cell_type='markdown',id=ident,metadata={},source=text.strip().splitlines(keepends=True))
    book['cells'].append(cell)
    save_notebook(path,book,allow_new_cell_ids={ident})
    saved=json.loads(path.read_text(encoding='utf-8'))
    assert saved['cells'][:-1]==old['cells'] and saved['cells'][-1]==cell
    assert all(hash_file(ROOT/name)==digest for name,digest in hashes.items())
    write_json(ROOT/'reports/jurisprudencia/decisao_chunking_verificacao.json',dict(status='aprovado',
        notebook_anterior_sha256=sha(before),notebook_atual_sha256=hash_file(path),celula=ident,
        celulas_anteriores_preservadas=len(old['cells']),novas_celulas=1,experimentos_reexecutados=False,
        demais_notebooks_preservados=len(hashes)))
    print('Última célula Markdown acrescentada; todas as células e saídas anteriores preservadas.')

if __name__=='__main__':main()
