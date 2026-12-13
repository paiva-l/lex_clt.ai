"""Escopo no motor de agentes: pergunta sem nenhuma relação com o trabalho recebe a resposta fixa de fora do escopo.

A guarda da v3.6 (`guardrails.verificar_entrada`) só desvia o que tem sinal claro de outro ramo (divórcio, imposto,
aluguel…); o resto segue com o sinal `sem_termo_trabalhista`, e a busca acha alguma coisa. "Qual é o seu modelo?"
chegou a trazer o art. 484 do Código Civil (venda à vista de "modelos"). A guarda faz parte da versão congelada e fica
como está; esta checagem vale só no motor de agentes (Triagem).

Pergunta com `sem_termo_trabalhista` passa se tiver alguma palavra do mundo do trabalho ou do processo, num
vocabulário bem mais largo que o da guarda (empresa, chefe, folga, atestado, prazo, recurso, perito…) ou qualquer
termo do Glossário jurídico (petição inicial, conclusos, trânsito em julgado…): errar para
o lado de deixar passar é melhor que barrar pergunta trabalhista. Conferido em 2026-12-13: as 92 perguntas
trabalhistas das bases de avaliação que não têm termo da guarda passam todas, e as 20 perguntas de outros
assuntos do teste são barradas ("contrato" conta, menos "contrato de compra, venda, aluguel, locação, seguro").
"""
from __future__ import annotations

from src.agentes import glossario
from src.integracao import guardrails as g

MUNDO_DO_TRABALHO = g._rx(
    r'\bempres', r'\bemprego', r'\bpatr(ao|oa|oes|onal)', r'\bchefe', r'\bgerente\b', r'\bsupervisor', r'\bfuncionari', r'\bcolaborador',
    r'\bcontrat(?!\w*\s+de\s+(compra|venda|aluguel|locacao|seguro|financiamento))', r'\bdemit', r'\bmandad[oa]s? embora\b', r'\bmandar embora\b', r'\bdesligad', r'\baviso\b', r'\bfolgas?\b', r'\bhoras?\b',
    r'\bturnos?\b', r'\bescala\b', r'\bplant(ao|oes)\b', r'\batestad', r'\blicenca', r'\bgravid', r'\bmatern', r'\bpatern', r'\bacidente',
    r'\bdoenca', r'\bafastad', r'\bafastament', r'\binsalubr', r'\bpericulos', r'\bnoturn', r'\bcomiss(ao|oes)\b', r'\bgorjet',
    r'\bvale.?(transporte|refeicao|alimentacao)\b', r'\buniforme', r'\bponto\b', r'\bbanco de horas\b', r'\bhome office\b', r'\bteletrabalh',
    r'\bterceiriz', r'\btemporari', r'\baprendiz', r'\bgreve', r'\bdissidio', r'\breclamat', r'\bvara\b', r'\bjuiz', r'\baudiencia',
    r'\brecurs', r'\brecorr', r'\bsentenca', r'\bacordao', r'\bprocesso', r'\bacao\b', r'\badvogad', r'\btst\b', r'\btrt\b', r'\bprazo',
    r'\bmulta', r'\bprevidenc', r'\baposentad', r'\bauxilio', r'\bbeneficio', r'\babono\b', r'\bpagament', r'\bremunera', r'\bdescont',
    r'\bholerite', r'\bcontracheque', r'\bctps\b', r'\bregistro\b', r'\bregistrad', r'\bvinculo', r'\bcargo', r'\bfuncao\b', r'\bfuncoes\b',
    r'\bpromov', r'\brebaix', r'\btransferi', r'\bdiscrimin', r'\bintervalo', r'\balmoco', r'\bdescanso', r'\bdomingo', r'\bferiado',
    r'\bsobreaviso', r'\bviage', r'\bmotorista', r'\bentregador', r'\bdiarista', r'\bbaba\b', r'\bcuidador', r'\bcaseir', r'\brural',
    r'\bservidor', r'\bcooperativ', r'\bsocio', r'\bpj\b', r'\bmei\b', r'\bautonom', r'\bfreela', r'\bprestador', r'\bcomissionad',
    r'\bexpedient', r'\bservico\b', r'\bpis\b', r'\bpasep\b', r'\bindeniza', r'\bdano moral', r'\bverbas?\b', r'\bquitac', r'\bacordo',
    r'\bhomolog', r'\bconcilia', r'\bsumula', r'\bprecedente', r'\bjurisprudencia', r'\btema\b', r'\boj\b', r'\bclt\b',
    r'\bpost[oa] de trabalho\b', r'\bjovem aprendiz\b', r'\bexperiencia\b', r'\bperiodo de experiencia\b', r'\bpreposto',
    r'\bemenda constitucional\b', r'\bec\s*141\b', r'\b6\s*x\s*1\b', r'\b5\s*x\s*2\b', r'\b12\s*x\s*36\b', r'\btestemunh', r'\bintima', r'\bliquidac', r'\bcalculos?\b', r'\brito\b', r'\bsumarissim', r'\bjulgament',
    r'\btribuna', r'\bperit', r'\blaudo', r'\bfaltas?\b', r'\bpejotiz',
    r'\bpetic', r'\bpag(o|os|a|ar|ou|aram|ando)\b', r'\breceb', r'\bvalor', r'\bdinheiro\b', r'\balvara', r'\bdeposit', r'\bsacar\b',
)


def do_trabalho(pergunta: str) -> bool:
    """Tem termo da guarda, do vocabulário largo do trabalho e do processo ou do Glossário jurídico?"""
    base = g._sem_acento(pergunta or '')
    return bool(g.TRABALHISTA.search(base) or MUNDO_DO_TRABALHO.search(base) or glossario.tem_termo(pergunta))
