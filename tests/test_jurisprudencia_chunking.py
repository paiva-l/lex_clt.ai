import re
import unittest
import tempfile
import csv
from pathlib import Path
from unittest.mock import patch
import numpy as np
from src.jurisprudencia.chunking import (split_spans, validate_spans, chunk_document,
                                         parent_span, semantic_boundaries, STRATEGIES)


class Tokenizer:
    """Tokenizador de palavras sintético para testar invariantes sem pesos externos."""
    def __call__(self, text, **kwargs):
        return {'offset_mapping': [(m.start(),m.end()) for m in re.finditer(r'\S+',text)]}
    def encode(self, text, add_special_tokens=False, **kwargs):
        return list(range(len(text.split()) + (2 if add_special_tokens else 0)))


class Model:
    tokenizer = Tokenizer()
    max_seq_length = 32
    def encode(self, units, **kwargs):
        return np.array([[1.,0.] if i < 2 else [0.,1.] for i in range(len(units))])


class ChunkingTests(unittest.TestCase):
    def setUp(self): self.tok = Tokenizer()
    def test_coverage_overlap_offsets_and_budget(self):
        text = ('Não é devido, salvo previsão. § 2º art. 482.\n\n' * 100)
        spans = split_spans(text,self.tok,32,4)
        self.assertGreater(validate_spans(text,spans,self.tok,32),0)
        self.assertEqual(spans[0][0],0); self.assertEqual(spans[-1][1],len(text))
    def test_short_ementa_stays_whole(self):
        text='EMENTA. Não cabe recurso, salvo previsão expressa.'
        for name in STRATEGIES:
            spans,_=chunk_document(text,'ementa',self.tok,name,Model())
            self.assertEqual(spans,[(0,len(text))])
    def test_sections_are_boundaries(self):
        text='RELATÓRIO\n'+('palavra '*60)+'\nFUNDAMENTAÇÃO\n'+('razão '*60)+'\nDISPOSITIVO\nindefiro.'
        spans,_=chunk_document(text,'inteiro_teor_declarado',self.tok,'estrutura')
        for marker in ('FUNDAMENTAÇÃO','DISPOSITIVO'):
            pos=text.index(marker)
            self.assertFalse(any(a<pos<b for a,b in spans))
    def test_parent_contains_child(self):
        text=' '.join('palavra'+str(i) for i in range(2000))
        child=split_spans(text,self.tok,128,16)[8]
        a,b=parent_span(text,child,self.tok,512)
        self.assertLessEqual(a,child[0]); self.assertGreaterEqual(b,child[1])
        self.assertLessEqual(len(text[a:b].split()),512)
    def test_marker_not_cut(self):
        text=('palavra '*30)+'[CPF_REMOVIDO] '+('texto '*90)
        spans=split_spans(text,self.tok,32,4)
        validate_spans(text,spans,self.tok,32)
    def test_semantic_uses_local_vectors(self):
        text=' '.join('palavra'+str(i) for i in range(100))
        borders,units=semantic_boundaries(text,Model())
        self.assertGreater(units,2); self.assertTrue(borders)
    def test_invalid_parameters(self):
        with self.assertRaises(ValueError): split_spans('texto',self.tok,32,32)
    def test_gap_is_rejected(self):
        with self.assertRaises(ValueError): validate_spans('abcdef',[(0,2),(3,6)],self.tok,32)
    def test_comparison_accepts_parent_child_extra_columns(self):
        import matplotlib
        matplotlib.use('Agg')
        import matplotlib.pyplot as plt
        from src.jurisprudencia.chunking import finish
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); report=root/'reports';report.mkdir()
            results=[dict(estrategia=k,titulo=v['titulo'],chunks=2,repeticao_caracteres_pct=10,tokens_p95=128)
                     for k,v in STRATEGIES.items()]
            results[-1]['ampliacao_contexto_mediana']=4.0
            state=dict(root=root,report=report,data=root/'data',config={},sample=[{}],results=results)
            with patch('matplotlib.pyplot.show'):finish(state)
            with (report/'comparacao.csv').open(encoding='utf-8-sig',newline='') as stream:
                rows=list(csv.DictReader(stream))
            self.assertEqual(len(rows),6)
            self.assertEqual(float(rows[-1]['ampliacao_contexto_mediana']),4.0)
            plt.close('all')


if __name__=='__main__': unittest.main()
