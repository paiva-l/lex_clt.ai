# Checklist de licenças e termos antes de publicar o site

Revisão de 2026-12-03, feita a partir dos textos oficiais indicados em cada item. É um levantamento técnico, não
parecer jurídico: antes de abrir o site ao público, vale a leitura de quem responde juridicamente pelo projeto.

Legenda: ✅ conferido e atendido · ⚠️ conferido, falta ação · ❓ não conferido (fonte não lida)

## 1. Modelos

| Modelo | Papel no LexIA | Chega ao público? | Licença |
|---|---|---|---|
| Qwen3 8B (`qwen3:8b-q8_0`; `qwen3:8b` na Consulta processual) | Gera as respostas | Sim | Apache 2.0 |
| Llama 3.1 8B (`llama3.1:8b`) | Fallback do serviço | Sim, quando entra | Llama 3.1 Community License |
| Gemma 3 27B | Juiz das avaliações, no Kaggle | Não | Gemma Terms of Use |

### Qwen3 8B: Apache 2.0
Fonte: [huggingface.co/Qwen/Qwen3-8B](https://huggingface.co/Qwen/Qwen3-8B) e o
[LICENSE](https://huggingface.co/Qwen/Qwen3-8B/blob/main/LICENSE) do repositório ("Copyright 2024 Alibaba Cloud").

- [x] ✅ Uso comercial e não comercial permitido.
- [ ] ⚠️ As obrigações da Apache 2.0 (cópia da licença, avisos mantidos, arquivo NOTICE se houver) valem para quem
  **redistribui** o modelo. Servir respostas por API não é redistribuir os pesos. Se a imagem Docker com os pesos for
  publicada ou entregue a terceiros, incluir a licença e os avisos nela.
- [ ] ⚠️ Boa prática: citar na página "Sobre" que as respostas são geradas pelo Qwen3 8B (Apache 2.0).

### Llama 3.1 8B: Llama 3.1 Community License
Fontes: [licença](https://www.llama.com/llama3_1/license/) e
[política de uso aceitável](https://www.llama.com/llama3_1/use-policy/) (os links redirecionam para dev.meta.ai).

- [ ] ⚠️ **"Built with Llama"**: quem disponibiliza um produto ou serviço que contém o Llama tem de exibir a frase
  "de forma destacada" num site, interface, post, página "Sobre" ou documentação do produto (§1.b.i). Como o fallback
  atende o público, colocar "Built with Llama" na página "Sobre" ou no rodapé.
- [ ] ⚠️ Se a imagem Docker com os pesos for distribuída: incluir uma cópia da licença e um arquivo "Notice" com
  "Llama 3.1 is licensed under the Llama 3.1 Community License, Copyright © Meta Platforms, Inc. All Rights Reserved."
- [x] ✅ Regra de nome ("Llama" no começo do nome de modelo treinado com o Llama ou suas saídas): não se aplica, o
  projeto não treina modelos.
- [x] ✅ Limite de 700 milhões de usuários ativos por mês: não se aplica.
- [ ] ⚠️ Política de uso aceitável, item 1.d: proíbe "the unauthorized or unlicensed practice of any profession
  including ... legal". O LexIA precisa continuar **informativo**: as regras do validador que recusam orientação
  sobre o caso individual e encaminham a advogado, Defensoria ou sindicato são o que sustenta isso. Mantê-las e
  dizer isso no aviso do site.
- [ ] ⚠️ Item 3.e: proíbe apresentar as respostas como escritas por uma pessoa. O site deve dizer que as respostas
  são geradas por IA.
- [ ] ⚠️ Item 4: exige informar aos usuários os riscos conhecidos do sistema (erros, dados desatualizados). Cobrir
  no aviso do site.
- Foro: lei da Califórnia (§7).

### Gemma 3 27B: Gemma Terms of Use
Fontes: [termos](https://ai.google.dev/gemma/terms) (redireciona para gemma.ai/resources/terms, versão de
2026-04-01, que lista o Gemma 3 no apêndice) e [política de usos proibidos](https://ai.google.dev/gemma/prohibited_use_policy).

- [x] ✅ O Google não reivindica direitos sobre as saídas (§3.3). As notas do juiz podem ser usadas e publicadas.
- [x] ✅ As regras de distribuição (§3.1) valem para quem oferece o Gemma ou suas funções a terceiros, inclusive como
  serviço hospedado. O juiz não é oferecido ao público, então não se aplicam. **Se algum dia o Gemma for usado no
  site**, passam a valer: incluir as restrições de uso como cláusula dos termos de uso do site e dar cópia dos termos.
- [x] ✅ Os resultados do juiz não são "Model Derivatives" (§1.1(e): "Outputs are not deemed Model Derivatives").
  Atenção: usar as saídas do Gemma para treinar ou destilar um modelo tornaria esse modelo um derivado.
- Política de usos proibidos: as mesmas preocupações do Llama (prática não autorizada da advocacia, itens 2.2 e
  3.3.6; decisões automatizadas que afetam direitos, item 3.3.4). Valem para o uso como juiz, que só avalia respostas.

## 2. Software de inferência

- [ ] ❓ Ollama: licença MIT (não conferida nesta revisão). Conferir no repositório oficial se for distribuído junto
  na imagem.
- [ ] ❓ vLLM, se for adotado: licença Apache 2.0 (não conferida nesta revisão).
- [ ] ⚠️ Registrar as versões usadas. As medições foram feitas com o Ollama 0.40.16 no Kaggle. A medição do q4
  nesta máquina usa o Ollama 0.40.19.

## 3. Dados

- [ ] ⚠️ **Base de jurisprudência**: o [README](../README.md#L271) diz "não redistribua nem publique os dados". Os
  CPFs estão mascarados, mas os nomes das partes podem continuar no texto. Antes de publicar, conferir se as respostas
  e as fontes mostradas no site exibem trechos com nomes de partes e, se exibirem, anonimizar esses trechos ou não
  mostrá-los.
- [ ] ⚠️ Licenças declaradas: CC BY 4.0 (celsowm e RepoJus, exige atribuição) e MIT (TRT-13). Colocar a atribuição
  na página "Sobre". O JSON do TST continua sem origem confirmada e o CEIA-COREJUR/processos sem licença confirmada
  ([origens](origens_huggingface_jurisprudencia.md)). Tirar esses dados da base publicada ou confirmar a origem.
- [x] ✅ Legislação e decisões judiciais não têm proteção de direito autoral (Lei 9.610/98, art. 8º, IV). O cuidado
  é com os dados pessoais (LGPD), não com o texto.
- [ ] ❓ **DataJud (API Pública do CNJ)**: os termos de uso não puderam ser lidos (o site da wiki recusou a leitura
  automática). Abrir no navegador `datajud-wiki.cnj.jus.br/api-publica/` e conferir:
  - se o uso por um site aberto ao público é permitido;
  - se exige citar a fonte (o site já cita "DataJud (CNJ)" em cada consulta);
  - limites de uso e regras sobre guardar os dados retornados (o serviço guarda só o registro da consulta, com o
    número do processo trocado por hash);
  - a chave é pública e o CNJ pode trocá-la ([datajud_mcp.md](datajud_mcp.md)).
- [ ] ⚠️ **LGPD na Consulta processual**: o serviço só consulta com o número completo, não busca por nome e grava o
  número como hash. Escrever isso na política de privacidade do site.

## 4. Kaggle

- [ ] ❓ Termos de serviço do Kaggle: a página carrega o texto por script e não pôde ser lida. Conferir no navegador
  em [kaggle.com/terms](https://www.kaggle.com/terms): a propriedade do que é gerado nos notebooks e as regras para
  subir dados pessoais em datasets privados. Os pedidos enviados ao Kaggle levam as perguntas e os trechos da base.

## 5. O próprio projeto

- [ ] ⚠️ O arquivo [LICENSE](../LICENSE) diz MIT, mas o [README](../README.md#L214) diz que a licença "será definida".
  Decidir qual vale e alinhar os dois.
- [ ] ⚠️ Termos de uso e política de privacidade do site: o caráter informativo (não substitui advogado), o aviso de
  que as respostas são geradas por IA e podem errar, "Built with Llama", as atribuições CC BY e o tratamento dos
  dados da Consulta processual.
