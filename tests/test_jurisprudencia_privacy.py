import tempfile
from pathlib import Path
import unittest
import pyarrow as pa
import pyarrow.csv as acsv
from src.jurisprudencia import privacy


class PrivacyTests(unittest.TestCase):
    def test_mascara_formatos_e_vizinhos_sem_validar_dv(self):
        values=['123.456.789-00,98765432100;111 222 333 44',None,'CPF:12345678900x',
            '123\u00a0456\u00a0789–00','Não aplicar art. 818. Processo 00000010020205130001.']
        output,count=privacy.mask_array(pa.array(values))
        self.assertEqual(count,5)
        self.assertEqual(output[0].as_py(),'[CPF_REMOVIDO],[CPF_REMOVIDO];[CPF_REMOVIDO]')
        self.assertIsNone(output[1].as_py())
        self.assertEqual(output[2].as_py(),'CPF:[CPF_REMOVIDO]x')
        self.assertEqual(output[-1].as_py(),values[-1])
        self.assertEqual(privacy.mask_array(output)[1],0)

    def test_derivada_nao_exporta_originais_e_mascara_metadados(self):
        source={k:['Texto'] for k in privacy.FIELDS}
        source.update(registro_id=['a'*64],arquivo_id=['f01'],texto_limpo=['Não pagar. CPF 12345678900.\nArt. 818.'],
            ementa_limpa=['123.456.789-00'],relator=['Campo 12345678900'])
        batch=pa.RecordBatch.from_pydict(source)
        protected,counts=privacy.protect_batch(batch)
        self.assertFalse(set(protected.schema.names)&privacy.FORBIDDEN)
        self.assertTrue(protected.to_pylist()[0]['cpf_mascarado'])
        self.assertEqual(counts['relator'],1)
        self.assertIn('Não pagar.',protected.to_pylist()[0]['texto_protegido'])
        self.assertIn('12345678900',batch.to_pylist()[0]['texto_limpo'])
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'protegido.csv';acsv.write_csv(protected,p)
            result=privacy.validate_csv(p,1)
            self.assertEqual(result['sequencias_compativeis_residuais'],0)
            self.assertEqual(result['registros_csv_relidos'],1)

    def test_validacao_rejeita_cpf_residual(self):
        source={k:['Texto'] for k in privacy.FIELDS}
        source.update(registro_id=['a'*64],arquivo_id=['f01'])
        source['texto_limpo']=['12345678900']
        protected,_=privacy.protect_batch(pa.RecordBatch.from_pydict(source))
        table=pa.Table.from_batches([protected])
        i=table.schema.get_field_index('texto_protegido');table=table.set_column(i,'texto_protegido',pa.array(['12345678900']))
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'ruim.csv';acsv.write_csv(table,p)
            with self.assertRaises(ValueError):privacy.validate_csv(p,1)

    def test_hash_tecnico_nao_e_numero_pessoal_e_preserva_linhagem(self):
        ident='a'*20+'12345678900'+'b'*33
        source={k:['Texto'] for k in privacy.FIELDS}
        source.update(registro_id=[ident],arquivo_id=['f01'])
        protected,_=privacy.protect_batch(pa.RecordBatch.from_pydict(source))
        self.assertEqual(protected.to_pylist()[0]['registro_id'],ident)
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'ok.csv';acsv.write_csv(protected,p)
            self.assertEqual(privacy.validate_csv(p,1)['sequencias_compativeis_residuais'],0)
