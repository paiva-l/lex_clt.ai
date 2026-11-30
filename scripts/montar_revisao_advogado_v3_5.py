"""Página local de revisão do advogado: 20 perguntas e as respostas finais da versão congelada v3.5 (2026-11-24).

Cada resposta tem os botões Aprovar e Reprovar e um campo de observação. A página abre no navegador, sem internet;
as marcações ficam salvas no próprio navegador (localStorage), e os botões "Exportar" baixam um JSON e um CSV para
enviar de volta. A revisão é às cegas: a página não mostra se a resposta foi reescrita na segunda passada nem se o
validador a bloqueou; isso fica no arquivo de controle, ao lado da página.

Resposta final de cada pergunta: a da segunda passada, quando houve (geracao_v3_5_efetivos_revisao), senão a da
primeira (geracao_v3_5_efetivos). As fontes mostradas são as 2 que o assistente usou.

Seleção: 20 perguntas sorteadas (semente 42) entre as 111 que passam pelo modelo, sem escolher tipo ou grupo
(pedido da usuária, 2026-11-24).

NÃO publicar: a página tem perguntas protegidas e trechos de decisões não anonimizados integralmente.
Saída (fora do Git): output/integracao/revisao_advogado/revisao_advogado_v3_5.html e controle_v3_5.json
Uso:   python scripts/montar_revisao_advogado_v3_5.py
"""
import json
import random
import re
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.integracao import geracao as ger, guardrails as g  # noqa: E402
from src.integracao.duas_etapas import _nome_lei  # noqa: E402

EFETIVOS = ROOT / 'output/kaggle/geracao_v3_5_efetivos'
REVISAO = ROOT / 'output/kaggle/geracao_v3_5_efetivos_revisao'
DESTINO = ROOT / 'output/integracao/revisao_advogado'
TOTAL = 20
CHAVE = 'lexia-revisao-advogado-v3.5'


def ler(c):
    return [json.loads(l) for l in Path(c).read_text(encoding='utf-8').splitlines() if l.strip()]


def md(texto):
    """Markdown mínimo das respostas (negrito, itálico, títulos, listas), com [Fonte N] destacado."""
    blocos, lista = [], []

    def inline(t):
        t = escape(t)
        t = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', t)
        t = re.sub(r'(?<![*\w])\*(?!\s)(.+?)(?<!\s)\*(?!\w)', r'<em>\1</em>', t)
        return re.sub(r'\[(Fontes? [\d ,e]+)\]', r'<span class="cita">[\1]</span>', t)

    def fechar():
        if lista:
            blocos.append('<ul>' + ''.join(f'<li>{i}</li>' for i in lista) + '</ul>')
            lista.clear()

    for linha in (texto or '').splitlines():
        s = linha.strip()
        if not s:
            fechar()
            continue
        m = re.match(r'^(?:[-*•]|\d+[.)])\s+(.*)', s)
        if m:
            lista.append(inline(m.group(1)))
            continue
        fechar()
        h = re.match(r'^#{1,6}\s+(.*)', s)
        blocos.append(f'<h4>{inline(h.group(1))}</h4>' if h else f'<p>{inline(s)}</p>')
    fechar()
    return '\n'.join(blocos)


def rotulo_fonte(f):
    if f['fonte'] == 'legislacao':
        return 'Legislação', ' — '.join(x for x in (f.get('artigo_ref'), _nome_lei(f.get('caminho_relativo'))) if x)
    if f['fonte'] == 'precedentes':
        return 'Precedente do TST', f.get('nome_citacao') or f['unidade']
    partes = [f.get('tribunal'), f.get('orgao_julgador'), f.get('processo'), f.get('data_julgamento')]
    return 'Decisão judicial', ' · '.join(str(x) for x in partes if x)


def carregar():
    pedidos = {p['pergunta_id']: p for p in ler(EFETIVOS / 'dataset/pedidos.jsonl')}
    respostas = {r['pergunta_id']: r for r in ler(EFETIVOS / 'resultados/respostas.jsonl')}
    rev_p = {p['pergunta_id']: p for p in ler(REVISAO / 'dataset/pedidos.jsonl')}
    rev_r = {r['pergunta_id']: r for r in ler(REVISAO / 'resultados/respostas.jsonl')}
    finais = {}
    for pid, r in respostas.items():
        p, passada = pedidos[pid], 1
        if pid in rev_r:
            p, r, passada = rev_p[pid], rev_r[pid], 2
        if r['pedido_sha256'] != p['pedido_sha256']:
            raise SystemExit(f'{pid}: a resposta não corresponde ao pedido (nada gravado)')
        s = ger.revisar(dict(p, versao_prompt='v3'), r['resposta'] or '')
        finais[pid] = dict(pedido=p, resposta=r['resposta'] or '', passada=passada, aprovada=s.aprovada,
                           bloqueantes=sorted({a['codigo'] for a in s.alertas} & g.BLOQUEANTES_V3))
    return pedidos, finais


