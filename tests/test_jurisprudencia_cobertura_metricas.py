import unittest
import pandas as pd
from src.jurisprudencia import cobertura_metricas as metrics,chunking_avancado as adv
from test_jurisprudencia_chunking_avancado import Tokenizer,doc


def unit(a,b,ident='u'):
    return dict(registro_id='doc',campo_texto='inteiro_teor',inicio=a,fim=b,chunk_id=ident)


def question(*groups):return dict(query_id='q',alternativas_suporte=list(groups))


class CoverageTests(unittest.TestCase):
    def test_fragmentation_one_interval_crosses_two_units(self):
        units=[unit(0,10,'a'),unit(10,20,'b')]
        result=metrics.evidence_units(question([unit(5,15)]),units,units)
        self.assertTrue(result['evidencia_fragmentada']);self.assertEqual(result['unidades_necessarias_minimas'],2)
        self.assertEqual(result['unidades_ranqueadas_ate_cobrir'],2)
    def test_separate_evidence_needs_two_units_but_not_fragmentation(self):
        units=[unit(0,10,'a'),unit(20,30,'b')]
        result=metrics.evidence_units(question([unit(2,8),unit(22,28)]),units,units)
        self.assertFalse(result['evidencia_fragmentada']);self.assertEqual(result['unidades_necessarias_minimas'],2)
    def test_one_unit_covering_separate_intervals_counted_once(self):
        result=metrics.evidence_units(question([unit(2,8),unit(22,28)]),[unit(0,30)],[])
        self.assertEqual(result['unidades_necessarias_minimas'],1)
    def test_minimum_cover_and_alternatives(self):
        units=[unit(0,10,'a'),unit(10,20,'b'),unit(30,40,'c')]
        result=metrics.evidence_units(question([unit(5,15)],[unit(32,38)]),units,units)
        self.assertEqual(result['alternativa'],1);self.assertEqual(result['unidades_necessarias_minimas'],1)
        self.assertFalse(result['evidencia_fragmentada'])
    def test_uncoverable_reference_not_zero_units(self):
        result=metrics.evidence_units(question([unit(5,15)]),[unit(0,10)],[])
        self.assertIsNone(result['unidades_necessarias_minimas'])
    def test_ranking_prefix_counts_distinct_irrelevant_units_too(self):
        units=[unit(0,10,'a'),unit(10,20,'b')];irrelevant=unit(100,110,'c')
        result=metrics.evidence_units(question([unit(5,15)]),units,[irrelevant,irrelevant]+units)
        self.assertEqual(result['unidades_ranqueadas_ate_cobrir'],3)
    def test_summary_uses_only_budget_2500_and_macro_average(self):
        frame=pd.DataFrame([dict(escopo='real',versao='a',query_id='q1',orcamento=2500,suporte_fracao=.5,tokens_utilizados=2500),
            dict(escopo='real',versao='a',query_id='q2',orcamento=2500,suporte_fracao=1.,tokens_utilizados=2000),
            dict(escopo='real',versao='a',query_id='q1',orcamento=500,suporte_fracao=0.,tokens_utilizados=500)])
        row=metrics.summarize_2500(frame).iloc[0]
        self.assertEqual(row.cobertura_media_2500,.75);self.assertEqual(row.perguntas_com_gabarito,2)
    def test_summary_missing_labels_is_not_zero(self):
        row=metrics.summarize_2500(pd.DataFrame([dict(escopo='real',versao='a',query_id='q',orcamento=2500,
            suporte_fracao=None,tokens_utilizados=2500)])).iloc[0]
        self.assertTrue(pd.isna(row.cobertura_media_2500));self.assertEqual(row.estado,'sem_gabarito')
    def test_truncation_is_loss_of_evidence_not_just_long_unit(self):
        tokenizer=Tokenizer();d=doc('contexto '*9000+'prova final')
        units=adv.build_chunks(d,'paragrafo',tokenizer)
        ref=adv.original_reference(d,d['texto'].index('prova'),len(d['texto']))
        result=metrics.truncation_rates(question([ref]),units,tokenizer)
        self.assertTrue(result['evidencia_truncada_encoder_8192_simulado'])
        self.assertEqual(result['evidencia_perdida_encoder_8192_simulado'],1)
        self.assertIsNone(result['taxa_truncamento_encoder_real'])
        retained=adv.original_reference(d,0,7)
        result=metrics.truncation_rates(question([retained]),units,tokenizer)
        self.assertFalse(result['evidencia_truncada_encoder_512_simulado'])
    def test_aggregate_rate_denominator_is_annotated_questions(self):
        common=dict(escopo='real',versao='a',unidades_ranqueadas_ate_cobrir=2,
            evidencia_truncada_encoder_512_simulado=False,evidencia_truncada_encoder_8192_simulado=False,
            evidencia_perdida_encoder_512_simulado=0.,evidencia_perdida_encoder_8192_simulado=0.)
        rows=[dict(common,unidades_necessarias_minimas=2,evidencia_fragmentada=True),
              dict(common,unidades_necessarias_minimas=1,evidencia_fragmentada=False),
              dict(common,unidades_necessarias_minimas=None,evidencia_fragmentada=None)]
        row=metrics.aggregate_evidence(rows).iloc[0]
        self.assertEqual(row.taxa_fragmentacao,.5);self.assertEqual(row.perguntas_com_gabarito,2)
        self.assertEqual(row.media_unidades_necessarias,1.5)
    def test_oversized_first_result_is_cut_not_skipped(self):
        tokenizer=Tokenizer();d=doc('contexto '*9000+'prova final')
        huge=adv.build_chunks(d,'paragrafo',tokenizer)[0]
        ref=adv.original_reference(d,d['texto'].index('prova'),len(d['texto']))
        proof=dict(huge,inicio=ref['inicio'],fim=ref['fim'],texto=d['texto'][ref['inicio']:],tokens=2,chunk_id='prova')
        for budget in adv.BUDGETS:
            selected,used,_=adv.context_at_budget([huge,proof],{'doc':d},tokenizer,budget)
            self.assertLessEqual(used,budget);self.assertEqual(adv.support_fraction(question([ref]),selected),0)
    def test_small_index_large_bounded_context_retains_evidence(self):
        frame=metrics.long_section_demo(Tokenizer())
        self.assertTrue(frame.tokens_utilizados.le(frame.orcamento).all())
        self.assertTrue(frame[frame.versao.eq('secao_tema')].cobertura_T.eq(0).all())
        self.assertTrue(frame[frame.versao.eq('paragrafo_secao')].cobertura_T.eq(1).all())


if __name__=='__main__':unittest.main()
