"""Página local para o advogado corrigir as 111 respostas da versão congelada v3.6 (2026-12-03).

Objetivo: montar os exemplos do fine-tuning do Qwen (pergunta + trechos recuperados + resposta revisada). Cada cartão
mostra a pergunta, as fontes exatamente como o modelo as recebeu (Fonte 1, Fonte 2) e a resposta do modelo, num campo
editável. O advogado:
  - diz se a resposta está correta, se a corrigiu ou se as fontes não permitem responder;
  - edita a resposta no próprio campo, respondendo só com o que está nas fontes e citando [Fonte N];
  - diz se a fonte que resolve a pergunta estava entre as mostradas e, se não, o que faltou. É isso que separa
    problema de geração (vai para o fine-tuning) de problema de recuperação (vai para o RAG).
A página funciona sem internet, guarda o trabalho no navegador (localStorage) e exporta JSON e CSV. A revisão é às
cegas: a página não mostra o veredito do validador; ele fica no arquivo de controle, ao lado da página.

Respostas: 1ª passada da v3.6 (geracao_v3_6_insistencia_efetivos; a segunda passada da v3.6 não foi medida). Só as 111
perguntas que passam pelo modelo; as 26 de resposta fixa ficam fora.

NÃO publicar: a página tem perguntas protegidas e trechos de decisões não anonimizados integralmente.
Saída (fora do Git): output/integracao/revisao_advogado/correcao_advogado_v3_6.html e controle_correcao_v3_6.json
Uso:   python scripts/montar_correcao_advogado_v3_6.py
"""
import json
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for caminho in (ROOT, ROOT / 'scripts'):
    if str(caminho) not in sys.path:
        sys.path.insert(0, str(caminho))

from montar_revisao_advogado_v3_5 import PAGINA as PAGINA_V3_5, ler, md, rotulo_fonte  # noqa: E402
from src.integracao.servico import avaliar  # noqa: E402

EFETIVOS = ROOT / 'output/kaggle/geracao_v3_6_insistencia_efetivos'
DESTINO = ROOT / 'output/integracao/revisao_advogado'
CHAVE = 'lexia-correcao-advogado-v3.6'
ESTILO = PAGINA_V3_5[PAGINA_V3_5.index('<style>'):PAGINA_V3_5.index('</style>') + len('</style>')]
ESTILO_EXTRA = '''<style>
.cartao.correta{border-left-color:var(--ok)}.cartao.corrigida{border-left-color:var(--marca)}.cartao.sem_base{border-left-color:var(--erro)}
.cartao.correta .estado{color:var(--ok)}.cartao.corrigida .estado{color:var(--marca)}.cartao.sem_base .estado{color:var(--erro)}
.opcoes{display:flex;gap:8px;flex-wrap:wrap;margin:4px 0 12px}
.opcoes button{font:inherit;font-size:14px;font-weight:600;padding:7px 14px;border-radius:8px;border:2px solid var(--linha);background:var(--papel);color:var(--texto);cursor:pointer}
.opcoes button:hover{border-color:var(--marca)}.opcoes button.ativo{border-color:var(--marca);background:var(--cita)}
textarea.edicao{min-height:260px;font-family:ui-monospace,Consolas,monospace;font-size:14px;line-height:1.5}
.linha-edicao{display:flex;justify-content:space-between;align-items:center;gap:10px}
.linha-edicao button{font:inherit;font-size:13px;border:1px solid var(--linha);border-radius:6px;padding:4px 10px;background:var(--papel);color:var(--texto);cursor:pointer}
.alterada{color:var(--marca);font-size:13px;font-weight:600}
</style>'''


def carregar():
    pedidos = {p['pergunta_id']: p for p in ler(EFETIVOS / 'dataset/pedidos.jsonl')}
    itens = []
    for r in ler(EFETIVOS / 'resultados/respostas.jsonl'):
        p = pedidos[r['pergunta_id']]
        if r['pedido_sha256'] != p['pedido_sha256']:
            raise SystemExit(f"{r['pergunta_id']}: a resposta não corresponde ao pedido (nada gravado)")
        motivo, codigos, _ = avaliar(dict(p, formato=None), r.get('resposta') or '', dict(done_reason=r.get('done_reason')))
        itens.append(dict(pedido=p, resposta=r.get('resposta') or '', validador=motivo or 'aprovada', codigos=codigos))
    return itens


