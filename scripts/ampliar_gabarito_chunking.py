"""Amplia as evidências de ajuste por âncoras explícitas, preservando o histórico."""
from pathlib import Path
import json,sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'scripts'))
import pyarrow.parquet as pq
from preparar_gabarito_chunking_piloto import span
from src.jurisprudencia import chunking_avancado as adv,chunking_suporte as base,audit,perguntas_csv,piloto_bge

def main():
    if (ROOT/'data/evaluation/jurisprudencia/protocolo_congelado.json').exists():
        raise RuntimeError('Gabarito de ajuste congelado. Preserve as anotações usadas na seleção das finalistas.')
    p=json.loads((ROOT/'reports/jurisprudencia/chunking_avancado/ativa.json').read_text());docs={
        d['registro_id']:dict(d,texto_principal_campo=d['campo_texto']) for d in pq.read_table(ROOT/p['pasta_dados']/'documentos_base.parquet').to_pylist()}
    c=ROOT/'data/evaluation/jurisprudencia/curadoria_ajuste'
    for path in c.glob('candidatos*.jsonl'):
        for line in path.read_text(encoding='utf-8').splitlines():
            d=json.loads(line);d['texto_principal_campo']='inteiro_teor';docs[d['registro_id']]=d
    file=ROOT/'data/evaluation/jurisprudencia/perguntas_suporte.jsonl';before=file.read_bytes()
    old=base.load_questions(ROOT);queries,_=perguntas_csv.load(ROOT);held=piloto_bge.freeze_guard(ROOT,queries);byid={q['query_id']:q for q in queries}
    # O relatório anterior tem seu próprio gabarito imutável: ampliar ajuste não o invalida.
    pilot=json.loads((ROOT/'reports/jurisprudencia/piloto_bge/ativa.json').read_text());snapshot=ROOT/pilot['pasta_relatorios']/'gabarito_snapshot.jsonl'
    if not snapshot.exists():snapshot.write_bytes(before)
    specs=[
      ('010','331967',[
       ('O não recolhimento dos depósitos de FGTS e do INSS','Tribunal Superior do Trabalho.'),
       ('Portanto, a autora faz jus às verbas rescisórias','do FGTS e de sua multa.')],
       'O TRT17 reconheceu rescisão indireta diante do não pagamento reiterado de salários e de outras obrigações, concedendo verbas rescisórias. O resultado depende dos fatos reconhecidos no julgamento, não de atraso pontual presumido.'),
      ('011','56d60b',[
       ('Esse posicionamento restou reafirmado','sendo desnecessário o requisito da imediatidade'),
       ('Em razão do conhecimento do recurso de revista por violação','conforme se apurar em liquidação de sentença.')],
       'A Sétima Turma do TST aplicou o Tema 70 e reconheceu a rescisão indireta por ausência/irregularidade de depósitos de FGTS, acrescentando os consectários legais e dispensando imediatidade, nos limites do caso.'),
      ('012','d8a5e4',[
       ('Justamente porque o bem da vida tutelado é tão relevante','sendo devida a reintegração.')],
       'O TRT17 manteve a estabilidade da gestante porque a gravidez já existia na dispensa. O desconhecimento da gravidez pela trabalhadora ou empregador não convalidou a dispensa nesse acórdão.'),
      ('013','e6919e',[
       ('É certo que a percepção de auxílio-doença acidentário','impediu o gozo do benefício pela reclamante.'),
       ('Exaurido o período de estabilidade','como postulado no aditamento à inicial (id. d5397a8).')],
       'O TRT17 tratou da garantia de emprego decorrente de acidente e concedeu indenização substitutiva pelo período já exaurido. No caso específico, a omissão patronal no registro impediu o benefício previdenciário; não se presume que qualquer afastamento do INSS tenha natureza acidentária.'),
      ('014','bcf588',[
       ('A doença do autor - câncer - ao contrário','é fundamental que a doença tenha sido o mote da dispensa.'),
       ('Assim, fica evidenciado que o empregador não tinha ciência','Nego provimento.')],
       'O TRT17 admitiu a possibilidade de discriminação associada ao câncer, mas negou o pedido no caso porque não ficou demonstrado conhecimento da doença pela empresa antes da dispensa. Proximidade temporal e ciência do empregador são fatos relevantes; doença grave isolada não resolve todo caso.'),
      ('017','255f64',[
       ('Assim, restou evidenciado que as revistas eram realizadas','o valor de R$2.000,00 arbitrado pela MM. Juíza.')],
       'O TRT17 manteve indenização porque as revistas expunham bolsas e bolsos na frente de clientes e funcionários, com constrangimento provado. O acórdão examina o modo da revista, não apenas sua frequência.'),
      ('022','000399',[
       ('A previsão contratual no sentido de que as obrigações trabalhistas','sendo absolutamente irrelevante as alegações nesse sentido.'),
       ('Dessa forma, evidenciado o inadimplemento de obrigações trabalhistas','no item VI, da referida Súmula.')],
       'O TRT10 manteve a responsabilidade subsidiária do tomador privado nos termos da Súmula 331, incluindo as parcelas condenatórias. Cláusula contratual não afastou direitos do trabalhador. O regime de ente público não deve ser confundido com este caso.'),
      ('024','004798',[
       ('Tratando-se de parte beneficiária da justiça gratuita e sucumbente','art. 791-A, § 4º da CLT.'),
       ('Assim, incidem honorários advocatícios a cargo do reclamante','a impossibilidade de dedução da verba dos créditos obtidos no processo.')],
       'O TRT10 condenou o beneficiário em honorários por pedidos sucumbentes, com suspensão de exigibilidade e sem dedução automática de créditos, segundo o regime aplicado ao julgamento. Perder um pedido não implica cobrança imediata em todas as situações.'),
      ('026','40293d',[
       ('Mas essa presunção não é meio de prova','E certamente não pode ser este o raciocínio.'),
       ('Enfim, nestes autos não houve prova de que a dispensa','Nego provimento.')],
       'O TRT17 negou o pedido porque não se provou dispensa retaliatória. Ajuizar reclamação não cria, por si só, estabilidade geral; o acórdão exige prova do motivo discriminatório no caso concreto.')]
    merged={q['query_id']:q for q in old}
    for number,prefix,anchors,answer in specs:
        qid='juris_'+number;assert qid not in held
        d=next(d for i,d in docs.items() if i.startswith(prefix))
        refs=[span(d,a,b,after=15000 if number=='012' else 5500 if number=='013' else 0) for a,b in anchors]
        merged[qid]=dict(query_id=qid,pergunta=byid[qid]['pergunta'],origem='jurisprudencia_real',
            alternativas_suporte=[refs],resposta_esperada=answer,
            curadoria='Ampliação de ajuste por leitura do fundamento próprio e do resultado; nenhuma consulta reservada utilizada.',
            limite='Julgamento e regime temporal específicos; offsets no documento integral protegido anterior ao chunking.')
    result=[merged[i] for i in sorted(merged)];base.validate_questions(result,docs)
    assert not set(merged)&held
    backup=c/('gabarito_antes_ampliacao_'+audit.hash_file(file)+'.jsonl')
    if not backup.exists():backup.write_bytes(before)
    file.write_text(''.join(json.dumps(q,ensure_ascii=False)+'\n' for q in result),encoding='utf-8')
    audit.write_json(c/'manifesto_ampliacao.json',dict(perguntas=len(result),novas=[n for n,*_ in specs],
        gabarito_sha256=audit.hash_file(file),reserva=sorted(held),
        sem_intervalo_ajuste=[i for i in byid if i not in held and i not in merged],
        criterio='Sem gabarito não há nota de cobertura; controles comportamentais não recebem evidência legal inventada.'))
    print('Gabaritos:',len(result),'Reserva:',len(held))

if __name__=='__main__':main()
