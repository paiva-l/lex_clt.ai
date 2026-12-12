// Calculadora trabalhista (src/integracao/web/calculadora.html): as regras da rescisão, conferidas com contas feitas à mão,
// e a tela (formulário, erros e resultado). Nada é enviado ao servidor.
import { describe, expect, it } from 'vitest';
import { abrirPagina, esperar } from './pagina.js';

const calc = () => abrirPagina('calculadora.html').window.calcularRescisao;
const verba = (r, id) => r.verbas.find(v => v.id === id)?.valor;
const desconto = (r, id) => r.descontos.find(v => v.id === id)?.valor;

describe('regras da rescisão', () => {
  it('sem justa causa, aviso indenizado: aviso proporcional, projeção no 13º e nas férias, multa de 40%', () => {
    // 3 anos completos → 39 dias de aviso; contrato projetado até 23/01/2027
    const r = calc()({ motivo: 'sem_justa_causa', admissao: '2023-03-10', saida: '2026-12-15', salario: 3000,
                       aviso: 'indenizado', vencidas: 0, fgts: 8000 });
    expect(r.diasAviso).toBe(39);
    expect(verba(r, 'saldo')).toBe(1500);                 // 15 dias
    expect(verba(r, 'aviso')).toBe(3900);
    expect(r.avos13).toBe(13);                             // 12/12 de 2026 + 1/12 de jan/2027 (23 dias)
    expect(verba(r, 'decimo')).toBe(3250);
    expect(r.avosFerias).toBe(10);                         // de 10/03/2026 a 23/01/2027: 10 meses e 14 dias
    expect(verba(r, 'ferias')).toBe(2500);
    expect(verba(r, 'terco')).toBe(833.33);
    expect(desconto(r, 'inss')).toBe(112.5);               // 7,5% de 1.500
    expect(desconto(r, 'inss13')).toBe(278.6);             // progressivo sobre 3.250
    expect(r.bruto).toBe(11983.33);
    expect(r.liquido).toBe(11592.23);
    expect(r.fgts.deposito).toBe(692);                     // 8% de saldo + aviso + 13º
    expect(r.fgts.multa).toBe(3476.8);                     // 40% de 8.692
    expect(r.fgts.saque).toBe(1);
  });

  it('justa causa: só saldo de salário e férias vencidas com 1/3', () => {
    const r = calc()({ motivo: 'justa_causa', admissao: '2024-01-01', saida: '2026-06-10', salario: 2000, vencidas: 1 });
    expect(r.verbas.map(v => v.id)).toEqual(['saldo', 'vencidas0', 'terco_vencidas0']);
    expect(verba(r, 'saldo')).toBe(666.67);
    expect(r.bruto).toBe(3333.34);
    expect(desconto(r, 'inss')).toBe(50);
    expect(r.liquido).toBe(3283.34);
    expect(r.fgts.multa).toBe(0);
    expect(r.fgts.sacavel).toBe(0);
  });

  it('pedido de demissão sem cumprir o aviso: desconta 30 dias, sem multa nem saque do FGTS', () => {
    const r = calc()({ motivo: 'pedido', admissao: '2025-02-01', saida: '2026-05-31', salario: 3000, aviso: 'nao_cumprido', fgts: '' });
    expect(verba(r, 'saldo')).toBe(3000);                  // mês inteiro
    expect(verba(r, 'aviso')).toBeUndefined();
    expect(r.avos13).toBe(5);
    expect(r.avosFerias).toBe(4);
    expect(desconto(r, 'aviso')).toBe(3000);
    expect(desconto(r, 'inss')).toBe(248.6);
    expect(desconto(r, 'inss13')).toBe(93.75);
    expect(r.liquido).toBe(2240.98);
    expect(r.fgts.percentual).toBe(0);
    expect(r.fgts.estimado).toBe(true);
  });

  it('acordo (art. 484-A): metade do aviso, multa de 20% e saque de 80%', () => {
    const r = calc()({ motivo: 'acordo', admissao: '2020-01-15', saida: '2026-03-14', salario: 4000, aviso: 'indenizado', fgts: 20000 });
    expect(r.diasAviso).toBe(48);
    expect(verba(r, 'aviso')).toBe(3200);
    expect(r.avos13).toBe(4);                              // projetado até 01/05: maio só com 1 dia
    expect(r.avosFerias).toBe(4);                          // 3 meses e 17 dias
    expect(r.fgts.deposito).toBe(512);
    expect(r.fgts.multa).toBe(4102.4);
    expect(r.fgts.sacavel).toBe(20512);
  });

  it('aviso limitado a 90 dias, férias vencidas em dobro e aviso de salário abaixo do mínimo', () => {
    const r = calc()({ motivo: 'sem_justa_causa', admissao: '2000-01-01', saida: '2026-01-31', salario: 1500,
                       aviso: 'trabalhado', vencidas: 2, dobro: true });
    expect(r.diasAviso).toBe(90);
    expect(verba(r, 'aviso')).toBeUndefined();             // aviso trabalhado: pago como salário
    expect(verba(r, 'vencidas0')).toBe(3000);              // em dobro
    expect(verba(r, 'vencidas1')).toBe(1500);
    expect(r.notas.join(' ')).toContain('abaixo do mínimo');
  });

  it('recusa datas trocadas e salário vazio', () => {
    expect(() => calc()({ motivo: 'pedido', admissao: '2026-05-01', saida: '2026-04-01', salario: 2000 })).toThrow('antes da admissão');
    expect(() => calc()({ motivo: 'pedido', admissao: '2026-01-01', saida: '2026-04-01', salario: 0 })).toThrow('salário');
  });
});

