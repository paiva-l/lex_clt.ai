import re
import unittest
from src.jurisprudencia.chunking_suporte import (controlled_cases,make_chunks,question_score,
    validate_questions,BM25,ref_covered,paragraph_spans,VERSOES,sha)


class Tokenizer:
    def __call__(self,text,**kwargs):return {'offset_mapping':[(m.start(),m.end()) for m in re.finditer(r'\S+',text)]}
    def encode(self,text,**kwargs):return list(range(len(text.split())))


class SupportTests(unittest.TestCase):
    def setUp(self):
        self.docs,self.qs=controlled_cases();self.tok=Tokenizer()
    def test_document_hit_is_not_support_hit(self):
        doc=self.docs[0];q=self.qs[0];a=doc['texto'].index('No caso Alfa');b=doc['texto'].index('FUNDAMENTAÇÃO')
        found=[dict(registro_id=doc['registro_id'],campo_texto='inteiro_teor',inicio=a,fim=b,tokens=100)]
        result=question_score(q,found)
        self.assertEqual(result['acerto_documento_5'],1)
        self.assertEqual(result['acerto_suporte_5'],0)
        self.assertEqual(result['documento_sem_suporte_5'],1)
    def test_exact_decision_counts_not_number(self):
        ref=self.qs[0]['alternativas_suporte'][1][0]
        found=[dict(ref,tokens=20)]
        self.assertEqual(question_score(self.qs[0],found)['acerto_suporte_5'],1)
    def test_partial_overlap_is_not_enough(self):
        ref=self.qs[0]['alternativas_suporte'][0][0]
        found=[dict(ref,fim=ref['inicio']+1,tokens=1)]
        self.assertFalse(ref_covered(ref,found))
    def test_two_contiguous_fragments_cover_support(self):
        ref=self.qs[0]['alternativas_suporte'][0][0];mid=(ref['inicio']+ref['fim'])//2
        self.assertTrue(ref_covered(ref,[dict(ref,fim=mid),dict(ref,inicio=mid)]))
        self.assertFalse(ref_covered(ref,[dict(ref,fim=mid),dict(ref,inicio=mid+1)]))
    def test_identical_offsets_other_document_not_credit(self):
        ref=self.qs[0]['alternativas_suporte'][0][0]
        self.assertFalse(ref_covered(ref,[dict(ref,registro_id='outro')]))
    def test_golden_hash_rejects_stale_text(self):
        self.qs[0]['alternativas_suporte'][0][0]['texto_sha256']='alterado'
        with self.assertRaises(ValueError):validate_questions(self.qs,{d['registro_id']:d for d in self.docs})
    def test_all_versions_preserve_complete_text(self):
        for doc in self.docs:
            for version in VERSOES:
                chunks=make_chunks(doc,version,self.tok)
                self.assertEqual(''.join(r['texto'] for r in chunks),doc['texto'])
                self.assertEqual(len({r['chunk_id'] for r in chunks}),len(chunks))
    def test_paragraph_does_not_silently_split_long_paragraph(self):
        text=('palavra '*800)+'\n\nFim.'
        spans,_=paragraph_spans(text)
        self.assertEqual(len(spans),2)
        self.assertEqual(len(text[spans[0][0]:spans[0][1]].split()),800)
    def test_explicit_theme_links_to_device_but_report_does_not(self):
        chunks=make_chunks(self.docs[0],'secao_tema',self.tok)
        self.assertTrue(any(r['dispositivo_ids'] for r in chunks if r['secao']=='fundamentacao'))
        self.assertFalse(any(r['dispositivo_ids'] for r in chunks if r['secao']=='relatorio'))
        self.assertTrue(any(r['tema']=='horas_extras' for r in chunks if r['secao']=='fundamentacao'))
    def test_generic_device_is_not_assigned_to_every_topic(self):
        doc=dict(self.docs[0]);doc['texto']=doc['texto'][:doc['texto'].index('DISPOSITIVO')]+'DISPOSITIVO\n\nNão conhecer do recurso.'
        self.assertFalse(any(r['dispositivo_ids'] for r in make_chunks(doc,'secao_tema',self.tok)))
    def test_retriever_does_not_index_metadata(self):
        rows=make_chunks(self.docs[0],'paragrafo',self.tok)
        self.assertEqual(BM25(rows).search('sintetico_alfa'),[])
    def test_one_paragraph_reference_group_requires_all_parts(self):
        first=self.qs[0]['alternativas_suporte'][0][0]
        second=self.qs[0]['alternativas_suporte'][1][0]
        q=dict(self.qs[0],alternativas_suporte=[[first,second]])
        self.assertEqual(question_score(q,[dict(first,tokens=10)])['acerto_suporte_5'],0)
        self.assertEqual(question_score(q,[dict(first,tokens=10),dict(second,tokens=10)])['acerto_suporte_5'],1)


if __name__=='__main__':unittest.main()
