import copy
import json
import tempfile
import unittest
from pathlib import Path

from src.jurisprudencia import audit,structure


class StructureTests(unittest.TestCase):
    def entry(self):return {'sha256':'a'*64,'arquivo_id':'f01','arquivo':'dados.jsonl'}

    def test_limpeza_preserva_negacao_dispositivos_e_comparadores(self):
        original='Art. 5º: não se aplica, salvo § 1º. Valor < 5 e > 2. 2020.5.13.0001'
        cleaned,ops=structure.clean_text(original)
        self.assertEqual(cleaned,original)
        self.assertEqual(ops,[])

    def test_html_nao_concatena_celulas_numericas_e_nao_executa_scripts(self):
        text,ops=structure.clean_text('<p>Art. 5º — não.</p><table><tr><td>12</td><td>34</td></tr></table><script>ignorar()</script>')
        self.assertIn('Art. 5º — não.',text)
        self.assertIn('12 34',text)
        self.assertNotIn('1234',text)
        self.assertNotIn('ignorar()',text)
        self.assertIn('html_para_texto_visivel',ops)

    def test_assinatura_nao_vira_julgamento(self):
        row=structure.normalize_record({'tribunal':'TRT13','data_assinatura':'2020-01-02','ementa':'Texto legal.'},self.entry(),1)
        self.assertIsNone(row['data_julgamento'])
        self.assertEqual(row['data_assinatura'],'2020-01-02')
        self.assertEqual(row['data_referencia_tipo'],'assinatura')

    def test_nome_arquivo_nao_confirma_tribunal(self):
        e={**self.entry(),'arquivo':'jurisprudencias_tst.json'}
        row=structure.normalize_record({'ementa':'Texto.'},e,1)
        self.assertIsNone(row['tribunal'])
        self.assertFalse(row['candidato_tecnico_indexacao'])

    def test_original_e_ementa_sao_preservados_e_input_nao_muda(self):
        original={'tribunal':'TST','ementa':'  § 1º: não.\r\n','processo':' 123 antigo '}
        before=copy.deepcopy(original)
        row=structure.normalize_record(original,self.entry(),1)
        self.assertEqual(original,before)
        self.assertEqual(row['texto_original'],original['ementa'])
        self.assertEqual(row['ementa_original'],original['ementa'])
        self.assertEqual(row['processo_original'],original['processo'])
        self.assertFalse(row['offsets_identicos'])
        self.assertEqual(row['privacidade_status'],'nao_anonimizado_requer_revisao')

    def test_mesmo_processo_nao_remove_documentos_distintos(self):
        a=structure.normalize_record({'tribunal':'TST','processo':'123','ementa':'Decisão A.'},self.entry(),1)
        b=structure.normalize_record({'tribunal':'TST','processo':'123','ementa':'Decisão B.'},self.entry(),2)
        self.assertNotEqual(a['registro_id'],b['registro_id'])
        self.assertEqual(a['grupo_processo_sha256'],b['grupo_processo_sha256'])

    def test_html_nao_balanceado_e_rtf_exigem_revisao(self):
        a=structure.normalize_record({'tribunal':'TST','ementa':'<p>Texto.</p><script>não fechado'},self.entry(),1)
        self.assertIn('html_nao_balanceado_revisar',a['motivos_revisao'])
        self.assertFalse(a['candidato_tecnico_indexacao'])
        b=structure.normalize_record({'tribunal':'TST','ementa':'{\\rtf1 Texto}'},self.entry(),2)
        self.assertIn('rtf_nao_extraido',b['motivos_revisao'])

    def test_pipeline_reconcilia_e_preserva_repetidos_e_quarentena(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);source=root/'dados.jsonl';bad=root/'broken.parquet'
            source.write_text((json.dumps({'tribunal':'TST','processo':'123','ementa':'<p>Não muda.</p>'},ensure_ascii=False)+'\n')*2,encoding='utf-8')
            bad.write_bytes(b'broken')
            audit.run(root,[source,bad])
            folder,result=structure.run(root)
            self.assertEqual(result['registros'],2)
            self.assertEqual(result['registros_excluidos_automaticamente'],0)
            self.assertEqual(result['arquivos_em_quarentena'],1)
            self.assertTrue(result['reconciliacao_com_auditoria'])
            self.assertEqual(result['grupos_repeticao'][0]['ocorrencias_excedentes'],1)
            from src.jurisprudencia.dataset import open_dataset
            self.assertEqual(open_dataset(root).count_rows(),2)
            from src.jurisprudencia.dataset import build_process_groups
            self.assertEqual(build_process_groups(root)['registros'],2)
            self.assertEqual(open_dataset(root).count_rows(),2)
            _,second=structure.run(root)
            self.assertEqual(second['registros'],2)
            self.assertEqual(source.read_text(encoding='utf-8').count('<p>'),2)

    def test_schema_cobre_todos_os_campos_da_normalizacao(self):
        row=structure.normalize_record({'tribunal':'TST','ementa':'Exemplo.'},self.entry(),1)
        self.assertEqual(set(row),set(structure.arrow_schema().names))

    def test_cnj_agrupa_processos_entre_tribunais_sem_mesclar_numeros_antigos(self):
        from src.jurisprudencia.dataset import process_group_key
        number='00000010020205130001'
        self.assertEqual(process_group_key('TST',number,'RR '+number)[0],process_group_key('TRT-13',number,number)[0])
        self.assertNotEqual(process_group_key('TST',None,'123')[0],process_group_key('STF',None,'123')[0])


if __name__=='__main__':unittest.main()
