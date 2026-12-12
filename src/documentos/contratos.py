"""Contratos da leitura de documentos (adaptados de `contratos/` do repositório da equipe, femathrl0/Lexai).

Só os que a leitura usa: documento lido (páginas e blocos com posição), segmentos (relatório, fundamentação,
dispositivo), classificação (tipo, fase, campos e resultado por pedido) e a frase sobre o documento com o trecho de
onde saiu. Campos extras são proibidos, como na equipe, para que mudanças sejam explícitas.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Contrato(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True)


class Posicao(Contrato):
    """Página e caixa do trecho no documento original."""

    pagina: int = Field(ge=1)
    x0: float
    y0: float
    x1: float
    y1: float


class Bloco(Contrato):
    id: str
    texto: str
    posicao: Posicao


class Pagina(Contrato):
    numero: int = Field(ge=1)
    blocos: list[Bloco]
    origem: Literal['nativo', 'ocr'] = 'nativo'
    confianca_ocr: float | None = Field(default=None, ge=0, le=1, description='média das linhas; None no texto nativo')


class DocumentoLido(Contrato):
    tarefa_id: str
    modalidade: Literal['pdf', 'imagem'] = 'pdf'
    origem: Literal['nativo', 'ocr', 'misto'] = Field(description='misto = PDF com páginas nativas e escaneadas')
    qualidade_leitura: float = Field(ge=0, le=1)
    motivo_baixa_qualidade: str | None = None
    paginas: list[Pagina]


Parte = Literal['relatorio', 'fundamentacao', 'dispositivo', 'outro']


class Trecho(Contrato):
    id: str
    parte: Parte
    texto: str
    posicoes: list[Posicao]


class Segmentos(Contrato):
    tarefa_id: str
    metodo: Literal['regras', 'modelo']
    trechos: list[Trecho]


Resultado = Literal['procedente', 'improcedente', 'parcialmente_procedente', 'nao_identificado']


class Campo(Contrato):
    nome: str = Field(description='ex.: numero_processo, classe, relator, valor_condenacao')
    valor: str | None = Field(description="None = 'não identificado'; nunca adivinhado")
    confianca: float = Field(ge=0, le=1)
    trecho_id: str | None = None


class ResultadoPedido(Contrato):
    pedido: str
    resultado: Resultado
    confianca: float = Field(ge=0, le=1)
    trecho_id: str | None = None


class Classificacao(Contrato):
    tarefa_id: str
    tipo_documento: str | None
    confianca_tipo: float = Field(ge=0, le=1)
    fase: str | None
    confianca_fase: float = Field(ge=0, le=1)
    campos: list[Campo] = Field(default_factory=list)
    pedidos: list[ResultadoPedido] = Field(default_factory=list)
    abstencao: bool = Field(default=False, description='sem certeza do tipo: não adivinha')


class Frase(Contrato):
    """Fato lido no documento, com o trecho literal (já mascarado) de onde saiu."""

    ordem: int
    texto: str
    trecho_id: str
    trecho_texto: str
    fonte: str
