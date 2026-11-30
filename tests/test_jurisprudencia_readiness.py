import tempfile
from pathlib import Path
import unittest
from src.jurisprudencia.readiness import Components,theme,split_name,parquet_diagnostic


class ReadinessTests(unittest.TestCase):
    def test_componentes_transitivos_nao_dividem_relacionados(self):
        c=Components()
        for _ in range(5):c.add()
        c.union(0,2);c.union(1,4);c.union(2,4)
        self.assertEqual({c.find(i) for i in (0,1,2,4)},{0})
        self.assertNotEqual(c.find(3),c.find(0))

    def test_tema_nao_presume_que_stf_e_trabalhista(self):
        self.assertEqual(theme('STF',None),'pertinencia_nao_confirmada')
        self.assertEqual(theme(None,None),'pertinencia_nao_confirmada')
        self.assertIn('revisar',theme('TST',None))
        self.assertIn('declarado',theme('STF','Direito do trabalho'))

    def test_particao_estavel(self):
        self.assertEqual(split_name('a'),split_name('a'))
        self.assertIn(split_name('a'),('treino','validacao','teste'))

    def test_par1_nao_garante_integridade(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'bad.parquet';content=b'PAR1badfooter'+b'\xff\xff\xff\xffPAR1';p.write_bytes(content)
            r=parquet_diagnostic(p)
            self.assertFalse(r['footer_cabe_no_arquivo'])
            self.assertEqual(r['status'],'metadados_ilegíveis')
            self.assertIsNone(r['registros_recuperados'])
            self.assertEqual(p.read_bytes(),content)
