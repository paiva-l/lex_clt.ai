"""Checagem NLI no validador (src/integracao/nli.py), com um modelo falso: sem baixar o mDeBERTa."""
import unittest

from src.integracao import guardrails as g
from src.integracao import nli

FONTES = [
    dict(texto='Art. 130. Após cada período de 12 meses de vigência do contrato de trabalho, o empregado terá direito '
               'a férias de 30 dias corridos. Parágrafo único. É vedado descontar faltas do período de férias.',
         artigo_ref='Art. 130', tipo='legislacao', caminho='clt.md'),
    dict(texto='Súmula 7 do TST. A indenização pelo não deferimento das férias no tempo oportuno será calculada com '
               'base na remuneração devida ao empregado na época da reclamação.', tipo='precedentes'),
]
SUSTENTADA = 'Depois de 12 meses de contrato, o empregado tem direito a 30 dias de férias [Fonte 1].'
INVENTADA = 'O empregador pode dividir as férias em quatro períodos de qualquer tamanho [Fonte 1].'
CONTRARIA = 'A indenização das férias é calculada pelo salário da época da admissão do empregado [Fonte 2].'


class Falsa(nli.ChecagemNLI):
    """Entailment alto para a frase sustentada, contradição para a contrária e neutro para o resto."""
    chamadas = 0

    def probabilidades(self, frase, trechos, lote=16):
        Falsa.chamadas += 1
        if 'dias de férias' in frase:
            p = dict(sustenta=0.95, nao_trata=0.04, contradiz=0.01)
        elif 'admissão' in frase:
            p = dict(sustenta=0.02, nao_trata=0.08, contradiz=0.9)
        else:
            p = dict(sustenta=0.1, nao_trata=0.85, contradiz=0.05)
        return [p for _ in trechos]


class TestPreparacao(unittest.TestCase):
    def test_limpar_frase(self):
        self.assertEqual(nli.limpar_frase('- **Férias** de 30 dias [Fonte 1] [Fonte 2].'), 'Férias de 30 dias .')

    def test_janelas_e_selecao_lexical(self):
        texto = ' '.join(f'Frase número {i} sobre assunto{i}.' for i in range(10))
        self.assertEqual(len(nli.janelas(texto)), 10 - nli.FRASES_POR_JANELA + 1)
        melhores = nli.melhores_janelas('fala do assunto7 apenas', texto, n=2)
        self.assertEqual(len(melhores), 2)
        self.assertTrue(all('assunto7' in j for j in melhores))

    def test_fonte_curta_vira_uma_janela(self):
        self.assertEqual(nli.janelas('Uma frase só.'), ['Uma frase só.'])
        self.assertEqual(nli.janelas(''), [])


class TestChecagem(unittest.TestCase):
    def test_alertas_por_frase(self):
        checagem = Falsa()
        alertas = checagem([SUSTENTADA, INVENTADA, CONTRARIA, 'Frase curta [Fonte 1].', 'Sem citação nenhuma aqui, só texto.'], FONTES)
        self.assertEqual(sorted(a['codigo'] for a in alertas), ['nli_contradiz', 'nli_nao_sustentada'])
        self.assertIn('Fonte 2', next(a for a in alertas if a['codigo'] == 'nli_contradiz')['detalhe'])

    def test_fonte_inexistente_nao_e_conferida(self):
        self.assertEqual(Falsa()(['Esta frase cita uma fonte que não existe na lista [Fonte 9].'], FONTES), [])


class TestNoValidador(unittest.TestCase):
    TEXTO = f'{SUSTENTADA} {INVENTADA}\n\nEsta resposta é informativa e não substitui a orientação de um advogado.'

    def test_sem_nli_e_o_validador_da_v3_6(self):
        Falsa.chamadas = 0
        r = g.verificar_saida(self.TEXTO, FONTES, versao='v3')
        self.assertFalse(any(a['codigo'] in g.BLOQUEANTES_NLI for a in r.alertas))
        self.assertEqual(Falsa.chamadas, 0)

    def test_avisar_nao_bloqueia(self):
        r = g.verificar_saida(self.TEXTO, FONTES, versao='v3', nli=Falsa())
        self.assertIn('nli_nao_sustentada', {a['codigo'] for a in r.alertas})
        self.assertTrue(r.aprovada)

    def test_bloquear(self):
        r = g.verificar_saida(self.TEXTO, FONTES, versao='v3', nli=Falsa(), nli_bloqueia=True)
        self.assertFalse(r.aprovada)

    def test_v1_ignora_nli(self):
        r = g.verificar_saida(self.TEXTO, FONTES, versao='v1', nli=Falsa(), nli_bloqueia=True)
        self.assertFalse(any(a['codigo'] in g.BLOQUEANTES_NLI for a in r.alertas))


if __name__ == '__main__':
    unittest.main()
