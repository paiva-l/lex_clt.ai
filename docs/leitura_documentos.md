# Leitura de documentos enviados (PDF ou foto)

Trazida do repositório da equipe ([femathrl0/Lexai](https://github.com/femathrl0/Lexai), `main` de 2026-12-11) para o serviço deste repositório. A pessoa envia uma sentença ou um acórdão trabalhista, em PDF ou foto, pelo botão "Anexar PDF ou foto" da página. O serviço devolve os fatos lidos no documento, cada um com o trecho de onde saiu.

**Nenhum modelo de linguagem lê o documento.** O texto é tirado do PDF ou reconhecido na foto (OCR). Depois, regras fixas encontram o tipo, a fase, o resultado e os pedidos. O LLM só entra se a pessoa clicar num pedido: aí vai para `/api/perguntar` uma pergunta geral, como "O que a legislação trabalhista diz sobre horas extras?", sem nada do caso.

## Fluxo

```
POST /api/documento (corpo = o arquivo, até 10 MB)          → 202 {tarefa, status: "na_fila"}
  API   src/documentos/formato.py   só a assinatura (PDF, JPG, PNG, WEBP, TIFF) e o tamanho; a API não abre o arquivo
        src/documentos/fila.py      bytes no Redis por até 10 min; a tarefa da fila leva só o número
  worker (outro contêiner, scripts/worker_documentos.py; um processo filho por documento, até 2 min)
        src/documentos/tarefas.py   tira os bytes do Redis (GETDEL) e lê
        src/documentos/servico.py   até 30 páginas, página até 60 cm, imagem até 60 megapixels
        src/documentos/leitor.py    PDF nativo: PyMuPDF; página escaneada ou foto: checagem de qualidade → endireitar → OCR
        src/documentos/analise.py   segmentar → tipo e fase → campos → resultado → frases com o trecho (mascarado)
GET /api/documento/{tarefa}  → na_fila (com a posição) | lendo | ok | nova_foto | sem_texto | recusado | erro
                               resultado: status, mensagem, documento, frases, avisos, perguntas (fica 5 min no Redis)
```

A página manda o arquivo e pergunta pelo resultado a cada segundo, por até 3 minutos, mostrando "Na fila (Nº)…" ou "Lendo…".

| Módulo | Vem de (equipe) | O que faz |
|---|---|---|
| `leitor.py` | `worker/leitura/leitor_multimodal.py` | PDF nativo, PDF escaneado (200 dpi) e foto. Tira cabeçalho e rodapé repetidos e desfaz a hifenização. Recusa por página. |
| `qualidade.py` | `worker/leitura/qualidade.py` | Antes do OCR, confere resolução (lado menor ≥ 800 px), nitidez, luz, contraste e inclinação (até 20°). |
| `ocr.py` | `worker/leitura/ocr.py` | PP-OCRv6 (detecção small + reconhecedor `pt`) pelo RapidOCR, em ONNX na CPU. Relê as linhas incertas. |
| `segmentador.py` | `worker/leitura/segmentador.py` | Separa relatório, fundamentação, dispositivo e "outro" pelos marcadores de sentença e de acórdão. |
| `tipo_documento.py` | `worker/modelos/tipo_documento.py` | Tipo do acórdão e fase pelo cabeçalho. Sem cabeçalho reconhecível, se abstém. |
| `extrator_campos.py` | `worker/modelos/extrator_campos.py` | Processo, classe, relator, turma, data, papéis das partes (nunca o nome), valores e tópicos da ementa. |
| `resultado_pedido.py` | `worker/modelos/resultado_pedido.py` | Resultado do recurso pela fórmula do dispositivo e resultado de cada tópico da ementa. |
| `extracao.py` | `worker/leitura/extracao.py` | Sentença (tipo, resultado geral e por pedido no dispositivo), artigos citados e mascaramento. |
| `formato.py`, `fila.py`, `tarefas.py`, `servico.py` | novos | Fila, worker e limites (seção "Worker e limites"). |
| `analise.py` | `worker/documento.py` | Junta tudo em frases e passa cada uma pela `motivo_por_regra` da Validação: sem conselho, sem promessa e sem número fora do trecho. |

## Diferenças em relação à equipe

1. **Leitor:** no Lexai, o leitor em uso (`leitor.py` + `imagem.py`) usa a PaddleOCR, que não tem versão para o Python 3.14 deste serviço. Além disso, a imagem do worker de produção da equipe só instala o OCR com `COM_OCR=true`, que é `false` por padrão. Aqui entrou o leitor multimodal, que lá ainda é candidato. Ele usa os mesmos modelos pelo RapidOCR, diz à pessoa o que corrigir na foto e foi o medido no conjunto sintético da equipe.
2. **Sem disco:** o arquivo é lido direto dos bytes, sem arquivo temporário. Com arquivo temporário, a PyMuPDF segurava o arquivo aberto no Windows quando o PDF dava erro, e ele não podia ser apagado.
3. **Rodapé numa página só:** uma foto de uma página tinha o rodapé colado no último pedido ("décimo terceiro salário Documento fictício… Página 1 de 2"). O leitor só tirava o que se repete em várias páginas. Agora `remover_rodape` também tira blocos curtos com "Página N de M", "Num. … - Pág. N" ou "Assinado eletronicamente".
4. **Trecho mascarado:** o trecho devolvido com cada frase passa por `extracao.mascarar_documento`. Ela usa a máscara deste repositório (processo, CPF, CNPJ, PIS, CTPS, RG, CEP, endereço, e-mail e telefone) e troca, no documento inteiro, os nomes que aparecem depois de "RECLAMANTE:", "RECLAMADO:", "RELATOR:", "JUIZ DO TRABALHO:" etc.
5. **Uma pergunta por pedido:** a equipe junta até 3 pedidos numa pergunta só. Com o limite de 2 fontes por resposta daqui, a pergunta sobre "aviso prévio, saldo de salário e férias" voltou respondendo só o aviso prévio. Agora sai uma pergunta por pedido, até 4, sem as quantidades do caso ("aviso prévio indenizado de 39 dias" vira "aviso prévio indenizado"). Na página, cada pergunta vira um botão.
6. **Worker com fila:** como na equipe, a leitura roda fora da API, num worker. Lá ele consulta o banco; aqui usa Redis + RQ, e o Redis não grava nada em disco.
7. **Sem MLflow:** os limiares de abstenção são os do `worker/modelos/em_uso.yml` da equipe, fixos (`LIMIAR_TIPO = 0.44`, `LIMIAR_RESULTADO = 0.5`).

## Resultado nos 4 documentos fictícios da equipe

Documentos em `tests/fixtures/documentos/`, copiados de `avaliacao/multimodal/documentos/` com o gabarito. São fictícios, e nenhum é real. `tests/fixtures/documentos/gerar.py` monta o PDF como a equipe e simula escaneado e fotos.

| Documento | Tipo e resultado | Pedidos | Nomes vazados |
|---|---|---|---|
| Sentença, verbas rescisórias | sentença, parcialmente procedente ✔ | 6 procedentes e 1 improcedente ✔ | 0 |
| Sentença, jornada noturna | sentença, parcialmente procedente ✔ | 2 procedentes e 2 improcedentes ✔ | 0 |
| Sentença, justa causa | sentença, improcedente ✔ | nenhum pedido listado (como no gabarito) | 0 |
| Acórdão, gestante | recurso ordinário, recurso provido ✔ | o pedido "indenização substitutiva" **não sai** (a ementa não tem tópico em maiúsculas) | 0 |

Com a sentença de verbas rescisórias:
- **Direto no Windows (12 núcleos):** PDF escaneado em cerca de 6 s; foto boa e foto inclinada 8° em 3 a 4 s, e a inclinada é endireitada; foto desfocada e foto escura recusadas em 0,1 s, com o motivo.
- **Pelo worker (contêiner com 1,5 CPU, 2 threads do OCR):** PDF nativo em 0,1 s; foto em 6,7 s e PDF escaneado em 8,9 s, contando a carga do modelo em cada processo filho (cerca de 2 s). Com as 12 threads padrão do onnxruntime, a foto levava 17,5 s (`LEXIA_OCR_THREADS`, em `ocr.py`).

## O que ainda não se sabe

- **Fotos reais de celular:** os limiares de qualidade e de confiança do OCR foram calibrados pela equipe em fotos **simuladas** e ainda não foram medidos com as 20 fotos reais da issue #88. Uma foto real pode ser recusada sem necessidade ou aceita com erro de leitura.
- **Nomes sem rótulo:** um nome solto no meio do texto, sem "RECLAMANTE:" ou parecido antes, não é mascarado no trecho.
- **Formatos fora do previsto:** as regras foram escritas para sentenças de Vara do Trabalho e acórdãos de TRT no formato do TRT-10. Petição, ata de audiência, cálculo e outros documentos saem com "não tenho certeza do tipo deste documento".

## Privacidade

- **Nada gravado:** nem o arquivo nem o texto. O arquivo espera na memória do Redis (sem persistência: `--save "" --appendonly no`) por até 10 minutos e sai de lá quando a leitura começa. O resultado, já com os trechos mascarados, fica 5 minutos na memória do Redis para a página buscá-lo. O registro de uso (`logs/documentos.jsonl`, `LEXIA_REGISTRO_DOCUMENTOS`) guarda só data, status, modalidade, origem, páginas, tipo, número de frases, motivos da recusa e tempo. Ele entra na mesma poda de 90 dias dos outros registros.
- **Sem provedor externo:** o documento não vai para nenhum provedor. O OCR roda no servidor, e o LLM só recebe a pergunta geral, se a pessoa clicar.
- **Página de privacidade:** a seção "O que acontece com o documento que você envia" de `/privacidade` explica isso ao público.

## Worker e limites

Um arquivo pequeno pode pedir muito trabalho: um PDF de 1 KB com uma página de 5 m × 5 m viraria uma imagem de cerca de 5 GB a 200 dpi, e um PNG de poucos KB pode declarar 70 megapixels. Por isso a leitura roda num worker separado, com limites conferidos antes de desenhar ou decodificar.

- **Processo separado:** o worker (`compose.worker.yaml`, imagem `Dockerfile.worker`) é o `Worker` do RQ, que abre um processo filho por documento. Se o filho estourar a memória, travar ou cair, só aquela leitura falha ("Não consegui ler este arquivo…"), e o worker e a API seguem. Testado com uma tarefa que aborta o processo e outra que passa do prazo.
- **Prazo:** 2 minutos por leitura (`fila.PRAZO`); depois disso o filho é morto e a pessoa recebe "A leitura passou do tempo limite…".
- **Contêiner:** até 2 GB de memória e 1,5 CPU (`LEXIA_WORKER_MEMORIA`, `LEXIA_WORKER_CPUS`), para o OCR não tirar CPU da busca das perguntas.
- **Fila:** até 20 documentos esperando (`fila.MAX_NA_FILA`); acima disso, 503 "ocupado". Sem worker ligado, 503 e `/saude` mostra `"documentos": false`.
- **Tamanho:** 10 MB por arquivo, conferidos pelo Caddy (`request_body @documento`) e pela API. As outras rotas continuam com 16 KB.
- **Páginas:** até 30 por PDF, cada uma com até 1.700 pt de lado (60 cm); PDF com senha é recusado.
- **Imagem:** até 60 megapixels, lidos do cabeçalho antes de decodificar; JPEG grande é decodificado já reduzido (`draft`).
- **Limite por hora:** cada documento conta no mesmo limite das perguntas (20 por hora por IP).
- **Registro de abuso:** as recusas da API vão para `logs/abuso.jsonl`: `pedido_grande` (413), `formato_invalido` (415), `tamanho_invalido` (400, arquivo vazio) e `ocupado` (503, fila cheia). As recusas do worker (página grande, pixels demais, senha) vão para `logs/documentos.jsonl` com `status: "recusado"` e o código.

O `Worker` do RQ precisa de `fork`, que o Windows não tem. No Windows, sem `LEXIA_REDIS_URL`, o `servir_lexia.py` lê no próprio processo (`fila.LeituraLocal`, até 2 leituras ao mesmo tempo), o que serve para desenvolver, não para o público.

## Como rodar e testar

```bash
pip install -r requirements-servico.txt     # redis, rq e, para a leitura local, pymupdf, rapidocr, onnxruntime, opencv, pillow
python -m unittest tests.test_documentos     # 40 testes; fila com fakeredis + SimpleWorker; OCR pula sem rapidocr/opencv
npx vitest run                               # página: envio, fila, frases, botões por pedido, foto ruim, limites

# Com o worker (Redis em 127.0.0.1:16379, com senha). O .env.servico.local precisa de LEXIA_REDIS_SENHA,
# LEXIA_REDIS_URL=redis://:SENHA@127.0.0.1:16379/0 e LEXIA_CHAVE_FILA (ver .env.servico.example):
docker compose --env-file .env.servico.local -f compose.worker.yaml up -d --build
python scripts/servir_lexia.py   # "worker conectado; arquivo e resultado cifrados no Redis (AES-256-GCM)"

# Sem worker: python scripts/servir_lexia.py lê no próprio processo; LEXIA_DOCUMENTOS=0 desliga.
```

No servidor, `deploy/oracle/instalar_oracle.sh` sobe os três arquivos juntos (`compose.servico.yaml`, `compose.worker.yaml` e o do Caddy). A imagem do worker já traz os modelos do RapidOCR (cerca de 30 MB) e os prompts dos agentes, que a validação das frases lê.
