"""Extração por regras sobre o documento segmentado (baseline; o classificador do MLflow entra no lugar quando vencer).

- Tipo de documento e fase pelo cabeçalho (mesmos rótulos do `treino/classificador_tipo.py`, mais `sentenca`).
- Resultado geral e por pedido, lido no dispositivo ("julgo PARCIALMENTE PROCEDENTES", "condenar … ao pagamento de").
- Artigos, súmulas e OJs citados, sempre com a norma (só "art. 73" sem a lei não entra).
- Mascaramento: os dados de `src.integracao.guardrails.mascarar` (processo, CPF, CNPJ, PIS, CTPS, RG, CEP, endereço,
  e-mail e telefone) e o nome depois de rótulos de parte ("RECLAMANTE:", "Assinado eletronicamente por:"), que
  depois é trocado no documento inteiro. Nome solto no meio do texto, sem rótulo, não é pego.
"""
from __future__ import annotations

import re
import unicodedata

from .contratos import Campo, Classificacao, ResultadoPedido, Segmentos
from src.integracao.guardrails import mascarar

# (rótulo, padrão no cabeçalho sem acento). A ordem importa: embargos e agravos citam o recurso de origem.
TIPOS = [
    ("embargos_declaracao", r"embargos de declaracao|embargos declaratorios"),
    ("agravo_instrumento", r"agravo de instrumento"),
    ("agravo_peticao", r"agravo de peticao"),
    ("recurso_ordinario", r"recurso ordinario|\bacordao\b|\bturma\b"),
    ("sentenca", r"\bsentenca\b|vara do trabalho|termo de audiencia"),
]
FASE = {"sentenca": "conhecimento", "recurso_ordinario": "conhecimento", "agravo_peticao": "execucao"}
CABECALHO = 1200  # caracteres do início onde o tipo costuma estar

ROTULOS_PARTE = (r"reclamantes?|reclamad[oa]s?|autor(?:a|es)?|r[ée]us?|recorrentes?|recorrid[oa]s?|embargantes?|"
                 r"embargad[oa]s?|agravantes?|agravad[oa]s?|advogad[oa]s?|relator(?:a)?|"
                 r"ju[ií]za?(?: do trabalho)?(?: substitut[oa])?|desembargador(?:a)?|perit[oa]|testemunhas?|preposto|"
                 r"assinado eletronicamente por|magistrad[oa]|empregador(?:a)?")
# O leitor junta as linhas do bloco: "RECLAMANTE: FULANO RECLAMADO: EMPRESA" — o nome termina no próximo rótulo.
NOME_APOS_ROTULO = re.compile(rf"(?im)\b({ROTULOS_PARTE})\s*:\s*([^\n:;,]{{2,120}}?)"
                              rf"(?=\s*(?:\n|;|,|\(|$|-\s|\bjuntado\b|\bcpf\b|\bcnpj\b|\boab\b|\badvogad|\bid\b|"
                              rf"(?:{ROTULOS_PARTE})\s*:))")

PARTES = {"relatorio": "relatório", "fundamentacao": "fundamentação", "dispositivo": "dispositivo", "outro": "texto"}


def _sem_acento(texto: str) -> str:
    t = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in t if not unicodedata.combining(c))


def nomes_rotulados(texto: str) -> list[str]:
    """Nomes que aparecem depois de um rótulo de parte; o documento inteiro é mascarado com eles."""
    nomes = {m.group(2).strip() for m in NOME_APOS_ROTULO.finditer(texto)}
    return sorted((n for n in nomes if len(n) >= 5 and not n.startswith("[")), key=len, reverse=True)


def mascarar_documento(texto: str, nomes: list[str] = ()) -> tuple[str, list[str]]:
    texto, achados = mascarar(texto)
    texto2 = NOME_APOS_ROTULO.sub(lambda m: f"{m.group(1)}: [NOME]", texto)
    for nome in nomes:
        texto2 = re.sub(r"(?<!\w)" + r"\s+".join(map(re.escape, nome.split())) + r"(?!\w)", "[NOME]", texto2, flags=re.I)
    if texto2 != texto:
        achados = [*achados, "nome"]
    return texto2, achados


# --- tipo, fase e resultado ------------------------------------------------------------------------------------

