"""Prazo para comunicar um incidente de segurança à ANPD e aos titulares (docs/incidente_seguranca.md).

Resolução CD/ANPD nº 15/2024, art. 6º: 3 dias úteis contados do conhecimento, pelo controlador, de que o incidente
afetou dados pessoais. O dia do conhecimento não conta; o prazo termina no fim do 3º dia útil.

Dias não úteis aqui: sábados, domingos e feriados nacionais (Lei 662/1949, Lei 6.802/1980, Lei 14.759/2023 e a
Sexta-feira Santa). Carnaval e Corpus Christi são ponto facultativo e CONTAM como dia útil: o prazo calculado fica
igual ou menor que o oficial, nunca maior. Feriados locais também não são descontados, pelo mesmo motivo.

  python scripts/prazo_incidente.py                    # conhecimento agora
  python scripts/prazo_incidente.py 2026-12-24T18:30   # conhecimento numa data e hora
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta

FIXOS = {(1, 1): 'Confraternização Universal', (4, 21): 'Tiradentes', (5, 1): 'Dia do Trabalho',
         (9, 7): 'Independência', (10, 12): 'Nossa Senhora Aparecida', (11, 2): 'Finados',
         (11, 15): 'Proclamação da República', (11, 20): 'Dia Nacional de Zumbi e da Consciência Negra',
         (12, 25): 'Natal'}


def pascoa(ano: int) -> date:
    """Domingo de Páscoa (algoritmo de Meeus/Jones/Butcher, calendário gregoriano)."""
    a, b, c = ano % 19, ano // 100, ano % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = (h + l - 7 * m + 114) % 31 + 1
    return date(ano, mes, dia)


def feriado(d: date) -> str | None:
    if (d.month, d.day) in FIXOS:
        return FIXOS[(d.month, d.day)]
    if d == pascoa(d.year) - timedelta(days=2):
        return 'Sexta-feira Santa'
    return None


def dia_util(d: date) -> bool:
    return d.weekday() < 5 and feriado(d) is None


def prazo(conhecimento: datetime, dias_uteis: int = 3) -> date:
    """Último dia para comunicar: o `dias_uteis`-ésimo dia útil depois do dia do conhecimento."""
    d, contados = conhecimento.date(), 0
    while contados < dias_uteis:
        d += timedelta(days=1)
        if dia_util(d):
            contados += 1
    return d


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('conhecimento', nargs='?', help='data e hora do conhecimento (AAAA-MM-DD[THH:MM]); padrão: agora')
    args = ap.parse_args()
    quando = datetime.fromisoformat(args.conhecimento) if args.conhecimento else datetime.now()
    fim = prazo(quando)
    print(f'Conhecimento: {quando:%d/%m/%Y %H:%M}')
    print(f'Comunicar à ANPD e aos titulares até: {fim:%d/%m/%Y} (fim do dia), 3 dias úteis '
          '(Resolução CD/ANPD nº 15/2024, art. 6º)')
    pulados = [(quando.date() + timedelta(days=n)) for n in range(1, (fim - quando.date()).days)]
    for d in pulados:
        if feriado(d):
            print(f'  {d:%d/%m} não conta: {feriado(d)}')
    print('Comunicação à ANPD: formulário de comunicação de incidente no site da ANPD (gov.br/anpd).')


if __name__ == '__main__':
    main()
