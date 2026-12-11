"""Agente de Validação: último portão. Confere cada frase contra o trecho citado e libera só o que passa.

Três camadas, nesta ordem:
1. Regras dos agentes da equipe (`worker/evidencia/agentes/validacao.py`): frase sem trecho, ordem à pessoa
   ("você deve", "recorra"), promessa de resultado, número com unidade que não está no trecho e pouca sobreposição
   de palavras com o trecho (limiar 0,2, calibrado pela equipe). Mais duas regras deste repositório:
   - atribuição: a frase só pode nomear o tribunal e o precedente da própria fonte citada (súmula, OJ e tema são
     do TST; uma decisão do TRT-17 não vira "o TST"; súmula mencionada dentro de uma decisão não é citada como fonte);
   - prazo de decisão: frase apoiada numa decisão não pode trazer prazo, valor ou percentual quando há lei ou
     súmula entre as evidências, porque a decisão aplica a lei da época do caso (ex.: regra do art. 477 de antes
     da Reforma de 2017).
   - alternativa inventada: a frase liga duas partes com "ou" onde a passagem do trecho que fala delas não tem
     "ou" (ex.: o § 8º do art. 477 manda pagar a multa de 160 BTN "bem como" a multa de um salário, e não uma ou
     outra).
2. O validador v3 deste repositório (`guardrails.verificar_saida`, o mesmo da v3.6), frase a frase, com a frase
   marcada com a sua [Fonte N]: norma ou artigo fora das fontes, dispositivo inexistente, precedente cancelado
   sem aviso etc. Bloqueiam os códigos de BLOQUEANTES_V3.
3. No máximo 2 fontes diferentes na resposta (decisão de 23/11/2026): as mais usadas ficam; as frases das outras
   voltam à Análise e, na segunda vez, saem.

O NLI (`src/integracao/nli.py`) fica desligado por padrão: na calibração da v3.6 ele barraria 85 de 96 respostas
aprovadas. Pode ser passado em `nli`, como no serviço (LEXIA_NLI); só bloqueia com `nli_bloqueia=True`.
Frases reprovadas voltam à Análise uma vez; sem nenhuma frase com fonte, a Pesquisa faz uma nova busca (1×).
"""
from __future__ import annotations

import re
from collections.abc import Callable

from src.agentes.analise import PROMPT_SHA256
from src.agentes.base import Agente, Saida
from src.agentes.contratos import EstadoTarefa, FraseAprovada, RespostaVerificada, Versoes
from src.integracao import guardrails as g
from src.integracao.complementar import fontes_validador
from src.integracao.geracao import fonte_para_prompt

MAX_FONTES = 2
AVISO_CASO_CONCRETO = ('Sua pergunta descreve um caso concreto: procure um advogado, a Defensoria Pública ou o '
                       'sindicato da categoria para avaliar a sua situação.')
AVISO_SEM_FONTE = ('Não encontrei fonte jurídica segura para responder. Explico só o que está nas fontes, e aqui '
                   'elas não bastaram.')

# --- regras dos agentes da equipe ---------------------------------------------------------------------------------
CONSELHO = g._rx(r'\bvoce (deve|precisa|tem que|deveria)\b', r'\brecorra\b', r'\bprocesse\b',
                 r'\bentre com (uma )?(acao|processo|reclamacao)\b', r'\bexija\b', r'\bnao assine\b',
                 r'\baceite o acordo\b', r'\bvale a pena (processar|entrar)\b')
LIMIAR_LEXICAL = 0.2


def _tokens(s: str) -> set[str]:
    return {t for t in re.findall(r'[a-z0-9]+', g._sem_acento(s)) if len(t) > 3}


def sobreposicao(frase: str, trecho: str) -> float:
    """Fração das palavras de conteúdo (mais de 3 letras) da frase que aparecem no trecho."""
    f = _tokens(frase)
    return len(f & _tokens(trecho)) / len(f) if f else 0.0