def tipo_documento(texto: str) -> tuple[str | None, float]:
    inicio = _sem_acento(texto[:CABECALHO]).lower()
    for rotulo, padrao in TIPOS:
        if re.search(padrao, inicio):
            return rotulo, 0.9
    corpo = _sem_acento(texto).lower()
    for rotulo, padrao in TIPOS:
        if re.search(padrao, corpo):
            return rotulo, 0.6
    return None, 0.0


RESULTADO = [("parcialmente_procedente", r"\bparcialmente procedentes?\b|\bprocedentes? em parte\b"),
             ("improcedente", r"\bimprocedentes?\b"),
             ("procedente", r"\bprocedentes?\b")]
PROVIMENTO = [("parcialmente provido",
               r"\b(dar|dou|deu|dado)(-lhe)? (parcial provimento|provimento parcial)|parcialmente provido"),
              ("não provido", r"\bneg(ar|o|ou|ado)(-lhe)? (provimento|seguimento)|\bdesprovido|nao provido"),
              ("provido", r"\b(dar|dou|deu|dado)(-lhe)? provimento\b|\bprovido\b")]
CONDENAR = re.compile(r"conden\w+ (?:a |as |o |os )?(?:reclamad\w+|re\b|empresa|executad\w+)?[^.;:]*?"
                      r"(?:ao |a )?(?:pagamento|pagar)(?: d[aeo]s?)?\s*:?\s*(?P<itens>.+?)(?=\.\s+[A-ZÁÉÍÓÚ]|\.?$)", re.I)
IMPROCEDENTE_PEDIDO = re.compile(r"(?:improcedentes? (?:o |os )?pedidos? de|indefir\w+ (?:o |os )?pedidos? de|"
                                 r"rejeit\w+ (?:o |os )?pedidos? de|julg\w+ improcedentes? (?:o |os )?pedidos? de)"
                                 r"\s+(?P<itens>[^.;]+)", re.I)
VALOR = re.compile(r"R\$\s*\d{1,3}(?:\.\d{3})*(?:,\d{2})?")


def _itens(texto: str) -> list[str]:
    partes = re.split(r";|\s[a-z]\)\s|\s\d+\)\s|,? e (?=[a-z])", " " + texto)
    saida = []
    for p in partes:
        p = re.sub(r"^\s*[a-z]\)\s*|^\s*d[aeo]s?\s+", "", p).strip(" ,:;")
        p = re.split(r",? (?:nos termos|conforme|observad|a ser|a serem|com reflexos|tudo|acrescid)", p)[0].strip(" ,")
        if 3 <= len(p) <= 120:
            saida.append(p)
    return saida[:12]


def resultados(segmentos: Segmentos) -> tuple[str | None, list[ResultadoPedido], list[Campo]]:
    """Resultado geral, resultado por pedido e campos (valor da condenação, resultado do recurso) do dispositivo."""
    dispositivo = [t for t in segmentos.trechos if t.parte == "dispositivo"] or segmentos.trechos[-3:]
    if dispositivo:  # o dispositivo continua na página seguinte em outro bloco: a lista de condenações não pode partir
        # e as quebras de linha do PDF viram espaço ("ao pagamento\nde: a) ...")
        dispositivo = [dispositivo[0].model_copy(update=dict(texto=" ".join(" ".join(t.texto for t in dispositivo).split())))]
    geral, pedidos, campos = None, [], []
    for t in dispositivo:
        base = _sem_acento(t.texto).lower()
        if geral is None:
            geral = next((r for r, p in RESULTADO if re.search(p, base)), None)
        if not any(c.nome == "resultado_recurso" for c in campos):
            prov = next((r for r, p in PROVIMENTO if re.search(p, base)), None)
            if prov:
                campos.append(Campo(nome="resultado_recurso", valor=prov, confianca=0.7, trecho_id=t.id))
        for m in CONDENAR.finditer(t.texto):
            pedidos += [ResultadoPedido(pedido=i, resultado="procedente", confianca=0.6, trecho_id=t.id)
                        for i in _itens(m.group("itens"))]
        for m in IMPROCEDENTE_PEDIDO.finditer(t.texto):
            pedidos += [ResultadoPedido(pedido=i, resultado="improcedente", confianca=0.6, trecho_id=t.id)
                        for i in _itens(m.group("itens"))]
        if not any(c.nome == "valor_condenacao" for c in campos):
            v = re.search(r"valor (?:da condenacao|arbitrado|provisorio)[^.]{0,60}?(R\$\s*[\d.,]+)", base, re.I)
            if v:
                campos.append(Campo(nome="valor_condenacao", valor=VALOR.search(t.texto[v.start():]).group(0)
                                    if VALOR.search(t.texto[v.start():]) else None, confianca=0.7, trecho_id=t.id))
    vistos, unicos = set(), []
    for p in pedidos:
        if p.pedido.lower() not in vistos:
            vistos.add(p.pedido.lower())
            unicos.append(p)
    return geral, unicos, campos


