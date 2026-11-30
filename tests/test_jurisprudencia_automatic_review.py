import unittest
from src.jurisprudencia.automatic_review import infer_content,official_host,policy

class AutomaticReviewTests(unittest.TestCase):
    def test_rotulo_nao_comprova_inteiro_teor(self):
        self.assertEqual(infer_content('inteiro_teor_declarado',100,True),'texto_curto_rotulado_inteiro_teor')
        self.assertEqual(infer_content('ementa',4000,True),'ementa_declarada')
        self.assertIn('sem_indicio',infer_content('inteiro_teor_declarado',1000,False))
    def test_dominio_oficial_exige_https_sem_credenciais(self):
        self.assertEqual(official_host('https://www.tst.jus.br/x'),'www.tst.jus.br')
        for u in ['http://www.tst.jus.br/x','https://tst.jus.br.evil.com/x','https://user@www.tst.jus.br/x','file:///x']:
            self.assertIsNone(official_host(u))
    def test_ajuste_fino_desabilitado_e_metodo_explicito(self):
        p=policy();self.assertFalse(p['ajuste_fino']['habilitado'])
        self.assertIn('8.000',p['rag']['stf'])
