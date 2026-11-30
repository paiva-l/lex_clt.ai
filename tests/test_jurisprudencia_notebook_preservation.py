import copy,json,tempfile,unittest
from pathlib import Path
from src.jurisprudencia.notebook_preservation import NAMES,merge_current,save_notebook,snapshot,sha


def book(text='Texto corrigido pela usuária.\n'):
    return dict(nbformat=4,nbformat_minor=5,metadata={'titulo_local':'atual'},cells=[
        dict(cell_type='markdown',id='titulo',metadata={'tags':['preservar']},source=[text],attachments={}),
        dict(cell_type='code',id='config',metadata={},source=['x=1\n'],execution_count=1,
             outputs=[dict(output_type='stream',name='stdout',text='resultado anterior')]),
        dict(cell_type='markdown',id='nova_celula_da_usuaria',metadata={},source=['Minha observação.'])])


class NotebookPreservationTests(unittest.TestCase):
    def test_reformulacao_chunking_exige_hash_atual(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'notebooks/02_jurisprudencia/04_experimentos_chunking_jurisprudencia.ipynb'
            path.parent.mkdir(parents=True);path.write_text(json.dumps(book()),encoding='utf-8')
            before=path.read_bytes();proposed=book('Protocolo novo explicitamente solicitado.')
            with self.assertRaises(ValueError):save_notebook(path,proposed,editorial_source_sha256='incorreto')
            self.assertEqual(path.read_bytes(),before)
            save_notebook(path,proposed,editorial_source_sha256=sha(before))
            self.assertEqual(json.loads(path.read_text(encoding='utf-8')),proposed)
            self.assertTrue((Path(tmp)/'reports/jurisprudencia/versoes_notebooks/automaticas'/sha(before)/path.name).exists())
    def test_reformulacao_chunking_nao_autoriza_outro_notebook(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'notebooks/02_jurisprudencia/03_limpeza_estruturacao_jurisprudencia.ipynb'
            path.parent.mkdir(parents=True);path.write_text(json.dumps(book()),encoding='utf-8')
            before=path.read_bytes()
            with self.assertRaises(ValueError):save_notebook(path,book('Outro'),editorial_source_sha256=sha(before))
            self.assertEqual(path.read_bytes(),before)
    def test_modelo_antigo_nao_restaura_markdown_ou_celula_apagada(self):
        current=book();generated=book('Texto antigo do gerador.')
        generated['cells'].append(dict(cell_type='markdown',id='secao_apagada',metadata={},source=['Obsoleta']))
        generated['cells']=[c for c in generated['cells'] if c['id']!='nova_celula_da_usuaria']
        generated['cells'][1]['source']=['x=2\n']
        result=merge_current(current,generated)
        self.assertEqual([c['id'] for c in result['cells']],[c['id'] for c in current['cells']])
        self.assertEqual(result['cells'][0],current['cells'][0])
        self.assertEqual(result['cells'][2],current['cells'][2])
        self.assertEqual(result['metadata'],current['metadata'])
        self.assertEqual(result['cells'][1]['source'],['x=2\n'])
        self.assertEqual(result['cells'][1]['outputs'],[])

    def test_execucao_preserva_edicao_markdown_feita_durante_processamento(self):
        executed=book('Texto antes da edição.')
        executed['cells'][1]['execution_count']=2
        current=book('Título e explicação corrigidos agora.')
        result=merge_current(current,executed,mode='execution')
        self.assertEqual(result['cells'][0],current['cells'][0])
        self.assertEqual(result['cells'][1]['execution_count'],2)

    def test_execucao_nao_atribui_resultado_a_codigo_modificado(self):
        current=book();executed=book();current['cells'][1]['source']=['x=3\n']
        with self.assertRaises(RuntimeError):merge_current(current,executed,mode='execution')

    def test_insercao_nova_exige_ids_explicitos_sem_reescrever_existentes(self):
        current=book();generated=book('Antigo')
        new=dict(cell_type='markdown',id='nova_solicitada',metadata={},source=['Nova seção solicitada.'])
        generated['cells'].insert(1,new)
        result=merge_current(current,generated,allow_new_cell_ids=['nova_solicitada'])
        self.assertEqual(result['cells'][0],current['cells'][0])
        self.assertEqual(result['cells'][1],new)
        self.assertEqual(result['cells'][-1],current['cells'][-1])

    def test_sem_mudanca_nao_regrava_nem_reformata_json(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'notebooks/02_jurisprudencia'/NAMES[0];p.parent.mkdir(parents=True)
            original=json.dumps(book(),ensure_ascii=True,indent=4).encode()
            p.write_bytes(original);generated=book('Gerador desatualizado.')
            self.assertFalse(save_notebook(p,generated))
            self.assertEqual(p.read_bytes(),original)

    def test_backup_integral_antes_de_atualizar_codigo(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'notebooks/02_jurisprudencia'/NAMES[0];p.parent.mkdir(parents=True)
            original=json.dumps(book(),ensure_ascii=False).encode();p.write_bytes(original)
            generated=book('Antigo');generated['cells'][1]['source']=['x=2\n']
            self.assertTrue(save_notebook(p,generated))
            backup=Path(d)/'reports/jurisprudencia/versoes_notebooks/automaticas'/sha(original)/p.name
            self.assertEqual(backup.read_bytes(),original)
            self.assertEqual(json.loads(p.read_text(encoding='utf-8'))['cells'][0],book()['cells'][0])

    def test_snapshot_nao_altera_os_cinco_arquivos(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);directory=root/'notebooks/02_jurisprudencia';directory.mkdir(parents=True)
            originals={name:json.dumps(book(name),indent=3).encode() for name in NAMES}
            for name,data in originals.items():(directory/name).write_bytes(data)
            folder,manifest=snapshot(root)
            self.assertEqual(len(manifest['arquivos']),5)
            for name,data in originals.items():
                self.assertEqual((directory/name).read_bytes(),data)
                self.assertEqual((folder/name).read_bytes(),data)

    def test_codigo_com_id_ambiguo_e_rejeitado_sem_escrever(self):
        generated=book();generated['cells'].append(copy.deepcopy(generated['cells'][1]))
        with self.assertRaises(ValueError):merge_current(book(),generated)