_UNIDADES = r'(%|por cento|minutos?|horas?|dias?|semanas?|meses|m[eê]s|anos?|segundos?|sal[aá]rios?(?:-m[ií]nimos?)?|vezes)'
_EXTENSO = {'um': 1, 'uma': 1, 'dois': 2, 'duas': 2, 'tres': 3, 'quatro': 4, 'cinco': 5, 'seis': 6, 'sete': 7,
            'oito': 8, 'nove': 9, 'dez': 10, 'onze': 11, 'doze': 12, 'treze': 13, 'quatorze': 14, 'catorze': 14,
            'quinze': 15, 'dezesseis': 16, 'dezessete': 17, 'dezoito': 18, 'dezenove': 19, 'vinte': 20, 'trinta': 30,
            'quarenta': 40, 'cinquenta': 50, 'sessenta': 60, 'setenta': 70, 'oitenta': 80, 'noventa': 90, 'cem': 100,
            'cento': 100, 'duzentos': 200, 'trezentos': 300,
            # ordinais ("até o décimo dia", "décimo quinto dia")
            'primeiro': 1, 'terceiro': 3, 'quarto': 4, 'quinto': 5, 'sexto': 6, 'setimo': 7, 'oitavo': 8, 'nono': 9,
            'decimo': 10, 'vigesimo': 20, 'trigesimo': 30}
_PALAVRA_NUM = '(?:' + '|'.join(sorted(_EXTENSO, key=len, reverse=True)) + ')'
_EXTENSO_RX = re.compile(rf'\b{_PALAVRA_NUM}(?:\s+(?:e\s+)?{_PALAVRA_NUM})*\b')
_NUM_FRASE = re.compile(rf'(\d+(?:[.,]\d+)?|{_EXTENSO_RX.pattern})\s*(?:\(\w+\)\s*)?{_UNIDADES}', re.IGNORECASE)


def _valor(token: str) -> float:
    token = token.strip()
    if token[0].isdigit():
        return float(token.replace('.', '').replace(',', '.') if token.count('.') and ',' in token
                     else token.replace(',', '.'))
    return float(sum(_EXTENSO[p] for p in re.split(r'\s+(?:e\s+)?', token)))


def _numeros_do_trecho(texto: str) -> set[float]:
    t = g._sem_acento(texto)
    nums = {_valor(n) for n in re.findall(r'\d+(?:,\d+)?', t)}
    return nums | {_valor(m.group(0)) for m in _EXTENSO_RX.finditer(t)}


def numeros_ausentes(frase: str, trecho: str) -> list[str]:
    """Números com unidade da frase ("5 dias", "40%", "dez dias") que não aparecem no trecho."""
    presentes = _numeros_do_trecho(trecho)
    return [m.group(0) for m in _NUM_FRASE.finditer(g._sem_acento(frase)) if _valor(m.group(1)) not in presentes]


def motivo_por_regra(texto: str, trecho_texto: str | None, limiar_lexical: float = LIMIAR_LEXICAL) -> str | None:
    base = g._sem_acento(texto)
    if trecho_texto is None:
        return 'frase sem trecho de apoio'
    if CONSELHO.search(base):
        return 'dá ordem à pessoa sobre o caso (aconselhamento)'
    if g.PROMESSA.search(base):
        return 'promete resultado'
    if ausentes := numeros_ausentes(texto, trecho_texto):
        return f"número ou prazo que não está no trecho: {', '.join(ausentes)}"
    if limiar_lexical and (lex := sobreposicao(texto, trecho_texto)) < limiar_lexical:
        return f'a frase usa pouco do texto do trecho (sobreposição {lex:.2f} < {limiar_lexical:.2f})'
    return None


# --- atribuição e prazo tirado de decisão (regras deste repositório) ----------------------------------------------
_TRIBUNAL = re.compile(r'\b(tst|stf|stj)\b|\btrt\s*-?\s*(?:da\s+)?(\d{1,2})(?!\d)'
                       r'|tribunal regional do trabalho da (\d{1,2})(?!\d)|(tribunal superior do trabalho)'
                       r'|(supremo tribunal federal)|(superior tribunal de justica)')