describe('tela da calculadora', () => {
  function preencher(document, valores) {
    for (const [id, v] of Object.entries(valores)) document.getElementById(id).value = v;
  }

  it('calcula com valores em reais no formato brasileiro, mostra o total e não chama o servidor', async () => {
    const { window, document, chamadas } = abrirPagina('calculadora.html');
    preencher(document, { admissao: '2023-03-10', saida: '2026-12-15', salario: '3.000,00', fgts: '8.000' });
    document.getElementById('calc').dispatchEvent(new window.Event('submit', { cancelable: true }));
    await esperar(() => !document.getElementById('resultado').hidden);
    expect(document.getElementById('liquido').textContent.replace(/\s/g, ' ')).toBe('R$ 11.592,23');
    expect(document.getElementById('listaVerbas').textContent).toContain('Aviso prévio indenizado');
    expect(document.getElementById('listaFgts').textContent).toContain('Multa de 40%');
    expect(document.getElementById('listaFgts').textContent.replace(/\s/g, ' ')).toContain('R$ 8.000,00');   // "8.000" é oito mil
    expect(chamadas).toEqual([]);                          // a conta é feita só no navegador
  });

  it('a justa causa esconde o aviso prévio; mudar um campo depois do cálculo recalcula na hora', async () => {
    const { window, document } = abrirPagina('calculadora.html');
    preencher(document, { admissao: '2024-01-01', saida: '2026-06-10', salario: '2000' });
    document.getElementById('calc').dispatchEvent(new window.Event('submit', { cancelable: true }));
    const antes = document.getElementById('liquido').textContent;
    const justa = document.querySelector('input[value=justa_causa]');
    justa.checked = true;
    justa.dispatchEvent(new window.Event('change', { bubbles: true }));
    expect(document.getElementById('secaoAviso').hidden).toBe(true);
    expect(document.getElementById('explicaMotivo').textContent).toContain('justa causa');
    expect(document.getElementById('liquido').textContent).not.toBe(antes);
    expect(document.getElementById('listaVerbas').textContent).not.toContain('13º');
  });

  it('erros claros: campo marcado, foco nele e mensagem', () => {
    const { window, document } = abrirPagina('calculadora.html');
    preencher(document, { admissao: '2024-01-01', saida: '2026-06-10', salario: 'dois mil' });
    document.getElementById('calc').dispatchEvent(new window.Event('submit', { cancelable: true }));
    const salario = document.getElementById('salario');
    expect(salario.getAttribute('aria-invalid')).toBe('true');
    expect(document.activeElement).toBe(salario);
    expect(document.getElementById('erro').textContent).toContain('números');
    expect(document.getElementById('resultado').hidden).toBe(true);
  });
});

describe('botão da calculadora na página principal', () => {
  it('fica ao lado do anexo e abre a calculadora em outra aba (a conversa não se perde)', () => {
    const { document } = abrirPagina('index.html');
    const botao = document.getElementById('calcBtn');
    expect(botao.getAttribute('href')).toBe('/calculadora');
    expect(botao.getAttribute('target')).toBe('_blank');
    expect(botao.textContent).toContain('Calculadora trabalhista');
    expect(botao.previousElementSibling.id).toBe('attachBtn');
  });
});
