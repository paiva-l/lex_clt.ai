"""A versão congelada (v3.5): o código atual tem de bater com o registro em src/integracao/versao_congelada.json.

Se este teste falhar, alguma peça que muda a resposta foi alterada depois do congelamento (prompt, escolha, regra 26,
configuração da busca, legislação, validador, catálogo de precedentes). Ou a mudança é desfeita, ou a versão é
descongelada de propósito (scripts/registrar_versao_congelada.py com outro nome de versão).
"""
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRO = ROOT / 'src/integracao/versao_congelada.json'


def _script():
    spec = importlib.util.spec_from_file_location('registrar_versao_congelada', ROOT / 'scripts/registrar_versao_congelada.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@unittest.skipUnless(REGISTRO.exists(), 'versão ainda não congelada')
class TestVersaoCongelada(unittest.TestCase):
    def test_pecas_iguais_ao_registro(self):
        registro = json.loads(REGISTRO.read_text(encoding='utf-8'))
        atuais = _script().pecas()
        for nome, valor in registro['pecas'].items():
            with self.subTest(peca=nome):
                self.assertEqual(atuais.get(nome), valor, f'"{nome}" mudou depois do congelamento da {registro["versao"]}')
        self.assertEqual(set(atuais), set(registro['pecas']))


if __name__ == '__main__':
    unittest.main()
