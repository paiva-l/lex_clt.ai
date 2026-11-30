import unittest
from src.jurisprudencia.provenance import match_files,candidates


class ProvenanceTests(unittest.TestCase):
    def test_nome_nao_comprova_origem_e_hash_exige_tamanho(self):
        e=dict(arquivo='part-00000.parquet',sha256='abc',bytes=20)
        self.assertEqual(match_files(e,[dict(caminho_original=e['arquivo'],sha256='xyz',bytes=20)]),[])
        self.assertEqual(match_files(e,[dict(sha256='abc',bytes=21)]),[])
        self.assertEqual(len(match_files(e,[dict(sha256='abc',bytes=20,caminho_original='outro.parquet')])),1)

    def test_manifesto_preserva_caminho_commit_e_contagem(self):
        info=dict(id='efaraneda/repojus',sha='revision',cardData={'license':'cc-by-4.0'})
        tree=[dict(path='data/v3/x.parquet',size=20,lfs={'oid':'abc'})]
        manifest=dict(files=[dict(path='data/v3/x.parquet',bytes=20,sha256='abc',rows=3)])
        r=candidates(info,tree,manifest)
        self.assertEqual(len(r),1)
        self.assertEqual(r[0]['registros_remotos'],3)
        self.assertEqual(r[0]['commit_consultado'],'revision')
        self.assertEqual(r[0]['evidencia'],'snapshot-manifest.json')
