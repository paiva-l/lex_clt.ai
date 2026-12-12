// Testes da página principal (src/integracao/web/index.html): leitura da resposta em streaming, aviso fixo e as regras
// da consulta processual e o envio de documento. O servidor é simulado; o JavaScript testado é o da própria página.
import { describe, expect, it } from 'vitest';
import { abrirPagina, corpoEmPedacos, enviar, enviarArquivo, esperar, respostaJson, sse } from './pagina.js';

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

describe('documento enviado (PDF ou foto)', () => {
  const LIDO = {
    status: 'ok', mensagem: null, segundos: 1.2, avisos: ['A foto estava torta; endireitei antes de ler.'],
    documento: { modalidade: 'imagem', origem: 'ocr', paginas: 1, qualidade: 0.99, tipo: 'sentenca', nome_tipo: 'sentença' },
    frases: [{ texto: 'Sobre horas extras, o pedido não foi reconhecido nesta sentença.', fonte: 'seu documento — dispositivo',
               trecho: 'Julgo improcedente o pedido de horas extras. JUIZ DO TRABALHO: [NOME] <b>x</b>' }],
    perguntas: ['O que a legislação trabalhista diz sobre horas extras?',
                'O que a legislação trabalhista diz sobre adicional noturno?'],
  };

  // A API põe na fila (202 com a tarefa) e a página acompanha em /api/documento/{tarefa}.
  const naFila = () => respostaJson({ tarefa: 't1', status: 'na_fila' }, 202);

  async function aberta(rotas, saude = { versao: 'teste', consulta_processual: true, documentos: true }) {
    const p = abrirPagina('index.html', { '/saude': () => respostaJson(saude), ...rotas });
    await esperar(() => p.document.getElementById('versao').textContent.includes('teste'));
    return p;
  }

  it('manda o arquivo no corpo e mostra cada frase com o trecho, sem interpretar HTML', async () => {
    let enviado;
    const { window, document } = await aberta({ '/api/documento': opcoes => { enviado = opcoes; return naFila(); },
                                                '/api/documento/t1': () => respostaJson(LIDO) });
    const arquivo = enviarArquivo(window, 'foto.jpg', 'image/jpeg');
    await esperar(() => document.querySelector('.doc-frases li'));
    expect(enviado.body).toBe(arquivo);
    expect(enviado.headers['Content-Type']).toBe('image/jpeg');
    const li = document.querySelector('.doc-frases li');
    expect(li.textContent).toContain('o pedido não foi reconhecido');
    expect(li.querySelector('blockquote').textContent).toContain('[NOME] <b>x</b>');
    expect(li.querySelector('blockquote b')).toBeNull();
    expect(document.body.textContent).toContain('A foto estava torta');
  });

  it('oferece um botão por pedido, e o botão faz a pergunta geral', async () => {
    let perguntado;
    const { window, document } = await aberta({
      '/api/documento': naFila, '/api/documento/t1': () => respostaJson(LIDO),
      '/api/perguntar': opcoes => { perguntado = JSON.parse(opcoes.body).pergunta;
                                    return { ok: true, status: 200, body: corpoEmPedacos([sse({ tipo: 'final', texto: 'ok', fontes: [], segundos: 1 })]) }; },
    });
    enviarArquivo(window, 'sentenca.pdf', 'application/pdf');
    const botoes = await esperar(() => { const b = document.querySelectorAll('.opcoes .chip'); return b.length === 2 && b; });
    expect([...botoes].map(b => b.textContent)).toEqual(['Horas extras', 'Adicional noturno']);
    botoes[0].click();
    await esperar(() => perguntado);
    expect(perguntado).toBe('O que a legislação trabalhista diz sobre horas extras?');
  });

  it('foto ruim mostra o motivo e não oferece botões', async () => {
    const ruim = { ...LIDO, status: 'nova_foto', mensagem: 'Não consegui ler bem o documento: a foto está desfocada.',
                   frases: [], perguntas: [] };
    const { window, document } = await aberta({ '/api/documento': naFila, '/api/documento/t1': () => respostaJson(ruim) });
    enviarArquivo(window, 'foto.jpg', 'image/jpeg');
    await esperar(() => document.body.textContent.includes('a foto está desfocada'));
    expect(document.querySelector('.opcoes .chip')).toBeNull();
  });

  it('espera na fila e enquanto lê, e mostra o resultado quando sai', async () => {
    const estados = [{ status: 'na_fila', posicao: 2 }, { status: 'lendo' }, LIDO];
    const vistos = [];
    const { window, document } = await aberta({
      '/api/documento': naFila,
      '/api/documento/t1': () => respostaJson(estados.shift()),
    });
    enviarArquivo(window, 'foto.jpg', 'image/jpeg');
    const etapa = () => document.querySelector('.msg.bot .etapa')?.textContent ?? '';
    await esperar(() => { vistos.push(etapa()); return document.querySelector('.doc-frases li'); }, 5000);
    expect(vistos.some(t => t.includes('Na fila (2º)'))).toBe(true);
    expect(vistos.some(t => t.startsWith('Lendo o documento'))).toBe(true);
  });

  it('arquivo recusado pelo worker (página grande demais) aparece como erro', async () => {
    const recusado = { status: 'recusado', codigo: 413, mensagem: 'A página 1 do PDF é grande demais (mais de 60 cm).' };
    const { window, document } = await aberta({ '/api/documento': naFila, '/api/documento/t1': () => respostaJson(recusado) });
    enviarArquivo(window, 'enorme.pdf', 'application/pdf');
    await esperar(() => document.querySelector('.caixa.erro'));
    expect(document.querySelector('.caixa.erro').textContent).toContain('grande demais');
    expect(document.querySelector('.opcoes .chip')).toBeNull();
  });

  it('recusa do servidor (formato) aparece como erro', async () => {
    const { window, document } = await aberta({
      '/api/documento': () => respostaJson({ detail: 'Envie um PDF ou uma foto (JPG, PNG, WEBP ou TIFF).' }, 415),
    });
    enviarArquivo(window, 'planilha.xlsx', 'application/vnd.ms-excel');
    await esperar(() => document.querySelector('.caixa.erro'));
    expect(document.querySelector('.caixa.erro').textContent).toContain('Envie um PDF ou uma foto');
  });

  it('com a leitura desligada no servidor, avisa e não envia', async () => {
    const { window, document, chamadas } = await aberta({}, { versao: 'teste', consulta_processual: true, documentos: false });
    enviarArquivo(window, 'sentenca.pdf', 'application/pdf');
    await esperar(() => ultimaMensagem(document).includes('não está disponível'));
    expect(chamadas).not.toContain('/api/documento');
  });

  it('arquivo acima de 10 MB não é enviado', async () => {
    const { window, document, chamadas } = await aberta({});
    enviarArquivo(window, 'grande.pdf', 'application/pdf', new Uint8Array(10 * 1024 * 1024 + 1));
    await esperar(() => ultimaMensagem(document).includes('10 MB'));
    expect(chamadas).not.toContain('/api/documento');
  });
});

