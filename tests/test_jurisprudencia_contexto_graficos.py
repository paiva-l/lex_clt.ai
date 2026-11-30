import unittest
import pandas as pd
from src.jurisprudencia.contexto_graficos import summarize


def inputs(values):
    searches=pd.DataFrame([dict(versao='v',query_id=f'q{i}',tokens_top5=v) for i,v in enumerate(values,1)])
    questions=[dict(query_id=f'q{i}',id=str(i),pergunta=f'Pergunta {i}?',tema='tema',
                    alvo_chunking='fundamentação longa' if i==len(values) else 'ementa',dificuldade='médio') for i in range(1,len(values)+1)]
    rankings=[dict(versao='v',query_id=f'q{i}',rank=1,registro_id='doc_comum' if i==len(values) else f'd{i}',
                    tokens=v,tribunal='TST',arquivo_id='f01') for i,v in enumerate(values,1) if v]
    return searches,questions,rankings


class ContextChartTests(unittest.TestCase):
    def test_median_p90_max_and_upper_outlier(self):
        stats,outliers,docs,targets,frame=summarize(*inputs([10,20,30,40,50,60,70,80,90,100,1000]))
        row=stats.iloc[0]
        self.assertEqual(row.mediana_tokens,60);self.assertEqual(row.p90_tokens,100);self.assertEqual(row.maximo_tokens,1000)
        self.assertEqual(outliers.query_id.tolist(),['q11'])
        self.assertEqual(outliers.alvo_chunking.iloc[0],'fundamentação longa')
        self.assertEqual(outliers.acordao_dominante.iloc[0],'doc_comum')
    def test_detection_uses_linear_iqr_even_when_plot_is_log(self):
        _,outliers,_,_,_=summarize(*inputs([1,10,100,1000,10000]))
        self.assertIn('q5',outliers.query_id.tolist())
    def test_zero_values_are_in_summary_not_hidden(self):
        stats,*_=summarize(*inputs([0,0,0]))
        self.assertEqual(stats.zero_tokens.iloc[0],3);self.assertEqual(stats.mediana_tokens.iloc[0],0)
    def test_zero_iqr_labels_small_deviations_and_lower_outlier(self):
        _,outliers,_,_,_=summarize(*inputs([95,100,100,100,100,100]))
        self.assertEqual(outliers.tipo_outlier.tolist(),['baixo'])
    def test_dominance_and_document_frequency_do_not_count_chunks_as_questions(self):
        s,q,r=inputs([10,20,30,40,50,60,70,80,90,100,1000])
        r[-1]['tokens']=600;r.append(dict(r[-1],rank=2,tokens=400))
        _,outliers,docs,_,_=summarize(s,q,r)
        self.assertEqual(outliers.fracao_tokens_acordao_dominante.iloc[0],1)
        self.assertEqual(docs.perguntas_outlier_associadas.iloc[0],1)
        self.assertEqual(docs.ocorrencias_estrategia_pergunta.iloc[0],1)
    def test_ranking_token_mismatch_rejected(self):
        s,q,r=inputs([100,200]);r[0]['tokens']=999
        with self.assertRaises(ValueError):summarize(s,q,r)
    def test_missing_question_metadata_rejected(self):
        s,q,r=inputs([100,200])
        with self.assertRaises(ValueError):summarize(s,q[:1],r)
    def test_no_outlier_is_not_an_error(self):
        _,outliers,docs,_,_=summarize(*inputs([10,10,10,10]))
        self.assertTrue(outliers.empty);self.assertTrue(docs.empty)


if __name__=='__main__':unittest.main()
