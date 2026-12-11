"""Agente de Comunicação: adapta cada frase ao público (leigo ou advogado) sem mudar o conteúdo nem o trecho.

Adaptado de `worker/evidencia/agentes/comunicacao.py` da equipe (prompt `comunicacao/v2` e glossário revisado pela
Curadoria em 04/12/2026). Se a LLM perder ou esvaziar uma frase, ela volta à versão da Análise.

Prompt `comunicacao_v3`: explica o termo só na primeira frase em que aparece e não troca "adicional" por "bônus".
Como as frases são reescritas uma a uma, a LLM ainda pode repetir a explicação; `explicar_uma_vez` tira os
parênteses repetidos depois da primeira vez.
"""
from __future__ import annotations

import re
from hashlib import sha256
from pathlib import Path

from pydantic import BaseModel

from src.agentes.base import Agente, Saida
from src.agentes.contratos import EstadoTarefa, Explicacao, FraseGerada

PROMPT_ID = 'agentes/comunicacao_v3'
PROMPT = (Path(__file__).resolve().parents[2] / 'prompts' / f'{PROMPT_ID}.md').read_text(encoding='utf-8')
PROMPT_SHA256 = sha256(PROMPT.encode()).hexdigest()

# Glossário do manual + termos frequentes nas respostas. Revisado pela Curadoria em 04/12/2026 (#95).
GLOSSARIO = {
    "dispositivo": "parte final da decisão, onde o juiz diz o que foi decidido",
    "fundamentação": "parte em que o juiz explica as razões da decisão",
    "procedente": "pedido aceito pelo juiz",
    "improcedente": "pedido recusado pelo juiz",
    "parcialmente procedente": ("pedido aceito só em parte; quando a sentença diz 'julgo parcialmente procedentes os "
                                "pedidos', quer dizer que alguns pedidos foram aceitos e outros negados"),
    "súmula": ("resumo do entendimento firmado por um tribunal (na área trabalhista, em geral o TST) sobre um tema; "
               "orienta os juízes, mas não é lei"),
    "verbas rescisórias": "valores pagos ao trabalhador quando o contrato termina",
    "aviso prévio": "comunicação antecipada do fim do contrato, ou o pagamento que a substitui",
    "rescisão": "fim do contrato de trabalho",
    "justa causa": ("falta grave do trabalhador, prevista em lei (art. 482 da CLT), que permite à empresa encerrar o "
                    "contrato sem pagar algumas verbas, como aviso prévio, 13º e férias proporcionais e a multa do FGTS"),
    "FGTS": "Fundo de Garantia do Tempo de Serviço, depósito mensal feito pelo empregador",
    "CTPS": "Carteira de Trabalho e Previdência Social",
    "prescrição": "perda do prazo para cobrar um direito na Justiça",
    "reclamante": "quem entrou com a ação (em geral, o trabalhador)",
    "reclamada": "quem é processado (em geral, o empregador)",
    "estabilidade": "período em que o trabalhador não pode ser dispensado sem justa causa",
    "insalubridade": ("trabalho exposto a agentes nocivos à saúde acima dos limites fixados pelo Ministério do "
                      "Trabalho; pode dar direito a adicional"),
}


class FraseCom(BaseModel):
    ordem: int
    texto: str


class ComunicacaoLLM(BaseModel):
    frases: list[FraseCom]


def _silabas(palavra: str) -> int:
    return max(1, len(re.findall(r"[aeiouáéíóúâêôãõàü]+", palavra.lower())))


def flesch_pt(texto: str) -> float:
    """Índice de Flesch adaptado ao português (Martins et al., 1996). Maior = mais fácil (75+ = fácil)."""
    frases = max(1, len(re.findall(r"[.!?]+", texto)) or 1)
    palavras = re.findall(r"[A-Za-zÀ-ÿ]+", texto)
    if not palavras:
        return 0.0
    return round(248.835 - 1.015 * len(palavras) / frases - 84.6 * sum(map(_silabas, palavras)) / len(palavras), 1)


def explicar_uma_vez(textos: list[str], termos) -> tuple[list[str], list[str]]:
    """Deixa a explicação entre parênteses só na primeira ocorrência de cada termo do glossário, na ordem das
    frases. Devolve os textos e os termos cuja explicação repetida foi tirada."""
    textos, repetidos = list(textos), []
    for termo in sorted(termos, key=len, reverse=True):
        rx = re.compile(rf'\b({re.escape(termo)})\s*\([^()]*\)', re.IGNORECASE)
        visto = False
        for i, texto in enumerate(textos):
            def trocar(m):
                nonlocal visto
                if visto:
                    repetidos.append(termo)
                    return m.group(1)
                visto = True
                return m.group(0)
            textos[i] = rx.sub(trocar, texto)
    return textos, sorted(set(repetidos))


class AgenteComunicacao(Agente):
    nome = "comunicacao"
    responsabilidade = ("Communication Agent: adapta cada frase ao público (leigo ou advogado), explica termos com o "
                        "glossário e mede a legibilidade, sem mudar o conteúdo nem o trecho citado.")

    def __init__(self, llm):
        self.llm = llm

    def executar(self, estado: EstadoTarefa) -> Saida:
        originais = estado.explicacao.frases
        texto = " ".join(f.texto for f in originais)
        termos = {k: v for k, v in GLOSSARIO.items() if k.lower() in texto.lower()}
        usuario = (f"PÚBLICO: {estado.persona}\nGLOSSÁRIO: {termos or 'nenhum termo'}\n\nFRASES:\n" +
                   "\n".join(f"{f.ordem}. {f.texto}" for f in originais))
        r = self.llm.gerar(PROMPT, usuario, ComunicacaoLLM)
        novas = {f.ordem: f.texto.strip() for f in r.frases if f.texto.strip()}
        # Contrato com a Validação: mesmas frases, mesma ordem, mesmo trecho. Frase perdida volta à versão original.
        mantidas = [o.ordem for o in originais if o.ordem not in novas]
        textos, repetidos = explicar_uma_vez([novas.get(o.ordem, o.texto) for o in originais], GLOSSARIO)
        frases = [FraseGerada(ordem=o.ordem, texto=tx, trecho_id=o.trecho_id) for o, tx in zip(originais, textos)]
        antes, depois = flesch_pt(texto), flesch_pt(" ".join(f.texto for f in frases))
        estado.explicacao = Explicacao(tarefa_id=estado.tarefa_id, prompt_id=estado.explicacao.prompt_id,
                                       modelo_llm=estado.explicacao.modelo_llm, frases=frases)
        return Saida(f"adaptou {len(frases) - len(mantidas)} frases para '{estado.persona}' "
                     f"(legibilidade {antes} → {depois})" + (f"; manteve originais {mantidas}" if mantidas else ""),
                     dict(prompt=PROMPT_ID, legibilidade_antes=antes, legibilidade_depois=depois,
                          termos_glossario=list(termos), explicacao_repetida_tirada=repetidos,
                          llm=dict(getattr(self.llm, "uso", {}))))
