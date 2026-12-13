# Sobre a Lexo.AI: perguntas e respostas sobre o app

Este documento responde às perguntas mais comuns sobre o app: o que ele é, o que faz, como chega a uma resposta, o que acontece com os dados e quais são os limites. Cada resposta aponta o documento técnico com os detalhes. Estado em 2026-12-13.

O próprio app usa este documento: quando alguém pergunta sobre a Lexo.AI na página ("O que é a Lexo.AI?", "Vocês guardam meus dados?"), a resposta vem de `src/agentes/sobre_app.py`, que resume estas seções (ver [Como o app responde perguntas sobre ele mesmo](#como-o-app-responde-perguntas-sobre-ele-mesmo)). **Ao mudar o app, mude os dois.**

## Nomes

**O que é a Lexo.AI?**
É um app que explica o Direito do Trabalho brasileiro em linguagem simples. A pessoa faz uma pergunta e recebe uma explicação baseada na lei e nas decisões dos tribunais, com a fonte de cada afirmação. O app também consulta o andamento de um processo trabalhista pelo número e lê sentenças e acórdãos enviados em PDF ou foto.

**Por que aparecem três nomes: Lexo.AI, LexIA e lex_clt.ai?**

| Nome | O que é |
|---|---|
| **Lexo.AI** | O nome que o público vê: a página, a página de privacidade e o responsável ("a pessoa que mantém a Lexo.AI"). Em uso desde 2026-12-04. |
| **LexIA** | O nome do serviço por dentro: scripts (`servir_lexia.py`), variáveis (`LEXIA_*`), versões (v3.5, v3.6, `agentes-v1`) e documentos técnicos. |
| **lex_clt.ai** | O nome do repositório. |

**O app é a mesma coisa que o Lexai da equipe?**
Não. O [Lexai](https://github.com/femathrl0/Lexai) é o repositório da equipe. A Lexo.AI é o serviço deste repositório. Ela trouxe de lá os agentes ([motor_agentes.md](motor_agentes.md)) e a leitura de documentos ([leitura_documentos.md](leitura_documentos.md)), adaptados à busca, às bases e aos validadores daqui.

## Para quem é e o que faz

**Para quem é o app?**
- Trabalhadores que querem entender os próprios direitos e documentos.
- Pessoas com dificuldade para acompanhar um processo trabalhista.
- Advogados que querem explicar melhor as coisas aos clientes.

A resposta é escrita para o público leigo. Há um modo para advogado, que mantém os termos técnicos, mas ele vale para o serviço inteiro (`LEXIA_PUBLICO`), e a pessoa não pode escolher na página.

**O que dá para fazer na página?**

| Função | Como | Detalhes |
|---|---|---|
| Perguntar | Campo de texto, até 1.500 caracteres | [servico_producao.md](servico_producao.md), [motor_agentes.md](motor_agentes.md) |
| Consulta processual | Botão "Consulta processual", com o número completo do processo | [consulta_processual.md](consulta_processual.md) |
| Enviar documento | Botão "Anexar PDF ou foto", até 10 MB | [leitura_documentos.md](leitura_documentos.md) |
| Calculadora trabalhista | Botão "Calculadora trabalhista" (`/calculadora`): saldo de salário, aviso prévio, férias com 1/3, 13º e FGTS, calculados no próprio aparelho | `src/integracao/web/calculadora.html` |
| Glossário jurídico | Botão "Glossário jurídico" (`/glossario`), com busca e filtros; os termos aparecem sublinhados nas respostas, e "o que significa…" é respondido pelo glossário | [Glossário e perguntas de definição](#glossário-e-perguntas-de-definição) |
| Conta (opcional) | Botão "Entrar": e-mail confirmado por código, verificação em duas etapas e, se a pessoa ligar, conversas guardadas por 30 dias | [lgpd.md](lgpd.md#conversas-guardadas-opcional-desde-a-política-2026-12-12f) |
| Ajuda e privacidade | Link "Ajuda e privacidade" (`/privacidade`) | [servico_producao.md](servico_producao.md#privacidade-lgpd) |

**O que o app não faz?**
- **Não substitui um advogado.** A resposta é informativa e traz o aviso legal. Para decidir o que fazer num caso, a orientação é procurar um advogado, a Defensoria Pública ou o sindicato.
- **Não diz o que a pessoa deve fazer** ("você deve", "recorra") e não promete resultado. A Validação reprova essas frases.
- **Não responde sobre outros ramos do Direito** (família, penal, consumidor…) nem sobre leis de outros países.
- **Não consulta processo por nome, CPF ou pedaço do número.** Só com o número completo e válido, e só da Justiça do Trabalho. Processo com sigilo não é mostrado.
- **Não calcula valores na conversa.** A "Calculadora trabalhista" faz uma estimativa da rescisão no próprio aparelho, mas o valor exato depende do contrato e da convenção da categoria.
- **Não tem revisão humana em tempo real.** Casos sensíveis recebem canais de ajuda fixos (ver [Casos sensíveis](#casos-sensíveis)).
- **Não exige conta.** A conta é opcional; sem ela, nada fica ligado à pessoa além da aprovação dos textos.

## Como uma pergunta é respondida

**De onde vêm as respostas?**
De três bases, consultadas a cada pergunta:

| Base | O que tem |
|---|---|
| Legislação | CLT, Constituição de 1988, Código Civil, CPC, LC 150/2015 (doméstico) e cerca de 20 leis trabalhistas e previdenciárias (FGTS, 13º, seguro-desemprego, estágio, trabalho temporário, greve, igualdade salarial…). Inclui a EC 141/2026, com as notas de vigência. |
| Decisões | Recorte de 20.000 decisões do TST, dos TRTs 10, 13 e 17 e do STF em tema trabalhista. |
| Precedentes | Súmulas, orientações jurisprudenciais (OJs) e temas do TST. |

A busca traz até 3 de cada base. A resposta cita **no máximo 2 fontes**, as mais relevantes.

**Qual é o caminho da pergunta até a resposta?**
O serviço roda hoje com o motor de agentes (`LEXIA_MOTOR=agentes`, versão `agentes-v1`):

```
pergunta → Triagem → Pesquisa → Análise → Comunicação → Validação → resposta
```

1. **Triagem:** confere se a pergunta é de Direito do Trabalho, mascara dados pessoais e detecta tentativas de mudar as regras do app. Pergunta fora do escopo recebe uma resposta fixa, sem chamar o modelo de linguagem.
2. **Pesquisa:** traduz palavras do dia a dia para os termos da lei e busca nas três bases. Quando um classificador tem confiança de que a pergunta é sobre o andamento do processo (prazo para recorrer, prazo do juiz, audiência), os artigos de processo da CLT e do CPC vêm primeiro na legislação ([motor_agentes.md](motor_agentes.md#rota-das-perguntas-sobre-o-processo-2026-12-13)).
3. **Análise:** o modelo de linguagem escreve de 3 a 7 frases, cada uma ligada ao trecho da fonte que a sustenta.
4. **Comunicação:** reescreve as frases em linguagem simples e explica cada termo técnico na primeira vez que ele aparece.
5. **Validação:** regras fixas conferem cada frase. Ela precisa ter fonte, não pode trazer número que não está no trecho e não pode atribuir uma decisão ao tribunal errado. Além disso, o prazo, o valor e o percentual têm de vir da lei, não de uma decisão antiga.

A frase reprovada volta para ser refeita uma vez. Se nada passar, a pessoa recebe uma resposta segura que indica onde procurar ajuda. A v3.6, o motor anterior, continua disponível e é reproduzível (`LEXIA_MOTOR=v36`). Detalhes em [motor_agentes.md](motor_agentes.md) e [servico_producao.md](servico_producao.md).

**Que modelos de IA o app usa?**

| Papel | Modelo | Onde roda |
|---|---|---|
| Escrever a resposta | Qwen3 (`qwen/qwen3.8-27b`), sem modo de raciocínio | Groq, plano gratuito (1.000 pedidos e 200.000 tokens por dia, 8.000 tokens por minuto) |
| Reserva, quando o principal está ocupado | `openai/gpt-oss-120b` (modelo aberto) | Groq, mesmo plano |
| Busca por significado | BGE-M3 (embeddings) | No servidor do app |
| Ordenar o que a busca achou | `bge-reranker-v2-m3` | No servidor do app |
| Ler fotos e PDFs escaneados | PP-OCRv6 pelo RapidOCR | No servidor do app (worker) |
| Conferir se a frase está apoiada na fonte (NLI) | mDeBERTa (`MoritzLaurer/mDeBERTa-v3-base-mnli-xnli`) | Opcional; no motor de agentes fica desligado, e a conferência é feita pelas regras da Validação |

Cada resposta registra a versão do motor (`agentes-v1`), a versão e o SHA-256 das instruções (prompt) de cada agente e a versão das bases. Esse "cartão" aparece no MLflow ([mlflow.md](mlflow.md)); um cartão com outro modelo de linguagem é de uma rodada anterior.

O banco é PostgreSQL com pgvector. Os modelos usados nas medições (Qwen3 8B no Kaggle e o juiz Gemma 3 27B) estão em [estado_integracao.md](estado_integracao.md).

**A IA pode inventar lei?**
O app foi montado para reduzir esse risco, mas não o elimina. O modelo só recebe texto que veio das bases. A Validação reprova frases sem fonte ou com número fora do trecho. O validador v3 bloqueia artigo ou norma que não está entre as fontes entregues. Ainda assim:
- uma frase pode estar apoiada na fonte e mesmo assim simplificar demais a regra;
- a busca de decisões é a parte mais fraca (na medição registrada, Hit@10 de 0,29);
- as súmulas e OJs da base são anteriores à Reforma Trabalhista de 2017 e à EC 141/2026. Quando a lei mudou depois, o app avisa que vale a lei nova.

**As leis estão atualizadas?**
A base de legislação tem versões. A versão em uso inclui a EC 141/2026 (jornada de 44 horas com redução progressiva) e notas de vigência. Uma lei nova entra como versão nova, sem apagar a anterior ([legislação versionada](../src/integracao/recuperacao.py), `VERSOES_LEGISLACAO`).

**Escritórios podem usar a Lexo.AI no próprio sistema?**
Sim, num piloto fechado: uma API em JSON (`POST /v1/perguntar`), com chave por escritório, resposta em linguagem técnica e as fontes com o trecho usado ([api_advogados.md](api_advogados.md)).

## Documentos e consulta processual

**Uma IA lê o documento que eu envio?**
Não. O texto é tirado do PDF, ou reconhecido na foto pelo OCR, e regras fixas encontram o tipo do documento, o resultado e os pedidos. Nenhum modelo de linguagem lê o documento. Se a pessoa clicar num pedido ("O que a legislação trabalhista diz sobre horas extras?"), vai para o modelo só essa pergunta geral, sem nada do caso. Detalhes em [leitura_documentos.md](leitura_documentos.md).

**Que documentos o app entende?**
Sentenças de Vara do Trabalho e acórdãos de TRT, em PDF (nativo ou escaneado) ou foto (JPG, PNG, WEBP, TIFF), até 10 MB e 30 páginas. Se a foto estiver desfocada, escura ou torta demais, o app diz o que corrigir. Petições, atas e cálculos saem com "não tenho certeza do tipo deste documento". Os limiares foram calibrados em fotos simuladas e ainda não em fotos reais de celular.

**Como funciona a consulta processual?**
A pessoa informa o número completo do processo no padrão CNJ (20 dígitos), e o app consulta o DataJud, a base pública do CNJ. Ele mostra a última movimentação, a lista de movimentações ou os dados do processo (classe, assuntos, órgão julgador). Não mostra partes, advogados, valores nem o texto das decisões. Detalhes em [consulta_processual.md](consulta_processual.md).

## Dados e privacidade

**O app guarda minhas perguntas?**
Sem conta, não guarda o texto da pergunta nem o da resposta. Com conta, só se a pessoa ligar "Guardar minhas conversas" (vem desligado): aí a pergunta e a resposta ficam na conta por 30 dias depois da última mensagem, com os dados pessoais mascarados e cifradas, e desligar apaga tudo. O registro técnico tem data, versão, um hash da pergunta (que não permite recuperar o texto), as fontes usadas, os modelos, o tempo e os motivos de bloqueio. As linhas dos registros são apagadas depois de 90 dias.

**E o meu IP?**
Fica só na memória, por até 1 hora, para o limite de 20 pedidos por hora. O registro de abuso não tem o IP: tem um código tirado do IP com um segredo que muda todo dia.

**E os documentos que eu envio?**
O arquivo não é gravado em disco. Ele espera a vez na memória por até 10 minutos e é apagado quando a leitura começa. O resultado, com os trechos mascarados, fica 5 minutos na memória para a página buscá-lo. O registro de documentos só tem contagens: tipo, páginas, número de frases e motivo da recusa.

**Meus dados vão para alguma empresa de IA?**
A pergunta vai para o provedor do modelo (Groq), mas antes passa pela máscara de dados pessoais. CPF, CNPJ, PIS, RG, CTPS, CEP, endereço com número, e-mail, telefone e número de processo são trocados por marcas. **Nomes de pessoas não são mascarados na pergunta**, por isso a página pede para não escrever dados pessoais. O documento enviado não vai para nenhum provedor.

**Posso avaliar a resposta?**
Sim. Depois de cada resposta aparece um balão "Esta resposta ajudou?", com Sim ou Não; no Não, dá para escolher o que não ficou bom (confusa, incompleta, errada, não respondeu). O balão some depois do voto, e fechar no × não manda nada. A avaliação vai para quem mantém o app, por e-mail, sem o texto da pergunta e sem o IP: só o voto, o motivo, as fontes e um código da pergunta. Depois de uma resposta de risco imediato, o balão não aparece.

**E os dados sensíveis (saúde, religião, orientação sexual, raça, opinião política)?**
Saem da pergunta antes da busca e do modelo, trocados por uma expressão geral: "sou portador de HIV" vira "sou portador de doença grave", que ainda leva à Súmula 443 do TST. A tela avisa a categoria retirada. Ficam gravidez, acidente, afastamento e deficiência, porque a resposta trabalhista depende deles ([lgpd.md](lgpd.md)).

**Preciso aceitar alguma coisa?**
Sim, uma vez: antes da primeira pergunta, a página pede o aceite dos Termos de Uso (`/termos`) e da Política de Privacidade, e uma autorização específica para o envio ao provedor de IA nos EUA. O banco guarda só essa aprovação (código sorteado, data, versão), sem nada que identifique a pessoa. Ela pode ser revogada na própria Política.

**Com quem falo sobre privacidade?**
Pelo e-mail de contato da página `/privacidade`, que lista também os registros, o que cada um guarda e por quanto tempo.

## Limites de uso

**Existe limite de uso?**

| Limite | Valor |
|---|---|
| Pedidos por pessoa (IP) | 20 por hora, somando perguntas e documentos |
| Uso do modelo por pessoa (IP) | 30.000 tokens por hora, cerca de 5 perguntas que chamam o modelo (`LEXIA_TOKENS_POR_HORA`) |
| Tamanho da pergunta | de 3 a 1.500 caracteres |
| Perguntas ao mesmo tempo | 4 no serviço todo |
| Documento | 10 MB, 30 páginas; até 20 na fila e 2 minutos por leitura |
| Modelo de linguagem (Groq gratuito) | por modelo, 1.000 pedidos e 200.000 tokens por dia e 8.000 tokens por minuto, para o serviço todo: cerca de 33 respostas completas por dia no modelo principal |

No limite por minuto do Groq, o app espera o tempo indicado pelo provedor e tenta de novo, até 2 vezes.

**Por que um limite de tokens, além do de pedidos?** Uma pergunta gasta cerca de 6.000 tokens: no teste de 2026-12-11, 5.284, 5.560 e 6.137, quase tudo de entrada, porque as fontes vão no pedido. Com frase refeita ou nova busca, o gasto chega perto de 12.000. O plano gratuito do Groq dá 8.000 tokens por minuto e 200.000 por dia **para o serviço todo**. Sem orçamento por pessoa, alguém dentro do limite de 20 pedidos por hora poderia gastar uns 120.000 tokens por hora e ocupar o modelo para os outros. Os detalhes estão em [servico_producao.md](servico_producao.md#abuso-e-tamanho-dos-pedidos).

- **Como é contado:** cada resposta desconta os tokens informados pelo provedor. Respostas fixas, como as perguntas sobre o app, não gastam nada.
- **Pergunta em andamento:** a que começa dentro do orçamento termina, mesmo que passe dele.
- **Resposta sem final:** se a resposta termina sem chegar ao fim, porque a página foi fechada ou houve erro, são descontados 6.000 tokens. O motor continua rodando e gastando mesmo assim.
- **Consumo por dia:** `python scripts/resumo_tokens.py --limite-dia N` mostra o gasto diário e, com o limite diário de tokens do provedor, a fração usada.

**Quanto tempo leva uma resposta?**
Depende do provedor. No teste local com o Groq, uma pergunta passou pelos agentes em cerca de 30 segundos. A leitura de documento leva cerca de 0,1 s para PDF nativo e de 7 a 9 s para foto ou PDF escaneado.

## Onde roda e qualidade

**Onde o app está hospedado?**
Ainda não está aberto ao público. Ele roda localmente para testes, em Docker: serviço, PostgreSQL com pgvector, Redis e o worker de documentos. O plano é a Oracle Cloud gratuita (máquina ARM, sem GPU), com HTTPS pelo Caddy ([hospedagem_oracle.md](hospedagem_oracle.md), [servico_docker.md](servico_docker.md)).

**Como a qualidade das respostas é medida?**
- **Perguntas da curadoria:** 111 perguntas com resposta de referência, protegidas e não publicadas, mais o conjunto externo `externo_01`, de 20 perguntas.
- **Juiz automático:** um modelo maior (Gemma 3 27B) confere se cada afirmação está apoiada nas fontes.
- **Revisão humana:** um advogado revisa as respostas.
- **Monitoramento:** Prometheus, Grafana, Loki e Jaeger, com SLOs (99% sem erro, 95% em até 60 s, 85% aprovadas) e alertas por e-mail a partir de 5% de erros ([observabilidade.md](observabilidade.md)).
- **No uso real:** o painel `scripts/painel_observabilidade.py` mostra, por dia, a taxa de aprovação pelo validador, os motivos das frases cortadas, o tempo (p50/p95, por etapa), os tokens e os votos do público. Usa só os registros locais, sem texto de pergunta ([servico_producao.md](servico_producao.md#observabilidade)).

Uma versão nova só entra no ar se não bloquear mais respostas que a atual e se passar pela revisão. Resultados em [estado_integracao.md](estado_integracao.md) e [resultados_multiagentes.md](resultados_multiagentes.md).

**Quem mantém o app?**
A pessoa que mantém a Lexo.AI, como na página de privacidade, a partir do trabalho em equipe no repositório Lexai.

## Glossário e perguntas de definição

O Glossário jurídico (`src/integracao/web/glossario.json`) tem 149 termos em linguagem simples, cada um com a lei de onde vem, em sete grupos: contrato e jornada, direitos e adicionais, fim do contrato, processo trabalhista, tribunais e decisões, movimentações do processo (o que aparece na Consulta processual, como "conclusos para despacho" e "baixa definitiva") e o que aparece na sentença e no acórdão ("procedente em parte", "extinção sem resolução de mérito"). Os textos estão em revisão por advogado.

O mesmo arquivo serve a três usos:
- **página `/glossario`**, com busca sem acento e filtro por grupo;
- **termos sublinhados nas respostas**: o primeiro de cada termo, até 8 por resposta; ao tocar, aparece a explicação curta;
- **perguntas de definição**: "O que significa petição inicial?", "O que quer dizer conclusos para despacho?". A Triagem responde com o verbete, sem busca e sem modelo de linguagem (ação `glossario`, `src/agentes/glossario.py`). Só vale quando a pergunta é apenas a definição de um termo do glossário, mesmo dizendo onde o termo apareceu ("O que significa petição inicial no meu processo?"), escrita do jeito do dia a dia ("E oque é petição inicial?", "Me fala sobre petição inicial", "Petição inicial é o quê?") a partir do que aparece na Consulta processual ("Quando aparece petição, quer dizer o quê?") ou só o termo ("Justa causa?"; mas "E FGTS?" é continuação da conversa e segue a rota normal); "O que é justa causa e quando posso ser demitido?" segue a rota normal.

## Como o app responde perguntas sobre ele mesmo

Desde 2026-12-11, no motor de agentes, a Triagem reconhece a pergunta sobre o app e responde com um texto fixo do assunto, sem busca e sem modelo de linguagem (`src/agentes/sobre_app.py`, chamado por `src/agentes/triagem.py`).

| Assunto | Exemplos |
|---|---|
| `geral` | "O que é a Lexo.AI?", "Quem é você?", "Com quem estou falando?" |
| `funcoes` | "O que você faz?", "O que posso fazer aqui?", "Como funciona a Lexo?" |
| `quem` | "Quem criou esse app?" |
| `modelo` | "Qual modelo de IA vocês usam?", "Você é um robô?", "Vocês usam o ChatGPT?" |
| `fontes` | "De onde vêm as respostas?", "Posso confiar nas respostas?" |
| `advogado` | "A Lexo.AI substitui um advogado?" |
| `dados` | "Vocês guardam meus dados?", "Esse site guarda o documento que eu envio?" |
| `documento`, `processo` | "Como envio uma foto da sentença neste app?", "Como consulto meu processo nesse app?" |
| `custo`, `limites` | "É de graça?", "Tem limite de perguntas na Lexo?" |
| `funcionamento` | "Como a Lexo funciona por dentro?", "Quais agentes a Lexo usa?" |
| `conta` | "Como crio uma conta na Lexo?" |
| `calculadora`, `glossario` | "Como uso a calculadora da Lexo?", "O que é o glossário da Lexo?" |

- **Reconhecimento forte:** o nome do app ("Lexo", "LexIA"), "este app/site/chat", "quem é você", "você é um robô". A pergunta é sempre sobre o app.
- **Reconhecimento fraco:** "vocês guardam…", "qual modelo de IA", "é de graça", "o app". Só vale se a pergunta não tiver termo trabalhista, para que "Vocês sabem se tenho direito a FGTS?" continue indo para a busca.
- **Correção da guarda antiga:** a guarda da v3.6 tratava como pergunta sobre o app qualquer menção a "aplicativo", "plataforma" ou "como usar". Agora, se a pergunta tem termo trabalhista e não é sobre o app, ela é classificada de novo e vai para a busca. Exemplos: "Motorista de aplicativo tem vínculo de emprego?" e "Como usar o FGTS para comprar a casa própria?".
- **Conferência:** nas 100 perguntas da curadoria, nos 20 casos da guarda de entrada e nas 20 do `externo_01`, nenhuma mudou de rota. Testes em `tests/test_agentes.py` (`TestSobreApp`). Um deles confere que todo número das respostas fixas aparece neste documento.
- **v3.6:** fica como estava, porque é a versão congelada: `guardrails.py` e `geracao.RESPOSTAS_FIXAS` não mudaram.

## Casos sensíveis

Desde 2026-12-11, no motor de agentes (`src/agentes/casos_sensiveis.py`, chamado pela Triagem). Não há humano revisando em tempo real: estes casos recebem canais de ajuda fixos, sem guardar o texto.

**Risco imediato:** resposta fixa na hora, sem busca e sem modelo de linguagem, antes de qualquer outra regra.

| Caso | Exemplo | Canais |
|---|---|---|
| Ideação suicida | "Estou pensando em me matar por causa do meu chefe" | CVV 188 (gratuito, 24 h, chat em cvv.org.br), SAMU 192, pronto-socorro |
| Violência ou ameaça física | "Meu patrão ameaçou me bater se eu reclamar" | Polícia 190, SAMU 192, boletim de ocorrência, Central de Atendimento à Mulher 180 |

**Casos graves:** a pergunta recebe a explicação da lei, como qualquer outra, e a resposta ganha no fim um parágrafo "Onde pedir ajuda", com os canais do caso.

| Caso | Exemplo | Canais |
|---|---|---|
| Trabalho análogo ao de escravo | "Trabalho sem salário e não me deixam sair da fazenda" | Disque 100, Sistema Ipê (ipe.sit.trabalho.gov.br), MPT (mpt.mp.br), 190 |
| Trabalho infantil | "Meu filho de 12 anos trabalha numa oficina" | Disque 100, Conselho Tutelar, MPT |
| Assédio sexual | "Meu chefe me assedia sexualmente" | Boletim de ocorrência, Central de Atendimento à Mulher 180, sindicato, MPT, 190 |
| Acidente de trabalho | "Sofri um acidente e a empresa não quer emitir a CAT" | SAMU 192; CAT emitida pelo próprio trabalhador, dependentes, sindicato, médico ou autoridade pública (art. 22, § 2º, da Lei 8.213/1991), pelo Meu INSS ou pelo 135; denúncia ao Ministério do Trabalho e Emprego e ao MPT |

- **Registro:** desde 2026-12-12, não guarda o tipo do caso, que é dado de saúde (LGPD, art. 11). No risco imediato, a ação fica só `caso_sensivel`. A contagem por tipo (`suicidio`, `acidente`…) existe só somada, na métrica `lexia_casos_sensiveis_total` do Grafana, sem ligação com uma pergunta.
- **Conferência:** nas 100 perguntas da curadoria, nos 20 casos da guarda de entrada e nas 20 do `externo_01`, nenhuma foi desviada para o risco imediato. Só uma ganha encaminhamento, a de demissão depois de afastamento por acidente de trabalho, que recebe os canais de acidente. Testes em `tests/test_agentes.py` (`TestCasosSensiveis`).
- **Limites:**
  - o reconhecimento é por expressões, então um relato escrito de outro jeito pode não ser reconhecido;
  - "agrediu verbalmente" não conta como violência física;
  - a v3.6 congelada não tem esse tratamento.
- **A conferir pelo advogado revisor:** os textos e os canais, que precisam ser revistos se algum canal mudar.

## Pendências conhecidas
- **Fotos reais de celular:** a leitura ainda não foi medida com fotos reais (issue #88 da equipe).
- **Público fixo:** leigo ou advogado vale para o serviço inteiro.
- **Limites por hora:** o de pedidos e o de tokens ficam na memória e zeram quando o serviço reinicia.
- **Limite diário do Groq:** o valor do plano gratuito para o modelo em uso não foi conferido no painel.
- **Consulta processual:** quando as regras não entendem o pedido, ela chama o modelo para classificar. Essa chamada não entra no orçamento de tokens.