def classificar(segmentos: Segmentos) -> Classificacao:
    texto = "\n".join(t.texto for t in segmentos.trechos)
    tipo, conf = tipo_documento(texto)
    geral, pedidos, campos = resultados(segmentos)
    if geral:
        campos.insert(0, Campo(nome="resultado_geral", valor=geral, confianca=0.7,
                               trecho_id=next((t.id for t in segmentos.trechos if t.parte == "dispositivo"), None)))
    fase = FASE.get(tipo) if tipo else None
    return Classificacao(tarefa_id=segmentos.tarefa_id, tipo_documento=tipo, confianca_tipo=conf, fase=fase,
                         confianca_fase=conf if fase else 0.0, campos=campos, pedidos=pedidos,
                         abstencao=tipo is None)


# --- artigos citados --------------------------------------------------------------------------------------------

NORMA = (r"(?P<norma>da CLT|da Consolida[çc][ãa]o das Leis do Trabalho|da (?:Constitui[çc][ãa]o(?: Federal)?|CF(?:/88)?|CRFB)|"
         r"do CPC|do C[óo]digo de Processo Civil|do C[óo]digo Civil|do CC|do ADCT|da Lei (?:n[º°o.]?\s*)?[\d.]+(?:/\d+)?)")
ARTIGOS = re.compile(r"\barts?\.?\s*|\bartigos?\s+", re.I)
LISTA = re.compile(r"(?P<lista>\d+(?:-[A-Z])?[º°o]?(?:\s*,\s*(?:§\s*\d+[º°o]?|[IVX]+|caput|inciso [IVX]+))*"
                   r"(?:\s*(?:,|e)\s*\d+(?:-[A-Z])?[º°o]?)*)(?P<meio>[^.;\n]{0,50}?)\s*" + NORMA, re.I)
SUMULA = re.compile(r"\b(?P<tipo>S[úu]mula(?: Vinculante)?|OJ|Orienta[çc][ãa]o Jurisprudencial)\s*(?:n[º°o.]?\s*)?(?P<num>\d+)"
                    r"(?:[^.;\n]{0,25}?(?P<orgao>TST|STF|STJ|SDI-?\d|SBDI-?\d|TRT))?", re.I)


def _norma(texto: str) -> str:
    t = _sem_acento(texto).lower()
    if "clt" in t or "consolidacao" in t:
        return "CLT"
    if "constituicao" in t or "cf" in t or "crfb" in t:
        return "CF"
    if "adct" in t:
        return "ADCT"
    if "processo civil" in t or "cpc" in t:
        return "CPC"
    if "codigo civil" in t or re.search(r"\bcc\b", t):
        return "Código Civil"
    m = re.search(r"lei (?:n[o.]?\s*)?([\d.]+(?:/\d+)?)", t)
    return f"Lei {m.group(1)}" if m else texto


def artigos_citados(texto: str) -> list[str]:
    saida: list[str] = []
    for m in ARTIGOS.finditer(texto):
        lm = LISTA.match(texto, m.end())
        if not lm:
            continue
        norma = _norma(lm.group("norma"))
        lista = re.sub(r"§\s*\d+[º°o]?|\binciso [IVX]+", "", lm.group("lista"))
        for num in re.findall(r"\b(\d+(?:-[A-Z])?)(?=[º°o]?\b)", lista):
            if int(re.match(r"\d+", num).group(0)) > 0:
                item = f"art. {num.upper()} {'do' if norma in ('ADCT', 'CPC', 'Código Civil') else 'da'} {norma}"
                if item not in saida:
                    saida.append(item)
    for m in SUMULA.finditer(texto):
        tipo = "OJ" if m.group("tipo").upper().startswith(("OJ", "ORIENT")) else (
            "Súmula Vinculante" if "vinculante" in m.group("tipo").lower() else "Súmula")
        orgao = (m.group("orgao") or ("TST" if tipo != "Súmula Vinculante" else "STF")).upper()
        item = f"{tipo} {m.group('num')} do {'TST' if orgao.startswith(('SDI', 'SBDI')) else orgao}"
        if item not in saida:
            saida.append(item)
    return saida
