"""Pergunta sobre o próprio processo que só dá para responder lendo a decisão: pede a foto ou o PDF do documento.

Usado pela Triagem do motor de agentes (2026-12-13). A guarda da v3.6 dá uma resposta fixa geral para a consulta
individual ("não consigo consultar processos…") e não muda. Aqui, quando a pergunta é sobre o que uma decisão do
próprio caso quer dizer ou o que vem depois dela, a resposta diz qual documento é preciso ler, aponta o botão
"Anexar PDF ou foto" (leitura sem modelo de linguagem, docs/leitura_documentos.md) e explica, em geral, como aquela
situação costuma funcionar. A página não manda a pergunta anterior: "Isso significa que o valor já vai ser pago pra
mim?" chega sozinha e é reconhecida por si.

Duas condições: (1) o assunto (resultado, recurso, pagamento, prazo, intimação, bloqueio, acordo, texto da decisão) e
(2) marca de que é o caso da pessoa ("meu processo", "pra mim", "recebi uma intimação", "o juiz mandou", "esse
despacho"). Sem a marca, a pergunta é geral ("Qual o prazo para recorrer de uma sentença?") e segue a rota normal.
Quando a guarda já marcou consulta individual, a marca está dada. As explicações estão em revisão por advogado.
"""
from __future__ import annotations

from dataclasses import dataclass

from src.integracao import guardrails as g

# Marca de que a pergunta é sobre o caso da própria pessoa
PROPRIO_CASO = g._rx(
    r'\b(meu|minha|o meu|a minha|no meu|na minha|do meu|da minha|nesse|nessa) (processo|acao|reclamacao|reclamatoria|'
    r'recurso|caso|causa|sentenca|audiencia|acordo|conta|alvara|execucao|intimacao)\b',
    r'\b(pra|para) mim\b', r'\bminha conta\b',
    r'\brecebi (uma|a|um|o) (intimac|notificac|citac|carta|mandado|e-?mail|mensagem)',
    r'\b(fui|fomos) (intimad|citad|notificad|condenad|absolvid)', r'\bme (intimaram|citaram|notificaram|condenaram)\b',
    r'\b(o|a) (juiz|juiza|desembargador\w*|relator\w*|tribunal|vara) (mandou|determinou|deu|negou|decidiu|marcou|disse|'
    r'escreveu|homologou|bloqueou|condenou|aceitou|julgou|intimou|pediu)\b',
    r'\bsaiu (a|o) (sentenca|acordao|decisao|despacho|alvara|resultado|julgamento)\b',
    r'\b(esse|essa|este|esta|desse|dessa|deste|desta|nesse|nessa|isso|isto) (despacho|decisao|sentenca|acordao|intimacao|notificacao|alvara|valor|dinheiro|'
    r'bloqueio|penhora|acordo|movimentacao)\b',
    # "Isso significa…" só com efeito no caso ("…que o valor já vai ser pago?"), não "…que tenho direito a férias?"
    r'\b(isso|isto|isso ai) (significa|quer dizer)\b.*\b(pag|receb|valor|dinheiro|alvara|ganh|perd|deposit|liber|sacar|'
    r'bloque|penhor|condena)', r'\b(bloquearam|penhoraram|congelaram)\b',
    r'\bparcelas? do acordo\b', r'\bnao (pagou|depositou|cumpriu) (o|a) (acordo|parcela)\b',
    r'\bfiz (um|o) acordo\b', r'\b(ganhei|perdi) (a acao|o processo|a causa|o recurso|a reclamacao)\b',
    r'^\W*(entao\W+)?(ganhei|perdi)\W*$', r'\bnao entendi (a|o) (sentenca|despacho|decisao|acordao|intimacao)\b',
)


@dataclass(frozen=True)
class Situacao:
    nome: str
    tema: object           # padrão compilado
    documento: str         # o que é preciso ler, depois de "eu preciso ler"
    explicacao: str        # como costuma funcionar (geral, sem o caso)


