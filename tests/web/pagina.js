// Abre uma página de src/integracao/web/ num navegador simulado (jsdom), com o script da própria página rodando,
// e um servidor falso no lugar do fetch. Assim os testes usam o HTML servido, sem copiar nem alterar o JavaScript.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { JSDOM } from 'jsdom';
import { webcrypto } from 'node:crypto';

const WEB = fileURLToPath(new URL('../../src/integracao/web/', import.meta.url));

// Corpo de resposta que entrega os pedaços (strings) um por vez, como o streaming do servidor.
export function corpoEmPedacos(pedacos) {
  const cod = new TextEncoder();
  let i = 0;
  return {
    getReader: () => ({
      read: async () => (i < pedacos.length ? { value: cod.encode(pedacos[i++]), done: false } : { done: true }),
    }),
  };
}

// Um evento SSE no formato do servidor (src/integracao/api.py): `data: {json}` seguido de linha em branco.
export const sse = ev => `data: ${JSON.stringify(ev)}\n\n`;

export function respostaJson(dados, status = 200) {
  return { ok: status < 400, status, json: async () => dados };
}

/**
 * rotas: { '/saude': () => resposta, '/api/perguntar': (opcoes) => resposta, ... }
 * localStorage: itens já guardados no navegador antes de a página abrir (por exemplo, a aprovação de privacidade).
 * Devolve { window, document, chamadas }, com `chamadas` = lista das URLs pedidas.
 */
export function abrirPagina(arquivo, rotas = {}, { localStorage = {} } = {}) {
  const html = readFileSync(WEB + arquivo, 'utf8');
  const chamadas = [];
  const padrao = {
    '/saude': () => respostaJson({ versao: 'teste', consulta_processual: true }),
  };
  const dom = new JSDOM(html, {
    runScripts: 'dangerously',
    url: 'http://localhost/',
    beforeParse(window) {
      for (const [chave, valor] of Object.entries(localStorage)) window.localStorage.setItem(chave, valor);
      window.fetch = async (url, opcoes) => {
        chamadas.push(url);
        const rota = rotas[url] || padrao[url];
        if (!rota) throw new Error(`rota não simulada: ${url}`);
        return rota(opcoes);
      };
      window.matchMedia = () => ({ matches: true, addEventListener() {}, removeEventListener() {} });
      window.Element.prototype.scrollIntoView = () => {};
      window.TextDecoder = TextDecoder;
      window.TextEncoder = TextEncoder;
      // SHA-256 do Node para o desafio da entrada (o jsdom não tem crypto.subtle); o resultado volta como
      // ArrayBuffer da página, que roda noutro "realm"
      const subtle = { digest: async (alg, dados) => window.Uint8Array.from(new Uint8Array(await webcrypto.subtle.digest(alg, dados))).buffer };
      Object.defineProperty(window, 'crypto', { value: { subtle, getRandomValues: a => webcrypto.getRandomValues(a) }, configurable: true });
    },
  });
  return { window: dom.window, document: dom.window.document, chamadas };
}

// Escreve no campo e envia o formulário, como a pessoa faria.
export function enviar(window, texto) {
  const doc = window.document;
  const campo = doc.getElementById('input');
  campo.value = texto;
  campo.dispatchEvent(new window.Event('input'));
  doc.getElementById('composer').dispatchEvent(new window.Event('submit', { cancelable: true }));
}

// Espera até a condição ser verdadeira (o script da página é assíncrono).
export async function esperar(condicao, limiteMs = 2000) {
  const inicio = Date.now();
  for (;;) {
    const r = condicao();
    if (r) return r;
    if (Date.now() - inicio > limiteMs) throw new Error('tempo esgotado esperando a página');
    await new Promise(ok => setTimeout(ok, 5));
  }
}

// Anexa um arquivo ao campo de arquivo da página (no jsdom, `files` só pode ser trocado assim) e envia.
export function enviarArquivo(window, nome, tipo, conteudo = '%PDF-1.4', texto = '') {
  const doc = window.document;
  const campo = doc.getElementById('fileInput');
  const arquivo = new window.File([conteudo], nome, { type: tipo });
  Object.defineProperty(campo, 'files', { value: [arquivo], configurable: true });
  campo.dispatchEvent(new window.Event('change'));
  enviar(window, texto);
  return arquivo;
}
