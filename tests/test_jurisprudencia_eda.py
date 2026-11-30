import tempfile,json
import unittest
from pathlib import Path
from src.jurisprudencia import audit,eda


class EDATests(unittest.TestCase):
    def test_media_global_e_ponderada_e_arquivo_ilegivel_nao_vira_zero_observado(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);a=root/'a.jsonl';b=root/'b.jsonl';bad=root/'bad.parquet'
            a.write_text(json.dumps({'tribunal':'TST','ementa':'x'*10})+'\n',encoding='utf-8')
            b.write_text((json.dumps({'tribunal':'STF','ementa':'x'*100})+'\n')*3,encoding='utf-8')
            bad.write_bytes(b'bad')
            audit.run(root,[a,b,bad])
            folder,result=eda.run(root)
            self.assertEqual(result['registros_legiveis'],4)
            self.assertEqual(result['media_caracteres_global_ponderada'],77.5)
            self.assertEqual(result['arquivos_nao_integralmente_lidos'],1)
            self.assertEqual(result['tribunal_mais_frequente']['proporcao_registros_legiveis'],.75)
            self.assertIn('não podem ser promediados',result['quantis_globais'])
            self.assertTrue((folder/'conclusao_eda.md').exists())


if __name__=='__main__':unittest.main()