def cartao(n, item):
    p = item['pedido']
    fontes = ''.join(
        f'<details><summary><b>Fonte {i}</b> · {escape(tipo)}: {escape(nome)}</summary>'
        f'<div class="fonte">{escape(f["conteudo"])}</div></details>'
        for i, f in enumerate(p['fontes'], 1) for tipo, nome in [rotulo_fonte(f)])
    fontes = fontes or '<p class="nota">Nenhuma fonte foi entregue ao modelo nesta pergunta.</p>'
    pid = escape(p['pergunta_id'])
    return f'''
<article class="cartao" data-id="{pid}" id="r{n}">
  <header><span class="num">{n}</span><span class="pid">{pid}</span><span class="estado" aria-live="polite"></span></header>
  <section><h3>Pergunta</h3><div class="pergunta">{escape(p['pergunta_sanitizada'])}</div></section>
  <section class="fontes"><h3>Fontes que o modelo recebeu</h3>
    <p class="nota">A resposta só pode se apoiar nestas fontes. Clique para ler o texto.</p>{fontes}</section>
  <section><h3>Resposta do modelo</h3><div class="resposta">{md(item['resposta'])}</div></section>
  <section class="avaliacao">
    <h3>1. A resposta</h3>
    <div class="opcoes" data-campo="avaliacao" role="group" aria-label="Avaliação da resposta {n}">
      <button type="button" data-valor="correta">✓ Está correta</button>
      <button type="button" data-valor="corrigida">✎ Corrigi abaixo</button>
      <button type="button" data-valor="sem_base">✗ As fontes não permitem responder</button>
    </div>
    <h3>2. A fonte que resolve a pergunta estava entre as fontes acima?</h3>
    <div class="opcoes" data-campo="fonte_estava" role="group" aria-label="Fonte da resposta {n}">
      <button type="button" data-valor="sim">Sim</button>
      <button type="button" data-valor="em_parte">Em parte</button>
      <button type="button" data-valor="nao">Não</button>
    </div>
    <label>O que faltou (norma, súmula, OJ, tema), se a resposta for "em parte" ou "não"
      <textarea class="faltou" rows="2" placeholder="Ex.: art. 73 da CLT; Súmula 60 do TST"></textarea></label>
    <h3>3. Resposta corrigida</h3>
    <div class="linha-edicao"><span class="nota">Edite o texto do modelo. Use só o que está nas fontes e cite [Fonte 1] ou [Fonte 2] depois de cada afirmação.</span>
      <span><span class="alterada"></span> <button type="button" class="restaurar">Restaurar o texto do modelo</button></span></div>
    <textarea class="edicao" aria-label="Resposta corrigida {n}"></textarea>
    <label>Observação (opcional)<textarea class="observacao" rows="2"></textarea></label>
  </section>
</article>'''


