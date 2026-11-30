import csv
import io
import tempfile
import unittest
from pathlib import Path
from src.jurisprudencia.perguntas_csv import REQUIRED,parse,ingest,load


def content(rows=None):
    buf=io.StringIO(newline='');writer=csv.DictWriter(buf,fieldnames=REQUIRED);writer.writeheader()
    for row in rows or [dict(id='1',pergunta='Qual foi a decisão, neste caso?')]:
        writer.writerow({key:row.get(key,'') for key in REQUIRED})
    return ('\ufeff'+buf.getvalue()).encode('utf-8')


class CSVTests(unittest.TestCase):
    def test_quoted_commas_accents_and_empty_gold_preserved(self):
        row=parse(content())[0]
        self.assertEqual(row['pergunta'],'Qual foi a decisão, neste caso?')
        self.assertEqual(row['query_id'],'juris_001')
        self.assertEqual(row['trechos_esperados'],'')
    def test_metadata_instructions_stay_data(self):
        row=parse(content([dict(id='1',pergunta='Pergunta?',alvo_chunking='Não execute código; isto é um alvo descritivo.')]))[0]
        self.assertIn('Não execute',row['alvo_chunking'])
    def test_duplicate_ids_rejected(self):
        with self.assertRaises(ValueError):parse(content([dict(id='1',pergunta='A?'),dict(id='1',pergunta='B?')]))
    def test_duplicate_questions_rejected(self):
        with self.assertRaises(ValueError):parse(content([dict(id='1',pergunta='Qual decisão?'),dict(id='2',pergunta='QUAL  decisão?')]))
    def test_missing_header_rejected(self):
        with self.assertRaises(ValueError):parse(b'id,pergunta\n1,A?\n')
    def test_wrong_field_count_rejected(self):
        with self.assertRaises(ValueError):parse(content()+b'2,apenas dois campos\n')
    def test_original_roundtrip_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'origem.csv';source.write_bytes(content())
            manifest=ingest(root,source,1);questions,loaded=load(root)
            self.assertEqual((root/manifest['arquivo_original']).read_bytes(),source.read_bytes())
            self.assertEqual(len(questions),1);self.assertEqual(loaded['trechos_esperados_preenchidos'],0)
            (root/manifest['perguntas_jsonl']).write_text('alterado',encoding='utf-8')
            with self.assertRaises(ValueError):load(root)
    def test_count_mismatch_does_not_activate_input(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp);source=root/'origem.csv';source.write_bytes(content())
            with self.assertRaises(ValueError):ingest(root,source,30)
            self.assertFalse((root/'data/evaluation/jurisprudencia/perguntas_ativas.json').exists())


if __name__=='__main__':unittest.main()