describe('balão de avaliação da resposta', () => {
  const FINAL = { tipo: 'final', texto: 'Até dez dias [Fonte 1].', status: 'aprovada', segundos: 3, fontes: [] };

  function abrirComAvaliacao(final) {
    const votos = [];
    const p = abrirPagina('index.html', {
      '/api/perguntar': () => ({ ok: true, status: 200, body: corpoEmPedacos([sse(final)]) }),
      '/api/avaliacao': opcoes => { votos.push(JSON.parse(opcoes.body)); return respostaJson({ ok: true }); },
    });
    enviar(p.window, PERGUNTA);
    return { ...p, votos };
  }
  const botoes = doc => [...doc.querySelectorAll('.avaliacao .voto')];
  const clicar = (doc, texto) => botoes(doc).find(b => b.textContent.includes(texto)).click();

  it('aparece depois da resposta, manda o voto e some', async () => {
    const { document, votos } = abrirComAvaliacao({ ...FINAL, avaliacao: 'c1' });
    await esperar(() => document.querySelector('.avaliacao.visivel'));
    expect(document.querySelector('.avaliacao p').textContent).toBe('Esta resposta ajudou?');
    clicar(document, 'Sim');
    await esperar(() => votos.length === 1);
    expect(votos[0]).toEqual({ resposta: 'c1', voto: 'sim', motivo: null });
    expect(document.querySelector('.avaliacao p').textContent).toBe('Obrigado pela avaliação!');
    await esperar(() => !document.querySelector('.avaliacao'), 3000);
  });

  it('no "não", pergunta o motivo da lista fechada', async () => {
    const { document, votos } = abrirComAvaliacao({ ...FINAL, avaliacao: 'c2' });
    await esperar(() => document.querySelector('.avaliacao'));
    clicar(document, 'Não');
    expect(botoes(document).map(b => b.textContent)).toEqual(
      ['Ficou confusa', 'Ficou incompleta', 'Parece errada', 'Não respondeu', 'Pular']);
    clicar(document, 'Parece errada');
    await esperar(() => votos.length === 1);
    expect(votos[0]).toEqual({ resposta: 'c2', voto: 'nao', motivo: 'errada' });
  });

  it('fechar no × some sem mandar voto', async () => {
    const { document, votos } = abrirComAvaliacao({ ...FINAL, avaliacao: 'c3' });
    await esperar(() => document.querySelector('.avaliacao'));
    document.querySelector('.avaliacao .fechar').click();
    await esperar(() => !document.querySelector('.avaliacao'), 1000);
    expect(votos).toEqual([]);
  });

  it('sem código no evento final (resposta de risco imediato), não aparece', async () => {
    const { document } = abrirComAvaliacao(FINAL);
    await esperar(() => bolha(document)?.querySelector('.etapa')?.textContent.startsWith('Resposta concluída'));
    expect(document.querySelector('.avaliacao')).toBeNull();
  });
});
