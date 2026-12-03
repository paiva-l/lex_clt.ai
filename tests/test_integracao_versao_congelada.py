"""As versões congeladas: o código atual tem de bater com os registros em src/integracao/.

- versao_congelada.json: a versão atual (v3.6, 2026-12-03), que vai para produção;
- versao_congelada_v3_5.json: a versão anterior (v3.5, 2026-11-24), que continua reproduzível (sem gatilho, o pedido
  da v3.6 é o da v3.5, e o serviço sem o executor de ferramentas é a v3.5).

Se este teste falhar, alguma peça que muda a resposta foi alterada depois do congelamento (prompt, escolha, regra 26,
ferramenta, configuração da busca, legislação, validador, catálogo de precedentes). Ou a mudança é desfeita, ou a versão
é descongelada de propósito (scripts/registrar_versao_congelada.py com outro nome de versão).
"""
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGISTRO = ROOT / 'src/integracao/versao_congelada.json'
REGISTRO_V3_5 = ROOT / 'src/integracao/versao_congelada_v3_5.json'


def _script():
    spec = importlib.util.spec_from_file_location('registrar_versao_congelada', ROOT / 'scripts/registrar_versao_congelada.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _conferir(caso, registro, atuais):
    for nome, valor in registro['pecas'].items():
        with caso.subTest(versao=registro['versao'], peca=nome):
            caso.assertEqual(atuais.get(nome), valor, f'"{nome}" mudou depois do congelamento da {registro["versao"]}')
    caso.assertEqual(set(atuais), set(registro['pecas']))


@unittest.skipUnless(REGISTRO.exists(), 'versão ainda não congelada')
class TestVersaoCongelada(unittest.TestCase):
    def test_pecas_iguais_ao_registro(self):
        _conferir(self, json.loads(REGISTRO.read_text(encoding='utf-8')), _script().pecas())

    @unittest.skipUnless(REGISTRO_V3_5.exists(), 'registro da v3.5 ausente')
    def test_v3_5_continua_reproduzivel(self):
        _conferir(self, json.loads(REGISTRO_V3_5.read_text(encoding='utf-8')), _script().pecas_v3_5())

    def test_servico_usa_a_versao_congelada(self):
        from src.integracao import servico
        registro = json.loads(REGISTRO.read_text(encoding='utf-8'))
        self.assertEqual(servico.VERSAO, registro['versao'])
        self.assertEqual(servico.VERSAO_SEM_FERRAMENTAS, registro.get('anterior', registro['versao']))


if __name__ == '__main__':
    unittest.main()
