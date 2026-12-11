"""Prazo de guarda dos registros JSONL do serviço (2026-12-11).

Os registros (técnico, consulta processual e abuso) guardam só hashes e códigos, mas mesmo assim não ficam para
sempre: linhas com `data` (AAAA-MM-DD) mais antiga que `dias` são apagadas. A poda roda quando o serviço sobe e na
primeira gravação de cada dia (`Registrador`). Linhas sem `data` (gravadas antes de 2026-12-11 na consulta
processual) ficam até serem apagadas à mão.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import date, timedelta
from pathlib import Path

RETENCAO_PADRAO = 90


def podar(caminho, dias: int, hoje: date | None = None) -> int:
    """Apaga as linhas com `data` anterior a hoje − `dias`. Devolve quantas saíram."""
    caminho = Path(caminho)
    if dias <= 0 or not caminho.exists():
        return 0
    limite = ((hoje or date.today()) - timedelta(days=dias)).isoformat()
    linhas = caminho.read_text(encoding='utf-8').splitlines()
    ficam = []
    for linha in linhas:
        try:
            data = json.loads(linha).get('data')
        except (ValueError, AttributeError):
            data = None
        if not (isinstance(data, str) and data[:10] < limite):
            ficam.append(linha)
    saem = len(linhas) - len(ficam)
    if saem:
        temporario = caminho.with_suffix(caminho.suffix + '.tmp')
        temporario.write_text(''.join(f'{l}\n' for l in ficam), encoding='utf-8')
        os.replace(temporario, caminho)
    return saem


class Registrador:
    """Grava uma linha JSON por chamada, com `data` de hoje se faltar, e poda o arquivo uma vez por dia."""

    def __init__(self, caminho, dias: int = RETENCAO_PADRAO, hoje=date.today):
        self.caminho, self.dias, self.hoje = Path(caminho), dias, hoje
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        self.trava = threading.Lock()
        self._podado_em = None

    def __call__(self, reg: dict):
        dia = self.hoje()
        reg = {'data': dia.isoformat(), **reg} if 'data' not in reg else reg
        with self.trava:
            if self._podado_em != dia:
                podar(self.caminho, self.dias, dia)
                self._podado_em = dia
            with self.caminho.open('a', encoding='utf-8') as f:
                f.write(json.dumps(reg, ensure_ascii=False) + '\n')