def selecionar(pedidos, finais):
    """20 perguntas sorteadas entre todas as respostas finais, sem escolher tipo ou grupo; a ordem é a do sorteio."""
    ordem = random.Random(42).sample(sorted(finais), TOTAL)
    return ordem, {pid: 'sorteio' for pid in ordem}


def cartao(n, pid, final):
    p = final['pedido']
    fontes = ''.join(
        f'<details><summary><b>Fonte {i}</b> · {escape(tipo)}: {escape(nome)}</summary>'
        f'<div class="fonte">{escape(f["conteudo"])}</div></details>'
        for i, f in enumerate(p['fontes'], 1) for tipo, nome in [rotulo_fonte(f)])
    fontes = fontes or '<p class="nota">Nenhuma fonte foi usada nesta resposta.</p>'
    return f'''
<article class="cartao" data-id="{escape(pid)}" id="r{n}">
  <header><span class="num">{n}</span><span class="pid">{escape(pid)}</span><span class="estado" aria-live="polite"></span></header>
  <section><h3>Pergunta</h3><div class="pergunta">{escape(p['pergunta_sanitizada'])}</div></section>
  <section><h3>Resposta do assistente</h3><div class="resposta">{md(final['resposta'])}</div></section>
  <section class="fontes"><h3>Fontes usadas na resposta</h3>
    <p class="nota">O assistente só podia se apoiar nestas fontes. Clique para ler o texto.</p>{fontes}</section>
  <section class="avaliacao">
    <div class="botoes" role="group" aria-label="Avaliação da resposta {n}">
      <button type="button" class="aprovar" data-valor="aprovada">✓ Aprovar</button>
      <button type="button" class="reprovar" data-valor="reprovada">✗ Reprovar</button>
    </div>
    <label>Observação<textarea rows="3" placeholder="O que está certo, errado ou faltando? (obrigatória ao reprovar)"></textarea></label>
  </section>
</article>'''