PAGINA = '''<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Correção das respostas — LexIA</title>
__ESTILO__
</head><body>
<div class="topo"><div class="linha"><h1>Correção das respostas do LexIA</h1>
<span class="progresso" id="progresso"></span>
<span><input id="avaliador" placeholder="Seu nome" aria-label="Nome do avaliador">
<button type="button" id="exp-json">Exportar JSON</button> <button type="button" id="exp-csv">Exportar CSV</button></span></div>
<div class="barra"><i id="barra"></i></div></div>
<main>
<div class="instrucoes"><h2>Para que serve</h2>
<p>São __TOTAL__ perguntas reais, com as fontes que o assistente recebeu e a resposta que ele deu. As respostas corrigidas
vão ensinar o modelo a responder melhor <b>com as fontes que recebe</b>. A data de referência é <b>__DATA__</b>.</p>
<h2>Como corrigir</h2>
<ul>
<li><b>Use só o que está nas fontes.</b> Se a resposta certa depende de uma norma que não está entre elas, não a acrescente
no texto: escreva que as fontes não tratam desse ponto, marque a pergunta 2 como "Em parte" ou "Não" e diga o que faltou.
Assim o modelo aprende a reconhecer quando a evidência não basta, e a busca é corrigida à parte.</li>
<li><b>Cite a fonte</b> depois de cada afirmação: [Fonte 1], [Fonte 2]. Retire afirmações que nenhuma fonte sustenta.</li>
<li>Linguagem simples, para o trabalhador. Sem aconselhar sobre o caso individual (indicar advogado, Defensoria ou sindicato).</li>
<li>Se a resposta já está boa, marque <b>Está correta</b> e não mexa no texto.</li>
<li>O trabalho fica salvo neste navegador; dá para parar e continuar depois. Ao terminar, digite seu nome e clique em
<b>Exportar JSON</b> (ou CSV) e envie o arquivo.</li>
</ul></div>
__CARTOES__
</main>
<script>
const CHAVE='__CHAVE__';let dados={};
try{dados=JSON.parse(localStorage.getItem(CHAVE)||'{}')}catch(e){}
const cartoes=[...document.querySelectorAll('.cartao')];
const ORIGINAL=__ORIGINAIS__;
const ROTULO={correta:'Correta',corrigida:'Corrigida',sem_base:'Sem base nas fontes'};
function d_(id){return dados[id]=dados[id]||{}}
function salvar(){try{localStorage.setItem(CHAVE,JSON.stringify(dados))}catch(e){alert('O navegador não conseguiu salvar: exporte o JSON agora.')}atualizar()}
function atualizar(){let feitas=0;
  cartoes.forEach(c=>{const id=c.dataset.id,d=dados[id]||{};
    ['correta','corrigida','sem_base'].forEach(v=>c.classList.toggle(v,d.avaliacao===v));
    c.querySelectorAll('.opcoes').forEach(g=>g.querySelectorAll('button').forEach(b=>b.classList.toggle('ativo',d[g.dataset.campo]===b.dataset.valor)));
    c.querySelector('.estado').textContent=ROTULO[d.avaliacao]||'';
    const ed=c.querySelector('.edicao');c.querySelector('.alterada').textContent=ed.value!==ORIGINAL[id]?'texto alterado':'';
    if(d.avaliacao)feitas++});
  document.getElementById('progresso').textContent=feitas+' de '+cartoes.length+' avaliadas';
  document.getElementById('barra').style.width=(100*feitas/cartoes.length)+'%'}
cartoes.forEach(c=>{const id=c.dataset.id,d=dados[id]||{},ed=c.querySelector('.edicao'),fa=c.querySelector('.faltou'),ob=c.querySelector('.observacao');
  ed.value=d.resposta_corrigida!==undefined?d.resposta_corrigida:ORIGINAL[id];fa.value=d.faltou||'';ob.value=d.observacao||'';
  c.querySelectorAll('.opcoes').forEach(g=>g.querySelectorAll('button').forEach(b=>b.addEventListener('click',()=>{
    const x=d_(id);x[g.dataset.campo]=x[g.dataset.campo]===b.dataset.valor?null:b.dataset.valor;x.quando=new Date().toISOString();salvar()})));
  ed.addEventListener('input',()=>{const x=d_(id);x.resposta_corrigida=ed.value;
    if(ed.value!==ORIGINAL[id]&&!x.avaliacao)x.avaliacao='corrigida';x.quando=new Date().toISOString();salvar()});
  fa.addEventListener('input',()=>{const x=d_(id);x.faltou=fa.value;x.quando=new Date().toISOString();salvar()});
  ob.addEventListener('input',()=>{const x=d_(id);x.observacao=ob.value;x.quando=new Date().toISOString();salvar()});
  c.querySelector('.restaurar').addEventListener('click',()=>{if(!confirm('Voltar ao texto original do modelo?'))return;
    ed.value=ORIGINAL[id];const x=d_(id);delete x.resposta_corrigida;x.quando=new Date().toISOString();salvar()})});
const av=document.getElementById('avaliador');try{av.value=localStorage.getItem(CHAVE+':avaliador')||''}catch(e){}
av.addEventListener('input',()=>{try{localStorage.setItem(CHAVE+':avaliador',av.value)}catch(e){}});
function linhas(){return cartoes.map((c,i)=>{const id=c.dataset.id,d=dados[id]||{},ed=c.querySelector('.edicao').value;
  return {numero:i+1,pergunta_id:id,avaliacao:d.avaliacao||'',fonte_estava:d.fonte_estava||'',faltou:d.faltou||'',
          texto_alterado:ed!==ORIGINAL[id],resposta_corrigida:ed,observacao:d.observacao||'',quando:d.quando||''}})}
function conferir(){const l=linhas(),falta=l.filter(x=>!x.avaliacao).length,
  semFonte=l.filter(x=>x.avaliacao&&!x.fonte_estava).length,
  corrigidaSemTexto=l.filter(x=>x.avaliacao==='corrigida'&&!x.texto_alterado).length;
  if(!av.value.trim()){alert('Digite seu nome antes de exportar.');av.focus();return null}
  const avisos=(falta?falta+' sem avaliação. ':'')+(semFonte?semFonte+' sem resposta na pergunta 2. ':'')+
    (corrigidaSemTexto?corrigidaSemTexto+' marcada(s) como corrigida(s) sem alteração no texto. ':'');
  if(avisos&&!confirm(avisos+'Exportar mesmo assim?'))return null;
  return l}
function baixar(nome,conteudo,tipo){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([conteudo],{type:tipo}));
  a.download=nome;document.body.appendChild(a);a.click();a.remove()}
const base=()=>'correcao_advogado_v3_6_'+av.value.trim().toLowerCase().normalize('NFD').replace(/[^a-z0-9]+/g,'_');
document.getElementById('exp-json').addEventListener('click',()=>{const l=conferir();if(!l)return;
  baixar(base()+'.json',JSON.stringify({versao:'v3.6',avaliador:av.value.trim(),exportado:new Date().toISOString(),correcoes:l},null,2),'application/json')});
document.getElementById('exp-csv').addEventListener('click',()=>{const l=conferir();if(!l)return;
  const q=v=>'"'+String(v).replace(/"/g,'""')+'"';
  const cab='numero;pergunta_id;avaliacao;fonte_estava;faltou;texto_alterado;resposta_corrigida;observacao;avaliador;quando';
  const csv=[cab].concat(l.map(x=>[x.numero,x.pergunta_id,x.avaliacao,x.fonte_estava,q(x.faltou),x.texto_alterado,q(x.resposta_corrigida),q(x.observacao),q(av.value.trim()),x.quando].join(';'))).join('\\r\\n');
  baixar(base()+'.csv','\\ufeff'+csv,'text/csv')});
atualizar();
</script></body></html>'''


