// Página /classico: não tem balão próprio; usa a aprovação dada na página principal e, sem ela, manda aceitar lá.
import { describe, expect, it } from 'vitest';
import { abrirPagina, esperar, respostaJson } from './pagina.js';

const ID = 'ap_classico1';
const GUARDADA = { lexo_aprovacao: JSON.stringify({ id: ID, versao: 'v', finalidades: [] }) };

function perguntar(window, document) {
  document.getElementById('pergunta').value = 'Quanto tempo de férias eu tenho?';
  document.getElementById('form').dispatchEvent(new window.Event('submit', { cancelable: true }));
}

describe('página clássica e a aprovação de privacidade', () => {
  it('envia o código da aprovação guardada no cabeçalho X-Aprovacao', async () => {
    let cabecalhos = null;
    const { window, document } = abrirPagina('classico.html', {
      '/api/perguntar': opcoes => { cabecalhos = opcoes.headers; return respostaJson({ detail: 'x' }, 503); },
    }, { localStorage: GUARDADA });
    perguntar(window, document);
    await esperar(() => cabecalhos);
    expect(cabecalhos['X-Aprovacao']).toBe(ID);
  });

  it('sem aprovação, o 428 do servidor vira o pedido para aceitar na página principal', async () => {
    let cabecalhos = null;
    const { window, document } = abrirPagina('classico.html', {
      '/api/perguntar': opcoes => { cabecalhos = opcoes.headers; return respostaJson({ detail: 'Falta aprovação.' }, 428); },
    });
    perguntar(window, document);
    await esperar(() => document.body.textContent.includes('aceite primeiro'));
    expect(cabecalhos['X-Aprovacao']).toBeUndefined();
    expect(document.body.textContent).toContain('página principal');
  });
});
