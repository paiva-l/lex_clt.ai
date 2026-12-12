// Página /direitos (LGPD, art. 18): acesso, portabilidade, revogação e pedido do titular, e o rodapé que leva até ela.
import { describe, expect, it } from 'vitest';
import { abrirPagina, esperar, respostaJson } from './pagina.js';

const ID = 'ap_teste123';
const GUARDADA = { lexo_aprovacao: JSON.stringify({ id: ID, versao: 'termos-2026-12-12.politica-2026-12-12', finalidades: [] }) };
const APROVACAO = {
  id: ID, tipo: 'uso_pagina', versao: 'termos-2026-12-12.politica-2026-12-12',
  finalidades: ['responder_perguntas', 'consulta_processual'], termos_sha256: 'a', politica_sha256: 'b',
  criado_em: '2026-12-12T10:00:00+00:00', revogado_em: null, vigente: true,
  termos: '/termos/2026-12-12', politica: '/privacidade/2026-12-12',
};

describe('rodapé da página principal', () => {
  it('tem um espaço próprio com Termos, Política e Seus direitos', () => {
    const { document } = abrirPagina('index.html', { '/saude': () => respostaJson({ versao: 't' }) });
    const nav = document.querySelector('nav.rodape-lgpd');
    expect(nav).not.toBeNull();
    const links = [...nav.querySelectorAll('a')].map(a => a.getAttribute('href'));
    expect(links).toEqual(expect.arrayContaining(['/termos', '/privacidade', '/direitos']));
    const direitos = nav.querySelector('a[href="/direitos"]').textContent;
    for (const palavra of ['acesso', 'correção', 'eliminação', 'portabilidade', 'revogação']) expect(direitos).toContain(palavra);
  });
});

describe('página Seus direitos', () => {
  it('sem aprovação no navegador, explica e esconde a opção de incluir o código', async () => {
    const { document } = abrirPagina('direitos.html');
    await esperar(() => document.querySelector('#aprovacao .nota')?.textContent.includes('Não há aprovação'));
    expect(document.getElementById('rotuloIncluir').hidden).toBe(true);
  });

  it('mostra a aprovação, os textos aceitos e baixa os dados num arquivo', async () => {
    const { window, document } = abrirPagina('direitos.html', { [`/api/aprovacao/${ID}`]: () => respostaJson(APROVACAO) },
                                              { localStorage: GUARDADA });
    await esperar(() => document.getElementById('baixar'));
    const texto = document.getElementById('aprovacao').textContent;
    expect(texto).toContain(ID);
    expect(texto).toContain('valendo');
    expect(texto).toContain('consulta processual');
    const aceitas = [...document.querySelectorAll('#listaTextos li[data-aceita] a')].map(a => a.getAttribute('href'));
    expect(aceitas).toEqual(['/termos/2026-12-12', '/privacidade/2026-12-12']);
    expect(document.getElementById('rotuloIncluir').hidden).toBe(false);

    let arquivo = null;
    window.URL.createObjectURL = blob => { arquivo = blob; return 'blob:teste'; };
    window.HTMLAnchorElement.prototype.click = function () { this.dataset.clicado = this.download; };
    document.getElementById('baixar').click();
    const lido = await new Promise(ok => { const f = new window.FileReader(); f.onload = () => ok(f.result); f.readAsText(arquivo); });
    const json = JSON.parse(lido);
    expect(json.aprovacao.id).toBe(ID);
    expect(json.aprovacao.finalidades).toEqual(APROVACAO.finalidades);
  });

  it('revoga: DELETE no servidor, apaga o código do navegador e mostra a situação nova', async () => {
    let revogada = false;
    const { window, document } = abrirPagina('direitos.html', {
      [`/api/aprovacao/${ID}`]: opcoes => {
        if (opcoes?.method === 'DELETE') { revogada = true; return respostaJson({ ok: true }); }
        return respostaJson(revogada ? { ...APROVACAO, vigente: false, revogado_em: '2026-12-12T11:00:00+00:00' } : APROVACAO);
      },
    }, { localStorage: GUARDADA });
    await esperar(() => document.getElementById('revogar'));
    document.getElementById('revogar').click();
    await esperar(() => document.getElementById('aprovacao').textContent.includes('Aprovação revogada'));
    expect(revogada).toBe(true);
    expect(window.localStorage.getItem('lexo_aprovacao')).toBeNull();
    expect(document.getElementById('aprovacao').textContent).toContain('revogada');
    expect(document.getElementById('revogar')).toBeNull();
  });

  it('envia o pedido com o código da aprovação e mostra o protocolo e o prazo', async () => {
    let corpo = null;
    const { window, document } = abrirPagina('direitos.html', {
      [`/api/aprovacao/${ID}`]: () => respostaJson(APROVACAO),
      '/api/direitos': opcoes => {
        corpo = JSON.parse(opcoes.body);
        return respostaJson({ protocolo: 'LGPD-20261212-ABC123', tipo: corpo.tipo, data: '2026-12-12',
                              prazo_resposta: '2026-12-27', resposta_por_email: true });
      },
    }, { localStorage: GUARDADA });
    await esperar(() => !document.getElementById('rotuloIncluir').hidden);
    document.getElementById('tipo').value = 'eliminacao';
    document.getElementById('mensagem').value = 'Quero apagar meus dados.';
    document.getElementById('contato').value = 'pessoa@exemplo.com.br';
    expect(document.getElementById('consentimento').required).toBe(true);
    document.getElementById('consentimento').checked = true;
    document.getElementById('formPedido').dispatchEvent(new window.Event('submit', { cancelable: true }));
    await esperar(() => document.getElementById('resultadoPedido').textContent.includes('Protocolo'));
    expect(corpo).toEqual({ tipo: 'eliminacao', mensagem: 'Quero apagar meus dados.', contato: 'pessoa@exemplo.com.br',
                            aprovacao: ID, consentimento: true });
    const texto = document.getElementById('resultadoPedido').textContent;
    expect(texto).toContain('LGPD-20261212-ABC123');
    expect(texto).toContain('27/12/2026');
  });

  it('mostra o erro do servidor quando o envio falha', async () => {
    const { window, document } = abrirPagina('direitos.html', {
      '/api/direitos': () => respostaJson({ detail: 'O envio de pedidos está desligado agora.' }, 503),
    });
    document.getElementById('formPedido').dispatchEvent(new window.Event('submit', { cancelable: true }));
    await esperar(() => document.querySelector('#resultadoPedido .erro'));
    expect(document.getElementById('resultadoPedido').textContent).toContain('desligado');
    expect(document.getElementById('enviarPedido').disabled).toBe(false);
  });
});
