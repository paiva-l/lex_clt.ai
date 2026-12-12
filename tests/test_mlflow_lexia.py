"""MLflow do lex_clt.ai (src/integracao/mlflow_lexia.py): registro, apelidos, promoção e a trava de dados."""
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.integracao import mlflow_lexia as ml

TEM_MLFLOW = importlib.util.find_spec('mlflow') is not None
os.environ.setdefault('MLFLOW_DISABLE_AGENT_HINT', '1')


class TestTrava(unittest.TestCase):
    def test_recusa_texto_de_pergunta_e_texto_longo(self):
        for campos in ({'pergunta': 'Tenho direito a férias?'}, {'resposta_final': 'x'}, {'nome': 'Fulana'},
                       {'cpf': '000'}, {'contato': 'a@b.com'}, {'descricao_livre': 'x' * 300}):
            with self.assertRaises(ml.DadoProibido, msg=campos):
                ml.conferir(campos, 'teste')

    def test_aceita_numeros_ids_e_hashes(self):
        ok = {'perguntas': 111, 'primeira_redacao.respostas': 96.0, 'pergunta_id': 'q09_p1_JUS-001',
              'pergunta_sha256': 'a' * 64, 'versao': 'v3.6'}
        self.assertEqual(ml.conferir(ok, 'teste'), ok)

    def test_numeros_pula_itens_e_normas(self):
        d = {'curadoria': {'perguntas': 111, 'itens': {'q1': {'x': 1}}, 'normas': {'Art. 7º': 7},
                           'por_sinal': {'artigo_citado': 71}}, 'gpu': 'Tesla T4', 'ok': True}
        self.assertEqual(ml.numeros(d), {'curadoria.perguntas': 111.0, 'curadoria.por_sinal.artigo_citado': 71.0,
                                         'ok': 1.0})

    def test_relatorios_do_historico_nao_tem_texto(self):
        # Os relatórios que entram no MLflow só podem ter contagens, ids e hashes.
        for a in ml.AVALIACOES:
            texto = (ml.ROOT / a['arquivo']).read_text(encoding='utf-8')
            dados = json.loads(texto)

            def folhas(x):
                if isinstance(x, dict):
                    for k, v in x.items():
                        yield from folhas(v)
                elif isinstance(x, list):
                    for v in x:
                        yield from folhas(v)
                else:
                    yield x
            longos = [f for f in folhas(dados) if isinstance(f, str) and len(f) > 80]
            self.assertEqual(longos, [], a['arquivo'])


