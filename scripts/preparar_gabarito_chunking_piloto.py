"""Curadoria assistida por leitura: âncoras explícitas, nunca top-1 como gabarito."""
from pathlib import Path
import sys, json, re
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import pyarrow.parquet as pq
from src.jurisprudencia import audit, perguntas_csv, chunking_avancado as adv

def span(doc,start,end,after=0):
    def pattern(s):return r'\s+'.join(re.escape(x) for x in s.split())
    matches=list(re.finditer(pattern(start),doc['texto'][after:]))
    if len(matches)!=1:raise ValueError(f'Âncora inicial não única: {start}: {len(matches)}')
    a=after+matches[0].start(); b=re.search(pattern(end),doc['texto'][a:])
    if b is None:raise ValueError(f'Âncora final ausente: {end}')
    return adv.original_reference(doc,a,a+b.end())

def main():
    if (ROOT/'data/evaluation/jurisprudencia/protocolo_congelado.json').exists():
        raise RuntimeError('Gabarito de ajuste congelado; este gerador histórico não deve substituí-lo.')
    current=adv.base.load_questions(ROOT)
    if len(current)>8:raise RuntimeError('O conjunto já foi ampliado. Este gerador inicial não substitui os gabaritos atuais.')
    active=json.loads((ROOT/'reports/jurisprudencia/chunking_avancado/ativa.json').read_text())
    report=ROOT/active['pasta_relatorios'];manifest=json.loads((report/'manifesto_corpus.json').read_text())
    assert audit.hash_file(ROOT/manifest['arquivo'])==manifest['sha256']
    docs={r['registro_id']:dict(r,texto_principal_campo=r['campo_texto']) for r in pq.read_table(ROOT/manifest['arquivo']).to_pylist()}
    c=ROOT/'data/evaluation/jurisprudencia/curadoria_ajuste'
    for file in c.glob('candidatos*.jsonl'):
        for line in file.read_text(encoding='utf-8').splitlines():
            r=json.loads(line);r['texto_principal_campo']='inteiro_teor';docs[r['registro_id']]=r
    queries,_=perguntas_csv.load(ROOT);queries={q['query_id']:q for q in queries}
    splits=json.loads((report/'particoes_perguntas.json').read_text())
    held=[r['query_id'] for r in splits if r['particao']=='teste_final']
    hold=dict(seed=adv.SEED,particoes=splits,perguntas_reservadas=held,
              conteudo_reservado_sha256={i:adv.base.sha(json.dumps(queries[i],sort_keys=True,ensure_ascii=False)) for i in held},
              politica='Nenhuma busca, anotação ou codificação de consulta reservada no piloto.')
    hp=ROOT/'data/evaluation/jurisprudencia/reserva_piloto_congelada.json'
    if hp.exists():assert json.loads(hp.read_text(encoding='utf-8'))==hold
    else:audit.write_json(hp,hold)
    specifications=[
      ('001','001ebd82',[
        ('Assim, considerando os novos arranjos produtivos','na esteira do precedente desta Turma.'),
        ('Como consequência do conhecimento do recurso de revista, por violação dos artigos 1º, III','entender de direito.')],
       'Neste acórdão da Segunda Turma do TST, os requisitos dos arts. 2º e 3º foram reconhecidos na relação do motorista com a 99; o provimento determinou retorno à origem para os pedidos. Não é afirmação de vínculo automático de todo motorista.'),
      ('002','9421a32c',[
        ('De mais a mais, acrescento que o fundamento para se manter a decisão regional','Ante o exposto, nego provimento ao agravo.')],
       'No julgamento de 2020, o TST manteve o vínculo: contratação por PJ foi considerada fraude no caso concreto, com dependência e controle e manutenção das funções antes exercidas como empregado. O agravo foi desprovido.'),
      ('019','fb2e10bb',[
        ('Ab initio','encontrava-se extinto.'),
        ('No caso dos autos, a diferença salarial','Nega-se provimento.')],
       'O TRT17 manteve diferenças por equiparação, pois comprovadas identidade de funções e demais requisitos e não provada diferença de produtividade/perfeição técnica. O contrato terminou antes da Reforma; os critérios citados são da redação antiga do art. 461.'),
      ('020','04c7b5f7',[
        ('Sabe-se que a caracterização e classificação','método utilizado pelo perito".'),
        ('Portanto, cotejando o laudo pericial','exposição de grande parte do corpo do trabalhador (ID. 049f281 ).')],
       'O TRT17 considerou a perícia em conjunto com outras provas e reconheceu exposição a agentes químicos e insuficiência dos EPIs. A prova técnica é relevante, mas o juiz pode afastar suas conclusões motivadamente; não basta o nome do produto para presumir o resultado.'),
      ('023','feb3a8fb',[
        ('Em tal cenário, o marco para a contagem do prazo prescricional','Nego provimento ao recurso.')],
       'Nesse caso de pretensões condenatórias, o TRT10 contou dois anos da extinção contratual e manteve a prescrição: primeira ação mais de quatro anos depois. O acórdão diferencia pretensões puramente declaratórias; não se estende automaticamente a elas essa conclusão.'),
      ('003','002f6d39',[
        ('No caso dos autos, como relatado, os reclamados sustentam','(artigo 818, II, da CLT).'),
        ('Como se observa, os elementos dos autos','o que denota a subordinação.')],
       'O TRT17 utilizou depoimentos e circunstâncias de habitualidade e horário fixo para manter o vínculo rural sem registro. Admitida a prestação e alegado trabalho esporádico, os réus não provaram o fato impeditivo. Não é dispensa genérica de prova pelo trabalhador.'),
      ('004','00129016',[
        ('Além do mais, a empresa juntou apenas dois meses de cartões de ponto','prevalecendo a jornada da inicial se dele não se desincumbir".')],
       'Neste caso, a apresentação incompleta de controles com horários uniformes levou o TRT17 à invalidade dos cartões e à aplicação da distribuição de ônus da Súmula 338. A conclusão depende da obrigação de controle e das provas do caso.'),
      ('005','00129016',[
        ('Entendo que as alterações promovidas pela Lei 13.467/17','celebrados a partir de 11/11/2017.'),
        ('Assim, é devido','pagamento integral da hora intervalar parcialmente suprimida')],
       'Neste acórdão, o TRT17 entendeu inaplicáveis as alterações da Reforma ao contrato celebrado anteriormente e concedeu a hora intervalar integral. O contrato se estendeu após 2017: a fundamentação adotou a data de celebração, não só a data da prestação. Trata-se do entendimento desse julgamento, sem afirmar que seja a regra atual para todos os contratos.')]
    golden=[]
    for number,prefix,anchors,answer in specifications:
        qid='juris_'+number;assert qid not in held
        doc=next(d for ident,d in docs.items() if ident.startswith(prefix))
        refs=[span(doc,a,b) for a,b in anchors]
        # Controle do posicionamento: o segundo trecho de P01 é próprio mérito, após precedente citado.
        if number=='001':assert refs[1]['inicio']>48000
        golden.append(dict(query_id=qid,pergunta=queries[qid]['pergunta'],origem='jurisprudencia_real',
            alternativas_suporte=[refs],resposta_esperada=answer,
            curadoria=('Leitura assistida na partição de ajuste; complemento temporal de P05 acrescentado após a primeira comparação exploratória.'
                       if number=='005' else 'Leitura assistida do fundamento próprio e do resultado do acórdão; âncoras fixadas antes da primeira comparação densa.'),
            limite='Resposta circunscrita ao acórdão e ao regime temporal; offsets no documento integral protegido anterior ao chunking.'))
    adv.base.validate_questions(golden,docs)
    path=ROOT/'data/evaluation/jurisprudencia/perguntas_suporte.jsonl'
    content=''.join(json.dumps(q,ensure_ascii=False)+'\n' for q in golden)
    if path.exists() and path.read_text(encoding='utf-8')!=content:
        backup=c/('gabarito_anterior_'+audit.hash_file(path)+'.jsonl');backup.write_bytes(path.read_bytes())
    path.write_text(content,encoding='utf-8')
    audit.write_json(c/'manifesto_gabarito.json',dict(perguntas=len(golden),query_ids=[q['query_id'] for q in golden],
        arquivo=str(path.relative_to(ROOT)),sha256=audit.hash_file(path),espaco_offsets='documento_base_protegido',
        reserva_sha256=audit.hash_file(hp),pendentes_ajuste=[i for i in queries if i not in held and i not in {q['query_id'] for q in golden}],
        criterio='Intervalos que sustentam a resposta contextualizada; não equivalem a correção geral de respostas de LLM.'))
    print('Gabaritos validados:',len(golden),'Reserva:',len(held))

if __name__=='__main__':main()