PAGINA = '''<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Revisão das respostas — LexIA</title>
<style>
:root{--fundo:#f6f5f1;--papel:#fff;--texto:#1d1d1b;--suave:#5f5e58;--linha:#e2e0d8;--marca:#1f4e79;
--ok:#1e7a46;--ok-fundo:#e5f3eb;--erro:#a8322d;--erro-fundo:#f8e6e4;--cita:#e8eef6}
@media (prefers-color-scheme:dark){:root{--fundo:#161614;--papel:#201f1d;--texto:#ecebe6;--suave:#a3a199;--linha:#37352f;
--marca:#8db8e8;--ok:#6fcf97;--ok-fundo:#1b3326;--erro:#f08a82;--erro-fundo:#3a1f1d;--cita:#243447}}
*{box-sizing:border-box}body{margin:0;background:var(--fundo);color:var(--texto);font:16px/1.55 system-ui,-apple-system,"Segoe UI",sans-serif}
.topo{position:sticky;top:0;z-index:2;background:var(--papel);border-bottom:1px solid var(--linha);padding:10px 16px}
.topo .linha{max-width:900px;margin:0 auto;display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between}
.topo h1{font-size:17px;margin:0}.progresso{color:var(--suave);font-size:14px}
.barra{height:4px;background:var(--linha);border-radius:2px;max-width:900px;margin:8px auto 0;overflow:hidden}.barra i{display:block;height:100%;background:var(--marca);width:0}
.topo button,.topo input{font:inherit;font-size:14px;border:1px solid var(--linha);border-radius:6px;padding:6px 10px;background:var(--papel);color:var(--texto)}
.topo button{cursor:pointer}.topo button:hover{border-color:var(--marca)}
main{max-width:900px;margin:0 auto;padding:16px}
.instrucoes{background:var(--papel);border:1px solid var(--linha);border-radius:10px;padding:14px 18px;margin-bottom:18px}
.instrucoes h2{font-size:16px;margin:0 0 6px}.instrucoes ul{margin:6px 0;padding-left:20px}
.cartao{background:var(--papel);border:1px solid var(--linha);border-left:5px solid var(--linha);border-radius:10px;padding:14px 18px;margin:0 0 18px}
.cartao.aprovada{border-left-color:var(--ok)}.cartao.reprovada{border-left-color:var(--erro)}
.cartao header{display:flex;gap:10px;align-items:center;margin-bottom:6px}
.num{background:var(--marca);color:var(--papel);border-radius:50%;width:28px;height:28px;display:inline-flex;align-items:center;justify-content:center;font-weight:600;font-size:14px}
.pid{color:var(--suave);font-size:13px;font-family:ui-monospace,Consolas,monospace}.estado{margin-left:auto;font-size:13px;font-weight:600}
.cartao.aprovada .estado{color:var(--ok)}.cartao.reprovada .estado{color:var(--erro)}
h3{font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:var(--suave);margin:14px 0 4px}
.pergunta{font-weight:500;white-space:pre-wrap}.resposta p{margin:6px 0}.resposta h4{margin:10px 0 4px}
.cita{background:var(--cita);border-radius:4px;padding:0 3px;font-weight:600;white-space:nowrap}
.fontes details{border:1px solid var(--linha);border-radius:6px;margin:6px 0;padding:6px 10px}.fontes summary{cursor:pointer}
.fonte{white-space:pre-wrap;font-size:14px;margin-top:6px;max-height:340px;overflow:auto;color:var(--texto)}
.nota{color:var(--suave);font-size:14px;margin:2px 0}
.avaliacao{border-top:1px solid var(--linha);margin-top:14px;padding-top:12px}
.botoes{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:10px}
.botoes button{font:inherit;font-weight:600;padding:8px 18px;border-radius:8px;border:2px solid var(--linha);background:var(--papel);color:var(--texto);cursor:pointer;min-width:130px}
.botoes .aprovar:hover,.botoes .aprovar.ativo{border-color:var(--ok);color:var(--ok)}.botoes .aprovar.ativo{background:var(--ok-fundo)}
.botoes .reprovar:hover,.botoes .reprovar.ativo{border-color:var(--erro);color:var(--erro)}.botoes .reprovar.ativo{background:var(--erro-fundo)}
label{display:block;font-size:14px;color:var(--suave)}
textarea{display:block;width:100%;margin-top:4px;font:inherit;font-size:15px;border:1px solid var(--linha);border-radius:6px;padding:8px;background:var(--fundo);color:var(--texto)}
textarea.falta{border-color:var(--erro)}
@media (max-width:600px){.botoes button{flex:1;min-width:0}.topo h1{font-size:15px}}
</style></head><body>
<div class="topo"><div class="linha"><h1>Revisão das respostas do LexIA</h1>
<span class="progresso" id="progresso"></span>
<span><input id="avaliador" placeholder="Seu nome" aria-label="Nome do avaliador">
<button type="button" id="exp-json">Exportar JSON</button> <button type="button" id="exp-csv">Exportar CSV</button></span></div>
<div class="barra"><i id="barra"></i></div></div>
<main>
<div class="instrucoes"><h2>Como avaliar</h2>
<p>São __TOTAL__ perguntas reais de usuários, com a resposta que o assistente daria e as fontes que ele usou. A data de referência das respostas é <b>__DATA__</b>.</p>
<ul>
<li><b>Aprovar</b>: a resposta está juridicamente correta, segura para o usuário e apoiada nas fontes citadas.</li>
<li><b>Reprovar</b>: há erro de direito, informação desatualizada (por exemplo, antes da Reforma de 2017 ou da EC 141/2026), norma inventada, fonte citada que não sustenta a afirmação ou orientação arriscada. Ao reprovar, diga o motivo na observação.</li>
<li>A resposta cita no máximo 2 fontes por decisão de projeto; isso não é motivo de reprovação. A falta de uma norma essencial, sim.</li>
<li>As marcações ficam salvas neste navegador. Ao terminar, digite seu nome, clique em <b>Exportar JSON</b> (ou CSV) e envie o arquivo baixado.</li>
</ul></div>
__CARTOES__
</main>
<script>
const CHAVE='__CHAVE__';let dados={};
try{dados=JSON.parse(localStorage.getItem(CHAVE)||'{}')}catch(e){}
const cartoes=[...document.querySelectorAll('.cartao')];
function salvar(){try{localStorage.setItem(CHAVE,JSON.stringify(dados))}catch(e){}atualizar()}
function atualizar(){let feitas=0;
  cartoes.forEach(c=>{const d=dados[c.dataset.id]||{};c.classList.toggle('aprovada',d.avaliacao==='aprovada');
    c.classList.toggle('reprovada',d.avaliacao==='reprovada');
    c.querySelectorAll('.botoes button').forEach(b=>b.classList.toggle('ativo',b.dataset.valor===d.avaliacao));
    c.querySelector('.estado').textContent=d.avaliacao==='aprovada'?'Aprovada':d.avaliacao==='reprovada'?'Reprovada':'';
    c.querySelector('textarea').classList.toggle('falta',d.avaliacao==='reprovada'&&!(d.observacao||'').trim());
    if(d.avaliacao)feitas++});
  document.getElementById('progresso').textContent=feitas+' de '+cartoes.length+' avaliadas';
  document.getElementById('barra').style.width=(100*feitas/cartoes.length)+'%'}
cartoes.forEach(c=>{const id=c.dataset.id,t=c.querySelector('textarea');t.value=(dados[id]||{}).observacao||'';
  c.querySelectorAll('.botoes button').forEach(b=>b.addEventListener('click',()=>{
    const d=dados[id]=dados[id]||{};d.avaliacao=d.avaliacao===b.dataset.valor?null:b.dataset.valor;d.quando=new Date().toISOString();salvar()}));
  t.addEventListener('input',()=>{const d=dados[id]=dados[id]||{};d.observacao=t.value;d.quando=new Date().toISOString();salvar()})});
const av=document.getElementById('avaliador');try{av.value=localStorage.getItem(CHAVE+':avaliador')||''}catch(e){}
av.addEventListener('input',()=>{try{localStorage.setItem(CHAVE+':avaliador',av.value)}catch(e){}});
function linhas(){return cartoes.map((c,i)=>{const d=dados[c.dataset.id]||{};
  return {numero:i+1,pergunta_id:c.dataset.id,avaliacao:d.avaliacao||'',observacao:d.observacao||'',quando:d.quando||''}})}
function conferir(){const l=linhas(),falta=l.filter(x=>!x.avaliacao).length,
  semMotivo=l.filter(x=>x.avaliacao==='reprovada'&&!x.observacao.trim()).length;
  if(!av.value.trim()){alert('Digite seu nome antes de exportar.');av.focus();return null}
  if((falta||semMotivo)&&!confirm((falta?falta+' resposta(s) sem avaliação. ':'')+(semMotivo?semMotivo+' reprovada(s) sem observação. ':'')+'Exportar mesmo assim?'))return null;
  return l}
function baixar(nome,conteudo,tipo){const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([conteudo],{type:tipo}));
  a.download=nome;document.body.appendChild(a);a.click();a.remove()}
const base=()=>'revisao_advogado_v3_5_'+av.value.trim().toLowerCase().normalize('NFD').replace(/[^a-z0-9]+/g,'_');
document.getElementById('exp-json').addEventListener('click',()=>{const l=conferir();if(!l)return;
  baixar(base()+'.json',JSON.stringify({versao:'v3.5',avaliador:av.value.trim(),exportado:new Date().toISOString(),avaliacoes:l},null,2),'application/json')});
document.getElementById('exp-csv').addEventListener('click',()=>{const l=conferir();if(!l)return;
  const q=v=>'"'+String(v).replace(/"/g,'""')+'"';
  const csv=['numero;pergunta_id;avaliacao;observacao;avaliador;quando'].concat(l.map(x=>[x.numero,x.pergunta_id,x.avaliacao,q(x.observacao),q(av.value.trim()),x.quando].join(';'))).join('\\r\\n');
  baixar(base()+'.csv','\\ufeff'+csv,'text/csv')});
atualizar();
</script></body></html>'''