@unittest.skipUnless(TEM_MLFLOW, 'precisa do mlflow (requirements-mlflow.txt)')
class TestRegistro(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        d = Path(self.dir.name)
        self.lm = ml.LexiaMLflow(f"sqlite:///{(d / 'teste.db').as_posix()}", (d / 'artefatos').as_uri())

    def tearDown(self):
        import mlflow
        mlflow.end_run()
        self.lm.cliente._tracking_client.store.engine.dispose()
        self.lm.cliente._get_registry_client().store.engine.dispose()
        self.dir.cleanup()

    def test_importar_historico_e_idempotente(self):
        apelidos = ml.importar_historico(self.lm)
        self.assertEqual(apelidos['em-uso'][0], 'v3.6')
        self.assertEqual(apelidos['anterior'][0], 'v3.5')
        ml.importar_historico(self.lm)                         # de novo: não duplica
        versoes = self.lm.cliente.search_model_versions(f"name='{ml.MODELO}'")
        self.assertEqual(sorted(v.tags['versao_lexia'] for v in versoes), ['v3.5', 'v3.6'])
        exp = self.lm.cliente.get_experiment_by_name(ml.EXPERIMENTO_AVALIACAO)
        runs = self.lm.cliente.search_runs([exp.experiment_id])
        self.assertEqual(len(runs), len(ml.AVALIACOES))
        reforco = [r for r in runs if r.info.run_name == 'reforco-busca'][0]
        self.assertEqual(reforco.data.metrics['curadoria.perguntas'], 111)
        self.assertEqual(reforco.data.params['versao_motor'], 'agentes-v1')
        self.assertEqual(len(reforco.data.tags['arquivo_sha256']), 64)

    def test_ciclo_candidato_aprovado_em_uso(self):
        ml.importar_historico(self.lm)
        nova = Path(self.dir.name) / 'versao_congelada_v3_7.json'
        dados = json.loads(ml.VERSOES[1].read_text(encoding='utf-8'))
        nova.write_text(json.dumps(dict(dados, versao='v3.7', anterior='v3.6', data='2026-12-20')), encoding='utf-8')
        self.lm.registrar_versao(nova, 'candidato')
        with self.assertRaises(ValueError):                    # candidato não vai direto para em-uso
            self.lm.promover('v3.7')
        self.lm.apelidar('v3.7', 'aprovado')
        apelidos = self.lm.promover('v3.7')
        self.assertEqual(apelidos['em-uso'][0], 'v3.7')
        self.assertEqual(apelidos['anterior'][0], 'v3.6')      # a que saiu fica para voltar atrás
        self.assertNotIn('aprovado', apelidos)

    def test_reverter_so_a_versao_promovida(self):
        ml.importar_historico(self.lm)
        nova = Path(self.dir.name) / 'agentes.json'
        nova.write_text(json.dumps(dict(versao='agentes-v1@1a2b3c4d', data='2026-12-12',
                                        medicao={'perguntas_novas': {'aprovadas': 0.9}})), encoding='utf-8')
        self.lm.registrar_versao(nova, 'aprovado')
        self.lm.promover('agentes-v1@1a2b3c4d')
        self.assertEqual(self.lm.reverter('v3.5')['em-uso'][0], 'agentes-v1@1a2b3c4d')   # outra versão: não mexe
        apelidos = self.lm.reverter('agentes-v1@1a2b3c4d')
        self.assertEqual(apelidos['em-uso'][0], 'v3.6')
        self.assertEqual(apelidos['candidato'][0], 'agentes-v1@1a2b3c4d')
        self.assertNotIn('anterior', apelidos)

    def test_idade_em_uso(self):
        self.assertIsNone(self.lm.idade_em_uso())
        ml.importar_historico(self.lm)
        self.assertLess(self.lm.idade_em_uso(), 1)
        mv = self.lm.cliente.get_model_version_by_alias(ml.MODELO, 'em-uso')
        self.assertAlmostEqual(self.lm.idade_em_uso(int(mv.creation_timestamp) + 91 * 86_400_000), 91, places=1)

    def test_mesma_versao(self):
        self.assertTrue(ml.mesma_versao('agentes-v1@1a2b3c4d', 'agentes-v1'))
        self.assertFalse(ml.mesma_versao('v3.6', 'agentes-v1'))
        self.assertIsNone(ml.mesma_versao(None, 'v3.6'))

    def test_avaliacao_recusa_relatorio_com_texto(self):
        ruim = Path(self.dir.name) / 'ruim.json'
        ruim.write_text(json.dumps({'total': 3}), encoding='utf-8')
        with self.assertRaises(ml.DadoProibido):
            self.lm.registrar_avaliacao('x', ruim, 'v3.6', 'curadoria_111',
                                        metricas={'total': 3, 'pergunta': 'Tenho direito a férias?'})
        exp = self.lm.cliente.get_experiment_by_name(ml.EXPERIMENTO_AVALIACAO)
        self.assertEqual(self.lm.cliente.search_runs([exp.experiment_id]), [])   # nada gravado

    def test_aviso_da_partida(self):
        ml.importar_historico(self.lm)
        with mock.patch.dict(os.environ, {'LEXIA_MLFLOW_URI': self.lm.uri}):
            self.assertIn('em-uso = v3.6', ml.conferir_em_uso('v3.6'))
            self.assertIn('aponta para v3.6', ml.conferir_em_uso('agentes-v1'))
        with mock.patch.dict(os.environ, {'LEXIA_MLFLOW_URI': ''}):
            self.assertIsNone(ml.conferir_em_uso('v3.6'))


if __name__ == '__main__':
    unittest.main()
