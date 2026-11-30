import unittest
import unicodedata
from src.jurisprudencia.light_nlp import clean_light,token_counts,separate_texts

class LightNLPTests(unittest.TestCase):
    def test_entidades_sem_tags_e_nfc_preservam_direito(self):
        text='Na\u0303o&nbsp;  aplicar art. 482; § 2º. Salvo Súmula 331.\r\n\r\nTítulo.'
        cleaned,ops=clean_light(text)
        self.assertEqual(cleaned,'Não aplicar art. 482; § 2º. Salvo Súmula 331.\n\nTítulo.')
        self.assertTrue(unicodedata.is_normalized('NFC',cleaned))
        self.assertIn('entidades_html_convertidas',ops)

    def test_listas_titulos_e_paragrafos(self):
        cleaned,_=clean_light('<h2>Título</h2><p>Não retirar.</p><ol start="2"><li>Salvo art. 482.</li><li>§ 2º.</li></ol>')
        self.assertIn('Título\n',cleaned);self.assertIn('2. Salvo art. 482.',cleaned);self.assertIn('3. § 2º.',cleaned)

    def test_hifen_legitimo_nao_e_unido_por_suposicao(self):
        text='pré-judicial\npré-\njudicial\ntra-\nbalhista'
        cleaned,_=clean_light(text)
        self.assertEqual(cleaned,text)
        corrected,_=clean_light(text,pdf_verified=True,approved_words={'trabalhista'})
        self.assertIn('pré-\njudicial',corrected);self.assertIn('trabalhista',corrected)

    def test_sem_stopwords_sem_perda_de_referencias(self):
        before='Não  excluir, salvo art. 482 e § 2º; Súmula 331!'
        after,_=clean_light(before)
        self.assertEqual(token_counts(before),token_counts(after))
        self.assertTrue(after.endswith('331!'))

    def test_nulo_vazio_e_idempotencia(self):
        self.assertEqual(clean_light(None),(None,[]))
        self.assertEqual(clean_light('  \n ' )[0],'')
        result,_=clean_light('Não&nbsp;  remover.\n\nOutro parágrafo.')
        self.assertEqual(clean_light(result),(result,[]))

    def test_ementa_e_inteiro_teor_separados_sem_sobrescrever(self):
        main,fields=separate_texts('Inteiro teor','Ementa','inteiro_teor_declarado')
        self.assertEqual(main,'inteiro_teor');self.assertEqual(fields['ementa'],'Ementa')
        self.assertEqual(fields['inteiro_teor'],'Inteiro teor')
        main,fields=separate_texts('Ementa principal','Ementa distinta','ementa')
        self.assertEqual(fields['ementa'],'Ementa principal')
        self.assertEqual(fields['ementa_alternativa'],'Ementa distinta')
        self.assertIsNone(fields['inteiro_teor'])

    def test_identificador_extenso_nao_e_palavra_partida(self):
        from src.jurisprudencia.light_nlp import BROKEN
        text='a'*100000+'1\npré-\njudicial'
        m=BROKEN.search(text)
        self.assertEqual(m.groups(),('pré','judicial'))

    def test_entidade_nao_reexpoe_cpf_na_derivada_final(self):
        import pyarrow as pa
        from src.jurisprudencia.privacy import mask_array
        text,_=clean_light('CPF &#49;23.456.789-00; não divulgar.')
        protected,count=mask_array(pa.array([text]))
        self.assertEqual(count,1)
        self.assertEqual(protected[0].as_py(),'CPF [CPF_REMOVIDO]; não divulgar.')
