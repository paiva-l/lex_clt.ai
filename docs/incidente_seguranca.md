# Incidente de segurança com dados pessoais

Roteiro para quando algo der errado: vazamento, acesso indevido, chave exposta, servidor invadido, perda de dados. Base: LGPD, art. 48, e Resolução CD/ANPD nº 15/2024 (Regulamento de Comunicação de Incidente de Segurança). O advogado revisor precisa conferir este roteiro (ver [lgpd.md](lgpd.md), Pendências).

## Prazo: 3 dias úteis

Se o incidente pode trazer **risco ou dano relevante** às pessoas, a comunicação à ANPD e aos titulares sai em até **3 dias úteis** contados de quando se soube que ele afetou dados pessoais (Resolução 15/2024, art. 6º). Para calcular:

```
python scripts/prazo_incidente.py 2026-12-24T18:30
```

O script desconta fins de semana e feriados nacionais. Carnaval, Corpus Christi e feriados locais contam como dia útil, então o prazo calculado nunca passa do oficial.

Informação que ainda falta não segura a comunicação: manda-se o que se sabe no prazo e completa-se depois, dentro do prazo de complementação da Resolução.

## Passo a passo

1. **Conter (na hora):**
   - chave da API exposta: `python scripts/chaves_api.py revogar <id>`;
   - chave do LLM, do DataJud, do Gmail ou do banco exposta: trocar no provedor e no `.env.servico.local`, e reiniciar o serviço;
   - `LEXIA_CHAVE_FILA` ou `LEXIA_REDIS_SENHA` exposta: gerar outra (ver [lgpd.md](lgpd.md), "Segurança") e reiniciar serviço, Redis e worker. As leituras em andamento se perdem, e isso é aceitável;
   - servidor invadido: tirar da internet (regra de entrada da Oracle) antes de investigar.
2. **Anotar a hora em que se soube.** O prazo conta a partir dela.
3. **Avaliar** (Resolução 15/2024, art. 5º). O incidente é relevante quando pode afetar significativamente interesses e direitos das pessoas **e** tem pelo menos um destes:
   - dados sensíveis (saúde, por exemplo);
   - dados de crianças, adolescentes ou idosos;
   - dados financeiros, de autenticação ou protegidos por sigilo;
   - tratamento em larga escala.
4. **Se for relevante, comunicar em até 3 dias úteis:**
   - **À ANPD:** pelo formulário de comunicação de incidente no site da ANPD (gov.br/anpd).
   - **Às pessoas afetadas:** por e-mail a quem deixou contato num pedido do titular, e por um aviso fixo na página principal, porque a Lexo.AI não tem cadastro.
   - **O que a comunicação diz** (art. 48, § 1º):
     - o que aconteceu e quando;
     - quais dados foram afetados e de quantas pessoas, se der para saber;
     - os riscos;
     - as medidas de segurança que existiam;
     - o que foi feito para conter e reduzir os danos;
     - o que a pessoa pode fazer para se proteger;
     - o contato para dúvidas (o e-mail da Política).
5. **Registrar sempre**, mesmo quando não comunicar (art. 10). O registro fica guardado por **pelo menos 5 anos** e traz:
   - data do conhecimento;
   - descrição geral, natureza e categoria dos dados afetados;
   - número de pessoas afetadas;
   - avaliação do risco;
   - medidas tomadas;
   - se houve comunicação e, se não houve, por quê.

   O registro **não vai para o Git** (o repositório é público). Ele fica junto dos pedidos do titular: e-mail para o contato de privacidade com o assunto `[Lexo.AI incidente]`. A poda de 90 dias não pega esse assunto.

## O que já reduz o impacto

Ver [lgpd.md](lgpd.md), "Segurança":
- sem cadastro, sem texto de pergunta gravado e sem IP gravado;
- documentos cifrados na fila e só na memória;
- chaves da API guardadas só como hash;
- cada leitura presa a quem a enviou.

Um vazamento do banco expõe só aprovações: um código sorteado, a versão dos textos e as finalidades.