_PRECEDENTE = re.compile(r'\b(sumula|orientacao jurisprudencial|oj|tema)s?\s*(?:n[o\u00ba\u00b0.]*\s*)?(\d+)')
_SIGLA = {'tribunal superior do trabalho': 'TST', 'supremo tribunal federal': 'STF',
          'superior tribunal de justica': 'STJ'}
_TIPO_PREC = {'sumula': 'sumula', 'orientacao jurisprudencial': 'oj', 'oj': 'oj', 'tema': 'tema'}
NORMAS = {'lei', 'sumula', 'oj', 'tema'}


def tribunais(texto: str) -> set[str]:
    """Tribunais nomeados no texto, normalizados: 'TST', 'STF', 'STJ', 'TRT-17'."""
    achados = set()
    for m in _TRIBUNAL.finditer(g._sem_acento(texto or '')):
        sigla, trt1, trt2, *extenso = m.groups()
        if sigla:
            achados.add(sigla.upper())
        elif trt1 or trt2:
            achados.add(f'TRT-{int(trt1 or trt2)}')
        else:
            achados.add(_SIGLA[next(e for e in extenso if e)])
    return achados


def precedentes(texto: str) -> set[tuple[str, int]]:
    """Súmulas, OJs e temas nomeados no texto: {('sumula', 60), ('oj', 394)}."""
    return {(_TIPO_PREC[m.group(1)], int(m.group(2))) for m in _PRECEDENTE.finditer(g._sem_acento(texto or ''))}


def motivo_atribuicao(texto: str, tipo_fonte: str, rotulo: str, tribunal: str | None = None) -> str | None:
    """A frase só pode nomear o tribunal e o precedente da fonte que ela cita."""
    if tipo_fonte == 'ementa':
        permitidos = tribunais(tribunal or rotulo)
    elif tipo_fonte in ('sumula', 'oj', 'tema'):
        permitidos = {'TST'}
    else:
        permitidos = set()
    alheios = sorted(tribunais(texto) - permitidos)
    if alheios and (permitidos or tipo_fonte != 'ementa'):  # decisão sem tribunal conhecido: não dá para conferir
        return f"atribui a {', '.join(alheios)}, mas a fonte citada é {rotulo}: nomeie só o tribunal da fonte"
    proprios = precedentes(rotulo) if tipo_fonte in ('sumula', 'oj', 'tema') else set()
    if alheios_p := sorted(precedentes(texto) - proprios):
        nomes = ', '.join(f'{"súmula" if t == "sumula" else t.upper() if t == "oj" else t} {n}' for t, n in alheios_p)
        return (f'cita {nomes}, mas a fonte citada é {rotulo}: não cite precedente que não é a própria fonte '
                f'(se ele só aparece dentro de uma decisão, atribua a frase à decisão)')
    return None


def motivo_prazo_de_decisao(texto: str, tipo_fonte: str, tem_norma: bool) -> str | None:
    """Prazo, valor ou percentual apoiado numa decisão, quando a lei ou a súmula está nas evidências."""
    if tipo_fonte != 'ementa' or not tem_norma:
        return None
    numeros = [m.group(0) for m in _NUM_FRASE.finditer(g._sem_acento(texto))]
    if numeros:
        return (f"prazo, valor ou percentual tirado de decisão ({', '.join(numeros)}): a decisão aplica a lei da "
                f'época do caso, que pode ter mudado; tire o número do trecho da lei ou da súmula, ou omita-o')
    return None


_OU = re.compile(r'\bou\b(?!\s+seja\b)')
_PASSAGENS = re.compile(r'(?<!\bart)(?<!\bn)\.\s|;|:|\n')
JANELA_OU = 3  # palavras de conteúdo de cada lado do "ou"


