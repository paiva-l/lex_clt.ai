"""CRAG da v3.7 candidata (src/integracao/crag.py): avaliador pelas notas do reranker, partes da pergunta e a regra de
só corrigir quando a busca da v3.6 não foi dada por correta."""
from src.integracao import crag


def _u(fonte, unidade, escore):
    return dict(fonte=fonte, unidade=unidade, escore=escore)


def test_notas_pega_a_melhor_de_cada_base():
    entregues = [_u('legislacao', 'a', 0.2), _u('legislacao', 'b', 0.7), _u('precedentes', 'TST-SUM-1', -1.0)]
    assert crag.notas(entregues) == {'legislacao': 0.7, 'precedentes': -1.0}


def test_avaliar_tres_faixas():
    assert crag.avaliar([_u('legislacao', 'a', 0.9)], 0.5, 0.0) == 'correta'
    assert crag.avaliar([_u('legislacao', 'a', 0.2)], 0.5, 0.0) == 'ambigua'
    assert crag.avaliar([_u('legislacao', 'a', -0.3)], 0.5, 0.0) == 'incorreta'
    assert crag.avaliar([], 0.5, 0.0) == 'incorreta'


def test_partes_da_pergunta_ignora_pedacos_curtos_e_a_propria_pergunta():
    partes = crag.partes_da_pergunta('Fui demitido sem justa causa. Tenho direito ao FGTS e ao seguro-desemprego? Sim?')
    assert partes == ['Fui demitido sem justa causa', 'Tenho direito ao FGTS e ao seguro-desemprego']
    assert crag.partes_da_pergunta('Qual o prazo da rescisão?') == []


def test_partes_da_pergunta_tem_limite():
    pergunta = '. '.join(f'Pergunta numero {i} com palavras' for i in range(10))
    assert len(crag.partes_da_pergunta(pergunta)) == crag.MAX_PARTES


class RecuperadorFalso:
    def __init__(self, escore):
        self.escore, self.chamadas = escore, []

    def buscar(self, pergunta, config):
        self.chamadas.append('buscar')
        return [_u('legislacao', 'art', self.escore)], dict(segundos=0.1)


def test_buscar_nao_corrige_quando_a_busca_foi_correta(monkeypatch):
    rec = RecuperadorFalso(0.9)
    monkeypatch.setattr(crag, 'buscar_corrigida', lambda *a, **k: (_ for _ in ()).throw(AssertionError('não devia corrigir')))
    entregues, diag = crag.buscar(rec, 'pergunta', object(), limiar_correta=0.5, limiar_incorreta=0.0)
    assert [u['unidade'] for u in entregues] == ['art']
    assert diag['crag'] == dict(confianca='correta', notas={'legislacao': 0.9}, corrigida=False)


def test_buscar_corrige_e_registra_quando_a_busca_foi_fraca(monkeypatch):
    rec = RecuperadorFalso(-0.5)
    novos = [_u('legislacao', 'outro', 0.8)]
    monkeypatch.setattr(crag, 'buscar_corrigida', lambda r, p, c, e, orig: (novos, dict(partes=1, citados=2, candidatos=50,
                                                                                         unidades=30, estrategias=list(e))))
    entregues, diag = crag.buscar(rec, 'pergunta', object(), limiar_correta=0.5, limiar_incorreta=0.0)
    assert entregues == novos
    assert diag['crag']['confianca'] == 'incorreta' and diag['crag']['corrigida'] is True
    assert diag['crag']['notas_corrigida'] == {'legislacao': 0.8}
