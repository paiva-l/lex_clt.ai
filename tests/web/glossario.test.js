// Glossário trabalhista: a página /glossario (busca e filtros) e os termos sublinhados nas respostas da página
// principal, com a explicação ao tocar. Os termos vêm do próprio glossario.json do site.
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { abrirPagina, corpoEmPedacos, enviar, esperar, respostaJson, sse } from './pagina.js';

const GLOSSARIO = JSON.parse(readFileSync(fileURLToPath(new URL('../../src/integracao/web/glossario.json', import.meta.url)), 'utf8'));
const rotaGlossario = { '/glossario.json': () => respostaJson(GLOSSARIO) };

function responder(texto, extras = {}) {
  const p = abrirPagina('index.html', {
    ...rotaGlossario,
    '/api/perguntar': () => ({ ok: true, status: 200, body: corpoEmPedacos([
      sse({ tipo: 'final', texto, status: 'aprovada', fontes: [], versao: 't', segundos: 1 })]) }),
    ...extras,
  });
  enviar(p.window, 'Fui demitido, o que recebo?');
  return p;
}

describe('o arquivo do glossário', () => {
  it('tem uns 60 termos ou mais, sem repetir forma, cada um com definição e categoria conhecida', () => {
    expect(GLOSSARIO.termos.length).toBeGreaterThanOrEqual(60);
    const formas = GLOSSARIO.termos.flatMap(t => [t.termo, ...t.variantes].map(f => f.toLowerCase()));
    expect(new Set(formas).size).toBe(formas.length);
    for (const t of GLOSSARIO.termos) {
      expect(t.definicao.length, t.termo).toBeGreaterThan(30);
      expect(Object.keys(GLOSSARIO.categorias), t.termo).toContain(t.categoria);
    }
  });
});

describe('termos nas respostas', () => {
  it('sublinha cada termo uma vez, inclusive a variante, e mostra a explicação ao tocar', async () => {
    const { document } = responder('Você tem direito ao aviso prévio e à multa do FGTS. O aviso prévio pode ser indenizado. ' +
                                   'Cabe recurso ordinário ao TRT.');
    const termos = await esperar(() => {
      const t = document.querySelectorAll('.msg.bot .termo');
      return t.length ? [...t] : null;
    });
    expect(termos.map(t => t.textContent)).toEqual(['aviso prévio', 'multa do FGTS', 'recurso ordinário', 'TRT']);
    termos[0].click();
    const dica = document.querySelector('.dica-termo');
    expect(dica.textContent).toContain('30 dias, mais 3 dias por ano');
    expect(dica.querySelector('a').getAttribute('href')).toBe('/glossario#aviso-previo');
    expect(termos[0].getAttribute('aria-expanded')).toBe('true');
    document.body.click();
    expect(document.querySelector('.dica-termo')).toBeNull();
  });

  it('não marca pedaço de palavra nem texto dentro da marca de fonte', async () => {
    const { document } = responder('A jornadas extensas [Fonte 1] e o TSTX não são termos. A sentença saiu.');
    await esperar(() => document.querySelector('.msg.bot .termo'));
    expect([...document.querySelectorAll('.msg.bot .termo')].map(t => t.textContent)).toEqual(['sentença']);
    expect(document.querySelector('.cite').textContent).toBe('[Fonte 1]');
  });

  it('sem o glossário (falhou ao carregar), a resposta aparece normal', async () => {
    const { document } = responder('O aviso prévio é de 30 dias.', { '/glossario.json': () => respostaJson({}, 500) });
    await esperar(() => document.querySelector('.msg.bot .texto').textContent.includes('30 dias'));
    await new Promise(ok => setTimeout(ok, 30));
    expect(document.querySelector('.termo')).toBeNull();
  });

  it('o botão do glossário fica ao lado da calculadora e abre em outra aba', () => {
    const { document } = abrirPagina('index.html');
    const botao = document.getElementById('glossarioBtn');
    expect(botao.getAttribute('href')).toBe('/glossario');
    expect(botao.getAttribute('target')).toBe('_blank');
    expect(botao.previousElementSibling.id).toBe('calcBtn');
    expect(botao.textContent).toContain('Glossário jurídico');
    expect(document.querySelectorAll('a[href="/glossario"]').length).toBe(1);
  });
});

describe('página /glossario', () => {
  const abrir = () => abrirPagina('glossario.html', rotaGlossario);

  it('lista os termos por letra, busca sem acento e filtra por assunto', async () => {
    const { window, document } = abrir();
    await esperar(() => document.querySelectorAll('.verbete').length === GLOSSARIO.termos.length);
    const busca = document.getElementById('buscaTermo');
    busca.value = 'transito';
    busca.dispatchEvent(new window.Event('input'));
    expect([...document.querySelectorAll('.verbete dt')].map(d => d.firstChild.textContent)).toContain('Trânsito em julgado');
    busca.value = '';
    busca.dispatchEvent(new window.Event('input'));
    [...document.querySelectorAll('#filtros button')].find(b => b.textContent === 'Tribunais e decisões').click();
    const n = GLOSSARIO.termos.filter(t => t.categoria === 'tribunais').length;
    expect(document.querySelectorAll('.verbete').length).toBe(n);
    expect(document.getElementById('contagem').textContent).toBe(`${n} termos`);
    busca.value = 'xyzxyz';
    busca.dispatchEvent(new window.Event('input'));
    expect(document.querySelector('.vazio').textContent).toContain('Nenhum termo');
  });

  it('cada verbete tem âncora para o link da resposta e mostra a base legal', async () => {
    const { document } = abrir();
    const v = await esperar(() => document.getElementById('aviso-previo'));
    expect(v.textContent).toContain('Base: CLT, art. 487');
    expect(document.getElementById('aviso').textContent).toContain('Não substituem');
  });
});