def motivo_alternativa(texto: str, trecho_texto: str) -> str | None:
    """Reprova "A ou B" quando a passagem do trecho que fala de A e de B não traz "ou".

    Para cada "ou" da frase, pega as 3 palavras de conteúdo antes e as 3 depois e procura as passagens do trecho
    (separadas por ponto, ponto e vírgula, dois-pontos ou quebra de linha) que têm pelo menos uma de cada lado; fica
    a que tem mais dessas palavras. Se ela não tem "ou", a frase transformou em alternativa o que o trecho soma. Sem passagem com
    os dois lados, não dá para conferir e a frase passa."""
    frase = g._sem_acento(texto)
    passagens = [p for p in _PASSAGENS.split(g._sem_acento(trecho_texto)) if p.strip()]
    for m in _OU.finditer(frase):
        antes = [w for w in re.findall(r'[a-z0-9]+', frase[:m.start()]) if len(w) > 3][-JANELA_OU:]
        depois = [w for w in re.findall(r'[a-z0-9]+', frase[m.end():]) if len(w) > 3][:JANELA_OU]
        if not antes or not depois:
            continue
        pontos = {i: len(set(antes) & _tokens(p)) + len(set(depois) & _tokens(p))
                  for i, p in enumerate(passagens) if (set(antes) & _tokens(p)) and (set(depois) & _tokens(p))}
        juntas = [passagens[i] for i, n in pontos.items() if n == max(pontos.values())] if pontos else []
        if juntas and not any(_OU.search(p) for p in juntas):
            return ('a frase usa "ou" (uma coisa ou outra), mas o trecho não traz essa alternativa: mantenha a '
                    'ligação do trecho (ex.: "e", "bem como", "além de")')
    return None


def com_fonte(texto: str, numero: int) -> str:
    """'O prazo é de 10 dias.' → 'O prazo é de 10 dias [Fonte 1].'"""
    texto = texto.rstrip()
    fim = texto[-1] if texto and texto[-1] in '.!?' else '.'
    return f"{texto.rstrip('.!?').rstrip()} [Fonte {numero}]{fim}"