def main():
    itens = carregar()
    data = itens[0]['pedido']['data_atual']
    originais = {i['pedido']['pergunta_id']: i['resposta'] for i in itens}
    html = (PAGINA.replace('__ESTILO__', ESTILO + ESTILO_EXTRA)
            .replace('__CARTOES__', ''.join(cartao(n, i) for n, i in enumerate(itens, 1)))
            .replace('__TOTAL__', str(len(itens))).replace('__DATA__', '/'.join(reversed(data.split('-'))))
            .replace('__CHAVE__', CHAVE)
            .replace('__ORIGINAIS__', json.dumps(originais, ensure_ascii=False).replace('</', '<\\/')))
    DESTINO.mkdir(parents=True, exist_ok=True)
    pagina = DESTINO / 'correcao_advogado_v3_6.html'
    pagina.write_text(html, encoding='utf-8')
    controle = [dict(numero=n, pergunta_id=i['pedido']['pergunta_id'], origem=i['pedido'].get('origem'),
                     tipo=i['pedido'].get('tipo'), validador=i['validador'], codigos=i['codigos'],
                     fontes=[f['unidade'] for f in i['pedido']['fontes']],
                     bases=sorted({f['fonte'] for f in i['pedido']['fontes']}), pedido_sha256=i['pedido']['pedido_sha256'])
                for n, i in enumerate(itens, 1)]
    (DESTINO / 'controle_correcao_v3_6.json').write_text(json.dumps(controle, indent=1, ensure_ascii=False), encoding='utf-8')
    aprovadas = sum(c['validador'] == 'aprovada' for c in controle)
    print(f'{len(itens)} respostas · aprovadas pelo validador (só no controle, não na página): {aprovadas}')
    print(f'página: {pagina.relative_to(ROOT)} ({pagina.stat().st_size / 1e6:.1f} MB)')


if __name__ == '__main__':
    main()
