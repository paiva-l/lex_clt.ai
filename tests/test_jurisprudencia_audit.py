import json
import sqlite3
import tempfile
import unittest
import re
import random
from pathlib import Path
from src.jurisprudencia import audit


class JurisprudenciaAuditTests(unittest.TestCase):
    def test_tribunal_estruturado_tem_prioridade_sobre_arquivo_e_citacoes(self):
        flat = audit.flatten({'tribunal': 'TRT17', 'ementa': 'Decisão menciona STF e TRT13.'})
        tribunal, method, conflict = audit.identify_court(flat, 'jurisprudencias_tst.json')
        self.assertEqual(tribunal, 'TRT-17')
        self.assertTrue(method.startswith('campo_estruturado'))
        self.assertFalse(conflict)

    def test_tst_identificado_pelo_orgao_e_nao_pelo_numero_cnj(self):
        flat = audit.flatten({'registro': {'orgao': {'sigla': 'TST'}, 'numFormatado': '0000001-00.2020.5.13.0001'}})
        self.assertEqual(audit.identify_court(flat, 'arquivo.json')[0], 'TST')

    def test_nome_de_arquivo_e_somente_hipotese(self):
        self.assertEqual(audit.identify_court({}, 'jurisprudencia_trt13.jsonl')[:2], ('TRT-13', 'hipotese_nome_arquivo'))
        self.assertEqual(audit.identify_court({}, 'part-00000.parquet')[0], 'não identificado')

    def test_zero_e_false_nao_sao_dados_ausentes(self):
        self.assertFalse(audit.empty(0))
        self.assertFalse(audit.empty(False))
        self.assertTrue(audit.empty('  '))
        p = audit.Profile('test.jsonl')
        p.add({'tribunal': 'STF', 'a': 0, 'b': False}, 1)
        fields = {r['feature']: r for r in p.result()['features']}
        self.assertEqual(fields['a']['preenchidos'], 1)
        self.assertEqual(fields['b']['preenchidos'], 1)

    def test_campo_ausente_diferente_de_nulo_e_vazio(self):
        p = audit.Profile('test.jsonl')
        for i, r in enumerate([{'a': None}, {'a': ''}, {}], 1): p.add(r, i)
        f = next(r for r in p.result()['features'] if r['feature']=='a')
        self.assertEqual((f['campo_ausente'], f['valor_nulo'], f['vazio_nao_nulo']), (1, 1, 1))

    def test_texto_principal_tem_prioridade_e_ementa_nao_e_tratada_como_inteiro_teor(self):
        p = audit.Profile('test.jsonl')
        p.add({'tribunal': 'TST', 'texto_integral': 'texto completo', 'ementa': 'resumo'}, 1)
        self.assertEqual(p.result()['campos_texto_selecionados'], {'texto_integral': 1})

    def test_cpf_repetido_nao_valida_e_email_so_sinaliza(self):
        self.assertFalse(audit.cpf_valid('111.111.111-11'))
        p = audit.Profile('test.jsonl')
        p.add({'ementa': 'Contato fictício: teste@example.org'}, 1)
        self.assertEqual(p.result()['qualidade']['texto_com_email_candidato'], 1)

    def test_jsonl_invalido_nao_descarta_linhas_validas(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'sample.jsonl'
            p.write_text('{"tribunal":"TST"}\nINVALIDO\n\n[]\n', encoding='utf-8')
            issues = {}
            self.assertEqual(len(list(audit.records(p, issues))), 1)
            self.assertEqual(issues['linhas_json_invalidas'], 1)
            self.assertEqual(issues['linhas_vazias'], 1)
            self.assertEqual(issues['registros_nao_objeto'], 1)

    def test_perfil_nao_exporta_texto_nem_nome_de_parte(self):
        p = audit.Profile('sample.jsonl')
        p.add({'tribunal':'TST','ementa':'Conteúdo de teste reservado.','partes':'Parte fictícia reservada'}, 1)
        report = json.dumps(p.result(), ensure_ascii=False)
        self.assertNotIn('Conteúdo de teste reservado.', report)
        self.assertNotIn('Parte fictícia reservada', report)

    def test_otimizacao_preserva_limites_unicode_de_cpf(self):
        reference=re.compile(r'(?<!\d)(\d{3}\.\d{3}\.\d{3}-\d{2}|\d{11})(?!\d)')
        cases=['12345678901','123.456.789-01','012345678901','123456789012',
               '１２３４５６７８９０１','²12345678901','٣12345678901','123.456.789-012']
        rng=random.Random(42)
        cases += [''.join(rng.choices('1234567890.- abc٣²',k=100)) for _ in range(200)]
        for text in cases:
            self.assertEqual([m[0] for m in reference.finditer(text)], [m[0] for m in audit.cpf_candidates(text)])

    def test_otimizacao_preserva_normalizacao_de_espacos(self):
        for text in ['', ' \n\t ', 'a\u001cb\u00a0c\u202fd', '\ntexto  com\tlinhas\r\n']:
            self.assertEqual(audit.normalize_spaces(text), re.sub(r'\s+', ' ', text).strip())

    def test_execucao_com_duplicata_e_arquivo_corrompido(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            a = root/'a.jsonl'
            a.write_text(('{'+'"tribunal":"TST","doc_id":"x","ementa":"Texto idêntico."'+'}\n')*2, encoding='utf-8')
            b = root/'broken.parquet'; b.write_bytes(b'not parquet')
            folder, summary, profiles = audit.run(root, [a, b])
            self.assertEqual(summary['registros_lidos'], 2)
            self.assertEqual(summary['arquivos_com_falha_ou_leitura_parcial'], 1)
            self.assertEqual(summary['registros_canonicos_distintos'], 1)
            self.assertEqual(profiles[1]['status_leitura'], 'erro_leitura')
            self.assertTrue((folder/'dicionario_features.csv').exists())
            _, repeated, _ = audit.run(root, [a,b])
            self.assertEqual(repeated['registros_lidos'], 2)


if __name__ == '__main__': unittest.main()