class AgenteValidacao(Agente):
    nome = 'validacao'
    responsabilidade = ('Validation Agent: último portão. Confere cada frase contra o trecho citado (regras dos '
                        'agentes e validador v3, NLI opcional); devolve frases reprovadas para reescrita (1×), pede '
                        'nova busca se faltar fonte (1×) e, no fim, remove o que segue reprovado e emite avisos.')

    def __init__(self, unidade_de: Callable[[str], dict], nli=None, nli_bloqueia: bool = False,
                 limiar_lexical: float = LIMIAR_LEXICAL, versoes_extra: dict | None = None):
        self.unidade_de, self.nli, self.nli_bloqueia = unidade_de, nli, nli_bloqueia
        self.limiar_lexical, self.versoes_extra = limiar_lexical, versoes_extra or {}
        self.bloqueantes = g.BLOQUEANTES_V3 | (g.BLOQUEANTES_NLI if nli_bloqueia else set())

    def _validador_v3(self, texto: str, numero: int, fontes_val: list[dict]) -> str | None:
        saida = g.verificar_saida(com_fonte(texto, numero), fontes_val, versao='v3', nli=self.nli,
                                  nli_bloqueia=self.nli_bloqueia)
        bloqueios = [a for a in saida.alertas if a['codigo'] in self.bloqueantes]
        if bloqueios:
            return 'validador v3: ' + '; '.join(f"{a['codigo']} ({a['detalhe']})" for a in bloqueios)[:300]
        return None

    def _limitar_fontes(self, aprovadas: list[FraseAprovada]) -> tuple[list[FraseAprovada], dict[int, str]]:
        usos: dict[str, list[int]] = {}
        for f in aprovadas:
            usos.setdefault(f.trecho_id, []).append(f.ordem)
        if len(usos) <= MAX_FONTES:
            return aprovadas, {}
        ficam = sorted(usos, key=lambda t: (-len(usos[t]), min(usos[t])))[:MAX_FONTES]
        nomes = ' ou '.join(next(f.fonte for f in aprovadas if f.trecho_id == t) for t in ficam)
        motivo = f'a resposta cita no máximo {MAX_FONTES} fontes diferentes: use {nomes}, ou omita a frase'
        return [f for f in aprovadas if f.trecho_id in ficam], {f.ordem: motivo for f in aprovadas if f.trecho_id not in ficam}

    def executar(self, estado: EstadoTarefa) -> Saida:
        trechos = estado.evidencias.trechos
        por_id = {t.id: t for t in trechos}
        numero = {t.id: i for i, t in enumerate(trechos, 1)}
        prompts = {t.id: fonte_para_prompt(self.unidade_de(t.id)) for t in trechos}
        fontes_val = fontes_validador(list(prompts.values()))
        tem_norma = any(t.tipo_fonte in NORMAS for t in trechos)
        aprovadas, reprovadas, julgamento = [], {}, []
        for f in estado.explicacao.frases:
            trecho = por_id.get(f.trecho_id) if f.trecho_id else None
            motivo = motivo_por_regra(f.texto, trecho.texto if trecho else None, self.limiar_lexical)
            if motivo is None:
                motivo = (motivo_atribuicao(f.texto, trecho.tipo_fonte, trecho.fonte, prompts[trecho.id].get('tribunal'))
                          or motivo_prazo_de_decisao(f.texto, trecho.tipo_fonte, tem_norma)
                          or motivo_alternativa(f.texto, trecho.texto))
            if motivo is None:
                motivo = self._validador_v3(f.texto, numero[trecho.id], fontes_val)
            julgamento.append(dict(ordem=f.ordem, aprovada=motivo is None, motivo=motivo, trecho=f.trecho_id))
            if motivo is None:
                texto, _ = g.mascarar(f.texto)
                aprovadas.append(FraseAprovada(ordem=f.ordem, texto=texto, trecho_id=trecho.id, fonte=trecho.fonte))
            else:
                reprovadas[f.ordem] = motivo
        aprovadas, excedentes = self._limitar_fontes(aprovadas)
        reprovadas.update(excedentes)
        dados = dict(julgamento=julgamento, excedentes=sorted(excedentes), nli=self.nli is not None)

        if reprovadas and estado.reescritas < 1:
            estado.reescritas += 1
            estado.frases_para_refazer = reprovadas
            return Saida(f'{len(aprovadas)} aprovadas, {len(reprovadas)} reprovadas → devolve à Análise para reescrever '
                         f'as frases {sorted(reprovadas)}', dados, tipo='devolucao', devolver_para='analise')
        sem_fonte = estado.evidencias.sem_fonte_segura or all('sem trecho' in m for m in reprovadas.values())
        if not aprovadas and sem_fonte and estado.novas_buscas < 1:
            estado.novas_buscas += 1
            estado.frases_para_refazer = {}
            return Saida('nenhuma frase com fonte → pede à Pesquisa uma nova busca com consulta reformulada', dados,
                         tipo='devolucao', devolver_para='pesquisa')

        avisos = []
        if reprovadas and aprovadas:
            avisos.append(f'{len(reprovadas)} frase(s) foram removidas porque não puderam ser confirmadas nas fontes.')
        if not aprovadas:
            avisos.append(AVISO_SEM_FONTE)
        if estado.triagem.acao == 'orientar_sem_aconselhar':
            avisos.append(AVISO_CASO_CONCRETO)
        avisos.append(g.AVISO_LEGAL)
        modelos = {k: v for k, v in dict(llm=estado.explicacao.modelo_llm, **self.versoes_extra).items() if v}
        estado.resposta = RespostaVerificada(
            tarefa_id=estado.tarefa_id, frases=aprovadas, avisos=avisos,
            versoes=Versoes(modelos=modelos, prompt=estado.explicacao.prompt_id, prompt_sha256=PROMPT_SHA256[:12]))
        return Saida(f'liberou {len(aprovadas)} frases' + (f', removeu {len(reprovadas)}' if reprovadas else ''), dados)
