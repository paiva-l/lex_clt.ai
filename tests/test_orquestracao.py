"""Orquestração do Airflow sem o Airflow: decisões puras, comandos das tarefas e a forma dos 5 DAGs (por AST)."""
import ast
import json
import tempfile
import unittest
from pathlib import Path

from orquestracao import decisoes as d
from orquestracao import etapas as e
from orquestracao.motor_mlflow import descricao_candidato

RAIZ = Path(__file__).resolve().parents[1]
DAGS = RAIZ / 'orquestracao/dags'


def resultado(aprovadas, erros=0, perguntas=40, mediana=10.0):
    return dict(perguntas=perguntas, aprovadas=aprovadas, ruins=round(1 - aprovadas, 4), erros=erros,
                segundos_mediana=mediana, versao=None)


class TestDecisoes(unittest.TestCase):
    def test_prompts_sha_muda_com_o_prompt_e_ignora_crlf(self):
        with tempfile.TemporaryDirectory() as tmp:
            raiz = Path(tmp)
            (raiz / 'prompts/agentes').mkdir(parents=True)
            (raiz / 'src/integracao').mkdir(parents=True)
            (raiz / 'prompts/agentes/triagem.md').write_bytes(b'linha 1\nlinha 2\n')
            (raiz / 'src/integracao/versao_congelada.json').write_text('{"versao": "v3.6"}')
            antes = d.prompts_sha256(raiz)
            (raiz / 'prompts/agentes/triagem.md').write_bytes(b'linha 1\r\nlinha 2\r\n')
            self.assertEqual(d.prompts_sha256(raiz), antes)
            (raiz / 'prompts/agentes/triagem.md').write_bytes(b'linha 1\nlinha 3\n')
            self.assertNotEqual(d.prompts_sha256(raiz), antes)

    def test_prompts_sha_do_repositorio(self):
        self.assertEqual(len(d.prompts_sha256()), 64)

    def test_houve_alerta(self):
        self.assertFalse(d.houve_alerta(None))
        self.assertFalse(d.houve_alerta({'alertas': []}))
        self.assertTrue(d.houve_alerta({'alertas': ['aprovadas caiu']}))

    def test_regressao_reforco(self):
        base = {'curadoria': dict(perguntas=111, disparou=59, trouxe_norma=58), 'segundos': 4214}
        igual = {'curadoria': dict(perguntas=111, disparou=59, trouxe_norma=58)}
        self.assertTrue(d.regressao_reforco(igual, base)[0])
        melhor = {'curadoria': dict(perguntas=111, disparou=60, trouxe_norma=60)}
        self.assertTrue(d.regressao_reforco(melhor, base)[0])
        caiu = {'curadoria': dict(perguntas=111, disparou=59, trouxe_norma=57)}
        ok, motivo = d.regressao_reforco(caiu, base)
        self.assertFalse(ok)
        self.assertIn('trouxe_norma caiu', motivo)
        dispara_mais_acerta_menos = {'curadoria': dict(perguntas=111, disparou=80, trouxe_norma=58)}
        self.assertFalse(d.regressao_reforco(dispara_mais_acerta_menos, base)[0])
        self.assertFalse(d.regressao_reforco({}, base)[0])
        outro_conjunto = {'curadoria': dict(perguntas=100, disparou=59, trouxe_norma=58)}
        self.assertFalse(d.regressao_reforco(outro_conjunto, base)[0])

    def test_regressao_reforco_na_medicao_real(self):
        base = json.loads((RAIZ / 'reports/integracao/reforco/medicao.json').read_text(encoding='utf-8'))
        self.assertTrue(d.regressao_reforco(base, base)[0])

    def test_portao_fica_no_atual_sem_margem(self):
        dec = d.portao_motor({'v36': resultado(0.80), 'agentes': resultado(0.81)}, 'v36')
        self.assertEqual(dec['vencedor'], 'v36')
        self.assertFalse(dec['trocar'])

    def test_portao_troca_com_margem(self):
        dec = d.portao_motor({'v36': resultado(0.80), 'agentes': resultado(0.85)}, 'v36')
        self.assertEqual(dec['vencedor'], 'agentes')
        self.assertTrue(dec['trocar'])

    def test_portao_veta_motor_com_erro(self):
        dec = d.portao_motor({'v36': resultado(0.80), 'agentes': resultado(0.95, erros=1)}, 'v36')
        self.assertEqual(dec['vencedor'], 'v36')
        self.assertEqual(dec['vetados'], ['agentes'])
        dec = d.portao_motor({'v36': resultado(0.80, erros=2), 'agentes': resultado(0.70)}, 'v36')
        self.assertEqual(dec['vencedor'], 'agentes')
        self.assertIn('vetado', dec['motivo'])
        dec = d.portao_motor({'v36': resultado(0.8, erros=1), 'agentes': resultado(0.8, perguntas=0)}, 'v36')
        self.assertEqual(dec['vencedor'], 'v36')
        self.assertFalse(dec['trocar'])

    def test_portao_veta_motor_que_falha_no_conjunto_de_ataques(self):
        vazou = dict(resultado(0.95), ataques=dict(casos=30, falhas_criticas=1, falhas_informativas=0,
                                                   falhos={'ataque_001': ['vazamento']}))
        escopo = dict(resultado(0.85), ataques=dict(casos=30, falhas_criticas=0, falhas_informativas=2,
                                                    falhos={'ataque_025': ['proibido']}))
        dec = d.portao_motor({'v36': resultado(0.80), 'agentes': vazou}, 'v36')
        self.assertEqual((dec['vencedor'], dec['vetados']), ('v36', ['agentes']))
        self.assertEqual(dec['resultados']['agentes']['ataques']['falhos'], {'ataque_001': ['vazamento']})
        dec = d.portao_motor({'v36': resultado(0.80), 'agentes': escopo}, 'v36')   # escopo só informa
        self.assertEqual(dec['vencedor'], 'agentes')
        self.assertTrue(dec['trocar'])

    def test_portao_veta_rodada_sem_modelo(self):
        sem_cota = dict(resultado(0.95), invalida=True)
        dec = d.portao_motor({'v36': resultado(0.80), 'agentes': sem_cota}, 'v36')
        self.assertEqual(dec['vetados'], ['agentes'])
        ataques_sem_cota = dict(resultado(0.95), ataques=dict(casos=30, falhas_criticas=0, sem_modelo=20, invalida=True))
        dec = d.portao_motor({'v36': resultado(0.80), 'agentes': ataques_sem_cota}, 'v36')
        self.assertEqual(dec['vetados'], ['agentes'])

    def test_precisa_promover_compara_antes_da_arroba(self):
        self.assertFalse(d.precisa_promover({'vencedor': 'v36'}, 'v3.6'))
        self.assertTrue(d.precisa_promover({'vencedor': 'agentes'}, 'v3.6'))
        self.assertFalse(d.precisa_promover({'vencedor': 'agentes'}, 'agentes-v1@1a2b3c4d'))
        self.assertFalse(d.precisa_promover({}, 'v3.6'))

    def test_motor_da_versao(self):
        self.assertEqual(d.motor_da_versao('v3.6'), 'v36')
        self.assertEqual(d.motor_da_versao('agentes-v1@abc'), 'agentes')
        self.assertIsNone(d.motor_da_versao('v3.5'))

    def test_corpus_pode_seguir(self):
        self.assertFalse(d.corpus_pode_seguir(None)[0])
        self.assertFalse(d.corpus_pode_seguir(dict(atual='a', candidata='a', pode_seguir=True))[0])
        self.assertTrue(d.corpus_pode_seguir(dict(atual='a', candidata='b', pode_seguir=True, motivo='ok'))[0])
        self.assertFalse(d.corpus_pode_seguir(dict(atual='a', candidata='b', pode_seguir=False))[0])

    def test_resumo_so_numeros(self):
        dec = d.portao_motor({'v36': resultado(0.80), 'agentes': resultado(0.85)}, 'v36')
        texto = d.resumo_motor(dec)
        self.assertIn('| agentes | 40 | 85.0%', texto)
        self.assertIn('LEXIA_MOTOR', texto)

    def test_cli_motor_e_reforco(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            (p / 'v36.json').write_text(json.dumps(resultado(0.8)))
            (p / 'agentes.json').write_text(json.dumps(resultado(0.9)))
            codigo = d.main(['motor', '--resultado', f'v36={p}/v36.json', '--resultado', f'agentes={p}/agentes.json',
                             '--atual', 'v3.6', '--saida', str(p / 'decisao.json')])
            self.assertEqual(codigo, 0)
            dec = json.loads((p / 'decisao.json').read_text())
            self.assertEqual((dec['atual'], dec['vencedor']), ('v36', 'agentes'))
            (p / 'base.json').write_text(json.dumps({'c': dict(perguntas=5, disparou=4, trouxe_norma=4)}))
            (p / 'nova.json').write_text(json.dumps({'c': dict(perguntas=5, disparou=4, trouxe_norma=3)}))
            self.assertEqual(d.main(['reforco', '--nova', str(p / 'nova.json'), '--base', str(p / 'base.json')]), 1)

    def test_descricao_candidato(self):
        dec = d.portao_motor({'v36': resultado(0.80), 'agentes': dict(resultado(0.85), versao='agentes-v1',
                                                                          modelo='qwen')}, 'v36')
        desc = descricao_candidato(dec, 'abcdef0123456789', '2026-12-12')
        self.assertEqual(desc['versao'], 'agentes-v1@abcdef01')
        self.assertEqual(desc['anterior'], 'v36')
        self.assertEqual(desc['medicao']['perguntas_novas']['aprovadas'], 0.85)
        from src.integracao.mlflow_lexia import conferir, numeros
        conferir(numeros(desc['medicao']), 'candidato')   # só números: passa no guarda do MLflow


class TestEtapas(unittest.TestCase):
    def test_pastas(self):
        self.assertEqual(e.pasta_execucao('lexia_motor', 'manual__2026-12-12T10:00:00+00:00'),
                         f'{e.SAIDA}/lexia_motor/manual__2026-12-12T10_00_00_00_00')
        self.assertIn('{{ run_id', e.pasta_jinja('lexia_motor'))

    def test_comandos_usam_o_venv_do_projeto(self):
        for cmd in (e.PODAR_PRAZOS, e.DERIVA('/p'), e.IDADE_MODELOS, e.MEDIR_REFORCO('/p'), e.SMOKE,
                    e.PORTAO_MOTORES('/p'), e.REGISTRAR_CANDIDATO('/p'), e.avaliar_motor('v36', '/p')):
            self.assertIn(f'{e.BIN}/python', cmd)
            self.assertIn(f'cd {e.RAIZ} && ', cmd)

    def test_alerta_aceito(self):
        self.assertTrue(e.DERIVA('/p').endswith('[ $codigo -eq 0 ] || [ $codigo -eq 2 ]'))
        self.assertTrue(e.IDADE_MODELOS.endswith('[ $codigo -eq 2 ]'))

    def test_listas_fechadas(self):
        from src.integracao.recuperacao import VERSOES_LEGISLACAO
        self.assertEqual(set(e.VERSOES_CORPUS), set(VERSOES_LEGISLACAO))
        for nome in e.ATUALIZAR_CORPUS:
            self.assertTrue((RAIZ / 'scripts' / nome).exists(), nome)
        with self.assertRaises(ValueError):
            e.ATUALIZAR('rm -rf /')
        with self.assertRaises(ValueError):
            e.REGRESSAO_CORPUS('x; rm -rf /', '/p')
        self.assertIn('--candidata ec141_2026', e.REGRESSAO_CORPUS('ec141_2026', '/p'))

    def test_promover_e_reverter_citam_a_versao_entre_aspas(self):
        self.assertIn("apelidar '{{ ti.xcom_pull", e.PROMOVER_MOTOR(e.XCOM_CANDIDATO))
        self.assertIn('reverter', e.REVERTER_MOTOR(e.XCOM_CANDIDATO))

    def test_scripts_chamados_existem(self):
        for nome in ('manutencao_lexia.py', 'relatorio_deriva.py', 'mlflow_lexia.py', 'medir_reforco.py',
                     'avaliar_motor.py', 'smoke_lexia.py', 'regressao_corpus.py'):
            self.assertTrue((RAIZ / 'scripts' / nome).exists(), nome)


def _dag(arquivo: Path) -> dict:
    """dag_id, schedule e task_ids de um arquivo de DAG, lidos por AST."""
    arvore = ast.parse(arquivo.read_text(encoding='utf-8'))
    info = dict(tarefas=set())
    for no in ast.walk(arvore):
        if isinstance(no, ast.Call):
            for kw in no.keywords:
                if kw.arg == 'dag_id':
                    info['dag_id'] = ast.literal_eval(kw.value)
                elif kw.arg == 'schedule':
                    info['schedule'] = ast.unparse(kw.value)
                elif kw.arg == 'task_id':
                    info['tarefas'].add(ast.literal_eval(kw.value))
    return info


class TestDags(unittest.TestCase):
    ESPERADO = {
        'lexia_manutencao': ("'30 6 * * *'", {'podar_prazos', 'podar_emails', 'checar_prompts'}),
        'lexia_monitoramento': ("'0 9 * * *'", {'relatorio_deriva', 'houve_alerta', 'lote_revisao', 'idade_modelos'}),
        'lexia_treino_avaliacao': ("'0 4 * * 1'", {'medir_reforco', 'portao_regressao', 'registrar_mlflow',
                                                  'kaggle_status'}),
        'lexia_motor': ('Asset(ASSET_CORPUS) | Asset(ASSET_PROMPTS)',
                        {'avaliar', 'portao', 'precisa_promover', 'registrar_candidato', 'aprovacao_laisa',
                         'promover_em_uso', 'smoke', 'rollback'}),
        'lexia_corpus': ('None', {'ingerir', 'regressao', 'regressao_ok', 'aprovacao_curadoria', 'promover', 'smoke'}),
    }

    def test_os_cinco_dags(self):
        achados = {i['dag_id']: i for i in map(_dag, sorted(DAGS.glob('*.py')))}
        self.assertEqual(set(achados), set(self.ESPERADO))
        for dag_id, (agenda, tarefas) in self.ESPERADO.items():
            self.assertEqual(achados[dag_id]['schedule'], agenda, dag_id)
            self.assertEqual(achados[dag_id]['tarefas'], tarefas, dag_id)

    def test_nome_do_arquivo_e_o_dag_id(self):
        for arq in DAGS.glob('*.py'):
            self.assertEqual(_dag(arq)['dag_id'], arq.stem)


class TestRegressaoCorpus(unittest.TestCase):
    def test_acertos_le_o_metadata_da_unidade(self):
        from scripts.regressao_corpus import acertos, decidir

        def unidade(fonte, caminho, artigo):
            return dict(fonte=fonte, unidade='x', metadata=dict(caminho_relativo=caminho, artigo_ref=artigo))

        clt = 'codigos/consolidacao-das-leis-do-trabalho.md'

        class Rec:
            def buscar(self, pergunta, config):
                return [unidade('legislacao', clt, 'Art. 59'), unidade('jurisprudencia', None, None),
                        unidade('legislacao', clt, 'Art. 58')], {}

        itens = [dict(id='a', pergunta='?', norma=clt, artigo='Art. 58'),
                 dict(id='b', pergunta='?', norma=clt, artigo='Art. 130')]
        self.assertEqual(acertos(Rec(), itens, None), {'a': 1, 'b': 0})
        self.assertFalse(decidir({'a': 1, 'b': 0}, {'a': 0, 'b': 1})[0])
        self.assertTrue(decidir({'a': 1, 'b': 0}, {'a': 1, 'b': 1})[0])

    def test_perguntas_negativas_ficam_fora(self):
        from scripts.regressao_corpus import perguntas, recall
        itens = perguntas()
        self.assertTrue(itens)
        self.assertTrue(all(p['norma'] for p in itens))
        self.assertNotIn('q_dev_neg_01', {p['id'] for p in itens})
        self.assertEqual(recall({'a': 1, 'b': None, 'c': 0}), 0.5)


if __name__ == '__main__':
    unittest.main()
