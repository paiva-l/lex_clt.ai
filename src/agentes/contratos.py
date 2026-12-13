"""Contratos tipados entre os agentes (adaptados de `contratos/` do repositório da equipe).

Diferenças em relação à equipe: as bases são as deste repositório (`legislacao`, `jurisprudencia`, `precedentes`),
os precedentes incluem temas de recurso repetitivo, e não há documento do usuário (este serviço só responde perguntas
sobre a lei). Os agentes só conversam pelo `EstadoTarefa` e cada passo vira uma `Mensagem` no `Rastro`.
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

NomeAgente = Literal['orquestrador', 'triagem', 'pesquisa', 'analise', 'comunicacao', 'validacao']
Acao = Literal['responder', 'orientar_sem_aconselhar', 'fora_escopo', 'consulta_individual', 'institucional',
               'outra_jurisdicao', 'risco_imediato', 'glossario']
Persona = Literal['leigo', 'advogado']
Base = Literal['legislacao', 'jurisprudencia', 'precedentes']
TipoFonte = Literal['lei', 'sumula', 'oj', 'tema', 'ementa']


class Contrato(BaseModel):
    """Campos extras são proibidos: mudança de contrato aparece na revisão do código."""

    model_config = ConfigDict(extra='forbid', frozen=True)


class Versoes(Contrato):
    modelos: dict[str, str] = Field(default_factory=dict)
    prompt: str | None = None
    prompt_sha256: str | None = None
    motor: str = 'agentes'


class TrechoEvidencia(Contrato):
    id: str = Field(description='base:unidade, ex.: legislacao:clt-art-477')
    base: Base
    tipo_fonte: TipoFonte
    texto: str
    fonte: str = Field(description='rótulo para o público, ex.: Art. 477 da CLT')
    nota_reranker: float


class Evidencias(Contrato):
    tarefa_id: str
    consulta: str
    trechos: list[TrechoEvidencia]
    sem_fonte_segura: bool = False


class FraseGerada(Contrato):
    ordem: int = Field(ge=0)
    texto: str
    trecho_id: str | None = Field(description='id do trecho que sustenta a frase')


class Explicacao(Contrato):
    tarefa_id: str
    prompt_id: str
    modelo_llm: str
    frases: list[FraseGerada]


class FraseAprovada(Contrato):
    ordem: int = Field(ge=0)
    texto: str
    trecho_id: str
    fonte: str


class RespostaVerificada(Contrato):
    tarefa_id: str
    frases: list[FraseAprovada]
    avisos: list[str] = Field(default_factory=list)
    versoes: Versoes = Field(default_factory=Versoes)


class DecisaoTriagem(Contrato):
    acao: Acao
    pergunta_sanitizada: str
    sinais: list[str] = Field(default_factory=list)
    motivo: str = ''
    resposta_fixa: str | None = Field(default=None, description='recusa com encaminhamento; não chama a LLM')
    casos_sensiveis: list[str] = Field(default_factory=list, description='casos graves (casos_sensiveis._GRAVES)')
    encaminhamento: str | None = Field(default=None, description='canais oficiais, acrescentados ao fim da resposta')

    @property
    def segue_para_busca(self) -> bool:
        return self.acao in ('responder', 'orientar_sem_aconselhar')


class Mensagem(BaseModel):
    model_config = ConfigDict(extra='forbid')

    ordem: int = Field(ge=0)
    de: NomeAgente
    para: NomeAgente
    tipo: Literal['pedido', 'resultado', 'devolucao', 'aviso']
    resumo: str
    dados: dict[str, Any] = Field(default_factory=dict)
    motivo: str | None = None
    ms: float | None = None
    em: datetime = Field(default_factory=lambda: datetime.now(UTC))


class Rastro(BaseModel):
    model_config = ConfigDict(extra='forbid')

    mensagens: list[Mensagem] = Field(default_factory=list)

    def registrar(self, de: NomeAgente, para: NomeAgente, tipo: str, resumo: str, **kw: Any) -> Mensagem:
        m = Mensagem(ordem=len(self.mensagens), de=de, para=para, tipo=tipo, resumo=resumo, **kw)
        self.mensagens.append(m)
        return m


class EstadoTarefa(BaseModel):
    """Estado explícito que o Orquestrador passa de agente em agente."""

    model_config = ConfigDict(extra='forbid')

    tarefa_id: str
    pergunta: str
    persona: Persona = 'leigo'
    consulta: str | None = None
    triagem: DecisaoTriagem | None = None
    evidencias: Evidencias | None = None
    explicacao: Explicacao | None = None
    resposta: RespostaVerificada | None = None
    frases_para_refazer: dict[int, str] = Field(default_factory=dict, description='ordem da frase -> motivo')
    novas_buscas: int = 0
    reescritas: int = 0
    rastro: Rastro = Field(default_factory=Rastro)

    def para_registro(self) -> dict[str, Any]:
        """Estado pronto para gravar, sem a pergunta crua (pode ter CPF, nome ou número de processo)."""
        return self.model_dump(mode='json', exclude={'pergunta'})