SITUACOES = (
    Situacao('bloqueio', g._rx(r'\bbloque', r'\bpenhor', r'\bsisbajud\b', r'\bbacenjud\b', r'\bexecuc',
                               r'\bconta (bloqueada|congelada)\b', r'\bcongelaram\b'),
             'a decisão que mandou fazer o bloqueio ou a penhora',
             'Bloqueio de conta e penhora são ordens do juiz na fase de execução, quando uma dívida reconhecida no '
             'processo não foi paga. O documento diz quem deve, o valor e o motivo. Quem teve um bem ou a conta '
             'bloqueada tem prazo curto para se defender: procure logo um advogado ou a Defensoria Pública.'),
    Situacao('acordo', g._rx(r'\bacordo\b', r'\bparcelas? do acordo\b'),
             'a ata da audiência ou o termo do acordo',
             'O acordo homologado pelo juiz vale como decisão (CLT, art. 831, parágrafo único). A ata ou o termo diz '
             'o valor, as parcelas, as datas de pagamento e a multa se houver atraso. Se o pagamento não vier na '
             'data, o advogado pode pedir a execução do acordo.'),
    Situacao('intimacao', g._rx(r'\bintima', r'\bnotifica', r'\bcitac', r'\bcitad', r'\bcitaram\b', r'\baudiencia',
                                r'\bmandado\b', r'\bcarta (do|da) (tribunal|justica|vara)\b'),
             'a intimação (ou a notificação) que você recebeu',
             'A intimação diz o que o juiz quer, quem deve fazer e até quando. Se for para uma audiência, faltar pode '
             'trazer consequências sérias: quem entrou com a ação e falta pode ter o processo arquivado, e a empresa '
             'que falta pode ser considerada revel (CLT, art. 844). Confirme a data e o horário com o advogado.'),
    Situacao('recurso', g._rx(r'\bacordao', r'\bprovimento\b', r'\bturma\b', r'\bdesembargador',
                              r'\brecurso\b.*\b(aceito|negado|julgado|provido|ganhou|perdeu|caiu)\b',
                              r'\b(trt|tst|tribunal)\b.*\b(julgou|decidiu|aceitou|negou)\b'),
             'o acórdão que o tribunal publicou',
             'No acórdão, o resultado do recurso fica no fim, na parte da decisão: "dar provimento" quer dizer que o '
             'pedido do recurso foi aceito, "negar provimento" que não foi, e "dar parcial provimento" que foi aceito '
             'só em parte. Ainda pode caber outro recurso, com prazo curto.'),
    Situacao('pagamento', g._rx(r'\balvara', r'\b(vai|vao) ser (pago|pagos|paga|liberad\w*|depositad\w*|transferid\w*)\b',
                                r'\b(vou|eu vou) receber\b', r'\bquando (eu )?(recebo|vou receber|vai cair|cai)\b',
                                r'\bquando (vai|vao) (ser pag|ser liberad|cair)', r'\b(posso|da para|da pra) (sacar|receber|levantar)\b',
                                r'\bquanto (eu )?(vou receber|recebo)\b', r'\bliquidac', r'\bcalculos?\b',
                                r'\b(valor|dinheiro|deposito)\b.*\b(liberad|depositad|pago|paga|cair|receb)',
                                r'\bdeposito (judicial|recursal)\b', r'\b(vou|tenho que) (ter que )?pagar\b'),
             'o despacho ou a decisão sobre o pagamento (ou o alvará)',
             'O valor e a data de pagamento dependem da fase do processo e do que o juiz determinou: primeiro vêm os '
             'cálculos (liquidação), depois a ordem de pagamento, e o dinheiro depositado em juízo é liberado por '
             'alvará ou transferência para a conta da pessoa. Em que passo o seu processo está, só o documento diz.'),
    Situacao('prazo', g._rx(r'\bprazo', r'\b(tenho|preciso|devo) (que )?fazer (alguma coisa|algo|o que)\b',
                            r'\bo que (acontece|vem|faco) (agora|depois|em seguida)\b', r'\bproximo passo',
                            r'\b(ainda )?(cabe|tem|da para|da pra) recurso\b', r'\bposso recorrer\b', r'\btransit'),
             'o despacho ou a intimação mais recente',
             'Os prazos do processo contam a partir da intimação, em dias úteis (CLT, art. 775), e costumam ser '
             'curtos: 8 dias para a maior parte dos recursos trabalhistas (Lei 5.584/1970, art. 6º). Se o documento '
             'pede alguma providência sua, procure logo o advogado que acompanha a ação.'),
    Situacao('resultado', g._rx(r'\b(ganhei|perdi)\b', r'\bprocedent', r'\bimprocedent', r'\bganho de causa\b',
                                r'\bcondenad', r'\bcondenou\b', r'\babsolvid', r'\bsentenca'),
             'a sentença que o juiz expediu',
             'Na sentença, o resultado fica no fim, no dispositivo: "procedente" quer dizer que os pedidos foram '
             'aceitos, "procedente em parte" que só alguns foram, e "improcedente" que nenhum foi. O dispositivo '
             'também diz o que a empresa deve pagar ou fazer.'),
    Situacao('decisao', g._rx(r'\bdespach', r'\bdecis(ao|oes)\b', r'\bdecidiu\b', r'\bliminar', r'\btutela',
                              r'\bembargos?\b', r'\bmovimentac',
                              r'\b(juiz|juiza|desembargador\w*|relator\w*) (mandou|determinou|deu|negou|marcou|disse|escreveu|pediu)\b',
                              r'\b(o que|oq) (o juiz|a juiza) (quis dizer|escreveu|disse)\b'),
             'o despacho que o juiz expediu', ''),
)
_POR_NOME = {s.nome: s for s in SITUACOES}


def situacao(pergunta: str, individual: bool = False) -> Situacao | None:
    """A situação da pergunta, se ela for sobre uma decisão do próprio caso; senão None. `individual`: a guarda já
    marcou consulta individual (a marca do próprio caso está dada)."""
    base = g._sem_acento(pergunta or '')
    if not (individual or PROPRIO_CASO.search(base)):
        return None
    for s in SITUACOES:
        if s.tema.search(base):
            return s
    return None


def responder(s: Situacao, pergunta: str = '') -> str:
    documento = s.documento
    if s.nome == 'decisao' and 'decis' in g._sem_acento(pergunta or ''):
        documento = 'a decisão que o juiz expediu'
    partes = [f'Para essa pergunta, eu preciso ler {documento}. Se você tiver acesso, mande uma foto ou o documento em '
              'PDF para que eu analise: use o botão "Anexar PDF ou foto", aqui embaixo, com uma foto nítida da página '
              'inteira.']
    if s.explicacao:
        partes.append(s.explicacao)
    partes.append('Na leitura, eu mostro o tipo da decisão, o resultado e os pedidos, cada ponto com o trecho do '
                  'documento de onde saiu. Nenhum modelo de IA lê o documento, e ele é apagado em poucos minutos; a '
                  'leitura funciona melhor com sentenças e acórdãos.')
    partes.append('Por este campo de perguntas, não consigo consultar o seu processo: o andamento fica na Consulta '
                  'processual, com o número completo (os 20 dígitos do padrão CNJ). Para saber o que fazer no seu caso, '
                  'fale com o advogado que acompanha a ação, a Defensoria Pública ou o sindicato da categoria.')
    return '\n\n'.join(partes)


def por_nome(nome: str) -> Situacao:
    return _POR_NOME[nome]
