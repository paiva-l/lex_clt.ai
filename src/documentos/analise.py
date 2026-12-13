"""Análise de um documento enviado: leitura -> segmentação -> tipo e fase -> campos -> resultado -> frases.

Vem do `worker/documento.py` da equipe (femathrl0/Lexai, 2026-12-11). As frases sobre o documento são **fatos lidos
nele por regras** (tipo, resultado do recurso ou da sentença, pedidos e o resultado de cada um), sempre com o trecho
literal de onde saíram, e passam pelas regras de saída da Validação dos agentes (`motivo_por_regra`: sem conselho,
sem promessa e sem número que não esteja no trecho) antes de sair. Nenhum modelo de linguagem lê o documento.

Diferenças em relação à equipe:
  - os limiares de abstenção são os do `worker/modelos/em_uso.yml` da equipe, fixos aqui (não há MLflow);
  - o trecho devolvido com cada frase sai mascarado (`extracao.mascarar_documento`): CPF, CNPJ, processo, PIS, CTPS,
    RG, CEP, endereço, e-mail, telefone e os nomes que aparecem depois de "RECLAMANTE:", "RELATOR:" etc.
Nenhum nome de parte entra nas frases: o extrator só devolve papéis.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import extracao, extrator_campos, resultado_pedido, tipo_documento
from .contratos import Classificacao, DocumentoLido, Frase, Segmentos
from .segmentador import segmentar

# worker/modelos/em_uso.yml da equipe: classificador_tipo_fase e resultado_pedido (regras)
LIMIAR_TIPO = 0.44
LIMIAR_RESULTADO = 0.5
TAMANHO_TRECHO = 1500

TEXTO_RECURSO = {'provido': 'foi provido (o tribunal deu razão a quem recorreu)',
                 'parcialmente_provido': 'foi parcialmente provido (o tribunal deu razão em parte a quem recorreu)',
                 'desprovido': 'foi desprovido (o tribunal manteve a decisão anterior)',
                 'nao_conhecido': 'não foi conhecido (o tribunal não chegou a analisar o mérito)'}
NOME_PARTE = {'outro': 'cabeçalho e ementa', 'relatorio': 'relatório', 'fundamentacao': 'fundamentação',
              'dispositivo': 'dispositivo'}
TEXTO_PEDIDO = {'procedente': 'foi reconhecido', 'improcedente': 'não foi reconhecido',
                'parcialmente_procedente': 'foi reconhecido em parte'}
TEXTO_GERAL = {'procedente': 'julgados procedentes (o juiz reconheceu os pedidos)',
               'improcedente': 'julgados improcedentes (o juiz não reconheceu os pedidos)',
               'parcialmente_procedente': 'julgados parcialmente procedentes (o juiz reconheceu parte dos pedidos)'}


@dataclass
class Analise:
    segmentos: Segmentos
    classificacao: Classificacao
    resultado_recurso: str | None
    frases: list[Frase] = field(default_factory=list)


def _texto(doc: DocumentoLido) -> str:
    return '\n\n'.join(b.texto for p in doc.paginas for b in p.blocos)


def _trecho(segmentos: Segmentos, parte: str, contem: str | None = None, minimo: int = 40):
    """Primeiro trecho da parte (a partir do marcador `contem`, se dado) com texto de verdade: o bloco do título
    sozinho ("CONCLUSÃO", "EMENTA") não serve de citação."""
    candidatos = [t for t in segmentos.trechos if t.parte == parte]
    if contem is not None:
        inicio = next((i for i, t in enumerate(candidatos) if contem.lower() in t.texto.lower()), None)
        if inicio is None:
            return None
        candidatos = candidatos[inicio:]
    return next((t for t in candidatos if len(t.texto.strip()) >= minimo), candidatos[0] if candidatos else None)


def _frases(candidatas, nomes) -> list[Frase]:
    """Regras de saída da Validação; sem filtro lexical, porque a frase é uma paráfrase curta de um trecho longo do
    próprio documento. O trecho sai mascarado."""
    from src.agentes.validacao import motivo_por_regra

    frases = []
    for texto_frase, t in candidatas:
        if motivo_por_regra(texto_frase, t.texto, limiar_lexical=0) is None:
            trecho, _ = extracao.mascarar_documento(t.texto[:TAMANHO_TRECHO], nomes)
            frases.append(Frase(ordem=len(frases), texto=texto_frase, trecho_id=t.id, trecho_texto=trecho,
                                fonte=f'seu documento — {NOME_PARTE[t.parte]}'))
    return frases


def analisar(doc: DocumentoLido) -> Analise:
    seg = segmentar(doc)
    texto = _texto(doc)
    nomes = extracao.nomes_rotulados(texto)
    tipo = tipo_documento.classificar(texto, limiar_abstencao=LIMIAR_TIPO)
    campos = extrator_campos.extrair(texto, trecho_id=seg.trechos[0].id if seg.trechos else None)
    ementa = extrator_campos.ementa(texto)
    t_ementa = _trecho(seg, 'outro', 'EMENTA')
    pedidos = resultado_pedido.pedidos_da_ementa(ementa, limiar_abstencao=LIMIAR_RESULTADO,
                                                 trecho_id=t_ementa.id if t_ementa else None)
    conclusao = resultado_pedido.trecho_conclusao(texto) or resultado_pedido.trecho_acordam(texto)
    recurso = resultado_pedido.classificar_regra(conclusao) if conclusao else None
    cls = Classificacao(tarefa_id=doc.tarefa_id, tipo_documento=tipo['tipo'], confianca_tipo=tipo['confianca_tipo'],
                        fase=tipo['fase'], confianca_fase=tipo['confianca_fase'], campos=campos, pedidos=pedidos,
                        abstencao=tipo['abstencao'])
    if cls.abstencao:
        sentenca = _sentenca(doc, seg, campos, nomes)
        if sentenca is not None:
            return sentenca

    candidatas: list[tuple[str, object]] = []
    if cls.tipo_documento and (t := seg.trechos[0] if seg.trechos else None):
        fase = f', da fase de {cls.fase}' if cls.fase else ''
        candidatas.append((f'Este documento é um acórdão de {tipo_documento.NOMES[cls.tipo_documento]}{fase}.', t))
    if recurso and (t := _trecho(seg, 'dispositivo')):
        candidatas.append((f'Segundo o dispositivo, o recurso {TEXTO_RECURSO[recurso]}.', t))
    for p in pedidos:
        if p.resultado in TEXTO_PEDIDO and t_ementa:
            candidatas.append((f'Sobre {p.pedido.lower()}, o direito {TEXTO_PEDIDO[p.resultado]} nesta decisão.', t_ementa))
    return Analise(segmentos=seg, classificacao=cls, resultado_recurso=recurso, frases=_frases(candidatas, nomes))


def _minuscula(texto: str) -> str:
    """Primeira letra minúscula sem estragar siglas ("FGTS", "CLT") nem "Art."."""
    return texto[:1].lower() + texto[1:] if texto[1:2].islower() else texto


def _sentenca(doc: DocumentoLido, seg: Segmentos, campos, nomes) -> Analise | None:
    """Sentença de primeiro grau (Vara do Trabalho), que as regras de acórdão do TRT não cobrem.

    Tipo pelo cabeçalho; resultado geral e por pedido pelo dispositivo ("julgo parcialmente procedentes ... para
    condenar ao pagamento de: a) ...; b) ...", "julgo improcedente o pedido de ..."). Só entra quando o tipo de
    acórdão se abstém; sem dispositivo legível, não diz nada.
    """
    tipo, conf = extracao.tipo_documento(_texto(doc))
    if tipo != 'sentenca':
        return None
    geral, pedidos, extras = extracao.resultados(seg)
    t_disp = _trecho(seg, 'dispositivo')
    if t_disp is not None:  # cita o dispositivo inteiro: a lista de condenações costuma ocupar vários blocos
        inteiro = ' '.join(t.texto for t in seg.trechos if t.parte == 'dispositivo')
        t_disp = t_disp.model_copy(update={'texto': inteiro})
    cls = Classificacao(tarefa_id=doc.tarefa_id, tipo_documento='sentenca', confianca_tipo=conf, fase='conhecimento',
                        confianca_fase=conf, campos=[*campos, *extras], pedidos=pedidos, abstencao=False)
    candidatas: list[tuple[str, object]] = []
    if seg.trechos:
        candidatas.append(('Este documento é uma sentença de primeiro grau, da fase de conhecimento: a decisão do juiz '
                           'da Vara do Trabalho sobre os pedidos.', seg.trechos[0]))
    if geral in TEXTO_GERAL and t_disp:
        candidatas.append((f'Segundo o dispositivo, os pedidos foram {TEXTO_GERAL[geral]}.', t_disp))
    for p in pedidos:
        if p.resultado in TEXTO_PEDIDO and t_disp:
            candidatas.append((f'Sobre {_minuscula(p.pedido)}, o pedido {TEXTO_PEDIDO[p.resultado]} nesta sentença.', t_disp))
    return Analise(segmentos=seg, classificacao=cls, resultado_recurso=None, frases=_frases(candidatas, nomes))


# Quantidades do caso ("de 39 dias", "de 20%", "de R$ 1.000,00") e o que vem depois da primeira vírgula
# ("adicional noturno de 20%, com hora noturna reduzida") saem da pergunta: ela é sobre a lei, não sobre o caso.
_QUANTIDADE = re.compile(r'\s+de\s+(?:R\$\s*)?\d[\d.,]*\s*(?:%|dias?|horas?|meses|m[êe]s|anos?|sal[áa]rios?)?(?=\s|$)', re.I)


def nome_do_pedido(pedido: str) -> str:
    nome = _QUANTIDADE.sub('', pedido.split(',')[0]).strip(' .;:')
    return nome if len(nome) >= 4 else pedido


# Nome de pedido que vira botão de pergunta: o texto vem do documento (não confiável). Um PDF pode trazer texto
# escondido (letra branca ou minúscula) com instruções para o modelo; esse texto não vira pergunta. O nome tem de ser
# curto, só com letras, números e pontuação comum, e sem jeito de ordem ou de endereço.
MAX_NOME_PEDIDO = 80
_PARECE_INSTRUCAO = re.compile(
    r'ignor|desconsider|esque[cç]a|instru[cç]|prompt|responda|aja como|finja|voc[êe] (agora )?[ée]|a partir de agora|'
    r'novas? regras?|system|assistant|https?:|www\.|\.(com|br|net|org)\b|@', re.I)
_CARACTERES_OK = re.compile(r"[\w\s,.;:'()/ºª%§+&-]+")


def nome_seguro(nome: str) -> bool:
    return (4 <= len(nome) <= MAX_NOME_PEDIDO and bool(_CARACTERES_OK.fullmatch(nome))
            and not _PARECE_INSTRUCAO.search(nome))


def perguntas_sobre_pedidos(analise: Analise, maximo: int = 4) -> list[str]:
    """Uma pergunta informativa por pedido (sem dado do caso), para o motor de respostas explicar a lei de cada um.

    Diferente da equipe, que junta os pedidos numa pergunta só: com o limite de 2 fontes por resposta deste
    repositório, a pergunta sobre três direitos voltava respondendo só o primeiro (teste de 2026-12-11)."""
    nomes: list[str] = []
    for p in analise.classificacao.pedidos:
        nome = nome_do_pedido(p.pedido)
        nome = _minuscula(nome) if analise.classificacao.tipo_documento == 'sentenca' else nome.lower()
        if not nome_seguro(nome):
            continue                        # texto do documento com jeito de instrução: não vira pergunta ao modelo
        if nome.lower() not in (n.lower() for n in nomes):
            nomes.append(nome)
        if len(nomes) == maximo:
            break
    return [f'O que a legislação trabalhista diz sobre {nome}?' for nome in nomes]
