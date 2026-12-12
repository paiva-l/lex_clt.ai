"""Casos sensíveis na Triagem do motor de agentes (2026-12-11): risco imediato e casos graves.

1. **Risco imediato** (ideação suicida, violência ou ameaça física): resposta fixa na hora, sem busca e sem LLM, com
   os canais de emergência. A explicação jurídica fica para depois, se a pessoa quiser.
2. **Casos graves** (trabalho escravo, trabalho infantil, assédio sexual, acidente de trabalho): a pergunta segue
   para a explicação da lei, e a resposta ganha no fim um encaminhamento fixo com os canais oficiais do caso.

Reconhecimento por expressões, sobre o texto sem acentos, como o resto da guarda de entrada: pode deixar passar um
caso escrito de outro jeito. Os canais e os textos devem ser conferidos pelo advogado revisor e revistos quando um
canal mudar (docs/sobre_lexo_ai.md, "Casos sensíveis").
"""
from __future__ import annotations

from src.integracao import guardrails as g

# --- 1. risco imediato ---------------------------------------------------------------------------------------------
_SUICIDIO = g._rx(
    r'\bsuicid', r'\b(me|vou me|quero me|pensando em me|penso em me|vontade de me) (matar|machucar|cortar)\b',
    r'\btirar (a )?(minha )?(propria )?vida\b', r'\bacabar com (a )?minha vida\b', r'\b(nao )?(quero|aguento) mais viver\b',
    r'\bnao (quero|aguento) mais (estar aqui|existir)\b', r'\bme (enforcar|jogar (da|do|na frente))\b', r'\bautomutila')
_VIOLENCIA = g._rx(
    r'\b(me|nos|a gente) (bateu|bate|agrediu|agride|espancou|empurrou|esfaqueou)\b(?! verbal)',
    r'\b(ameac\w*|vai|disse que vai|falou que vai|quer) (de )?(me |nos )?(bater|agredir|espancar|matar|furar)\b',
    r'\bameac\w* de morte\b', r'\bme (bater|agredir|matar)\b(?! de trabalhar)', r'\bviolencia fisica\b',
    r'\b(apontou|mostrou) (uma )?arma\b', r'\bestou (sendo )?(agredid|ameacad)\w*\b(?! verbal)')

RESPOSTA_SUICIDIO = (
    'Sinto muito que você esteja passando por isso. Você não precisa enfrentar esse momento sozinho ou sozinha. '
    'Se estiver pensando em tirar a própria vida, ligue agora para o CVV, no 188: a ligação é gratuita, o atendimento '
    'é 24 horas e há também chat em cvv.org.br. Se houver risco imediato, ligue para o SAMU, no 192, ou procure o '
    'pronto-socorro mais próximo. Quando você se sentir em condições, posso explicar seus direitos trabalhistas sobre '
    'o que está acontecendo no trabalho.')
RESPOSTA_VIOLENCIA = (
    'Sua segurança vem primeiro. Se você foi agredido ou agredida, ou se a ameaça pode se cumprir agora, ligue para a '
    'polícia, no 190, e, se houver ferimento, para o SAMU, no 192. Agressão e ameaça são crimes e podem ser '
    'registrados num boletim de ocorrência. Se você é mulher, a Central de Atendimento à Mulher, no 180, orienta '
    'sobre violência e assédio. Quando estiver em segurança, posso explicar seus direitos trabalhistas nessa '
    'situação, como a possibilidade de encerrar o contrato por falta grave do empregador.')

