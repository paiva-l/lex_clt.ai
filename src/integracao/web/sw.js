// Service worker da Lexo.AI: só existe para o site poder ser instalado como app no celular e no computador (PWA).
// Não guarda nada: nem páginas, nem perguntas, nem respostas, nem documentos. Toda abertura de página vai à rede;
// sem internet, mostra um aviso curto em vez da tela de erro do navegador.
const SEM_INTERNET = `<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Lexo.AI · sem internet</title>
<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;background:#1E1513;
color:#f6eee4;font:16px/1.5 system-ui,sans-serif;text-align:center;padding:24px}</style></head>
<body><div><h1 style="font-size:22px">Sem conexão</h1><p>A Lexo.AI precisa de internet para responder.<br>
Confira a conexão e abra de novo.</p></div></body></html>`;

self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (evento) => evento.waitUntil(self.clients.claim()));
self.addEventListener('fetch', (evento) => {
  if (evento.request.mode !== 'navigate') return;   // o resto segue direto para a rede, como sem o service worker
  evento.respondWith(fetch(evento.request).catch(() =>
    new Response(SEM_INTERNET, {headers: {'Content-Type': 'text/html; charset=utf-8'}})));
});
