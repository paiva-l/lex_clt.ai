import copy,json,tempfile,unittest
from pathlib import Path
from src.jurisprudencia.notebook_preservation import NAMES,save_notebook,sha,snapshot
from src.jurisprudencia.notebook_integration import compose,rewrite_references,redirect_generated


def md(ident,text):return dict(cell_type='markdown',id=ident,metadata={'tags':['edicao_usuario']},source=[text])
def code(ident,text):return dict(cell_type='code',id=ident,metadata={},source=[text],execution_count=1,outputs=[])
def book(cells):return dict(nbformat=4,nbformat_minor=5,metadata={'kernelspec':{'name':'lex-clt-ai'},'nota':'preservar'},cells=cells)


class NotebookIntegrationTests(unittest.TestCase):
    def books(self):
        return {NAMES[2]:book([md('intro_estrutura','# 03 — Título atual\n\nTexto da usuária.\n'),code('config_estrutura','base=1\n'),md('contrato_texto_estrutura','## 1. Meu contrato\n\nNão alterar estes parágrafos.\n'),md('quarentena_texto_estrutura','## 3. Histórico\n\nTexto preservado.\n'),code('fim','assert triagem==3\n')]),
            NAMES[3]:book([md('intro_revisao','# 04 — Meu diagnóstico\n\nObservação corrigida, salvo exceção.\n'),code('config_revisao','triagem=origem+1\n')]),
            NAMES[4]:book([md('intro_origens','# 05 — Fontes\n\nMinha explicação de origem.\n'),code('config_origens','origem=base+1\n')])}

    def test_corpos_markdown_e_codigo_preservados_com_ordem_executavel(self):
        books=self.books();original=copy.deepcopy(books);result,trace=compose(books)
        self.assertEqual(books,original)
        self.assertEqual(len(trace),sum(len(b['cells']) for b in books.values()))
        self.assertEqual(len({c['id'] for c in result['cells']}),len(result['cells']))
        self.assertIn('Minha explicação de origem.',''.join(next(c for c in result['cells'] if c['id']=='ori05_intro_origens')['source']))
        self.assertIn('Observação corrigida, salvo exceção.',''.join(next(c for c in result['cells'] if c['id']=='rev04_intro_revisao')['source']))
        ns={}
        for c in result['cells']:
            if c['cell_type']=='code':exec(''.join(c['source']),ns)
        self.assertEqual(ns['triagem'],3)

    def test_links_viram_ancoras_sem_mudar_links_externos(self):
        text='[05 — Minha fonte]('+NAMES[4]+') e [externo](https://example.com/a)'
        self.assertIn('[Minha fonte](#fontes-proveniencia)',rewrite_references(text))
        self.assertIn(NAMES[2]+'#fontes-proveniencia',rewrite_references(text,NAMES[0]))
        self.assertIn('[externo](https://example.com/a)',rewrite_references(text))

    def test_substituicao_estrutural_exige_hash_da_versao_atual(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'notebooks/02_jurisprudencia'/NAMES[2];p.parent.mkdir(parents=True)
            raw=json.dumps(self.books()[NAMES[2]]).encode();p.write_bytes(raw)
            result,_=compose(self.books())
            with self.assertRaises(ValueError):save_notebook(p,result,integration_source_sha256='incorreto')
            self.assertEqual(p.read_bytes(),raw)
            self.assertTrue(save_notebook(p,result,integration_source_sha256=sha(raw)))
            self.assertEqual(len(json.loads(p.read_text())['cells']),len(result['cells']))

    def test_snapshot_inclui_originais_no_historico(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);directory=root/'notebooks/02_jurisprudencia';archive=directory/'historico/teste';archive.mkdir(parents=True)
            historical={}
            for name in NAMES:
                p=(archive if name in NAMES[3:] else directory)/name
                p.write_text(json.dumps(book([md('m','Atual')])));historical[name]=str(p.relative_to(root))
            (directory/'integracao.json').write_text(json.dumps(dict(estado='concluido',destino=NAMES[2],historico={k:historical[k] for k in NAMES[3:]})))
            _,manifest=snapshot(root)
            self.assertEqual(len(manifest['arquivos']),5)
            self.assertIn('historico',manifest['arquivos'][-1]['origem'])

    def test_gerador_legado_nao_recria_04_e_preserva_markdown_integrado(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);directory=root/'notebooks/02_jurisprudencia';directory.mkdir(parents=True)
            (directory/'integracao.json').write_text(json.dumps(dict(estado='concluido',destino=NAMES[2],historico={name:str(Path('notebooks/02_jurisprudencia/historico/v1')/name) for name in NAMES[3:]})))
            current=book([md('rev04_intro_revisao','Meu texto integrado.'),code('rev04_config_revisao','x=1')])
            (directory/NAMES[2]).write_text(json.dumps(current))
            generated=book([md('intro_revisao','Texto antigo'),code('config_revisao','x=2')])
            self.assertTrue(redirect_generated(root,NAMES[3],generated))
            saved=json.loads((directory/NAMES[2]).read_text())
            self.assertEqual(saved['cells'][0],current['cells'][0])
            self.assertEqual(saved['cells'][1]['source'],['x=2'])
            self.assertFalse((directory/NAMES[3]).exists())