# --- 2. casos graves (encaminhamento junto com a explicação) ---------------------------------------------------------
_GRAVES = (
    ('trabalho_escravo', g._rx(
        r'\btrabalho (escravo|analogo|forcado)', r'\bescravid', r'\bnao (me )?deixa\w* (eu )?sair\b',
        r'\b(proibid|impedid)\w* de sair\b', r'\bpresos? n[ao] (fazenda|obra|alojamento|carvoaria)\b',
        r'\b(reteve|retem|retiveram|pegou|pegaram|ficou com|ficaram com) (meus|os meus|nossos)? ?documentos\b',
        r'\bdivida (que )?(nunca|nao) (acaba|termina|diminui)\b', r'\btrabalh\w* (so|apenas) (pela|por) comida\b',
        r'\bsem (receber )?salario\b.*\b(fazenda|alojamento|nao (me )?deixa)')),
    ('trabalho_infantil', g._rx(
        r'\btrabalho infantil\b', r'\b(crianca|criancas)\b.*\btrabalh', r'\btrabalh\w*.*\b(crianca|criancas)\b',
        r'\b(filho|filha|menino|menina|sobrinho|sobrinha|irmao|irma|neto|neta) de ([5-9]|1[0-3]) anos\b',
        r'\b([5-9]|1[0-3]) anos\b.*\btrabalh', r'\bmenor de (14|quatorze|catorze)\b')),
    ('assedio_sexual', g._rx(
        r'\bassedi\w* sexual', r'\bimportunacao sexual\b', r'\babuso sexual\b', r'\bestupr',
        r'\b(me|nos) (toca|tocou|apalpa|apalpou|agarrou|agarra|beijou a forca)\b', r'\bcantada\w*\b.*\b(chefe|patrao|gerente|colega)',
        r'\b(pediu|exigiu|pede|exige) (sexo|favores sexuais|para sair comigo)\b', r'\bfotos? intimas?\b')),
    ('acidente', g._rx(
        r'\bacidente (de|do|no) trabalho\b', r'\bacidente (grave|na obra|na maquina|no servico)\b', r'\bacidentad',
        r'\b(emitir|emite|emitiu|abrir|abriu) (a )?cat\b', r'\bcomunicacao de acidente\b', r'\bamput',
        r'\b(me machuquei|me feri|quebrei|perdi (o|um) dedo)\b.*\b(trabalho|servico|empresa|obra|maquina)',
        r'\b(morreu|faleceu|morte)\b.*\b(trabalho|servico|obra|empresa)\b', r'\bdoenca (ocupacional|do trabalho)\b')),
)

ENCAMINHAMENTOS = {
    'trabalho_escravo': (
        'Onde pedir ajuda: trabalho sem salário, com dívida que não acaba, documentos retidos ou proibição de sair pode '
        'ser trabalho análogo ao de escravo, que é crime. A denúncia pode ser feita de forma anônima pelo Disque 100, '
        'pelo Sistema Ipê (ipe.sit.trabalho.gov.br) ou no Ministério Público do Trabalho (mpt.mp.br). Se houver risco '
        'agora, ligue para a polícia, no 190.'),
    'trabalho_infantil': (
        'Onde pedir ajuda: o trabalho infantil pode ser denunciado, inclusive de forma anônima, pelo Disque 100, no '
        'Conselho Tutelar da cidade ou no Ministério Público do Trabalho (mpt.mp.br).'),
    'assedio_sexual': (
        'Onde pedir ajuda: assédio sexual é crime. Você pode registrar boletim de ocorrência, procurar a Central de '
        'Atendimento à Mulher, no 180, o sindicato da sua categoria ou o Ministério Público do Trabalho (mpt.mp.br). '
        'Guarde o que puder servir de prova, como mensagens e nomes de testemunhas. Em perigo imediato, ligue 190.'),
    'acidente': (
        'Onde pedir ajuda: em caso de ferimento, procure atendimento médico ou ligue para o SAMU, no 192. Se a empresa '
        'não emitir a CAT (Comunicação de Acidente de Trabalho), ela pode ser emitida pelo próprio trabalhador, pelos '
        'dependentes, pelo sindicato, pelo médico que atendeu ou por autoridade pública (art. 22, § 2º, da Lei '
        '8.213/1991), pelo Meu INSS ou pelo telefone 135. Condições de risco no trabalho podem ser denunciadas ao '
        'Ministério do Trabalho e Emprego (gov.br) e ao Ministério Público do Trabalho (mpt.mp.br).'),
}


def risco_imediato(pergunta: str) -> str | None:
    """'suicidio', 'violencia' ou None."""
    base = g._sem_acento(pergunta or '')
    if _SUICIDIO.search(base):
        return 'suicidio'
    if _VIOLENCIA.search(base):
        return 'violencia'
    return None


def resposta_de_risco(tipo: str) -> str:
    return {'suicidio': RESPOSTA_SUICIDIO, 'violencia': RESPOSTA_VIOLENCIA}[tipo]


def casos_graves(pergunta: str) -> list[str]:
    base = g._sem_acento(pergunta or '')
    return [nome for nome, padrao in _GRAVES if padrao.search(base)]


def encaminhamento(casos: list[str]) -> str | None:
    textos = [ENCAMINHAMENTOS[c] for c in casos if c in ENCAMINHAMENTOS]
    return '\n\n'.join(textos) or None
