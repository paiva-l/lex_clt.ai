// Testes da página principal (src/integracao/web/index.html): leitura da resposta em streaming, aviso fixo e as regras
// da consulta processual. O servidor é simulado; o JavaScript testado é o da própria página.
import { describe, expect, it } from 'vitest';
import { abrirPagina, corpoEmPedacos, enviar, esperar, respostaJson, sse } from './pagina.js';

const PERGUNTA = 'Qual o prazo para pagar a rescisão?';
const CNJ = '0000123-45.2023.5.10.0001';
const CNJ_2 = '0000999-11.2024.5.10.0002';

function perguntarCom(pedacos) {
  const p = abrirPagina('index.html', {
    '/api/perguntar': () => ({ ok: true, status: 200, body: corpoEmPedacos(pedacos) }),
  });
  enviar(p.window, PERGUNTA);
  return p;
}

const bolha = doc => doc.querySelector('.msg.bot');
const ultimaMensagem = doc => [...doc.querySelectorAll('.msg.bot')].at(-1)?.textContent ?? '';

describe('aviso fixo (RNF06)', () => {
  it.each(['index.html', 'classico.html'])('%s diz que não substitui advogado', arquivo => {
    const { document } = abrirPagina(arquivo);
    expect(document.body.textContent).toMatch(/não substitu\w*\s+(a análise de\s+)?um advogado/i);
  });
});

describe('resposta em streaming', () => {
  it('junta os pedaços de texto e marca as fontes', async () => {
    const { document } = perguntarCom([
      sse({ tipo: 'etapa', mensagem: 'Buscando fontes…' }),
      sse({ tipo: 'texto', delta: 'A empresa tem até **dez dias** ' }),
      sse({ tipo: 'texto', delta: 'para pagar [Fonte 1].' }),
    ]);
    const texto = await esperar(() => bolha(document)?.querySelector('.texto .cite'));
    expect(texto.textContent).toBe('[Fonte 1]');
    expect(bolha(document).querySelector('.texto strong').textContent).toBe('dez dias');
    expect(bolha(document).querySelector('.texto').textContent).toBe('A empresa tem até dez dias para pagar [Fonte 1].');
  });

  it('remonta um evento que chega partido em dois pedaços da rede', async () => {
    const ev = sse({ tipo: 'texto', delta: 'Texto inteiro.' });
    const { document } = perguntarCom([ev.slice(0, 15), ev.slice(15)]);
    await esperar(() => bolha(document)?.querySelector('.texto')?.textContent === 'Texto inteiro.');
  });

  it('não interpreta HTML vindo do modelo', async () => {
    const { document } = perguntarCom([sse({ tipo: 'texto', delta: '<img src=x onerror="alert(1)"> fim' })]);
    await esperar(() => bolha(document)?.querySelector('.texto')?.textContent.includes('fim'));
    expect(bolha(document).querySelector('.texto img')).toBeNull();
    expect(bolha(document).querySelector('.texto').textContent).toContain('<img');
  });

  it('"descartar" apaga o texto já mostrado e explica o motivo', async () => {
    const { document } = perguntarCom([
      sse({ tipo: 'texto', delta: 'Frase que o verificador barrou.' }),
      sse({ tipo: 'descartar', mensagem: 'A resposta não passou na verificação.' }),
    ]);
    const aviso = await esperar(() => bolha(document)?.querySelector('.caixa.aviso'));
    expect(aviso.textContent).toBe('A resposta não passou na verificação.');
    expect(bolha(document).querySelector('.texto').textContent).toBe('');
  });

  it('"final" troca o texto pelo definitivo e lista as fontes', async () => {
    const { document } = perguntarCom([
      sse({ tipo: 'texto', delta: 'rascunho' }),
      sse({
        tipo: 'final', texto: 'Até dez dias [Fonte 1].', status: 'ok', segundos: 12.4,
        fontes: [{ rotulo: 'CLT, Art. 477', tipo: 'legislacao' }],
      }),
    ]);
    const fontes = await esperar(() => bolha(document)?.querySelector('.fontes'));
    expect(fontes.textContent).toContain('CLT, Art. 477');
    expect(fontes.textContent).toContain('(lei)');
    expect(bolha(document).querySelector('.texto').textContent).toBe('Até dez dias [Fonte 1].');
    expect(bolha(document).querySelector('.etapa').textContent).toBe('Resposta concluída em 12 s.');
  });

  it('"erro" mostra a mensagem numa caixa de erro', async () => {
    const { document } = perguntarCom([sse({ tipo: 'erro', mensagem: 'O modelo não respondeu.' })]);
    const erro = await esperar(() => bolha(document)?.querySelector('.caixa.erro'));
    expect(erro.textContent).toBe('O modelo não respondeu.');
  });

  it('recusa do servidor (HTTP 4xx) mostra o motivo que ele deu', async () => {
    const { window, document } = abrirPagina('index.html', {
      '/api/perguntar': () => respostaJson({ detail: 'Pergunta fora do Direito do Trabalho.' }, 422),
    });
    enviar(window, PERGUNTA);
    const erro = await esperar(() => bolha(document)?.querySelector('.caixa.erro'));
    expect(erro.textContent).toBe('Pergunta fora do Direito do Trabalho.');
  });
});

describe('consulta processual: só com o número CNJ completo', () => {
  async function aberta(saude = { versao: 'teste', consulta_processual: true }) {
    const p = abrirPagina('index.html', {
      '/saude': () => respostaJson(saude),
      '/api/consultar_processo': () => respostaJson({}),
    });
    await esperar(() => p.document.getElementById('versao').textContent.includes('teste'));
    return p;
  }

  it('com dois números, pede um só e não consulta', async () => {
    const { window, document, chamadas } = await aberta();
    enviar(window, `${CNJ} e ${CNJ_2}`);
    await esperar(() => ultimaMensagem(document).includes('mais de um número'));
    expect(chamadas).not.toContain('/api/consultar_processo');
  });

  it('no modo processo, número incompleto pede os 20 dígitos e não consulta', async () => {
    const { window, document, chamadas } = await aberta();
    document.querySelector('.help-card[data-processo]').click();
    enviar(window, '0000123-45.2023');
    await esperar(() => ultimaMensagem(document).includes('20 dígitos'));
    expect(chamadas).not.toContain('/api/consultar_processo');
  });

  it('com a consulta indisponível, avisa e não consulta', async () => {
    const { window, document, chamadas } = await aberta({ versao: 'teste', consulta_processual: false });
    enviar(window, CNJ);
    await esperar(() => ultimaMensagem(document).includes('não está disponível'));
    expect(chamadas).not.toContain('/api/consultar_processo');
  });

  it('com um número completo, consulta o DataJud', async () => {
    const { window, chamadas } = await aberta();
    enviar(window, `Quero ver o processo ${CNJ}`);
    await esperar(() => chamadas.includes('/api/consultar_processo'));
  });
});