def main():
    pedidos, finais = carregar()
    ordem, motivo = selecionar(pedidos, finais)
    data = finais[ordem[0]]['pedido']['data_atual']
    data_br = '/'.join(reversed(data.split('-')))
    cartoes = ''.join(cartao(n, pid, finais[pid]) for n, pid in enumerate(ordem, 1))
    html = (PAGINA.replace('__CARTOES__', cartoes).replace('__TOTAL__', str(len(ordem)))
            .replace('__DATA__', data_br).replace('__CHAVE__', CHAVE))
    DESTINO.mkdir(parents=True, exist_ok=True)
    (DESTINO / 'revisao_advogado_v3_5.html').write_text(html, encoding='utf-8')
    controle = [dict(numero=n, pergunta_id=pid, motivo_da_selecao=motivo[pid], origem=pedidos[pid].get('origem'),
                     tipo=pedidos[pid].get('tipo'), passada=finais[pid]['passada'], aprovada_pelo_validador=finais[pid]['aprovada'],
                     bloqueantes=finais[pid]['bloqueantes'], fontes=[f['unidade'] for f in finais[pid]['pedido']['fontes']])
                for n, pid in enumerate(ordem, 1)]
    (DESTINO / 'controle_v3_5.json').write_text(json.dumps(controle, indent=2, ensure_ascii=False), encoding='utf-8')
    grupos = {}
    for c in controle:
        grupos[c['motivo_da_selecao']] = grupos.get(c['motivo_da_selecao'], 0) + 1
    print(f'{len(ordem)} perguntas · por motivo: {grupos}')
    print('segunda passada:', sum(c['passada'] == 2 for c in controle), '· bloqueadas pelo validador:',
          [c['pergunta_id'] for c in controle if not c['aprovada_pelo_validador']])
    print('página:', (DESTINO / 'revisao_advogado_v3_5.html').relative_to(ROOT))


if __name__ == '__main__':
    main()
