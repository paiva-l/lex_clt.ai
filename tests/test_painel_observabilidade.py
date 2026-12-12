import importlib.util
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location('painel', ROOT / 'scripts/painel_observabilidade.py')
painel = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(painel)


def _gravar(pasta, nome, linhas):
    caminho = Path(pasta) / nome
    caminho.write_text('\n'.join(json.dumps(l) if isinstance(l, dict) else l for l in linhas) + '\n', encoding='utf-8')
    return caminho


class TestPainel(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        base = dict(data='2026-12-11', versao='agentes-v1', pergunta_sha256='x')
        self.caminhos = dict(
            registro=_gravar(d, 'r.jsonl', [
                dict(base, acao='responder', status='aprovada', segundos=20.0, tokens=5000,
                     rastro=[dict(de='pesquisa', ms=15000), dict(de='analise', ms=3000,
                             llm=dict(espera_429=2.5)), dict(de='validacao', ms=10, reprovadas={'0': 'prazo: sem fonte'})]),
                dict(base, acao='responder', status='resposta_segura', segundos=40.0, tokens=6000, erro='x'),
                dict(base, acao='institucional', status='fixa', segundos=0.0),
                dict(base, acao='risco_imediato', status='fixa', segundos=0.0, casos_sensiveis=['suicidio']),
                dict(base, data='2026-11-01', status='aprovada', segundos=99.0),   # fora do período
                'linha quebrada',
            ]),
            avaliacoes=_gravar(d, 'a.jsonl', [
                dict(data='2026-12-11', evento='avaliacao', versao='agentes-v1', voto='sim'),
                dict(data='2026-12-11', evento='avaliacao', versao='agentes-v1', voto='nao', motivo='incompleta'),
                dict(data='2026-12-11', evento='avaliacao', versao='v3.6', voto='nao', motivo='errada'),
            ]),
            documentos=_gravar(d, 'd.jsonl', [
                dict(data='2026-12-11', evento='documento', status='ok', origem='ocr', segundos=8.0),
                dict(data='2026-12-11', evento='documento', status='recusado'),
            ]),
            abuso=Path(d) / 'nao_existe.jsonl')
        self.p = painel.montar(7, 100000, hoje=date(2026, 12, 11), caminhos=self.caminhos)

    def tearDown(self):
        self.tmp.cleanup()

    def test_perguntas_do_periodo(self):
        [dia] = self.p['perguntas']
        self.assertEqual(dia['perguntas'], 4)
        self.assertEqual(dia['status'], {'aprovada': 1, 'resposta_segura': 1, 'fixa': 2})
        self.assertEqual(dia['erros'], 1)
        self.assertEqual(dia['acoes']['risco imediato'], 1)
        self.assertEqual(dia['casos_sensiveis'], {'suicidio': 1})

    def test_latencia_ignora_respostas_fixas(self):
        [dia] = self.p['perguntas']
        self.assertEqual(dia['latencia'], {'p50': 20.0, 'p95': 40.0})
        self.assertEqual(dia['etapas']['pesquisa'], {'p50': 15.0, 'p95': 15.0})
        self.assertEqual(dia['espera_429'], {'total': 2.5, 'chamadas_com_espera': 1})
        self.assertEqual(dia['reprovacoes'], {'prazo': 1})

    def test_tokens(self):
        t = self.p['perguntas'][0]['tokens']
        self.assertEqual((t['total'], t['com_llm'], t['maior'], t['fracao_limite']), (11000, 2, 6000, 0.11))

    def test_avaliacoes_por_versao(self):
        a = self.p['avaliacoes']
        self.assertEqual(a['agentes-v1'], dict(sim=1, nao=1, ajudou=0.5, motivos={'incompleta': 1}))
        self.assertEqual(a['v3.6']['ajudou'], 0.0)

    def test_documentos_e_abuso_ausente(self):
        self.assertEqual(self.p['documentos']['leituras'], 2)
        self.assertEqual(self.p['documentos']['p50'], 8.0)
        self.assertEqual(self.p['abuso'], {})

    def test_saidas_sem_texto_sensivel(self):
        t, h = painel.texto(self.p), painel.pagina(self.p)
        self.assertIn('agentes-v1: 1 sim, 1 não (50% ajudou)', t)
        self.assertTrue(h.startswith('<!DOCTYPE html>'))
        self.assertNotIn('http', h.replace('http-equiv', ''))   # nada carregado de fora

    def test_percentil(self):
        self.assertIsNone(painel.pct([], 50))
        self.assertEqual(painel.pct([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 95), 10)
        self.assertEqual(painel.pct([1, 2, 3, 4], 50), 2)


if __name__ == '__main__':
    unittest.main()
